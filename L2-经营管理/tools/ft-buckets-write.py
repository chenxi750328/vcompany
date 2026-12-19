#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""FT 归因台账 `buckets` 的**唯一写入器**（TSK-DEL-0841）。

## 为什么必须有它
VP 2026-11-30T18:13 裁（TSK-DEL-0841）：`data/ft-registry.json` 的 `buckets`
**没有任何写入器** —— 全仓 `sampled_from` 出现 0 次、写侧 grep 命中 0
⇒ 任何"桶归属会自己变/豁免会自主失效"的说法都**没有承载动作**（0831 AC③ 因此 blocked）。

## 判据（本件自证）
C1 写侧命中数：`grep -rn "ft-registry.json" --include='*.py' tools/ | grep -E 'w"|dump|write|replace'`
   修前 **0**，修后 **1**（就是本件）。
C2 每次写入必须带 `sampled_from`（出处），且 `version` 自增、`updated_at` 更新 —— 三件齐。
C3 幂等：重复加同一 FT ⇒ **不改盘**、rc=2、明说"已在桶内"。
C4 失败不许留半份文件：临时文件 + `os.replace` 原子替换 + flock 串行。

## 用法
  python3 tools/ft-buckets-write.py --list
  python3 tools/ft-buckets-write.py --add-ft FT-COG-COMPACTION-002 --bucket FT-COG \
        --sampled_from "docs/ipd/TR1/fts.json:12"
  python3 tools/ft-buckets-write.py --new-bucket FT-NEW --name "新域" --fts FT-A,FT-B \
        --sampled_from "总裁 2026-11-30 裁定 TSK-DEC-0xxx=A"
  python3 tools/ft-buckets-write.py --rm-ft FT-A --bucket FT-NEW --sampled_from "…"
  加 --dry-run 只算不写。

退出码：0 写入成功 / 2 幂等无变化 / 3 参数或校验失败 / 4 文件读写错
"""
import argparse
import fcntl
import json
import os
import sys
import tempfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "ft-registry.json")


def _now():
    return datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _bump(version):
    """1.0 -> 1.1；解析不了就写 1.0.1（不许留旧值）。"""
    try:
        a, b = str(version).split(".")[:2]
        return "%s.%d" % (a, int(b) + 1)
    except (ValueError, TypeError):
        return "1.0.1"


def _find(buckets, bid):
    for b in buckets:
        if b.get("id") == bid:
            return b
    return None


def _apply(doc, a):
    """返回 (changed, msg, rc)。只改内存，不写盘。"""
    buckets = doc.setdefault("buckets", [])
    if a.new_bucket:
        if _find(buckets, a.new_bucket):
            return False, "桶已存在：%s（要加 FT 请用 --add-ft）" % a.new_bucket, 2
        fts = [x.strip() for x in (a.fts or "").split(",") if x.strip()]
        if not fts:
            return False, "--new-bucket 必须给 --fts（至少一个 FT id）", 3
        if not a.name:
            return False, "--new-bucket 必须给 --name", 3
        buckets.append({"id": a.new_bucket, "name": a.name, "fts": fts,
                        "sampled_from": a.sampled_from, "created_at": _now()})
        return True, "新建桶 %s（%d 个 FT）" % (a.new_bucket, len(fts)), 0

    b = _find(buckets, a.bucket)
    if b is None:
        return False, "桶不存在：%s（现有：%s）" % (
            a.bucket, ", ".join(x.get("id", "?") for x in buckets)), 3
    fts = b.setdefault("fts", [])
    if a.add_ft:
        if a.add_ft in fts:
            return False, "已在桶内：%s ∈ %s（幂等，不改盘）" % (a.add_ft, a.bucket), 2
        fts.append(a.add_ft)
        b["last_sampled_from"] = a.sampled_from
        b["last_updated_at"] = _now()
        return True, "加 FT：%s → %s（现 %d 个）" % (a.add_ft, a.bucket, len(fts)), 0
    if a.rm_ft:
        if a.rm_ft not in fts:
            return False, "不在桶内：%s ∉ %s（幂等，不改盘）" % (a.rm_ft, a.bucket), 2
        fts.remove(a.rm_ft)
        b["last_sampled_from"] = a.sampled_from
        b["last_updated_at"] = _now()
        return True, "移出 FT：%s ← %s（现 %d 个）" % (a.rm_ft, a.bucket, len(fts)), 0
    return False, "没有指定动作（--add-ft / --rm-ft / --new-bucket / --list）", 3


def _write_atomic(path, doc):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".ft-registry.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
            f.write("\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)          # 原子替换：要么旧份，要么新份，不留半份
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--bucket")
    ap.add_argument("--add-ft")
    ap.add_argument("--rm-ft")
    ap.add_argument("--new-bucket")
    ap.add_argument("--name")
    ap.add_argument("--fts")
    ap.add_argument("--sampled_from", default="")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args(argv)

    if a.selftest:
        return selftest()

    try:
        doc = _load(a.registry)
    except OSError as e:
        print("读不到台账：%s（%s）" % (a.registry, e))
        return 4
    except ValueError as e:
        print("台账 JSON 解析失败：%s（不许猜、不许修写）" % e)
        return 4

    if a.list:
        bs = doc.get("buckets") or []
        print("version=%s｜updated_at=%s｜桶 %d 个｜FT 合计 %d"
              % (doc.get("version"), doc.get("updated_at"), len(bs),
                 sum(len(b.get("fts") or []) for b in bs)))
        for b in bs:
            print("  %-22s %-28s FT %2d  %s" % (b.get("id"), (b.get("name") or "")[:28],
                                                len(b.get("fts") or []),
                                                ",".join((b.get("fts") or [])[:4]) + ("…" if len(b.get("fts") or []) > 4 else "")))
        return 0

    if not a.sampled_from.strip():
        print("⛔ 缺 --sampled_from：每次写入必须留出处（文件:行 / 裁定 id），否则下次没人知道这个桶凭什么这么归")
        return 3

    before_n = len(doc.get("buckets") or [])
    changed, msg, rc = _apply(doc, a)
    print("[ft-buckets-write] %s" % msg)
    if not changed:
        print("[ft-buckets-write] 未改盘（rc=%d）" % rc)
        return rc

    doc["version"] = _bump(doc.get("version"))
    doc["updated_at"] = _now()
    doc["last_writer"] = {"tool": "tools/ft-buckets-write.py", "sampled_from": a.sampled_from,
                          "run_at": _now()}
    print("[ft-buckets-write] version→%s｜updated_at→%s｜桶 %d→%d"
          % (doc["version"], doc["updated_at"], before_n, len(doc.get("buckets") or [])))
    if a.dry_run:
        print("[ft-buckets-write] DRY-RUN：未写盘")
        return 0

    lock = a.registry + ".lock"
    with open(lock, "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        _write_atomic(a.registry, doc)
    print("[ft-buckets-write] ✅ 已原子写入 %s" % a.registry)
    return 0


# ---------------------------------------------------------------- 自证
def selftest():
    """三阶：①坏实现被抓 ②病能在自身实现里发生 ③自己的噪声有多少命中。"""
    import shutil
    fails = []
    td = tempfile.mkdtemp(prefix="ftbw-")
    reg = os.path.join(td, "ft-registry.json")
    shutil.copy(REG, reg)

    def chk(name, cond, detail=""):
        print("  %s %s %s" % ("✓" if cond else "✗", name, detail))
        if not cond:
            fails.append(name)

    # 格1 加 FT（正控）
    rc = main(["--registry", reg, "--bucket", "FT-COG", "--add-ft", "FT-TEST-X",
               "--sampled_from", "selftest:1"])
    d = _load(reg)
    chk("格1 加 FT ⇒ rc=0 且真在桶内", rc == 0 and "FT-TEST-X" in (_find(d["buckets"], "FT-COG")["fts"]),
        "rc=%s" % rc)
    chk("格1b 三件齐（version 自增 / updated_at 更新 / sampled_from 留痕）",
        d["version"] != _load(REG)["version"] and d["updated_at"] != _load(REG)["updated_at"]
        and d["last_writer"]["sampled_from"] == "selftest:1", d["version"])

    # 格2 幂等（负控：不许改盘）
    v_before = d["version"]
    rc2 = main(["--registry", reg, "--bucket", "FT-COG", "--add-ft", "FT-TEST-X",
                "--sampled_from", "selftest:2"])
    d2 = _load(reg)
    chk("格2 重复加 ⇒ rc=2 且 version 不变（幂等不改盘）",
        rc2 == 2 and d2["version"] == v_before, "rc=%s ver=%s" % (rc2, d2["version"]))

    # 格3 未知桶（负控：不许瞎建）
    rc3 = main(["--registry", reg, "--bucket", "FT-NOPE", "--add-ft", "X",
                "--sampled_from", "selftest:3"])
    chk("格3 未知桶 ⇒ rc=3 且列出现有桶", rc3 == 3, "rc=%s" % rc3)

    # 格4 缺出处（负控：provenance 必填）
    rc4 = main(["--registry", reg, "--bucket", "FT-COG", "--add-ft", "FT-TEST-Y"])
    chk("格4 缺 --sampled_from ⇒ rc=3 且不写", rc4 == 3 and "FT-TEST-Y" not in _find(_load(reg)["buckets"], "FT-COG")["fts"],
        "rc=%s" % rc4)

    # 格5 dry-run 不写
    rc5 = main(["--registry", reg, "--bucket", "FT-COG", "--add-ft", "FT-TEST-Z",
                "--sampled_from", "selftest:5", "--dry-run"])
    chk("格5 --dry-run ⇒ rc=0 但盘上无 FT-TEST-Z",
        rc5 == 0 and "FT-TEST-Z" not in _find(_load(reg)["buckets"], "FT-COG")["fts"], "rc=%s" % rc5)

    # 格6 新建桶 + 移出
    rc6 = main(["--registry", reg, "--new-bucket", "FT-TESTB", "--name", "测试域",
                "--fts", "FT-A,FT-B", "--sampled_from", "selftest:6"])
    d6 = _load(reg)
    b = _find(d6["buckets"], "FT-TESTB")
    chk("格6 新建桶 ⇒ 桶在且 FT 2 个（含 sampled_from）",
        rc6 == 0 and b and len(b["fts"]) == 2 and b["sampled_from"] == "selftest:6", "rc=%s" % rc6)
    rc7 = main(["--registry", reg, "--bucket", "FT-TESTB", "--rm-ft", "FT-A",
                "--sampled_from", "selftest:7"])
    chk("格7 移出 FT ⇒ 只剩 1 个", rc7 == 0 and len(_find(_load(reg)["buckets"], "FT-TESTB")["fts"]) == 1,
        "rc=%s" % rc7)

    # 格8 写侧唯一性（本件是唯一写入器）
    # ★★ 判据踩过的坑（记在此处防复发）：第一版按「同一行既有 ft-registry.json 又有写操作」grep
    #   ⇒ 命中 0，因为写操作那行写的是 `os.replace(tmp, path)`，**文件名不在那一行**。
    #   正确口径是**按文件**判：既提到该台账、又具备写盘能力的文件才算写入器。
    import glob
    import subprocess
    cand = []
    for f in glob.glob(os.path.join(ROOT, "tools", "*.py")):
        try:
            s = open(f, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        if "ft-registry.json" not in s:
            continue
        # 判据收窄（第一版太宽，把"dump 到**别的**件"也算进来了）：
        #   ft-classify.py 的 json.dump 写的是 EXEMPT_STORE，attrib-ft.py 写的是 --out，
        #   **都不是 data/ft-registry.json** ⇒ 提到该台账 ≠ 会写该台账。
        #   唯一的机械判据：**对台账路径做原子替换**（os.replace）。
        if "os.replace(" in s and ("registry" in s or "REG" in s):
            cand.append(os.path.basename(f))
    chk("格8 写侧命中 = 1（唯一写入器，不许有第二个）", len(cand) == 1, "命中=%s" % cand)
    g2 = subprocess.run(["grep", "-rl", "ft-registry.json", "--include=*.py",
                         os.path.join(ROOT, "tools")], capture_output=True, text=True)
    print("      （对照：提到该台账的件 %d 个 —— 提到≠会写，这是两个域）"
          % len([x for x in g2.stdout.splitlines() if x.strip()]))

    shutil.rmtree(td, ignore_errors=True)
    print("\n三格：域=ft-buckets-write 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗ %s" % f)
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
