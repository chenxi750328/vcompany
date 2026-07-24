#!/usr/bin/env python3
"""WO verification command 反作弊 lint · 禁 ; true / 空 command / 纯存在性验收。

G2（编排器.md）：test -f/-s、ls 路径、echo OK 等不得作为 verification 的唯一判据。
前置：L2 真源 md（skill 所链）必须在盘——见 role-l2-truth-source-gate。

审计扩围（chenkelao-W1执行根因-LINT范围不足-20260717）：
  R1 语法：python3 -c 载荷可 compile
  R2 文件：command 引用的 scripts|tests 路径须在盘（含 Path('scripts')/('x'+'.py') 拼接）
  R3 scope：若声明 pathScope 且本枝 tip 相对 base 有 diff，变更须 ⊆ pathScope（可 --no-tip-scope 关）
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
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


def _extract_python_c_payloads(cmd: str) -> list[str]:
    """抽出 python3 -c '...' / \"...\" 载荷（粗解析，防漏 SyntaxError）。"""
    out: list[str] = []
    for m in re.finditer(
        r"""python3\s+-c\s+(?P<q>['"])(?P<body>(?:\\.|(?!(?P=q)).)*)(?P=q)""",
        cmd,
        flags=re.S,
    ):
        out.append(m.group("body"))
    return out


def _unescape_python_c_payload(body: str) -> str:
    """unicode_escape 还原（仅双重编译 fallback 使用，禁止在 extract 阶段无条件调用）。"""
    try:
        return bytes(body, "utf-8").decode("unicode_escape")
    except Exception:
        return body.replace("\\n", "\n").replace("\\t", "\t").replace('\\"', '"').replace("\\'", "'")


def _python_c_payload_compiles(payload: str) -> tuple[bool, SyntaxError | None]:
    """双重编译：原始文本 compile 成功即合法；仅当原始与 unescape 均失败才视为语法错。"""
    last_err: SyntaxError | None = None
    for candidate in (payload, _unescape_python_c_payload(payload)):
        try:
            compile(candidate, "<python-c>", "exec")
            return True, None
        except SyntaxError as e:
            last_err = e
    return False, last_err


def _lint_python_c_syntax(vid: str, cmd: str) -> list[str]:
    """R1：对 python3 -c 载荷做 compile；语法错则建单不可派。"""
    issues: list[str] = []
    for i, payload in enumerate(_extract_python_c_payloads(cmd)):
        ok, err = _python_c_payload_compiles(payload)
        if ok:
            continue
        e = err or SyntaxError("invalid syntax", ("<python-c>", 1, 0, payload))
        issues.append(
            f"{vid}: python3 -c SyntaxError (R1): {e.msg} line={e.lineno} "
            f"(wo-verify-command-lint; fix command before dispatch)"
        )
    return issues


def _script_paths_from_command(cmd: str) -> list[str]:
    """抽出 command 中 scripts/|tests/ 下脚本路径（含拼接写法）。"""
    found: set[str] = set()
    for m in re.finditer(r"(?:python3\s+|bash\s+|sh\s+)?([\w./-]+\.(?:py|sh))\b", cmd):
        rel = m.group(1).lstrip("./")
        if rel.startswith("scripts/") or rel.startswith("tests/"):
            found.add(rel)
    # Path('scripts')/('vc-traceability-gate'+'.py') 或 Path("scripts")/"x.py"
    for m in re.finditer(
        r"""Path\(\s*['"](scripts|tests)['"]\s*\)\s*/\s*\(\s*['"]([\w.-]+)['"]\s*\+\s*['"](\.py|\.sh)['"]\s*\)""",
        cmd,
    ):
        found.add(f"{m.group(1)}/{m.group(2)}{m.group(3)}")
    for m in re.finditer(
        r"""Path\(\s*['"](scripts|tests)['"]\s*\)\s*/\s*['"]([\w./-]+\.(?:py|sh))['"]""",
        cmd,
    ):
        found.add(f"{m.group(1)}/{m.group(2)}")
    # 'scripts/'+('foo'+'.py') / "scripts/foo.py" 片段
    for m in re.finditer(
        r"""['"](scripts|tests)/['"]\s*\+\s*\(\s*['"]([\w.-]+)['"]\s*\+\s*['"](\.py|\.sh)['"]\s*\)""",
        cmd,
    ):
        found.add(f"{m.group(1)}/{m.group(2)}{m.group(3)}")
    return sorted(found)


def _paths_mentioned_in_text(text: str) -> set[str]:
    """从 deliverable/scope 字符串抽出 scripts/|tests/ 路径。"""
    found: set[str] = set()
    for m in re.finditer(r"(?:scripts|tests)/[\w./-]+\.(?:py|sh)\b", text):
        found.add(m.group(0))
    return found


def _wo_declared_script_paths(wo: dict) -> set[str]:
    """本 WO deliverables + gitStrategy.pathScope 明示的 scripts|tests 路径。"""
    paths: set[str] = set()
    for d in wo.get("deliverables") or []:
        paths.update(_paths_mentioned_in_text(str(d)))
    gs = wo.get("gitStrategy") or {}
    if isinstance(gs, dict):
        for s in gs.get("pathScope") or []:
            s = str(s).strip().lstrip("./")
            if s.endswith("/") or s.endswith("-"):
                continue
            if s.startswith("scripts/") or s.startswith("tests/"):
                paths.add(s)
    return paths


def _collect_r2_exempt_paths(wo: dict) -> set[str]:
    """R2 豁免集合：自产 pathScope/deliverables + dependsOn 生产者明示路径。

    典例 BACKFILL↔TRACE-GATE：BACKFILL dependsOn 含 WO-DEV-TRACE-GATE-01，
    且生产者 deliverables 含 scripts/vc-traceability-gate.py → 缺失时不挡 gate。
    裸引用未来文件（无 dependsOn/自产声明）仍 FAIL-closed。
    """
    exempt = _wo_declared_script_paths(wo)
    for dep_id in wo.get("dependsOn") or []:
        dep_id = str(dep_id).strip()
        if not dep_id.startswith("WO-"):
            continue
        name = dep_id if dep_id.endswith(".json") else f"{dep_id}.json"
        dep_path = VC / "data/work-orders" / name
        if not dep_path.is_file():
            continue
        try:
            dep_wo = json.loads(dep_path.read_text(encoding="utf-8"))
            exempt.update(_wo_declared_script_paths(dep_wo))
        except (OSError, json.JSONDecodeError):
            pass
    return exempt


def _lint_script_paths_exist(
    vid: str, cmd: str, exempt_paths: set[str] | None = None
) -> list[str]:
    """R2：引用脚本须在盘；exempt_paths 含自产/dependsOn 生产者路径时豁免缺失。"""
    exempt = exempt_paths or set()
    issues: list[str] = []
    for rel in _script_paths_from_command(cmd):
        if rel in exempt:
            continue
        p = VC / rel
        if not p.is_file():
            issues.append(
                f"{vid}: command script missing on disk: {rel} "
                f"(R2 tool completeness; 禁引用未来波次未落盘脚本; "
                f"dependsOn 生产者或本 WO pathScope 明示可豁免)"
            )
    return issues


def _path_in_scope(path: str, scopes: list[str]) -> bool:
    path = path.lstrip("./")
    for s in scopes:
        s = str(s).strip().lstrip("./")
        if not s:
            continue
        if s.endswith("/"):
            if path.startswith(s) or path.startswith(s.rstrip("/")):
                return True
        elif path == s or path.startswith(s.rstrip("/") + "/"):
            return True
        # prefix file stem match used in WO evidence paths
        if s.endswith("-") and path.startswith(s):
            return True
    return False


def _lint_tip_path_scope(wo: dict, *, enabled: bool) -> list[str]:
    """R3：相对 merge-base/main 的 tip diff 文件须 ⊆ gitStrategy.pathScope（派发前拦超 scope）。"""
    if not enabled:
        return []
    gs = wo.get("gitStrategy") or {}
    if not isinstance(gs, dict):
        return []
    scopes = gs.get("pathScope") or []
    if not isinstance(scopes, list) or not scopes:
        return []
    wid = str(wo.get("id") or "?")
    base = str(gs.get("baseBranch") or "origin/main").strip()
    try:
        mb = subprocess.run(
            ["git", "-C", str(VC), "merge-base", "HEAD", base],
            capture_output=True,
            text=True,
        )
        if mb.returncode != 0:
            return []
        merge_base = mb.stdout.strip()
        diff = subprocess.run(
            ["git", "-C", str(VC), "diff", "--name-only", f"{merge_base}...HEAD"],
            capture_output=True,
            text=True,
        )
        if diff.returncode != 0:
            return []
        files = [ln.strip() for ln in diff.stdout.splitlines() if ln.strip()]
    except OSError:
        return []
    # 仅当 diff 触及本 WO 相关提交时才严查：文件名含 woId 或 pathScope 前缀已有改动
    if not files:
        return []
    # 若 tip 上没有任何 pathScope 内文件且没有任何超界——跳过
    outside = [f for f in files if not _path_in_scope(f, [str(s) for s in scopes])]
    if not outside:
        return []
    # 启发式：仅当 outside 与「本 WO 近期」相关（commit message 或路径与 wo 交付相关）才报
    # 简化：若 featureBranch 存在且 HEAD 在该枝，且 outside 非空 → 报 R3（与 UQ-PR 同病）
    fb = str(gs.get("featureBranch") or "").strip()
    try:
        br = subprocess.run(
            ["git", "-C", str(VC), "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True,
            text=True,
        )
        head_br = (br.stdout or "").strip()
    except OSError:
        head_br = ""
    if fb and head_br and head_br != fb:
        # 当前不在该 WO 的 feature 枝上 → 不误伤别的枝
        return []
    # 限制报告数量
    sample = outside[:8]
    return [
        f"{wid}: tip diff outside pathScope (R3): {sample}"
        + (f" …(+{len(outside)-8})" if len(outside) > 8 else "")
        + " (扩 CCB scope 或缩提交后再 lint)"
    ]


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


def lint_wo(
    path: Path, *, tip_scope_gate: bool = False, no_tip_scope: bool = False
) -> tuple[list[str], list[str]]:
    """Lint 单 WO；返回 (errors, warnings)。R3 默认 warning，tip_scope_gate 升闸。"""
    wo = json.loads(path.read_text(encoding="utf-8"))
    issues: list[str] = []
    warnings: list[str] = []
    r2_exempt = _collect_r2_exempt_paths(wo)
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
        # R1：python3 -c 语法 compile
        issues.extend(_lint_python_c_syntax(vid, cmd))
        # R2：scripts|tests 路径存在（含 dependsOn/自产豁免）
        issues.extend(_lint_script_paths_exist(vid, cmd, r2_exempt))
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
        if cmd:
            issues.extend(_lint_python_c_syntax(f"dag.{nid}", cmd))
            issues.extend(_lint_script_paths_exist(f"dag.{nid}", cmd, r2_exempt))
    try:
        issues.extend(lint_release_plan(wo))
    except ImportError as e:
        issues.append(f"{wo.get('id') or '?'}: releasePlan lint unavailable: {e}")

    issues.extend(_lint_kind_checklist_map(wo))
    issues.extend(_lint_test_coverage_matrix(wo))

    # checklistRef 工具完备性（非 R2，保留原逻辑）
    for v in wo.get("verification") or []:
        if not isinstance(v, dict):
            continue
        vid = v.get("id") or "?"
        cref = (v.get("checklistRef") or "").strip()
        if cref:
            cref_path = cref.split("#", 1)[0].strip()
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

    # R3：tip diff ⊆ pathScope；默认 warning，--tip-scope 升闸
    if not no_tip_scope:
        r3 = _lint_tip_path_scope(wo, enabled=True)
        if tip_scope_gate:
            issues.extend(r3)
        else:
            warnings.extend(r3)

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
    return issues, warnings


def main() -> int:
    ap = argparse.ArgumentParser(
        description="WO verification command lint (G2 + R1/R2/R3)",
        epilog=(
            "R1: python3 -c SyntaxError → --gate FAIL. "
            "R2: scripts|tests 路径须在盘；dependsOn 生产者或本 WO pathScope 明示可豁免 "
            "(BACKFILL↔TRACE-GATE 典例). "
            "R3: tip diff ⊆ pathScope，默认 warning；加 --tip-scope 与 --gate 升闸。"
        ),
    )
    ap.add_argument("--wo", action="append", default=[])
    ap.add_argument("--gate", action="store_true")
    ap.add_argument(
        "--tip-scope",
        action="store_true",
        help="R3: tip diff 超 pathScope 时与 --gate 一并 FAIL（默认仅 warning）",
    )
    ap.add_argument(
        "--no-tip-scope",
        action="store_true",
        help="禁用 R3 pathScope 检查",
    )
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
    all_warnings: dict[str, list[str]] = {}
    # 真源缺位：整次 lint 失败（与单 WO 无关）——skill 链到的契约 md 必须在盘
    ts_issues = truth_source_issues(VC)
    if ts_issues:
        all_issues["__L2_TRUTH_SOURCE__"] = ts_issues
    for p in paths:
        if p.is_file():
            errs, warns = lint_wo(
                p,
                tip_scope_gate=args.tip_scope,
                no_tip_scope=args.no_tip_scope,
            )
            all_issues[p.name] = errs
            if warns:
                all_warnings[p.name] = warns
        else:
            all_issues[str(p)] = [f"missing file: {p}"]
    ok = not any(all_issues.values())
    out = {"ok": ok, "issues": all_issues}
    if all_warnings:
        out["warnings"] = all_warnings
    print(json.dumps(out, ensure_ascii=False, indent=2))
    if args.gate and not ok:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
