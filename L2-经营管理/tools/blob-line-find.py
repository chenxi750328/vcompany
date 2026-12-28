#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""blob-line-find.py —— 跨 blob 定位同一行的**位移表**：行号由内容匹配得出，不由人填

起因（VP 2026-11-30T08:27 核我一张对照表时抓的）：
  我报「修前 2001 = "## 66."，修后 2001 = "#### 65.4"」。
  实测：修前 2001 逐字正确；**修后 2001 是空行，"#### 65.4" 在 2002** —— 我差了一行。
  根因不是"清单没绑 blob"（我绑了两版），而是**两个 blob 的行号都是我在纸上串的门**。

⇒ 本工具的口径（与 ledger-action-contract 的 needle 声明同一条）：
  **行号不是身份，内容才是。** 所以对接关系不靠"给两个行号"，靠给**一个锚串**：
  工具在每个 blob 里各自找它，把 (blob, 行号, 原文) 打出来，位移 = 两者之差。
  ⇒ "串门"在结构上不可能：行号是**匹配出来的**，不是记下来的。

用法：
  python3 tools/blob-line-find.py --commits b82c12f3,1e9e4e09 --file <path> --needle '## 66.'
  python3 tools/blob-line-find.py --commits A,B --file <path> --needle '正则' --regex
  python3 tools/blob-line-find.py --selftest
退出码：0 两个 blob 都找到且各只一处｜3 有 blob 找不到或多处命中｜64 用法错｜2 取件失败

为什么"多处命中"要红：
  锚串在多处出现时，"位移"就有多个值 —— 此时任何单一数字都是编出来的（形如 f(类大小)×类大小 的特例）。
  必须把候选全部列出，由人择一，或把锚串加长到唯一。
"""
from __future__ import annotations

import argparse
import re
import subprocess
import sys


def show(commit: str, path: str):
    r = subprocess.run(["git", "show", "%s:%s" % (commit, path)],
                       capture_output=True, text=True, cwd=None)
    if r.returncode != 0:
        return None, (r.stderr or "").strip().splitlines()[:2]
    # ★ 口径固定：**splitlines() 计行（== wc -l），行号 1-based**
    #   不用 split("\n")：文件以换行结尾时它会多出一个空串，让"行数"与 wc -l 差 1。
    return r.stdout.splitlines(), None


def find(lines, needle: str, use_regex: bool):
    pat = re.compile(needle) if use_regex else None
    hits = []
    for i, l in enumerate(lines, 1):
        if (pat.search(l) if use_regex else (needle in l)):
            hits.append((i, l))
    return hits


def run_check(commits, path, needle, use_regex=False, finder=None):
    """可注入 finder 的核心（为 selftest 的真变异服务）。返回 (bad, 打印文本)。"""
    f = finder or find
    out = []
    prev = None
    bad = 0
    # ★ 陈方弦 2026-11-30T14:51 读明细时抓到的：我 `--commits b82c12f3,b82c12f3` 写了**同一个 commit 两次**，
    #   于是同一个坏项被计了两次，报表上印「坏项=2」——**读者会读成"两个问题"，实际是一个问题两次。**
    #   ⇒ 域先去重，且**去重前后的数都印**（"今天恰好相等"是最长的潜伏期）。
    _raw = list(commits)
    _seen, commits = set(), []
    for _c in _raw:
        if _c not in _seen:
            _seen.add(_c)
            commits.append(_c)
    if len(commits) != len(_raw):
        out.append("  ★ 域去重：输入 %d 个 commit ⇒ 去重后 %d 个（重复条目会让同一个坏项被计多次）"
                   % (len(_raw), len(commits)))
    for c in commits:
        lines, err = show(c, path)
        if lines is None:
            out.append("  ✗ %s 取件失败：%s" % (c, err)); bad += 1; prev = None; continue
        hits = f(lines, needle, use_regex)
        if not hits:
            out.append("  ✗ %s 锚串找不到" % c); bad += 1; prev = None; continue
        if len(hits) > 1:
            out.append("  ✗ %s 锚串命中 %d 处 ⇒ 多值" % (c, len(hits))); bad += 1; prev = None; continue
        ln, txt = hits[0]
        d = "" if prev is None else "｜位移 %+d" % (ln - prev)
        out.append("  ✓ %s 行%d %s%s" % (c, ln, (txt or "")[:60], d))
        prev = ln
    return bad, "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--commits", help="两个 commit，逗号分隔（前=修前，后=修后）")
    ap.add_argument("--file", help="仓内路径")
    ap.add_argument("--needle", help="锚串（内容锚点）")
    ap.add_argument("--regex", action="store_true", help="把 needle 当正则")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not (a.commits and a.file and a.needle):
        print("用法：--commits A,B --file <path> --needle <串> [--regex]")
        return 64
    commits = [c.strip() for c in a.commits.split(",") if c.strip()]
    print("件=%s｜锚串=%r｜模式=%s｜时刻=%s" %
          (a.file, a.needle, "正则" if a.regex else "字面", _ts()))
    bad, txt = run_check(commits, a.file, a.needle, a.regex)
    if txt:
        print(txt)
    print("三格：域=%s @ %s｜坏项=%d｜通过=%s" %
          (",".join(commits), _ts(), bad, "YES" if not bad else "NO"))
    return 0 if not bad else 3


def _ts():
    return subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()


def selftest():
    """三阶自证：①坏实现能被抓到 ②正控能过 ③负控定向
    这里用 git 自己的历史做真样本（仓库里就有的两个 blob），不需要网络。
    """
    path = "docs/04-ops/判据与取数纪律_V1.md"
    r = subprocess.run(["git", "log", "--format=%h", "-2", "--", path],
                       capture_output=True, text=True)
    commits = r.stdout.split()
    fails = []
    if len(commits) < 2:
        print("三格：域=selftest｜坏项=1｜通过=NO（取不到两个历史 blob）")
        return 3
    newer, older = commits[0], commits[1]
    print("样本: %s（新）/ %s（旧）/ 件 %s" % (newer, older, path))
    # ① 正控：同一锚串在两个 blob 都能找到（取该件第 7 条那句）
    print("\n[① 正控] 锚串必须在两个 blob 都各命中一处")
    lines_new, _ = show(newer, path)
    lines_old, _ = show(older, path)
    if not lines_new or not lines_old:
        print("  ✗ 取件失败")
        return 3
    # 找一个两版都有的稳定锚：§9 的条文行
    needle = None
    for l in lines_new:
        if l.startswith("7. **") and "报任何 sha" in l:
            needle = "报任何 sha"
            break
    if needle is None:
        needle = (lines_new[len(lines_new) // 2] or "x")[:12]
    hn, ho = find(lines_new, needle, False), find(lines_old, needle, False)
    ok = (len(hn) == 1 and len(ho) == 1)
    print("  锚串=%r 新 %d 处/旧 %d 处 ⇒ %s" % (needle, len(hn), len(ho), "✓" if ok else "✗"))
    if not ok:
        fails.append("正控")
    # ② 负控 1：不存在的锚串 ⇒ 必须报"找不到"，不许静默取别的行
    print("\n[② 负控] 不存在的锚串必须报找不到（不许静默改行）")
    h = find(lines_new, "这个串在任何 blob 里都不存在-ZZZ-不存在的锚", False)
    print("  命中 %d 处 ⇒ %s" % (len(h), "✓" if not h else "✗"))
    if h:
        fails.append("负控-不存在串")
    # ③ 负控 2：多处命中的锚串必须被识别为多值（这里用高频词模拟）
    print("\n[③ 负控] 多处命中必须被识别为多值（不许只取第一处当答案）")
    w = "的"
    h = find(lines_new, w, False)
    print("  锚串=%r 命中 %d 处 ⇒ %s" % (w, len(h), "✓（会被判红）" if len(h) > 1 else "✗"))
    if len(h) <= 1:
        fails.append("负控-多处命中")
    # ④ 负控的负控（真变异，不是纸面说明）：注入"只取第一处"的 finder
    print("\n[④ 负控的负控] 注入『只取第一处』的 finder ⇒ 多处命中必须**不再**被判红")
    first_only = lambda lines, n, r: find(lines, n, r)[:1]   # noqa: E731
    bad_mut, _ = run_check([newer], path, w, False, finder=first_only)
    bad_org, _ = run_check([newer], path, w, False)
    if bad_org == 1 and bad_mut == 0:
        print("  原实现 bad=1（红）｜变异后 bad=0（静默通过）⇒ ✓ 该分支承重，判据不是恒绿")
    else:
        print("  ✗ 原实现 bad=%d｜变异后 bad=%d ⇒ 该分支不承重（判据恒绿/恒红）" % (bad_org, bad_mut))
        fails.append("负控的负控")
    # ⑤ 行号口径的独立复验：本工具说第 n 行，就让 sed 说第 n 行是什么（两把尺都印）
    print("\n[⑤ 交叉复验] 本工具报的行号，必须与 `sed -n 'Np'` 独立跑出来的一致")
    ln = hn[0][0]
    sr = subprocess.run("git show %s:%s | sed -n '%dp'" % (newer, path, ln),
                        shell=True, capture_output=True, text=True)
    sed_line = sr.stdout.rstrip("\n")
    agree = (needle in sed_line)
    print("  本工具 行%d %r" % (ln, hn[0][1][:50]))
    print("  sed   行%d %r ⇒ %s" % (ln, sed_line[:50], "✓ 一致" if agree else "✗ 不一致（口径坏了）"))
    if not agree:
        fails.append("行号交叉复验")
    # ⑥ 负控：故意用 0-based 索引去取，必须取到**别的行**（证明这个坑真实存在且本工具没踩）
    print("\n[⑥ 负控] 故意用 0-based 索引取同一位置，必须取到别的内容（证明该坑真实存在）")
    # 真陷阱：list.index() 返回 **0-based**，拿它当行号就会差 1（我 2001 vs 2002 那次正是这样）
    idx0 = lines_new.index(hn[0][1])
    print("  list.index() 给出 **%d**（0-based）｜真行号 **%d**（1-based）⇒ 差 %d" %
          (idx0, ln, ln - idx0))
    print("  ⇒ %s" % ("✓ 差恰好 1，确认该坑真实存在；本工具输出走 enumerate(...,1)，不走 index()"
                      if ln - idx0 == 1 else "✗ 差不为 1，该负控不成立"))
    if ln - idx0 != 1:
        fails.append("负控-0based")
    print("\n三格：域=blob-line-find 自证（样本 %s..%s）｜坏项=%d｜通过=%s"
          % (older, newer, len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    sys.exit(main())
