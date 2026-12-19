#!/usr/bin/env python3
"""flow-instance.py —— FLOW 实例与 TASK 的**解耦挂接**（总裁 2026-11-29T15:3x 裁定）

总裁口径（原话）：
  「stage 与 substage 就不要动了，增加 flow 实例 ID 就行了。每个 TASK 都能连到 FLOW 实例上，
    是不是就 OK 了，FLOW 上有主 TASK、子 TASK，这样 task 和 flow 解耦，
    也许有的 TASK 在多个 flow 实例上也是可能的。」

⇒ 三条设计后果（与"卡上塞一个 flow 字段"相反）：
```
① 关系放**独立台账**，不写卡片字段：一张卡可能同时在 N 个 flow 上 ⇒ 单值字段表达不了
② 两个件，各自的承诺：
     data/flow/flows.jsonl         FLOW 实例（flow_id / template / title / main_task / project）
     data/flow/flow-members.jsonl  挂接关系（flow_id, task_id, role=main|sub, action=link|unlink）
   两个都是 append-only：挂错不改历史，追加一条 unlink（末行胜）
③ 卡本身一个字段都不加 ⇒ 与 `stage`/`substage` 零冲突（总裁：那两个不要动）
```

孤儿定义（总裁要的那个数）：**没有任何 flow 愿意要的卡** = 台账里的卡 − 至少挂了一个 flow 的卡。
不是"没阶段"，也不是"没模板"—— 那些是该修的字段，不是孤儿。

子命令：create / link / unlink / show / of / list / orphans / backfill
判据：`tools/_test-flow-instance.py`
"""
import argparse
import json
import os
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# 可指向沙箱（判据件用）：FLOW_DIR / TASK_REGISTRY 环境变量覆盖
FDIR = os.environ.get("FLOW_DIR") or os.path.join(ROOT, "data/flow")
FLOWS = os.path.join(FDIR, "flows.jsonl")
MEMBERS = os.path.join(FDIR, "flow-members.jsonl")
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
# TEMPLATES_JSON 覆盖：验证环境/判据必须能指向自己的模版集（原本硬编码 ⇒
# 验证环境里的模版看不见 ⇒ create 直接 rc=20 E_TEMPLATE_NOT_DOCUMENTED，块 B 判据①）
TPL = os.environ.get("TEMPLATES_JSON") or os.path.join(ROOT, "config/flow/templates.json")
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



def now():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _actor():
    return (os.environ.get("FLOW_ACTOR") or os.environ.get("DSH_CLONE_ID") or "system").strip()


def _read(path):
    out = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    return out


def _append(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def flows():
    """末行胜（同一 flow_id 后写的覆盖先写的）"""
    out = {}
    for r in _read(FLOWS):
        out[str(r.get("flow_id"))] = r
    return out


def members():
    """末行胜（同一 (flow,task) 后写的启用/停用生效）"""
    out = {}
    for r in _read(MEMBERS):
        k = (str(r.get("flow_id")), str(r.get("task_id")))
        out[k] = r
    return out


def live_members():
    """action=link 的才算挂着（unlink 只是把关系作废，不删历史）"""
    return {k: v for k, v in members().items() if str(v.get("action") or "link") == "link"}


def cards():
    out = {}
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                r = json.loads(line)
                out[str(r.get("id"))] = r
    return out


LAST_EMPTY_KIND = ""      # 上一次"空"的性质：absent / unreadable / no_such_id / ""（真空）


def templates():
    """★ 读快照前先校验新鲜度：不新鲜/不可判 ⇒ SystemExit(22)，**不回落成空表**。
    旧写法 `except Exception: return {}` 是"沉默的 0"：读不到与读错了同形，
    再叠上 J4，就变成"模板缺失"的业务缺口——而真因是快照过期。"""
    _require_fresh_snapshot()
    with open(TPL, encoding="utf-8") as f:
        return json.load(f).get("templates") or {}


def next_flow_id(tpl):
    n = 1
    for fid in flows():
        if fid.startswith("FLW-%s-" % tpl):
            try:
                n = max(n, int(fid.rsplit("-", 1)[-1]) + 1)
            except ValueError:
                pass
    return "FLW-%s-%04d" % (tpl, n)


# ───────────────────────── 子命令 ─────────────────────────
def cmd_create(a):
    tpls = templates()
    if a.template not in tpls:
        print(json.dumps({"ok": False, "code": "E_TEMPLATE_NOT_DOCUMENTED",
                          "message": "模版 %s 不在 config/flow/templates.json（可选 %s）"
                                     % (a.template, ",".join(sorted(tpls)))}, ensure_ascii=False))
        return 20
    cs = cards()
    if a.main and a.main not in cs:
        print(json.dumps({"ok": False, "code": "E_TASK_NOT_FOUND",
                          "message": "主 TASK %s 不在台账里" % a.main}, ensure_ascii=False))
        return 20
    fid = a.flow_id or next_flow_id(a.template)
    if fid in flows():
        print(json.dumps({"ok": False, "code": "E_FLOW_EXISTS", "message": "flow_id 已存在：%s" % fid},
                         ensure_ascii=False))
        return 20
    rec = {"flow_id": fid, "template": a.template, "title": a.title or fid,
           "main_task": a.main or "", "project": a.project or "", "created_ts": now(),
           "created_by": _actor(), "basis": a.basis or "手工创建"}
    _append(FLOWS, [rec])
    if a.main:
        _append(MEMBERS, [{"flow_id": fid, "task_id": a.main, "role": "main", "action": "link",
                           "ts": now(), "by": _actor(), "basis": rec["basis"]}])
    print(json.dumps({"ok": True, "code": "FLOW_CREATED", "flow_id": fid, "main_task": rec["main_task"]},
                     ensure_ascii=False))
    return 0


def cmd_link(a):
    fl, cs = flows(), cards()
    if a.flow not in fl:
        print(json.dumps({"ok": False, "code": "E_FLOW_NOT_FOUND", "message": "没有这个 flow：%s" % a.flow},
                         ensure_ascii=False))
        return 20
    bad = [t for t in a.task if t not in cs]
    if bad:
        print(json.dumps({"ok": False, "code": "E_TASK_NOT_FOUND", "message": "卡不在台账里：%s" % bad},
                         ensure_ascii=False))
        return 20
    rows = [{"flow_id": a.flow, "task_id": t, "role": a.role, "action": "link", "ts": now(),
             "by": _actor(), "basis": a.basis or ""} for t in a.task]
    _append(MEMBERS, rows)
    print(json.dumps({"ok": True, "code": "LINKED", "flow_id": a.flow, "n": len(rows),
                      "role": a.role, "tasks": a.task[:8]}, ensure_ascii=False))
    return 0


def cmd_unlink(a):
    if a.flow not in flows():
        print(json.dumps({"ok": False, "code": "E_FLOW_NOT_FOUND"}, ensure_ascii=False))
        return 20
    rows = [{"flow_id": a.flow, "task_id": t, "role": "sub", "action": "unlink", "ts": now(),
             "by": _actor(), "basis": a.basis or "手工解挂"} for t in a.task]
    _append(MEMBERS, rows)
    print(json.dumps({"ok": True, "code": "UNLINKED", "flow_id": a.flow, "n": len(rows)}, ensure_ascii=False))
    return 0


def cmd_show(a):
    fl = flows()
    if a.flow not in fl:
        print(json.dumps({"ok": False, "code": "E_FLOW_NOT_FOUND"}, ensure_ascii=False))
        return 20
    ms = live_members()
    cs = cards()
    mine = [v for (f, t), v in ms.items() if f == a.flow]
    main = [v["task_id"] for v in mine if v.get("role") == "main"]
    subs = [v["task_id"] for v in mine if v.get("role") != "main"]
    out = {"flow": fl[a.flow], "main_tasks": main, "n_sub": len(subs),
           "subs_by_status": {}, "subs_preview": []}
    from collections import Counter
    cnt = Counter(str((cs.get(t) or {}).get("status")) for t in subs)
    out["subs_by_status"] = dict(cnt)
    out["subs_preview"] = [{"id": t, "status": (cs.get(t) or {}).get("status"),
                            "title": str((cs.get(t) or {}).get("title") or "")[:40]} for t in subs[:12]]
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def cmd_of(a):
    ms = live_members()
    out = [v for (f, t), v in ms.items() if t == a.task]
    print(json.dumps({"task": a.task, "n_flows": len(out),
                      "flows": [{"flow_id": v["flow_id"], "role": v.get("role")} for v in out]},
                     ensure_ascii=False, indent=1))
    return 0


def cmd_list(a):
    fl, ms = flows(), live_members()
    rows = []
    for fid, f in fl.items():
        mine = [v for (ff, t), v in ms.items() if ff == fid]
        rows.append({"flow_id": fid, "template": f.get("template"), "title": f.get("title"),
                     "main_task": f.get("main_task"), "n_members": len(mine)})
    rows.sort(key=lambda r: -r["n_members"])
    print(json.dumps({"n_flows": len(rows), "flows": rows}, ensure_ascii=False, indent=1))
    return 0


def cmd_orphans(a):
    """孤儿 = 台账里有卡、但没有任何 flow 挂着它。"""
    cs, ms = cards(), live_members()
    linked = {t for (f, t) in ms}
    orph = [i for i in cs if i not in linked]
    from collections import Counter
    out = {"cards_total": len(cs), "linked_tasks": len(linked & set(cs)),
           "orphans": len(orph), "orphan_rate": round(100.0 * len(orph) / max(1, len(cs)), 2),
           "orphans_by_category": dict(Counter(str(cs[i].get("category")) for i in orph).most_common(10)),
           "sample": orph[:10],
           "judge": {"sum_ok": (len(linked & set(cs)) + len(orph) == len(cs)),
                     "note": "已挂 + 孤儿 必须等于卡片总数"}}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0 if out["judge"]["sum_ok"] else 20


def cmd_backfill(a):
    """从两处既有事实恢复 FLOW 实例（不猜）：
       ① 母卡 + 子卡（台账 parent 关系）⇒ 一个实例，主 TASK = 母卡
       ② data/workflow/instances.jsonl 里的 WF-* （业务线/FT 视角）⇒ 一个实例，
          主 TASK 取该簇里"最有代表性"的卡（有 process_template 者优先，其次最早创建）
    幂等：已存在的 flow_id 跳过。"""
    cs = cards()
    created = []
    # ① parent-child
    kids = {}
    for tid, c in cs.items():
        p = str(c.get("parent") or "").strip()
        if p and p in cs:
            kids.setdefault(p, []).append(tid)
    for parent, subs in kids.items():
        pc = cs[parent]
        tpl = str(pc.get("process_template") or "").strip() or "WO-FIX"
        if tpl not in templates():
            tpl = "WO-FIX"
        fid = "FLW-DAG-%s" % parent.split("-")[-1]
        if fid in flows():
            continue
        _append(FLOWS, [{"flow_id": fid, "template": tpl, "title": "实例 %s（母卡+子卡）" % parent,
                         "main_task": parent, "project": str(pc.get("project") or ""),
                         "created_ts": now(), "created_by": "backfill",
                         "basis": "台账 parent 关系：%s 有 %d 张子卡" % (parent, len(subs))}])
        _append(MEMBERS, [{"flow_id": fid, "task_id": parent, "role": "main", "action": "link",
                           "ts": now(), "by": "backfill", "basis": "母卡"}] +
                 [{"flow_id": fid, "task_id": s, "role": "sub", "action": "link",
                   "ts": now(), "by": "backfill", "basis": "台账 parent=%s" % parent} for s in subs])
        created.append({"flow_id": fid, "n": len(subs) + 1})
    # ② WF-* 业务线
    wf = _read(os.path.join(ROOT, "data/workflow/instances.jsonl"))
    for r in wf:
        wid = str(r.get("id") or "")
        if not wid:
            continue
        fid = "FLW-%s" % wid.replace("WF-", "")
        if fid in flows():
            continue
        # 成员 = 该 business line 的卡（用 workflow-api 的模型算，不另立规则）
        members_ids = _members_from_model(wid)
        if not members_ids:
            continue
        main = _pick_main(members_ids, cs)
        _append(FLOWS, [{"flow_id": fid, "template": str(r.get("template") or "WO-FIX"),
                         "title": str(r.get("title") or wid), "main_task": main,
                         "project": str(r.get("scope_id") or ""), "created_ts": now(),
                         "created_by": "backfill",
                         "basis": "来自 %s（%s）：%d 张卡" % (wid, r.get("basis") or "", len(members_ids))}])
        rows = [{"flow_id": fid, "task_id": main, "role": "main", "action": "link", "ts": now(),
                 "by": "backfill", "basis": "代表卡"}] if main else []
        rows += [{"flow_id": fid, "task_id": t, "role": "sub", "action": "link", "ts": now(),
                  "by": "backfill", "basis": wid} for t in members_ids if t != main]
        _append(MEMBERS, rows)
        created.append({"flow_id": fid, "n": len(rows)})
    print(json.dumps({"ok": True, "created": created, "n_created": len(created)}, ensure_ascii=False, indent=1))
    return 0


def _members_from_model(wid):
    """复用 workflow-view 的挂接推算（不复制规则）：直接读它生成的 model.json。"""
    # ★ VP 2026-11-30：**静默空必须带 empty_kind** —— 否则"文件不存在 / 读不了 / 读了但没这个 id"
    #   三种情况都返回同一个 []，下游会把它们读成同一个业务事实（"这个流程没有成员"）。
    #   这与宽 except 的老毛病同族：把"读不到"和"没有"合成一格。
    global LAST_EMPTY_KIND
    p = os.path.join(ROOT, "reviews-site/data/workflow-model.json")
    if not os.path.exists(p):
        LAST_EMPTY_KIND = "model_file_absent"
        print("  ○ empty_kind=model_file_absent（工作流模型件不存在 ⇒ 成员清单不可判，不是『没有成员』）",
              file=sys.stderr)
        return []
    try:
        with open(p, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError) as e:
        LAST_EMPTY_KIND = "model_unreadable:%s" % type(e).__name__
        print("  ○ empty_kind=model_unreadable:%s（读了但解析不了 ⇒ 成员清单不可判）" % type(e).__name__,
              file=sys.stderr)
        return []
    # 模型文件是 {"workflow": {...}} 包了一层（2026-11-29 实测：顶层只有 workflow/error/generated_at）
    root = m.get("workflow") if isinstance(m.get("workflow"), dict) else m
    LAST_EMPTY_KIND = ""
    for w in (root.get("workflows") or []):
        if str(w.get("id")) == wid:
            mem = [str(x) for x in (w.get("member_ids") or [])]
            if not mem:
                LAST_EMPTY_KIND = "no_members"      # 真空：流程存在但确实没成员
            return mem
    LAST_EMPTY_KIND = "no_such_id"
    print("  ○ empty_kind=no_such_id（模型里没有 %r 这个流程 ⇒ 不是『没有成员』）" % wid, file=sys.stderr)
    return []


def _pick_main(ids, cs):
    """代表卡：有 process_template 者优先 → 状态非终态者优先 → 最早创建"""
    def key(t):
        c = cs.get(t) or {}
        has_tpl = 0 if c.get("process_template") else 1
        terminal = 1 if str(c.get("status")) in ("closed", "verified", "accepted", "done") else 0
        return (has_tpl, terminal, str(c.get("created_ts") or "9"))
    ids = [t for t in ids if t in cs]
    return sorted(ids, key=key)[0] if ids else ""


def main():
    ap = argparse.ArgumentParser(description="FLOW 实例 ↔ TASK 解耦挂接（多对多）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("create"); c.add_argument("--template", required=True)
    c.add_argument("--title", default=""); c.add_argument("--main", default="")
    c.add_argument("--project", default=""); c.add_argument("--flow-id", dest="flow_id", default="")
    c.add_argument("--basis", default=""); c.set_defaults(func=cmd_create)

    l = sub.add_parser("link"); l.add_argument("--flow", required=True)
    l.add_argument("--task", nargs="+", required=True)
    l.add_argument("--role", default="sub", choices=["main", "sub"])
    l.add_argument("--basis", default=""); l.set_defaults(func=cmd_link)

    u = sub.add_parser("unlink"); u.add_argument("--flow", required=True)
    u.add_argument("--task", nargs="+", required=True)
    u.add_argument("--basis", default=""); u.set_defaults(func=cmd_unlink)

    s = sub.add_parser("show"); s.add_argument("--flow", required=True); s.set_defaults(func=cmd_show)
    o = sub.add_parser("of"); o.add_argument("--task", required=True); s2 = o; s2.set_defaults(func=cmd_of)
    sub.add_parser("list").set_defaults(func=cmd_list)
    sub.add_parser("orphans").set_defaults(func=cmd_orphans)
    sub.add_parser("backfill").set_defaults(func=cmd_backfill)
    a = ap.parse_args()
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())
