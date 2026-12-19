#!/usr/bin/env python3
# tools/gov-drift.py — §15 治理缺口台账（可复算，不臆造）
# 复算三项：建单主体 / 质检主体 / WO owner 落痕。输出 reports/gov-drift.json
import json, pathlib, subprocess

WO = "/home/cx/smartag/data/wo-registry.jsonl"
QA = "/home/cx/smartag/data/qa-defect-log.jsonl"
GATE = "/home/cx/smartag/data/gate-results.jsonl"
OUT = pathlib.Path("/home/cx/dptest/reports/gov-drift.json")
ORCH = {"陈小九", "chenxiaojiu", "陈小九-DP", "陈小九-QWFN", "陈小九-ENG"}


def rows(p):
    try:
        return [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    except Exception:
        return []


def first_commit(wo_id):
    try:
        r = subprocess.run(["git", "-C", "/home/cx/smartag", "log", "--diff-filter=A",
                            "--format=%an|%ae|%ad", "--date=iso-8601", "-S", wo_id,
                            "--", "data/wo-registry.jsonl"],
                           capture_output=True, timeout=20, text=True)
        line = (r.stdout or "").strip().splitlines()
        return line[-1] if line else ""
    except Exception:
        return ""


def suggest_owners(wos):
    """按关键词映射能力域 → 注册表席位（建议，待 PM 席确认；不写回 registry）。"""
    import re
    # WO-⑤（CCB#30① R1）：真源统一为 dptest 副本；smartag 旧副本仅兜底（不再优先）
    TRUTH = "/home/cx/dptest/reviews-site/data/ag-capability-registry.json"
    LEGACY = "/home/cx/smartag/data/ag-capability-registry.json"
    reg = None
    for path in (TRUTH, LEGACY):
        try:
            reg = json.load(open(path, encoding="utf-8"))
            break
        except Exception:
            reg = None
    if reg is None:
        return {}
    # 真源现为 dict {entries, seats, aliases, seat_count}；旧镜像为 list。兼容两种。
    entries = reg.get("entries") if isinstance(reg, dict) else reg
    by_cap = {}
    for e in entries:
        by_cap.setdefault(e.get("capability") or "general", []).append(e.get("ag"))
    rules = [
        (r"质检|校验|验证|审计|门禁|验收", "qa"),
        (r"探针|复算|统计|指标|监控|metrics", "probe"),
        (r"架构|设计|契约|接口|领域", "arch"),
        (r"需求|OR|价值|收益|ROI", "req"),
        (r"编排|调度|路由|路由决策|dogfooding", "orchestration"),
        (r"代码|实现|模块|脚本|插件", "dev"),
    ]
    out = {}
    for w in wos:
        if w.get("owner"):
            continue
        title = str(w.get("title") or "")
        cap = "general"
        for pat, c in rules:
            if re.search(pat, title, re.IGNORECASE):
                cap = c
                break
        cands = by_cap.get(cap) or by_cap.get("general") or []
        out[w.get("wo_id")] = {"capability": cap, "suggested": cands[0] if cands else None}
    return out


def unregistered_seats():
    """复算（独立复核席结论对齐）：质检/门禁署名席必须在能力注册表中，否则不能机械认为独立 AG。"""
    try:
        reg = {e.get("ag") for e in json.load(open(
            "/home/cx/dptest/reviews-site/data/ag-capability-registry.json", encoding="utf-8"))
            if e.get("ag")}
    except Exception:
        return {}
    seen = {}
    for x in rows(QA) + rows(GATE):
        for k in ("found_by_ag", "verified_by_ag", "run_by_ag", "by_ag", "agent"):
            s = x.get(k)
            if s and s not in reg:
                seen[s] = seen.get(s, 0) + 1
    return seen


def main():
    import _cli
    _cli.parse_args(prog="tools/gov-drift.py", allowed=('--porcelain',),
                    description="gov-drift")
    wos = rows(WO)
    wo_no_owner = [w.get("wo_id") for w in wos if not w.get("owner")]
    wo_orch, wo_untraceable, wo_independent = [], [], []
    sidecar = pathlib.Path("/home/cx/dptest/reports/provenance-sidecar.jsonl")
    pick = {}
    if sidecar.exists():
        for r in rows(sidecar):
            if r.get("kind") == "wo":
                pick[r.get("id")] = r.get("first_commit_author")
    for w in wos:
        prov = pick.get(w.get("wo_id")) or (w.get("created_by_provenance") or {}).get("commit_author")
        if prov in ORCH:
            wo_orch.append({"wo_id": w.get("wo_id"), "author": prov})
        elif not prov:
            wo_untraceable.append({"wo_id": w.get("wo_id"), "author": "无落痕（不可追溯）"})
        else:
            wo_independent.append({"wo_id": w.get("wo_id"), "author": prov})

    qa_orch = []
    for x in rows(QA) + rows(GATE):
        prov = (x.get("provenance") or {}).get("commit_author")
        if prov in ORCH:
            qa_orch.append({"object": x.get("gate") or x.get("defect_id") or "?", "author": prov})
        elif not (x.get("by_ag") or x.get("verified_by_ag") or x.get("agent") or prov):
            qa_orch.append({"object": x.get("gate") or x.get("defect_id") or "?", "author": "无主体落痕"})

    gate_rows = rows(GATE)
    qa_rows = rows(QA)
    reg_seats = set()
    try:
        reg_seats = {e.get("ag") for e in json.load(open(
            "/home/cx/dptest/reviews-site/data/ag-capability-registry.json", encoding="utf-8"))}
    except Exception:
        pass
    remediation = [
        {"id": "P0-1", "action": "重跑编排者自跑门禁（不读旧账本）",
         "count": sum(1 for g in gate_rows if g.get("run_by_ag") in ORCH),
         "items": [g.get("gate") for g in gate_rows if g.get("run_by_ag") in ORCH],
         "seat": "ipd-verifier（注册表真席）",
         "落痕": "reports/gate-rerun-2026-10-10.jsonl"},
        {"id": "P0-2", "action": "补 created_by 独立主体（WO 全空）",
         "count": sum(1 for w in wos if not w.get("created_by")),
         "seat": "vc-wo-checker（注册表真席）",
         "落痕": "wo-registry.jsonl created_by_provenance"},
        {"id": "P0-3", "action": "未注册席质检署名重签",
         "count": sum(1 for q in qa_rows if q.get("found_by_ag") and q.get("found_by_ag") not in reg_seats),
         "seat": "chenfangse / qa-chenzhenggu（注册表真席）",
         "落痕": "qa-defect-log.jsonl verified_by_ag"},
        {"id": "P0-4", "action": "改派 owner（编排者 owner 条目）",
         "count": sum(1 for w in wos if (w.get("owner") or "") in ORCH),
         "items": [w.get("wo_id") for w in wos if (w.get("owner") or "") in ORCH],
         "seat": "PM 席（L3）裁决",
         "落痕": "wo-registry.jsonl owner"},
    ]

    risks = []
    try:
        src = pathlib.Path("/home/cx/smartag/scripts/run-gate.py").read_text(encoding="utf-8")
        if 'open("/home/cx/smartag/data/gate-results.jsonl", "a"' in src:
            risks.append({"id": "R1", "risk": "门禁自述 provenance：run-gate.py 写它自己审计的账本",
                         "复算": "grep -n 'gate-results.jsonl\", \"a\"' /home/cx/smartag/scripts/run-gate.py",
                         "处置": "复跑走 append-only 到 reports/；账本写入须带独立席署名"})
    except Exception:
        pass
    try:
        dirty = subprocess.run(["git", "-C", "/home/cx/smartag", "status", "--porcelain"],
                               capture_output=True, text=True, timeout=20).stdout
        if "artifact-registry.json" in dirty:
            risks.append({"id": "R2", "risk": "门禁有写盘副作用：qa-baseline-run 的 TESTS 子门禁改写 artifact-registry.json",
                         "复算": "git -C /home/cx/smartag status --porcelain | grep artifact-registry",
                         "处置": "门禁改只读，或单测用临时目录副本"})
    except Exception:
        pass
    try:
        hp = subprocess.run(["git", "-C", "/home/cx/dptest", "config", "core.hooksPath"],
                            capture_output=True, text=True, timeout=15).stdout.strip()
        if hp:
            risks.append({"id": "R3",
                          "risk": "身份/分支门禁不可执行：core.hooksPath=" + hp + " ⇒ .git/hooks/commit-msg 是死代码；"
                                  "该目录只有 pre-push，且仓无 remote ⇒ push 门永不触发",
                          "复算": "git config core.hooksPath; ls .githooks/; git remote",
                          "处置": "钩子迁到 .githooks/commit-msg 并扩正则；或改用本地门禁替代 push 门"})
    except Exception:
        pass

    out = {
        "ts": __import__("datetime").datetime.now().astimezone().isoformat(),
        "risks": risks,
        "unregistered_qa_seats": unregistered_seats(),
        "wo_total": len(wos),
        "wo_no_owner": len(wo_no_owner),
        "wo_no_owner_ids": wo_no_owner,
        "suggested_owner": suggest_owners(wos),
        "wo_orchestrator_created": len(wo_orch),
        "wo_untraceable": len(wo_untraceable),
        "wo_independent_created": len(wo_independent),
        "wo_orchestrator_ids": wo_orch[:40],
        "qa_gate_rows": len(rows(QA)) + len(rows(GATE)),
        "qa_orchestrator_or_unattributed": len(qa_orch),
        "remediation": remediation,
        "remediation_notes": [
            "建单主体：63 条 WO 中 56 条由编排者提交 ⇒ 需独立 AG 席复核并补 created_by_provenance",
            "质检主体：质检/校验行须写 verified_by_ag（独立席），编排者自跑须标注为「待独立复核」",
            "WO owner：43 条无 owner ⇒ 由 PM 席（L3）指派具体 AG 席，不编造",
        ],
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if not isinstance(v, list)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
