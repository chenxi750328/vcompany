#!/usr/bin/env python3
"""test-board-retired.py — 「台账已终态的单不许再要求总裁裁」的回归（VP 2026-11-21 定）。

为什么要有这个文件（真事故）：TSK-DEC-0399 / TSK-DEC-0400 在台账 15:58 就 status=ruled，
台面到 17:0x 仍显示「待总裁裁」——总裁看到的是错的状态。根因是跨源去重按**来源优先级**取舍，
文件层的旧状态永远压过台账里的新状态。VP 的判据：
    来源优先级是「同一条事实的两个版本选哪个」的策略；
    而「已裁 vs 待裁」不是两个版本，是**新旧** —— 新旧用终态/时间判，不用来源判。

三组断言：
  R1  API：president_items 里**不得**出现台账终态的单
  R2  API：那些单必须出现在 retired_items，且**恰好 1 次**（可见，不消失）
  R3  API：retired 行必须带三件套（retired_reason 枚举 / ledger_status / ledger_status 时间 / retired_at）
  S11 单测：board_retire_verdict —— 已裁 ⇒ 撤台；待裁 ⇒ 不撤（含 0399/0400 的形状）
"""
import json
import os
import sys
import urllib.request

sys.path.insert(0, "/home/cx/dptest/reviews-site")
import serve  # noqa: E402

BASE = os.environ.get("BOARD_BASE", "http://127.0.0.1:8300")
REG = os.environ.get("JIANGHU_TASK_REGISTRY") or "/home/cx/dptest/data/task-registry.jsonl"


def latest_by_id(path):
    out = {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            if r.get("id"):
                out[str(r["id"])] = r
    return out


def main() -> int:
    ok = True

    # ---------- S11：纯函数单测 ----------
    reg = {"TSK-DEC-0399": {"status": "ruled", "updated_ts": "2026-11-21T15:58:11+08:00"}}
    card = {"id": "TSK-DEC-0399", "status": "待总裁裁"}
    r1 = serve.board_retire_verdict(card, reg)
    s11a = (r1[0] is True and r1[1] == "terminal_status_in_ledger"
            and r1[2] == "ruled" and r1[3] == "2026-11-21T15:58:11+08:00")
    print(("  ✅" if s11a else "  ❌"), "S11a 台账已 ruled + 台面待裁 ⇒ 撤台并带来源时刻", "→", r1)
    ok = ok and s11a

    reg2 = {"TSK-DEC-0403": {"status": "pending", "updated_ts": "2026-11-21T16:54:28+08:00"}}
    r2 = serve.board_retire_verdict({"id": "TSK-DEC-0403", "status": "待总裁裁"}, reg2)
    s11b = (r2[0] is False)
    print(("  ✅" if s11b else "  ❌"), "S11b 台账未终态 ⇒ 不撤台（别把待裁的也撤了）", "→", r2)
    ok = ok and s11b

    r3 = serve.board_retire_verdict({"id": "TSK-NOT-IN-LEDGER"}, reg2)
    s11c = (r3[0] is False)
    print(("  ✅" if s11c else "  ❌"), "S11c 台账查无此单 ⇒ 不撤台（孤儿卡另有治法）", "→", r3)
    ok = ok and s11c

    # ---------- S12/S13/S14：RUL-* 卡的台账孪生（VP 2026-11-21 口径 A） ----------
    reg3 = {"TSK-DEC-0033": {"status": "closed", "updated_ts": "2026-10-28T02:00:00+08:00"}}
    o = serve.board_orphan_rul_verdict({"id": "RUL-INDEPENDENT-REVIEW-ASSIGN-20261028-015558"}, reg3, {})
    s12 = (o[0] is True and o[1] == "no_ledger_twin")
    print(("  ✅" if s12 else "  ❌"), "S12 RUL 卡无台账孪生 ⇒ 判孤儿（不上台面但可见）", "→", o)
    ok = ok and s12

    o2 = serve.board_orphan_rul_verdict({"id": "RUL-X"}, reg3, {"RUL-X": {"task_id": "TSK-DEC-0033"}})
    s13 = (o2[0] is False and o2[2] == "TSK-DEC-0033" and o2[3] == "closed")
    print(("  ✅" if s13 else "  ❌"), "S13 RUL 卡绑到已 closed 的孪生 ⇒ 不判孤儿（交终态规则退役）", "→", o2)
    ok = ok and s13

    o3 = serve.board_orphan_rul_verdict({"id": "RUL-Y"}, reg3, {"RUL-Y": {"task_id": "TSK-NOT-EXIST"}})
    s14 = (o3[0] is True and o3[1] == "binding_target_missing")
    print(("  ✅" if s14 else "  ❌"), "S14 绑到台账查无的 id ⇒ 判孤儿 binding_target_missing", "→", o3)
    ok = ok and s14

    o4 = serve.board_orphan_rul_verdict({"id": "TSK-DEC-0403"}, reg3, {})
    s15 = (o4[0] is False)
    print(("  ✅" if s15 else "  ❌"), "S15 非 RUL 前缀的卡不受绑定门影响", "→", o4)
    ok = ok and s15

    # ---------- R1/R2/R3：生产 API 断言 ----------
    try:
        d = json.load(urllib.request.urlopen(f"{BASE}/api/president-todo", timeout=30))
    except Exception as e:
        print(f"❌ 取不到 API：{e}")
        return 2

    reg_rows = latest_by_id(REG)
    terminal = serve.BOARD_TERMINAL_STATUS
    pres = [str(x.get("id") or "") for x in d.get("president_items") or []]
    retired = d.get("retired_items") or []
    retired_ids = [str(x.get("id") or "") for x in retired]

    bad_on_board = sorted(i for i in pres if str((reg_rows.get(i) or {}).get("status")) in terminal)
    r_1 = not bad_on_board
    print(("  ✅" if r_1 else "  ❌"), f"R1 台面不得含台账终态单（违例 {len(bad_on_board)}）", "→", bad_on_board[:5])
    ok = ok and r_1

    # R2：上述单必须在 retired 里恰好一次（可见不消失）
    dup = sorted({i for i in retired_ids if retired_ids.count(i) > 1})
    expect_retired = sorted(i for i, row in reg_rows.items()
                            if str(row.get("status")) in terminal and i in retired_ids)
    r_2 = (not dup) and all(i in retired_ids for i in bad_on_board)
    print(("  ✅" if r_2 else "  ❌"), "R2 撤台单必须在 retired_items 且不重复", "→",
          {"retired": len(retired_ids), "dup": dup[:3]})
    ok = ok and r_2

    # R3：retired 行三件套齐（枚举原因 + 台账状态 + 两个时刻）
    need = ("id", "retired_reason", "ledger_status", "ledger_updated_ts", "retired_at")
    incomplete = [r for r in retired if any(not r.get(k) for k in need)]
    enum_bad = [r for r in retired if r.get("retired_reason") != "terminal_status_in_ledger"]
    r_3 = (not incomplete) and (not enum_bad)
    print(("  ✅" if r_3 else "  ❌"), "R3 retired 行三件套齐且 reason 为枚举", "→",
          {"incomplete": len(incomplete), "enum_bad": len(enum_bad)})
    ok = ok and r_3

    # 附：量一下「错误显示」的窗口（没有 retired_at 就量不出来 —— 这就是 VP 要它的理由）
    for r in retired:
        try:
            import datetime
            t0 = datetime.datetime.fromisoformat(str(r["ledger_updated_ts"]))
            t1 = datetime.datetime.fromisoformat(str(r["retired_at"]))
            print(f"     窗口 {r['id']}：台账裁于 {r['ledger_updated_ts']} → 撤台 {r['retired_at']}"
                  f"（错显示 {(t1 - t0).total_seconds() / 60:.0f} 分钟）")
        except Exception:
            pass

    # R4：孤儿区的卡不得同时出现在待裁区（可见但不占台面）
    orph = [str(x.get("id") or "") for x in d.get("orphan_rul_items") or []]
    r_4 = not (set(orph) & set(pres))
    print(("  ✅" if r_4 else "  ❌"), "R4 orphan_rul 与 president_items 不得重叠", "→",
          {"orphan": len(orph), "overlap": sorted(set(orph) & set(pres))[:3]})
    ok = ok and r_4

    print(json.dumps({"verdict": "PASS" if ok else "FAIL", "ok": ok,
                      "orphan_rul_count": len(orph),
                      "president_count": len(pres), "retired_count": len(retired_ids)},
                     ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
