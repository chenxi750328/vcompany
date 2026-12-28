#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一条命令同时产出 {REV, rev_at, measured_at, content_hash}（陈方瑟 2026-11-29T01:54 §四）。

她的反例（活样本，我认）：同一份盘上内容 3049a0ba840ca460 ——
  01:44:45 对 rev=dce1b528 报 anchor_match=false；01:46:12 对 rev=a9feea1a 报 match=true。
  **内容没变，rev 变了，结论翻了。**
⇒ 「我用 HEAD」不是免疫：读数时刻与打印 REV 时刻之间，HEAD 可以前进（今晚 1412→1414→1415）。
⇒ 判据只有一条：**rev_at 与 measured_at 同屏、且由同一条命令产出**。

本件做的就是把这两个时刻**绑在同一个进程里**：
  ① 先取 rev_at（git log -1 --format=%cI）
  ② 立刻取 content_hash（对被测文件算 sha256）
  ③ 再取一次 rev，若与 ① 不同则报 E_REV_MOVED（**两次读取之间 HEAD 前进过**，本次读数不可引用）
rc：0 可引用｜20 E_REV_MOVED（读数与 REV 之间 HEAD 动了）｜2 参数/路径不可用
用法：tools/rev-stamp.py [--file PATH ...] [--json]
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TZ = timezone(timedelta(hours=8))


def now():
    return datetime.now(TZ).isoformat(timespec="seconds")


def git(*a):
    r = subprocess.run(["git", "-C", ROOT] + list(a), capture_output=True, text=True, timeout=20)
    return r.returncode, r.stdout.strip()


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", action="append", default=[])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    t0 = now()
    rc, rev1 = git("rev-parse", "HEAD")
    if rc != 0:
        print(json.dumps({"code": "E_GIT", "detail": rev1[:120]}, ensure_ascii=False))
        return 2
    rc, rev_at = git("log", "-1", "--format=%cI")
    files = {}
    for p in a.file:
        fp = p if os.path.isabs(p) else os.path.join(ROOT, p)
        if not os.path.exists(fp):
            files[p] = {"code": "E_FILE_ABSENT"}
            continue
        files[p] = {"sha256_12": sha(fp)[:12], "bytes": os.path.getsize(fp)}
    rc, rev2 = git("rev-parse", "HEAD")
    t1 = now()
    moved = (rev1 != rev2)
    out = {"rev": rev1[:8], "rev_full": rev1, "rev_at": rev_at,
           "measured_at_start": t0, "measured_at_end": t1,
           "head_moved_during_measure": moved,
           "files": files,
           "code": "E_REV_MOVED" if moved else "OK",
           "note": "rev_at 与 measured_at 由同一进程产出；head_moved_during_measure=true 时本次读数不可引用"}
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("REV **%s**（rev_at %s）｜measured_at **%s ~ %s**"
              % (out["rev"], rev_at, t0, t1))
        for p, d in files.items():
            print("  %s → sha256[:12]=%s bytes=%s" % (p, d.get("sha256_12"), d.get("bytes")))
        if moved:
            print("  ❌ E_REV_MOVED：读数期间 HEAD 前进了（%s → %s）⇒ 本次数字不可引用" % (rev1[:8], rev2[:8]))
        print("[rev-stamp] rc=%d" % (20 if moved else 0))
    return 20 if moved else 0


if __name__ == "__main__":
    sys.exit(main())
