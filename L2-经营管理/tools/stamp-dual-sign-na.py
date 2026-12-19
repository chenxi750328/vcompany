#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""给「裁决卡（DEC）」打双签不适用标记 —— 落 VP 2026-11-28 14:45 第三次给的裁定 A。

裁定原文：**415 已裁 A（标注不适用）｜落地 = 卡面标「本类卡不适用双签」+ 盘点件按 sub_type=dec_ruling
单列不计入红项分母。**

★ 我只对 **category=DEC** 的卡打这个标（335/415），**不**顺手把 DEL/GRV/DEV 也算进去：
  那些是**工作单**，工作单本来就要双签；把它们一起标"不适用"等于**用声明制造覆盖**，
  是"永久绿"版的 §686（永久红训练人跳过 ⇄ 永久绿训练人不看）。
  剩下 80 张继续按"机制未覆盖"单列 —— 这个数我照报，不因为裁定 A 就消失。

★ 写法：只追加一行（整行副本 + 四个标记字段 + 一条 change_history），
  不改 status / note / AC / agreements；重复跑是幂等的（已标过的跳过）。
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
TZ = timezone(timedelta(hours=8))
FIELD = "dual_sign_na"
SUB_TYPE = "dec_ruling"


def now():
    return datetime.now(TZ).replace(microsecond=0).isoformat()


def load_last(path):
    last, order = {}, []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            if not line.strip():
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if not isinstance(d, dict) or not d.get("id"):
                continue
            tid = str(d["id"])
            if tid not in last:
                order.append(tid)
            last[tid] = d
    return last, order


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="真写（默认 dry-run 只打印将要标的卡）")
    ap.add_argument("--category", default="DEC", help="只标这个 category（默认 DEC；别乱扩）")
    ap.add_argument("--limit", type=int, default=0, help="最多处理几张（0=不限，便于小批验证）")
    a = ap.parse_args()

    last, order = load_last(REG)
    term = ("done", "verified", "closed", "accepted", "executed")
    todo = []
    unshape = []          # agreements 形状不认识（int/str/…）：不可判"有没有签"
    for tid in order:
        d = last[tid]
        if str(d.get("status") or "") not in term:
            continue
        if str(d.get("category") or "") != a.category:
            continue
        # ★★ 陈方瑟 2026-11-29T02:25 §四（比崩溃更贵的一格）：`agreements` 若是 **int**，
        #   原写法 `(d.get("agreements") or [])` 里 `2` 是**真值** ⇒ 不抛错，而这卡被读成"**有签**"。
        #   ⇒ 数据坏了被读成"有签" = 把"判不了"当成"已判"。
        #   修：形状不认识 ⇒ **既不标"有签"也不标"无签"**，单列 unshape 并计数（不可表示优于事后判）。
        _ag = d.get("agreements")
        if _ag is not None and not isinstance(_ag, list):
            unshape.append({"id": tid, "agreements_type": type(_ag).__name__, "value": repr(_ag)[:40]})
            continue
        if (isinstance(_ag, list) and _ag) or d.get("intent_hash"):
            continue                     # 进过双签机制的卡不在此列（那是 I3 真红的地盘）
        if str(d.get(FIELD) or "") == SUB_TYPE:
            continue                     # 幂等
        todo.append(d)
    if a.limit:
        todo = todo[:a.limit]

    print("measured_at=%s｜台账 %s" % (now(), REG))
    if unshape:
        print("⚠️ agreements 形状不认识 %d 张 ⇒ **本轮不判它们**（原写法会把 int 2 读成『有签』）：%s"
              % (len(unshape), "; ".join("%s=%s(%s)" % (x["id"], x["agreements_type"], x["value"])
                                          for x in unshape[:5])))
    print("待标 %s 类「不适用双签」的卡：%d 张（dry-run=%s）"
          % (a.category, len(todo), "是" if not a.apply else "否"))
    if not todo:
        return 0
    for d in todo[:8]:
        print("  %-22s status=%-9s created=%s" % (d.get("id"), d.get("status"),
                                                  str(d.get("created_ts") or "")[:10]))
    if len(todo) > 8:
        print("  ……（其余 %d 张略）" % (len(todo) - 8))
    if not a.apply:
        print("⇒ dry-run，未写台账。加 --apply 才落。")
        return 0

    stamp_at, n_ok = now(), 0
    with open(REG, "a", encoding="utf-8") as f:
        for d in todo:
            row = json.loads(json.dumps(d, ensure_ascii=False))
            row[FIELD] = SUB_TYPE
            row[FIELD + "_reason"] = "VP 2026-11-28 14:45 裁定 A：裁决卡不适用双签，单列不计入红项分母"
            row[FIELD + "_by"] = "chenzhengfei"
            row[FIELD + "_at"] = stamp_at
            row[FIELD + "_ruling_ref"] = "TSK-DEC-0675"
            row["updated_ts"] = stamp_at
            ch = list(row.get("change_history") or [])
            ch.append({"action": "dual_sign_na_stamped", "ts": stamp_at, "by": "chenzhengfei",
                       "sub_type": SUB_TYPE,
                       "note": "标注「本类卡不适用双签」（裁定 A）；本行只加标记，不动 status/note/AC/agreements"})
            row["change_history"] = ch
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
            n_ok += 1
    # task=None 是**有理由的**：本处一次写多张卡（批处理），没有单一卡片上下文。
    # 按 VP 2026-11-29T19:23 裁：无 task 上下文 ⇒ 静默不做（不告警、不产生待提交记录）。
    # ⇒ 这里刻意不传 task：传任意一张都会给那张卡记上不属于它的提交。
    commit_ledger(REG)  # TSK-DEC-0684 AC⑥：落盘即提交（失败只落清单，不拒写）
    print("已追加 %d 行（stamped_at=%s）" % (n_ok, stamp_at))
    print("校验：重跑本命令应显示待标 0 张（幂等）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
