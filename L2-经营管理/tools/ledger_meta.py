#!/usr/bin/env python3
"""ledger-meta.py — 账本元信息契约（首行 `_ledger`）· 唯一实现点

背景（TSK-DEL-0462）：仓库里有两本名字近似的「校准账本」，行数差 20 倍、节拍不同：

  A  data/chenkelao/audit-ledger/effect-calibrate.jsonl   每小时 :00:0x（cron）  写者=审计席工具
  B  reports/calibration-ledger.jsonl                     每日 03:10（ci-daily）写者=tools/cog-effect-calibrate.py

读 B 去统计「alert=true 条数」会得 0——0 看着像有效数字，比报错更危险。
所以判据是：**账本首行必须是元信息行**，读侧先断言元信息，缺失/不合法 ⇒ 不报数 + 非零退出。

契约（首行，单行 JSON）：
  {"_ledger": {"instrument": "<脚本路径或仪器 id>", "cadence": "daily|hourly|event",
               "owner": "<席位>", "written_by": "<触发方式>",
               "note": "<可选>", "since": "<可选 ISO>"}}

纪律：
  1. 元信息行只占首行，历史数据行零变更（append-only）。
  2. 读路径**必须**跳过元信息行，不得让它进入行数/统计（否则统计 +1）。
  3. 写路径（append）不得重写文件；元信息行已存在时只追加。
  4. 本模块不做合并两本账本的事——只做「能区分」。

用法（读侧）：
  python3 tools/ledger_meta.py --file <账本> [--cadence hourly] [--json]
    → rc=0 打印元信息 + 行数 + 末拍
    → rc=2 元信息缺失/不合法/节拍不符（提示「读错账本或账本无元信息」），**不报数**

用法（建首行，一次性）：
  python3 tools/ledger_meta.py --init --file <账本> --instrument <id> \
      --cadence hourly --owner <席位> --written-by <触发方式> [--dry-run]
    → 先备份 <账本>.pre-meta.<ts>.bak，再在首行插入元信息行
    → 用 sha256 前缀比对证明「老内容逐字节未变，只是前面多了一行」
    → 若首行已是元信息行则幂等返回 rc=0（不重复插入）
"""
import fcntl
import hashlib
import json
import os
import shutil
import sys
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

META_KEY = "_ledger"
VALID_CADENCE = ("daily", "hourly", "event")
REQUIRED_FIELDS = ("instrument", "cadence", "owner", "written_by")


class LedgerMetaError(Exception):
    """账本元信息不合格。code 供调用方映射 rc/日志。"""

    def __init__(self, code, message, detail=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail or {}

    def __str__(self):
        d = ("｜" + "；".join(f"{k}={v}" for k, v in self.detail.items())) if self.detail else ""
        return f"{self.code}: {self.message}{d}"


# ── 基础工具 ────────────────────────────────────────────────────────────────
def sha256_bytes(b):
    return hashlib.sha256(b).hexdigest()


def sha256_file(path):
    with open(path, "rb") as f:
        return sha256_bytes(f.read())


def _lock_path(path):
    return path + ".lock"


class file_lock:
    """与 mem-write.py 同风格的 flock 串行（不新建锁语义）。"""

    def __init__(self, path, exclusive=True):
        self.path = _lock_path(path)
        self.exclusive = exclusive
        self.fh = None

    def __enter__(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.path)) or ".", exist_ok=True)
        self.fh = open(self.path, "a+")
        fcntl.flock(self.fh, fcntl.LOCK_EX if self.exclusive else fcntl.LOCK_SH)
        return self

    def __exit__(self, *exc):
        try:
            fcntl.flock(self.fh, fcntl.LOCK_UN)
        finally:
            self.fh.close()
        return False


def _first_nonblank_line(text):
    for line in text.splitlines():
        if line.strip():
            return line
    return ""


# ── 读侧契约 ────────────────────────────────────────────────────────────────
def parse_meta_line(line):
    """解析首行；不是元信息行 ⇒ LedgerMetaError(E_LEDGER_NO_META)。"""
    try:
        obj = json.loads(line)
    except json.JSONDecodeError as e:
        raise LedgerMetaError("E_LEDGER_NO_META", "账本首行不是合法 JSON（无元信息行）",
                              {"first_line_head": line[:80], "json_error": str(e)[:80]})
    meta = obj.get(META_KEY) if isinstance(obj, dict) else None
    if not isinstance(meta, dict):
        raise LedgerMetaError("E_LEDGER_NO_META", "账本首行不是 _ledger 元信息行（无元信息）",
                              {"first_line_head": line[:80]})
    missing = [k for k in REQUIRED_FIELDS if not str(meta.get(k) or "").strip()]
    if missing:
        raise LedgerMetaError("E_LEDGER_BAD_META", "元信息行缺字段", {"missing": ",".join(missing)})
    cad = str(meta.get("cadence") or "").strip()
    if cad not in VALID_CADENCE:
        raise LedgerMetaError("E_LEDGER_BAD_META", "元信息行 cadence 非法",
                              {"cadence": cad, "allowed": "|".join(VALID_CADENCE)})
    return meta


def read_rows(path, expect_cadence=None):
    """按契约读账本 ⇒ (meta, rows)。

    rows 已剔除元信息行（AC 硬要求：元信息行不得进入行数/统计）。
    元信息缺失/不合法 ⇒ 抛 LedgerMetaError，**不返回部分数据**（不报数）。
    """
    if not os.path.exists(path):
        raise LedgerMetaError("E_LEDGER_MISSING", "账本文件不存在", {"path": path})
    with file_lock(path, exclusive=False):
        with open(path, encoding="utf-8") as f:
            text = f.read()
    first = _first_nonblank_line(text)
    if not first:
        raise LedgerMetaError("E_LEDGER_EMPTY", "账本为空（无元信息行）", {"path": path})
    meta = parse_meta_line(first)
    if expect_cadence and str(meta.get("cadence")).strip() != expect_cadence:
        raise LedgerMetaError(
            "E_LEDGER_WRONG_LEDGER", "读错账本（节拍与预期不符）",
            {"path": path, "expect": expect_cadence, "actual": meta.get("cadence"),
             "instrument": meta.get("instrument")})
    rows, bad = [], 0
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            obj = json.loads(s)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(obj, dict) and META_KEY in obj:      # 元信息行（含重复插入）⇒ 剔除
            continue
        rows.append(obj)
    return meta, rows, bad


def summarize(path, expect_cadence=None):
    """汇总：行数 / 末拍 / 逐类 alerts。元信息不合格时抛错，绝不返回 0 冒充有效数字。"""
    meta, rows, bad = read_rows(path, expect_cadence=expect_cadence)
    ts_list = [str(r.get("ts") or "") for r in rows if r.get("ts")]
    alerts = {"true": 0, "false": 0, "absent": 0, None: 0}
    for r in rows:
        a = r.get("alert")
        if a is True:
            alerts["true"] += 1
        elif a is False:
            alerts["false"] += 1
        elif a is None:
            alerts["absent"] += 1
            alerts[None] += 1
        else:
            alerts[str(a)] = alerts.get(str(a), 0) + 1
    return {
        "path": path,
        "meta": meta,
        "rows": len(rows),
        "bad_lines": bad,
        "first_ts": min(ts_list) if ts_list else None,
        "last_ts": max(ts_list) if ts_list else None,
        "alerts_true": alerts["true"],
        "alerts_false": alerts["false"],
        "alerts_absent": alerts["absent"],
        "file_sha256": sha256_file(path),
    }


# ── 写侧：只追加（不重写） ──────────────────────────────────────────────────
def append_row(path, row):
    """账本追加一行（append-only）。首行不是元信息行时**拒绝追加**，避免把无元信息账本继续养大。"""
    with file_lock(path):
        if os.path.exists(path) and os.path.getsize(path) > 0:
            with open(path, encoding="utf-8") as f:
                first = _first_nonblank_line(f.read())
            parse_meta_line(first)                       # 无元信息 ⇒ 抛错（非零退出由调用方处理）
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")


# ── 一次性建首行 ────────────────────────────────────────────────────────────
def init_meta(path, instrument, cadence, owner, written_by, note=None, dry_run=False,
              max_retry=5):
    """在首行插入元信息行。历史数据行逐字节不变（sha256 前缀比对证明）。"""
    if cadence not in VALID_CADENCE:
        raise LedgerMetaError("E_LEDGER_BAD_META", "cadence 非法",
                              {"cadence": cadence, "allowed": "|".join(VALID_CADENCE)})
    if not os.path.exists(path):
        raise LedgerMetaError("E_LEDGER_MISSING", "账本文件不存在", {"path": path})
    meta = {"instrument": instrument, "cadence": cadence, "owner": owner,
            "written_by": written_by, "since": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
    if note:
        meta["note"] = note
    line = json.dumps({META_KEY: meta}, ensure_ascii=False) + "\n"

    for attempt in range(1, max_retry + 1):
        with file_lock(path):
            with open(path, "rb") as f:
                old = f.read()
            old_sha = sha256_bytes(old)
            first = _first_nonblank_line(old.decode("utf-8", "replace"))
            if first:
                try:
                    existing = parse_meta_line(first)
                    return {"ok": True, "idempotent": True, "path": path,
                            "meta": existing, "sha_before": old_sha, "sha_after": old_sha,
                            "rows_before": len(old.splitlines()),
                            "rows_after": len(old.splitlines())}
                except LedgerMetaError:
                    pass                                  # 正常路径：还没有元信息行
            new = line.encode("utf-8") + old               # 仅在此处「前插一行」
            # 前缀比对：新内容去掉首行后必须与老内容逐字节相同
            assert new.split(b"\n", 1)[1] == old, "前缀比对失败：历史数据行被改动"
            if dry_run:
                return {"ok": True, "dry_run": True, "path": path, "meta": meta,
                        "sha_before": old_sha, "sha_after": sha256_bytes(new),
                        "rows_before": len(old.splitlines()),
                        "rows_after": len(new.splitlines()),
                        "prefix_identical": True}
            bak = f"{path}.pre-meta.{time.strftime('%Y%m%dT%H%M%S')}.bak"
            shutil.copy2(path, bak)
            tmp = f"{path}.tmp.{os.getpid()}"
            with open(tmp, "wb") as f:
                f.write(new)
                f.flush()
                os.fsync(f.fileno())
            # 竞态保护：读完之后若文件被追加（定时器），重来一轮，绝不吞别人的行
            with open(path, "rb") as f:
                now = f.read()
            if sha256_bytes(now) != old_sha:
                os.unlink(tmp)
                time.sleep(0.05 * attempt)
                continue
            os.replace(tmp, path)
            after = sha256_file(path)
            with open(path, "rb") as f:
                check = f.read()
            return {"ok": True, "path": path, "meta": meta, "backup": bak,
                    "sha_before": old_sha, "sha_after": after,
                    "rows_before": len(old.splitlines()),
                    "rows_after": len(check.splitlines()),
                    "prefix_identical": check.split(b"\n", 1)[1] == old,
                    "retries": attempt - 1}
    raise LedgerMetaError("E_LEDGER_BUSY", "并发追加未停（重试耗尽），未改动文件",
                          {"path": path, "retries": max_retry})


# ── CLI ─────────────────────────────────────────────────────────────────────
def main(argv=None):
    ap = _UP(description="账本元信息契约：断言 / 建首行 / 汇总")
    ap.add_argument("--file", required=True)
    ap.add_argument("--cadence", default=None, choices=list(VALID_CADENCE) + [None],
                    help="预期节拍；不符 ⇒ 判「读错账本」rc=2")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--init", action="store_true", help="（一次性）在首行插入元信息行")
    ap.add_argument("--instrument", default=None)
    ap.add_argument("--owner", default=None)
    ap.add_argument("--written-by", dest="written_by", default=None)
    ap.add_argument("--note", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    try:
        if args.init:
            miss = [k for k in ("instrument", "owner", "written_by") if not getattr(args, k)]
            if not args.cadence or miss:
                print(f"FAIL 建元信息需要 --cadence 与 --{'/--'.join(miss) if miss else ''}",
                      file=sys.stderr)
                return 2
            r = init_meta(args.file, args.instrument, args.cadence, args.owner,
                          args.written_by, note=args.note, dry_run=args.dry_run)
            if args.json:
                print(json.dumps(r, ensure_ascii=False, indent=2))
            else:
                tag = "幂等（已有元信息行）" if r.get("idempotent") else (
                    "dry-run" if r.get("dry_run") else "已插入")
                print(f"✅ {tag}: {r['path']}")
                print(f"   节拍={r['meta']['cadence']} owner={r['meta']['owner']} "
                      f"instrument={r['meta']['instrument']}")
                print(f"   行数 {r['rows_before']} → {r['rows_after']}")
                print(f"   sha256 {r['sha_before'][:16]} → {r['sha_after'][:16]}")
                if r.get("backup"):
                    print(f"   备份 {r['backup']}")
                if "prefix_identical" in r:
                    print(f"   前缀比对（去掉首行后与老内容逐字节相同）={r['prefix_identical']}")
            return 0
        s = summarize(args.file, expect_cadence=args.cadence)
        if args.json:
            print(json.dumps(s, ensure_ascii=False, indent=2))
        else:
            m = s["meta"]
            print(f"账本 {s['path']}")
            print(f"  元信息 instrument={m['instrument']} cadence={m['cadence']} "
                  f"owner={m['owner']} written_by={m['written_by']}")
            print(f"  行数 {s['rows']}｜坏行 {s['bad_lines']}｜首拍 {s['first_ts']}｜末拍 {s['last_ts']}")
            print(f"  alert 分布 true={s['alerts_true']} false={s['alerts_false']} "
                  f"absent={s['alerts_absent']}")
            print(f"  sha256 {s['file_sha256'][:16]}")
        return 0
    except LedgerMetaError as e:
        print(f"REFUSE {e}", file=sys.stderr)
        print("拒绝读数：读错账本或账本无元信息（不报数，避免把 0 当成有效数字）", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
