#!/usr/bin/env python3
"""gate-release-stats.py — 正式放行统计（WP-AUDIT-12 件3：排除 VP 自跑行）

背景：/home/cx/smartag/data/gate-results.jsonl 是 append-only 门禁结果台账；
      编排器(VP)自跑其他席位门禁的历史 8 行不得计入「正式放行」统计。
做法：台账只追加不改 ⇒ 排除标记落 sidecar /home/cx/smartag/data/gate-results-exclusions.jsonl
      （逐行 {"ts","gate","excluded":true,"reason",...}），本工具按 (ts,gate) 匹配排除。

用法:
  python3 tools/gate-release-stats.py            # 统计
  python3 tools/gate-release-stats.py --check    # 断言：sidecar 8 行全部命中 + 正式=全量-排除
退出码 0=一致 / 1=不一致
"""
import json
import sys
from pathlib import Path

GATE = Path("/home/cx/smartag/data/gate-results.jsonl")
EXCL = Path("/home/cx/smartag/data/gate-results-exclusions.jsonl")


def rows(p: Path) -> list[dict]:
    if not p.is_file():
        return []
    out = []
    for line in p.read_text(encoding="utf-8").splitlines():
        if line.strip():
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def keyset(rs):
    return {(str(r.get("ts") or ""), str(r.get("gate") or "")) for r in rs}


def main() -> int:
    all_rows = rows(GATE)
    excl_rows = [r for r in rows(EXCL) if r.get("excluded")]
    excl_keys = keyset(excl_rows)
    formal = [r for r in all_rows if (str(r.get("ts") or ""), str(r.get("gate") or "")) not in excl_keys]
    unmatched = [k for k in excl_keys if k not in keyset(all_rows)]

    by_gate = {}
    for r in formal:
        by_gate[str(r.get("gate"))] = r  # 最后一行生效（与消费者 last-wins 一致）

    print("=== 门禁放行统计（排除编排器自跑）===")
    print(f"台账总行: {len(all_rows)}")
    print(f"排除行:   {len(excl_rows)}（sidecar 命中 {len(excl_keys) - len(unmatched)} / 未命中 {len(unmatched)}）")
    print(f"正式行:   {len(formal)}")
    print(f"正式门禁（last-wins）: {len(by_gate)} 个")
    for g, r in sorted(by_gate.items()):
        verdict = r.get("verdict") or ("PASS" if r.get("pass") else "FAIL")
        print(f"  - {g}: {verdict} run_by={r.get('run_by_ag')} ts={str(r.get('ts'))[:19]}")

    if "--check" in sys.argv:
        ok = (len(excl_rows) == 8 and not unmatched and len(all_rows) - len(excl_rows) == len(formal))
        print("判定:", "PASS 8 行排除后统计正确" if ok else
              f"FAIL excluded={len(excl_rows)} unmatched={unmatched} formal={len(formal)}")
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
