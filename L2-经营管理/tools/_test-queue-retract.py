#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""总裁待办台「队列撤回真的落到卡面」判据（陈正秋-llmops · 2026-12-01）

被测实现：tools/auto-president-todo.py 的 `_queue_retract_card(items, rid, row)`
（2026-12-01 新增；同时把该逻辑从队列循环里抽出来，只为可测）。

缺陷实证（为什么需要这个判据）：
  2026-11-30 23:54:23 我在 reports/president-pending-queue.jsonl 里给
  RUL-BUDGET-COST-CHANGE-20261130-175004-v2 追加了一行 `status=withdrawn by=chenzhengqiu`，
  之后 23:56:51 / 00:22:44 两次快照里这张卡**仍然在台面**。
  根因：队列循环把行按 id 收敛成 `_q_last` 后，`if rid in have: … continue` 先于任何状态判断，
  而 `have = existing_ids(items) | existing_ids(existing_archived)`——
  卡已在台面上 ⇒ 这条「作者撤回」行被静默吞掉，**撤回这个动作在系统里等于没发生**。
  修复：在 `if rid in have:` 之前拦一次，退场行（withdrawn/superseded/… 且带 by 署名）
  直接写到卡面 `status`，由 `_apply_archive_and_cap` 按卡面终态当轮归档出队。
  生产实证：2026-12-01T01:15:03 publish tick 打出
  `[retract] id=RUL-BUDGET-COST-CHANGE-20261130-175004-v2 status=withdrawn by=chenzhengqiu`，
  同轮快照该卡进 archived（status=withdrawn, archived_reason=terminal_status）。

判据（R-20261211 三阶自证）：
  一阶 坏实现必红 —— case 1 把 `_QUEUE_RETRACT_STATUS` 掏空（等价于修复前"退场行被 have 吞掉"），
       同一 fixture 下卡面必须纹丝不动 ⇒ 证明这套断言真的能抓住那个缺陷；
  二阶 真实现必绿 —— case 2/3 用真实实现跑 fixture（含留痕字段与 superseded_by 透传）；
  三阶 反例不空转 —— case 4~7：匿名行（无 by）不改卡、pending/queued 行不改卡、
       id 不在台面不抛异常、同批其他卡零波及；
  不变量 —— case 8 用源码文本机械核对：`_QUEUE_RETRACT_STATUS` ⊂ `_TERMINAL_STATUS`（才能当轮归档），
       且与 `_claims_decision` 元组不相交（withdrawn 不主张裁决 ⇒ 不触发
       terminal_without_ruling 的 SystemExit）。

用法：python3 tools/_test-queue-retract.py       （退出码 0=全绿，1=有红）
只读：不碰生产队列、不写任何 data/ 文件（纯内存 fixture）。
"""
import importlib.util
import io
import os
import re
import sys
import contextlib

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "auto-president-todo.py")

OK = 0
NG = 0


def check(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print(f"✅ {name}")
    else:
        NG += 1
        print(f"❌ {name}" + (f"  —— {detail}" if detail else ""))


def load_module():
    spec = importlib.util.spec_from_file_location("apt_under_test", TARGET)
    mod = importlib.util.module_from_spec(spec)
    with contextlib.redirect_stdout(io.StringIO()):   # 导入期的 print 不要污染判据输出
        spec.loader.exec_module(mod)
    return mod


def card(cid="RUL-BUDGET-COST-CHANGE-20261130-175004-v2", st="pending_president", **kw):
    d = {"id": cid, "status": st, "title": "27B 车道 -c 档位", "by": "chenzhengqiu",
         "task_id": cid, "kind": "待你拍板"}
    d.update(kw)
    return d


def withdrawn_row(cid="RUL-BUDGET-COST-CHANGE-20261130-175004-v2"):
    return {"id": cid, "task_id": None, "status": "withdrawn", "by": "chenzhengqiu",
            "ts": "2026-11-30T23:54:23+08:00", "reason": "自撤（不动他人卡）"}


def main():
    m = load_module()
    cid = "RUL-BUDGET-COST-CHANGE-20261130-175004-v2"

    # ---- 一阶：坏实现必红（掏空退场状态集 = 修复前的行为） ----
    _keep_status = m._QUEUE_RETRACT_STATUS
    m._QUEUE_RETRACT_STATUS = frozenset()
    items = [card(cid)]
    got = m._queue_retract_card(items, cid, withdrawn_row(cid))
    check("一阶 掏空退场集后撤回不落地（缺陷可复现）",
          got is None and items[0]["status"] == "pending_president",
          f"got={got!r} status={items[0]['status']}")
    m._QUEUE_RETRACT_STATUS = _keep_status

    # ---- 二阶：真实现必绿 ----
    items = [card(cid)]
    got = m._queue_retract_card(items, cid, withdrawn_row(cid))
    c = items[0]
    check("二阶 撤回落到卡面 status=withdrawn",
          got is c and c["status"] == "withdrawn", f"got={got!r} status={c.get('status')}")
    check("二阶 留痕 withdrawn_by/at/reason 齐全",
          c.get("withdrawn_by") == "chenzhengqiu"
          and c.get("withdrawn_at") == "2026-11-30T23:54:23+08:00"
          and "自撤" in str(c.get("withdrawn_reason")),
          f"by={c.get('withdrawn_by')} at={c.get('withdrawn_at')} reason={c.get('withdrawn_reason')!r}")
    check("二阶 卡面终态可被判出（⇒ 当轮归档出队）",
          m._is_terminal_card(c) is True, f"status={c.get('status')}")

    # 3 载体：superseded_by 透传、署名不覆盖既有值
    items = [card(cid, superseded_by=None)]
    row = {"id": cid, "status": "superseded", "by": "chenzhengqiu",
           "ts": "2026-12-01T00:30:00+08:00", "superseded_by": "TSK-DEC-0800"}
    m._queue_retract_card(items, cid, row)
    check("二阶 superseded 行透传 superseded_by",
          items[0]["status"] == "superseded" and items[0].get("superseded_by") == "TSK-DEC-0800",
          f"{items[0].get('status')} / {items[0].get('superseded_by')!r}")

    # ---- 反例 B（第二席复核）：两次撤回不许「署名第一人、时刻第二次」 ----
    items = [card(cid)]
    _r1 = {"id": cid, "status": "withdrawn", "by": "chenzhengqiu",
           "ts": "2026-11-30T09:00:00+08:00", "reason": "第一次撤回"}
    _r2 = {"id": cid, "status": "withdrawn", "by": "chenfangsi",
           "ts": "2026-11-30T23:54:23+08:00", "reason": "第二次撤回"}
    m._queue_retract_card(items, cid, _r1)
    m._queue_retract_card(items, cid, _r2)
    c2 = items[0]
    check("反例B 二次撤回：署名与时刻同语义（末次为准，不再「署名第一人、时刻第二次」）",
          c2["withdrawn_by"] == "chenfangsi"
          and c2["withdrawn_at"] == "2026-11-30T23:54:23+08:00",
          f"by={c2['withdrawn_by']} at={c2['withdrawn_at']}")
    h = c2.get("withdraw_history")
    check("反例B 二次撤回：withdraw_history 两条，答得出 09:00 那次是谁撤的",
          isinstance(h, list) and len(h) == 2
          and h[0]["by"] == "chenzhengqiu" and h[0]["at"] == "2026-11-30T09:00:00+08:00"
          and h[1]["by"] == "chenfangsi" and h[1]["from_status"] == "withdrawn",
          f"history={h!r}")
    check("反例B 首次撤回 reason 不被二次撤回顶掉（setdefault 语义保留）",
          "第一次撤回" in str(c2.get("withdrawn_reason")), c2.get("withdrawn_reason"))

    # 存量卡（旧代码撤过、无 history）再撤一次：只从本次起有痕，不假装有历史
    items = [card(cid, withdrawn_by="someone-else", withdrawn_at="2026-11-30T09:00:00+08:00")]
    m._queue_retract_card(items, cid, withdrawn_row(cid))
    c3 = items[0]
    check("反例B 存量卡（无 history）再撤：本次起算 1 条，不伪造旧记录",
          c3["withdrawn_by"] == "chenzhengqiu"
          and len(c3.get("withdraw_history") or []) == 1,
          f"by={c3['withdrawn_by']} history={c3.get('withdraw_history')!r}")

    # ---- 三阶：反例不空转 ----
    items = [card(cid)]
    row = withdrawn_row(cid)
    row.pop("by")
    got = m._queue_retract_card(items, cid, row)
    check("三阶 匿名行（无 by）不改卡", got is None and items[0]["status"] == "pending_president",
          f"got={got!r} status={items[0]['status']}")

    for st in ("pending", "queued", "pending_president", ""):
        items = [card(cid)]
        row = {"id": cid, "status": st, "by": "chenzhengqiu", "ts": "2026-12-01T00:30:00+08:00"}
        got = m._queue_retract_card(items, cid, row)
        check(f"三阶 非退场行 status={st!r} 不干扰在台卡",
              got is None and items[0]["status"] == "pending_president",
              f"got={got!r} status={items[0]['status']}")

    items = [card("TSK-DEC-0800")]
    got = m._queue_retract_card(items, cid, withdrawn_row(cid))
    check("三阶 id 不在台面：返回 None 且不抛异常",
          got is None and all(c["status"] == "pending_president" for c in items))

    other = card("TSK-DEC-0800", title="另一张卡")
    bank = card(cid)
    items = [bank, other]
    m._queue_retract_card(items, cid, withdrawn_row(cid))
    check("三阶 同批其他卡零波及",
          other == card("TSK-DEC-0800", title="另一张卡") and bank["status"] == "withdrawn",
          f"other={other}")

    # ---- 反例 A（第二席复核）：「有署名」≠「是本人在署名」 ----
    for by in ("task-update", "system", "auto", "未知", "unknown", "N/A"):
        items = [card(cid)]
        row = withdrawn_row(cid)
        row["by"] = by
        _before = dict(m._RETRACT_STATS)
        got = m._queue_retract_card(items, cid, row)
        check(f"反例A 机器署名 by={by!r} 不得撤卡",
              got is None and items[0]["status"] == "pending_president"
              and m._RETRACT_STATS["unattributed"] == _before["unattributed"] + 1,
              f"got={got!r} status={items[0]['status']} stats={m._RETRACT_STATS}")

    items = [card(cid)]
    row = withdrawn_row(cid)
    row["by"] = "   "
    got = m._queue_retract_card(items, cid, row)
    check("反例A 空白署名不撤卡（仍认匿名拒写）",
          got is None and items[0]["status"] == "pending_president", f"got={got!r}")

    items = [card(cid)]
    m._queue_retract_card(items, cid, withdrawn_row(cid))
    check("反例A 真人席位名仍可自撤（不误伤）", items[0]["status"] == "withdrawn",
          items[0]["status"])

    # ---- 局限②（第二席复核）：不可见/不署名必须可数，不能只 print ----
    m._RETRACT_STATS["invisible"] = 3
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        m._retract_stats_report()
    out = buf.getvalue()
    check("局限② 收尾有一行可数摘要（retracted/unattributed/invisible）",
          "retract-summary" in out and "invisible=3" in out, out.strip())

    # ---- 局限①（第二席复核判定：不是缺陷，是设计取舍）——
    # 台账 append-only ⇒ 同 id 末行才是真值；「撤回后又放回队列」= 卡本就该在台。
    # 锁住这个取舍：后行覆盖前行 + pending 行不撤卡 ⇒ 合并结果是在台。
    _src2 = open(TARGET, encoding="utf-8").read()
    mm2 = re.search(r"_q_last\[str\(_r\[.id.\]\)\] = _r", _src2)
    check("局限① 合并口径仍是「后行覆盖前行」（末行=真值，不得改成终态优先）",
          mm2 is not None, "源码找不到 _q_last[id] = row 覆盖式合并")
    items = [card(cid)]
    got = m._queue_retract_card(items, cid, {"id": cid, "status": "pending",
                                             "by": "chenzhengqiu",
                                             "ts": "2026-12-01T05:00:00+08:00"})
    check("局限① [withdrawn@t1, pending@t2] ⇒ 卡在台（撤回被后行放回，符合 append-only 真值）",
          got is None and items[0]["status"] == "pending_president", f"got={got!r}")

    # ---- 不变量（源码文本机械核对，防漂移） ----
    src = open(TARGET, encoding="utf-8").read()
    terminal = set(m._TERMINAL_STATUS)
    missing = sorted(st for st in m._QUEUE_RETRACT_STATUS if st not in terminal)
    check("不变量 退场状态集 ⊂ _TERMINAL_STATUS（否则不会当轮归档，卡会卡在台面）",
          not missing, f"不在终态集里: {missing}")

    mm = re.search(r"_claims_decision = _st_c in \(([^)]*)\)", src)
    claims = set(re.findall(r"['\"]([^'\"]+)['\"]", mm.group(1))) if mm else set()
    overlap = sorted(claims & set(m._QUEUE_RETRACT_STATUS))
    check("不变量 退场状态集与 _claims_decision 不相交（不主张裁决 ⇒ 不触发 terminal_without_ruling 退出）",
          not overlap and bool(claims), f"重叠: {overlap} / claims={sorted(claims)}")

    print()
    print(f"结论：✅{OK} ❌{NG}")
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
