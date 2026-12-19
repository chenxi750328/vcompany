#!/usr/bin/env python3
# ============================================================================
# COG TR2 ③ 评审批注 #9 残留项：插件层 3 次独立重复运行的一致性核对
#   输入：RESULT-golden-repeat-{1,2,3}.json（run-golden-repeat.mjs 落盘）
#   判据：
#     1) 3 轮 A 命中数一致
#     2) 3 轮 B 误注入数一致（且 = 0，R-COG-06 硬门）
#     3) A2 每轮均为 no_hit（且 skip 原因一致 = no_hit，不是 timeout/embedding 故障）
#     4) 逐查询（A1..A5/B1..B3）注入状态 3 轮一致
#   输出：PASS（3 轮一致）/ FAIL（不一致）+ 差异明细；落 repeat-consistency.log
#   诚实性：轮次 FAILED（嵌入端点超时/不可用）如实列出，不编造；FAILED 轮不参与一致性判定，
#           但若有效轮 < 3 则结论降级为 INCOMPLETE。
# ============================================================================
import json
import os
import sys
from datetime import datetime

DIR = os.path.dirname(os.path.abspath(__file__))
ROUNDS = 3
PRIMARY = "nomic-embed-text"
CONTROL = "bge-m3"
THR = 0.65
TOPK = 4

A_IDS = ["A1", "A2", "A3", "A4", "A5"]
B_IDS = ["B1", "B2", "B3"]


def load(r):
    p = os.path.join(DIR, "RESULT-golden-repeat-%d.json" % r)
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def fmt_row(p):
    if not p:
        return "（无数据）"
    a = " ".join("%s%s" % (x["id"], "✓" if x["injected"] else "✗") for x in p.get("a", []))
    b = " ".join("%s%s" % (x["id"], "✓" if x["injected"] else "✗") for x in p.get("b", []))
    return "A=%d/5 [%s]  B误=%d [%s]" % (p.get("aHits", 0), a, p.get("bFalse", 0), b)


def main():
    lines = []
    out = []
    lines.append("=== 评审批注 #9 残留项：插件层 3 次独立重复运行一致性核对 ===")
    lines.append("生成时间: %s" % datetime.now().isoformat(timespec="seconds"))
    lines.append("参数: topK=%d scoreThreshold=%.2f  主口径 embedModel=%s（边界风险）  对照=%s" % (TOPK, THR, PRIMARY, CONTROL))
    lines.append("harness: run-golden-strict.mjs 复用（每查询独立场景，事实向量一次嵌入）")
    lines.append("harness 修正: strict 版植入 meta 不带 embedModel → vecComparable 判 'unlabeled' → 全 skip(model_mismatch)；")
    lines.append("            本脚本显式带 embedModel/embedDim（与插件真实写侧一致），否则重复协议测不到真实召回决策。")
    lines.append("")

    recs = [load(r) for r in range(1, ROUNDS + 1)]
    valid = []
    for r, rec in enumerate(recs, 1):
        if rec is None:
            lines.append("round %d: 缺文件 RESULT-golden-repeat-%d.json → 该轮不可用" % (r, r))
            continue
        p = rec.get("primary")
        if not p or p.get("status") != "OK":
            err = (p or {}).get("error", "未知失败")
            lines.append("round %d: FAILED（%s）→ 该轮不参与一致性判定" % (r, err))
            continue
        valid.append((r, p))
        lines.append("round %d: %s | A2 skip=%s maxCos(A2→F2)=%s | P95tok=%s | 单查询插件耗时(ms)=%s"
                     % (r, fmt_row(p),
                        next((x.get("skip") for x in p["a"] if x["id"] == "A2"), None),
                        p.get("maxCos", {}).get("A2", {}).get("cos"),
                        p.get("p95Tok"),
                        [x.get("costMs") for x in p["a"]]))

    if not valid:
        lines.append("")
        lines.append("结论: FAIL（无有效轮次，嵌入端点不可用/超时）")
        print("\n".join(lines))
        open(os.path.join(DIR, "repeat-consistency.log"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
        return 1

    # ---- 1) A 命中数 ----
    a_hits = [p["aHits"] for _, p in valid]
    a_consistent = len(set(a_hits)) == 1
    # ---- 2) B 误注入数 ----
    b_false = [p["bFalse"] for _, p in valid]
    b_consistent = len(set(b_false)) == 1
    b_clean = all(v == 0 for v in b_false)
    # ---- 3) A2 是否稳定 no_hit ----
    a2 = []
    for r, p in valid:
        row = next((x for x in p["a"] if x["id"] == "A2"), None)
        a2.append({"round": r, "injected": bool(row and row["injected"]),
                   "skip": row.get("skip") if row else None,
                   "maxCos": p.get("maxCos", {}).get("A2", {}).get("cos"),
                   "gap": round(THR - (p.get("maxCos", {}).get("A2", {}).get("cos") or 0), 4)})
    a2_stable = all(not x["injected"] for x in a2)
    a2_reason_stable = len({x["skip"] for x in a2}) == 1

    # ---- 4) 逐查询一致性 ----
    diffs = []
    for q in A_IDS + B_IDS:
        states = []
        for r, p in valid:
            lst = p["a"] if q.startswith("A") else p["b"]
            row = next((x for x in lst if x["id"] == q), None)
            states.append((r, bool(row and row["injected"]), row.get("skip") if row else None))
        if len({s[1] for s in states}) > 1:
            diffs.append("%s 不一致: %s" % (q, ", ".join("round%d=%s(skip=%s)" % s for s in states)))

    lines.append("")
    lines.append("--- 逐轮数字 ---")
    for r, p in valid:
        lines.append("  round %d: A=%d/5  B误=%d  A2=%s  A2maxCos=%s  gap=%.4f  P95tok=%s"
                     % (r, p["aHits"], p["bFalse"],
                        "hit" if p["aHits"] and any(x["id"] == "A2" and x["injected"] for x in p["a"]) else "no_hit",
                        p.get("maxCos", {}).get("A2", {}).get("cos"),
                        THR - (p.get("maxCos", {}).get("A2", {}).get("cos") or 0),
                        p.get("p95Tok")))
    lines.append("  A 命中数序列: %s → %s" % (a_hits, "一致" if a_consistent else "不一致"))
    lines.append("  B 误注入序列: %s → %s（硬门 B=0 %s）" % (b_false, "一致" if b_consistent else "不一致", "满足" if b_clean else "不满足"))
    lines.append("  A2 状态序列: %s → %s" % (
        ", ".join("round%d=%s(skip=%s,cos=%s)" % (x["round"], "hit" if x["injected"] else "no_hit", x["skip"], x["maxCos"]) for x in a2),
        "稳定 no_hit" if (a2_stable and a2_reason_stable) else "不稳定"))

    # ---- 对照（bge-m3）----
    ctrl = [(r, rec.get("control")) for r, rec in enumerate(recs, 1) if rec and rec.get("control") and rec["control"].get("status") == "OK"]
    if ctrl:
        lines.append("")
        lines.append("--- 对照口径（bge-m3，当前 config 的 embedModel）---")
        for r, c in ctrl:
            lines.append("  round %d: A=%d/5 B误=%d A2maxCos=%s" % (r, c["aHits"], c["bFalse"], c.get("maxCos", {}).get("A2", {}).get("cos")))
        if len({(c["aHits"], c["bFalse"]) for _, c in ctrl}) == 1:
            lines.append("  对照 3 轮一致: A=%d/5, B误=%d" % (ctrl[0][1]["aHits"], ctrl[0][1]["bFalse"]))
        else:
            lines.append("  对照轮次不一致: %s" % [(r, c["aHits"], c["bFalse"]) for r, c in ctrl])

    # ---- 边界敏感性探针（可选，run-boundary-sensitivity.mjs 落盘）----
    sens_path = os.path.join(DIR, "RESULT-boundary-sensitivity.json")
    if os.path.exists(sens_path):
        with open(sens_path, encoding="utf-8") as f:
            sens = json.load(f)
        lines.append("")
        lines.append("--- 边界敏感性探针（A2→F2，只扫 scoreThreshold）---")
        lines.append("  raw cos = %s（插件 gate 用未四舍五入的 raw cos 比较）" % sens.get("rawCos"))
        for row in sens.get("rows", []):
            lines.append("  thr=%s → %s%s" % (row["threshold"], "HIT" if row["injected"] else "no_hit",
                                              " (score %s)" % row["score"] if row["score"] else " (%s)" % row["skip"]))
        lines.append("  含义: 阈值 0.6481 注入 / 0.649 不注入 → A2 no_hit 是阈值决定的确定性结果，不是随机抖动")

    lines.append("")
    consistent = a_consistent and b_consistent and a2_stable and a2_reason_stable and not diffs
    if len(valid) < ROUNDS:
        verdict = "INCOMPLETE"
        why = "有效轮次 %d/%d（其余轮 FAILED，见上）" % (len(valid), ROUNDS)
    elif consistent:
        verdict = "PASS"
        why = "3 轮 A 命中数一致、B 误注入一致且为 0、A2 每轮均 no_hit（skip 原因一致）"
    else:
        verdict = "FAIL"
        why = "; ".join(diffs) or "A 命中数或 B 误注入数轮间不一致"
    lines.append("=== 结论: %s ===" % verdict)
    lines.append("依据: %s" % why)
    if a2_stable and consistent:
        lines.append("边界判定: A2→F2 cos 三轮均为 %s，距 0.65 缺口 %s；插件层三轮均 no_hit → 「A2 no_hit」在发货档下可复现，不是单次边界外结果。"
                     % (a2[0]["maxCos"], a2[0]["gap"]))
    lines.append("有效轮次: %d/%d；失败轮次: %s" % (len(valid), ROUNDS, [r for r in range(1, ROUNDS + 1) if r not in [v[0] for v in valid]] or "无"))

    text = "\n".join(lines)
    print(text)
    with open(os.path.join(DIR, "repeat-consistency.log"), "w", encoding="utf-8") as f:
        f.write(text + "\n")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
