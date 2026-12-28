#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extreq.py —— 从江湖/类脑两个仓的**需求文档**里解析出条目（外部需求，非 IPD 登记的 OR）。

总裁 2026-12-04 14:36：
  「江湖，类脑的项目，原来没有安排 SE，需求是 PL 陈正落 陈正共承接的，要他们补，
    如果要找文档的话，在 WSL 的 agentjianghu 和类脑目录的文档里」

所以这两个项目的需求**早已存在**，只是没进 IPD/TR1 变成 OR。本件把它们解析成条目，
让「0 条」变成「外部仓 N 条，待 PL 登记为 OR」——**不把它们算进 OR 分母**，
因为没经过需求分析与 TR1 评审的条目不是 OR（混进去等于把"待办"记成"已完成"）。

两个解析器（都对真源做最小假设，行号可回原文）：
  ① 江湖 workflow/docs/OR_LIST.md：表格行 `| 序号 | OR 锚点 | 基线V1 | 工作流 | 状态 | 概要 |`
     → id=OR 锚点（OR1.10 / OR-PATROL-01 …），title=概要，status=历史状态
  ② 类脑 docs/requirements_v{0,1,2}.md：
     - 勾选行 `- [x] **F1-v1** …` → id=F1-v1，title=整行，done=True
     - 非功能需求表的行 `| 精度 | … |` → kind=nfr，id=类型名

用法：
  python3 reviews-site/extreq.py            # 汇总每个项目解析到多少条
  python3 reviews-site/extreq.py --json
  python3 reviews-site/extreq.py --proj jianghu --limit 15
"""
from __future__ import annotations

import json
import os
import re
import sys

EXT = {
    "jianghu": {
        "name": "江湖项目", "pl": "陈正落", "root": "/home/cx/agentfuture",
        "docs": [("workflow/docs/OR_LIST.md", "or_table"),
                 ("workflow/docs/OR1看板增强需求.md", "md_sections"),
                 ("workflow/docs/OR2_工作流自愈能力与运行健康监测.md", "md_sections")],
    },
    "neuromorphic": {
        "name": "类脑项目", "pl": "陈正共", "root": "/home/cx/neuromorphic-computing",
        "docs": [("docs/requirements_v1.md", "neuromorphic"),
                 ("docs/requirements_v2.md", "neuromorphic"),
                 ("docs/requirements_v0.md", "neuromorphic")],
    },
}

_CACHE = {"key": None, "data": None}

OR_ID = re.compile(r"\b(OR\d+\.\d+|OR-[A-Z]+(?:-[A-Z0-9]+)*)\b")
FN_ID = re.compile(r"\b(?:F\d+-v\d|[A-Z]{1,3}\d+-v\d)\b")
CHECK_LINE = re.compile(r"^\s*[-*]\s*\[( |x|X)\]\s*(.+)$")
SECT_RE = re.compile(r"^#{2,3}\s+(.+)$")


def _lines(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except Exception:
        return []


def parse_or_table(path, rel):
    """江湖 OR_LIST.md：把表格行解析成 OR 条目。"""
    out, head = [], []
    for i, ln in enumerate(_lines(path), 1):
        if not ln.strip().startswith("|"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split("|")]
        if all(set(c) <= set("-: ") for c in cells if c):
            continue                                  # 分隔行
        if not head:
            head = cells
            continue
        if len(cells) < 3:
            continue
        joined = " | ".join(cells)
        m = OR_ID.search(joined)
        if not m:
            continue
        oid = m.group(1)
        # 概要取最后一个非空单元格；状态取含 completed/running/pending 的单元格
        title = next((c for c in reversed(cells) if c and c != oid and not OR_ID.fullmatch(c)), "")
        status = next((c for c in cells if re.search(r"completed|running|pending|blocked|done", c, re.I)), "")
        out.append({"id": oid, "title": re.sub(r"\*\*", "", title)[:160],
                    "status": status.replace("→", "").strip() or "unknown",
                    "kind": "or_ext", "file": rel, "line": i})
    return out


def parse_md_sections(path, rel):
    """江湖 OR1/OR2 文档：取「需求说明 / 功能性需求 / 非功能性需求 / 验收要点」下的条目。"""
    out, cur = [], None
    keep_sec = ("需求", "验收", "目标", "规则", "关联")
    for i, ln in enumerate(_lines(path), 1):
        m = SECT_RE.match(ln)
        if m:
            cur = m.group(1).strip()
            continue
        if not cur or not any(k in cur for k in keep_sec):
            continue
        s = ln.strip()
        if not s or s.startswith("|") or s.startswith(">"):
            continue
        mc = CHECK_LINE.match(s)
        if mc:
            out.append({"id": "", "title": re.sub(r"\*\*|`", "", mc.group(2))[:160],
                        "status": "done" if mc.group(1).lower() == "x" else "open",
                        "kind": "or_ext_item", "section": cur, "file": rel, "line": i})
            continue
        if re.match(r"^[-*]\s+", s) or re.match(r"^\d+[.)]\s+", s):
            txt = re.sub(r"^([-*]|\d+[.)])\s+", "", s).replace("**", "")
            if 8 <= len(txt) <= 200:
                out.append({"id": "", "title": txt[:160], "status": "open",
                            "kind": "or_ext_item", "section": cur, "file": rel, "line": i})
    return out


def parse_neuromorphic(path, rel):
    """类脑 requirements_v*.md：勾选条目（F1-v1…）当作功能需求；非功能表行当作 nfr。"""
    out, cur = [], None
    for i, ln in enumerate(_lines(path), 1):
        m = SECT_RE.match(ln)
        if m:
            cur = m.group(1).strip()
            continue
        s = ln.strip()
        mc = CHECK_LINE.match(s)
        if mc:
            txt = re.sub(r"\*\*|`", "", mc.group(2))
            fm = FN_ID.search(txt)
            if not fm:
                lead = re.match(r"^(F\d+)\b", txt)
                fm = lead
            out.append({"id": fm.group(0) if fm else "", "title": txt[:160],
                        "status": "done" if mc.group(1).lower() == "x" else "open",
                        "kind": "req_ext_func", "section": cur or "", "file": rel, "line": i})
            continue
        if s.startswith("|") and cur and "非功能" in cur:
            cells = [c.strip() for c in s.strip().strip("|").split("|")]
            if cells and cells[0] in ("类型", "项", "指标", "类别"):
                continue                                   # 表头行不是需求条目
            if len(cells) >= 2 and cells[0] and not set(cells[0]) <= set("-: "):
                out.append({"id": cells[0], "title": cells[1][:160], "status": "defined",
                            "kind": "req_ext_nfr", "section": cur, "file": rel, "line": i})
    return out


PARSERS = {"or_table": parse_or_table, "md_sections": parse_md_sections,
           "neuromorphic": parse_neuromorphic}


def build():
    key = tuple(os.path.getmtime(os.path.join(c["root"], d))
                if os.path.exists(os.path.join(c["root"], d)) else 0
                for c in EXT.values() for d, _ in c["docs"])
    if _CACHE["key"] == key and _CACHE["data"] is not None:
        return _CACHE["data"]
    out = {}
    for pid, cfg in EXT.items():
        rows, files = [], []
        for rel, kind in cfg["docs"]:
            p = os.path.join(cfg["root"], rel)
            if not os.path.exists(p):
                files.append({"file": rel, "exists": False, "rows": 0})
                continue
            got = PARSERS[kind](p, rel)
            # 同文件内同标题去重（文档里常见重复勾选项）
            seen, uniq = set(), []
            for g in got:
                k = (g.get("id") or "") + "|" + g["title"]
                if k in seen:
                    continue
                seen.add(k)
                uniq.append(g)
            rows.extend(uniq)
            files.append({"file": rel, "exists": True, "rows": len(uniq)})
        out[pid] = {"id": pid, "name": cfg["name"], "pl": cfg["pl"], "root": cfg["root"],
                    "files": files, "total": len(rows), "rows": rows}
    _CACHE.update(key=key, data=out)
    return out


if __name__ == "__main__":
    d = build()
    if "--json" in sys.argv:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        sys.exit(0)
    proj = sys.argv[sys.argv.index("--proj") + 1] if "--proj" in sys.argv else None
    lim = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else 10
    for pid, x in d.items():
        print("\n【%s】PL %s · 共 %d 条外部需求（PL 待登记为 OR）" % (x["name"], x["pl"], x["total"]))
        for f in x["files"]:
            print("   %-52s %s %d 条" % (f["file"][-52:], "✓" if f["exists"] else "✗ 缺", f["rows"]))
        if proj and pid != proj:
            continue
        for r in x["rows"][:lim]:
            print("   %-14s %-10s %-58s %s:%d" % (r.get("id") or "—", r["status"], r["title"][:58],
                                                  r["file"][-24:], r["line"]))
