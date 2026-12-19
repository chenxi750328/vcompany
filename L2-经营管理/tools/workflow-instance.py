#!/usr/bin/env python3
"""workflow-instance.py —— WORKFLOW 实例的**状态真源**（不是渲染件）

为什么单独一件（总裁 2026-12-02 11:4x）：
  「这个 WORKFLOW 不光是给我看的，而且是这个实例的状态真源，给调度器提供信息进行调度推进。」
  ⇒ 状态必须能被**机器读**，且现算：节点状态 = 台账（data/task-registry.jsonl 末行胜）里该节点
     task_ref 卡的状态；没卡的节点按证据文件判（版本发布读 published-versions.jsonl）。
  ⇒ 页面只是本件的一个视图；调度器读 `--json` 或 /api/workflow/instance?id=…

判据（自带三阶）：
  一阶 坏例：把某节点的卡改成 blocked ⇒ 该节点必须显示 阻塞，flow.next 必须指向该节点；
  二阶 好例：全卡 closed ⇒ flow.state=done，flow.next 为空；
  三阶 负控：节点无卡且无证据 ⇒ 状态必须是 未建单（不许静默当成 完成/未开始）。

用法：
  python3 tools/workflow-instance.py --flow WF-STEP0-FT --json      # 机读（调度器用）
  python3 tools/workflow-instance.py --flow WF-STEP0-FT --next      # 只说下一步（给调度器一行）
  python3 tools/workflow-instance.py --flow WF-STEP0-FT --write     # 落 reviews-site/data/wf-<id>.json
退出码：0 有下一步/已完成 / 3 阻塞 / 4 定义文件缺失
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEF_DIR = os.environ.get("WF_DEF_DIR") or os.path.join(ROOT, "data", "workflow")   # 判据件可在沙箱里指向临时定义目录
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
PUBLISHED = os.environ.get("WF_PUBLISHED") or os.path.join(
    ROOT, "reports", "step0", "published-versions.jsonl")   # 可注入：判据自证要在隔离里跑
OUT_DIR = os.path.join(ROOT, "reviews-site", "data")


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S+08:00", time.localtime())


def load_last_rows():
    last = {}
    bad = 0
    try:
        with open(LEDGER, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    bad += 1
                    continue
                if isinstance(o, dict) and o.get("id"):
                    last[o["id"]] = o
    except FileNotFoundError:
        pass
    return last, bad


def load_published():
    rows = []
    try:
        with open(PUBLISHED, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith('{"_'):
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    except FileNotFoundError:
        pass
    return rows


def load_flow(flow_id):
    for fn in sorted(os.listdir(DEF_DIR)) if os.path.isdir(DEF_DIR) else []:
        if not fn.endswith(".json"):
            continue
        try:
            d = json.load(open(os.path.join(DEF_DIR, fn), encoding="utf-8"))
        except Exception:
            continue
        if d.get("flow_id") == flow_id:
            return d, os.path.join(DEF_DIR, fn)
    return None, None


# 内置默认状态映射：实例定义里若漏写 status_map，节点状态会退化成台账裸状态（closed/open），
# 而 next 的"已完成"判据比的是中文字段（已核验/完成）⇒ 那个实例**永远推进不了，且不报错**。
# 2026-12-06 由 wf-dispatch 判据二格实测踩到：N1 卡 closed，next 仍停在 N1。
_ws_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wf-semantics.py")
import importlib.util as _iu
_spec = _iu.spec_from_file_location("wf_semantics", _ws_path)
_ws = _iu.module_from_spec(_spec); _spec.loader.exec_module(_ws)
DEFAULT_STATUS_MAP = _ws.DEFAULT_STATUS_MAP   # 唯一实现：tools/wf-semantics.py


def compute(flow):
    cards, bad_lines = load_last_rows()
    # ★ 撕裂 fail-closed（评审 R7①）：台账读到半截时**不许**拿旧值继续推进，
    #   否则会把已 closed 的卡当 open（重复派单）或把 open 当 completed（假完成）。
    _rows2, _torn = _ws.load_ledger_strict(LEDGER) if os.environ.get("WF_LEDGER_TORN_OFF") != "1" else ({}, "")
    if _torn:
        nodes = [{"id": n.get("id"), "stage": n.get("stage"), "task_ref": n.get("task_ref"),
                  "state": "定义错误", "why": _torn} for n in (flow.get("nodes") or [])]
        return {"flow_id": flow.get("flow_id"), "title": flow.get("title"),
                "run_mode": flow.get("run_mode"), "sched_mode": flow.get("sched_mode"),
                "owner": flow.get("owner"), "state": "ledger_torn",
                "next": None, "blocked": [], "nodes": nodes, "violations": [],
                "counts": {"定义错误": len(nodes)}, "ledger_torn": _torn}
    # 合并而非替换：实例可覆盖个别状态，但不会因为漏写而退化成裸状态
    smap = dict(DEFAULT_STATUS_MAP)
    smap.update(flow.get("status_map") or {})
    released = load_published()
    nodes = []
    for n in flow.get("nodes") or []:
        ref = n.get("task_ref")
        row = cards.get(ref) if ref else None
        if ref and row is None:
            state, why, ev = "定义错误", "节点引用的卡在台账里不存在：%s" % ref, []
        elif row is not None:
            st = str(row.get("status") or "")
            state = smap.get(st, st or "未知")
            why = "卡 %s status=%s" % (ref, st)
            ev = [{"kind": "task", "id": ref, "status": st,
                   "updated_ts": row.get("updated_ts") or row.get("closed_ts")}]
        elif n.get("release"):
            if released:
                last = released[-1]
                state = "进行中" if last.get("reply") in (None, "deferred") else "待验收"
                why = "最近版本 %s（%s）回复=%s" % (last.get("version"), last.get("ts"), last.get("reply"))
                ev = [{"kind": "published-versions", "chat_id": last.get("chat_id"), "version": last.get("version")}]
            else:
                state, why, ev = "未建单", "无版本台账行（published-versions.jsonl 空）", []
        elif n.get("ci_gate"):
            state, why, ev = "未建单", "上库/CI 节点尚无独立卡与 CI 记录", []
        else:
            state, why, ev = "未建单", "该节点尚无独立卡（不猜状态）", []
        item = {"id": n.get("id"), "stage": n.get("stage"), "task_ref": ref,
                "brief": n.get("brief"), "state": state, "why": why, "evidence": ev,
                "deliverable": n.get("deliverable"),
                "on_pass": n.get("on_pass"), "on_fail": n.get("on_fail"),
                "run_prompt": n.get("run_prompt")}
        nodes.append(item)

    # next = 第一个未完成（完成 = 已核验/完成）
    ORDER_DONE = _ws.NODE_DONE      # 唯一实现：tools/wf-semantics.py
    # ★★ 2026-12-02T11:5x 总裁问：「为何设计评审还没完，测试核验就跑了？」
    #   答：因为我们**真的没按链跑** —— 0400 段测试是在更早的增量上验的，卡各自独立推进。
    #   页面照实显示只能说明"没有顺序判据"，说明不了"这条链是对的"。
    #   ⇒ 这里加**越序判据**：某节点已开始/已完成，而它前面还有节点未完成 ⇒ 标记越序并点名。
    ACTIVE = ("进行中", "待核验", "已核验", "完成", "待验收", "阻塞")
    violations = []
    for i, it in enumerate(nodes):
        if it["state"] not in ACTIVE:
            continue
        ahead = [p2 for p2 in nodes[:i] if p2["state"] not in ORDER_DONE]
        if ahead:
            it["order_violation"] = True
            it["violation_reason"] = ("越序：前序未完成 " + "，".join(
                "%s %s(%s)" % (p2["id"], p2["stage"], p2["state"]) for p2 in ahead))
            violations.append({"node": it["id"], "stage": it["stage"], "state": it["state"],
                               "blocked_by": [{"node": p2["id"], "stage": p2["stage"],
                                               "state": p2["state"]} for p2 in ahead],
                               "reason": it["violation_reason"]})
    nxt = None
    for it in nodes:
        if it["state"] not in ORDER_DONE:
            nxt = it
            break
    blocked = [it for it in nodes if it["state"] == "阻塞"]
    if blocked:
        state = "blocked"
        nxt = blocked[0]
    elif nxt is None:
        state = "done"
    else:
        state = "running"
    return {
        "flow_id": flow.get("flow_id"),
        "title": flow.get("title"),
        "generated_at": now_iso(),
        "run_mode": flow.get("run_mode"),
        "sched_mode": flow.get("sched_mode"),
        "owner": flow.get("owner"),
        "is_state_source": flow.get("is_state_source"),
        "state": state,
        "next": None if nxt is None else {
            "node": nxt["id"], "stage": nxt["stage"], "task_ref": nxt["task_ref"],
            "state": nxt["state"], "reason": nxt["why"], "run_prompt": nxt["run_prompt"]},
        "blocked": [{"node": b["id"], "task_ref": b["task_ref"], "why": b["why"]} for b in blocked],
        "nodes": nodes,
        "violations": violations,
        "counts": {s: sum(1 for it in nodes if it["state"] == s) for s in
                   ("未建单", "未开始", "进行中", "阻塞", "待核验", "已核验", "完成", "待验收", "定义错误")},
        "ledger": {"path": os.path.relpath(LEDGER, ROOT), "bad_lines": bad_lines},
    }


def main():
    ap = argparse.ArgumentParser(description="WORKFLOW 实例状态真源（机读）")
    ap.add_argument("--flow", default="WF-STEP0-FT")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--next", action="store_true")
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--pretty", action="store_true")
    ap.add_argument("--advance", metavar="NODE", default="",
                    help="申请推进到该节点：必须等于 next 且前序全部完成，否则拒绝（E_NOT_NEXT / E_ORDER_VIOLATION）")
    a = ap.parse_args()

    flow, path = load_flow(a.flow)
    if flow is None:
        print(json.dumps({"ok": False, "code": 4, "error": "E_FLOW_DEF_MISSING", "flow": a.flow,
                          "dir": os.path.relpath(DEF_DIR, ROOT)}, ensure_ascii=False))
        return 4
    snap = compute(flow)
    snap["def_path"] = os.path.relpath(path, ROOT)

    if a.write:
        os.makedirs(OUT_DIR, exist_ok=True)
        outp = os.path.join(OUT_DIR, "wf-%s.json" % a.flow)
        with open(outp, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
        snap["written"] = os.path.relpath(outp, ROOT)

    if a.advance:
        node = a.advance.strip()
        nxt = snap.get("next")
        nxt_id = (nxt or {}).get("node")
        if snap.get("violations"):
            print(json.dumps({"ok": False, "code": 5, "code_kind": "rejected",
                              "error": "E_ORDER_VIOLATION",
                              "message": "流程越序，拒绝推进；先按回退路径把前序补齐",
                              "violations": snap["violations"]}, ensure_ascii=False))
            return 5
        if node != nxt_id:
            print(json.dumps({"ok": False, "code": 5, "code_kind": "rejected",
                              "error": "E_NOT_NEXT",
                              "message": "只能推进到 next 节点（当前 next=%s），不许跳段/回头" % nxt_id,
                              "requested": node}, ensure_ascii=False))
            return 5
        rec = {"ts": now_iso(), "flow": snap["flow_id"], "node": node,
               "stage": (nxt or {}).get("stage"), "task_ref": (nxt or {}).get("task_ref"),
               "run_prompt": (nxt or {}).get("run_prompt"),
               "state_before": (nxt or {}).get("state"), "by": os.environ.get("AG_CLONE", "unknown")}
        outp = os.path.join(ROOT, "data", "workflow", "advances.jsonl")
        with open(outp, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(json.dumps({"ok": True, "code": 0, "advanced_to": node,
                          "stage": rec["stage"], "task_ref": rec["task_ref"],
                          "run_prompt": rec["run_prompt"],
                          "logged": os.path.relpath(outp, ROOT)}, ensure_ascii=False))
        return 0

    if a.next and snap.get("state") == "ledger_torn":
        print("[next] E_LEDGER_TORN｜%s ⇒ 拒绝推进（不拿旧值顶上）" % snap.get("ledger_torn"))
        return 6
    if a.next:
        n = snap.get("next")
        if n:
            print("[next] %s %s｜卡=%s｜状态=%s｜%s" % (n["node"], n["stage"], n["task_ref"], n["state"], n["reason"]))
        else:
            print("[next] 无（flow.state=%s）" % snap["state"])
    elif a.json:
        print(json.dumps(snap, ensure_ascii=False, indent=1 if a.pretty else None))
    else:
        print("flow=%s state=%s 卡=%s" % (snap["flow_id"], snap["state"], snap["ledger"]["path"]))
        for it in snap["nodes"]:
            print("  %-3s %-12s %-9s %-14s %s" % (it["id"], it["stage"], it["state"],
                                                  it["task_ref"] or "—", it["why"]))
        if snap.get("next"):
            n = snap["next"]
            print("next ⇒ %s %s（%s）" % (n["node"], n["stage"], n["reason"]))
    if snap["state"] == "blocked":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
