#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""case-anchor-check.py — 「这条判据现在真的还有牙吗」的可跑判据（TSK-DEL-0632 C2''）。

由来（陈方弦 2026-11-28 07:25 实测）：0632 原 C2 写的是
    python3 -c "...re.search(r'实测\\s*(\\d+)', 行)..."
而 W1 的正确修复（陈方锦 3180ecf6）把手抄的「实测 44/51」改成了命令化的
    `ls data/dispatch/runs/*.json | wc -l ⇒ 57 @时点`
⇒ 锚就没有了。于是 C2 报 `AttributeError: 'NoneType' object has no attribute 'group'`、rc=1。

★ 这是「崩溃当有牙」（六型之一）：rc=1 看着像"判据抓住问题了"，其实判据自己坏了。
  台账若按 rc=1 记账，这条会**以通过的样子**进库。
★ 所以判据本身需要一条可跑的自检：锚点还在不在？不在 ⇒ **失效（rc=2）**，不是红也不是绿。

判据（本工具的）：
  数文中 `text_unconfirmed` 出现次数：
    ≥ 3 ⇒ rc=0（锚在，判据可用）
    < 3 ⇒ rc=1（真红：文档退化了）
  取不到该版本（git 报错 / 文件不存在）⇒ rc=2（失效，不许当红）
用法：
  python3 tools/case-anchor-check.py --doc docs/05-design/STEP0_系统设计_V1.md --rev HEAD
  python3 tools/case-anchor-check.py --doc ... --rev 3180ecf6^     # 应当 rc=1（旧版 0 条）
"""
from __future__ import annotations

import os
import subprocess
import json
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARK = "text_unconfirmed"
MIN = 3


def read_at(rev, doc):
    """取某版本的文档文本；取不到返回 (None, 原因)。"""
    if rev in (None, "", "WORKTREE"):
        p = doc if os.path.isabs(doc) else os.path.join(ROOT, doc)
        if not os.path.exists(p):
            return None, "工作区文件不存在: %s" % doc
        with open(p, encoding="utf-8") as f:
            return f.read(), ""
    r = subprocess.run(["git", "show", "%s:%s" % (rev, doc)], cwd=ROOT,
                       capture_output=True, text=True)
    if r.returncode != 0:
        return None, "git show %s:%s 失败: %s" % (rev, doc, (r.stderr or "").strip()[:120])
    return r.stdout, ""


def main():
    ap = _UP(description="判据锚点自检：锚不在 ⇒ 失效 rc=2（不许当红）")
    ap.add_argument("--doc", default="docs/05-design/STEP0_系统设计_V1.md")
    ap.add_argument("--rev", default="HEAD")
    ap.add_argument("--mark", default=MARK)
    ap.add_argument("--min", type=int, default=MIN)
    a = ap.parse_args()

    text, why = read_at(a.rev, a.doc)
    if text is None:
        # ★ 陈方瑟 2026-11-28 12:30 第六节：rc=2 只打了码、**没带 fail_kind** ⇒ 又一次"同码不同因"。
        #   rc 契约里 2 是"过渡/崩溃"码，审计看到 2 分不清是"崩溃"还是"判据失效"，
        #   而这两者处置相反（一个重跑、一个改判据）。她的话：「一行的事。」
        _kind = ("invalid_rev" if ("invalid object name" in why or "unknown revision" in why)
                 else ("missing_doc" if ("不存在" in why or "No such file" in why or "does not exist" in why)
                       else "unverifiable"))
        print("[anchor] UNVERIFIABLE（判据失效，rc=2，fail_kind=%s）: %s" % (_kind, why))
        print(json.dumps({"rc": 2, "verdict": "UNVERIFIABLE", "fail_kind": _kind,
                          "doc": a.doc, "rev": a.rev, "why": why[:200]},
                         ensure_ascii=False, sort_keys=True))
        return 2
    n = text.count(a.mark)
    print("[anchor] %s@%s：%s 出现 %d 次（阈值 ≥%d）" % (a.doc, a.rev, a.mark, n, a.min))
    if n >= a.min:
        print("[anchor] 绿（锚在，判据可用）")
        return 0
    print("[anchor] 红（锚不在/文档退化 ⇒ 判据需重写，不要记成「有牙」）")
    return 1


if __name__ == "__main__":
    sys.exit(main())
