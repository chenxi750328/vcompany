#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""claim-strength-lint — 结论强度与分母是否匹配（陈方思 2026-12-08 ③ 的可扫版本）

问题（同一族错误的第三次变形）：
  1) 单样本定性        —— 一次采样推出"线路慢"
  2) 空值冒充合格      —— 格子在但恒为 0
  3) 分母与结论强度不匹配 —— n=6 断"两者无差别"（Fisher p=1.0，实际需要每组 ~105 次）

本 lint 只查第 3 类的**形式侧面**：凡句子里出现否定/无差别类结论词，
句内必须带可复算的量（分母、n=、次数、样本、CI、p 值）。找不到就打红。
它判不了统计对错，只保证"下否定结论的人必须先把分母写出来"。

用法：
  python3 tools/claim-strength-lint.py <文件或目录> [...]      # 默认人读输出
  python3 tools/claim-strength-lint.py --json <path>
  python3 tools/claim-strength-lint.py --selftest              # 判据自证（正反两面）
  python3 tools/claim-strength-lint.py --gate <path>           # 有命中 ⇒ rc=1

范围声明：只扫文本层（.md/.txt/.jsonl/.json 里的字符串），不看代码语义；
带 `<!-- claim-lint: off -->` 的行跳过（给引用原文用，别拿它当免检牌）。
"""
import argparse
import json
import os
import re
import sys

# 否定/无差别类结论词。2026-12-08 陈方思用 13 句真实形状回测：原表召回 2/9，
# 漏的 7 句全部是下面补进来的（不输/不靠谱/没问题/从未/均未/不存在/一样）。
NEG_WORDS = [
    "不是", "没有", "无差别", "无关", "不成立", "测不出来", "不可区分", "不支持",
    "不输", "不靠谱", "没问题", "没差别", "从未", "均未", "不存在", "无风险", "零故障",
]
# 被测量的量：没有它就不是统计命题，而是定义性/事实性否定（"目录不存在"、"不是 id 校验"）。
# 2026-12-08 陈方思在 4 份真实文档上测出精确率 0（否定句 100% 全红），根因就是缺这一层。
MEASURED_WORDS = [
    "成功率", "通过率", "失败率", "命中率", "可用率", "准确率", "覆盖率", "误报率",
    "延迟", "耗时", "性能", "速度", "快", "慢", "稳定", "可靠", "差别", "一样", "相同",
    "条数", "坏项", "数量", "占比", "比例", "百分比", "次数", "频率", "开销", "成本",
    # 2026-12-08 陈方思 13 句里这几条是"发生次数/风险/样本"类量，补进来才召回得到；
    # 代价是要在真实文档上复核误报（见同批负向测试）。
    "失败", "复现", "风险", "样本",
]
# 比率性结论：说"稳/可靠/一样/不输"要的是比例证据，k/n 单独不算（存在性 ≠ 稳定性）
RATIO_WORDS = ["稳定", "可靠", "一样", "相同", "不输", "没问题", "不靠谱", "无风险", "从不失败", "从不报错", "无差异"]
# 句内出现这些 ⇒ 视为"分母/样本量已给出"
# 强证据：说了分母是什么（n=、分母、共 N 个、p 值、CI）
STRONG_EVIDENCE = re.compile(
    r"(n\s*=\s*\d+|分母|共\s*\d+\s*[个次组]|p\s*[=<>]\s*0?\.\d+|CI|置信区间|McNemar|Fisher)"
)
# 弱证据：只给了比例/次数，没交代分母 —— 单独不构成"配得上否定结论"的证据
WEAK_EVIDENCE = re.compile(r"(\d+\s*/\s*\d+|\d+\s*[次组]|\d+%)")
SENT_SPLIT = re.compile(r"[。；;！!？?\n]+")


CONCL_HEAD = re.compile(r"^#{1,4}\s*(0\s*)?(今日)?结论|^#{1,4}\s*结论|结论汇总|小结")


def _sentences(text, scope="all"):
    """scope=all 扫全文；scope=conclusion 只扫结论段与 [claim] 标记行。

    豁免行数记在 _sentences.exempt（本函数没有 scan() 的 out，不能直接加）。
    """
    skip_next = False
    n_exempt = 0
    for line_no, raw in enumerate(text.splitlines(), 1):
        stripped = raw.strip()
        # 块式豁免：单独一行 `<!-- claim-lint: off -->` 豁免**下一行**（引用原文用），
        # 行内标记则豁免本行。2026-12-08 陈方思夹具指出只有行内生效，补上块式。
        if skip_next:
            skip_next = False
            n_exempt += 1
            continue
        if stripped in ("<!-- claim-lint: off -->", "<!--claim-lint: off-->"):
            skip_next = True
            continue
        if "claim-lint: off" in raw:
            n_exempt += 1
            continue
        if scope == "conclusion":
            in_concl = _sentences.__dict__.get("in_concl", False)
            if CONCL_HEAD.search(stripped):
                _sentences.__dict__["in_concl"] = True
                _sentences.__dict__["base_level"] = len(stripped) - len(stripped.lstrip("#"))
                in_concl = True
            elif stripped.startswith("#"):
                lvl = len(stripped) - len(stripped.lstrip("#"))
                if _sentences.__dict__.get("in_concl") and lvl <= _sentences.__dict__.get("base_level", 2):
                    _sentences.__dict__["in_concl"] = False
                    in_concl = False
            if not in_concl and not stripped.startswith("[claim]"):
                continue
        for s in SENT_SPLIT.split(raw):
            s = s.strip()
            if s:
                yield line_no, s
    _sentences.exempt = n_exempt


CODE_ROW = re.compile(r"(^\s*\||`|==|=>|⇒\s*`|\|\s*$)")
TABLE_ROW = re.compile(r"(^\s*\|.*\|\s*$)")


def _classify(s):
    """单句判定，scan() 与 scan_text() 共用——两份逻辑漂移过一次，不再允许。"""
    # 代码行/表格行/规则定义行不是散文结论：实测 4/5 剩余误报都长这样（含 |、==、⇒、`）。
    # 陈方思 2026-12-08：豁免不得吃掉行内比较结论。「| 两模型无差异 |」仍要查分母。
    # 表格行里的否定结论与散文同判：白名单曾只列 5 个词，「| SDK | 没问题 |」等 12 种被整行跳过。
    # 只放宽表格行；带反引号/==/⇒` 的行多是在引用规则或夹具原文，放宽后实测新增 4 红全是假红。
    neg_words = NEG_WORDS + ["无差异", "一样"] if TABLE_ROW.search(s) else ("无差异", "无差别", "没差别", "不输", "一样")
    if CODE_ROW.search(s) and not any(w in s for w in neg_words):
        return "skip"
    if sum(1 for w in NEG_WORDS + RATIO_WORDS if w in s) >= 3:
        return "skip"          # 词表枚举/元描述，不是在下结论
    has_neg = any(w in s for w in NEG_WORDS)
    has_ratio = any(w in s for w in RATIO_WORDS)
    if not has_neg and not has_ratio:
        return "skip"
    # 统计命题的必要条件：句子里得有"被测量的量"。缺它就只是定义/事实否定，不报。
    # 比较词本身就是"量的比较"（不输/一样/稳定/可靠…），算作有被测量的量
    if not (any(w in s for w in MEASURED_WORDS) or has_ratio):
        return "skip"
    has_strong = bool(STRONG_EVIDENCE.search(s))
    has_weak = bool(WEAK_EVIDENCE.search(s))
    if not has_strong and not has_weak:
        return "red"
    if not has_strong and has_ratio:
        return "red_ratio"
    if not has_strong:
        return "warn"
    return "pass"


def scan(paths, scope="all"):
    out = {"neg_sentences": [], "flagged": [], "warned": [], "sentences": 0, "files": 0,
           "unreadable": [], "exempt": 0}
    for p in paths:
        files = []
        if os.path.isdir(p):
            for root, _, fs in os.walk(p):
                for f in fs:
                    if f.endswith((".md", ".txt", ".jsonl", ".json")):
                        files.append(os.path.join(root, f))
        else:
            files.append(p)
        for fp in sorted(files):
            out["files"] += 1
            try:
                text = open(fp, encoding="utf-8", errors="ignore").read()
            except Exception as e:
                out["unreadable"].append("%s: %s" % (fp, str(e)[:60]))
                continue
            for line_no, s in _sentences(text, scope):
                out["sentences"] += 1
                kind = _classify(s)
                if kind == "skip":
                    continue
                row = {"file": fp, "line": line_no, "text": s[:120]}
                out["neg_sentences"].append(row)
                if kind == "red":
                    out["flagged"].append(row)
                elif kind == "red_ratio":
                    out["flagged"].append(dict(row, why="比率性结论只有 k/n 或百分比，缺分母/CI/p"))
                elif kind == "warn":
                    out["warned"].append(dict(row, why="只给了次数/比例，没交代分母（存在性命题可接受，比例命题不够）"))
            out["exempt"] += getattr(_sentences, "exempt", 0)
    return out


def _selftest():
    ok = bad = 0

    def case(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ " + name)
        else:
            bad += 1
            print("❌ " + name + (("  ← " + detail) if detail else ""))

    import tempfile
    d = tempfile.mkdtemp()
    # 一阶：真阳性——否定结论不带分母，必须被打红
    f1 = os.path.join(d, "bad.md")
    open(f1, "w", encoding="utf-8").write("版本不是决定因素。\n两者没有差别。\n")
    r = scan([f1])
    # 「版本不是决定因素」是定义句，没有被测量的量，按陈方思 ③ 不报。
    # 「两者没有差别」有量（差别），无分母，必须红。
    case("一阶 正控：『两者没有差别』（有量、无分母）被打红；定义句不报", len(r["flagged"]) == 1, str(r["flagged"]))

    # 二阶：真阴性——否定结论带分母/统计量，不得误报
    f2 = os.path.join(d, "good.md")
    open(f2, "w", encoding="utf-8").write(
        "n=6/6 组；Fisher p=1.0；95%CI 33%(10~70) vs 17%(3~56) ⇒ 本轮不可判，不是无差别。\n"
    )
    r2 = scan([f2])
    case("二阶 负控：带 n=/p=/CI 的否定结论不报", len(r2["flagged"]) == 0, str(r2["flagged"]))

    # 三阶：边界——"测不出来"是正确措辞，但没有分母也该提醒
    f3 = os.path.join(d, "edge.md")
    open(f3, "w", encoding="utf-8").write("测不出来。\n")
    r3 = scan([f3])
    # 单独「测不出来」没有被测量的量，不报；「测不出来，需要更多样本」才红（夹具 FALSE_GREEN）。
    case("三阶 边界：单独『测不出来』无被测量的量，不报", len(r3["flagged"]) == 0, str(r3["flagged"]))

    # 四阶：豁免标记
    f4 = os.path.join(d, "skip.md")
    open(f4, "w", encoding="utf-8").write("<!-- claim-lint: off --> 原文引用：我认为没有差别。\n")
    r4 = scan([f4])
    case("四阶 豁免：claim-lint: off 行跳过", len(r4["flagged"]) == 0, str(r4["flagged"]))

    print("-" * 60)
    print("判据断言：✅ %d ❌ %d" % (ok, bad))
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--scope", choices=["all", "conclusion"], default="all",
                    help="all=全文（默认）；conclusion=只扫结论段与 [claim] 行，精确率更高")
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--gate-strict", action="store_true", help="黄档（只有比例无分母）也算失败")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    if not a.paths:
        print("用法：claim-strength-lint.py <文件或目录> [...] ｜ --selftest", file=sys.stderr)
        return 2
    r = scan(a.paths, a.scope)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
    else:
        def cell(n, label, zero_note):
            return "%s=%d%s" % (label, n, ("（%s）" % zero_note) if n == 0 else "")
        print("四格：%s｜%s｜**%s**｜%s｜分母：扫描文件=%d 解析失败=%d"
              % (cell(r["sentences"], "句子", "本次范围内没有可判句子"),
                 cell(len(r["neg_sentences"]), "含结论", "本次没有出现结论句——不是没问题，是没东西可查"),
                 cell(len(r["flagged"]), "缺分母被打红", "所有结论句都带了分母"),
                 cell(len(r["warned"]), "只有比例无分母(黄)", "没有只给比例的结论句"),
                 r["files"], len(r["unreadable"])))
        if r.get("exempt"):
            print("  豁免行=%d（引用/元描述用；持续升高说明有人拿它当免检牌）" % r["exempt"])
        for x in r["flagged"]:
            print("  ✗ %s:%d %s" % (x["file"], x["line"], x["text"]))
        for x in r["warned"]:
            print("  ⚠ %s:%d %s  ← %s" % (x["file"], x["line"], x["text"], x.get("why", "")))
        for x in r["unreadable"]:
            print("  ⚠ 读不了:", x)
    if a.gate_strict:
        return 1 if (r["flagged"] or r["warned"]) else 0
    if a.gate:
        return 1 if r["flagged"] else 0
    return 0


if __name__ == "__main__":
    sys.exit(main())


def scan_text(text):
    """给外部调用（如 ag-chat --check-claims）用的单文本扫描入口。"""
    out = {"neg_sentences": [], "flagged": [], "warned": [], "sentences": 0, "files": 0, "unreadable": []}
    for line_no, s in _sentences(text):
        out["sentences"] += 1
        kind = _classify(s)
        if kind == "skip":
            continue
        row = {"file": "<text>", "line": line_no, "text": s[:120]}
        out["neg_sentences"].append(row)
        if kind == "red":
            out["flagged"].append(row)
        elif kind == "red_ratio":
            out["flagged"].append(dict(row, why="比率性结论只有 k/n 或百分比，缺分母/CI/p"))
        elif kind == "warn":
            out["warned"].append(dict(row, why="只给了次数/比例，没交代分母"))
    return out
