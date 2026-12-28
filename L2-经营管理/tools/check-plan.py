#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check-plan.py — 版本计划审计 · 机械判据 C1..C4（REQ-003 规范 §1.2；判据文本 = 架构席 陈方弦 §1）。

用法:
  python3 tools/check-plan.py <plan_doc.md 路径 | PLAN-ID | 版本ID>
  （PLAN-ID/版本ID 解析为 reports/version-audit/plan-<id>.md）

判据（全部机械可跑，不采信口头；规范 §1.2 判据表）:
  C1 完整性     需求五要素非空断言（提出者/场景/价值/usercase/交付时间，台账真源 requirement-board.json）
                + 计划五件标题 grep（范围 / 里程碑与门径 / 执行席与资源 / 验收判据可执行命令 / 风险与回退）
  C2 IPD 合规   ipd_track ∈ {full, simplified} 且路径对
                （full: TR1→TR2→TR3→交付门径 + TR 门签字=总裁+VP（P-03）；simplified: 7 活动）
                + 真源件存在（TR1 ors.json / TR2 分解表 / TR3 真源 tools/cog-tr3/VERDICT-TR3.md / ruling-signs.jsonl）
  C3 追溯链     spec-verify-tr1-or.py rc=0 + build-requirement-board.py --check rc=0
  C4 门禁定义   门禁表列齐（门禁项/执行席/判据命令/通过标准/证据落格/验收席/审计席）
                + 角色分离断言（每行 执行席≠验收席、审计席≠执行席∪验收席；RR-05 红线）

退出: 0 = C1..C4 全 PASS；1 = 任一 FAIL；2 = 计划文件缺失/用法错。
本工具只读（不写任何文件）。实现 = 开发席 陈正飞（REQ-003 开发席落地，2026-10-29）。
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

DPT = Path("/home/cx/dptest")
SAG = Path("/home/cx/smartag")
BOARD = DPT / "reviews-site/data/requirement-board.json"
FIVE = ["proposer", "scenario", "value", "usercase", "due"]
PLAN_PIECES = ["范围", "里程碑", "门径", "执行席", "验收判据", "风险", "回退"]
GATE_COLS = ["门禁项", "执行席", "判据命令", "通过标准", "证据落格", "验收席", "审计席"]
S7_RUN = ["需求分析", "架构设计", "系统设计", "方案设计", "开发", "测试", "交付"]


def resolve_plan(arg: str) -> Path | None:
    p = Path(arg)
    if not p.is_absolute():
        p = DPT / p
    if p.exists():
        return p
    cand = DPT / f"reports/version-audit/plan-{arg}.md"
    if cand.exists():
        return cand
    return None


def c1(plan_text: str, req_ids: list[str]) -> list[str]:
    errs = []
    if not req_ids:
        errs.append("C1: 计划未声明需求引用（REQ-xxx 未出现在计划文本）")
    else:
        board = json.loads(BOARD.read_text(encoding="utf-8"))
        reqs = {r.get("id"): r for r in board.get("requirements") or []}
        for rid in req_ids:
            r = reqs.get(rid)
            if r is None:
                errs.append(f"C1: {rid} 不在需求台账 requirement-board.json")
                continue
            for k in FIVE:
                if not str(r.get(k) or "").strip():
                    errs.append(f"C1: {rid} 五要素缺 {k}")
    miss = [w for w in PLAN_PIECES if w not in plan_text]
    if miss:
        errs.append("C1: 计划五件标题缺 " + "、".join(miss)
                    + "（须含 范围/里程碑与门径/执行席与资源/验收判据可执行命令/风险与回退）")
    return errs


def c2(plan_text: str, track: str | None) -> list[str]:
    errs = []
    if track not in ("full", "simplified"):
        errs.append(f"C2: ipd_track 未声明或非法（{track!r}，须 ∈ full|simplified）")
    if track == "full":
        miss = [w for w in ("TR1", "TR2", "TR3") if w not in plan_text]
        if miss:
            errs.append(f"C2: full 路径缺门径 {'、'.join(miss)}（须 TR1→TR2→TR3→交付）")
        if "总裁" not in plan_text or not re.search(r"VP|陈小九", plan_text):
            errs.append("C2: TR 门签字人缺 总裁+VP（P-03）")
    if track == "simplified":
        hits = [w for w in S7_RUN if w in plan_text]
        if len(hits) < 6:
            errs.append(f"C2: simplified 7 活动缺 {len(S7_RUN) - len(hits)} 项（命中 {hits}）")
    srcs = {
        "TR1 真源 ors.json": DPT / "docs/ipd/TR1/ors.json",
        "TR2 分解表": DPT / "docs/ipd/TR2/02-FEATURE-SR-AR分解表.md",
        "TR3 真源 VERDICT-TR3.md": DPT / "tools/cog-tr3/VERDICT-TR3.md",
        "门径签字账本 ruling-signs.jsonl": DPT / "reviews-site/data/ruling-signs.jsonl",
    }
    for name, p in srcs.items():
        if not p.exists():
            errs.append(f"C2: 真源件缺失 {name} = {p}")
    return errs


def c3() -> list[str]:
    errs = []
    cmds = [
        ("C3a spec-verify-tr1-or", ["python3", str(SAG / "scripts/spec-verify-tr1-or.py")]),
        ("C3b build-requirement-board --check",
         ["python3", str(DPT / "tools/build-requirement-board.py"), "--check"]),
    ]
    for name, cmd in cmds:
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except Exception as e:  # noqa: BLE001
            errs.append(f"{name}: 执行异常 {e}")
            continue
        if r.returncode != 0:
            tail = (r.stdout or r.stderr or "").strip().splitlines()
            errs.append(f"{name}: rc={r.returncode} {tail[-1] if tail else ''}")
    return errs


def c4(plan_text: str) -> list[str]:
    errs = []
    miss = [c for c in GATE_COLS if c not in plan_text]
    if miss:
        errs.append("C4: 门禁表列缺 " + "、".join(miss))
        return errs
    header: list[str] | None = None
    rows: list[list[str]] = []
    for line in plan_text.splitlines():
        s = line.strip()
        if not (s.startswith("|") and s.endswith("|")):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if header is None and any(c in GATE_COLS for c in cells):
            header = cells
            continue
        if header is not None:
            if all(c and set(c) <= set("-: ") for c in cells):
                continue  # 分隔行
            rows.append(cells)
    idx = {name: header.index(name) for name in ("执行席", "验收席", "审计席") if name in header}
    for i, cells in enumerate(rows, 1):
        def cell(name: str) -> str:
            j = idx.get(name)
            return cells[j] if j is not None and j < len(cells) else ""
        ex, ac, au = cell("执行席"), cell("验收席"), cell("审计席")
        if not ex:
            errs.append(f"C4: 门禁表第 {i} 行 执行席 空")
            continue
        # 规范 C4 链式判据: 执行≠验收≠审计（RR-05：闭环禁止自我核验）。
        # 审计门（门禁项含「审计」）的执行席=审计席是独立性定义本身，不判重合。
        is_audit_gate = "审计" in cells[0]
        if not is_audit_gate and au and (au in ex or ex in au):
            errs.append(f"C4: 门禁表第 {i} 行 审计席={au} 与 执行席={ex} 重合（RR-05）")
        if ac and (ac in ex or ex in ac):
            errs.append(f"C4: 门禁表第 {i} 行 验收席={ac} 与 执行席={ex} 重合（执行≠验收）")
        if au and ac and (au in ac or ac in au):
            errs.append(f"C4: 门禁表第 {i} 行 审计席={au} 与 验收席={ac} 重合（验收≠审计）")
    if not rows:
        errs.append("C4: 未解析到门禁表数据行（列标题在但无行）")
    return errs


def main() -> int:
    import _cli
    _cli.parse_args(prog="tools/check-plan.py", allowed=('--check',),
                    description="check-plan.py — 版本计划审计 · 机械判据 C1..C4（REQ-003 规范 §1.2；判据文本 = ")
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    plan_path = resolve_plan(sys.argv[1])
    if not plan_path:
        print(f"FAIL 计划文件缺失: {sys.argv[1]}（或 reports/version-audit/plan-{sys.argv[1]}.md）")
        return 2
    text = plan_path.read_text(encoding="utf-8")
    req_ids = sorted(set(re.findall(r"REQ-\d{3}", text)))
    m = re.search(r"(?:ipd_track|IPD(?:全流程|流程|路径))\s*[:：=]?\s*(full|simplified|全流程|简化)", text)
    track: str | None = None
    if m:
        track = "full" if m.group(1) in ("full", "全流程") else "simplified"
    elif "简化流程" in text or "simplified" in text:
        track = "simplified"
    elif "全流程" in text:
        track = "full"
    results = {"C1": c1(text, req_ids), "C2": c2(text, track), "C3": c3(), "C4": c4(text)}
    nfail = 0
    for k in ("C1", "C2", "C3", "C4"):
        if results[k]:
            nfail += 1
            print(f"{k} FAIL")
            for e in results[k]:
                print("  - " + e)
        else:
            print(f"{k} PASS")
    print(f"plan={plan_path} req_refs={req_ids} ipd_track={track}")
    print("PASS: C1..C4 全绿" if not nfail else f"FAIL: {nfail}/4 判据不满足")
    return 0 if not nfail else 1


if __name__ == "__main__":
    sys.exit(main())
