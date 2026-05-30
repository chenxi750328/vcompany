#!/usr/bin/env python3
"""从 tr1-or-list.json 渲染 TR1-OR列表_V1.md（九项模版）。"""
from __future__ import annotations

import json
from pathlib import Path

VC = Path(__file__).resolve().parents[1]
JSON_PATH = VC / "data" / "tr1-or-list.json"
OUT = VC / "docs" / "03-ipd" / "TR1-OR列表_V1.md"

REQUIRED = (
    "title",
    "description",
    "value",
    "customerAndScenarios",
    "acceptanceCases",
    "specConstraints",
    "submittedBy",
    "submittedAt",
    "dueAt",
)


def fmt_list(items: list) -> str:
    if not items:
        return "—"
    if all(isinstance(x, str) for x in items):
        return "<br>".join(f"{i + 1}. {x}" for i, x in enumerate(items))
    return str(items)


def render_or(o: dict) -> str:
    ac = fmt_list(o.get("acceptanceCases") or [])
    sc = fmt_list(o.get("specConstraints") or [])
    anchor = o.get("orAnchor") or "—"
    extra = []
    if o.get("parentOr"):
        extra.append(f"父 OR：`{o['parentOr']}`")
    if o.get("status"):
        extra.append(f"状态：{o['status']}")
    if o.get("priority"):
        extra.append(f"优先级：{o['priority']}")
    if o.get("tr1Notes"):
        notes = o["tr1Notes"]
        if isinstance(notes, list):
            extra.append("TR1 备注：" + "；".join(notes))
        else:
            extra.append(f"TR1 备注：{notes}")
    meta = " · ".join(extra) if extra else ""

    return f"""### {o['orId']} · {o['title']}

| 字段 | 内容 |
|------|------|
| **需求标题** | {o['title']} |
| **需求描述** | {o['description']} |
| **需求价值** | {o['value']} |
| **客户和使用场景** | {o['customerAndScenarios']} |
| **验收用例** | {ac} |
| **规格约束** | {sc} |
| **提交人** | {o['submittedBy']} |
| **提交时间** | {o['submittedAt']} |
| **希望完成时间** | {o['dueAt']} |
| **orAnchor** | `{anchor}` |
{('| **补充** | ' + meta + ' |') if meta else ''}
"""


def main() -> None:
    data = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    ors = data.get("ors") or []
    lines = [
        "# TR1 · OR 列表（虚拟公司 v1）· V1",
        "",
        "> **机读**：[`data/tr1-or-list.json`](../../data/tr1-or-list.json)  ",
        "> **模版**：[`TR1-OR模版_V1.md`](TR1-OR模版_V1.md)（九项必填）  ",
        "> **规范**：《集成研发规范》§9 TR1 准入 — OR 已录入看板  ",
        "> **说明**：本表为 **vcompany 项目 OR**，与 Workflow 仓 `/api/ors` **无关**。",
        "",
        "---",
        "",
        "## 1. 总览",
        "",
        "| OR ID | 需求标题 | 优先级 | 状态 | 提交人 | 希望完成 |",
        "|-------|----------|--------|------|--------|----------|",
    ]
    for o in ors:
        lines.append(
            f"| **{o['orId']}** | {o['title']} | {o.get('priority', '—')} | "
            f"{o.get('status', '—')} | {o['submittedBy']} | {o['dueAt']} |"
        )
    lines += [
        "",
        f"> 机读更新：`{data.get('updatedAt', '—')}`",
        "",
        "---",
        "",
        "## 2. OR 明细（标准九项）",
        "",
    ]
    for o in ors:
        lines.append(render_or(o))
        lines.append("")
    if data.get("presidentRulings"):
        lines += ["---", "", "## 3. 总裁裁定", ""]
        for r in data["presidentRulings"]:
            lines.append(f"- **{r.get('id')}**（{r.get('approvedAt')}）：{r.get('summary')}")
        lines.append("")
    lines += [
        "---",
        "",
        "## 4. 看板对应",
        "",
        "| 系统 | 路径 |",
        "|------|------|",
        "| TR1 OR 机读 | `data/tr1-or-list.json` |",
        "| 团建 roster | `dashboard/tb-001-roster.json` |",
        "| Benchmark | `data/tb-001-benchmark.json` |",
        "",
        "---",
        "",
        "## 5. 修订",
        "",
        f"- `{data.get('updatedAt', '')[:10]}` 九项模版统一；机读渲染",
        "- `20260526` V1：TR1 准入补齐",
        "",
        "*本文档由 `scripts/or-render-list.py` 自 JSON 生成，勿手改明细表。*",
        "",
    ]
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print("OK", OUT, len(ors), "ors")


if __name__ == "__main__":
    main()
