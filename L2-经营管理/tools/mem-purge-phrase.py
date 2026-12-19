#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按总裁令清除错误认知（2026-11-26）：『会话长度/会话体积 → 上下文变长/成本高』。
做法：对白名单文件加 flock（与 mem-write.py 同一把锁），把命中行替换为一行墓碑，原子替换。
禁止裸写；禁止碰别人席位的记忆与他人文档。
用法：--dry-run 先看；--apply 才写。
"""

import fcntl, os, re, sys, tempfile
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

TARGETS = [
    "data/chenxiaojiu/memory/recent.md",
    "data/chenxiaojiu/clones/DP.md",
    "skills/daily-task-usage/SKILL.md",
    "reports/claims.jsonl",
    "docs/04-ops/会话割接与交接规范_V1.md",
]
GLOBS = ["reports/usage/*.md"]
ROOT = "/home/cx/dptest"
# 只匹配「当作成本/性能病因」的写法，不误伤「OOM 堆内存」这类合法口径
PAT = re.compile(
    r"(会话长度|会话体积|长会话|上下文长度|会话文件.{0,4}大小|大会话)"
    r"[^\n]{0,60}?"
    r"(导致|造成|所以|因此|因为|越.{0,3}越贵|变长|省(钱|token)|省钱|成本(高|上升)|贵|prefill|慢)"
)
EXTRA = re.compile(
    r"(让|把)[^\n]{0,6}会话(变小|变短|缩小)|缩(小|短)会话|会话文件.{0,6}(大小|体积)[^\n]{0,30}(成本|贵|省)"
    r"|会话体积[^\n]{0,30}(成本|贵|省(钱|token))"
)
TOMB = "【已清除 2026-11-26·总裁令】此处原有「会话长度/体积 → 上下文或成本」的错误归因，已删除；正确口径见 reports/claims.jsonl 的 2026-11-26 条。\n"


def files():
    out = []
    for t in TARGETS:
        p = os.path.join(ROOT, t)
        if os.path.exists(p):
            out.append(p)
    for g in GLOBS:
        import glob
        out += sorted(glob.glob(os.path.join(ROOT, g)))
    return out


def main():
    ap = _UP()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    total = 0
    for p in files():
        try:
            txt = open(p, encoding="utf-8").read()
        except Exception as e:
            print(" skip %s (%s)" % (p, e)); continue
        NEG = re.compile(r"不能说|禁止|不是|无关|不得|不许|已作废|已清除|反例")

        def bad(ln):
            if NEG.search(ln):
                return False   # 纠错行本身不能删
            return bool(PAT.search(ln)) or bool(EXTRA.search(ln))
        hits = [ln for ln in txt.splitlines() if bad(ln)]
        if not hits:
            continue
        print("\n== %s  命中 %d 行" % (p.replace(ROOT + "/", ""), len(hits)))
        for h in hits[:6]:
            print("   - " + h.strip()[:110])
        total += len(hits)
        if not a.apply:
            continue
        lock = p + ".lock"
        lf = open(lock, "a+")
        fcntl.flock(lf, fcntl.LOCK_EX)
        try:
            txt = open(p, encoding="utf-8").read()
            new = "\n".join(TOMB.rstrip("\n") if bad(ln) else ln for ln in txt.splitlines()) + "\n"
            fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p))
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(new)
            os.replace(tmp, p)
            print("   ✅ 已清除 %d 行" % len(hits))
        finally:
            fcntl.flock(lf, fcntl.LOCK_UN); lf.close()
    print("\n合计命中 %d 行%s" % (total, "" if a.apply else "（dry-run，未写）"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
