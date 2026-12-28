#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""总裁待办台「同议题折叠」判据（陈小九-CTO · 2026-11-26）

被测实现：tools/auto-president-todo.py 的 `_consolidate_lineage(items, existing_archived=None)`
第 ③ pass（并查集按 id↔task_id 连族 + 标题归一 + 族内取内容最新）。

缺陷实证（为什么需要这个判据）：
  2026-11-26 19:40 台上同时存在三张「DeepSeek 充值额度」裁决卡——
    queue 卡 id=TSK-DEC-0610-v2 task_id=TSK-DEC-0611
    registry 桥接卡 id=TSK-DEC-0611 task_id=TSK-DEC-0610
    trigger 层卡 RUL-BUDGET-COST-CHANGE-20261126-190150 task_id=TSK-DEC-0610
  三张之间没有 superseded_by/supersedes 指针，只有 task_id 互指 ⇒ 旧 pass 全看不见，
  总裁会看到三张同题卡，且其中一张是**旧内容**（不含当时的最新证据），选它即裁决输入错误。

判据（R-20261211 三阶自证）：
  一阶 坏实现必红 —— case 3 用「留旧弃新」的期望值喂同一个判据函数，必须判 FAIL；
  二阶 真实现必绿 —— case 1/2 用真实实现跑 fixture；
  三阶 反例不空转 —— case 4/6 证明「无血缘卡」与「缺字段族」不被误合并。

用法：python3 tools/_test-president-fold.py     （退出码 0=全绿，1=有红）
只读：不碰生产队列、不写任何 data/ 文件（纯内存 fixture）。
"""
import importlib.util
import io
import os
import sys
import contextlib

HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "auto-president-todo.py")

COMMON_TITLE = "是否批准 DeepSeek 充值额度追加 5000 元并解除 403 死锁，请裁。"
UNRELATED_TITLE = "是否批准周报模板改版，请裁。"


def _load():
    spec = importlib.util.spec_from_file_location("apt_under_test", TARGET)
    mod = importlib.util.module_from_spec(spec)
    with contextlib.redirect_stdout(io.StringIO()):   # 实现里有大量 print，测试时吞掉
        spec.loader.exec_module(mod)
    return mod


def _card(cid, title, note, ts, task_id="", staged_at=None):
    c = {"id": cid, "title": title, "note": note, "ts": ts,
         "task_id": task_id, "status": "pending_president", "kind": "待你拍板"}
    if staged_at is not None:
        c["staged_at"] = staged_at
    return c


def _three_same_issue():
    """三张同议题卡（互指）+ 一张无关卡。"""
    return [
        # 旧：trigger 层，正文最长但时间最早（专门用来验证「不是按长度选」）
        _card("RUL-BUDGET-COST-CHANGE-20261126-190150", COMMON_TITLE,
              "旧正文·" + "冗长说明" * 40 + "（不含新证据）",
              "2026-11-26T19:01:50+08:00", task_id="TSK-DEC-0610",
              staged_at="2026-11-26T19:01:50+08:00"),
        # 中间：registry 桥接
        _card("TSK-DEC-0611", COMMON_TITLE,
              "桥接正文·中等长度",
              "2026-11-26T19:20:00+08:00", task_id="TSK-DEC-0610",
              staged_at="2026-11-26T19:20:00+08:00"),
        # 新：queue 卡，时间最新，含新证据
        _card("TSK-DEC-0610-v2", COMMON_TITLE,
              "新正文·死锁在陈正秋，配额释放后 27B 两槽 54.7GB 不可能，建议分档。",
              "2026-11-26T19:40:01+08:00", task_id="TSK-DEC-0611",
              staged_at="2026-11-26T19:40:01+08:00"),
        # 无关卡：标题不同、无指针
        _card("TSK-DEC-0700", UNRELATED_TITLE, "无关正文",
              "2026-11-26T19:10:00+08:00", task_id="",
              staged_at="2026-11-26T19:10:00+08:00"),
    ]


def _ids_for(kept, title):
    return [c["id"] for c in kept if str(c.get("title") or "") == title]


# ---- 判据函数（一阶自证：同一函数既跑真实现，也跑"坏实现"的期望值）----
def judge_same_issue(kept_ids):
    """同议题只剩 1 张，且是内容最新那张（TSK-DEC-0610-v2）。"""
    return kept_ids == ["TSK-DEC-0610-v2"]


def judge_unrelated_intact(kept_ids):
    return "TSK-DEC-0700" in kept_ids


RESULTS = []


def check(name, cond, detail=""):
    RESULTS.append((name, bool(cond), detail))
    print(("PASS  " if cond else "FAIL  ") + name + (("  :: " + detail) if detail else ""))


def main():
    mod = _load()
    fold = mod._consolidate_lineage

    # ---------- case 1/2：真实现，三张同议题 ----------
    items = _three_same_issue()
    kept, archived = fold(items)
    ids = _ids_for(kept, COMMON_TITLE)
    check("case1 同议题只剩 1 张", len(ids) == 1, "实际=%r" % (ids,))
    check("case2 留的是内容最新那张（不是最长那张）",
          judge_same_issue(ids), "实际=%r" % (ids,))

    # 被折叠的两张必须进归档且留痕（不能两边都不见）
    arc = {a["id"]: a for a in archived}
    lost = [i for i in ("RUL-BUDGET-COST-CHANGE-20261126-190150", "TSK-DEC-0611")
            if i not in arc]
    check("case2b 被折叠卡进 archived_items（无静默丢失）", not lost, "缺=%r" % (lost,))
    wrong_ref = [i for i, a in arc.items()
                 if str(a.get("superseded_by") or "") != "TSK-DEC-0610-v2"
                 or "已被" not in str(a.get("status_text") or "")]
    check("case2c 归档行 superseded_by 指向存活卡且带「已被 X 取代」",
          not wrong_ref, "不符=%r" % (wrong_ref,))

    # ---------- case 3：一阶红证——坏实现（留旧弃新）必须被判 FAIL ----------
    check("case3 判据非空转：期望『只剩最新那张』", judge_same_issue(ids) is True)
    check("case3b 一阶红证：同样的判据喂『只留旧卡』必须为 False",
          judge_same_issue(["RUL-BUDGET-COST-CHANGE-20261126-190150"]) is False)
    check("case3c 一阶红证：喂『留两张』也必须为 False",
          judge_same_issue(["TSK-DEC-0610-v2", "TSK-DEC-0611"]) is False)

    # ---------- case 4：无血缘卡不受影响 ----------
    check("case4 无血缘卡仍在板上", judge_unrelated_intact([c["id"] for c in kept]))
    check("case4b 无血缘卡未被归档",
          "TSK-DEC-0700" not in arc)
    d = [c for c in kept if c["id"] == "TSK-DEC-0700"]
    check("case4c 无血缘卡正文未被改写",
          bool(d) and d[0]["note"] == "无关正文" and "superseded_by" not in d[0])
    check("case4d 跨容器不重复（kept ∩ archived = ∅）",
          not ({c["id"] for c in kept} & set(arc)))

    # ---------- case 5：指针指向上一轮已归档的前驱（真实事故路径）----------
    items5 = [
        _card("TSK-DEC-0610-v2", COMMON_TITLE, "新正文", "2026-11-26T19:40:01+08:00",
              task_id="TSK-DEC-0611", staged_at="2026-11-26T19:40:01+08:00"),
        _card("RUL-BUDGET-COST-CHANGE-20261126-190150", COMMON_TITLE, "旧正文",
              "2026-11-26T19:01:50+08:00", task_id="TSK-DEC-0610",
              staged_at="2026-11-26T19:01:50+08:00"),
    ]
    pre_archived = [{"id": "TSK-DEC-0610", "status": "superseded",
                     "superseded_by": "TSK-DEC-0610-v2"}]
    kept5, arc5 = fold(items5, pre_archived)
    ids5 = _ids_for(kept5, COMMON_TITLE)
    check("case5 指针指向已归档前驱时仍能接到存活卡",
          judge_same_issue(ids5), "实际=%r" % (ids5,))
    check("case5b 原有归档行未被丢弃",
          any(a.get("id") == "TSK-DEC-0610" for a in arc5))

    # ---------- case 6：族内全缺 staged_at ⇒ 拒绝合并（否则写盘被 E_NO_STAMP 打回）----
    items6 = [
        _card("X-A", COMMON_TITLE, "甲", "2026-11-26T19:00:00+08:00", task_id="X-B"),
        _card("X-B", COMMON_TITLE, "乙", "2026-11-26T19:30:00+08:00", task_id="X-A"),
    ]
    kept6, _arc6 = fold(items6)
    check("case6 族内全部缺 staged_at ⇒ 两张都留（不静默丢卡）",
          sorted(c["id"] for c in kept6) == ["X-A", "X-B"],
          "实际=%r" % ([c["id"] for c in kept6],))

    bad = [n for n, ok, _ in RESULTS if not ok]
    print("\n%d 条断言：%d 绿 %d 红" % (len(RESULTS), len(RESULTS) - len(bad), len(bad)))
    if bad:
        print("红：" + ", ".join(bad))
        return 1
    print("verdict OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
