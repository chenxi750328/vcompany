#!/usr/bin/env python3
"""build-unified-or-list.py —— 把 SmartAG(OR-SAG) 与认知层(OR-COG) 的 OR 合并成一份 IPD 真源。

真源：
  /home/cx/smartag/submission/tr1-or-list.json   (OR-SAG-001..008)
  /home/cx/dptest/docs/ipd/TR1/ors.json          (OR-COG-001..006)
  /home/cx/dptest/docs/ipd/TR1/01-OR-list.md     (OR-COG-007 只在 md 里)

输出：
  /home/cx/dptest/docs/ipd/TR1/01-OR-list-merged.md

复算：
  python3 tools/build-unified-or-list.py            # 生成
  python3 tools/build-unified-or-list.py --check    # 只校验，不写
"""
import json
import pathlib
import sys
import hashlib

SAG = pathlib.Path("/home/cx/smartag/submission/tr1-or-list.json")
COG_JSON = pathlib.Path("/home/cx/dptest/docs/ipd/TR1/ors.json")
COG_MD = pathlib.Path("/home/cx/dptest/docs/ipd/TR1/01-OR-list.md")
OUT = pathlib.Path("/home/cx/dptest/docs/ipd/TR1/01-OR-list-merged.md")

NINE = ["orId", "title", "description", "value", "customerAndScenarios",
        "acceptanceCases", "specConstraints", "submittedBy", "submittedAt"]


def load_rows(path):
    d = json.loads(path.read_text(encoding="utf-8"))
    return d if isinstance(d, list) else d.get("ors", [])


def fmt_row(r):
    lines = [f"### {r.get('orId')} · {r.get('title', '')}", ""]
    lines.append("| 字段 | 内容 |")
    lines.append("|------|------|")
    for k in NINE:
        v = r.get(k)
        if isinstance(v, list):
            v = "; ".join(str(x) for x in v)
        lines.append(f"| {k} | {v if v is not None else '—'} |")
    ft = r.get("ft") or []
    if ft:
        lines.append("")
        lines.append("**FT 行为锚**：")
        for f in ft:
            lines.append(f"- {f}")
    return "\n".join(lines)


def main():
    check = "--check" in sys.argv
    sag = load_rows(SAG)
    cog = load_rows(COG_JSON)

    # OR-COG-007 只在 md 里：从 md 抽取其标题与锚，作为占位记录，避免"消失"
    md = COG_MD.read_text(encoding="utf-8")
    cog007 = {"orId": "OR-COG-007", "title": "共享数据并发写安全与迁移保护（REQ-7）",
              "description": "见 01-OR-list.md §2 与 TR2 分解表；机器可读记录缺失（缺口 G1）",
              "value": "共享 store 的并发写安全与迁移保护",
              "customerAndScenarios": "多 AG 同时写 cognition store",
              "acceptanceCases": "见 docs/ipd/TR2/02-FEATURE-SR-AR分解表.md（OR-COG-007 行）",
              "specConstraints": "机械判据 4 条（R-COG-17）",
              "submittedBy": "陈小九-ENG", "submittedAt": "见 01-OR-list.md", "ft": []}
    # WO-DEV-ORMERGE-DUP-01：OR-COG-007 现已进 ors.json，md 占位行仅在 JSON 缺该记录时补，
    # 否则双源并入会让同一 orId 出现两行（rows 23 / unique 22）。
    if "OR-COG-007" in md and "OR-COG-007" not in {r.get("orId") for r in cog}:
        cog.append(cog007)

    # 兜底去重：同 orId last-wins（防后续任何双源重复并入）
    _dedup = {}
    for _r in sag + cog:
        _dedup[_r.get("orId")] = _r
    all_rows = list(_dedup.values())
    ids = [r.get("orId") for r in all_rows]
    missing = [r.get("orId") for r in all_rows if not all(r.get(k) for k in NINE)]
    no_ft = [r.get("orId") for r in all_rows if not r.get("ft")]

    if check:
        print(json.dumps({"total": len(all_rows), "sag": len(sag), "cog": len(cog),
                          "ids": ids, "missing_fields": missing, "no_ft_anchor": no_ft},
                         ensure_ascii=False, indent=2))
        return 0 if not missing else 1

    body = ["# TR1 · OR 列表（合并口径：SmartAG + 认知层 COG）", ""]
    body.append("> 真源：`/home/cx/smartag/submission/tr1-or-list.json`（8 条 OR-SAG） + "
                "`docs/ipd/TR1/ors.json`（6 条 OR-COG） + `docs/ipd/TR1/01-OR-list.md`（OR-COG-007）。")
    body.append("> 生成工具：`tools/build-unified-or-list.py`（可复算，非人工转录）。")
    body.append(f"> 生成时间：见文件 mtime；条目总数 {len(all_rows)}。")
    body.append("")
    body.append("## 1. 总览")
    body.append("")
    body.append("| OR ID | 需求标题 | 提交人 | 状态 | FT 锚数 |")
    body.append("|-------|----------|--------|------|---------|")
    for r in all_rows:
        body.append(f"| **{r.get('orId')}** | {r.get('title', '')} | {r.get('submittedBy', '—')} "
                    f"| {r.get('status', '—')} | {len(r.get('ft') or [])} |")
    body.append("")
    body.append(f"合计 {len(all_rows)} 条 OR；FT 行为锚合计 {sum(len(r.get('ft') or []) for r in all_rows)} 条。")
    body.append("")
    body.append("## 2. 缺口（如实标注）")
    body.append("")
    if missing:
        body.append("- 九项字段不全：" + ", ".join(missing))
    else:
        body.append("- 九项字段：全部齐套（复算 `--check` 返回 rc=0）")
    if no_ft:
        body.append("- 无 FT 行为锚：" + ", ".join(no_ft) + "（§14.0：无锚的 OR 不得进 TR2）")
    _has007 = any(r.get("orId") == "OR-COG-007" for r in cog)
    body.append("- OR-COG-007 已在 `ors.json` 有机器可读记录（缺口 G1 已补）。" if _has007
                else "- OR-COG-007 的机器可读记录不在 `ors.json`，只在 md —— 缺口 G1，需补进 JSON。")
    body.append("")
    body.append("## 3. OR 明细（九项字段）")
    body.append("")
    for r in all_rows:
        body.append(fmt_row(r))
        body.append("")
    OUT.write_text("\n".join(body), encoding="utf-8")
    print(f"written {OUT} rows={len(all_rows)} sha={hashlib.sha256(OUT.read_text(encoding='utf-8').encode()).hexdigest()[:12]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
