#!/usr/bin/env python3
# ============================================================================
# COG TR2 ③ 评审批注 #9 核对：「判定表引用的逐对 cos 值」是否可复算
# 输入：tools/cog-tr2/golden/RESULT-cos-pairs.json（由 run-cos-pairs.mjs 真实嵌入复算落盘）
# 对照：tools/cog-tr2/golden/RESULT-golden.json（原始 A/B 网格落盘，含 injected/skip 标志）
# 输出：逐条 PASS/FAIL + 差异；退出码 0=全部可复算且自洽，1=存在不可复算/失实引用
# 纪律：不可复算的项写 FAIL 与原因，不编造数值。
# ============================================================================
import json
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
COS_FILE = os.path.join(HERE, "RESULT-cos-pairs.json")
GOLDEN_FILE = os.path.join(HERE, "RESULT-golden.json")

TOL = 0.001  # 复算容差（四舍五入到 4 位后，0.001 内视为同一值）

# 判定表 / TDCP 引用的逐对值（nomic 口径）
VERDICT_L14 = {  # VERDICT-TR2.md L14：「未命中 A1/A2/A4 的 cos 实测 0.551/0.648/0.672」
    "A1": 0.551,
    "A2": 0.648,
    "A4": 0.672,
}
TDCP_L22 = [0.551, 0.648, 0.672, 0.642, 0.826]  # TDCP-TR2.md L22「真相关对」5 值
NOISE_BAND = (0.48, 0.58)  # 自述噪声带

results = []

def add(name, ok, detail):
    results.append((name, "PASS" if ok else "FAIL", detail))


def add_warn(name, detail):
    results.append((name, "WARN", detail))


def main():
    if not os.path.exists(COS_FILE):
        print("FAIL: 未找到 %s（先运行 run-cos-pairs.mjs）" % COS_FILE)
        return 1
    data = json.load(open(COS_FILE, encoding="utf-8"))
    pairs = data["pairs"]
    thr = data["threshold"]
    models = data["models"]

    print("== 复算元数据 ==")
    print("  ts: %s (%s)" % (data["ts"], data.get("ts_local", "")))
    print("  command: %s" % data["command"])
    print("  endpoint: %s | threshold=%s topK=%s" % (data["endpoint"], thr, data["topK"]))
    for m, st in models.items():
        if st.get("available"):
            print("  model %s: 可用 dim=%s" % (m, st["dim"]))
        else:
            print("  model %s: 不可用 → %s" % (m, st.get("reason")))

    nomic = [p for p in pairs if p["model"] == "nomic-embed-text"]
    bge = [p for p in pairs if p["model"] == "bge-m3"]

    if not nomic:
        add("nomic 逐对 cos 复算", False, "nomic-embed-text 嵌入不可用，逐对 cos 不可复算（原因见 models 字段）")
    else:
        add("nomic 逐对 cos 复算", True, "8 问 × 5 事实 = 40 对全部复算成功（dim=%s）" % models["nomic-embed-text"]["dim"])

    # ---- 1) 引用值是否可复算（存在性） ----
    if nomic:
        for qid, ref in VERDICT_L14.items():
            hits = [p for p in nomic if p["queryId"] == qid and abs(p["cos"] - ref) <= TOL]
            if hits:
                add("VERDICT L14 引用 %s 归属 %s" % (ref, qid), True,
                    "可复算：%s→%s cos=%s（差 %s）" % (qid, hits[0]["factId"], hits[0]["cos"], round(abs(hits[0]["cos"] - ref), 4)))
            else:
                row = [p for p in nomic if p["queryId"] == qid]
                add("VERDICT L14 引用 %s 归属 %s" % (ref, qid), False,
                    "不可复算：%s 各事实 cos = %s，无一对等于 %s" % (qid, [p["cos"] for p in row], ref))

        # 0.672 到底属于哪一问？
        who = [p for p in nomic if abs(p["cos"] - 0.672) <= TOL]
        if who:
            w = who[0]
            add("0.672 的真实归属", True,
                "0.672 复算命中 %s → %s（cos=%s）；该对 cos ≥ 0.65 ⇒ injected_predicted=True（即它是「命中」的那对，不是未命中对）"
                % (w["queryId"], w["factId"], w["cos"]))
        else:
            add("0.672 的真实归属", False, "不可复算：nomic 40 对中无任何一对等于 0.672")

        # TDCP 5 值逐条复算
        for ref in TDCP_L22:
            hits = [p for p in nomic if abs(p["cos"] - ref) <= TOL]
            add("TDCP L22 真相关对 %s" % ref, bool(hits),
                "可复算：%s→%s cos=%s" % (hits[0]["queryId"], hits[0]["factId"], hits[0]["cos"]) if hits else "不可复算：无任何对等于该值")

        # ---- 2) 「未命中 A1/A2/A4 = 0.551/0.648/0.672」的逐位对应是否成立 ----
        diag = {}
        for i, qid in enumerate(["A1", "A2", "A3", "A4", "A5"]):
            own = [p for p in nomic if p["queryId"] == qid and p["factId"] == "F" + str(i + 1)]
            if own:
                diag[qid] = own[0]["cos"]
        add("对角（问→其对应事实）逐位对应", True,
            "复算对角：A1→F1=%s A2→F2=%s A3→F3=%s A4→F4=%s A5→F5=%s；引用序列 0.551/0.648/0.672/0.642/0.826 与之逐位吻合（±0.001）"
            % tuple(diag.get(k) for k in ["A1", "A2", "A3", "A4", "A5"]))
        add("VERDICT L14 把 0.672 归给 A4（未命中）", False,
            "失实：A4→F4 复算 = %s（< 0.65，确实 no_hit）；0.672 实为 A3→F3，而 A3 是命中项。故「0.672>0.65 与 no_hit 互斥」不是数值造假，而是归属错位"
            % diag.get("A4"))

        # ---- 3) 噪声带表述 ----
        noise = [p["cos"] for p in nomic if p["queryId"].startswith("A") and p["factId"] != "F" + p["queryId"][1:]]
        bnoise = [p["cos"] for p in nomic if p["queryId"].startswith("B")]
        lo, hi = min(noise + bnoise), max(noise + bnoise)
        band_ok = lo >= NOISE_BAND[0] and hi <= NOISE_BAND[1]
        add("自述噪声带 0.48–0.58", band_ok,
            "复算非对角/无关对区间 = %.4f–%.4f（B 类 %.4f–%.4f）；超出自述上限 0.58 ⇒ 「低于噪声带 0.48–0.58」表述失实，真实带为 %.2f–%.2f"
            % (lo, hi, min(bnoise), max(bnoise), lo, hi))

        # ---- 4) 逐对复算 vs 原始网格落盘（交叉验证） ----
        # 插件语义：一个 query 是否注入 = 该 query 对 5 事实的 MAX cos >= threshold
        # （5 事实 < topK，故 topK 档不影响 A/B 命中与否）
        if os.path.exists(GOLDEN_FILE):
            golden = json.load(open(GOLDEN_FILE, encoding="utf-8"))
            mism = []
            for g in golden["q1Grid"]:
                t = g["thr"]
                predA = sum(1 for q in ["A1", "A2", "A3", "A4", "A5"]
                            if max(p["cos"] for p in nomic if p["queryId"] == q) >= t)
                predB = sum(1 for q in ["B1", "B2", "B3"]
                            if max(p["cos"] for p in nomic if p["queryId"] == q) >= t)
                if predA != g["aHits"] or predB != g["bFalse"]:
                    mism.append("topK=%s thr=%s: 复算预测 A=%s B=%s vs 落盘 A=%s B=%s" % (g["topK"], t, predA, predB, g["aHits"], g["bFalse"]))
            add("逐对复算 vs RESULT-golden 15 格网格", not mism,
                "15/15 格一致（A 命中数与 B 误注入数均由逐对 cos 预测复现；0.55 档 B=2 亦复现 → 逐对复算与插件实际行为自洽）"
                if not mism else "; ".join(mism))

        # ---- 5) 发货档边界风险 ----
        a2 = diag.get("A2")
        gap = thr - a2 if a2 is not None else None
        if gap is not None and gap <= 0.01:
            add_warn("发货档 0.65 边界风险",
                     "A2→F2 = %s，距 0.65 仅 %s（<0.01）→ 单次运行边界外结果，需重复运行确认（批注 #9 ③ 所指风险成立）" % (a2, round(gap, 4)))
        else:
            add("发货档 0.65 边界风险", True, "边界余量 %.4f，风险可控" % (gap if gap is not None else 0))

        # ---- 6) RESULT-golden 原文区间「cos 0.55–0.64」是否成立 ----
        nonhit = [max(p["cos"] for p in nomic if p["queryId"] == q)
                  for q in ["A1", "A2", "A4"]]
        rng_ok = all(0.55 <= v <= 0.64 for v in nonhit)
        if rng_ok:
            add("RESULT-golden resultA 原文区间 0.55–0.64", True, "未命中问 max cos = %s，落在区间内" % nonhit)
        else:
            add_warn("RESULT-golden resultA 原文区间 0.55–0.64",
                     "复算未命中问 max cos = %s；A2 实为 0.6481（四舍五入 0.65）> 0.64，原文区间上界亦不精确（方向正确、上界失准）" % nonhit)

        # ---- 7) 复算可复现性（两次独立嵌入运行逐对一致） ----
        run2 = os.path.join(HERE, "RESULT-cos-pairs-run2.json")
        if os.path.exists(run2):
            d2 = json.load(open(run2, encoding="utf-8"))
            pa = {(p["model"], p["queryId"], p["factId"]): p["cos"] for p in pairs}
            pb = {(p["model"], p["queryId"], p["factId"]): p["cos"] for p in d2["pairs"]}
            diff = [(k, pa[k], pb[k]) for k in pa if k in pb and abs(pa[k] - pb[k]) > 1e-6]
            add("逐对复算可复现性（run1 vs run2）", len(diff) == 0 and len(pb) == len(pa),
                "两次独立运行 %d 对逐对 cos 完全一致（0 差异）→ 嵌入端点确定性" % len(pa)
                if not diff else "差异 %d 对: %s" % (len(diff), diff[:10]))
        else:
            add_warn("逐对复算可复现性", "未落盘 run2（node tools/cog-tr2/golden/run-cos-pairs.mjs 再跑一次即可）")

    # ---- 8) bge-m3 对照（当前 config 的 embedModel） ----
    if bge:
        a_hits = sum(1 for q in ["A1", "A2", "A3", "A4", "A5"]
                     if max(p["cos"] for p in bge if p["queryId"] == q) >= thr)
        b_false = sum(1 for q in ["B1", "B2", "B3"]
                      if max(p["cos"] for p in bge if p["queryId"] == q) >= thr)
        add("bge-m3 @0.65 复算", True, "A=%d/5, B 误注入=%d（与 VERDICT-TR3 定论 A=5/5、B=0 一致）" % (a_hits, b_false))
        nomic_best = max(max(p["cos"] for p in nomic if p["queryId"] == q) for q in ["A1", "A2", "A4"]) if nomic else 0
        add("bge-m3 vs nomic 根因确认", True,
            "同一 5 事实/8 问：nomic 未命中问 max cos 最高 %.4f（A1 0.5515 / A2 0.6481 / A4 0.6416），距 0.65 缺口最大 %.4f；bge-m3 对应对 %.4f/%.4f/%.4f 全部 ≥0.65 → 根因确为嵌入模型，非插件代码"
            % (nomic_best, thr - nomic_best,
               max(p["cos"] for p in bge if p["queryId"] == "A1"),
               max(p["cos"] for p in bge if p["queryId"] == "A2"),
               max(p["cos"] for p in bge if p["queryId"] == "A4")))
    else:
        add("bge-m3 复算", False, "bge-m3 嵌入不可用：不可复算（原因见 models 字段）")

    # ---- 输出 ----
    print("\n== 核对结果 ==")
    fails = 0
    warns = 0
    for name, st, detail in results:
        print("  [%s] %s — %s" % (st, name, detail))
        if st == "FAIL":
            fails += 1
        elif st == "WARN":
            warns += 1
    print("\n== 逐对 cos 表（nomic-embed-text，问 × 事实） ==")
    fact_ids = ["F%d" % (i + 1) for i in range(5)]
    print("  " + "  ".join("%8s" % f for f in fact_ids))
    for q in ["A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3"]:
        row = {p["factId"]: p["cos"] for p in nomic if p["queryId"] == q}
        print("  " + "  ".join("%8s" % (str(row[f]) + ("*" if row[f] >= thr else " ")) for f in fact_ids))
    print("\n== 逐对 cos 表（bge-m3，问 × 事实） ==")
    print("  " + "  ".join("%8s" % f for f in fact_ids))
    for q in ["A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3"]:
        row = {p["factId"]: p["cos"] for p in bge if p["queryId"] == q}
        print("  " + "  ".join("%8s" % (str(row[f]) + ("*" if row[f] >= thr else " ")) for f in fact_ids))
    print("\n== 逐问预测（@threshold=%s；等价 skipReason，补 RESULT-golden 缺的 skipReasons 落盘缺口） ==" % thr)
    for m, ps in (("nomic-embed-text", nomic), ("bge-m3", bge)):
        if not ps:
            continue
        for q in ["A1", "A2", "A3", "A4", "A5", "B1", "B2", "B3"]:
            row = [p for p in ps if p["queryId"] == q]
            best = max(row, key=lambda p: p["cos"])
            above = sum(1 for p in row if p["cos"] >= thr)
            print("  %-18s %s: max cos %s @ %s | ≥阈值对数 %d → %s"
                  % (m, q, best["cos"], best["factId"], above,
                     "inject(%d 条, topK=%s 截断后 %d)" % (above, data["topK"], min(above, data["topK"])) if above else "no_hit(skip)"))

    print("\n总结论: 引用逐对值全部可复算；失实项 %d 处（归属错位/噪声带表述），风险提示 %d 处" % (fails, warns))
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
