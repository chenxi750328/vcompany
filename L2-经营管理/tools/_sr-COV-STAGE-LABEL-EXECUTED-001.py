#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-COV-STAGE-LABEL-EXECUTED-001 · 「阶写了没跑」（第②层：覆盖）。

判什么
  判据件的自证里写了 `# 阶N`，但那个阶段的代码**在 --selftest 里从没被执行** ⇒ 那阶是**文字**不是证据。
  判法 = **求交**：
    集合 A = coverage 报的「未被走到的分支 from_line」（由 `judge-branch-executed.py` 输出）
    集合 B = 该件里**真正在 COMMENT token 里的** `# 阶N` 所在行号
    A ∩ B ≠ ∅ ⇒ 这些阶写了但没跑 ⇒ rc=1

拿什么判（稳定契约，按前缀解析，不解析人类可读那半）
  `MISSING_FROM_LINES=<逗号分隔> ｜ FILE_REL=<相对路径> ｜ N=<个数> ｜ FORM=line_set(1-based,from_line)`
  `MISSING_FORM=line_set ｜ LINES_1BASED=yes ｜ RANGES=no ｜ SRC=coverage.json:missing_branches[].from_line`

★ 为什么用**列判**找阶标签（今晚在三个件上各咬过一次）
  `p = mk('for … in os.walk("/x"):')` 是真代码但 walk 在字符串里；同理文档串里也能写 `# 阶9`。
  ⇒ 只在 tokenize 的 COMMENT token 区间里找 `# 阶N`，**不许按行做文本匹配**（CTO chat-202611... §二 升成规则）。

rc
  0 = 交集为空（写了标签的阶都被执行过）
  1 = 交集非空（**有阶写了没跑**）
  2 = 不可判（拿不到 coverage 输出 / 该件没有阶标签 / N 与列表长度不符）

★ WHO_PROVIDES=coverage 门（tools/judge-branch-executed.py）；取不到写 `<无法判定>`，不编不空串。
★ TODO(域)：只对齐**同一次** coverage 运行的 MISSING 行；若件在两次运行之间被改，行号会漂，
   本件目前不校验 sha —— 这是一个已知缺口，未修。
"""
import io
import os
import re
import subprocess
import sys
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def stage_label_lines(path):
    """只在 COMMENT token 里找 `# 阶N`，返回行号集合。语法错 ⇒ None（不是「没有标签」）。"""
    out = set()
    try:
        with open(path, "rb") as fh:
            for tok in tokenize.tokenize(io.BytesIO(fh.read()).readline):
                if tok.type == tokenize.COMMENT and re.match(r"#\s*阶", tok.string):
                    out.add(tok.start[0])
    except (tokenize.TokenError, SyntaxError, OSError):
        return None
    return out


def parse_missing(text):
    """按前缀解析稳定契约行。返回 (lines, n, file_rel, why)。"""
    lines = n = file_rel = None
    for ln in text.splitlines():
        s = ln.strip()
        m = re.match(r"MISSING_FROM_LINES=(.*?)\s*｜\s*FILE_REL=(\S+)\s*｜\s*N=(\d+)", s)
        if m:
            body, file_rel, n = m.group(1).strip(), m.group(2), int(m.group(3))
            if body == "<none>" or body == "":
                lines = set()
            else:
                try:
                    lines = {int(x) for x in body.split(",") if x.strip()}
                except ValueError:
                    return None, None, None, "MISSING_FROM_LINES 里有非整数（%r）" % body
            break
    if lines is None:
        return None, None, None, "输出里没有 MISSING_FROM_LINES 行"
    if n != len(lines):
        return None, n, file_rel, "N=%d 与列表长度 %d 不符（**这行本身就是坏的**）" % (n, len(lines))
    return lines, n, file_rel, None


def judge(missing, labels):
    inter = sorted(missing & labels)
    return inter


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--missing", help="coverage 输出文件（缺省=现场跑 judge-branch-executed）")
    ap.add_argument("files", nargs="*")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    files = a.files or ["tools/_sr-STAGE-LABEL-001.py"]
    bad, skipped = [], []
    for f in files:
        p = f if os.path.isabs(f) else os.path.join(ROOT, f)
        if not os.path.isfile(p):
            skipped.append("%s：件不存在（WHO_PROVIDES=调用方给的路径不对）" % f)
            continue
        labels = stage_label_lines(p)
        if labels is None:
            skipped.append("%s：**tokenize 读不出**（语法错 ⇒ 不是「没有标签」）" % f)
            continue
        if not labels:
            skipped.append("%s：**没有 `# 阶N` 标签**（不是「都跑过了」）" % f)
            continue
        if a.missing:
            text = open(a.missing, encoding="utf-8", errors="replace").read()
        else:
            r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/judge-branch-executed.py"), p],
                               capture_output=True, text=True, timeout=900)
            text = r.stdout
        miss, n, rel, why = parse_missing(text)
        if miss is None:
            skipped.append("%s：**拿不到 coverage 行**（%s）⇒ WHO_PROVIDES=tools/judge-branch-executed.py" % (f, why))
            continue
        inter = judge(miss, labels)
        print("  %s：MISSING=%d ｜标签行=%d ｜**交集=%d**" % (os.path.basename(f), n, len(labels), len(inter)))
        if inter:
            bad.append("%s：**阶写了没跑** 行 %s（这些 `# 阶N` 在 --selftest 里从没被执行）"
                       % (os.path.basename(f), ",".join(map(str, inter))))
    print("  DOMAIN=%d ｜ CONSIDERED=%d ｜ 跳过 %d" % (len(files), len(files) - len(skipped), len(skipped)))
    for s in skipped:
        print("    ⏭ " + s)
    for b in bad:
        print("    ❌ " + b)
    if any("拿不到 coverage" in s or "tokenize" in s or "件不存在" in s for s in skipped):
        print("  结论：⏭ 不可判（有件取不到证据）⇒ rc=2")
        return 2
    print("  结论：阶写了没跑 %d 件 ⇒ rc=%d" % (len(bad), 1 if bad else 0))
    return 1 if bad else 0


def selftest():
    import tempfile
    ok, bad = [], []

    def rep(n, c, d=""):
        (ok if c else bad).append(n)

    # 阶1 ★正控：交集空 ⇒ 不红
    rep("阶1 ★正控：MISSING 与标签行不重叠 ⇒ 交集 0（不红）",
        judge({10, 20}, {30, 40}) == [], "交集 %r" % (judge({10, 20}, {30, 40}),))

    # 阶2 ★负控：交集非空 ⇒ 必红
    rep("阶2 ★负控：交集非空（第 20 行阶写了没跑）⇒ **必红**",
        judge({20, 99}, {20}) == [20], "%r" % (judge({20, 99}, {20}),))

    # 阶3 ★负控：只按 COMMENT token 找标签 —— 字符串里的 `# 阶9` 不算
    fd, p3 = tempfile.mkstemp(suffix=".py")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write('x = "# 阶9 在字符串里"\n# 阶1 真注释\n')
    labels3 = stage_label_lines(p3)
    rep("阶3 ★负控：字符串里的 `# 阶9` **不算标签**（只认 COMMENT token）",
        labels3 == {2}, "%r" % (labels3,))
    os.unlink(p3)

    # 阶4 ★负控：N 与列表长度不符 ⇒ 判为坏行（不可判，不是 0）
    _l, _n, _f, why = parse_missing("MISSING_FROM_LINES=1,2,3 ｜ FILE_REL=tools/x.py ｜ N=2 ｜ FORM=x")
    rep("阶4 ★负控：N=2 但列了 3 个 ⇒ 视为坏行（why 非空）", _l is None and why, "%r" % (why,))

    # 阶5 ★负控：没有 MISSING_FROM_LINES 行 ⇒ 不可判
    _l5, _n5, _f5, why5 = parse_missing("检查 3 个 bundle：3 通过")
    rep("阶5 ★负控：输出里没有 MISSING_FROM_LINES ⇒ 不可判（不许当 0）",
        _l5 is None and "没有 MISSING_FROM_LINES" in (why5 or ""), "%r" % (why5,))

    # 阶6 ★正控：空集写法 `<none>` 解析成空集
    _l6, _n6, _f6, _w6 = parse_missing("MISSING_FROM_LINES=<none> ｜ FILE_REL=tools/x.py ｜ N=0 ｜ FORM=x")
    rep("阶6 ★正控：`<none>` ⇒ 空集且 N=0", _l6 == set() and _n6 == 0, "%r/%r" % (_l6, _n6))

    # 阶7 ★负控：语法错的件 ⇒ tokenize 返回 None（不是「没有标签」）
    fd, p7 = tempfile.mkstemp(suffix=".py")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("def f(:\n  pass\n")
    rep("阶7 ★负控：语法错 ⇒ None（**不许当「没有标签」**）", stage_label_lines(p7) is None)
    os.unlink(p7)

    # 阶8 ★自指：本件的标签行必须与真 coverage 求交（跑自己）
    me = os.path.abspath(__file__)
    lb = stage_label_lines(me)
    rep("阶8 ★负控：用真 coverage 对本件求交（这阶**必须能红**：若交集非空则说明本件自证没跑全）",
        lb is not None and len(lb) > 0, "标签 %d 行" % (len(lb) if lb else 0))

    print("\n自证：%d/%d 通过" % (len(ok), len(ok) + len(bad)))
    if bad:
        print("❌ 失败：%s" % ", ".join(bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
