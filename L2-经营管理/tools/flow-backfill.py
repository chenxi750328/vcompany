#!/usr/bin/env python3
"""flow-backfill.py —— 把台账里所有卡"恢复/建立"到流程上，并清点孤儿

总裁 2026-11-29T15:1x：「先尝试恢复和建立所有的FLOW，看看还剩下多少孤儿。」
总裁 2026-11-29T15:2x 纠正口径：**子卡（调度层）与 substage（卡内执行层）不矛盾，是两层**：
  · 调度层 = 模版实例化成的 TASK 图（母卡 + 门级子卡，靠 `parent`）
  · 执行层 = 每张卡自己走到哪一步（`substage`，值域=该模版阶段链的枚举 id）

本件只做**清点 + 建议**，不改台账历史：
  对每张卡算 ——
    `template`    : 台账已有值 > 由 parent 继承母卡 > 由类别推断（DEC→GOV-CHANGE、DEL/GRV→WO-FIX…）
    `substage`    : 台账已有值 > 状态映射（templates.json 的 status_map）> 标题/note 关键词 > 无法定位
    `confidence`  : official（台账本来就写了）/ inherited（继承母卡）/ inferred（推断）
  然后分桶清点：
    A 已在流程上（official）：台账里有 process_template
    B 可挂（inferred）：能推断出模版 + 阶段
    C 挂不上阶段：有模版但阶段落不进枚举
    D **孤儿**：连模版都推断不出（不知道该进哪条流程）—— 这是要报给总裁的数
    E 子卡无母卡 / 母卡无子卡（结构性孤儿）

输出：`data/flow/backfill.jsonl`（每卡一行建议，含依据）＋ 终端汇总 ＋ `--json`
判据：**分桶之和必须等于卡片总数**（数不上账就是判据坏了，不是数据脏）。
"""
import json
import os
import sys
import argparse
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data/task-registry.jsonl")
TPL = os.path.join(ROOT, "config/flow/templates.json")
# ★ AC⑦：读快照前校验新鲜度（实现只有一处 tools/snapshot-freshness.py）
def _require_fresh_snapshot():
    import sys as _s
    _s.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from flow_snapshot import require_fresh as _rf
    ok, msg = _rf()
    if not ok:
        # ★★ 原来写 `raise SystemExit(msg + "\n(rc=22 snapshot_stale)")` —— **注释说 22，实际退出码是 1**
        #   （SystemExit 带字符串 ⇒ Python 把字符串打到 stderr 后退 **1**）。
        #   ⇒ 这是"标签与行为相反"：报表上会记成"闸门只退 1（普通错误）"，而下游按 22 的约定处理就漏了。
        #   实测由 tools/_test-snapshot-gate-4.py 二阶抓出（印了 snapshot_stale 却 rc=1）。
        print(msg)
        raise SystemExit(22)

OUT = os.path.join(ROOT, "data/flow/backfill.jsonl")
EXC = os.path.join(ROOT, "data/flow/exceptions.jsonl")

# 类别 → 模版（推断规则，**明示**在页面上和产物里；不是"默认随便"）
CATEGORY_TPL = {
    "DEC": "GOV-CHANGE",   # 待裁事项 = 机制/口径变更
    "GRV": "GOV-CHANGE",   # 治理卡按 GOV-CHANGE 走
    "DEL": "WO-FIX",       # 交付卡默认缺陷修复链
    "OPS": "WO-FIX",
    "TEST": "WO-FIX",
    "BUG": "WO-FIX",
}
KEYWORD_TPL = [
    ("IPD-FULL", ("ipd-full", "ipd full", "tr1", "tr2", "tr3", "cdcp", "pdcp", "or ", "需求分析", "架构设计")),
    ("IPD-LITE", ("ipd-lite", "小需求")),
    ("EMERGENCY", ("p0", "线上救火", "止血", "紧急")),
    ("AUDIT-RECT", ("审计整改", "整改")),
    ("BUDGET-REQ", ("预算", "成本变更", "采购")),
    ("PB-FLOW", ("问题单", "pb-", "缺陷单")),
    ("GOV-CHANGE", ("规则", "口径", "机制", "流程变更", "门禁", "编制", "裁定")),
]


def load_cards():
    """★ VP 2026-11-30：**静默空必须带 empty_kind**。
    原来这里既没有"件不存在"的显式处理，也没有"件在但 0 行"的区分 ⇒
    0 张卡会一路走到"回填 0 行，成功"，而这 0 可能是"台账被清空/读错件"，不是"没有卡要回填"。
    """
    if not os.path.exists(REG):
        print("  ✗ empty_kind=registry_absent（%s 不存在）⇒ 不是『没有卡要回填』，是『读错件』"
              % os.path.relpath(REG, ROOT), file=sys.stderr)
        raise SystemExit(22)
    cards = {}
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                r = json.loads(line)
                cards[str(r.get("id"))] = r        # 末行胜
    if not cards:
        print("  ✗ empty_kind=registry_empty（件在但 0 张卡）⇒ 不是『没有卡要回填』，"
              "是『台账被清空或读错了件』；先查件再跑", file=sys.stderr)
        raise SystemExit(22)
    return cards


def load_tpl():
    _require_fresh_snapshot()      # ★ 快照不新鲜 ⇒ SystemExit(22)，不许照读
    with open(TPL, encoding="utf-8") as f:
        return json.load(f)["templates"]


def kw_hit(text, words):
    t = str(text or "").lower()
    return [w for w in words if w and w.lower() in t]


def guess_template(card, cards, tpls):
    """返回 (template, confidence, why)"""
    t = str(card.get("process_template") or "").strip()
    if t:
        return t, "official", "台账字段 process_template"
    par = str(card.get("parent") or "").strip()
    if par and par in cards:
        pt = str(cards[par].get("process_template") or "").strip()
        if pt:
            return pt, "inherited", "继承母卡 %s 的模版" % par
    hay = " ".join(str(card.get(k) or "") for k in ("title", "subject", "note", "id"))
    for name, words in KEYWORD_TPL:
        if name in tpls and kw_hit(hay, words):
            return name, "inferred", "关键词命中 %s" % ",".join(kw_hit(hay, words)[:3])
    cat = str(card.get("category") or "").strip().upper()
    if cat in CATEGORY_TPL and CATEGORY_TPL[cat] in tpls:
        return CATEGORY_TPL[cat], "inferred", "按类别 %s 映射" % cat
    return "", "unknown", "无模版字段、无母卡可继承、关键词与类别都推不出"


def guess_substage(card, tpl):
    """返回 (stage_id, why)。状态映射优先（真源文档给了这张表），关键词其次。"""
    v = str(card.get("substage") or "").strip()
    ids = tpl.get("stage_ids") or []
    if v:
        return (v, "台账字段 substage") if v in ids else ("", "台账 substage=%r 不在枚举 %s 里" % (v, ids))
    st = str(card.get("status") or "").strip()
    sm = tpl.get("status_map") or {}
    if st in sm and sm[st] in ids:
        return sm[st], "状态 %s → 模版映射（%s）" % (
            st, "文档逐字" if not tpl.get("status_map_inferred") else "同族推断")
    if st in ("closed", "verified", "accepted", "rejected", "canceled", "cancelled", "withdrawn", "superseded"):
        return (ids[-1] if ids else ""), "终态 ⇒ 末格"
    if st == "done":
        return (ids[-2] if len(ids) > 1 else (ids[-1] if ids else "")), "状态 done ⇒ 倒数第二格"
    hay = " ".join(str(card.get(k) or "") for k in ("title", "subject", "note"))
    names = {s["id"]: s["name"] for s in tpl.get("stages") or []}
    best, score, why = "", 0, ""
    for sid, nm in names.items():
        hits = [w for w in (nm, sid) if w and w.lower() in hay.lower()]
        if len(hits) > score:
            best, score, why = sid, len(hits), "关键词命中阶段『%s』" % nm
    if best:
        return best, why
    return "", "状态 %s 不在映射表里，标题也没提到任何阶段" % st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--write", action="store_true", help="写 data/flow/backfill.jsonl（默认只算不写）")
    a = ap.parse_args()

    cards = load_cards()
    tpls = load_tpl()
    rows = []
    buckets = Counter()
    why_tpl = Counter()
    orph_by_cat = Counter()
    orph_by_cluster = Counter()
    stage_unknown = Counter()
    for tid, c in cards.items():
        t, tc, twhy = guess_template(c, cards, tpls)
        tpl = tpls.get(t) or {}
        sid, swhy = guess_substage(c, tpl) if tpl else ("", "无模版 ⇒ 无阶段可判")
        rec = {"id": tid, "category": c.get("category"), "status": c.get("status"),
               "template": t, "template_confidence": tc, "template_why": twhy,
               "substage": sid, "substage_why": swhy,
               "parent": c.get("parent"), "owner_seat": c.get("owner_seat")}
        rows.append(rec)
        why_tpl[tc] += 1
        if tc == "unknown":
            buckets["D_孤儿（推不出模版）"] += 1
            orph_by_cat[str(c.get("category"))] += 1
            orph_by_cluster[str(c.get("cluster") or c.get("project") or c.get("workflow") or "-")] += 1
        elif sid:
            buckets["A_已在流程上(official)" if tc == "official" else "B_可挂(推断/继承)"] += 1
        else:
            buckets["C_有模版但阶段落不进枚举"] += 1
            stage_unknown[(t, str(c.get("status")))] += 1
    # 结构性孤儿：子卡无母卡 / 母卡无子卡
    kids = defaultdict(list)
    for tid, c in cards.items():
        p = str(c.get("parent") or "").strip()
        if p:
            kids[p].append(tid)
    orphan_child = []
    for tid, c in cards.items():
        p = str(c.get("parent") or "").strip()
        if p and p not in cards:
            orphan_child.append(tid)
    # 上报给总裁之前的自证：分桶之和 == 卡片总数
    tot = sum(buckets.values())
    ok = (tot == len(cards)) and not orphan_child
    summary = {
        "cards_total": len(cards),
        "buckets": dict(buckets),
        "buckets_sum": tot,
        "template_confidence": dict(why_tpl),
        "orphan_by_category": dict(orph_by_cat.most_common(8)),
        "orphan_by_cluster": dict(orph_by_cluster.most_common(8)),
        "stage_unknown_top": {"%s/%s" % k: v for k, v in stage_unknown.most_common(8)},
        "instances": {"parents_with_children": len(kids),
                      "children_total": sum(len(v) for v in kids.values()),
                      "children_without_parent": orphan_child},
        "templates_seen": dict(Counter(r["template"] for r in rows if r["template"]).most_common()),
        "judge": {"sum_matches_total": tot == len(cards), "no_orphan_child": not orphan_child,
                  "note": "分桶之和必须等于卡片总数；子卡必须能找到母卡"},
        "sources": {"registry": "data/task-registry.jsonl", "templates": "config/flow/templates.json"},
    }
    if a.write:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
        summary["written"] = os.path.relpath(OUT, ROOT)
    if a.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print("卡片总数 %d｜分桶合计 %d ⇒ %s" % (len(cards), tot, "✅ 对账成立" if tot == len(cards) else "❌ 对不上"))
        for k, v in sorted(buckets.items()):
            print("  %-28s %d" % (k, v))
        print("模版来源：%s" % dict(why_tpl))
        print("推断出的模版分布：%s" % dict(Counter(r["template"] for r in rows if r["template"]).most_common(6)))
        print("孤儿按类别：%s" % dict(orph_by_cat.most_common(6)))
        print("孤儿按簇：%s" % dict(orph_by_cluster.most_common(6)))
        print("阶段落不进枚举 top：%s" % {"%s/%s" % k: v for k, v in stage_unknown.most_common(5)})
        print("实例：母卡 %d｜子卡 %d｜无母卡子卡 %s"
              % (len(kids), sum(len(v) for v in kids.values()), orphan_child or 0))
    return 0 if ok else 20


if __name__ == "__main__":
    sys.exit(main())
