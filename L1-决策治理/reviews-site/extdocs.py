#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""extdocs.py —— 从「外部项目仓」的文档里**抽取候选需求线索**（不是 OR，别当成 OR）。

总裁 2026-12-04 14:36：
  「江湖，类脑的项目，原来没有安排 SE，需求是 PL 陈正落 陈正共承接的，要他们补，
    如果要找文档的话，在 WSL 的 agentjianghu 和类脑目录的文档里」

⇒ 这两条项目在需求库里 0 条，原因不是「没需求」，是**没走需求分析**。
   所以这里只做一件事：把他们仓里的文档扫出一份「候选需求线索清单」，
   让 PL 照着提正式 OR —— **绝不把候选当 OR 计入分母**（那是谎报）。

抽取口径（可核，且只抽「像需求」的行）：
  ① markdown 标题（# / ## / ###）命中需求类关键词 → 候选
  ② 表格行里第一列命中需求类关键词 → 候选
  ③ 关键词之外的标题（如「快速开始」「统计」）**不抽** —— 宁少不多
每条候选都带 file + line（能回原文），kind 标明 heading/table_row，抽取**不判断价值**。

用法：
  python3 reviews-site/extdocs.py            # 汇总
  python3 reviews-site/extdocs.py --json     # 机读
  python3 reviews-site/extdocs.py --proj jianghu --limit 20
"""
from __future__ import annotations

import json
import os
import re
import sys

ROOT = "/home/cx/dptest"

# 外部项目仓（**只读**；这两个目录不属本仓，绝不写入）
EXT_PROJECTS = {
    "jianghu": {
        "name": "江湖项目",
        "pl": "陈正落",
        "root": "/home/cx/agentfuture",
        "docs": ["", "docs", "team", "agents", "community"],   # 相对 root 的候选子目录（""=根）
        "note": "agent 江湖（多 Agent 协作江湖）文档仓",
    },
    "neuromorphic": {
        "name": "类脑项目",
        "pl": "陈正共",
        "root": "/home/cx/neuromorphic-computing",
        "docs": ["docs", "reports", ""],
        "note": "类脑计算（Atlas/PYNQ/FPGA）文档仓",
    },
}

# 「像需求」的关键词：目标/功能/能力/路线/阶段/指标/痛点/规划 …（缺省不抽）
REQ_WORDS = ("需求", "目标", "功能", "能力", "路线", "阶段", "里程碑", "指标", "判据", "痛点",
             "问题", "规划", "愿景", "特性", "feature", "Feature", "roadmap", "Roadmap",
             "验收", "规格", "场景", "接口", "架构", "设计")

# 明显不是需求的标题（避免把「快速开始」「统计」这类塞进来充数）
NOISE = ("快速开始", "统计", "文档", "贡献", "许可证", "联系方式", "更新日志", "目录", "附录",
         "版本记录", "changelog", "Changelog", "LICENSE", "CONTRIBUTING", "目录结构", "如何")

# 强需求词：命中才给高分（弱词只用来"不漏"，不给分）
STRONG = ("需求", "目标", "功能", "能力", "验收", "指标", "里程碑", "判据", "规格", "场景", "痛点")
# 文件级线索：名字里带这些的文档更可能是需求/计划来源
FILE_HINT = ("需求", "REQ", "OR-", "计划", "路线", "roadmap", "Roadmap", "评审", "架构", "设计", "方案")

_CACHE = {"key": None, "data": None}


def _score(c, fname):
    t = c["text"]
    sc = 0
    sc += 3 * sum(1 for w in STRONG if w in t)
    sc += 2 * sum(1 for w in FILE_HINT if w in fname)
    if c["kind"] == "heading":
        sc += max(0, 4 - c.get("level", 3))        # 一级标题更像"章"级需求
    else:
        sc -= 1
    if len(t) < 6:
        sc -= 2
    if t.count("/") >= 2 or t in ("厂商/路线", "需求 v1", "目标", "能力"):
        sc -= 6
    return sc


def _md_files(root, subs, cap_files=400):
    out = []
    seen = set()
    for sub in subs:
        d = os.path.join(root, sub) if sub else root
        if not os.path.isdir(d):
            continue
        for dirpath, dirnames, filenames in os.walk(d):
            # 跳过重量级/无关目录
            dirnames[:] = [x for x in dirnames if x not in
                           (".git", "node_modules", ".venv", ".venv-e2-sinabs", "third_party",
                            "__pycache__", "runs", "data", "notebooks")]
            if dirpath.count(os.sep) - root.count(os.sep) > 3:
                continue
            for fn in sorted(filenames):
                if not fn.lower().endswith(".md"):
                    continue
                p = os.path.join(dirpath, fn)
                if p in seen:
                    continue
                seen.add(p)
                out.append(p)
                if len(out) >= cap_files:
                    return out
    return out


HEAD_RE = re.compile(r"^(#{1,4})\s*(.+?)\s*$")
ROW_RE = re.compile(r"^\|\s*([^|]{2,80})\|")


def _scan_file(path, rel_root):
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for i, line in enumerate(f, 1):
                line = line.rstrip("\n")
                m = HEAD_RE.match(line)
                if m:
                    text = m.group(2).strip().strip("*`# ")
                    if 3 <= len(text) <= 120 and not any(n in text for n in NOISE) \
                            and any(w in text for w in REQ_WORDS):
                        rows.append({"kind": "heading", "line": i, "text": text,
                                     "level": len(m.group(1))})
                    continue
                mr = ROW_RE.match(line)
                if mr:
                    cell = mr.group(1).strip()
                    if 3 <= len(cell) <= 90 and not cell.startswith("---") \
                            and any(w in cell for w in REQ_WORDS) \
                            and not any(n in cell for n in ("|", "----")):
                        rows.append({"kind": "table_row", "line": i, "text": cell, "level": 0})
    except Exception:
        return []
    # 同文件去重（同标题多次出现只留第一次）
    seen, out = set(), []
    for r in rows:
        k = r["text"].strip()
        if k in seen:
            continue
        seen.add(k)
        r["file"] = os.path.relpath(path, rel_root)
        out.append(r)
    return out


def build(cap_per_file=8, cap_per_proj=60):
    key = tuple(os.path.getmtime(p["root"]) if os.path.exists(p["root"]) else 0
                for p in EXT_PROJECTS.values())
    if _CACHE["key"] == key and _CACHE["data"] is not None:
        return _CACHE["data"]
    out = {}
    for pid, cfg in EXT_PROJECTS.items():
        root = cfg["root"]
        if not os.path.isdir(root):
            out[pid] = {"id": pid, "name": cfg["name"], "pl": cfg["pl"], "root": root,
                        "exists": False, "files": 0, "candidates": [], "note": "目录不存在"}
            continue
        files = _md_files(root, cfg["docs"])
        cands = []
        for p in files:
            got = _scan_file(p, root)[:cap_per_file]
            cands.extend(got)
            if len(cands) >= cap_per_proj * 3:
                break
        for c in cands:
            c["score"] = _score(c, os.path.basename(c.get("file") or ""))
        cands = [c for c in cands if c["score"] > 0]
        cands.sort(key=lambda c: (-c["score"], c["file"], c["line"]))
        out[pid] = {"id": pid, "name": cfg["name"], "pl": cfg["pl"], "root": root,
                    "exists": True, "files": len(files),
                    "candidates": cands[:cap_per_proj],
                    "candidate_total": len(cands),
                    "note": cfg["note"]}
    _CACHE.update(key=key, data=out)
    return out


def summary():
    d = build()
    lines = []
    for pid, x in d.items():
        lines.append("%s（PL %s）: 扫 %d 个 md，抽到候选线索 %d 条%s"
                     % (x["name"], x["pl"], x.get("files", 0), len(x["candidates"]),
                        "" if x.get("exists", True) else "  ← " + x.get("note", "")))
    return "\n".join(lines)


if __name__ == "__main__":
    if "--json" in sys.argv:
        print(json.dumps(build(), ensure_ascii=False, indent=1))
        sys.exit(0)
    proj = None
    if "--proj" in sys.argv:
        proj = sys.argv[sys.argv.index("--proj") + 1]
    lim = 20
    if "--limit" in sys.argv:
        lim = int(sys.argv[sys.argv.index("--limit") + 1])
    print(summary())
    d = build()
    for pid, x in d.items():
        if proj and pid != proj:
            continue
        print("\n【%s】候选需求线索（前 %d 条，均带文件+行号，可回原文）" % (x["name"], lim))
        for c in x["candidates"][:lim]:
            print("  %-52s:%-4d [%s] %s" % (c["file"][-52:], c["line"], c["kind"], c["text"][:70]))
