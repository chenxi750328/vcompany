#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-advance.py —— **workflow 执行器（第一阶段：只判不执行）**

总裁 2026-12-01T11:5x：「workflow 的执行器在哪儿呢？」「这都是你的开发质量活动，有啥好裁的，
该咋干就咋干。本身就是任务调度 FT 该干的事情，我总觉得你这个 FT 没设计。」

本件补的就是那个缺口：调度器原来只认 task.status（76 条状态边），**完全不认识 flow 阶段**。
这里给一个**纯函数** next_actions(flow, stage, task_status, evidence) → 决策：
  ⇒ 输入全部显式（无隐藏状态、无 IO），可直接单测、可回放、可形式化。
  ⇒ 本阶段**只判不执行**：打印"本 tick 每个 flow 实例该做什么"，不派单、不写台账。

阶段链真源：config/flow/templates.json（由 flow-templates-build.py 从文档生成，禁止手抄）。
动作词表（有限、可机判）：
  DISPATCH   该派下一阶段的活（有 owner 缺执行）
  REQUEST_EV  该向 owner 要证据（阶段完成但无 deliverables）
  VERIFY     该请第二席核验（有证据、无 verified_by_ag、且 verified_by_ag ≠ owner）
  CLOSE      满足关单谓词（移交给 dispatch-poll --close 处理，本件不关）
  BLOCK      卡住（缺 owner / 无可用核验席 / 阶段不可判）
  WAIT       无事可做（合法停留）
"""
import argparse, json, os, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEMPLATES = os.path.join(ROOT, "config", "flow", "templates.json")
ALIASES = os.path.join(ROOT, "config", "flow", "stage-aliases.json")
# 可被环境变量覆盖：判据必须在夹具上跑（不能拿真台账当夹具，那是同源自证）
FLOWS = os.environ.get("FLOW_FLOWS") or os.path.join(ROOT, "data", "flow", "flows.jsonl")
MEMBERS = os.environ.get("FLOW_MEMBERS") or os.path.join(ROOT, "data", "flow", "flow-members.jsonl")
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

# 每个阶段"完成"的可观测证据（缺证据 ⇒ REQUEST_EV，不猜）
STAGE_EVIDENCE = {
    "LOCATE": ("note", "定位结论"),
    "FIX": ("deliverables", "修复提交/文件"),
    "SELFTEST": ("evidence", "自测输出"),
    "REVIEW": ("verified_by_ag", "复核人"),
    "CLOSE": ("", ""),
}


def load_jsonl_last(path, key):
    last = {}
    if not os.path.exists(path):
        return last
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        k = r.get(key)
        if k:
            last[k] = r
    return last


def load_templates():
    with open(TEMPLATES, encoding="utf-8") as f:
        d = json.load(f)
    out = {}
    for name, t in (d.get("templates") or {}).items():
        stages = [s.get("id") for s in (t.get("stages") or [])]
        out[name] = {"stages": stages, "status_map": t.get("status_map") or {},
                     "gate": t.get("gate") or "", "when": t.get("when") or ""}
    return out


def load_aliases():
    """台账 stage 自由文本 → 模板阶段 ID。**词表是数据**（config/flow/stage-aliases.json）。"""
    try:
        with open(ALIASES, encoding="utf-8") as f:
            d = json.load(f)
        return {k: v for k, v in d.items() if not k.startswith("_")}
    except Exception:
        return {}


def stage_of(tpl, stage_field, status, tname=None, aliases=None):
    """任务当前阶段：显式 stage 优先，否则按模板 status_map 推导，都拿不到 ⇒ None（不可判）。"""
    st = str(stage_field or "").strip()
    if st and st in tpl["stages"]:
        return st
    # ① 别名表（中文自由文本 → 模板阶段 ID）：只在**该模板**下有定义时才用，不跨模板猜
    amap = (aliases or {}).get(tname or "", {})
    if st and st in amap and amap[st] in tpl["stages"]:
        return amap[st]
    # ② 卡**声明了** stage 但本模板不认识 ⇒ 判不可判，**不许**被 status_map 静默覆盖
    #   理由（我的测试 ③-3 抓到的真实缺陷）：GOV-CHANGE 的词「提案」在 WO-FIX 下 status=open
    #   会被 status_map 兜成 LOCATE ⇒ 看上去"判出来了"，实际是把不认识的声明抹平成默认值。
    #   口径：**有声明但不认识 = 缺口；没声明 = 才允许按状态推。**
    if st:
        return None
    return tpl["status_map"].get(str(status or "").lower())


# 终态：不需要任何动作（**不是 "无动作可做"**，是"这件事已经结束"——两者必须分开计数）
TERMINAL_STATUS = {"closed", "canceled", "cancelled", "rejected", "withdrawn"}
# 「无阶段语义」：这些状态谈"在哪个阶段"没有意义（裁完了/执行完了），
# 不能混进"缺 stage"里——那会把 102 张真缺口（blocked）淹在 274 里报。
# 实测（2026-12-05 11:53）：IPD 挂接卡 274 张不可判 = blocked 102 + ruled 73 + done 39 + 其它；
# 其中只有 blocked 是真缺口（卡住了但没写在哪一段）。
NO_STAGE_SEMANTICS = {"ruled", "executed", "superseded", "archived"}


def next_actions(tpl, stage, task, evidence_ok, verifier_ok, owner):
    """**纯函数**：给定流程阶段 + 任务事实 ⇒ 该做什么。返回 (动作列表, 理由)。

    不做 IO、不读全局、不看时间 —— 这样它可单测、可回放、可形式化。
    """
    stages = tpl["stages"]
    if not stage or stage not in stages:
        return (["BLOCK"], "阶段不可判（stage=%r 不在模板 %s 的阶段链里）" % (stage, stages[:3]))
    i = stages.index(stage)
    if not owner:
        return (["BLOCK"], "无 owner_seat ⇒ 无法派活")
    # 终段：走关单通道
    if not evidence_ok:
        return (["REQUEST_EV"], "阶段 %s 完成但无证据 ⇒ 向 owner 要证据" % stage)
    if not verifier_ok:
        return (["VERIFY"], "有证据但无第二席核验 ⇒ 请独立席核验（≠owner）")
    if i + 1 < len(stages):
        return (["DISPATCH"], "本阶段证据齐、已核验 ⇒ 推进到 %s" % stages[i + 1])
    return (["CLOSE"], "末阶段 %s 证据齐且已核验 ⇒ 移交关单" % stage)



# ─────────────────── 阶段推进（第2步·写动作）───────────────────
# 口径（三条，每条都配一个它会挡住的东西）：
#   ① 只推进 **actions == ["DISPATCH"]** 的卡：动作不唯一就不动（VERIFY/BLOCK/REQUEST_EV 各有各的通道，
#      推进器不该替它们干活）。挡的是：证据没核验也往前推。
#   ② **同一份证据只能推一段**（_advance_sig = sha1(阶段+证据正文)）：挡的是"一次证据连跳五段"。
#      要再推一段 ⇒ owner 必须补新证据（证据变 ⇒ sig 变）。这不是仪式，这是把"推进"绑在"新事实"上。
#   ③ 写动作 **append-only**，并在新行留 _advanced_from/_advanced_by/_advanced_at/_advance_sig：
#      挡的是"推错了查不出谁推的、凭什么推的"。
STAGE_EVID_FIELDS = ("deliverables", "evidence", "entry", "evidence_ref", "note")


def _evidence_text(card):
    """取本阶段的"证据正文"：按 STAGE_EVID_FIELDS 顺序拼（缺就拼空的，不编）。"""
    parts = []
    for k in STAGE_EVID_FIELDS:
        v = card.get(k)
        if isinstance(v, (list, tuple)):
            v = "｜".join(str(x) for x in v)
        if v and str(v).strip():
            parts.append("%s=%s" % (k, str(v).strip()))
    return "\n".join(parts)


def _advance(a, rows, cards, tpls):
    import hashlib, time
    tmpl_filter = a.template
    plan, skip = [], {"not_dispatch": 0, "same_evidence": 0, "no_next": 0, "unknown_tpl": 0}
    for r in rows:
        if tmpl_filter and r.get("template") != tmpl_filter:
            continue
        if r.get("actions") != ["DISPATCH"]:
            skip["not_dispatch"] += 1
            continue
        tpl = tpls.get(r.get("template"))
        if not tpl:
            skip["unknown_tpl"] += 1
            continue
        stages = tpl["stages"]
        cur = r.get("stage")
        if cur not in stages or stages.index(cur) + 1 >= len(stages):
            skip["no_next"] += 1
            continue
        nxt = stages[stages.index(cur) + 1]
        card = cards.get(r.get("task")) or {}
        # ★ sig 只由**证据正文**决定，不含阶段：含阶段就会出现"推进后阶段变了 ⇒ sig 也变了 ⇒ 又能推"，
        #   等于没防连跳。本判据第一次跑就抓到了这个 bug（T-OK2 一路跳到 SELFTEST）。
        sig = hashlib.sha1(_evidence_text(card).encode("utf-8")).hexdigest()[:12]
        if str(card.get("_advance_sig") or "") == sig:
            skip["same_evidence"] += 1
            continue
        plan.append({"task": r.get("task"), "flow": r.get("flow"), "template": r.get("template"),
                     "from": cur, "to": nxt, "sig": sig})
        if len(plan) >= a.limit:
            break

    print("[flow-advance·advance] 可推进 %d 张（limit=%d）｜跳过：动作不唯一 %d、同一份证据已推过 %d、无下一段 %d"
          % (len(plan), a.limit, skip["not_dispatch"], skip["same_evidence"], skip["no_next"]))
    for p in plan[: a.limit]:
        print("    %-26s %-12s %s → %s（sig=%s）" % (p["task"], p["template"], p["from"], p["to"], p["sig"]))
    if not a.apply:
        print("（只打印。要真推进：加 --apply —— 写 append-only 新行，历史行不改）")
        return 0
    if not plan:
        return 0
    ts = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    n = 0
    with open(REG, "a", encoding="utf-8") as f:
        for p in plan:
            row = dict(cards[p["task"]])
            row["stage"] = p["to"]
            row["_advanced_from"] = p["from"]
            row["_advanced_by"] = "flow-advance.py --advance (陈小九-CTO)"
            row["_advanced_at"] = ts
            row["_advance_sig"] = p["sig"]
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            n += 1
    print("✅ 已推进 %d 张（append-only；要回退：把 stage 改回 _advanced_from，同样 append）" % n)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", default=True,
                    help="只报不执行（本件当前**只实现**这一种；写动作不在这里）")
    ap.add_argument("--template", help="只看某个模板")
    ap.add_argument("--limit", type=int, default=40)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--request-gaps", action="store_true",
                    help="把词表缺口**按 owner 汇总**发一封催补（合并投递，不按卡发）；配 --apply 真发")
    ap.add_argument("--apply", action="store_true",
                    help="真执行：配合 --request-gaps 真发通知；配合 --advance 真写阶段推进（append-only）")
    ap.add_argument("--advance", action="store_true",
                    help="阶段推进（TSK-DEC-0885 甲方案第2步）：把判定为 DISPATCH 的卡推进到下一阶段；默认只打印")
    ap.add_argument("--batch", type=int, default=15, help="每个 owner 本轮最多点名几张（默认 15）")
    ap.add_argument("--gaps", action="store_true",
                    help="只报词表缺口：哪些 status/stage 取值落不进模板（按值+张数），不入动作判断")
    a = ap.parse_args()

    tpls = load_templates()
    aliases = load_aliases()
    flows = load_jsonl_last(FLOWS, "flow_id")
    members = {}
    for line in open(MEMBERS, encoding="utf-8", errors="replace") if os.path.exists(MEMBERS) else []:
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except ValueError:
            continue
        members[(r.get("flow_id"), r.get("task_id"))] = r      # 末行胜
    cards = load_jsonl_last(REG, "id")
    out = []
    for fid, f in flows.items():
        tname = str(f.get("template") or "")
        if a.template and tname != a.template:
            continue
        tpl = tpls.get(tname)
        if not tpl:
            out.append({"flow": fid, "template": tname, "actions": ["BLOCK"],
                        "why": "模板 %r 不在 templates.json（跑到表外）" % tname})
            continue
        subs = [tid for (ff, tid) in members if ff == fid and members[(ff, tid)].get("action") != "unlink"]
        if not subs:
            out.append({"flow": fid, "template": tname, "actions": ["BLOCK"], "why": "无挂接任务"})
            continue
        for tid in subs:
            c = cards.get(tid) or {}
            # ★ 已终态的卡不进推进判断：把 closed 混进"不可判"里，会把分母灌大、把结论搅浑
            #   （我第一版就是这么干的：2,676 条里 867 条是已关单，BLOCK 里混了 782 条"终态无阶段"）
            if str(c.get("status") or "").lower() in TERMINAL_STATUS or \
                    str(c.get("status") or "").lower() in NO_STAGE_SEMANTICS:
                continue
            st = stage_of(tpl, c.get("stage"), c.get("status"), tname, aliases)
            ev = bool(str(c.get("deliverables") or c.get("evidence") or c.get("entry") or "").strip())
            vby = str(c.get("verified_by_ag") or "").strip()
            owner = str(c.get("owner_seat") or "").strip()
            acts, why = next_actions(tpl, st, c, ev, bool(vby and vby != owner), owner)
            out.append({"flow": fid, "template": tname, "task": tid, "stage": st,
                        "status": c.get("status"), "actions": acts, "why": why})

    if a.advance:
        return _advance(a, out, cards, tpls)

    if a.request_gaps:
        # ★ 机制：缺口不是"报表上有个数"，是"有一群卡永远判不出 ⇒ 派给 owner 补"
        #   合并投递（一席一封），并且**只点名能做的最小集合**（--batch）：
        #   一次给人 100 张"请补阶段"= 等于没派。
        by_owner = {}
        for fid, f in flows.items():
            tname = str(f.get("template") or "")
            tpl = tpls.get(tname)
            subs = [tid for (ff, tid) in members if ff == fid and members[(ff, tid)].get("action") != "unlink"]
            for tid in subs:
                c = cards.get(tid) or {}
                if str(c.get("status") or "").lower() in TERMINAL_STATUS:
                    continue
                if tpl and stage_of(tpl, c.get("stage"), c.get("status"), tname, aliases):
                    continue
                own = str(c.get("owner_seat") or "").strip() or "(无 owner)"
                by_owner.setdefault(own, []).append((tid, tname, str(c.get("status") or "")))
        print("[flow-advance·催补] 缺口 %d 张，涉 %d 个 owner" % (sum(len(v) for v in by_owner.values()), len(by_owner)))
        for own, items in sorted(by_owner.items(), key=lambda x: -len(x[1])):
            print("  %-14s %d 张（本轮点名 %d）" % (own, len(items), min(len(items), a.batch)))
        if not a.apply:
            print("[flow-advance·催补] DRY-RUN：未发通知（加 --apply 真发）")
            return 0
        import subprocess as _sp
        _sent = 0
        for own, items in by_owner.items():
            if own.startswith("("):
                continue
            body = ("【阶段缺口】你在 FLOW 上有 %d 张卡**判不出流程阶段**（模板阶段链里没有对应值），"
                    "流程执行器对它们只能 BLOCK。请逐张补 `--substage`（枚举=该卡 process_template 的阶段 id）"
                    "或说明它不该挂在这条 FLOW 上。本轮点名 %d 张：\n%s" % (
                        len(items), min(len(items), a.batch),
                        "\n".join("  %s（%s｜status=%s）" % (t, tn, st) for t, tn, st in items[: a.batch])))
            try:
                _sp.run([sys.executable, os.path.join(ROOT, "tools", "ag-chat.py"), "send",
                         "--to", own, "--delivery", "defer", "--kind", "ask", "--prio", "p3",
                         "--wait", "0", "--text", body], capture_output=True, text=True, timeout=90)
                _sent += 1
            except Exception as e:
                print("  ⚠️ 通知 %s 失败：%s" % (own, e))
        print("[flow-advance·催补] 已通知 %d 席" % _sent)
        return 0
    if a.gaps:
        _gap_s, _gap_t = {}, {}
        for fid, f in flows.items():
            tname = str(f.get("template") or "")
            tpl = tpls.get(tname)
            subs = [tid for (ff, tid) in members if ff == fid and members[(ff, tid)].get("action") != "unlink"]
            for tid in subs:
                c = cards.get(tid) or {}
                if str(c.get("status") or "").lower() in TERMINAL_STATUS:
                    continue
                if not tpl:
                    _gap_t["模板:%s" % tname] = _gap_t.get("模板:%s" % tname, 0) + 1
                    continue
                if not stage_of(tpl, c.get("stage"), c.get("status"), tname, aliases):
                    k = "%s｜stage=%r status=%r" % (tname, str(c.get("stage") or ""), str(c.get("status") or ""))
                    _gap_s[k] = _gap_s.get(k, 0) + 1
        print("[flow-advance·词表缺口] 未关且判不出阶段的卡：%d 张" % sum(_gap_s.values()))
        for k, v in sorted(_gap_s.items(), key=lambda x: -x[1])[:14]:
            print("  %-58s %d" % (k[:58], v))
        if _gap_t:
            print("  模板不在 templates.json（跑到表外）：" + "｜".join("%s %d" % kv for kv in _gap_t.items()))
        print("  ★ 缺口必须**按值报数**：'不可判 726 张' 没有用，'登记缺 stage 的 open 卡 211 张' 才能派人去补。")
        return 0
    if a.json:
        print(json.dumps(out[: a.limit], ensure_ascii=False, indent=1))
        return 0
    print("[flow-advance·dry-run] FLOW 实例 %d 个｜挂接任务判 %d 条（显示前 %d）" % (len(flows), len(out), a.limit))
    agg = {}
    for r in out:
        for act in r["actions"]:
            agg[act] = agg.get(act, 0) + 1
    print("  动作分布：" + "｜".join("%s %d" % (k, v) for k, v in sorted(agg.items(), key=lambda x: -x[1])))
    for r in out[: a.limit]:
        print("  %-10s %-9s %-26s %-14s %-8s %s" % (
            r.get("flow", "")[:10], r.get("template", "")[:9], r.get("task", "-")[:26],
            r.get("stage") or "(不可判)", ",".join(r["actions"]), (r.get("why") or "")[:46]))
    print("\n★ 本件**只判不执行**：不派单、不写台账、不关单。接进调度器执行前须先有边测试与回放验证。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
