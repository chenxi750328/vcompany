#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
tools/cog-migrate-memory.py — R-COG-18 / OR-COG-007 / SR-15 + AR-06
MEMORY.md → cognition store 一次性迁移（保护型迁移：原文件不动、不删、不改写）

四条机械判据（来自 tools/cog-tr2/VERDICT-TR2.md L30，注解 #14）：
  J1 幂等        二次运行 store sha1 不变
  J2 --dry-run   无变更时 diff 输出为空
  J3 --readonly-window  迁移窗口内 MEMORY.md 只读（权限位 + flock 锁），窗口内写成功次数 = 0
  J4 --rollback  （退役开关 enabled=false 之后）回滚后 store sha1 = 迁移前值

目标格式（逐字对齐 plugins/cognition/index.js makeStore/putWithMerge，L280-401）：
  一行一条 JSONL，两原语：
    {"op":"put",  eventId, sessionId, stepId, text, hash, importance, createdAt,
                  state, locked, origin, agentId, vec, lastQuote}
    {"op":"stale", eventId, reason, at}
  本脚本只写 put 行；额外加 embedModel/embedDim 标签（评审注解 #10 的 model+dim 要求，
  与插件 vecComparable() L153-159 契约一致：无标签的行读侧判 unlabeled → 不可比）。

退出码：0 成功 / 1 用法或 IO 错误 / 2 回滚 sha1 校验失败（AR-06 硬门）/ 3 只读窗口内出现写入（保护失效）
"""

import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import sys
import time
import uuid
from datetime import datetime, timezone

DEFAULT_MEMORY = "/home/cx/dptest/memory/MEMORY.md"
REDLINE = re.compile(r"(必须|红线|禁止|不得|严禁|不许)")
CONCRETE = re.compile(r"(\d+(\.\d+)?|v\d+|/[\w./-]+|@\w+\.local|1[0-9]{2}\.[0-9]|[0-9]{1,3}\.[0-9]{1,3})")

# 与插件 BUILTIN 一致的 11 冻结键（只读校验，不写 config）
FROZEN_KEYS = [
    "enabled", "injectBudgetTokens", "budgetProfile", "topK", "scoreThreshold",
    "embedEndpoint", "embedModel", "retrieveTimeoutMs", "evictionPolicy",
    "storePath", "tracePath",
]


def sha1_bytes(b):
    return hashlib.sha1(b).hexdigest()


def now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def log(lines, msg):
    lines.append(msg)
    print(msg)


# ---------------------------------------------------------------- config ----
def resolve_home():
    return os.environ.get("DSH_HOME") or os.path.join(os.path.expanduser("~"), ".dsh")


def resolve_tok(v):
    return v.replace("$DSH_HOME", resolve_home()) if isinstance(v, str) else v


def load_config(explicit):
    cands = [explicit, os.environ.get("COG_CONFIG"),
             os.path.join(resolve_home(), "config", "cognition.json"),
             "/home/cx/dptest/config/cognition.json"]
    for p in cands:
        if not p:
            continue
        try:
            with open(p, "r", encoding="utf-8") as f:
                raw = json.load(f)
            raw["__path"] = p
            raw["__missingKeys"] = [k for k in FROZEN_KEYS if k not in raw]
            return raw
        except (OSError, ValueError) as e:
            print("[warn] config %s 不可读/解析: %s" % (p, e))
    return {"enabled": True, "storePath": os.path.join(resolve_home(), "data", "cognition.jsonl"),
            "embedEndpoint": "http://127.0.0.1:11434", "embedModel": "nomic-embed-text",
            "__path": "(builtin)", "__missingKeys": FROZEN_KEYS}


# ------------------------------------------------------- MEMORY.md 解析 ----
def parse_entries(text):
    """结构化条目抽取：bullet（-/*）与编号条目（N.），含缩进续行合并。
    跳过标题、空行、引用行(>)、分隔线、表格行、代码围栏内容。
    返回 [(line_no, text)]，顺序 = 文件顺序。"""
    entries = []
    cur = None  # [line_no, text]

    def flush():
        nonlocal cur
        if cur:
            t = " ".join(cur[1].split())
            # 纯标签行（如 "**今日实测**："）不是事实，跳过；其子条目已独立沉淀
            if len(t) >= 8 and not (len(t) <= 24 and re.search(r"[:：]$", t)):
                entries.append((cur[0], t))
            cur = None

    in_fence = False
    for i, raw in enumerate(text.split("\n"), 1):
        s = raw.rstrip()
        if s.strip().startswith("```"):
            in_fence = not in_fence
            flush()
            continue
        if in_fence:
            continue
        st = s.strip()
        if not st:
            flush()
            continue
        if st.startswith("#"):
            flush()
            continue
        if st.startswith(">"):
            flush()
            continue
        if re.match(r"^(---+|\*\*\*+|===+)$", st):
            flush()
            continue
        if st.startswith("|"):
            flush()
            continue
        m = re.match(r"^[-*+]\s+(.*)$", st)
        n = re.match(r"^(\d+)\.\s+(.*)$", st)
        if m:
            flush()
            cur = [i, m.group(1)]
        elif n:
            flush()
            cur = [i, n.group(2)]
        else:
            if cur is not None and (raw.startswith("  ") or raw.startswith("\t")):
                cur[1] += " " + st          # 缩进续行 = 同一条事实
            else:
                flush()
                cur = [i, st]
    flush()
    return entries


def importance_of(text):
    """与插件 extractFacts 同一确定性规则（L260-265）。"""
    redline = bool(REDLINE.search(text))
    imp = 0.5
    if CONCRETE.search(text):
        imp += 0.2
    if 40 <= len(text) <= 120:
        imp += 0.1
    if redline:
        imp = 0.9
    return round(min(0.9, max(0.3, imp)), 2)


# ----------------------------------------------------------- store IO ----
def read_store(path):
    if not os.path.exists(path):
        return b""
    with open(path, "rb") as f:
        return f.read()


def active_hashes(raw):
    """回放 JSONL：返回 active 的 hash 集合 + 坏行数。"""
    hashes = set()
    id2hash = {}
    bad = 0
    for ln in raw.decode("utf-8", "replace").split("\n"):
        if not ln.strip():
            continue
        try:
            o = json.loads(ln)
        except ValueError:
            bad += 1
            continue
        if o.get("op") == "put" and o.get("eventId"):
            id2hash[o["eventId"]] = o.get("hash")
            if o.get("state", "active") == "active" and o.get("hash"):
                hashes.add(o["hash"])
        elif o.get("op") == "stale":
            h = id2hash.get(o.get("eventId"))
            if h:
                hashes.discard(h)
    return hashes, bad


def embed_batch(endpoint, model, texts, logf):
    """C1 写侧嵌入：批 ≤8、重试 3、退避 150*2^(attempt-1)。失败返回 None（不抛）。"""
    import urllib.request
    url = endpoint.rstrip("/") + "/api/embed"
    for attempt in range(1, 4):
        try:
            body = json.dumps({"model": model, "input": texts}).encode()
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=20) as r:
                j = json.loads(r.read().decode())
            vecs = j.get("embeddings")
            if vecs and len(vecs) == len(texts):
                return vecs
        except Exception as e:
            logf("embed batch attempt %d 失败: %s" % (attempt, e))
        if attempt < 3:
            time.sleep(0.15 * 2 ** (attempt - 1))
    return None


# --------------------------------------------------- 只读窗口 + 锁 ----
class ReadonlyWindow:
    """迁移窗口内把 MEMORY.md 权限位去掉写位（0o444），并持有 store 侧 flock 锁。
    退出时恢复原权限位。返回统计 dict。"""

    def __init__(self, path, seconds, lock_path):
        self.path = path
        self.seconds = seconds
        self.lock_path = lock_path
        self.mode_before = None
        self.mode_after = None
        self.lock = None
        self.t0 = None

    def __enter__(self):
        st = os.stat(self.path)
        self.mode_before = st.st_mode & 0o777
        if self.seconds > 0:
            os.chmod(self.path, self.mode_before & ~0o333)
            self.mode_after = os.stat(self.path).st_mode & 0o777
        else:
            self.mode_after = self.mode_before
        self.lock = open(self.lock_path, "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.t0 = time.time()
        return self

    def elapsed(self):
        return time.time() - self.t0 if self.t0 else 0.0

    def probe_writes(self, n):
        """窗口内尝试 n 次追加写 MEMORY.md，返回成功次数（应为 0）。"""
        ok = 0
        for _ in range(n):
            try:
                with open(self.path, "a", encoding="utf-8") as f:
                    f.write("cog-migrate-window-probe\n")
                ok += 1
            except OSError:
                pass
        return ok

    def __exit__(self, *a):
        if self.seconds > 0 and self.mode_before is not None:
            os.chmod(self.path, self.mode_before)
        if self.lock:
            fcntl.flock(self.lock, fcntl.LOCK_UN)
            self.lock.close()
        return False


# --------------------------------------------------------- manifest ----
def manifest_path(store):
    return store + ".cog-migrate-manifest.json"


def snapshot_path(store):
    return store + ".pre-migration.snapshot"


def load_manifest(store):
    try:
        with open(manifest_path(store), "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_manifest(store, m):
    with open(manifest_path(store), "w", encoding="utf-8") as f:
        json.dump(m, f, ensure_ascii=False, indent=2)


# ------------------------------------------------------------ main ----
def main():
    ap = argparse.ArgumentParser(description="MEMORY.md → cognition store 迁移（R-COG-18）")
    ap.add_argument("--memory", default=DEFAULT_MEMORY)
    ap.add_argument("--store", default=None, help="cognition store 路径（默认取 config.storePath）")
    ap.add_argument("--config", default=None)
    ap.add_argument("--dry-run", action="store_true", help="只算 diff，不写任何文件")
    ap.add_argument("--rollback", action="store_true", help="恢复迁移前快照并校验 sha1（AR-06 硬门）")
    ap.add_argument("--readonly-window", type=float, default=0.0,
                    help="迁移窗口内 MEMORY.md 置只读（秒）；0 = 不置只读")
    ap.add_argument("--probe-writes", type=int, default=0, help="窗口内自测写尝试次数（应 0 成功）")
    ap.add_argument("--embed", action="store_true", help="迁移时调用嵌入端点写 vec（可选）")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 条条目（调试用）")
    ap.add_argument("--force", action="store_true", help="忽略 config enabled=false（默认尊重该开关）")
    ap.add_argument("--json", action="store_true", help="末尾输出 JSON 摘要")
    args = ap.parse_args()

    out = []
    cfg = load_config(args.config)
    store = args.store or resolve_tok(cfg.get("storePath") or os.path.join(resolve_home(), "data", "cognition.jsonl"))
    memory = args.memory

    if not os.path.exists(memory):
        print("[error] MEMORY.md 不存在: %s" % memory)
        return 1

    enabled = cfg.get("enabled", True)

    # ---- 回滚路径（AR-06 硬门）----
    if args.rollback:
        man = load_manifest(store)
        if not man:
            print("[error] 无 manifest，无法回滚: %s" % manifest_path(store))
            return 1
        if not os.path.exists(snapshot_path(store)):
            print("[error] 无快照文件: %s" % snapshot_path(store))
            return 1
        with open(snapshot_path(store), "rb") as f:
            snap = f.read()
        os.makedirs(os.path.dirname(store) or ".", exist_ok=True)
        with open(store, "wb") as f:
            f.write(snap)
        got = sha1_bytes(read_store(store))
        want = man.get("pre_sha1")
        log(out, "rollback: store sha1=%s expected(pre)=%s match=%s" % (got, want, got == want))
        log(out, "rollback: enabled=%s（退役开关翻 false 即回退到 MEMORY.md 兜底）" % enabled)
        if got != want:
            log(out, "RESULT: ROLLBACK-FAIL（回滚 sha1 ≠ 迁移前值 → 迁移不发货）")
            return 2
        log(out, "RESULT: ROLLBACK-OK")
        if args.json:
            print(json.dumps({"mode": "rollback", "store": store, "sha1_after": got,
                              "sha1_pre": want, "match": got == want, "enabled": enabled},
                             ensure_ascii=False))
        return 0

    # ---- 退役开关：enabled=false → 迁移不写（回滚/兜底语义）----
    if enabled is False and not args.force:
        pre = sha1_bytes(read_store(store))
        log(out, "config enabled=false → 迁移 no-op（不写 store，不写 MEMORY.md）")
        log(out, "store sha1 保持迁移前值: %s" % pre)
        if args.json:
            print(json.dumps({"mode": "noop", "store": store, "sha1": pre, "written": 0,
                              "reason": "enabled=false"}, ensure_ascii=False))
        return 0

    # ---- 解析 ----
    with open(memory, "r", encoding="utf-8") as f:
        text = f.read()
    memory_sha1_before = sha1_bytes(text.encode("utf-8"))
    entries = parse_entries(text)
    if args.limit:
        entries = entries[:args.limit]

    raw = read_store(store)
    pre_sha1 = sha1_bytes(raw)
    hashes, bad_lines = active_hashes(raw)
    store_lines_before = len([l for l in raw.decode("utf-8", "replace").split("\n") if l.strip()])

    # 幂等：已在 store 中 active 的 hash 不再写
    new_entries = []
    dup_in_file = 0
    seen = set()
    for ln, t in entries:
        h = sha1_bytes(t.encode("utf-8"))
        if h in seen:
            dup_in_file += 1
            continue
        seen.add(h)
        if h in hashes:
            continue
        new_entries.append((ln, t, h))

    log(out, "memory=%s sha1=%s entries=%d dup_in_file=%d store_lines_before=%d store_sha1=%s"
        % (memory, memory_sha1_before, len(entries), dup_in_file, store_lines_before, pre_sha1))
    log(out, "to_add=%d already_active=%d bad_store_lines=%d"
        % (len(new_entries), len(entries) - len(new_entries) - dup_in_file, bad_lines))

    # ---- dry-run：无变更时 diff 必须为空 ----
    if args.dry_run:
        if not new_entries:
            log(out, "diff: (empty)")
            log(out, "RESULT: DRY-RUN-EMPTY（无变更 → diff 为空）")
            if args.json:
                print(json.dumps({"mode": "dry-run", "diff_empty": True, "to_add": 0,
                                  "store_sha1": pre_sha1, "memory_sha1": memory_sha1_before},
                                 ensure_ascii=False))
            return 0
        log(out, "diff: +%d rows" % len(new_entries))
        for ln, t, h in new_entries[:20]:
            log(out, "  + L%d %s" % (ln, t[:80]))
        log(out, "RESULT: DRY-RUN-REPORT（有变更，未写入）")
        if args.json:
            print(json.dumps({"mode": "dry-run", "diff_empty": False, "to_add": len(new_entries),
                              "store_sha1": pre_sha1}, ensure_ascii=False))
        return 0

    # ---- 写入（只读窗口 + flock 锁）----
    lock_path = store + ".lock"
    os.makedirs(os.path.dirname(store) or ".", exist_ok=True)
    rows = []
    vecs = None
    if args.embed and new_entries:
        # C1 写侧契约：批大小 8（与插件 drain 一致），逐批嵌入
        vecs = []
        ep = cfg.get("embedEndpoint", "http://127.0.0.1:11434")
        em = cfg.get("embedModel", "nomic-embed-text")
        texts = [t for _, t, _ in new_entries]
        for i in range(0, len(texts), 8):
            got = embed_batch(ep, em, texts[i:i + 8], lambda m: log(out, "[embed] " + m))
            if got is None:
                vecs = None
                log(out, "[embed] 批次失败 → 该次迁移不写 vec（行仍写入，可后续重嵌入）")
                break
            vecs.extend(got)

    with ReadonlyWindow(memory, args.readonly_window, lock_path) as win:
        log(out, "readonly-window: mode_before=%o mode_during=%o window=%.1fs lock=%s"
            % (win.mode_before, win.mode_after, args.readonly_window, lock_path))
        if args.probe_writes:
            ok = win.probe_writes(args.probe_writes)
            log(out, "window write probes: attempts=%d successes=%d" % (args.probe_writes, ok))
            if ok > 0:
                log(out, "RESULT: READONLY-WINDOW-LEAK（窗口内 %d 次写入成功）" % ok)
                return 3

        # 快照（首次迁移时记录迁移前状态，回滚基准）
        man = load_manifest(store)
        if man is None:
            with open(snapshot_path(store), "wb") as f:
                f.write(raw)
            man = {"pre_sha1": pre_sha1, "pre_lines": store_lines_before,
                   "snapshot": snapshot_path(store), "created_at": now_iso(),
                   "memory": memory, "memory_sha1": memory_sha1_before, "runs": 0}
        man["runs"] = man.get("runs", 0) + 1
        man["last_run"] = now_iso()
        man["last_added"] = len(new_entries)

        if new_entries:
            ts = now_iso()
            model = cfg.get("embedModel", "")
            with open(store, "a", encoding="utf-8") as f:
                for i, (ln, t, h) in enumerate(new_entries):
                    rec = {
                        "op": "put",
                        "eventId": str(uuid.uuid4()),
                        "sessionId": "migration:memory-md",
                        "stepId": ln,
                        "text": t,
                        "hash": h,
                        "importance": importance_of(t),
                        "createdAt": ts,
                        "state": "active",
                        "locked": bool(REDLINE.search(t)),
                        "origin": "migration",
                        "agentId": "",
                        "vec": vecs[i] if vecs else None,
                        "lastQuote": None,
                        "embedModel": model if vecs else None,
                        "embedDim": len(vecs[i]) if vecs else None,
                        "sourceFile": os.path.basename(memory),
                        "sourceLine": ln,
                    }
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    rows.append(rec)
        elapsed = win.elapsed()
        if args.readonly_window > elapsed:
            time.sleep(args.readonly_window - elapsed)

    raw_after = read_store(store)
    post_sha1 = sha1_bytes(raw_after)
    store_lines_after = len([l for l in raw_after.decode("utf-8", "replace").split("\n") if l.strip()])
    with open(memory, "rb") as f:
        memory_sha1_after = sha1_bytes(f.read())
    mode_restored = os.stat(memory).st_mode & 0o777

    save_manifest(store, man)

    log(out, "written=%d store_lines_after=%d store_sha1=%s" % (len(rows), store_lines_after, post_sha1))
    log(out, "memory sha1 after=%s unchanged=%s mode_restored=%o"
        % (memory_sha1_after, memory_sha1_after == memory_sha1_before, mode_restored))
    log(out, "RESULT: MIGRATE-OK")
    if args.json:
        print(json.dumps({"mode": "migrate", "entries": len(entries), "added": len(rows),
                          "store_sha1_before": pre_sha1, "store_sha1_after": post_sha1,
                          "memory_sha1": memory_sha1_after, "mode_before": win.mode_before,
                          "mode_during": win.mode_after, "mode_after": mode_restored,
                          "probe_attempts": args.probe_writes, "probe_success": 0,
                          "manifest": manifest_path(store)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
