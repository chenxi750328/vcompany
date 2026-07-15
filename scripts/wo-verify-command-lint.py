#!/usr/bin/env python3
"""WO verification command 反作弊 lint · 禁 ; true / 空 command / 纯存在性验收。

G2（编排器.md）：test -f/-s、ls 路径、echo OK 等不得作为 verification 的唯一判据。
前置：L2 真源 md（skill 所链）必须在盘——见 role-l2-truth-source-gate。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from vcompany_paths import VC

from wo_release_plan_lib import lint_release_plan

_LIB = Path(__file__).resolve().parent / "lib"
if str(_LIB) not in sys.path:
    sys.path.insert(0, str(_LIB))
from role_l2_truth_source import truth_source_issues  # noqa: E402

BANNED = (
    re.compile(r";\s*true\s*$"),
    re.compile(r"^\s*true\s*$"),
    re.compile(r"^\s*echo\s+OK\s*$", re.I),
)

# 整条 command 仅为存在性检查（可带简单 &&/|| 链，但每个原子都是存在性）
EXISTENCE_ATOM = re.compile(
    r"^\s*(?:test\s+-[fs]\s+\S+|ls\s+\S+|\[+\s+-?[fs]\s+\S+\s*\]+)\s*$"
)

# kind-map 真源：WO.kind 在映射表时 verification 须锚定对应 checklist（C-A 代码卡点）
WO_KIND_CHECKLIST_MAP = VC / "data/ops/wo-kind-checklist-map-v1.json"

# TEST/测试交付：verification 须引用覆盖矩阵 gate 或 Q-TST-COV-* / Q-TST-REV-INDEP
# （WO-MGMT-WO-LINT-TEST-COV-01 升闸；mgmt 等非 test kind 不触发）
COV_MATRIX_REF_MARKERS = (
    "m0-test-coverage-matrix-gate",
    "coverage-matrix",
    "Q-TST-COV",
    "Q-TST-REV-INDEP",
)

# 启发式：deliverables 含测试交付件时，即便 kind 非 test 也升闸
_TEST_DELIVERABLE_MARKERS = (
    "测试用例",
    "测试方案",
    "test case",
    "test plan",
    "checklists/test-v1",
    "交付件_测试",
)


def _split_chain(cmd: str) -> list[str]:
    # 粗分 && / || / ;
    parts = re.split(r"\s*(?:&&|\|\||;)\s*", cmd.strip())
    return [p for p in parts if p]


def _is_existence_only(cmd: str) -> bool:
    atoms = _split_chain(cmd)
    if not atoms:
        return False
    return all(EXISTENCE_ATOM.match(a) is not None for a in atoms)


def _kind_map_checklist_path(entry: object) -> str:
    if isinstance(entry, str):
        return entry.split("#", 1)[0].strip()
    if isinstance(entry, dict):
        raw = (
            entry.get("checklist")
            or entry.get("checklistPath")
            or entry.get("path")
            or ""
        )
        return str(raw).split("#", 1)[0].strip()
    return ""


def _kind_map_quality_goal_ids(entry: object) -> set[str]:
    if isinstance(entry, dict):
        raw = entry.get("defaultQualityGoalIds") or entry.get("qualityGoalIds") or []
        if isinstance(raw, list):
            return {str(x).strip() for x in raw if str(x).strip()}
    return set()


def _lint_kind_checklist_map(wo: dict) -> list[str]:
    """wo-kind-checklist-map-v1：mapped kind 的 verification 须 checklistRef 或 qualityGoalId 对齐。"""
    issues: list[str] = []
    kind = str(wo.get("kind") or "").strip().lower()
    if not kind or not WO_KIND_CHECKLIST_MAP.is_file():
        return issues
    try:
        mp = json.loads(WO_KIND_CHECKLIST_MAP.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        issues.append(f"wo-kind-checklist-map-v1: unreadable: {e}")
        return issues
    kinds = mp.get("kinds") or mp.get("map") or mp
    if not isinstance(kinds, dict) or kind not in kinds:
        return issues
    entry = kinds[kind]
    checklist_path = _kind_map_checklist_path(entry)
    allowed_qg = _kind_map_quality_goal_ids(entry)
    for v in wo.get("verification") or []:
        if not isinstance(v, dict):
            continue
        vid = v.get("id") or "?"
        cref = str(v.get("checklistRef") or "").strip()
        cref_path = cref.split("#", 1)[0].strip()
        qgid = str(v.get("qualityGoalId") or "").strip()
        ok = False
        if checklist_path and cref_path == checklist_path:
            ok = True
        elif qgid and qgid in allowed_qg:
            ok = True
        if not ok:
            issues.append(
                f"{vid}: wo-kind-checklist-map-v1 kind={kind} requires "
                f"checklistRef→{checklist_path} or qualityGoalId∈map; "
                f"got checklistRef={cref!r} qualityGoalId={qgid!r}"
            )
    return issues


def _wo_has_test_deliverable(wo: dict) -> bool:
    """启发式：deliverables 指向测试用例/方案等交付件。"""
    dels = wo.get("deliverables") or []
    if not isinstance(dels, list):
        return False
    blob = "\n".join(str(d) for d in dels)
    blob_l = blob.lower()
    for m in _TEST_DELIVERABLE_MARKERS:
        if m.lower() in blob_l or m in blob:
            return True
    return False


def _requires_test_coverage_matrix(wo: dict) -> bool:
    """kind∈{test,TEST}，或 id 为 WO-TEST-*，或含测试交付件 → 强制覆盖矩阵引用。"""
    kind = str(wo.get("kind") or "").strip()
    if kind.lower() == "test" or kind == "TEST":
        return True
    wid = str(wo.get("id") or "").strip().upper()
    if wid.startswith("WO-TEST-"):
        return True
    return _wo_has_test_deliverable(wo)


def _verification_text_blob(wo: dict) -> str:
    parts: list[str] = []
    for v in wo.get("verification") or []:
        if not isinstance(v, dict):
            continue
        for k in (
            "id",
            "command",
            "checklistRef",
            "qualityGoalId",
            "action",
            "evidence",
            "expect",
            "processRef",
        ):
            parts.append(str(v.get(k) or ""))
    return "\n".join(parts)


def _has_coverage_matrix_ref(wo: dict) -> bool:
    blob = _verification_text_blob(wo)
    return any(m in blob for m in COV_MATRIX_REF_MARKERS)


def _lint_test_coverage_matrix(wo: dict) -> list[str]:
    """TEST/测试交付 WO：verification 须引用 coverage-matrix gate 或 Q-TST-COV-*/REV-INDEP。"""
    if not _requires_test_coverage_matrix(wo):
        return []
    if _has_coverage_matrix_ref(wo):
        return []
    wid = wo.get("id") or "?"
    kind = wo.get("kind") or "?"
    return [
        f"{wid}: kind={kind} test/TEST (or test-deliverable) requires "
        f"verification ref to m0-test-coverage-matrix-gate / coverage-matrix "
        f"or checklist Q-TST-COV-* / Q-TST-REV-INDEP"
    ]


def lint_wo(path: Path) -> list[str]:
    wo = json.loads(path.read_text(encoding="utf-8"))
    issues: list[str] = []
    for v in wo.get("verification") or []:
        vid = v.get("id") or "?"
        cmd = (v.get("command") or "").strip()
        if cmd is None or cmd == "":
            # 人工/总裁验收：须显式 execKind，禁止静默空 command
            kind = (v.get("execKind") or "").strip().lower()
            actor = (v.get("actor") or "").strip().lower()
            human_ok = kind in ("president", "human", "vp") or actor.startswith(
                ("human-president", "human-vp", "human-")
            )
            if not human_ok:
                issues.append(
                    f"{vid}: empty command (set execKind=president|human 或填机判 command)"
                )
            continue
        for pat in BANNED:
            if pat.search(cmd):
                issues.append(f"{vid}: banned pattern in command")
        if _is_existence_only(cmd):
            issues.append(
                f"{vid}: existence-only command banned "
                f"(test -f/-s / ls 不得作唯一验收；须 gate/pytest/内容断言)"
            )
    wf = wo.get("workflow")
    dag: list = []
    if isinstance(wf, dict):
        dag = wf.get("dag") or []
    elif isinstance(wf, list):
        dag = wf
    for n in dag:
        if not isinstance(n, dict):
            continue
        verify = n.get("verify") or {}
        cmd = (verify.get("command") if isinstance(verify, dict) else "") or ""
        cmd = str(cmd).strip()
        nid = n.get("id") or "?"
        for pat in BANNED:
            if cmd and pat.search(cmd):
                issues.append(f"dag.{nid}: banned verify command")
        if cmd and _is_existence_only(cmd):
            issues.append(f"dag.{nid}: existence-only verify banned")
    try:
        issues.extend(lint_release_plan(wo))
    except ImportError as e:
        issues.append(f"{wo.get('id') or '?'}: releasePlan lint unavailable: {e}")

    issues.extend(_lint_kind_checklist_map(wo))
    issues.extend(_lint_test_coverage_matrix(wo))

    # 工具完备性：checklistRef / command 引用的仓库内脚本须存在（避免 lint 绿但关单工具已丢）
    for v in wo.get("verification") or []:
        if not isinstance(v, dict):
            continue
        vid = v.get("id") or "?"
        cref = (v.get("checklistRef") or "").strip()
        if cref:
            cref_path = cref.split("#", 1)[0].strip()
            # 仅当指向「标准 checklist / gate」时做完备性检查；
            # 历史 WO 常把 ISSUE/其它路径误写入 checklistRef，勿一律当工具缺失
            if (
                cref_path.startswith("data/role-standards/")
                or "/checklists/" in cref_path
                or cref_path.startswith("data/role-standards/gates/")
            ):
                if not (VC / cref_path).is_file():
                    issues.append(
                        f"{vid}: checklistRef missing on disk: {cref_path} "
                        f"(tool completeness; restore before lint-pass)"
                    )
        cmd = (v.get("command") or "").strip()
        if not cmd:
            continue
        for m in re.finditer(
            r"(?:python3\s+|bash\s+|sh\s+)?([\w./-]+\.(?:py|sh))\b", cmd
        ):
            rel = m.group(1).lstrip("./")
            if rel.startswith("scripts/") or rel.startswith("tests/"):
                if not (VC / rel).is_file():
                    issues.append(
                        f"{vid}: command script missing on disk: {rel} "
                        f"(tool completeness)"
                    )

    # peerReview 终态须有 outbox 留痕（流程内门禁；陈克劳 AP-PEER-DECLARED）
    pr = wo.get("peerReview") or wo.get("peerReviewer")
    if pr is not None and pr != "" and pr != {}:
        mid = pr if isinstance(pr, str) else (pr.get("memberId") or pr.get("id") or "")
        mid = str(mid).strip()
        if not mid:
            issues.append("peerReview declared without memberId")
        elif wo.get("peerWaived") is not True and wo.get("status") in (
            "awaiting_acceptance",
            "done",
            "closed",
        ):
            try:
                _scripts = Path(__file__).resolve().parent
                if str(_scripts) not in sys.path:
                    sys.path.insert(0, str(_scripts))
                from vp_inflow_peer import peer_outbox_hits

                hits = peer_outbox_hits(VC, str(wo.get("id") or ""), mid)
                if not hits:
                    issues.append(
                        f"peerReview={mid} but no outbox JSON for {wo.get('id')} "
                        f"(vp-inflow-process-gate --mode peer-declared)"
                    )
            except Exception as e:
                issues.append(f"peerReview check error: {e}")
    return issues


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wo", action="append", default=[])
    ap.add_argument("--gate", action="store_true")
    ap.add_argument("--all-active", action="store_true")
    ap.add_argument("--all", action="store_true", help="lint 全部 WO-*.json")
    args = ap.parse_args()
    paths: list[Path] = []
    if args.all:
        paths = sorted((VC / "data/work-orders").glob("WO-*.json"))
    elif args.all_active:
        for fp in sorted((VC / "data/work-orders").glob("WO-*.json")):
            wo = json.loads(fp.read_text(encoding="utf-8"))
            if wo.get("status") not in ("done", "closed", "cancelled"):
                paths.append(fp)
    for wid in args.wo:
        w = wid.strip()
        p = Path(w)
        if p.suffix == ".json" and p.is_file():
            paths.append(p)
        else:
            name = w if w.endswith(".json") else f"{w}.json"
            if name.startswith("WO-"):
                paths.append(VC / "data/work-orders" / name)
            else:
                paths.append(VC / "data/work-orders" / f"WO-{name}")
    if not paths:
        paths = [VC / "data/work-orders/WO-MGMT-M0-STACK-01.json"]
    all_issues: dict[str, list[str]] = {}
    # 真源缺位：整次 lint 失败（与单 WO 无关）——skill 链到的契约 md 必须在盘
    ts_issues = truth_source_issues(VC)
    if ts_issues:
        all_issues["__L2_TRUTH_SOURCE__"] = ts_issues
    for p in paths:
        if p.is_file():
            all_issues[p.name] = lint_wo(p)
        else:
            all_issues[str(p)] = [f"missing file: {p}"]
    ok = not any(all_issues.values())
    print(json.dumps({"ok": ok, "issues": all_issues}, ensure_ascii=False, indent=2))
    if args.gate and not ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
