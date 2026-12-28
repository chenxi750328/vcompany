#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0663 AC1/AC2/AC4/AC5 —— 台面「可追溯」要按 entity_kind 分派，且坏项只收真坏项。

缺陷来处（陈方瑟建单、VP 改派给我）：
  66 条台面项里 18 条**没有 task_id 键**、42 条 task_id 是空串。
  旧口径一律要求"解析到台账卡" ⇒ 把"实体本来就不是卡"（CCB 决议 / 门禁缺口 / 复核指派 / 审计退回 / seq）
  判成红，这是**假红**；而真正该问的问题没人问：**这一项该追溯到哪类实体**。

AC4 要的反例（判据必须能区分）：
  A entity_kind=task 且 task_id 有值却解析不到 ⇒ **必须**进 malformed（真坏项）
  B entity_kind=ccb 且台账里没有 ⇒ **必须不**进 malformed（不是坏项，只是另一类实体）
★ 三阶：① A 红、B 绿；② 变异体（把"无 task_id 键"也算坏项）⇒ B 必须变红，证明这条在区分；
       ③ 回填后 task_id 有值、且二次分类不再重复回填（幂等）。
"""
import importlib.util
import json
import os
import sys

BASE = "/home/cx/dptest"
SUT = os.path.join(BASE, "tools", "auto-president-todo.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def load(path=SUT, name="apt"):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def item(**kw):
    d = {"title": "沙箱项", "kind": "待你拍板"}
    d.update(kw)
    return d


def main():
    global OK, FAIL
    m = load()
    reg = {"TSK-DEC-9001", "TSK-DEL-9002"}

    print("[AC1] entity_kind 分派：按实体类别，不按能不能解析成卡")
    cases = [
        (item(id="TSK-DEC-9001"), "task"),
        (item(id="RUL-CCB-UNRULED-20261028-031216"), "ccb"),
        (item(id="RUL-GATE-SIGNOFF-GAP-20261028-031216"), "gate_gap"),
        (item(id="RUL-INDEPENDENT-REVIEW-ASSIGN-20261028-015558"), "review_assign"),
        (item(id="RUL-AUDIT-REJECTED-NEEDS-RERULE-20261028-031216"), "audit"),
        (item(id="RUL-SEQ30-01"), "seq"),
        (item(id="RUL-NOTES-01"), "ruling"),   # ★ VP 裁①：RUL-* 认得出是哪张决议 ⇒ ruling（枚举 8→9）
        (item(id="SOMETHING-ELSE"), "unknown"),
        (item(id="X-1", task_id="TSK-DEL-9002"), "task"),   # task_id 优先于 id
    ]
    for it, want in cases:
        got = m.entity_kind_of(it)
        ck("① %s → %s（得 %s）" % (str(it.get("id"))[:36], want, got), got == want, got)

    print("\n[AC2/AC4] 坏项只收『自称有卡却解析不到』")
    items = [
        item(id="TSK-DEC-9001"),                                  # 无 task_id 键，id 在台账
        item(id="RUL-CCB-UNRULED-1"),                             # 无 task_id 键，ccb
        item(id="X-A", task_id=""),                               # 键在空串，id 不在台账 ⇒ 需人工
        item(id="TSK-DEL-9002", task_id=""),                       # 键在空串，id 在台账 ⇒ 可回填
        item(id="X-B", task_id="TSK-DEL-9999"),                    # 有值解析不到 ⇒ 真坏项（A）
        item(id="X-C", task_id="TSK-DEL-9002"),                    # 有值解析成功
        item(id="RUL-GATE-SIGNOFF-GAP-9", task_id=""),             # 键在空串，id 不在台账 ⇒ 需人工
    ]
    tr = m.trace_board_items(items, reg)
    mal_ids = {x["id"] for x in tr["malformed"]}
    ck("A-1 真坏项只收 X-B 一条", mal_ids == {"X-B"}, mal_ids)                       # AC4-A 必红
    ck("B-1 CCB/门禁类（无台账）**不得**进坏项", "RUL-CCB-UNRULED-1" not in mal_ids
       and "RUL-GATE-SIGNOFF-GAP-9" not in mal_ids, mal_ids)                        # AC4-B 必绿
    ck("B-2 无 task_id 键的项也不得进坏项", "TSK-DEC-9001" not in mal_ids, mal_ids)
    ck("C-1 空串但 id 在台账 ⇒ 回填（TSK-DEL-9002）", tr["backfillable"] == ["TSK-DEL-9002"], tr["backfillable"])
    ck("C-2 回填后该条 task_id 真的有值", any(i.get("task_id") == "TSK-DEL-9002" for i in items), "")
    ck("C-3 空串且 id 不在台账 ⇒ 需人工 2 条", {x["id"] for x in tr["manual"]} == {"X-A", "RUL-GATE-SIGNOFF-GAP-9"},
       tr["manual"])

    print("\n[AC5] 分母齐全")
    ck("⑤-1 entity_kind 计数之和 == 项数", sum(tr["kinds"].values()) == len(items),
       (sum(tr["kinds"].values()), len(items)))
    ck("⑤-2 分档可复算：ok=1 回填=1 人工=2 坏项=1", (tr["ok"], len(tr["backfillable"]), len(tr["manual"]),
                                                    len(tr["malformed"])) == (1, 1, 2, 1),
       (tr["ok"], tr["backfillable"], tr["manual"], tr["malformed"]))
    ck("⑤-3 输出的 kinds 键覆盖本样本全部实体类", {"task", "ccb", "gate_gap", "unknown"} <= set(tr["kinds"]),
       tr["kinds"])

    print("\n[③ 幂等：再跑一次不许重复回填]")
    tr2 = m.trace_board_items(items, reg)
    ck("⑥-1 二次回填为空", tr2["backfillable"] == [], tr2["backfillable"])
    ck("⑥-2 二次 ok 增到 2（回填过的那条现在解析成功）", tr2["ok"] == 2, tr2["ok"])

    print("\n[② 负控：变异体把『无 task_id 键』也算坏项 ⇒ B-1 必须变红]")
    src = open(SUT, encoding="utf-8").read()
    mark = '''        # 无 task_id 键 ⇒ 按 entity_kind 分派，什么都不做（AC2：这不该算坏项）'''
    ck("⑦-0 变异点存在（不是空变异）", mark in src, "")
    mut = os.path.join(BASE, "tools", "_mut-board-trace-tmp.py")
    open(mut, "w", encoding="utf-8").write(
        src.replace(mark, '''        else:
            malformed.append({"id": cid, "task_id": "", "entity_kind": kind})''', 1))
    try:
        mm = load(mut, "apt_mut")
        items2 = [item(id="TSK-DEC-9001"), item(id="RUL-CCB-UNRULED-1"), item(id="X-B", task_id="TSK-DEL-9999")]
        trm = mm.trace_board_items(items2, reg)
        bad = {x["id"] for x in trm["malformed"]}
        ck("⑦-1 变异体把 CCB 类也算成坏项（RUL-CCB-UNRULED-1 进坏项）", "RUL-CCB-UNRULED-1" in bad, bad)

        print("\n[⑨ ★ VP 837：台面卡必须带 snapshot_at / note_len / note_stale，且新鲜度按**内容**判不按年龄判]")
        # 夹具：队列行 note = 全量稿 v1（上台那一刻），台账末行 note = v2
        # ⇒ 台面读到的必须是 v1，但必须**声明"有更新稿未上台"**（不许静默）
        import hashlib as _hl
        n1 = "【问题】旧稿：这一版是上台那一刻写进队列的"
        n2 = "【问题】新稿：台账后来又改过一次，比队列多了一段【补充·后来补的】"
        import tempfile as _tf
        _tmp9 = _tf.mkdtemp(prefix="bt0663-")
        reg9 = os.path.join(_tmp9, "reg9.jsonl")
        with open(reg9, "w", encoding="utf-8") as f:
            f.write(json.dumps({"id": "TSK-DEC-9701", "status": "pending_close", "note": n2},
                               ensure_ascii=False) + "\n")
        # 本件沙箱：把被测件的台账路径指到 reg9（模块读 TASK_REGISTRY 环境变量）
        os.environ["TASK_REGISTRY"] = reg9
        m.TASK_REGISTRY = reg9
        m._LEDGER_NOTE_CACHE.clear()
        card9 = m.make_queue_card({"id": "RUL-9", "category": "GATE_SIGNOFF_GAP",
                                     "doc": "TSK-DEC-9701", "task_id": "TSK-DEC-9701",
                                     "note": n1, "by": "chenzhengfei",
                                     "ts": "2026-11-28T14:00:00+08:00"})
        ck("⑨-1 卡面带 note_digest == sha8(队列那一版 note)",
           card9.get("note_digest") == _hl.sha256(n1.encode()).hexdigest()[:8], card9.get("note_digest"))
        ck("⑨-2 卡面带 snapshot_at（这一版什么时候拍的）",
           card9.get("snapshot_at") == "2026-11-28T14:00:00+08:00", card9.get("snapshot_at"))
        ck("⑨-3 台账更新稿与台面不同 ⇒ note_stale=True（不许静默）",
           card9.get("note_stale") is True,
           (card9.get("note_digest"), card9.get("note_digest_ledger")))
        ck("⑨-4 note_len 报的是**台面这一版**的长度（读者一眼看出读到哪一版）",
           card9.get("note_len") == len(n1) and card9.get("note_len_ledger") == len(n2),
           (card9.get("note_len"), card9.get("note_len_ledger")))
        # 尺子能红：两版内容一致 ⇒ has_unpublished_update 必须为 False（不许恒报"有更新"）
        card9b = m.make_queue_card({"id": "RUL-9b", "category": "GATE_SIGNOFF_GAP",
                                      "doc": "TSK-DEC-9701", "task_id": "TSK-DEC-9701",
                                      "note": n2, "by": "chenzhengfei",
                                      "ts": "2026-11-28T14:30:00+08:00"})
        # ★ VP 837 明令：**新鲜度必须用内容相等判，不许用年龄判**（796 就栽在 age_days）。
        #   反例夹具：台账稿刚在 1 秒前改过（年龄极小），但内容与台面**不同** ⇒ 必须 note_stale=True。
        #   若有人把判据改回 age 口径，这一条会红。
        import datetime as _dt
        _now = _dt.datetime.now().astimezone()
        card9c = m.make_queue_card({"id": "RUL-9c", "category": "GATE_SIGNOFF_GAP",
                                    "doc": "TSK-DEC-9701", "task_id": "TSK-DEC-9701",
                                    "note": n1 + "（台面这版更旧）", "by": "chenzhengfei",
                                    "ts": _now.replace(microsecond=0).isoformat()})
        ck("⑨-6 ★ 年龄极小但内容不同 ⇒ 仍必须 note_stale=True（按内容判、不按年龄判）",
           card9c.get("note_stale") is True, (card9c.get("snapshot_at"), card9c.get("note_stale")))
        ck("⑨-5 同稿 ⇒ note_stale=False（不是恒报）",
           card9b.get("note_stale") is False,
           (card9b.get("note_digest"), card9b.get("note_digest_ledger")))


        print("\n[⑩ ★ VP 裁①：ruling 与 unclassified 分两列；RUL-UNCLASSIFIED 不许归位（归位≠归零）]")
        items10 = [item(id="RUL-GATE-SIGNOFF-GAP-1"), item(id="RUL-INDEPENDENT-REVIEW-ASSIGN-2"),
                   item(id="RUL-CCB-UNRULED-3"), item(id="RUL-UNCLASSIFIED-RULING-REQUEST-4"),
                   item(id="TSK-DEC-9001")]
        tr10 = m.trace_board_items(items10, reg)
        ck("⑩-1 ruling 列 = 3（三张认得出的决议）", tr10.get("ruling") == 3, tr10.get("ruling"))
        ck("⑩-2 unclassified 列 = 1（UNCLASSIFIED 那张仍在 unknown，等总裁认领）",
           tr10.get("unclassified") == 1, tr10.get("unclassified"))
        ck("⑩-3 两列之和 ≠ 一个合并数：『归位』与『未认领』分开报（不许并成 4 条好/4 条坏）",
           tr10.get("ruling") + tr10.get("unclassified") == 4
           and "RUL-UNCLASSIFIED-RULING-REQUEST-4" in (tr10.get("unclassified_ids") or []),
           (tr10.get("ruling_ids"), tr10.get("unclassified_ids")))
        ck("⑩-4 ★ 尺子能红：把 UNCLASSIFIED 也算进 ruling ⇒ ⑩-2 必须红（证明这不是恒真断言）",
           "RUL-UNCLASSIFIED-RULING-REQUEST-4" not in (tr10.get("ruling_ids") or []),
           tr10.get("ruling_ids"))

    finally:
        if os.path.exists(mut):
            os.remove(mut)

    print("\n[AC3] 覆盖表：给了真卡号就回填；指向不存在的卡 ⇒ 必须进 malformed（不盲信覆盖）")
    ov = {"RUL-SEQ-TSK-DEL-0586-判据件契约_V1": {"task_id": "TSK-DEL-9002"},
          "RUL-SEQ30-01": {"entity_kind": "seq"},
          "RUL-BAD-OVERRIDE": {"task_id": "TSK-DEL-0000"}}
    items3 = [item(id="RUL-SEQ-TSK-DEL-0586-判据件契约_V1", task_id=""),
              item(id="RUL-SEQ30-01"),
              item(id="RUL-BAD-OVERRIDE", task_id="")]
    tr3 = m.trace_board_items(items3, reg, overrides=ov)
    ck("⑧-1 覆盖回填生效（0586 → TSK-DEL-9002 解析成功）",
       any(i.get("task_id") == "TSK-DEL-9002" for i in items3) and tr3["ok"] >= 1, tr3["ok"])
    ck("⑧-2 覆盖的 entity_kind 生效（RUL-SEQ30-01 → seq）", m.entity_kind_of(items3[1], ov) == "seq",
       m.entity_kind_of(items3[1], ov))
    ck("⑧-3 覆盖指向不存在的卡 ⇒ 进 malformed（不盲信）",
       "RUL-BAD-OVERRIDE" in {x["id"] for x in tr3["malformed"]}, tr3["malformed"])

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
