#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AC 形态的读取层兼容 + 写侧拒绝（陈方弦 2026-11-29T05:10 §四）。

他的判据（本件只实现它，不改别人的件）：
> **形态扩展不许靠改旧内容 —— 只能靠"读旧内容时按新形态解释"。**
> 因为改旧内容会作废签名，而签名是唯一能证明"当时确实是这样"的东西。
> 因此：`AC` 从 `str` 升到 `[{text, stale_ok}]`，旧 `str` 统一读作 `[{text:<str>, stale_ok:null}]`
> —— 用读取层兼容函数，不用数据迁移；而"把 stale_ok 写到旧 str 卡"必须**写侧拒绝**
> （`E_AC_SHAPE_OLD`），不能靠"大家记得别写"。

★ 本件**不参与** intent_hash 计算，这一点是硬约束而不是注释：
  签名绑定的是**当时那份内容**；把 str 解释成 list 只属"读法"，一旦进入 hash，
  旧卡的 a274a779 立刻变，两签同时作废 —— 那正是这个方法要避免的代价。
  判据件 `_test-ac-shape-compat.py` ①-3 用「normalize 前后 intent_hash 相等」锁死它。

用法：
  python3 tools/ac_shape.py --card TSK-DEL-0661        # 人读：这张卡的 AC 按新形态是什么
  from ac_shape import normalize, check_write          # 程序用
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

E_AC_SHAPE_OLD = "E_AC_SHAPE_OLD"


def normalize(ac):
    """把任意形状的 AC 解释成统一形态。**只读，不改原对象，不参与 hash。**

    返回 {clauses:[{text, stale_ok}], basis, n, carries_stale_ok, writable_as_is}
      basis = "unset"（缺键/None/空）｜"legacy_str"（旧形态）｜"list"（新形态）｜"other:<类型>"
    """
    out = {"clauses": [], "basis": "unset", "n": 0, "carries_stale_ok": False,
           "writable_as_is": True, "why": ""}
    if ac is None or ac == "" or ac == []:
        out["why"] = "空值：按『没有 AC』读，不按『AC 为空字符串』读"
        return out
    if isinstance(ac, str):
        out["basis"] = "legacy_str"
        out["clauses"] = [{"text": ac, "stale_ok": None}]
        out["n"] = 1
        out["why"] = ("旧形态（整段文本）：stale_ok 统一读作 null —— "
                      "**null 表示『当时没有这个概念』，不是『作者说不需要』**")
        return out
    if isinstance(ac, (list, tuple)):
        out["basis"] = "list"
        items = []
        for x in ac:
            if isinstance(x, str):
                items.append({"text": x, "stale_ok": None})
            elif isinstance(x, dict):
                has = "stale_ok" in x
                out["carries_stale_ok"] = out["carries_stale_ok"] or has
                items.append({"text": x.get("text") or x.get("id") or "",
                              "stale_ok": x.get("stale_ok") if has else None,
                              "stale_ok_present": has})
            else:
                items.append({"text": str(x), "stale_ok": None})
        out["clauses"] = items
        out["n"] = len(items)
        out["why"] = "新形态（条目列表）"
        return out
    out["basis"] = "other:%s" % type(ac).__name__
    out["writable_as_is"] = False
    out["why"] = "既不是 str 也不是 list ⇒ 该形状无定义（不许自造读法）"
    return out


def check_write(card, new_ac):
    """写侧拒绝：旧 str 卡不许直接写 stale_ok（必须走"整卡升级 + 重签"的盖章轮）。

    返回 None（允许）或 {"code": E_AC_SHAPE_OLD, "why": ..., "next": ...}
    """
    cur = normalize((card or {}).get("acceptance_criteria"))
    # ★ 2026-11-29T05:3x 实测修正：CLI 传进来的 `--acceptance-criteria` 是**原始文本**（str），
    #   而 `normalize(str)` 一律判成 legacy_str ⇒ 守卫被自己绕过了（实测 rc=0、写成功）。
    #   ⇒ 守卫必须先尝试把"看起来是 JSON 列表"的入参解析成结构，再判；解析不了才按文本处理。
    #   这正是我今晚第三次踩同一族：**判据的输入形状与判据自己的假设不一致 ⇒ 它永远回答"放行"。**
    # ★★ 2026-11-29T05:3x 第二次实测修正（同一族，连续第四次）：`--acceptance-criteria` 是
    #   `action="append"` ⇒ 传进来的**永远是 list[str]**（每个元素是一段文本），
    #   我上一版只处理"str 且以 [ 开头" ⇒ 又绕过去了（实测 rc=0、写成功）。
    #   ⇒ 统一展开：任何一个元素若本身是 JSON 列表/对象，就展开后再判。
    #   一次判据被同一个坑绊两次，说明要改的不是"再补一个形状"，而是**先把入参归一**再判。
    def _flatten(x):
        if isinstance(x, str):
            _t = x.strip()
            if _t[:1] in "[{":
                try:
                    return _flatten(json.loads(_t))
                except Exception:
                    return [x]
            return [x]
        if isinstance(x, (list, tuple)):
            out = []
            for i in x:
                out.extend(_flatten(i))
            return out
        if isinstance(x, dict):
            return [x]
        return [x]
    new = normalize(_flatten(new_ac))
    if cur["basis"] != "legacy_str":
        return None
    # 新值里带了 stale_ok（非 None 才算"真的要表达"；显式 null 与"没有这个概念"同形，允许）
    if new["basis"] == "list" and any(c.get("stale_ok") is not None for c in new["clauses"]):
        return {"code": E_AC_SHAPE_OLD,
                "why": ("本卡 AC 是旧形态（整段文本）：直接写入 stale_ok 会让同一张卡上并存两种形态，"
                        "而旧形态没有存放它的位置 —— 那等于用写值表达一个读取层约定"),
                "next": ("两条路，都比『直接把 stale_ok 写进旧卡』便宜：①读取层已把旧 str 读作 "
                         "[{text, stale_ok:null}] ⇒ 不写也能表达『没有这个概念』；"
                         "②真要写 stale_ok，就把整张卡升级到 list **并重签**（形态升级搭一次必须重签的时刻，"
                         "一次付完形态的代价）")}
    return None


def load_cards(path):
    cards = {}
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            if r.get("id"):
                cards[r["id"]] = r
    return cards


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--card", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not a.card:
        print(json.dumps({"rc": 2, "code": "E_USAGE", "why": "需要 --card <id>"}, ensure_ascii=False))
        return 2
    try:
        cards = load_cards(LEDGER)
    except OSError as e:
        print(json.dumps({"rc": 2, "code": "E_LEDGER_UNREADABLE", "detail": str(e)}, ensure_ascii=False))
        return 2
    card = cards.get(a.card)
    if card is None:
        print(json.dumps({"rc": 2, "code": "E_NO_CARD", "id": a.card}, ensure_ascii=False))
        return 2
    n = normalize(card.get("acceptance_criteria"))
    payload = {"rc": 0, "id": a.card, "basis": n["basis"], "n_clauses": n["n"],
               "stale_ok_present_any": n["carries_stale_ok"],
               "first_clause_head": (n["clauses"][0]["text"][:80] if n["clauses"] else ""),
               "read_rule": n["why"],
               "note": "本件只给读法；不改数据、不参与 intent_hash（旧卡的 hash 不因本件改变）",
               "code": "OK"}
    print(json.dumps(payload, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
