#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-view-build.py —— 由**显式挂接台账**生成 FLOW 实例视图（单一真源）。

理由（2026-11-30 总裁：「先把 WORKFLOW 的内容整对」「每个 TASK 都能连到 FLOW 实例上」）：
  展示层原先用 workflow-api.census() 的**启发式**归属（R0/R1/R2/R3/R4/R7：标题含 FT、plan 点名、项目关键词）
  来判「挂没挂上」，得出 n_unattached=587；
  而真实挂接台账 data/flow/flow-members.jsonl 里已挂 1523/1617（未挂 94）。
  ⇒ 同一个问题两个数，差 493 张卡。**启发式不是挂接，是猜测。**

本件只做两件：
  ① 读 flows.jsonl（FLOW 实例）+ flow-members.jsonl（挂接，按 (flow,task) 末行胜）+ task-registry.jsonl（卡）
  ② 写 reviews-site/data/flow-instances.json —— 母卡 + 子卡 + 阶段链，**全部可回推**
启发式归属只作为 `suggested` 建议落盘，**不进 attached 计数**（要看建议就自己看，不许冒充事实）。

用法：
  python3 tools/flow-view-build.py            # 写文件
  python3 tools/flow-view-build.py --dry-run  # 只打印摘要
"""
import argparse
import datetime
import io
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLOWS = os.path.join(ROOT, "data/flow/flows.jsonl")
MEMBERS = os.path.join(ROOT, "data/flow/flow-members.jsonl")
REG = os.path.join(ROOT, "data/task-registry.jsonl")
OUT = os.path.join(ROOT, "reviews-site/data/flow-instances.json")
# ★ VP 2026-11-30T13:41 立：**代码里不许写死任何版本的字节**——"当前是哪一版"是裁定，必须写进数据。
#   原实现这里写死了 `..._V4.md`。实测该字面量**并不算错**（V4 mtime Nov16 更新、109091B/1461 行，
#   而 V5 是 Nov11/32857B/415 行；config/flow/templates.json 的 meta.source=V4 且 doc_blob=c62a517d
#   与现盘 V4 逐位一致）——但"它对不对"不该由代码里的字面量来保证：**版本号大 ≠ 更新**。
#   所以这里删掉字面量，改从数据取；数据里没有 ⇒ rc=22 不可判，不许猜一个版本来兜底。
_TPL_DOC_REASON = "unread"     # ok | absent | unreadable:<细节> —— **三态不许并成一个 None**


def _tpl_doc_from_data():
    """真源 = config/flow/templates.json 的 meta.source（派生快照自述它读的是哪一代）。

    ★ 返回值与原因分开记：`None` 只说明"没拿到"，**为什么没拿到**必须留在 _TPL_DOC_REASON 里，
      否则 rc=22 的 next_action 会指向错的人（读不了 ≠ 没声明）。
    """
    global _TPL_DOC_REASON
    import json as _json
    try:
        with io.open(os.path.join(ROOT, "config/flow/templates.json"), encoding="utf-8") as _f:
            d = _json.load(_f)
    except (OSError, ValueError) as _e:
        _TPL_DOC_REASON = "unreadable: %s: %s" % (type(_e).__name__, _e)
        print("  ⚠ 读 config/flow/templates.json 失败：%s: %s" % (type(_e).__name__, _e))
        return None
    src = (d.get("meta") or {}).get("source")
    if not src:
        _TPL_DOC_REASON = "absent"
        return None
    _TPL_DOC_REASON = "ok"
    return os.path.join(ROOT, src)


TPL_DOC = _tpl_doc_from_data()


def _jl(p):
    if not os.path.exists(p):
        return []
    rows = []
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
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
            out[k] = r            # append-only：最后一行是真值
    return out


def template_meta():
    """★ 印「读到的是哪一代」：source / templates 数 / approved_ref。失败返回空 dict（不猜）。"""
    import importlib.util
    try:
        spec = importlib.util.spec_from_file_location(
            "workflow_api_meta", os.path.join(ROOT, "tools/workflow-api.py"))
        mm = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mm)
        mm.load_templates()
        return dict(getattr(mm, "TPL_META", {}) or {})
    except Exception:                                          # noqa: BLE001
        return {}


def load_templates():
    """模板 → 阶段链。**调用** tools/workflow-api.py 的实现，不复制第二份解析（今晚第 N 次同一教训）。

    解析失败必须把原因传给调用方（不许静默返回空 ⇒ 空会被读成"该模板没有阶段"）。
    """
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "workflow_api", os.path.join(ROOT, "tools/workflow-api.py"))
    if spec is None or spec.loader is None:
        return {}, "读不到 tools/workflow-api.py"
    try:
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        tpl, why = m.load_templates()
    except Exception as e:                        # noqa: BLE001
        return {}, "调用 workflow-api.load_templates 失败：%s" % e
    if not tpl:
        return {}, why or "解析结果为空"
    return tpl, ""


def build(flows_p=FLOWS, members_p=MEMBERS, reg_p=REG):
    flows = _last_wins(_jl(flows_p), lambda r: r.get("flow_id"))
    mem = _jl(members_p)
    # 挂接：按 (flow_id, task_id) 末行胜 —— action=unlink 视为解除
    last = {}
    for r in mem:
        k = (str(r.get("flow_id") or ""), str(r.get("task_id") or ""))
        if k[0] and k[1]:
            last[k] = r
    links = {k: r for k, r in last.items() if str(r.get("action") or "link") == "link"}

    cards = _last_wins(_jl(reg_p), lambda r: r.get("id"))
    templates, tpl_err = load_templates()
    tpl_meta = template_meta()

    by_flow = {}
    for (fid, tid), r in links.items():
        by_flow.setdefault(fid, []).append({"task_id": tid, "role": str(r.get("role") or "sub")})

    instances = []
    for fid, f in sorted(flows.items()):
        members = sorted(by_flow.get(fid, []), key=lambda x: (x["role"] != "main", x["task_id"]))
        tpl = str(f.get("template") or "")
        stages = ((templates.get(tpl) or {}).get("stages") or [])
        # 母卡必须在册（在 registry 里），否则这条实例的"母卡"是空的
        main_task = str(f.get("main_task") or "")
        instances.append({
            "flow_id": fid,
            "title": str(f.get("title") or ""),
            "template": tpl,
            "project": str(f.get("project") or ""),
            "main_task": main_task,
            "main_in_registry": main_task in cards,
            "stages": stages,
            "members": members,
            "n_members": len(members),
            "n_members_role_main": sum(1 for m in members if m["role"] == "main"),
        })

    attached = {k[1] for k in links}
    unattached = sorted(cid for cid in cards if cid not in attached)
    return {
        "generated_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
        "sources": {
            "flows": os.path.relpath(flows_p, ROOT),
            "members": os.path.relpath(members_p, ROOT),
            "registry": os.path.relpath(reg_p, ROOT),
            # ★ 数据里没有 ⇒ 不许回落到代码里的字面量（那就等于又把它写死一次）
            "templates_doc": tpl_meta.get("source") or (os.path.relpath(TPL_DOC, ROOT) if TPL_DOC else None),
            "templates_count": tpl_meta.get("templates", 0),
            "templates_approved_ref": tpl_meta.get("approved_ref", ""),
            "templates_error": tpl_err,
        },
        "instances": instances,
        "coverage": {
            "flows_total": len(instances),
            "pending_flows": sorted(set(by_flow) - set(flows)),
            "cards_total": len(cards),
            "attached_explicit": len(attached & set(cards)),
            "attached_rows": len(links),
            "unattached": unattached,
            "n_unattached": len(unattached),
        },
        "templates": {k: v.get("stages") or [] for k, v in templates.items()},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    v = build()
    cov = v["coverage"]
    print("FLOW 实例 %d｜卡 %d｜显式已挂 %d｜未挂 %d｜挂接行 %d｜待收口 flow %d"
          % (cov["flows_total"], cov["cards_total"], cov["attached_explicit"],
             cov["n_unattached"], cov["attached_rows"], len(cov["pending_flows"])))
    bad_main = [i["flow_id"] for i in v["instances"] if not i["main_in_registry"]]
    print("母卡不在册 %d%s" % (len(bad_main), ("：" + "、".join(bad_main[:5])) if bad_main else ""))
    n_nostage = sum(1 for i in v["instances"] if not i["stages"])
    print("阶段链为空 %d" % n_nostage)
    if a.dry_run:
        return 0
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(v, f, ensure_ascii=False, indent=1)
    # ★ VP 2026-11-30T13:41 五：rc=22 必须带 `next_action ∈ {fix_declaration, fix_parser}`（二选一，不许 both/unknown）
    #   理由：「不可判」是一个停摆，停摆必须指向一个人；只说"两者同形"等于把判断推给下一个人。
    if not TPL_DOC:
        # ★ 三态分开印：absent（真没有）／unreadable（读不了）——"读不到"与"没有"读数同形是今天全军踩的坑
        if _TPL_DOC_REASON == "absent":
            print("rc=22 不可判：config/flow/templates.json 的 meta.source **缺失** ⇒ 不知道模板表读的是哪一代文档")
        else:
            print("rc=22 不可判：config/flow/templates.json **读不了**（%s）⇒ 不是『没有声明』，是取不到"
                  % _TPL_DOC_REASON)
        print("  next_action=fix_declaration（去补/修 meta.source；本件不猜版本，也不回落到代码里的字面量）")
        return 22

    print("写入 %s（%d 字节）" % (os.path.relpath(a.out, ROOT), os.path.getsize(a.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
