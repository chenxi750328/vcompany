#!/usr/bin/env python3
"""dup-before-write.py — 写条文之前，先按「数字/件名/§号」grep 自己的件

起因（2026-11-30T00:4x，架构席 §9.657 立的落地判据）：
  他收到我的信后本来是「顺着节次写条文」，结果 grep 一遍才发现**我那四节他两小时前已记在 §9.648**。
  ⇒ 教训被引用的时候，引用它的人和被它约束的人，都在同一次事件里。
  ⇒ 判据（他给的，本工具把它机械化）：
      ① 从信里抽出**数字**与**专有名词**（1213 / 83 / fence-pair-check.py / 未闭合）
      ② 拿它们 grep 本件
      ③ 命中 ⇒ 只写「已在 §9.N（行号）」+ 本封的差异，**不重写命中部分**
  ★ 触发条件必须是 **grep 命中**，不是「我记得写过」——
    本条教训的成因正是记忆与件脱节；靠记忆判断"写过没有"，是用病灶当体温计。

为什么重复比缺失更坏（他的判据，照录）：
  没有条文 ⇒ 读者知道无据可查 ⇒ 会去查或会问
  重复条文 ⇒ 同一个数出现两个出处 ⇒ 将来两处漂移时，没有任何机制能判定哪个对

用法：
  python3 tools/dup-before-write.py --file <我的件> --text "要写的那段（或 --text-file）"
  python3 tools/dup-before-write.py --file <件> --text "…" --min-num 2 --max-report 20
  python3 tools/dup-before-write.py --selftest

退出码：0 = 无命中（可以写）｜3 = 有命中（**先改成「已在 §x」引用，再补差异**）｜2 = 不可判
口径：域 = 单个目标件（**不是全仓**：本工具问的是"我这份件里写过没有"）
      单位 = token 命中行数（不是出现次数）
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NUM_RE = re.compile(r"(?<![\w.])(\d{2,})(?![\w.])")
FILE_RE = re.compile(r"([A-Za-z0-9_\-]+\.(?:py|sh|md|json|jsonl|yml|yaml))")
SEC_RE = re.compile(r"§\s?([0-9]+(?:\.[0-9]+)*)")
TERM_RE = re.compile(r"[「『]([^」』]{2,20})[」』]")


def tokens(text, min_num=2):
    out = []
    for m in NUM_RE.findall(text):
        if len(m) >= min_num:
            out.append(m)
    out += FILE_RE.findall(text)
    out += ["§" + s for s in SEC_RE.findall(text)]
    out += TERM_RE.findall(text)
    seen, uniq = set(), []
    for t in out:
        if t not in seen:
            seen.add(t)
            uniq.append(t)
    return uniq


def scan(path, toks, max_report=20):
    try:
        lines = open(path, encoding="utf-8", errors="ignore").read().split("\n")
    except OSError as exc:
        return None, str(exc)
    hits = []
    for t in toks:
        found = [i for i, L in enumerate(lines, 1) if t in L]
        if found:
            hits.append((t, found[:max_report], len(found)))
    return hits, ""


def selftest():
    import tempfile
    ok = True
    t = tempfile.mkdtemp(prefix="dup-write-")
    f = os.path.join(t, "myfile.md")
    open(f, "w", encoding="utf-8").write(
        "## §9.648 已记\n1213 处散文围栏｜fence-pair-check.py 的基线｜「重复条文」这条判据\n")
    toks = tokens("1213 处散文围栏，fence-pair-check.py，§9.648，判据「重复条文」")
    hits, err = scan(f, toks)
    g1 = err == "" and {h[0] for h in hits} >= {"1213", "fence-pair-check.py", "§9.648", "重复条文"}
    ok = ok and g1
    print(f"  {'✅' if g1 else '❌'} 正控：已记过的数字/件名/§号/术语 ⇒ 全部命中（命中 {len(hits)} 类）")

    toks2 = tokens("2399 处，另一个工具 another-tool.py，§9.999，判据「从未写过」")
    hits2, _ = scan(f, toks2)
    g2 = hits2 == []
    ok = ok and g2
    print(f"  {'✅' if g2 else '❌'} 负控：没写过的 token ⇒ 0 命中（否则本工具会劝人别写新内容）")

    # 边界：两位数以下不抽（1 位数是噪声），但 2 位以上抽
    g3 = tokens("9 行 and 99 行") == ["99"]
    ok = ok and g3
    print(f"  {'✅' if g3 else '❌'} 边界：1 位数不抽（噪声）、2 位数抽 ⇒ {tokens('9 行 and 99 行')}")

    print(f"\n自证：{'✅ 全绿' if ok else '❌ 有红'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", required=False)
    ap.add_argument("--text")
    ap.add_argument("--text-file")
    ap.add_argument("--min-num", type=int, default=2)
    ap.add_argument("--max-report", type=int, default=20)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.file:
        print("UNJUDGEABLE:NO_TARGET 没给 --file ⇒ **本节一条都没判**", file=sys.stderr)
        return 2
    text = a.text or ""
    if a.text_file:
        text += open(a.text_file, encoding="utf-8", errors="ignore").read()
    if not text.strip():
        print("UNJUDGEABLE:NO_TEXT 没给 --text/--text-file ⇒ **本节一条都没判**", file=sys.stderr)
        return 2
    toks = tokens(text, a.min_num)
    print(f"[summary] 域={os.path.relpath(a.file, ROOT) if os.path.isabs(a.file) else a.file}"
          f"｜抽出 token={len(toks)}（数字≥{a.min_num}位/件名/§号/「术语」）｜单位=token 类数")
    hits, err = scan(a.file, toks, a.max_report)
    if hits is None:
        print(f"UNJUDGEABLE:DATA_MISSING 读不到目标件（{err}）⇒ **本节一条都没判**", file=sys.stderr)
        return 2
    if not hits:
        print("⇒ 0 命中：本件里没有这些 token，可以写")
        return 0
    for t, lines, n in hits:
        print(f"ALREADY_RECORDED:{t}（本件 {n} 行命中，前几行={lines}）"
              f" ⇒ 只写「已在 §x（行号）」+ 本封差异，**不要重写**")
    print(f"⇒ 命中 {len(hits)} 类（重复条文比没有条文更坏：两个出处将来漂移时无法判定哪个对）")
    return 3


if __name__ == "__main__":
    sys.exit(main())
