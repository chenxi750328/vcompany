#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行号引用校验：给行号必须与 blob 同现，否则它下一个 commit 之后就是假地址。

来由（陈方弦 2026-11-29T01:22）：他引 `task-update.py:1065`，我复跑发现：
  他自己给的 blob 是 `acac4dbe`，而 HEAD 已到 `efe1fad8`/`2c4dcd2a`，函数实际在 **:1077** —— 漂了 12 行。
  **漂了的行号读起来和没漂一样**（都是 `xxx.py:NNN`，都指得到一个真实存在的行，只是不是那句）。

用法：
  tools/line-ref.py <path>:<line>[@<blob>]     # 打印：当前 blob、该行原文、以及是否与引用中的 blob 一致
  tools/line-ref.py --scan <file>              # 扫出文件里所有 `x.py:NNN` 引用，报告"还指得到同一句吗"
归因规则（本工具的口径）：
  · 引用带 @blob 且该 blob 可取到 ⇒ 在**那个 blob 上**取行，命中即 `ok`（引用是当时正确的），
    再单独报 `drift`=当前 HEAD 的同一行内容是否不同；
  · 引用不带 @blob ⇒ 只能对当前工作树取行，结论是 `unverifiable`（不是 ok，也不是错）。
rc：0 全部可验证且一致｜20 有引用指不到（行不存在）或有漂移且引用没带 blob｜2 全部不可验证
"""
import re
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402


def sh(args):
    r = subprocess.run(args, capture_output=True, text=True)
    return r.returncode, r.stdout


def blob_of(path, ref="HEAD"):
    rc, out = sh(["git", "rev-parse", "--short", "%s:%s" % (ref, path)])
    return out.strip() if rc == 0 else None


def line_at(path, n, ref=None):
    if ref:
        rc, out = sh(["git", "show", "%s:%s" % (ref, path)])
        if rc != 0:
            # 引用可能给的是**文件 blob 哈希**（陈方弦给的就是这种）：`<commit>:<path>` 取不到，
            # 但 `cat-file -p <blob>` 能取到那一版的文件内容。两种引用都认，否则"取不到"会被误读成"行不存在"。
            rc2, out = sh(["git", "cat-file", "-p", ref])
            if rc2 != 0:
                return None
    else:
        try:
            out = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            return None
    lines = out.splitlines()
    return lines[n - 1] if 1 <= n <= len(lines) else None


def resolve(spec):
    m = re.match(r"^(.+?):(\d+)(?:@([0-9a-f]{6,40}))?$", spec)
    if not m:
        return None
    return m.group(1), int(m.group(2)), m.group(3)


def main():
    ap = _UP()
    ap.add_argument("spec", nargs="?")
    ap.add_argument("--scan")
    a = ap.parse_args()
    if not a.spec and not a.scan:
        ap.print_help()
        return 0

    if a.spec:
        got = resolve(a.spec)
        if not got:
            print("E_BAD_SPEC: 需要 <path>:<line>[@<blob>]")
            return 20
        path, n, ref = got
        txt = line_at(path, n, ref)
        cur_blob, cur_txt = blob_of(path), line_at(path, n)
        print("引用 %s" % a.spec)
        print("  HEAD blob=%s｜引用 blob=%s" % (cur_blob, ref or "（未给）"))
        print("  引用行原文: %s" % ("<该行不存在>" if txt is None else txt.strip()[:110]))
        print("  HEAD 同行  : %s" % ("<该行不存在>" if cur_txt is None else cur_txt.strip()[:110]))
        if cur_txt is None:
            print("  结论：E_LINE_ABSENT（HEAD 上该文件没有这一行）—— 这是错地址，不是「过时」")
            return 20
        if ref and txt is None:
            print("  结论：E_REF_UNREADABLE（你给的 blob 取不到内容）—— 引用不可复现")
            return 20
        if ref:
            print("  结论：ok（在你给的那个 blob 上，这一行确实是它）")
            if cur_txt != txt:
                print("  ⚠ drift：HEAD 上同一行已不是那一句 ⇒ 引用必须带 @blob 才可复现")
            return 0
        print("  结论：**unverifiable**（没带 blob）—— 漂了的行号和没漂的，读起来一样")
        return 2

    scan = a.scan
    src = open(scan, encoding="utf-8", errors="replace").read()
    hits = sorted(set(re.findall(r"([\w./-]+\.(?:py|md|json|yml)):(\d+)", src)))
    bad, unver, ok = [], [], 0
    for path, n in hits:
        p = path if path.startswith("/") else path
        t = line_at(p, int(n))
        if t is None:
            bad.append((path, n))
        else:
            ok += 1
            unver.append((path, n, t.strip()[:60]))
    print("%s：引用 %d 处｜当前树上取得到 %d｜取不到 %d" % (scan, len(hits), ok, len(bad)))
    for path, n in bad[:12]:
        print("  ✗ 指不到：%s:%s" % (path, n))
    print("[line-ref] 结论：这些引用**全部不可复现**（没带 blob），只能证明‘这一行存在’，不能证明‘它是那句’")
    return 20 if bad else 2


if __name__ == "__main__":
    sys.exit(main())
