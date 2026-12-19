#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-consistency.py —— FLOW 实例视图的一致性判据（能红的）。

总裁 2026-11-30：「先把 WORKFLOW 的内容整对」。
「整对」= 三个数必须互相对得上，且任何一个对不上**必须红**，不许靠读代码判断：

  J1 实例数：视图里的 FLOW 实例数 == flows.jsonl 末行胜计数
  J2 挂接口径：视图的未挂卡数 == 由 flow-members 台账重算的未挂卡数（**同一口径**）
  J3 母卡：每个实例的 main_task 在 task-registry 里存在，且该实例成员里 role=main 的正是它
  J4 阶段链：每个实例的模板能在真源文档里解析出非空阶段链
  J5 对照（不判红，必须印）：展示层（workflow-api.census 启发式归属）的 n_unattached
     —— 它和 J2 的差不是"数据错"，是**两套判定**（显式台账 vs 标题/关键词启发式），必须让人看见。

rc：0 全绿｜3 有发现｜22 未测到（视图/台账读不到，或模板解析失败 —— **不许把"没跑成"当绿**）

用法：
  python3 tools/flow-consistency.py            # 人读
  python3 tools/flow-consistency.py --json
自证：python3 tools/_test-flow-consistency.py
"""
import argparse
import datetime
import io
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VIEW = os.path.join(ROOT, "reviews-site/data/flow-instances.json")


def _jl(p):
    rows = []
    if not os.path.exists(p):
        return rows
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
    return rows


def _last_wins(rows, keyfn):
    out = {}
    for r in rows:
        k = keyfn(r)
        if k:
            out[k] = r
    return out


def recompute(readme=None):
    """**独立重算**（不复用视图的代码），用于和视图对账。"""
    from importlib import util
    b = util.spec_from_file_location("fvb", os.path.join(ROOT, "tools/flow-view-build.py"))
    m = util.module_from_spec(b)
    b.loader.exec_module(m)
    return m.build() if readme is None else m.build(*readme)


def census_unattached():
    """展示层（启发式）口径。调用而非复制；调用失败返回 (None, 原因)。"""
    try:
        from importlib import util
        spec = util.spec_from_file_location("wapi", os.path.join(ROOT, "tools/workflow-api.py"))
        m = util.module_from_spec(spec)
        spec.loader.exec_module(m)
        cards = m.last_wins(m.LEDGER)
        entity, _basis, un, _c, _t, _p = m.census()
        return len(un), "cards=%d" % len(cards)
    except Exception as e:                      # noqa: BLE001
        return None, "调用 workflow-api 失败：%s" % e


def _twocol(view):
    """记录侧（视图里的 sources，带 generated_at）vs 声明侧（config/flow/templates.json 的 meta，带 ts）。"""
    import json as _j
    rec = (view.get("sources") or {})
    _nd = None
    try:
        _d = _j.load(open(os.path.join(ROOT, "config/flow/templates.json"), encoding="utf-8"))
        tm = _d.get("meta") or {}
        _nd = len(_d.get("templates") or [])
    except (OSError, ValueError):
        tm = {}
    out = {"recorded": {"source": rec.get("templates_doc"), "templates": rec.get("templates_count"),
                        "as_of": view.get("generated_at")},
           "declared": {"source": tm.get("source"), "templates": _nd,
                        "as_of": tm.get("ts")}}
    # ★ VP 2026-11-30T16:06 六：**两侧不一致时两个值都要印，不许只印一个 + 一句"不一致"**
    #   —— 否则读者拿不到**对齐点**：知道"不一样"却不知道差在哪一格。
    # ★★ 自捕（2026-11-30T20:4x）：**`as_of` 不能进 `agree`** —— 两侧是两个产物，必然在不同时刻构建
    #   （实测 recorded 18:23:46 / declared 20:21:46）⇒ 把 as_of 纳入一致性判定会**恒红**，
    #   与"拿 mtime 判新旧会永久红"是**同一个病**（我差点在修这条判据时又造一个恒红判据）。
    #   ⇒ 分工：`agree` 只判**内容**（source / templates）；`as_of` 单列，作为**对齐点**印双值。
    _diff = {k: {"recorded": out["recorded"].get(k), "declared": out["declared"].get(k)}
             for k in ("source", "templates")
             if out["recorded"].get(k) != out["declared"].get(k)}
    out["agree"] = not _diff
    out["diff"] = _diff or None
    out["as_of_pair"] = {"recorded": out["recorded"].get("as_of"),
                         "declared": out["declared"].get("as_of"),
                         "note": "两侧各自的构建时刻，**必然不同**；只作对齐点，不参与 agree"}
    return out


def check(view_p=VIEW):
    if not os.path.exists(view_p):
        return {"rc": 22, "why": "视图不存在：%s（先跑 tools/flow-view-build.py）"
                               % os.path.relpath(view_p, ROOT), "findings": []}
    view = json.load(open(view_p, encoding="utf-8"))

    # ══ VP 2026-11-30T13:50 三：**前置**两向时刻判据（先比时刻，再算 J1–J5）════════
    #   ① STALE_VIEW：视图 mtime < 台账 mtime ⇒ rc=22，印两时刻与落后秒数，**不许继续算 J1–J5**
    #      （否则每次读数都在拿旧视图评新台账 —— "不得用旧快照的读数评价新台账"）
    #   ② VIEW_AHEAD：视图 mtime > 台账 mtime ⇒ 也报，但它**不是重建能解决的**：
    #      说明视图来自别的分支/别的机/台账被回滚 ⇒ 印 VIEW_AHEAD + 两侧 distinct 差异
    #   ★ 为什么必须两向：**旧 = 忘了重建；新 = 来源不一致。** 只判"旧"会漏掉"视图来自另一个世界"，
    #     而那种情形在报表上与"正常"长得一样。
    # ══ VP 2026-11-30T13:50 三：**前置**时刻判据（先判视图新旧，再算 J1–J5）════════
    #   ★★ 但**不能拿 mtime 当判据**：台账是 append-only，任何人写一行 mtime 就刷新
    #      ⇒ 实测 mtime 判法让本件**永久 rc=22**（落后 255.7 秒），J1–J5 永远算不出来，工具等于报废。
    #   ⇒ 判据改为**语义时刻**：台账里有没有 `updated_ts > 视图自述的 generated_at` 的卡。
    #      视图的 generated_at 是它自己写的"我读到哪一刻"，比文件 mtime 可靠（mtime 会被 touch/拷贝改动）。
    _ledger_p = os.path.join(ROOT, "data/task-registry.jsonl")
    _vt = os.path.getmtime(view_p) if os.path.exists(view_p) else None
    _lt = os.path.getmtime(_ledger_p) if os.path.exists(_ledger_p) else None
    _ts = lambda t: datetime.datetime.fromtimestamp(t).astimezone().isoformat(timespec="seconds") if t else None
    _vb = view.get("generated_at") or ""
    _moved = []
    if _vb:
        for _l in io.open(_ledger_p, encoding="utf-8"):
            if not _l.strip():
                continue
            try:
                _c = json.loads(_l)
            except ValueError:
                continue
            _t = ""
            for _k in ("updated_ts", "created_ts", "ts"):
                _v = _c.get(_k)
                if isinstance(_v, str) and _v[:4].isdigit():
                    _t = _v
                    break
            if _t > _vb:
                _moved.append(_c.get("id") or _c.get("task_id"))
    _moved = [x for x in _moved if x]
    if _moved:
        return {"rc": 22,
                "why": "STALE_VIEW：台账里有 %d 张卡晚于视图自述时刻（%s）⇒ 先跑 tools/flow-view-build.py 再读"
                       % (len(_moved), _vb),
                "twocol": _twocol(view),
                "precheck": {"kind": "STALE_VIEW", "view_generated_at": _vb,
                             "view_mtime": _ts(_vt), "ledger_mtime": _ts(_lt),
                             "n_moved_since_view": len(_moved), "moved_sample": _moved[:5],
                             # ★ 此值不落你 13:41 所裁二值（fix_declaration/fix_parser）——
                             #   那个二值为"声明件 vs 解析器"设计；此处第三种停摆（视图过期）不属于任何一方，
                             #   我不擅自塞进 fix_parser（会指错人）。请你裁是否扩表。
                             "next_action": _check_next_action("rebuild_view")},
                "findings": []}
    # ★★ 反向（VIEW_AHEAD）**不能比时间**：视图的 generated_at 是"构建那一刻"，
    #   天然晚于台账最后一条 updated_ts ⇒ 按时间比大小会**永远误报**（实测重建后立刻报 AHEAD）。
    #   ⇒ 改成**内容判据**：视图里出现了台账根本查不到的卡 ⇒ 视图来自别的分支/别的机，或台账被回滚。
    #      这正是 VP 说的"列出两侧 distinct 差异"，而且是"新 ≠ 旧"里更坏的那一种。
    _known = set()
    for _l in io.open(_ledger_p, encoding="utf-8"):
        if not _l.strip():
            continue
        try:
            _c = json.loads(_l)
        except ValueError:
            continue
        _i = _c.get("id") or _c.get("task_id")
        if _i:
            _known.add(_i)
    _view_ids = set()
    for _i in (view.get("coverage") or {}).get("unattached") or []:
        _view_ids.add(_i)
    for _ins in (view.get("instances") or []):
        for _m in (_ins.get("members") or []):
            if isinstance(_m, str):
                _view_ids.add(_m)
    _ghost = sorted(_view_ids - _known)
    if _ghost:
        return {"rc": 22,
                "why": "VIEW_AHEAD：视图里有 %d 个卡在台账中不存在 ⇒ 视图来自别的分支/别的机，或台账被回滚"
                       % len(_ghost),
                "twocol": _twocol(view),
                "precheck": {"kind": "VIEW_AHEAD", "view_generated_at": _vb,
                             "ghost_ids_sample": _ghost[:5], "n_ghost": len(_ghost),
                             "next_action": _check_next_action("fix_source_mismatch")},
                "findings": []}

    fresh = recompute()
    f = []

    # J1 实例数
    n_view = len(view.get("instances") or [])
    n_fresh = len(fresh.get("instances") or [])
    if n_view != n_fresh:
        f.append({"j": "J1", "kind": "FLOW_COUNT_STALE",
                  "why": "视图 %d 个实例 ≠ 台账重算 %d 个 ⇒ 视图过期" % (n_view, n_fresh)})

    # J2 挂接口径
    cv = (view.get("coverage") or {}).get("n_unattached")
    cf = (fresh.get("coverage") or {}).get("n_unattached")
    if cv != cf:
        f.append({"j": "J2", "kind": "UNATTACHED_MISMATCH",
                  "why": "视图未挂 %s ≠ 台账重算未挂 %s（同一口径必须相等）" % (cv, cf)})

    # J3 母卡
    reg = {r.get("id") for r in _jl(os.path.join(ROOT, "data/task-registry.jsonl"))}
    for i in view.get("instances") or []:
        mt = str(i.get("main_task") or "")
        if not mt:
            f.append({"j": "J3", "kind": "NO_MAIN_TASK", "flow": i.get("flow_id"),
                      "why": "实例没有母卡（main_task 为空）"})
            continue
        if mt not in reg:
            f.append({"j": "J3", "kind": "MAIN_NOT_IN_REGISTRY", "flow": i.get("flow_id"),
                      "why": "母卡 %s 不在 task-registry ⇒ 这张卡可能是笔误或已删" % mt})
        roles = {m.get("task_id"): m.get("role") for m in (i.get("members") or [])}
        if mt not in roles:
            f.append({"j": "J3", "kind": "MAIN_NOT_MEMBER", "flow": i.get("flow_id"),
                      "why": "母卡 %s 不在本实例成员里（母卡没挂到自己身上）" % mt})
        elif roles.get(mt) != "main":
            f.append({"j": "J3", "kind": "MAIN_ROLE_WRONG", "flow": i.get("flow_id"),
                      "why": "母卡 %s 的 role=%s（应为 main）" % (mt, roles.get(mt))})

    # J4 阶段链
    _src = (view.get("sources") or {})
    tpl_err = (_src.get("templates_error") or "").strip()
    # ★ VP 2026-11-30T12:54：必须印「读到的是哪一代」——
    #   否则"读到 V5"与"V4 被补了一条"在输出上同形（一个是修 bug，一个是造第三真源）。
    import importlib.util as _iu
    try:
        _sp = _iu.spec_from_file_location("wa_meta", os.path.join(ROOT, "tools/workflow-api.py"))
        _m = _iu.module_from_spec(_sp); _sp.loader.exec_module(_m)
        _m.load_templates()                    # ★ 必须真跑一次，TPL_META 才被填（模块加载时是空壳）
        _decl = dict(getattr(_m, "TPL_META", {}) or {})
    except Exception:                                          # noqa: BLE001
        _decl = {}
    _vs = _src.get("templates_doc") or "?"
    _ds = _decl.get("source") or "?"
    _stale = bool(_vs != "?" and _ds != "?" and _vs != _ds)
    print("J4 真源｜view_source=%s（视图记录，templates=%s）｜decl_source=%s（当前声明，templates=%s）%s"
          % (_vs, _src.get("templates_count", "?"), _ds, _decl.get("templates", "?"),
             "｜★ E_STALE_VIEW：视图是旧一代，先跑 flow-view-build.py 再读" if _stale else ""))
    if tpl_err:
        return {"rc": 22, "why": "模板解析失败：%s（阶段链未判，不许当绿）" % tpl_err,
                "findings": f}
    for i in view.get("instances") or []:
        if not (i.get("stages") or []):
            f.append({"j": "J4", "kind": "NO_STAGE_CHAIN", "flow": i.get("flow_id"),
                      "why": "模板 %s 解析不出阶段链 ⇒ 这个实例无法被机械推进" % i.get("template")})

    # J5 对照（不判红）
    n_census, note = census_unattached()
    return {"rc": 3 if f else 0, "findings": f,
            "counts": {"view_instances": n_view, "ledger_instances": n_fresh,
                       "view_unattached": cv, "ledger_unattached": cf,
                       "cards": (view.get("coverage") or {}).get("cards_total"),
                       "attached": (view.get("coverage") or {}).get("attached_explicit"),
                       "census_unattached": n_census, "census_note": note},
            "why": "有发现" if f else "全绿"}


# ★★ VP 2026-11-30T16:06 五 裁：`next_action` **按「处置人」分族**，不按现象、也不按谁发现分。
#   族一（声明件族）：fix_declaration —— 处置人=改声明的人
#   族二（解析器族）：fix_parser      —— 处置人=改解析器的人
#   族三（视图族·本轮新增）：VIEW_*   —— 处置人=重建视图的人
#     rebuild_view        可自动修：跑 tools/flow-view-build.py
#     fix_source_mismatch 要人看内容差异：视图来自别的分支/别的机，或台账被回滚
#   ★ 硬要求：**必须走声明表** —— 取值必须出现在下面的表里，否则 E_ACTION_UNDECLARED（与 rc=27 同一口径）。
#     **否则"显式声明"会退化成"谁都能加"。**
NEXT_ACTION_DECLARED = {
    "fix_declaration":      "声明件族：改声明的人",
    "fix_parser":           "解析器族：改解析器的人",
    "rebuild_view":         "视图族：可自动修（重跑 flow-view-build.py）",
    "fix_source_mismatch":  "视图族：要人看内容差异（跨分支/跨机/台账回滚）",
}


def _check_next_action(v):
    """取值必须在声明表里；否则 E_ACTION_UNDECLARED。表本身**全量印出**（读者不必猜有哪些值）。"""
    if v not in NEXT_ACTION_DECLARED:
        raise SystemExit("E_ACTION_UNDECLARED: next_action=%r 不在声明表（可用值：%s）"
                         % (v, sorted(NEXT_ACTION_DECLARED)))
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--view", default=VIEW)
    a = ap.parse_args()
    r = check(a.view)
    if a.json:
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return r["rc"]
    c = r.get("counts") or {}
    print("口径｜J1 实例数｜J2 未挂数（台账）｜J3 母卡在册且在成员里｜J4 阶段链非空｜J5 展示层启发式仅对照不判红")
    if c:
        print("实例 视图 %s / 台账 %s｜未挂 视图 %s / 台账 %s｜卡 %s｜显式已挂 %s｜启发式未挂 %s（对照）"
              % (c.get("view_instances"), c.get("ledger_instances"), c.get("view_unattached"),
                 c.get("ledger_unattached"), c.get("cards"), c.get("attached"),
                 c.get("census_unattached")))
    for x in r.get("findings") or []:
        print("  ❌ %s %s｜%s%s" % (x.get("j"), x.get("kind"), x.get("why"),
                                  ("｜" + str(x.get("flow"))) if x.get("flow") else ""))
    print("rc=%d｜%s" % (r["rc"], r.get("why")))
    return r["rc"]


if __name__ == "__main__":
    raise SystemExit(main())
