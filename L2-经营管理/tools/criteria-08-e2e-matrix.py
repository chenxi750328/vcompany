#!/usr/bin/env python3
"""⑧ 模版 E2E 覆盖判据（总裁 2026-12-01 23:1x：「每模版至少一条 E2E 实例，必须的」）。

判的是**实例**，不是"跑过工具"：
  对 8 个预定义模版各要一条真单，且这条单必须同时满足五件事（全部从台账真值复算，不信自述）：
    E1 卡在台账里存在，且 process_template 字段 == 该模版
    E2 有派单证据：data/dispatch/queue.jsonl 或 runs.jsonl 里有该 task 的记录
    E3 有接单证据：RUN ack_by_turn=true，或 queue-chat state∈{acked_running,replied}
    E4 有交付物：台账 deliverables 非空（'路径@commit' 形态）
    E5 有双席：verified_by_ag 非空且 ≠ 执行者（executor/owner_seat）；未关单时允许 verified_by 为空但必须
       —— 本条按"关单才算 E2E 完成"判：status 必须 closed 且 E5 成立

用法：
  python3 tools/criteria-08-e2e-matrix.py --check    # rc=0 全模版达成；rc=1 有缺口（逐条打印缺哪一格）
  python3 tools/criteria-08-e2e-matrix.py --negctl   # 反例：伪造/缺字段/自签 三种注入必须判红
"""
import json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(BASE, "data/task-registry.jsonl")
QUEUE = os.path.join(BASE, "data/dispatch/queue.jsonl")
RUNS = os.path.join(BASE, "data/dispatch/runs.jsonl")
CHATS = os.path.join(BASE, "data/dispatch/chats.jsonl")
CLOSES = os.path.join(BASE, "data/task-closes.jsonl")

def known_ags():
    """编制里真有的 ag/clone 名单（clones.json 现读）。`verified_by_ag` 不在名单 ⇒ E5 不成立。"""
    ids = set()
    try:
        d = json.load(open(os.path.join(BASE, "config/agnet/clones.json"), encoding="utf-8"))
    except Exception:
        return ids
    def walk(o):
        if isinstance(o, dict):
            for k in ("ag_id", "clone_id"):
                if o.get(k):
                    ids.add(str(o[k]))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(d)
    return ids


KNOWN_AGS = known_ags()

TEMPLATES = ["IPD-FULL", "IPD-LITE", "WO-FIX", "PB-FLOW",
             "AUDIT-RECT", "GOV-CHANGE", "BUDGET-REQ", "EMERGENCY"]
ACKED = ("acked_running", "replied")


def rows(p):
    out = []
    if not os.path.isfile(p):
        return out
    for l in open(p, encoding="utf-8"):
        l = l.strip()
        if not l:
            continue
        try:
            out.append(json.loads(l))
        except ValueError:
            continue
    return out


def latest(rs, key="id"):
    d = {}
    for r in rs:
        if r.get(key):
            d[r[key]] = r
    return d


def judge_templates(reg=None):
    reg = reg if reg is not None else rows(REG)
    q = rows(QUEUE); runs = rows(RUNS); chats = rows(CHATS)
    q_last = latest(chats, "chat_id")
    cards = latest(reg)
    per = {}
    for tpl in TEMPLATES:
        cands = [c for c in cards.values() if str(c.get("process_template") or "") == tpl]
        best = None
        for c in cands:
            tid = c.get("id")
            e = {"task": tid, "status": c.get("status"), "E1": True, "E2": False, "E3": False,
                 "E4": False, "E5": False, "why": []}
            ev = [r for r in q if r.get("task_id") == tid] + [r for r in runs if r.get("task") == tid]
            e["E2"] = bool(ev)
            rk = [r for r in runs if r.get("task") == tid and r.get("ack_by_turn") is True]
            ck = []
            for r in q:
                if r.get("task_id") != tid:
                    continue
                cid = r.get("chat_id")
                if cid and str((q_last.get(cid) or {}).get("state") or "") in ACKED:
                    ck.append(cid)
            e["E3"] = bool(rk or ck)
            dl = c.get("deliverables")
            e["E4"] = bool(dl) and (isinstance(dl, list) or isinstance(dl, dict))
            vby = str(c.get("verified_by_ag") or "")
            ex = str(c.get("executor_ag") or c.get("executor") or c.get("owner_seat") or "")
            # ★ 2026-12-02 00:1x（执行席 chenzhengqi 上报 TSK-DEC-0826）：E5 原来只要求
            #   verified_by_ag 非空且 ≠ 执行者 —— 那 `verified_by_ag="wake"`（任意字符串）
            #   也能过关（实测 TSK-GRV-20261154 就是这么绿的）。核验方必须是**编制里真有的席位**，
            #   否则 E5 是假绿。这里加"必须是已知 ag/clone"这条，名单从 clones.json 现读。
            e["E5"] = bool(vby) and vby != ex and vby in KNOWN_AGS and str(c.get("status")) == "closed"
            if vby and vby not in KNOWN_AGS:
                e["why_bad_vby"] = vby
            for k in ("E2", "E3", "E4", "E5"):
                if not e[k]:
                    e["why"].append(k)
            score = sum(1 for k in ("E1", "E2", "E3", "E4", "E5") if e[k])
            if best is None or score > best["score"]:
                best = dict(e, score=score)
        per[tpl] = best or {"task": None, "score": 0, "why": ["E1 无该模版的卡"]}
    done = [t for t, v in per.items() if v.get("score") == 5]
    codes = []
    if len(done) < len(TEMPLATES):
        codes.append("E2E_COVERAGE_GAP")
    # ★ 2026-12-02 00:5x（陈方端核验指出 C8 总跑被判 `NO_EVIDENCE`）：本件原来只在 `codes`
    #   里放缺口码，8/8 时 codes 为空 ⇒ 总跑的结构核对认为"除 verdict 外没有可复核观测"。
    #   判据件必须自带**逐条结构化证据**：每个模版一条 {id, ok, task, why}，不依赖缺口码。
    checks = []
    for _t in TEMPLATES:
        _v = per.get(_t) or {}
        checks.append({"id": _t, "ok": _v.get("score") == 5,
                       "task": _v.get("task"), "score": _v.get("score"),
                       "missing": _v.get("why") or []})
    return {"criterion": 8, "checks": checks, "ok": len(done) == len(TEMPLATES),
            "got": {"covered": len(done), "total": len(TEMPLATES), "done": done,
                    "per_template": per},
            "codes": codes,
            "why": ("%d/%d 模版有合格 E2E 实例（E1 卡在台账 + E2 派单证据 + E3 真 turn 接单 + "
                    "E4 交付物 + E5 关单且 verified_by≠执行者）；缺口：%s"
                    % (len(done), len(TEMPLATES), [t for t in TEMPLATES if t not in done]))}


def main():
    if "--negctl" in sys.argv:
        cases = []
        # N1 伪造卡（台账里没有该 id）
        r1 = judge_templates(reg=[{"id": "TSK-GRV-FAKE", "process_template": "WO-FIX", "status": "closed",
                                   "deliverables": ["x@abc"], "verified_by_ag": "chenzhengqi",
                                   "owner_seat": "chenxiaojiu"}])
        cases.append({"id": "N1-伪造卡仍无E2E证据", "ok": r1["got"]["covered"] == 0, "got": r1["got"]["covered"]})
        # N2 自签（verified_by == owner）
        r2 = judge_templates(reg=[{"id": "TSK-GRV-0361", "process_template": "WO-FIX", "status": "closed",
                                   "deliverables": ["x@abc"], "verified_by_ag": "chenxiaojiu",
                                   "owner_seat": "chenxiaojiu"}])
        per = r2["got"]["per_template"]["WO-FIX"]
        cases.append({"id": "N2-自签不给E5", "ok": per.get("E5") is False, "got": per.get("E5")})
        # N2b 伪造核验方（verified_by_ag="wake"，不是编制里的席位）⇒ E5 必须不成立
        r2b = judge_templates(reg=[{"id": "TSK-GRV-0361", "process_template": "WO-FIX", "status": "closed",
                                    "deliverables": ["x@abc"], "verified_by_ag": "wake",
                                    "owner_seat": "chenzhengqi"}])
        per2b = r2b["got"]["per_template"]["WO-FIX"]
        cases.append({"id": "N2b-伪造核验方wake不给E5", "ok": per2b.get("E5") is False, "got": per2b.get("E5")})
        # N3 空模版名
        r3 = judge_templates(reg=[{"id": "TSK-GRV-0361", "process_template": "", "status": "closed"}])
        cases.append({"id": "N3-模版名为空不计覆盖", "ok": r3["got"]["covered"] == 0, "got": r3["got"]["covered"]})
        rd = len([c for c in cases if c["ok"]])
        print(json.dumps({"negctl": cases, "ok": rd == len(cases),
                          "verdict": "PASS" if rd == len(cases) else "RED",
                          "rc": 0 if rd == len(cases) else 1,
                          "note": "N1/N3 用真实台账外的伪造行；N2 用自签行"}, ensure_ascii=False, indent=1))
        return 0 if rd == len(cases) else 1
    r = judge_templates()
    r["rc"] = 0 if r["ok"] else 1
    # ★ 2026-12-02 00:5x（陈方端核验指出 C8 在总跑里被判 `NO_VERDICT`）：本件原来只输出
    #   `ok` 布尔，总跑 runner 只认 `verdict` 字段 ⇒ 即便 8/8 也被记成"不可判"。
    #   判据件必须自带人读判决，别让调用方去猜 ok 是什么意思。
    r["verdict"] = "PASS" if r["ok"] else "RED"
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
