#!/usr/bin/env python3
"""
ipd-plan-check.py — IPD 计划合规审查（L0 计划级门径）

总裁 2026-10-26：「IPD 这种流程类的怎么搞？针对计划搞？比如版本计划A，是否符合 IPD 流程？」

本脚本 = 计划级合规审查器。
用法：
  python3 ipd-plan-check.py <plan.json>          # 审查一个计划
  python3 ipd-plan-check.py --list-standards     # 列出审查标准
  python3 ipd-plan-check.py --init <project>     # 生成合规计划模板

审查逻辑：
  1. 加载 IPD 标准（ipd-plan-standards.json）
  2. 逐条比对计划字段
  3. 缺失/不合规 = FAIL + 具体指出缺什么
  4. 全部通过 = PASS + 盖章（compliance_id）

设计原则：
  - 计划不合规 = 不启动（物理拦截，不是建议）
  - 每条标准有明确的"谁填、填什么、怎么判"
  - 总裁可加/改标准（ipd-plan-standards.json 动态生效）
"""

import json, os, sys, hashlib, datetime
from datetime import datetime

DPT = "/home/cx/dptest"
STANDARDS = os.path.join(DPT, "tools", "ipd-plan-standards.json")
RESULTS_DIR = os.path.join(DPT, "reports", "ipd-plan-checks")
os.makedirs(RESULTS_DIR, exist_ok=True)

# WO 绑定门真源（WO-AUDIT-14 / C12-L4：gate 改动须有对应 WO）
GATE_BINDING_SNAPSHOT = os.path.join(DPT, "reports", "gate-wo-binding.json")
WO_DIR = os.path.join(DPT, "reports", "wo")
BASELINE_POINTER = os.path.join(DPT, "reports", "baseline.json")
BASELINE_DIR = os.path.join(DPT, "data", "baselines")
GATES_PY = os.path.join(DPT, "scripts", "checklist", "gates.py")

def load_standards():
    if not os.path.exists(STANDARDS):
        print(f"❌ 标准文件不存在: {STANDARDS}")
        sys.exit(2)
    d = json.load(open(STANDARDS, encoding="utf-8"))
    return d.get("standards", d if isinstance(d, list) else [])

def check_plan(plan, standards):
    """审查计划，返回 (pass, details)"""
    results = []
    all_pass = True

    for std in standards:
        std_id = std["id"]
        required = std.get("required_fields", [])
        checks = std.get("checks", [])

        # 1. Required fields check
        missing = []
        for field in required:
            # Support nested fields like "tr2.responsible_ag"
            parts = field.split(".")
            val = plan
            for p in parts:
                if isinstance(val, dict):
                    val = val.get(p)
                else:
                    val = None
                    break
            if val is None or val == "" or val == []:
                missing.append(field)
            elif isinstance(val, str) and val.startswith("TODO"):
                missing.append(f"{field} (值为 TODO，未填写)")
            elif isinstance(val, list) and all(isinstance(v, str) and v.startswith("TODO") for v in val):
                missing.append(f"{field} (全部为 TODO，未填写)")

        # 2. Custom checks
        check_failures = []
        for chk in checks:
            chk_type = chk["type"]
            if chk_type == "role_separation":
                # Verify each TR has a different responsible AG than orchestrator
                for tr in ["tr1", "tr2", "tr3"]:
                    ag = plan.get(tr, {}).get("responsible_ag", "")
                    if ag == "chenxiaojiu" or ag == "orchestrator":
                        check_failures.append(f"{tr}.responsible_ag=编排器（IPD 要求独立席位）")
            elif chk_type == "deliverables_present":
                # Each TR must have non-empty deliverables
                for tr in ["tr1", "tr2", "tr3"]:
                    dels = plan.get(tr, {}).get("deliverables", [])
                    if not dels:
                        check_failures.append(f"{tr}.deliverables 为空")
            elif chk_type == "gate_criteria_present":
                for tr in ["tr1", "tr2", "tr3"]:
                    gates = plan.get(tr, {}).get("gate_criteria", [])
                    if not gates:
                        check_failures.append(f"{tr}.gate_criteria 为空")
            elif chk_type == "qa_independent":
                # QA must be a different AG from dev
                qa_ag = plan.get("qa_responsible", "")
                dev_ag = plan.get("tr2", {}).get("responsible_ag", "")
                if qa_ag and dev_ag and qa_ag == dev_ag:
                    check_failures.append(f"QA({qa_ag}) = 开发({dev_ag})，违反独立性")
            elif chk_type == "contains":
                # Field must contain a specific value
                field = chk.get("field", "")
                val_needed = chk.get("value", "")
                parts = field.split(".")
                field_val = plan
                for p in parts:
                    if isinstance(field_val, dict):
                        field_val = field_val.get(p)
                    else:
                        field_val = None
                        break
                if isinstance(field_val, list):
                    if not any(val_needed in str(v) for v in field_val):
                        check_failures.append(f"{field} 缺少「{val_needed}」")
                elif isinstance(field_val, str):
                    if val_needed not in field_val:
                        check_failures.append(f"{field} 缺少「{val_needed}」")
                else:
                    check_failures.append(f"{field} 不存在")

        std_pass = len(missing) == 0 and len(check_failures) == 0
        if not std_pass:
            all_pass = False

        results.append({
            "standard": std_id,
            "name": std["name"],
            "pass": std_pass,
            "missing_fields": missing,
            "check_failures": check_failures,
        })

    return all_pass, results

# ─── WO 绑定门（WO-AUDIT-14 / C12-L4）──────────────────────────────────────
def _file_sha(path):
    try:
        return hashlib.sha256(open(path, "rb").read()).hexdigest()[:16]
    except Exception:
        return None


def _current_baseline():
    try:
        ver = json.load(open(BASELINE_POINTER, encoding="utf-8"))["baseline_version"]
    except Exception:
        return None, None, []
    path = os.path.join(BASELINE_DIR, f"{ver}.json")
    gids = []
    try:
        data = json.load(open(path, encoding="utf-8"))
        gids = [c.get("id") for c in data.get("checks", []) if isinstance(c, dict) and c.get("id")]
    except Exception:
        pass
    return ver, path, gids


def _wo_texts():
    texts = []
    if os.path.isdir(WO_DIR):
        for fn in sorted(os.listdir(WO_DIR)):
            if not fn.endswith(".json"):
                continue
            try:
                d = json.load(open(os.path.join(WO_DIR, fn), encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(d, dict):
                continue
            texts.append(" ".join(str(d.get(k, "")) for k in
                                  ("id", "title", "finding", "action_required", "acceptance_criteria")))
    return texts


def gate_wo_binding():
    """gate 改动（gates.py sha / 判据集变化）须有对应 WO；无对应 WO = FAIL。
    首次运行落快照（基线），不判红 —— 之后任何 gate 改动都必须有 WO 覆盖。"""
    ver, _bl, gids = _current_baseline()
    if not ver:
        print("[gate-wo-binding] FAIL: 无法读取基线版本")
        return 1
    ts = datetime.now().astimezone().isoformat(timespec="seconds")
    cur = {
        "ts": ts,
        "baseline_version": ver,
        "gate_ids": sorted(g for g in gids if g),
        "gates_py_sha256": _file_sha(GATES_PY),
    }
    snap = None
    if os.path.exists(GATE_BINDING_SNAPSHOT):
        try:
            snap = json.load(open(GATE_BINDING_SNAPSHOT, encoding="utf-8"))
        except Exception:
            snap = None
    if snap is None:
        json.dump(cur, open(GATE_BINDING_SNAPSHOT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"[gate-wo-binding] PASS 首次运行已落快照（baseline={ver}, gates={len(cur['gate_ids'])}）ts={ts} rc=0")
        return 0

    old_ids = set(snap.get("gate_ids") or [])
    new_ids = set(cur["gate_ids"])
    changed = []
    if new_ids - old_ids:
        changed.append("gate:" + ",".join(sorted(new_ids - old_ids)))
    if old_ids - new_ids:
        changed.append("removed_gate:" + ",".join(sorted(old_ids - new_ids)))
    if cur["gates_py_sha256"] != snap.get("gates_py_sha256"):
        changed.append("gates.py")

    if not changed:
        print(f"[gate-wo-binding] PASS 无 gate 改动（baseline={ver}, gates={len(cur['gate_ids'])}）ts={ts} rc=0")
        return 0

    wo_texts = _wo_texts()
    missing = []
    for item in changed:
        keys = item.split(":", 1)[1].split(",") if ":" in item else [item]
        if not any(k and k in t for t in wo_texts for k in keys):
            missing.append(item)
    if missing:
        print(f"[gate-wo-binding] FAIL gate 改动无对应 WO：{missing}（改动={changed}）ts={ts} rc=1")
        return 1
    print(f"[gate-wo-binding] PASS gate 改动有 WO 覆盖（改动={changed}）ts={ts} rc=0")
    return 0


def main():
    import _cli
    _cli.parse_args(prog="tools/ipd-plan-check.py",
                    description="IPD 计划审查（位置参: plan_file；--init/--gate-wo-binding 为写模式）",
                    allowed=("--gate-wo-binding", "--init", "--list-standards"))
    if "--gate-wo-binding" in sys.argv:
        return gate_wo_binding()

    if "--list-standards" in sys.argv:
        stds = load_standards()
        print(f"IPD 计划审查标准（{len(stds)} 条）:\n")
        for s in stds:
            print(f"  {s['id']}: {s['name']}")
            print(f"    必填: {s.get('required_fields', [])}")
            print(f"    检查: {[c['type'] for c in s.get('checks', [])]}")
            print()
        return 0

    if "--init" in sys.argv:
        idx = sys.argv.index("--init")
        project = sys.argv[idx + 1] if idx + 1 < len(sys.argv) else "NEW-PROJECT"
        template = {
            "project": project,
            "version": "V100R001",
            "created": datetime.now().astimezone().isoformat(timespec="seconds"),
            "orchestrator": "chenxiaojiu",
            "qa_responsible": "chenfangse",
            "tr1": {
                "name": "需求分析",
                "responsible_ag": "TODO: 系统工程师席位",
                "deliverables": ["需求规格说明", "需求分解矩阵"],
                "gate_criteria": ["需求覆盖 100%", "总裁签字"],
                "timeline": "T+5d"
            },
            "tr2": {
                "name": "设计+实现",
                "responsible_ag": "TODO: 开发席位",
                "deliverables": ["设计文档", "代码+测试", "集成验证报告"],
                "gate_criteria": ["测试通过", "QA 过程审计 PASS", "总裁签字"],
                "timeline": "T+15d"
            },
            "tr3": {
                "name": "验证+验收",
                "responsible_ag": "TODO: 测试席+QA席",
                "deliverables": ["验收报告", "QA 审计记录", "总裁签字"],
                "gate_criteria": ["全部需求验证通过", "QA 审计 PASS", "总裁签字"],
                "timeline": "T+20d"
            },
            "roles": {
                "dev": "TODO: 开发 AG",
                "test": "TODO: 测试 AG",
                "qa": "TODO: QA AG（过程审计）",
                "arch": "TODO: 架构 AG（如适用）",
                "review": "TODO: 评审 AG"
            }
        }
        out = f"/tmp/ipd-plan-{project.lower()}.json"
        json.dump(template, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print(f"✅ 模板已生成: {out}")
        print("   填写 TODO 字段后，运行: python3 ipd-plan-check.py " + out)
        return 0

    # Normal check mode
    if len(sys.argv) < 2:
        print("用法: ipd-plan-check.py <plan.json> | --list-standards | --init <project>")
        return 2

    plan_file = sys.argv[1]
    if not os.path.exists(plan_file):
        print(f"❌ 计划文件不存在: {plan_file}")
        return 2

    plan = json.load(open(plan_file, encoding="utf-8"))
    standards = load_standards()

    print(f"=== IPD 计划合规审查 ===")
    print(f"计划: {plan.get('project', '?')} / {plan.get('version', '?')}")
    print(f"标准: {len(standards)} 条")
    print()

    all_pass, results = check_plan(plan, standards)

    for r in results:
        status = "✅ PASS" if r["pass"] else "❌ FAIL"
        print(f"  {status}  {r['standard']}: {r['name']}")
        if not r["pass"]:
            for m in r["missing_fields"]:
                print(f"         缺: {m}")
            for f in r["check_failures"]:
                print(f"         违规: {f}")
    print()

    if all_pass:
        compliance_id = "IPC-" + hashlib.md5(plan_file.encode()).hexdigest()[:8]
        print(f"✅ 计划合规 — {compliance_id}")
        print(f"   可启动。")
    else:
        print(f"❌ 计划不合规 — 不可启动。")
        print(f"   修复上述 FAIL 项后重新审查。")
        print(f"   如需豁免，走总裁裁决（stage-president-item.py）。")

    # Write result
    result_file = os.path.join(RESULTS_DIR, f"check-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json")
    json.dump({
        "plan": plan_file,
        "project": plan.get("project", "?"),
        "pass": all_pass,
        "results": results,
        "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
    }, open(result_file, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    return 0 if all_pass else 1

if __name__ == "__main__":
    sys.exit(main())
