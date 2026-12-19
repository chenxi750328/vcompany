#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""blocked-prefix-audit.py — blocked 原因前缀合规审计（量法三件写死在代码里）

量法三件（缺一不算）：
  字段 = `revert_reason`（真源 tools/task-update.py:1915 附近写的是这个字段；
         `blocked_reason` 在台账任何行里都**不存在** —— 读它会把 124 张全判成"无前缀"）
  位置 = `str(v).upper().startswith(("NODISPATCH:", "WAITSEAT:", "WAITEXTERNAL:"))`
  域   = 按 `id` 取**末行胜**去重后的 status == "blocked"

输出：分母先行（blocked 总数、合规、不合规），再逐条列不合规 id + 原因值。
退出码：0 全合规；3 有不合规；2 数据缺失；1 判据自证失败（--selftest）。

用法：
  python3 tools/blocked-prefix-audit.py
  python3 tools/blocked-prefix-audit.py --json
  python3 tools/blocked-prefix-audit.py --selftest   # 负控：3 条坏值必须报 3 条
"""

import json
import sys

PREFIXES = ("NODISPATCH:", "WAITSEAT:", "WAITEXTERNAL:")
REGISTRY = "data/task-registry.jsonl"


def last_rows(path=REGISTRY):
    rows = {}
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except json.JSONDecodeError:
                continue
            if o.get("id"):
                rows[o["id"]] = o
    return rows


def audit(rows):
    blocked = {k: v for k, v in rows.items() if v.get("status") == "blocked"}
    ok, bad = [], []
    for tid, o in sorted(blocked.items()):
        v = str(o.get("revert_reason") or "")
        if v.upper().startswith(PREFIXES):
            ok.append(tid)
        else:
            bad.append((tid, v[:60]))
    return blocked, ok, bad


def selftest():
    rows = {
        "T-1": {"id": "T-1", "status": "blocked", "revert_reason": "WAITSEAT: 等陈方思"},
        "T-2": {"id": "T-2", "status": "blocked", "revert_reason": "NODISPATCH: 从未派单"},
        "T-3": {"id": "T-3", "status": "blocked", "revert_reason": "撤销误标 stale：时间戳缺失"},
        "T-4": {"id": "T-4", "status": "blocked", "revert_reason": "撤销误标 stale：时间戳缺失"},
        "T-5": {"id": "T-5", "status": "blocked", "revert_reason": "撤销误标 stale：（VP 自纠）"},
        "T-6": {"id": "T-6", "status": "done", "revert_reason": "随便"},
    }
    blocked, ok, bad = audit(rows)
    checks = [
        ("域=末行胜后 blocked 只数 5 张（done 那张不算）", len(blocked) == 5),
        ("合规 2 张", len(ok) == 2),
        ("负控：不合规必须报 3 条", len(bad) == 3),
        ("不合规条目里不含 done 那张", all(t != "T-6" for t, _ in bad)),
    ]
    allok = True
    for label, good in checks:
        allok = allok and good
        print(f"  {'✅' if good else '❌'} {label}")
    # 负控 2：读错字段（blocked_reason）必须让 5 张全部落进不合规 —— 证明"三件"不是装饰
    wrong = {k: dict(v, revert_reason="") for k, v in rows.items()}
    _b, _o, bad2 = audit(wrong)
    good2 = len(bad2) == 5
    allok = allok and good2
    # 负控③：前缀写错一个字母（WAITSEATT:）必须被判不合规 —— 否则"改后 rc=0"可能只是没在读该字段
    typo = dict(rows)
    typo["T-7"] = {"id": "T-7", "status": "blocked", "revert_reason": "WAITSEATT: 多一个 T"}
    _b3, _o3, bad3 = audit(typo)
    good3 = any(t == "T-7" for t, _v in bad3)
    allok = allok and good3
    print(f"  {'✅' if good3 else '❌'} 负控③：前缀打错一个字母（WAITSEATT:）⇒ 必须判不合规（{'命中' if good3 else '漏判'}）")

    print(f"  {'✅' if good2 else '❌'} 负控②：字段换成不存在的（置空 revert_reason）⇒ 5/5 全不合规（实报 {len(bad2)}）")
    print(f"\n自证：{'✅ 全绿' if allok else '❌ 有红'}")
    return 0 if allok else 1


def main(argv):
    if "--selftest" in argv:
        return selftest()
    try:
        rows = last_rows()
    except OSError as exc:
        print(f"UNJUDGEABLE:DATA_MISSING {REGISTRY}: {exc}", file=sys.stderr)
        return 2
    blocked, ok, bad = audit(rows)
    if "--json" in argv:
        print(json.dumps({"blocked": len(blocked), "compliant": len(ok),
                          "non_compliant": [{"id": t, "revert_reason": v} for t, v in bad]},
                         ensure_ascii=False, indent=1))
    else:
        print(f"[summary] 域=末行胜｜字段=revert_reason｜位置=startswith{list(PREFIXES)}")
        print(f"[summary] blocked={len(blocked)}｜合规={len(ok)}｜不合规={len(bad)}"
              f"｜合规率={len(ok) / len(blocked) * 100:.1f}%" if blocked else "[summary] blocked=0")
        for t, v in bad:
            print(f"E_BLOCKED_NO_PREFIX:{t}｜{v}")
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
