#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""卡面形状检查（只读）：把「我要记住」搬成「跑一条命令」。

陈小九-VP 2026-11-28 21:32 自检：他自己建的 14 张卡 **14/14 全部过不了他自己的判据**
（全部 `acceptance_criteria` 存成 str，不是 list；2/14 `owner_seat` 是占位符 `owner_unresolved`）。

★ 他只报了这三件里的两件能机械判的；第三件（六要素 / `controls` 三格 / `location_key`）
  我**不猜**：`location_key` 在判据件契约 §… 已裁「答不出 consumer ⇒ 该删」，故本件不检它，
  并在输出里**点名**这条没检 —— 跳过必须点名。

本件只做**确定可判**的两件：
  A. `acceptance_criteria` 的类型：list（每条一个 AC）/ str（会被按字符或按行拆开）/ 其它
  B. `owner_seat` 是不是占位符（`owner_unresolved` / 空 / 非编制表席名）

退出码（与全套判据同一码表）：
  0 全部合规 ｜ 1 有发现 ｜ 4 **什么都没看**（分母为 0 —— 空判必须与全绿分开）
"""
import json
import os
import sys

ROOT = os.environ.get("CARD_SHAPE_ROOT") or "/home/cx/dptest"
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
PLACEHOLDER = {"", "owner_unresolved", "owner", "tbd", "none", "null", "-"}


def load_rows(path=LEDGER):
    rows = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def latest_by_id(rows):
    """台账 append-only ⇒ 同 id 多行时**只有末行是真值**（把版本数当行数是今晚第 N 次踩的坑）。"""
    out = {}
    for r in rows:
        if r.get("id"):
            out[r["id"]] = r
    return out


def ac_shape(v):
    if isinstance(v, list):
        return "list"
    if isinstance(v, str):
        return "str"
    if v is None:
        return "missing"
    return type(v).__name__


def check_card(card):
    ac = card.get("acceptance_criteria")
    shape = ac_shape(ac)
    owner = str(card.get("owner_seat") or "").strip()
    problems = []
    if shape != "list":
        problems.append({"code": "E_AC_NOT_LIST", "shape": shape,
                         "detail": "AC 必须是 list（每条一个）；str 会被按行或按字符拆开"
                                   "（0490 / 0616 各撞过一次）"})
    if owner.lower() in PLACEHOLDER:
        problems.append({"code": "E_OWNER_PLACEHOLDER", "owner": owner,
                         "detail": "owner_seat 是占位符/空 ⇒ 「谁执行」这个问题从未被回答（0685）"})
    return {"id": card.get("id"), "ac_shape": shape,
            "ac_count": len(ac) if isinstance(ac, list) else (len(ac.splitlines()) if isinstance(ac, str) else 0),
            "owner_seat": owner, "problems": problems}


def census(ids=None, path=LEDGER):
    cards = latest_by_id(load_rows(path))
    picked = [cards[i] for i in ids if i in cards] if ids else list(cards.values())
    missing = [i for i in (ids or []) if i not in cards]
    results = [check_card(c) for c in picked]
    bad = [r for r in results if r["problems"]]
    return {"checked": len(results), "bad": len(bad), "missing_ids": missing,
            "ac_str": sum(1 for r in results if r["ac_shape"] == "str"),
            "owner_placeholder": sum(1 for r in results if r["owner_seat"].lower() in PLACEHOLDER),
            "not_checked": [{"item": "六要素 / controls 三格 / location_key",
                             "why": "口径未落到可机判的定义（location_key 已裁『答不出 consumer ⇒ 该删』）"
                                    "⇒ 本件不猜判据，只点名跳过"}],
            "results": results}


def main():
    # ★ 2026-11-29T04:04：原来手搓 argv 解析 ⇒ `--help` 里没有 `--ids`，
    #   于是我在信里写「python3 tools/card-shape.py --ids …」，对方跑 `--help` 查不到这个参数
    #   ⇒ checks-quoted-cmds 判 E_QUOTED_CMD_UNRUNNABLE。**信里给的入口必须存在。**
    import argparse
    ap = argparse.ArgumentParser(
        description="卡面形状检查（只读）：AC 必须是 list、owner_seat 不许占位符")
    ap.add_argument("--ids", default="", help="逗号分隔的任务号；缺省=台账里全部卡")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    ids = [x.strip() for x in a.ids.split(",") if x.strip()]
    res = census(ids)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print("卡面形状（只读）｜检查 %d 张｜有发现 %d 张" % (res["checked"], res["bad"]))
        print("  AC 存成 str: %d 张｜owner_seat 占位符/空: %d 张"
              % (res["ac_str"], res["owner_placeholder"]))
        for r in res["results"]:
            if r["problems"]:
                print("  ❌ %s  ac=%s(%d)  owner=%r  → %s"
                      % (r["id"], r["ac_shape"], r["ac_count"], r["owner_seat"],
                         ",".join(p["code"] for p in r["problems"])))
        for m in res["missing_ids"]:
            print("  ⚠️ 查不到: %s（不是合规，是**没有分母**）" % m)
        for n in res["not_checked"]:
            print("  ⏭ 未检（点名）: %s —— %s" % (n["item"], n["why"]))
    if res["checked"] == 0:
        return 4
    return 1 if res["bad"] else 0


if __name__ == "__main__":
    sys.exit(main())
