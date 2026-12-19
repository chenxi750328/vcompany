#!/usr/bin/env python3
"""判红/报读数前先记**对象**：blob + mtime + HEAD + 该件最后一次提交。

## 为什么不是 `git log -1`
陈方弦 2026-11-29T16:37 实证（AGENTS.md）：
```
git log -1 --format=%h -- AGENTS.md  ⇒ de4fb091   ← "上次提交是哪次"
git hash-object AGENTS.md            ⇒ 84ca0407   ← "我现在读到的内容"
git rev-parse HEAD:AGENTS.md         ⇒ a6b2d302   ← "提交里的内容"
三个值互不相同。别人正在改的件（未提交/中途态）里，log -1 **恰好不变** ⇒
它记下的那个 commit 与"红来自什么内容"没有任何对应关系。
```
口径：**commit 答"上次提交是哪次"，blob 答"我读的是哪版内容"。报读数两个都记。**

用法：python3 tools/blame-object.py <path> [--json]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _git(*args):
    try:
        r = subprocess.run(["git"] + list(args), cwd=ROOT, capture_output=True, text=True, timeout=20)
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except Exception:
        return ""


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("path")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    p = a.path if os.path.isabs(a.path) else os.path.join(ROOT, a.path)
    if not os.path.isfile(p):
        print(json.dumps({"ok": False, "rc": 22, "reason_code": "E_NO_SUBJECT",
                          "disposition": "author", "path": a.path}, ensure_ascii=False))
        return 22
    raw = open(p, "rb").read()
    rel = os.path.relpath(p, ROOT)
    out = {"path": rel,
           # blob = 工作区内容（== git hash-object）；与 HEAD 里的值不同 ⇒ 该件有未提交改动
           "blob": hashlib.sha1(b"blob %d\x00" % len(raw) + raw).hexdigest(),
           "size_bytes": len(raw),
           "mtime": datetime.datetime.fromtimestamp(os.path.getmtime(p)).astimezone().isoformat(timespec="seconds"),
           "head_blob": _git("rev-parse", "HEAD:" + rel) if _git("ls-files", "--error-unmatch", rel) else "",
           "last_commit": _git("log", "-1", "--format=%h %ad", "--date=format:%H:%M", "--", rel)}
    out["dirty"] = bool(out["head_blob"]) and out["blob"] != out["head_blob"]
    out["ts"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("%s｜blob=%s（%d 字节）｜mtime=%s" % (out["path"], out["blob"][:8], out["size_bytes"], out["mtime"]))
        print("HEAD 里的 blob=%s｜该件最后一次提交=%s｜未提交改动=%s"
              % ((out["head_blob"] or "(未跟踪)")[:8], out["last_commit"] or "-", "是" if out["dirty"] else "否"))
        print("★ 报读数时连 blob+ts 一起报：commit 答上次提交，blob 答我读的是哪版内容。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
