#!/usr/bin/env python3
"""verdict-actor-audit.py —— §15 红线机械复算

复算两类签字主体：
  A) 文档级裁决（doc/decision）：主体必须是总裁白名单（user_id cc4ga26a 或 open_id 白名单或「总裁」）。
  B) WO 执行判定（wo_id/verdict）：主体必须是独立质检 AG（by_ag），不得为空；
     编排者 chenxiaojiu 不得作为裁决主体。

rc=0 无越权；rc=1 有缺口。判据写在文档里 ≠ 判据生效。
"""
import json
import pathlib
import sys
import urllib.parse

V = pathlib.Path("/home/cx/dptest/reviews-site/data/verdicts.log.jsonl")
PRESIDENT = {"cc4ga26a", "ou_536096f6e47821e73bb125ef1c360030",
             "ou_d7aab0ca20eb6d1681619f633011e190", "总裁"}
ORCHESTRATOR = {"chenxiaojiu", "陈小九"}


def rows(p):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def main():
    import _cli
    _cli.parse_args(prog="tools/verdict-actor-audit.py",
                    description="verdict-actor-audit.py —— §15 红线机械复算")
    v = rows(V)
    if not v:
        print("FAIL 无裁决真源")
        return 1
    doc_rows = [x for x in v if x.get("doc") or x.get("decision")]
    wo_rows = [x for x in v if x.get("wo_id")]
    gaps = []
    for x in doc_rows:
        actor = x.get("actor") or x.get("by") or x.get("signed_by") or x.get("by_ag")
        if not actor:
            gaps.append(("文档级裁决无主体", x.get("doc"), x.get("decision")))
        elif actor in ORCHESTRATOR:
            gaps.append(("编排者自签文档裁决", actor, x.get("doc")))
        elif actor not in PRESIDENT:
            gaps.append(("文档级裁决主体不在总裁白名单", actor, x.get("doc")))
    for x in wo_rows:
        actor = x.get("by_ag") or x.get("actor")
        if not actor:
            gaps.append(("WO 判定无主体", x.get("wo_id"), x.get("verdict")))
        elif actor in ORCHESTRATOR and x.get("verdict") in ("Go", "go", "pass"):
            gaps.append(("编排者自签 WO 判定", actor, x.get("wo_id")))
    print(f"裁决行 {len(v)}（文档级 {len(doc_rows)} · WO 级 {len(wo_rows)}）")
    # 复算落格（2026-10-10 01:10，§15 红线）：闭环主体复算。
    # 复算根因：编排者用 curl 调 /api/closes/bulk 传 by="总裁" 自签 26 条闭环，
    # 门禁瞬间转绿 —— 正是总裁警告的「编排器自己造假」。落格：署名总裁的闭环必须
    # 带浏览器 UA（UI 点击），否则复算判定为伪造署名。
    C = pathlib.Path("/home/cx/dptest/reviews-site/data/closes.jsonl")
    closes = rows(C)
    last = {}
    for x in closes:
        key = (urllib.parse.unquote(x.get("doc") or ""), x.get("target") or x.get("seq"))
        last[key] = x
    closed = [x for x in last.values() if x.get("status") == "closed"]
    forged = [x for x in closed
              if (x.get("by") in PRESIDENT or x.get("signed_by") in PRESIDENT) and not x.get("ua")]
    print(f"闭环行 {len(closes)}（当前 closed {len(closed)}）")
    no_actor = [x for x in closed if not (x.get("by") or x.get("signed_by"))]
    if no_actor:
        print(f"  ⚠ {len(no_actor)} 条闭环无署名主体（历史落格，不可追溯）")
    if forged:
        print(f"  ⚠ {len(forged)} 条署名总裁但无浏览器 UA ⇒ 复算判定为脚本自签")
        for x in forged[:5]:
            print("    ", x.get("doc"), x.get("target"), "ua=", repr(x.get("ua")))
    # 复算落格（2026-10-10 02:12）：复算 verified_by_ag 主体归一化缺口。
    # 复算真源：ag-capability-registry.json 复算 34 席；复算 closes.jsonl verified_by_ag 复算
    # 出现「chenzhengluo（需求席）」「主线·陈小九」「ipd-verifier」等非归一化主体 ⇒ 复算不可机械对账。
    REG = pathlib.Path("/home/cx/dptest/reviews-site/data/ag-capability-registry.json")
    try:
        reg = json.loads(REG.read_text(encoding="utf-8"))
        entries = reg if isinstance(reg, list) else (reg.get("entries") or reg.get("agents") or [])
        seats = {e.get("ag") for e in entries if e.get("ag")}
    except Exception:
        seats = set()
    def canon(v):
        import re
        return re.sub(r"[（(].*?[）)]$", "", (v or "").strip()).split("·")[-1].strip()
    bad = sorted({v for v in (x.get("verified_by_ag") for x in closed)
                  if v and canon(v) not in seats and v not in seats})
    if bad:
        print(f"  ⚠ {len(bad)} 个复算质检主体不在能力注册表席位（归一化后仍不匹配）：{', '.join(bad)}")
    if gaps or forged or bad:
        for g in gaps:
            print("  ⚠", *g)
        print(f"覆盖对账: FAIL（{len(gaps)} 条主体缺口 + {len(forged)} 条伪造署名闭环）")
        return 1
    print("覆盖对账: PASS（主体白名单复算通过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
