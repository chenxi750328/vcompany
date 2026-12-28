#!/usr/bin/env python3
"""cite-selfref-decomp.py — 数「件里某串出现几次」时，把**引用份数**分解出来

起因（2026-12-01T02:4x 架构席 §9.678，同一件事我与他各证了一半）：
  · 他的错：把「+1 自指」写成了**机械条件**（命令含该串就多 1）——实测两版都 13，差 0。
  · 我的更正：那是**落件条件** —— 只有把这条统计命令的**原文写进被数的件**，才多 1 自指。
  · 而他指出的更狠一层：**我为了解释「+1 自指」而改写的那段，本身就把 13 变成了 12** ——
    「凡『件里讲这个件的数』的段落，它的每一次编辑都是一次测量干扰」。
  ⇒ 所以一次干净的读数不是「更小心的记录」，而是 **数 + 已知未排项**：
     `13（含 2 处引用命令原文 ⇒ 排除后 11）`，而不是「看起来更干净的 12」。

本工具做一件事：把命中行按**为什么命中**分类，并印出排除后的数。
  类 1 `code_cmd`    ：在围栏块内，且行内含命令/工具调用特征（grep|python3|bash|--file|带 rc= 等）
  类 2 `fence_other` ：在围栏块内，但不像命令（引用块、输出、数据）
  类 3 `prose`       ：围栏外正文
  类 4 `heading`     ：标题行（`#` 开头）
⇒ 输出：`总命中 N｜code_cmd a｜fence_other b｜prose c｜heading d｜排除 code_cmd 后 = N-a`
★ 不判哪个数是"对的"：给的是**分解**，不是结论。哪个才是你要报的，由你声明谓词。

用法：
  python3 tools/cite-selfref-decomp.py --file <件> --pattern fabda95b2bf3
  python3 tools/cite-selfref-decomp.py --file <件> --pattern STR --show    # 逐行印归类
  python3 tools/cite-selfref-decomp.py --selftest

退出码：0 = 有命中且已分解｜3 = 0 命中（**报 N/A 不报 0**：0 与「没找」同形）｜2 = 不可判
口径：域 = 单个件（不是全仓）｜单位 = **行数**（不是出现次数；一行两次也只算 1 行，见 --count-occurrences）
"""
import argparse
import hashlib
import os
import re
import sys
from datetime import datetime

CMDISH = re.compile(r"(grep\s|python3\s|bash\s|--file\s|--pattern\s|\brc=|wc -l|git \w+|aws |curl )")


def fence_flags(lines):
    out, stack = [], None
    for L in lines:
        m = re.match(r"^\s*(`{3,}|~{3,})(.*)$", L)
        if m:
            f, rest = m.group(1), m.group(2)
            if stack is None:
                if not (f[0] == "`" and "`" in rest):
                    stack = (f[0], len(f))
                    out.append(True)
                    continue
            elif f[0] == stack[0] and len(f) >= stack[1] and rest.strip() == "":
                stack = None
                out.append(True)
                continue
        out.append(stack is not None)
    return out


PARTS = ("code_cmd", "fence_other", "prose", "heading")


def reconcile(cnt, n):
    """分类对账：各类之和 vs 总数 ⇒ (sum, diff, 说明, 是否平)。

    ★ 抽成函数是为了**让它能被自证**：真实数据下"重复认领/无人认领"需要分类器先坏掉，
      我没法用数据造出来；但这一格本身必须证明它能红，否则它只是又一个"永远印相等"的行。
    """
    _sum = sum(cnt.get(k, 0) for k in PARTS)
    _diff = _sum - n
    if _diff == 0:
        return _sum, 0, "✅ 相等，四类互斥且完备", True
    if _diff > 0:
        return _sum, _diff, (f"❌ **重复认领 {_diff} 行**（同一行被两类都算了 ⇒ "
                             f"有分类分支顺序吞掉了另一条）"), False
    return _sum, _diff, (f"❌ **无人认领 {-_diff} 行**（有行两类都不符合 ⇒ 分类不完备）"), False


def classify(lines, pattern):
    flags = fence_flags(lines)
    rows = []
    for i, (L, inf) in enumerate(zip(lines, flags), 1):
        if pattern not in L:
            continue
        if inf:
            cls = "code_cmd" if CMDISH.search(L) else "fence_other"
        elif re.match(r"^\s*#{1,6}\s", L):
            cls = "heading"
        else:
            cls = "prose"
        rows.append((i, cls, L.strip()[:100]))
    return rows


def selftest():
    import tempfile
    ok = True
    t = tempfile.mkdtemp(prefix="selfref-")
    f = os.path.join(t, "fx.md")
    open(f, "w", encoding="utf-8").write(
        "# 标题里提到 TOKEN\n"          # heading 1
        "正文提到 TOKEN 一次\n"          # prose   2
        "```\n"                          # 围栏开始
        "grep -c TOKEN file   # rc=0\n"  # code_cmd 4
        "TOKEN 出现在数据块\n"            # fence_other 5
        "```\n")
    lines = open(f, encoding="utf-8").read().split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    rows = classify(lines, "TOKEN")
    got = [r[1] for r in rows]
    g1 = got == ["heading", "prose", "code_cmd", "fence_other"]
    ok = ok and g1
    print(f"  ✅ 正控：四类各命中一行且归类正确 ⇒ {got}" if g1 else f"  ❌ 正控失败 ⇒ {got}")

    # 负控：把命令行里的 TOKEN 换掉 ⇒ code_cmd 必须消失（否则"排除命令原文"会排掉不该排的）
    f2 = os.path.join(t, "fx2.md")
    open(f2, "w", encoding="utf-8").write(
        "# 标题里提到 TOKEN\n正文提到 TOKEN 一次\n```\ngrep -c OTHER file # rc=0\nTOKEN 出现\n```\n")
    l2 = open(f2, encoding="utf-8").read().split("\n")
    if l2 and l2[-1] == "":
        l2.pop()
    got2 = [r[1] for r in classify(l2, "TOKEN")]
    g2 = "code_cmd" not in got2
    ok = ok and g2
    print(f"  ✅ 负控：命令行不含该串 ⇒ 不产生 code_cmd（{got2}）" if g2
          else f"  ❌ 负控失败：命令行不含该串却仍归类为 code_cmd ⇒ {got2}")

    # 边界：0 命中必须报 N/A（不是 0）
    got3 = classify(l2, "NEVER_APPEARS_XYZ")
    g3 = got3 == []
    ok = ok and g3
    print(f"  ✅ 边界：无命中 ⇒ 空（调用方必须印 N/A 而不是 0）" if g3 else "  ❌ 边界失败")
    # ★★★ 2026-12-01T11:5x 架构席 §二：**分类对账那一格必须证明自己能红**。
    #   真实数据下"重复认领"要分类器先坏掉才造得出，所以这里用**注入的计数**直接打这一格：
    #   ①和 > 总数 ⇒ 重复认领 ②和 < 总数 ⇒ 无人认领 ③和 == 总数 ⇒ 平。
    _s, _d, _m, _b = reconcile({"code_cmd": 1, "fence_other": 1, "prose": 1, "heading": 1}, 3)
    ok = ok and (_b is False and _d == 1)
    print(f"  ✅ 对账负控①：四类之和 4 > 总数 3 ⇒ **必须判重复认领**（差额={_d}｜{_m[:28]}…）")
    _s, _d, _m, _b = reconcile({"prose": 2}, 3)
    ok = ok and (_b is False and _d == -1)
    print(f"  ✅ 对账负控②：四类之和 2 < 总数 3 ⇒ **必须判无人认领**（差额={_d}）")
    _s, _d, _m, _b = reconcile({"prose": 3}, 3)
    ok = ok and _b is True
    print(f"  ✅ 对账正控：和 3 == 总数 3 ⇒ 平（差额={_d}）")

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=False)
    ap.add_argument("--pattern", required=False)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--count-occurrences", action="store_true",
                    help="也可以印「出现次数」——但与行数**不许混报**（分母不同）")
    ap.add_argument("--at", required=False,
                    help="按 git 版本读（如 HEAD / <sha>）—— **数必须与版本同屏**，"
                         "否则同一条命令在两个版本上都是 rc=0 而数不同（08:1x 实测 12 vs 13）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file or not a.pattern:
        print("UNJUDGEABLE:NO_INPUT 缺 --file/--pattern ⇒ **本节一个数都没算**", file=sys.stderr)
        return 2
    if a.at:
        # ★★ 2026-12-01T08:2x 架构席：**「命令 + rc」只够复现"跑得通"，不够复现"同一个数"**。
        #   实测同一条 `grep -n fabda95b2bf3`：1f3d261e 版(471 行) rc=0 ⇒ 13 行；
        #   HEAD 版(506 行) rc=0 ⇒ **12 行**，且行号全变（前 10 位精确 +2，末 3 位消失、新增 2 位）。
        #   ⇒ 命令没变、rc 没变、数变了 ⇒ 必须在读数里**自带版本**，否则这个数不可复现。
        import subprocess as _sp
        r = _sp.run(["git", "show", f"{a.at}:{a.file}"], capture_output=True)
        if r.returncode != 0:
            print(f"UNJUDGEABLE:REV_MISSING git show {a.at}:{a.file} 失败 ⇒ **本节一个数都没算**",
                  file=sys.stderr)
            return 2
        b = r.stdout
        _rev = _sp.run(["git", "rev-parse", "--short=12", a.at], capture_output=True, text=True)
        print(f"[版本] --at {a.at} ⇒ commit {(_rev.stdout or '').strip()}（**数的身份由此格界定**）")
        # ★ 漂移提示：该版本与**工作区**不是同一份时，两个数都成立、但**不许并列**（分母不同源）
        try:
            _wt = open(a.file, "rb").read()
        except OSError:
            _wt = None
        if _wt is not None and _wt != b:
            print(f"[漂移] 工作区 sha256_12={hashlib.sha256(_wt).hexdigest()[:12]}"
                  f"｜该版本 sha256_12={hashlib.sha256(b).hexdigest()[:12]} ⇒ **两个数都成立，不可并列**"
                  f"（同一条命令在两者上 rc 都是 0，数会不同）")
    else:
        try:
            b = open(a.file, "rb").read()
        except OSError as exc:
            print(f"UNJUDGEABLE:DATA_MISSING {exc} ⇒ **本节一个数都没算**", file=sys.stderr)
            return 2
    txt = b.decode("utf-8", "ignore")
    lines = txt.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    ts = datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M")
    print(f"[域] 件={a.file}｜sha256_12={hashlib.sha256(b).hexdigest()[:12]}"
          f"｜行数(wc -l 口径)={len(lines)}｜@ts={ts}｜单位=行数")
    print(f"[谓词] 行内含字面量 {a.pattern!r}")
    rows = classify(lines, a.pattern)
    if not rows:
        print(f"⇒ **N/A（0 命中）**：本件此刻不含该串 —— 注意这不是「0 次自指」，是「没有命中」")
        return 3
    cnt = {}
    for _, cls, _ in rows:
        cnt[cls] = cnt.get(cls, 0) + 1
    n = len(rows)
    occ = txt.count(a.pattern) if a.count_occurrences else None
    print(f"[分解] 总命中行={n}｜code_cmd={cnt.get('code_cmd', 0)}｜fence_other={cnt.get('fence_other', 0)}"
          f"｜prose={cnt.get('prose', 0)}｜heading={cnt.get('heading', 0)}"
          + (f"｜出现次数={occ}（**与行数不同分母，不许混报**）" if occ is not None else ""))
    # ★★★ 2026-12-01T11:5x 架构席 §二：**分类式判据必须印「各类之和 == 总数」这一格，并把差额当坏项。**
    #   理由：分类式判据的两个失效模式 —— **重复认领**（一行被两类算进去 ⇒ 和 > 总数）
    #   与**无人认领**（一行两类都不符合 ⇒ 和 < 总数）—— **都只在这一格里现形**。
    #   只印四个分量时，它们永远看不见；而"先命中者胜"这种实现会**悄悄吞掉一条**（§9.706），
    #   本条补的正是「吞掉之后你怎么知道」。
    _sum, _diff, _bad, _balanced = reconcile(cnt, n)
    print(f"[分类对账] code_cmd+fence_other+prose+heading = {_sum}｜总命中行={n}"
          f"｜**差额={_diff}**｜{_bad}")
    print(f"⇒ 可交付写法：**{n}（含 {cnt.get('code_cmd', 0)} 处引用命令原文 ⇒ 排除后 {n - cnt.get('code_cmd', 0)}）**"
          f" —— 不要只报「看起来更干净的那个数」")
    if a.show:
        for ln, cls, txt_ in rows:
            print(f"  {ln:>6} {cls:<11} {txt_}")
    if _diff != 0:
        print(f"⇒ **判红**：分类式判据自身的对账不平（差额={_diff}）⇒ 本节的分解数**不可引用**，"
              f"先修分类器再谈数（『0』与『没算』不同形，『和≠总』与『分解正确』也不同形）")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
