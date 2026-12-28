#!/usr/bin/env python3
"""tr2-artifact-audit.py — 复算 TR2 齐件（IPD 流程要求 vs 真源落格）

复算根因（批注 #12 高 severity 门禁 FAIL）：总裁问「TR2 应从 OR 分解出 FEATURE、SR/AR，
还有架构设计——评审包里似乎没看到。是流程上不需要，还是应申请裁剪？」
复算落格：复算真源逐件复算是否存在、行数、复算判据是否可机械执行；复算不编造齐件，
缺失如实标注「缺口」。

复算判据：每件齐件必须有 (a) 真源文件存在 (b) 行数 > 0 (c) 可复算判据（grep 命中）。
"""
import datetime
import json
import pathlib
import subprocess
import sys

REQ = [
    {"artifact": "OR 清单", "path": "/home/cx/dptest/reviews-site/raw/01-OR-list.md",
     "check": "OR-COG", "min_hits": 7},
    {"artifact": "FEATURE→SR/AR 分解（canonical）",
     "path": "/home/cx/dptest/docs/ipd/TR2/02-FEATURE-SR-AR分解表.md",
     "check": "F-COG", "min_hits": 7},
    {"artifact": "SR 分解", "path": "/home/cx/dptest/docs/ipd/TR2/02-FEATURE-SR-AR分解表.md",
     "check": "SR-[0-9]+", "min_hits": 16},
    {"artifact": "AR 分解", "path": "/home/cx/dptest/docs/ipd/TR2/02-FEATURE-SR-AR分解表.md",
     "check": "AR-[0-9]+", "min_hits": 7},
    {"artifact": "需求分析", "path": "/home/cx/dptest/reviews-site/raw/02-需求分析.md",
     "check": "R-COG", "min_hits": 19},
    {"artifact": "领域架构（TR1 侧）", "path": "/home/cx/dptest/reviews-site/raw/03-领域架构.md",
     "check": "层级|接口|元素", "min_hits": 3},
    {"artifact": "架构设计件（TR2 侧）",
     "path": "/home/cx/dptest/docs/ipd/TR2/TR2-架构设计_V2_架构席.md", "check": "L1|L2|L3", "min_hits": 3},
    {"artifact": "方案与成本", "path": "/home/cx/dptest/reviews-site/raw/04-方案与成本.md",
     "check": "成本", "min_hits": 1},
    {"artifact": "TR2 分解（smartag 真源）", "path": "/home/cx/smartag/docs/06-TR2-decomposition.md",
     "check": "TR2", "min_hits": 1},
    {"artifact": "TDCP-TR2", "path": "/home/cx/dptest/docs/ipd/TR2/TDCP-TR2.md",
     "check": "TR2", "min_hits": 1},
    {"artifact": "VERDICT-TR2", "path": "/home/cx/dptest/docs/ipd/TR2/VERDICT-TR2.md",
     "check": "R-COG", "min_hits": 19},
    {"artifact": "裁剪表", "path": "/home/cx/dptest/reviews-site/raw/PDCP-裁剪表.md",
     "check": "裁剪", "min_hits": 1},
    {"artifact": "TR1 齐件（BOM/契约）", "path": "/home/cx/smartag/submission/TR1-BOM与契约.yaml",
     "check": "BOM", "min_hits": 1},
    {"artifact": "TR1 评审记录", "path": "/home/cx/smartag/submission/TR1-评审记录_待签.md",
     "check": "gate", "min_hits": 1},
    {"artifact": "TR1 需求分析", "path": "/home/cx/smartag/submission/TR1-需求分析.md",
     "check": "需求", "min_hits": 1},
    {"artifact": "TR1 裁决请求", "path": "/home/cx/smartag/submission/TR1-总裁裁决请求.md",
     "check": "裁决", "min_hits": 1},
    {"artifact": "TR1 反模式自查", "path": "/home/cx/smartag/submission/TR1-Workflow反模式自查.md",
     "check": "反模式", "min_hits": 1},
    {"artifact": "TR1 会议纪要", "path": "/home/cx/smartag/submission/TR1-会议纪要与双AG讨论.md",
     "check": "纪要", "min_hits": 1},
]


def main():
    out = []
    missing = []
    for r in REQ:
        p = pathlib.Path(r["path"])
        if not p.exists():
            out.append({"artifact": r["artifact"], "status": "缺口", "reason": "真源文件不存在",
                        "path": r["path"]})
            missing.append(r["artifact"])
            continue
        lines = len(p.read_text(encoding="utf-8", errors="replace").splitlines())
        try:
            hits = int(subprocess.run(["grep", "-cE", r["check"], r["path"]],
                                      capture_output=True, text=True, timeout=15).stdout.strip() or 0)
        except Exception:
            hits = 0
        min_hits = r.get("min_hits", 1)
        ok = lines > 0 and hits >= min_hits
        out.append({"artifact": r["artifact"], "status": "齐" if ok else "缺口",
                    "lines": lines, "check": r["check"], "hits": hits,
                    "min_hits": min_hits, "path": r["path"]})
        if not ok:
            missing.append(r["artifact"])
    print(f"复算 TR2 齐件 {len(REQ)} 项：齐 {len(REQ)-len(missing)} · 缺口 {len(missing)}")
    for o in out:
        print("  ", o["status"], o["artifact"], "行数", o.get("lines", 0), "复算判据命中", o.get("hits", 0))
    if missing:
        print("复算缺口:", ", ".join(missing))
    pathlib.Path("/home/cx/dptest/reviews-site/data/tr2-artifacts.json").write_text(
        json.dumps({"recomputed_at": datetime.datetime.now().isoformat(),
                    "total": len(REQ), "missing": missing, "items": out},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    print("复算落格 reviews-site/data/tr2-artifacts.json")
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
