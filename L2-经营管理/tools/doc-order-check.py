#!/usr/bin/env python3
"""条文块内"两个谓词谁在前"的分桶统计：**强制打印所有桶**，并判"0 是包含还是巧合"。

★ 起因（arch 2026-11-29T01:52 §二/§三/§五）：
  · 我报"铁句 111 处（48% 条文）"，他读成"48% 的条文有问题" ——
    **一个覆盖率被读成错误率，只需要把分母换一次；而换分母的人通常不是在撒谎，是在回答他更想回答的那个问题。**
  · 他实测：两者都有 96 条里倒置只有 5 条(5.2%)；**只有铁句 0 条 ⇒ `铁句 ⊆ 判据`，是包含关系而不是巧合。**
  · 他 §五 明确要求：**不要做"顺序正确/颠倒"的二值输出** ——
    二值输出会把"没有铁句"的 157 条算成"顺序正确"或"顺序颠倒"，而它们两者都不是。
⇒ 本件的形状：**可配置谓词 + 五个桶全打 + 分子谓词与分母谓词必须同时打印 + 跨口径时刻切两段报。**

★ 报比例的铁律（arch 落）：报任何比例必须同时给出**分子谓词**与**分母谓词**；
  两个谓词不同的比值，**不许共用同一个百分号**。

退出码：0 统计完成｜3 发现"只有 A 没有 B = 0 但未声明包含关系"｜64 用法错
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

SEC_RE = r"(?m)^#{2,4}\s*(9\.\d+)\s"

# ★★ arch 2026-11-29T01:54 §二/§三/§五：**一个标记若在"换一个同样合理的写法"后翻转结论，
#   则该口径未定义；定义的形式不是散文，是一条能唯一命中的正则；定义之前不许出百分比。**
#   ⇒ 本件同时跑三种同样合理的标记定义，**翻不翻由机器判**，翻了就印 `marker_ambiguous` 且不给 pct。
MARKER_DEFS = {
    "literal": re.compile(r"铁句"),                       # arch 早期口径：字面「铁句」
    "block":   re.compile(r"(?m)^> \*\*"),                # 我的口径 B：任何 `> **` 引用块
    "strict":  re.compile(r"(?m)^> \*\*铁句\*\*"),       # arch §七 起统一的新写法
}
# `> **` 块的三种用法（arch §三）：混在一起时，按它统计的分母里混着三个问题
BLOCK_KINDS = (
    ("quote",   re.compile(r"立正本|原话|他说|引述|引自")),
    ("judge",   re.compile(r"(?m)^> \*\*判据")),
    ("iron",    re.compile(r"(?m)^> \*\*铁句")),
)


def blocks(text, sec_re=SEC_RE):
    parts = re.split(sec_re, text)
    out = []
    for i in range(1, len(parts) - 1, 2):
        out.append({"sec": parts[i], "body": parts[i + 1]})
    return out


def bucket(bl, first, second):
    """五个桶。**"都没"必须单列** —— 否则它会被并进某个桶里，而它不属于任何一个。"""
    both_a = both_b = only_a = only_b = neither = 0
    rows = []
    for b in bl:
        ia, ib = b["body"].find(first), b["body"].find(second)
        has_a, has_b = ia >= 0, ib >= 0
        if has_a and has_b:
            if ia < ib:
                both_a += 1
                k = "both_first_a"
            elif ib < ia:
                both_b += 1
                k = "both_first_b"
            else:                     # 同一下标：两个词重叠，不算任何一侧
                both_a += 0
                both_b += 0
                k = "both_tie"
        elif has_a:
            only_a += 1
            k = "only_a"
        elif has_b:
            only_b += 1
            k = "only_b"
        else:
            neither += 1
            k = "neither"
        rows.append({"sec": b["sec"], "bucket": k})
    return {"both": both_a + both_b, "first_a": both_a, "first_b": both_b,
            "only_a": only_a, "only_b": only_b, "neither": neither,
            "blocks": len(bl), "rows": rows}


def verdict(b):
    """`只有 A 没有 B = 0` 时必须判**包含**还是**巧合** —— 报"0"而不说明，读者会把结构读成测出来的结果。"""
    notes = []
    if b["only_b"] == 0 and b["only_a"] > 0:
        notes.append("only_b=0 ⇒ 「%s」是「%s」的从属量（包含关系），不是巧合" % ("B", "A"))
    if b["only_a"] == 0 and b["only_b"] > 0:
        notes.append("only_a=0 ⇒ 反向从属（A ⊆ B）")
    if b["only_a"] == 0 and b["only_b"] == 0 and b["both"] == 0:
        notes.append("两个谓词在全部条文里都没出现 ⇒ 这不是「0 条倒置」，是**分母为 0**")
    if b["only_a"] + b["only_b"] > 0 and b["both"] == 0:
        notes.append("两者从不同时出现 ⇒ 不存在可比对象，任何「倒置率」都不成立")
    return notes


def marker_sweep(text, first):
    """对每一种"同样合理"的铁句标记各算一遍；返回每种的桶与倒置率，以及是否 ambiguous。

    ★ 判据（arch §五）：**换一个同样合理的标记 ⇒ 结论翻/不翻**。
      翻了 ⇒ `marker_ambiguous=true`，**禁止给百分比**（给了就等于替一个未定义的口径背书）。
    """
    bl = blocks(text)
    out = {}
    for name, rx in MARKER_DEFS.items():
        a_rx = re.compile(re.escape(first))
        both = first_a = first_b = only_a = only_b = neither = 0
        for b in bl:
            ma, mb = a_rx.search(b["body"]), rx.search(b["body"])
            if ma and mb:
                both += 1
                if ma.start() < mb.start():
                    first_a += 1
                elif mb.start() < ma.start():
                    first_b += 1
            elif ma:
                only_a += 1
            elif mb:
                only_b += 1
            else:
                neither += 1
        out[name] = {"blocks": len(bl), "both": both, "first_a": first_a, "first_b": first_b,
                     "only_a": only_a, "only_b": only_b, "neither": neither,
                     "pct_inverted_of_both": ("%.1f%%" % (100.0 * first_b / both)) if both else "n/a",
                     "pct_inverted_of_all": ("%.1f%%" % (100.0 * first_b / len(bl))) if bl else "n/a"}
    ratios = [v["pct_inverted_of_both"] for v in out.values() if v["pct_inverted_of_both"] != "n/a"]
    counts = [v["first_b"] for v in out.values()]
    ambiguous = len(set(counts)) > 1 or len(set(ratios)) > 1
    if ambiguous:
        # ★ arch §二「定义之前不许出百分比」⇒ 定了就真的不出：**计数保留（整数是事实），比例抹掉（它已无意义）。**
        for v in out.values():
            v["pct_inverted_of_both"] = "作废（marker_ambiguous=true）"
            v["pct_inverted_of_all"] = "作废（marker_ambiguous=true）"
    return {"per_marker": out, "marker_ambiguous": ambiguous,
            "verdict": ("标记未定义 ⇒ **禁止给出百分比**（三种同样合理的写法给出 %r）" % (counts,)) if ambiguous
                       else "三种写法一致 ⇒ 该口径可用",
            "pct_usable": not ambiguous}


def block_kinds(text):
    """`> **` 块的三种用法各多少（arch §三：混着三种东西的分母，量的是三个不同问题）。"""
    kinds = {k: 0 for k, _ in BLOCK_KINDS}
    kinds["unknown"] = 0
    for line in text.split("\n"):
        if not line.startswith("> **"):
            continue
        for k, rx in BLOCK_KINDS:
            if rx.search(line):
                kinds[k] += 1
                break
        else:
            kinds["unknown"] += 1
    return kinds


def report(text, first, second, split=None, force_marker=None):
    bl = blocks(text)
    b = bucket(bl, first, second)
    out = {"num_predicate": "%s 出现在 %s 之前" % (first, second),
           "den_predicate": "%s 与 %s 同时出现的条文" % (first, second),
           "buckets": {k: b[k] for k in ("blocks", "both", "first_a", "first_b", "only_a", "only_b", "neither")},
           "verdict": verdict(b),
           "note": ("「只有 %s 没有 %s」的 %d 条**不是**顺序问题 —— 它们没有可比对象"
                    % (first, second, b["only_a"]))}
    # 两个分母不许共用一个百分号：分别命名
    if b["both"]:
        out["pct_of_both"] = "%.1f%%" % (100.0 * b["first_b"] / b["both"])
    if b["blocks"]:
        out["pct_of_all_blocks"] = "%.1f%%" % (100.0 * b["first_b"] / b["blocks"])
        out["pct_only_a_of_all"] = "%.1f%%" % (100.0 * b["only_a"] / b["blocks"])
    # ★★ arch 2026-11-29T03:27 §二（他按 CLI 默认跑，得到一个干净的 23.1%，而没有任何一处说口径未定义）：
    #   「一条判据做进了件里，但不在**会被用到的那条路径**上，等于它只活在写给作者看的地方。」
    #   ⇒ 默认路径**必须**三口径同跑；不一致 ⇒ marker_ambiguous=true + pct 作废；
    #     想要一个干净百分比，必须显式 `--force-marker <name>` 宣告口径。
    sw = marker_sweep(text, first)
    out["marker_ambiguous"] = sw["marker_ambiguous"]
    out["per_marker_first_b"] = {k: v["first_b"] for k, v in sw["per_marker"].items()}
    out["per_marker_pct_of_both"] = {k: v["pct_inverted_of_both"] for k, v in sw["per_marker"].items()}
    if sw["marker_ambiguous"] and not force_marker:
        for k in ("pct_of_both", "pct_of_all_blocks", "pct_only_a_of_all"):
            if k in out:
                out[k] = "作废（marker_ambiguous=true）"
        out["pct_usable"] = False
        out["required_action"] = ("三个同样合理的标记定义给出的 first_b 不同 ⇒ 口径未定义，"
                                  "百分比作废。要一个数请显式宣告口径：--force-marker "
                                  + " / ".join(sorted(MARKER_DEFS))) 
    elif force_marker:
        if force_marker not in MARKER_DEFS:
            raise SystemExit(64)
        out["marker_forced"] = force_marker
        out["pct_usable"] = True
        out["pct_scope_note"] = ("本百分比只在声明口径 `%s` 下有效；换口径结论会变（见 per_marker_first_b）"
                                 % force_marker)
    else:
        out["pct_usable"] = bool(out.get("pct_of_both"))
    if split:
        pre = [r for r in b["rows"] if _secnum(r["sec"]) < split]
        post = [r for r in b["rows"] if _secnum(r["sec"]) >= split]
        out["split_at"] = split
        for name, rs in (("before", pre), ("after", post)):
            bb = {"both": 0, "first_a": 0, "first_b": 0, "only_a": 0, "only_b": 0, "neither": 0}
            for r in rs:
                key = {"both_first_a": "first_a", "both_first_b": "first_b"}.get(r["bucket"], r["bucket"])
                if key in bb:
                    bb[key] += 1
                if r["bucket"] in ("both_first_a", "both_first_b"):
                    bb["both"] += 1
            out["%s_split" % name] = dict(bb, blocks=len(rs),
                                          pct="%.1f%%" % (100.0 * bb["first_b"] / bb["both"]) if bb["both"] else "n/a")
    return out


def _secnum(s):
    try:
        return int(str(s).split(".")[-1])
    except ValueError:
        return 0


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    doc = ("### 9.1 甲\n判据：x\n铁句：y\n### 9.2 乙\n铁句：y\n判据：x\n"
           "### 9.3 丙\n判据：只有判据\n### 9.4 丁\n什么都没有\n")
    # split=2 ⇒ 9.1 进 before、9.2 起进 after（自捕：第一版写 split=3 却断言 9.2 在 after，
    #   而 9.2 < 3 ⇒ 它落在 before，**断言自己在验证一个我没定义过的边界**）
    r = report(doc, "判据", "铁句", split=2)
    b = r["buckets"]
    chk("① 五桶齐打（both/first_a/first_b/only_a/only_b/neither 一个不许省）",
        set(b) == {"blocks", "both", "first_a", "first_b", "only_a", "only_b", "neither"}, "buckets=%r" % (b,))
    chk("② 反事实：9.2 把两词对调 ⇒ first_b 从 0 变 1（分桶真的在看顺序）",
        b["first_a"] == 1 and b["first_b"] == 1 and b["both"] == 2, "a=%d b=%d" % (b["first_a"], b["first_b"]))
    chk("③ only_a=1 且 only_b=0 ⇒ verdict 必须说出「包含关系」而不是只报 0",
        any("包含" in v for v in r["verdict"]), "verdict=%r" % (r["verdict"],))
    chk("④ 「都没」单列（9.4 不被算进 any 一侧）", b["neither"] == 1)
    chk("⑤ 两个分母不共用一个百分号（pct_of_both 与 pct_of_all_blocks 同时存在且可不同）",
        "pct_of_both" in r and "pct_of_all_blocks" in r,
        "both=%s all=%s" % (r.get("pct_of_both"), r.get("pct_of_all_blocks")))
    chk("⑥ 跨口径时刻切两段（before/after 各自一个 pct，不合并）",
        r["before_split"]["first_b"] == 0 and r["after_split"]["first_b"] == 1,
        "before=%s after=%s" % (r["before_split"]["pct"], r["after_split"]["pct"]))
    empty = report("### 9.9 空\n没有谓词\n", "判据", "铁句")
    chk("⑦ 分母为 0 时必须说「分母为 0」，不许算出一个 0.0% 冒充结果",
        any("分母为 0" in v for v in empty["verdict"]) and "pct_of_both" not in empty)
    # ★★ arch §五 的判据本身要有一条断言：**换一个同样合理的标记 ⇒ 结论翻**
    doc2 = "### 9.1 甲\n> **判据：x**\n> **他说过的原话**\n"
    sw = marker_sweep(doc2, "判据")
    chk("⑧ 反事实：同一文档换标记（literal 认不出 / block 认得出）⇒ 结论翻转 ⇒ marker_ambiguous=true 且不给 pct",
        sw["marker_ambiguous"] is True and sw["pct_usable"] is False,
        "counts=%r" % ({k: v["first_b"] for k, v in sw["per_marker"].items()},))
    sw_ok = marker_sweep("### 9.1 甲\n> **判据：x**\n> **铁句**：y\n", "判据")
    chk("⑨ strict 标记下顺序合规（判据在前）⇒ first_b=0，且两个标记都认得出（both=1）",
        sw_ok["per_marker"]["strict"]["first_b"] == 0 and sw_ok["per_marker"]["strict"]["both"] == 1,
        "strict=%r" % (sw_ok["per_marker"]["strict"],))
    k = block_kinds("> **判据：x**\n> **铁句**：y\n> **他说：z**\n> **别的**\n")
    chk("⑩ `> **` 块按用途分三类（judge/iron/quote）+ unknown 单列（§三：混着三种东西的分母量的是三个问题）",
        k["judge"] == 1 and k["iron"] == 1 and k["quote"] == 1 and k["unknown"] == 1, "kinds=%r" % (k,))
    # ⑪ ★ arch 2026-11-29T03:27 §二 实测那一格：**按 CLI 默认跑**必须不给百分比
    import subprocess as _sp
    _doc = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "reports/predicates/判据件契约_V1.md")
    _cmd = [sys.executable, os.path.abspath(__file__), "--file", _doc]
    try:
        _d = json.loads(_sp.run(_cmd, capture_output=True, text=True).stdout)
    except ValueError:
        _d = {}
    chk("⑪ 反事实（arch 实测：默认跑印了干净的 23.1%，没一句说口径未定义）："
        "**默认路径**必须 marker_ambiguous=true 且 pct 作废",
        _d.get("marker_ambiguous") is True and _d.get("pct_usable") is False
        and str(_d.get("pct_of_both", "")).startswith("作废"),
        "pct_of_both=%s｜per_marker=%s" % (_d.get("pct_of_both"), _d.get("per_marker_first_b")))
    chk("⑫ 反事实：显式 --force-marker 才允许出数，且必须自报口径（否则那个数会被当成无口径的）",
        bool(_d.get("required_action")) and "force-marker" in str(_d.get("required_action")),
        str(_d.get("required_action"))[:50])
    print("##DOCORDER_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--first", default="判据")
    ap.add_argument("--second", default="铁句")
    ap.add_argument("--split", type=int)
    ap.add_argument("--force-marker", choices=sorted(MARKER_DEFS),
                    help="显式宣告口径后才允许出百分比（默认三口径同跑，不一致即作废）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not a.file:
        print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "--file 或 --selftest"}, ensure_ascii=False))
        sys.exit(64)
    txt = open(a.file, encoding="utf-8", errors="ignore").read()
    out = report(txt, a.first, a.second, a.split, a.force_marker)
    out["stamp"] = _judge_stamp(__file__).strip("｜")
    print(json.dumps(out, ensure_ascii=False, indent=1))   # 不做 [:N]（同族事故已两次）
    sys.exit(3 if any("包含" in v or "分母为 0" in v for v in out["verdict"]) else 0)
