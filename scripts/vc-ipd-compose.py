#!/usr/bin/env python3
"""vc-ipd-compose 机读路由 · 读 recipes.md / wo-mapping.md 真源，不重复第二套状态机。

真源（唯一）：
  ~/.cursor/skills/vc-ipd-compose/recipes.md
  ~/.cursor/skills/vc-ipd-compose/wo-mapping.md
本脚本只解析上面两个 md 里的表格，不内嵌硬编码的 recipe/映射副本，
避免文档改了脚本没改（或反过来）的漂移。

子命令（与 SKILL.md 示例一致）：
  doctor
  list-recipes
  resolve "<自然语言意图>"
  walk <recipeId> [--wo <woId>]
  map-wo <woId>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# 仓根按脚本自身位置算（scripts/vc-ipd-compose.py 的上两级），不写死用户名/路径。
# 支持 VCOMPANY_ROOT 环境变量覆盖（如需在非标准检出位置运行）。
VC = Path(os.environ.get("VCOMPANY_ROOT") or Path(__file__).resolve().parent.parent)
SKILL_DIR = Path.home() / ".cursor/skills/vc-ipd-compose"
REPO_SKILL_DIR = VC / "skills" / "vc-ipd-compose"
RECIPES_MD = SKILL_DIR / "recipes.md"
WO_MAPPING_MD = SKILL_DIR / "wo-mapping.md"
COMPOSE_SKILL_MD = SKILL_DIR / "SKILL.md"
WORK_ORDERS_DIR = VC / "data/work-orders"


def _fail(msg: str) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def parse_md_table(text: str, after_heading: str | None = None) -> list[dict[str, str]]:
    """解析第一个（或 heading 后第一个）markdown pipe 表为 list[dict]。"""
    if after_heading:
        idx = text.find(after_heading)
        if idx == -1:
            return []
        text = text[idx:]

    lines = text.splitlines()
    rows: list[dict[str, str]] = []
    header: list[str] | None = None
    in_table = False
    for line in lines:
        stripped = line.strip()
        if not stripped.startswith("|"):
            if in_table:
                break
            continue
        cells = [c.strip() for c in stripped.strip("|").split("|")]
        if header is None:
            header = cells
            in_table = True
            continue
        # skip separator row like |---|---|
        if all(re.fullmatch(r":?-{1,}:?", c) for c in cells):
            continue
        row = dict(zip(header, cells))
        rows.append(row)
    return rows


def strip_md_inline(s: str) -> str:
    """去掉行内 code/bold 标记，便于模糊匹配和展示。"""
    s = s.replace("**", "")
    s = re.sub(r"`([^`]*)`", r"\1", s)
    return s.strip()


def load_recipes() -> list[dict[str, str]]:
    if not RECIPES_MD.is_file():
        _fail(f"recipes.md 不存在：{RECIPES_MD}")
    return parse_md_table(RECIPES_MD.read_text(encoding="utf-8"), after_heading="## 全表")


def load_intent_table() -> list[dict[str, str]]:
    """SKILL.md「意图 → Recipe 速查」表。"""
    if not COMPOSE_SKILL_MD.is_file():
        return []
    return parse_md_table(
        COMPOSE_SKILL_MD.read_text(encoding="utf-8"), after_heading="## 意图 → Recipe 速查"
    )


def load_kind_recipe_table() -> list[dict[str, str]]:
    if not WO_MAPPING_MD.is_file():
        _fail(f"wo-mapping.md 不存在：{WO_MAPPING_MD}")
    return parse_md_table(
        WO_MAPPING_MD.read_text(encoding="utf-8"), after_heading="## kind → 默认 Recipe"
    )


def load_field_trigger_table() -> list[dict[str, str]]:
    if not WO_MAPPING_MD.is_file():
        return []
    return parse_md_table(
        WO_MAPPING_MD.read_text(encoding="utf-8"), after_heading="## WO 字段 → 原子触发"
    )


def cmd_list_recipes(_args: argparse.Namespace) -> None:
    rows = load_recipes()
    if not rows:
        _fail("recipes.md 全表解析为空，检查表格格式")
    width = max(len(r.get("Recipe ID", "")) for r in rows)
    for r in rows:
        rid = strip_md_inline(r.get("Recipe ID", ""))
        biz = strip_md_inline(r.get("业务一句话", ""))
        kind = strip_md_inline(r.get("典型 WO kind", ""))
        print(f"{rid.ljust(width)}  {biz}  [kind={kind}]")


def _tokenize(s: str) -> set[str]:
    s = strip_md_inline(s)
    # 中文按字切，英文/数字按词切，便于粗粒度重叠打分
    tokens = set(re.findall(r"[A-Za-z0-9_-]+", s))
    tokens |= set(s)
    tokens -= {" ", "\t", "\n", "、", "，", ",", "/", "·"}
    return tokens


def cmd_resolve(args: argparse.Namespace) -> None:
    query = args.query
    q_tokens = _tokenize(query)
    candidates: list[tuple[float, str, str, str]] = []  # score, recipeId, source, matchedText

    for r in load_recipes():
        rid = strip_md_inline(r.get("Recipe ID", ""))
        biz = strip_md_inline(r.get("业务一句话", ""))
        if not rid:
            continue
        score = len(q_tokens & _tokenize(biz)) / max(1, len(_tokenize(biz)))
        if score > 0:
            candidates.append((score, rid, "recipes.md#业务一句话", biz))

    for r in load_intent_table():
        say = strip_md_inline(r.get("用户说法", ""))
        rid = strip_md_inline(r.get("Recipe", ""))
        if not rid or not say:
            continue
        score = len(q_tokens & _tokenize(say)) / max(1, len(_tokenize(say)))
        # 意图表命中权重更高：用户说法通常更贴近口语查询
        score *= 1.3
        if score > 0:
            candidates.append((score, rid, "SKILL.md#意图速查", say))

    if not candidates:
        print(f"未匹配到 recipe：\"{query}\"（试试 list-recipes 看全表，或换更贴近业务的措辞）")
        return

    candidates.sort(key=lambda t: t[0], reverse=True)
    top_score = candidates[0][0]
    shown = [c for c in candidates if c[0] >= top_score * 0.6][:5]
    for score, rid, source, matched in shown:
        print(f"{rid}\tscore={score:.2f}\t{source}\t{matched}")


def find_wo(wo_id: str) -> dict:
    path = WORK_ORDERS_DIR / f"{wo_id}.json"
    if not path.is_file():
        _fail(f"WO 不存在：{path}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        _fail(f"WO JSON 解析失败：{path} · {exc}")
    return {}


def suggest_recipes_for_kind(kind: str) -> list[str]:
    for row in load_kind_recipe_table():
        if strip_md_inline(row.get("kind", "")) == kind:
            recipe_field = strip_md_inline(row.get("默认 recipe", ""))
            # "R-a → R-b" 或 "R-a / R-b" 都拆开
            return [p.strip() for p in re.split(r"→|/", recipe_field) if p.strip()]
    return []


def triggered_atoms(wo: dict) -> list[tuple[str, str]]:
    """按 wo-mapping.md「WO 字段 → 原子触发」表，对本 WO 实际字段状态给出命中的原子。"""
    hits: list[tuple[str, str]] = []
    field_table = load_field_trigger_table()
    status = wo.get("status") or ""
    checks: list[tuple[str, bool]] = [
        ("verification[].command", bool(wo.get("verification"))),
        ("deliverables[] + links.path", bool(wo.get("deliverables"))),
        ("templateRef", bool(wo.get("templateRef"))),
        ("dependsOn[] 未绿", bool(wo.get("dependsOn"))),
        ("gitStrategy.pathScope 扩展", bool((wo.get("gitStrategy") or {}).get("pathScope"))),
        ("owner.memberId", bool((wo.get("owner") or {}).get("memberId"))),
        ("processRef", bool(wo.get("processRef"))),
        ("status in_review/draft", status in ("in_review", "draft")),
        ("status done", status == "done"),
    ]
    present = dict(checks)
    for row in field_table:
        field = strip_md_inline(row.get("字段", ""))
        atom = strip_md_inline(row.get("触发原子", ""))
        if not field or not atom:
            continue
        for check_name, is_present in present.items():
            if check_name == field and is_present:
                hits.append((field, atom))
                break
    return hits


def cmd_validate_intake(args: argparse.Namespace) -> None:
    path = Path(args.bundle_path)
    if not path.is_file():
        _fail(f"intake bundle 不存在：{path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        _fail(f"JSON 无效：{e}")

    issues: list[str] = []
    if data.get("intakeStatus") != "complete":
        issues.append("intakeStatus 须为 complete")
    if not data.get("recipeId"):
        issues.append("recipeId 必填")

    dc = data.get("deliveryContext")
    if not isinstance(dc, dict):
        issues.append("缺少 deliveryContext 对象")
    else:
        for key in ("intentSummary", "workType"):
            if not dc.get(key):
                issues.append(f"deliveryContext.{key} 必填")
        pa = dc.get("planAlignment")
        if not isinstance(pa, dict) or not pa.get("kind"):
            issues.append("deliveryContext.planAlignment.kind 必填")
        git = dc.get("git")
        if not isinstance(git, dict):
            issues.append("deliveryContext.git 必填")
        else:
            has_branch = "workBranch" in git and git.get("workBranch")
            has_features = isinstance(git.get("features"), list) and len(git["features"]) > 0
            if not has_branch and not has_features:
                issues.append("deliveryContext.git 须含 workBranch 或 features[]（多特性分支）")
            if "baseBranch" not in git:
                issues.append("deliveryContext.git.baseBranch 必填")
            if "allowCommitOnCurrentBranch" not in git:
                issues.append("deliveryContext.git.allowCommitOnCurrentBranch 必填")
        ospec = dc.get("openSpec")
        if not isinstance(ospec, dict) or not ospec.get("changeId"):
            issues.append("deliveryContext.openSpec.changeId 必填（可 none）")
        tc = dc.get("toolchain")
        if not isinstance(tc, dict) or not tc.get("superpowers"):
            issues.append("deliveryContext.toolchain.superpowers 必填")
        integ = dc.get("integration")
        if not isinstance(integ, dict) or not integ.get("strategy"):
            issues.append("deliveryContext.integration.strategy 必填")

    result = {"ok": len(issues) == 0, "issues": issues, "path": str(path)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if issues:
        sys.exit(1)


def cmd_map_wo(args: argparse.Namespace) -> None:
    wo = find_wo(args.wo_id)
    kind = wo.get("kind", "?")
    recipes = suggest_recipes_for_kind(kind)
    print(f"woId       : {wo.get('id')}")
    print(f"kind       : {kind}")
    print(f"status     : {wo.get('status', '(unset)')}")
    print(f"dependsOn  : {wo.get('dependsOn') or []}")
    print(f"deliverables ({len(wo.get('deliverables') or [])}):")
    for d in wo.get("deliverables") or []:
        print(f"  - {d}")
    ver_ids = [v.get("id") for v in (wo.get("verification") or [])]
    print(f"verification ids: {ver_ids}")
    print(f"suggested recipe(s) [kind={kind}]: {recipes or '(未在 wo-mapping.md 找到该 kind)'}")
    hits = triggered_atoms(wo)
    if hits:
        print("触发原子（按已填字段）：")
        for field, atom in hits:
            print(f"  - {field} → {atom}")


def cmd_walk(args: argparse.Namespace) -> None:
    rows = load_recipes()
    row = next(
        (r for r in rows if strip_md_inline(r.get("Recipe ID", "")) == args.recipe_id), None
    )
    if row is None:
        _fail(f"recipe 不存在：{args.recipe_id}（跑 list-recipes 看全表）")
    biz = strip_md_inline(row.get("业务一句话", ""))
    seq = strip_md_inline(row.get("原子序列", ""))
    kind = strip_md_inline(row.get("典型 WO kind", ""))
    print(f"recipe   : {args.recipe_id}")
    print(f"业务     : {biz}")
    print(f"原子序列 : {seq}")
    print(f"典型 kind: {kind}")
    steps = [s.strip() for s in re.split(r"→", seq) if s.strip()]
    if steps:
        print("步骤：")
        for i, step in enumerate(steps, 1):
            print(f"  {i}. {step}")
    if args.wo:
        print()
        print(f"--- 关联 WO {args.wo} ---")
        cmd_map_wo(argparse.Namespace(wo_id=args.wo))


def cmd_doctor(_args: argparse.Namespace) -> None:
    """IPD 真源完备性自检（稳定性入口）。"""
    issues: list[str] = []
    checked: list[str] = []

    compose_files = [
        "SKILL.md",
        "recipes.md",
        "compose-intake.md",
        "input-bundle-schema.md",
        "wo-mapping.md",
        "subagent-matrix.md",
        "four-tools.md",
    ]
    for name in compose_files:
        repo_p = REPO_SKILL_DIR / name
        global_p = SKILL_DIR / name
        if repo_p.is_file():
            checked.append(str(repo_p.relative_to(VC)))
        elif global_p.is_file():
            checked.append(str(global_p))
            issues.append(f"REPO_SKILL_MISSING: skills/vc-ipd-compose/{name}（请 sync 仓镜像）")
        else:
            issues.append(f"COMPOSE_SKILL_MISSING: {name}")

    index = VC / "docs/04-ops/IPD工作手册_V1.md"
    if index.is_file():
        checked.append(str(index.relative_to(VC)))
    else:
        issues.append("IPD_HANDBOOK_MISSING: docs/04-ops/IPD工作手册_V1.md")

    wf = VC / "data/workflows/ipd-tr-workflow-v1.json"
    if wf.is_file():
        try:
            json.loads(wf.read_text(encoding="utf-8"))
            checked.append(str(wf.relative_to(VC)))
        except json.JSONDecodeError as exc:
            issues.append(f"IPD_WORKFLOW_INVALID: {exc}")
    else:
        issues.append("IPD_WORKFLOW_MISSING: data/workflows/ipd-tr-workflow-v1.json")

    wo_templates = [
        "docs/templates/工单_需求.md",
        "docs/templates/工单_设计.md",
        "docs/templates/工单_开发.md",
        "docs/templates/工单_管理.md",
        "docs/templates/工单_问题.md",
        "docs/templates/工单_GIT策略段_V1.md",
        "docs/templates/工单_总裁可读段_V1.md",
    ]
    for rel in wo_templates:
        p = VC / rel
        if p.is_file():
            checked.append(rel)
        else:
            issues.append(f"WO_TEMPLATE_MISSING: {rel}")

    mapping_path = REPO_SKILL_DIR / "wo-mapping.md"
    if not mapping_path.is_file():
        mapping_path = WO_MAPPING_MD
    if mapping_path.is_file():
        rows = parse_md_table(
            mapping_path.read_text(encoding="utf-8"), after_heading="## kind → 默认 Recipe"
        )
        if not rows:
            issues.append("WO_MAPPING_EMPTY: kind→recipe 表解析为空")
        else:
            checked.append(f"{mapping_path.name}#kind→recipe")
    else:
        issues.append("WO_MAPPING_MISSING")

    _scripts = VC / "scripts"
    if str(_scripts) not in sys.path:
        sys.path.insert(0, str(_scripts))
    if str(_scripts / "lib") not in sys.path:
        sys.path.insert(0, str(_scripts / "lib"))
    try:
        from role_l2_truth_source import check as l2_check

        l2 = l2_check(VC, ipd_core=True)
        if not l2["ok"]:
            for m in l2["missing"]:
                issues.append(f"L2_CONTRACT_MISSING: {m}")
        else:
            checked.append("L2 ipd-core contracts")
    except Exception as exc:
        issues.append(f"L2_GATE_ERROR: {exc}")

    result = {"ok": len(issues) == 0, "issues": issues, "checked": checked}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if issues:
        sys.exit(1)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list-recipes", help="列出 recipes.md 全表").set_defaults(func=cmd_list_recipes)

    sp = sub.add_parser("resolve", help="按自然语言意图匹配 recipe")
    sp.add_argument("query")
    sp.set_defaults(func=cmd_resolve)

    sp = sub.add_parser("walk", help="展开 recipe 的原子序列；可选关联 WO")
    sp.add_argument("recipe_id")
    sp.add_argument("--wo", default=None)
    sp.set_defaults(func=cmd_walk)

    sp = sub.add_parser("map-wo", help="按 WO kind 给出默认 recipe + 命中原子")
    sp.add_argument("wo_id")
    sp.set_defaults(func=cmd_map_wo)

    sp = sub.add_parser("validate-intake", help="校验 Compose Intake inputBundle")
    sp.add_argument("bundle_path")
    sp.set_defaults(func=cmd_validate_intake)

    sub.add_parser("doctor", help="IPD 真源完备性自检（稳定性）").set_defaults(func=cmd_doctor)

    return p


def main() -> None:
    args = build_parser().parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
