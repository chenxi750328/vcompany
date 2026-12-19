#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-third-state.py —— 需求第三态与 FT 跨项目归属的判据自证（R-20261211 三阶）。

背景（2026-12-04 陈方思报的缺口）：索引里写了 `ft_waived`，但 reqinv.py 只读 sr_refs ⇒
看板上 FT-OPS-BOARD-003 仍是橙标「无 SR（未拆）」。写了投影没有消费者 = 又一个「看起来处理了实际没有」。
另：FT-ROUTE-COST-001 的 or_refs 跨 vcompany / smartag 两个项目，旧实现 `pset[0]`（取数组第一个）
把归属定成了隐含顺序，规则没写下来 ⇒ 换个取法就出第三个数。

一阶 坏件必红：
  · 未拆集合里出现已降级/已合并的 FT ⇒ 红
  · waived 值是 dict 但没 judge ⇒ 理由必须给占位，不许空
  · 多数归属函数：单 OR / 多数 / 并列 三种输入各给错答案 ⇒ 红
二阶 好件必绿：
  · FT-OPS-BOARD-003 不在 unmapped（30 条），在 waived_ft 且有理由
  · FT-ROUTE-COST-001 归 vcompany（多数 2/3），also_affects 含 SmartAG
  · unmapped ∩ (waived ∪ merged) = ∅
三阶 负控（两向自证，否则「恒真」）：
  · 清空索引 ft_waived ⇒ 该 FT 必须重新出现在 unmapped（30→31）⇒ 证明消费者真的读了它
  · 清空后 waived_ft 为空 ⇒ 证明不是把 30 写死的
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, "/home/cx/dptest/reviews-site")
import reqinv  # noqa: E402

IDX = "/home/cx/dptest/docs/ipd/TR2/or-ft-sr-index.json"
FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:240]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def rebuild_with_index(path):
    """把 reqinv.INDEX 指到临时索引并清缓存重建（判据要能真跑，不许手改全局常量后不还原）。"""
    old_idx, old_cache = reqinv.INDEX, dict(reqinv._CACHE)
    reqinv.INDEX = path
    reqinv._CACHE["key"] = None
    reqinv._CACHE["data"] = None
    try:
        return reqinv.build()
    finally:
        reqinv.INDEX = old_idx
        reqinv._CACHE.update(old_cache)


def main():
    d = reqinv.build()
    live_waived = set(d["waived_ft"])
    live_merged = set(d["merged_ft"])
    unm = set(d["unmapped_ft"])

    print("[一阶] 坏件必红：判据不许放空")
    chk("未拆集合 ∩ 第三态 = ∅（若相交就是消费者没读过）", not (unm & (live_waived | live_merged)),
        sorted(unm & (live_waived | live_merged)))

    # waived 值缺理由时不能给空串（空理由＝看不出为什么处理过）
    tmpd = tempfile.mkdtemp(prefix="ts-")
    try:
        raw = json.load(open(IDX, encoding="utf-8"))
        bad = copy.deepcopy(raw)
        bad["ft_waived"] = {"FT-OPS-BOARD-003": {}}
        bp = os.path.join(tmpd, "bad.json")
        json.dump(bad, open(bp, "w", encoding="utf-8"), ensure_ascii=False)
        db = rebuild_with_index(bp)
        chk("waived 没写 judge ⇒ 理由必给占位（不许空）",
            bool(db["waived_ft"].get("FT-OPS-BOARD-003")),
            db["waived_ft"])
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)

    # 归属函数三态（纯函数，直接喂输入）
    maj, also, basis = reqinv._attr_ft_project(["OR-COST-001", "OR-COST-002", "OR-SAG-003"])
    chk("多数归属：2/3 ⇒ vcompany", maj["id"] == "vcompany", maj)
    chk("多数归属：另涉 SmartAG 保留", [x["id"] for x in also] == ["smartag"], [x["id"] for x in also])
    # 并列：OR-SAG-001 与 OR-COST-001 各 1 票 ⇒ 取字典序最小 or_ref 的项目
    tie, _, tb = reqinv._attr_ft_project(["OR-SAG-001", "OR-COST-001"])
    chk("并列归属：按字典序最小 or_ref 定（OR-COST-001 ⇒ vcompany）", tie["id"] == "vcompany", (tie["id"], tb))
    one, a1, b1 = reqinv._attr_ft_project(["OR-SAG-002"])
    chk("唯一 OR ⇒ 该项目，且 also 为空", one["id"] == "smartag" and not a1, (one["id"], b1))

    print("[二阶] 好件必绿：真源必须体现第三态与显式归属")
    chk("FT-OPS-BOARD-003 已不在 unmapped（31→30）", "FT-OPS-BOARD-003" not in unm, "仍在未拆里")
    chk("FT-OPS-BOARD-003 在 waived_ft 且有理由",
        "FT-OPS-BOARD-003" in live_waived and bool(d["waived_ft"]["FT-OPS-BOARD-003"]),
        d["waived_ft"])
    chk("理由提到降级/非功能约束", "非功能约束" in d["waived_ft"].get("FT-OPS-BOARD-003", ""),
        d["waived_ft"])
    assertUnmapped = len(unm)
    chk("未拆 30 条（库存口径，扫描时刻 %s）" % d.get("generated", "")[:19], assertUnmapped == 30, assertUnmapped)
    f = next(x for x in d["fts"] if x["id"] == "FT-ROUTE-COST-001")
    chk("FT-ROUTE-COST-001 归 vcompany（多数）", f["proj"]["id"] == "vcompany", f["proj"])
    chk("其 also_affects 含 SmartAG", [x["id"] for x in (f.get("also_affects") or [])] == ["smartag"],
        f.get("also_affects"))
    chk("归属 basis 写清规则（多数/并列）", "多数" in f["proj"]["basis"] or "并列" in f["proj"]["basis"],
        f["proj"]["basis"])

    print("[三阶] 负控：清空第三态 ⇒ 该 FT 必须回来（两向自证）")
    tmpd = tempfile.mkdtemp(prefix="ts2-")
    try:
        raw = json.load(open(IDX, encoding="utf-8"))
        gone = copy.deepcopy(raw)
        gone.pop("ft_waived", None)
        gone["ft_waived"] = {}
        gp = os.path.join(tmpd, "gone.json")
        json.dump(gone, open(gp, "w", encoding="utf-8"), ensure_ascii=False)
        dg = rebuild_with_index(gp)
        chk("清空 ft_waived ⇒ FT-OPS-BOARD-003 回到 unmapped",
            "FT-OPS-BOARD-003" in set(dg["unmapped_ft"]), len(dg["unmapped_ft"]))
        chk("清空后未拆 = 31（多出这一条）", len(dg["unmapped_ft"]) == 31, len(dg["unmapped_ft"]))
        chk("清空后 waived_ft 为空（不是把 30 写死）", not dg["waived_ft"], dg["waived_ft"])
        chk("还原后未拆回到 30（无副作用）", len(reqinv.build()["unmapped_ft"]) == 30,
            len(reqinv.build()["unmapped_ft"]))
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（第三态有消费者 / 清空必回退 / 归属规则显式且可复算）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
