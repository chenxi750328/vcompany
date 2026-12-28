#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""签名时效审计：答「签署那一刻的 live 是否等于当时写的 signed」，而不是「现在 live 是否等于 signed」。

来由（陈方瑟 2026-11-29T01:45 §四）：
  `live_hash == signed_hash` 有一个**恒真时刻** —— 刚刚重签之后。那一刻内容已变、签名也换了
  ⇒ 两者必然相等 ⇒ 判据全绿，而**所有引用旧内容的报表同时失效**。
  ⇒ 判据只能问"签署那一刻的 live 是否等于当时写的 signed"；这需要第五个字段。
  五件套：{value, measured_at, live_hash, signed_hash, **signed_live_hash**}。
  一句话形态：**"相等"要问相等的是哪两个时刻的值；只存当前值，就只能验最后一刻。**

本工具的三档（不许合并）：
  ① CONSISTENT      撑起当前内容的签覆盖的就是当前内容（signed_live_hash == live）
  ② SUPERSEDED_STALE 旧签覆盖的内容已被改过（replaces.intent_hash != live）⇒ 引用旧内容的报表失效
  ③ UNJUDGEABLE     老签没有 signed_live_hash / 没有 replaces ⇒ **判不出来，不是通过**
rc：0 无 ②③｜20 存在 ②（内容在签署后被改过）｜21 存在 ③（覆盖率不足，判不了）｜2 台账不可读
用法：tools/sign-supersede-audit.py [--json] [--limit N] [--card ID]
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


def load_cards(path):
    """按文件顺序折叠成末行（overwrite），与 queue/台账口径一致。"""
    cards, order = {}, []
    with open(path, encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError:
                continue
            cid = r.get("id")
            if not cid:
                continue
            if cid not in cards:
                order.append(cid)
            cards[cid] = r
    return [(cid, cards[cid]) for cid in order]


def live_hash(card):
    """当前内容的 intent_hash（与签名用的同一算法；取不到就 None + 码）。"""
    try:
        import importlib.util as u
        sp = u.spec_from_file_location("ti", os.path.join(ROOT, "tools", "task-intent.py"))
        m = u.module_from_spec(sp)
        sp.loader.exec_module(m)
        return m.intent_hash(card)["hash"], None
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, str(e)[:80])


def audit(card, lh, err):
    """★ 2026-11-29T02:5x 陈方瑟实测：原实现**三档不互斥** —— 同一签名既进 consistent 又进 stale
    （`:86` append consistent 后 `:90` 再 append stale，中间没有 continue），
    后果：**每次"改内容 → 重签成功"都追加一条 E_PRIOR_SIGN_CONTENT_CHANGED ⇒ 重签不能解除 stale，
    只会再加一条**；rc=0 退化成"从未改过内容就签"，正常迭代过的卡**永久 20** ⇒ 警报疲劳，
    而真正该处置的"改了没重签"被淹没在同一格里。她还指出 `consistent` 是**死字段**（初始化、追加、从不读）。

    改法用她的结构（§四）：把「旧签失效」从**卡判据**降为**引用判据** ——
      · 签名级三档**互斥**：consistent / signature_stale / unjudgeable，合计 = signatures_total
      · 卡级：`current_sign_ok` 判红绿（当前签是否覆盖当前内容）；`refs_stale_n` **只计数**，不改 rc
        （引用旧签才红的话，判定对象必须是"哪张报表引用了哪一条签"，那是报表的活，不是卡的活）
    """
    out = {"id": card.get("id"), "live_hash": lh, "live_hash_unavailable": err,
           "signatures_total": 0, "consistent": [], "signature_stale": [], "unjudgeable": [],
           "refs_stale_n": 0, "refs_stale": [], "current_sign_ok": None,
           # ★ 陈方瑟 2026-11-29T03:02 §四③：「current_sign_ok 必须问**最新那条签**」——
           #   "相等"要问相等的是哪两个时刻的值，**也要问是哪一条签**。原实现用
           #   `False if signature_stale else ...` ⇒ 一张卡上只要**残留**一条旧签就永久红，
           #   而残留并不代表"当前没有有效签"（task-sign.py:418 按 role 替换，但手写行/迁移行会残留）。
           #   判据对象因此必须点名：是哪条签、哪个时刻。
           "current_sign": None, "sigs": []}
    ags = card.get("agreements")
    if not isinstance(ags, list):
        return out
    for a in ags:
        if not isinstance(a, dict):
            continue
        out["signatures_total"] += 1
        role = a.get("role")
        slh = a.get("signed_live_hash")
        _ts = a.get("signed_at") or a.get("at") or a.get("ts") or ""
        out["sigs"].append({"role": role, "ts": str(_ts), "signed_live_hash": slh,
                            "intent_hash": a.get("intent_hash")})
        rep = a.get("replaces") if isinstance(a.get("replaces"), dict) else None
        # —— 引用判据（只计数，不改 rc）——
        if rep and rep.get("intent_hash") and lh is not None and rep["intent_hash"] != lh:
            out["refs_stale_n"] += 1
            out["refs_stale"].append({"role": role, "replaces_intent_hash": rep["intent_hash"],
                                      "replaces_at": rep.get("at"),
                                      "why": "E_PRIOR_SIGN_CONTENT_CHANGED"})
        # —— 签名级三档，**互斥**（一个签名只落一档）——
        if lh is None:
            out["unjudgeable"].append({"role": role, "why": "E_LIVE_HASH_UNAVAILABLE"})
        elif slh is None:
            out["unjudgeable"].append({"role": role, "why": "E_NO_SIGNED_LIVE_HASH",
                                       "intent_hash": a.get("intent_hash")})
        elif slh == lh:
            out["consistent"].append({"role": role, "signed_live_hash": slh})
        else:
            out["signature_stale"].append({"role": role, "signed_live_hash": slh,
                                           "why": "E_SIGNED_CONTENT_NO_LONGER_LIVE"})
    # 卡级判定：当前签覆盖当前内容才算绿；全判不出来 ⇒ 不可判（不是绿）
    n = out["signatures_total"]
    # 最新签 = 时间戳最大的那条（无 ts 的排最早；并列取后出现的——与台账"末行生效"一致）
    if n:
        _idx = max(range(len(out["sigs"])),
                   key=lambda i: (out["sigs"][i]["ts"], i))
        _cur = out["sigs"][_idx]
        out["current_sign"] = {"role": _cur["role"], "ts": _cur["ts"],
                              "signed_live_hash": _cur["signed_live_hash"],
                              "basis": "latest_by_ts" if _cur["ts"] else "latest_by_order(ts缺失)"}
        # ★★ 陈方瑟 2026-11-29T05:16 §三：**混合状态必须被显式拒绝。**
        #   同一张卡里有的签带时刻、有的不带 ⇒ 「最新」无定义（顺序是写入顺序，不是时间序）。
        #   今天 0 张纯属数据巧合：手写行 / 迁移行随时能造出来，而那时会静默退到"出现顺序"，
        #   把一个**可判**问题变成一个**不可判**问题 —— 与 J 格同源。
        _with_ts = [x for x in out["sigs"] if x["ts"]]
        out["basis_mixed"] = bool(_with_ts) and len(_with_ts) != len(out["sigs"])
        if lh is None:
            out["current_sign_ok"] = None       # 当前内容算不出来 ⇒ 判定对象缺席，不是红也不是绿
        elif _cur["signed_live_hash"] is None:
            out["current_sign_ok"] = None       # 最新签没带 slh ⇒ 判不出来
        else:
            out["current_sign_ok"] = (_cur["signed_live_hash"] == lh)
    return out


def hash_unavailable_scan(cards):
    """生产读取端：数 change_history 里带 `hash_unavailable` 的行（陈方瑟 2026-11-29T01:49 §一）。

    她实测：我信里写的 `hash_error` 在仓库 0 命中，件里真正的字段名是 **`hash_unavailable`** ——
    照信写判据的人 `row.get("hash_error")` 永远读不到值，**而且不会报错**，只会静默变成"没有 hash 错误"。
    ⇒ 本函数是该字段的第一个生产读取端：名字以**代码**为准，不以信为准。
    """
    hits = []
    for cid, r in cards:
        ch = r.get("change_history")
        if not isinstance(ch, list):
            continue
        for x in ch:
            if isinstance(x, dict) and x.get("hash_unavailable"):
                hits.append({"id": cid, "at": x.get("at") or x.get("ts"),
                             "code": str(x["hash_unavailable"])[:60]})
    return hits


def legacy_empty_hash_scan(cards):
    """生产读取端（第二半）：数 change_history 里 `old_intent_hash`/`new_intent_hash` 是**空串**的行。

    ★★ 陈方瑟 2026-11-29T02:56 §三：只读 `hash_unavailable` 的读取端对"未修的那一半写入路径"是**盲的**，
      而且不报错 —— `.get()` → None → 静默不命中。「读到了」证明存在；
      **读不到既可能是没有、也可能是没写**。旧行的"算不出来"就写在空串里。
    ⇒ 空串单独计数并单列；note 写死：**空串 ≠ 无变化**（它是 `_h_new = _h_old = ""` 那个年代的
      "算不出来"的表示，不是"hash 就是空"）。两种形态都要能数出来，不许合并。
    （2026-11-29T04:5x 实测：`--test-cases-replace` 已在 5fb1c817 修为 None + hash_unavailable，
      所以新行不再产生空串 ⇒ 本扫描器只对**历史行**有意义，这也正是它的存在理由。）
    """
    hits = []
    for cid, r in cards:
        ch = r.get("change_history")
        if not isinstance(ch, list):
            continue
        for x in ch:
            if not isinstance(x, dict):
                continue
            if x.get("old_intent_hash") == "" or x.get("new_intent_hash") == "":
                hits.append({"id": cid, "at": x.get("at") or x.get("ts"),
                             "old": repr(x.get("old_intent_hash"))[:8],
                             "new": repr(x.get("new_intent_hash"))[:8],
                             "action": x.get("action")})
    return hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--card", default="")
    a = ap.parse_args()
    try:
        cards = load_cards(LEDGER)
    except OSError as e:
        print(json.dumps({"code": "E_LEDGER_UNREADABLE", "detail": str(e)}, ensure_ascii=False))
        return 2
    if a.card:
        cards = [(c, r) for c, r in cards if c == a.card]
    rows = []
    for cid, r in cards:
        lh, err = live_hash(r)
        d = audit(r, lh, err)
        if d["signatures_total"] or d["refs_stale_n"]:
            rows.append(d)
    hu = hash_unavailable_scan(cards)
    legacy = legacy_empty_hash_scan(cards)
    # ★ 陈方瑟 2026-11-29T02:56 §二：档的粒度必须说清是"卡"还是"签名"。
    #   一张卡两个角色、一个新签一个旧签时，**卡只能落一个档** ⇒ 必有一边被吞。
    #   所以卡级单独给 cards_by_tier（并集口径、声明不可加），签名级给 n_of_m 可加合计。
    _cards_tier = {"consistent": 0, "signature_stale": 0, "unjudgeable": 0}
    for r in rows:
        if r["signature_stale"]:
            _cards_tier["signature_stale"] += 1
        elif r["unjudgeable"]:
            _cards_tier["unjudgeable"] += 1
        elif r["consistent"]:
            _cards_tier["consistent"] += 1
    # ★ 判读依据必须能在**汇总层**被计数（陈方瑟 05:16 §二）：只有 note 没有计数 ⇒
    #   「按时间戳判定的绿」与「按出现顺序判定的绿」在卡级汇总上完全同形，
    #   而按顺序判的绿**可靠性低于**按 ts 判的绿 ⇒ 更可靠的绿与凑巧的绿不能同形。
    _basis_by_ts = len([r for r in rows if r.get("current_sign", {}).get("basis", "").startswith("latest_by_ts")])
    _basis_by_order = len([r for r in rows if r.get("current_sign", {}).get("basis", "").startswith("latest_by_order")])
    _basis_mixed = [r for r in rows if r.get("basis_mixed")]
    red = [r for r in rows if r["current_sign_ok"] is False]
    unj = [r for r in rows if r["current_sign_ok"] is None and r["signatures_total"]]
    green = [r for r in rows if r["current_sign_ok"] is True]
    refs_n = sum(r["refs_stale_n"] for r in rows)
    sig_total = sum(r["signatures_total"] for r in rows)
    sig_consistent = sum(len(r["consistent"]) for r in rows)
    sig_stale = sum(len(r["signature_stale"]) for r in rows)
    sig_unj = sum(len(r["unjudgeable"]) for r in rows)
    tier_ok = (sig_consistent + sig_stale + sig_unj) == sig_total
    out = {
        "cards": len(cards), "cards_with_agreements": len([r for r in rows if r["signatures_total"]]),
        "signatures_total": sig_total,
        "sig_consistent": sig_consistent, "sig_signature_stale": sig_stale, "sig_unjudgeable": sig_unj,
        "tiers_mutually_exclusive": tier_ok,
        "cards_current_sign_ok_true": len(green),
        "cards_current_sign_ok_false": len(red),
        "cards_current_sign_ok_null": len(unj),
        "cards_tier_sum": len(green) + len(red) + len(unj),
        "refs_stale_n": refs_n,
        "current_sign_basis_note": "卡级红绿只问**最新那条签**（latest_by_ts）；残留的旧签只进 refs_stale_n（计数，不改 rc）",
        "cards_current_sign_basis_by_ts_n": _basis_by_ts,
        "cards_current_sign_basis_by_order_n": _basis_by_order,
        "cards_current_sign_basis_mixed_n": len(_basis_mixed),
        "cards_current_sign_basis_mixed_sample": [r["id"] for r in _basis_mixed][:5],
        "basis_reliability_note": "按出现顺序判的绿**可靠性低于**按 ts 判的绿（顺序=写入顺序）；"
                                  "混合（同卡有的签有 ts、有的没有）⇒ 『最新』无定义 ⇒ E_SIGN_ORDER_AMBIGUOUS（rc=20）",
        "cards_current_sign_has_lingering_stale": len([r for r in rows if r["signature_stale"] and r["current_sign_ok"] is True]),
        "refs_stale_note": "旧签覆盖的内容已变 = **引用判据**，只计数不改 rc；引用旧签的报表才红",
        "hash_unavailable_rows": len(hu), "hash_unavailable_sample": hu[:3],
        "legacy_empty_hash_rows": len(legacy), "legacy_empty_hash_sample": legacy[:3],
        "legacy_empty_hash_note": "空串 ≠ 无变化：它是 `_h_new = _h_old = \"\"` 那个年代的『算不出来』；"
                                  "新行（5fb1c817 起）已改为 None + hash_unavailable ⇒ 本栏只覆盖历史行",
        "cards_by_tier": _cards_tier,
        "cards_by_tier_note": "卡级并集口径（一卡多签时只落一个档）⇒ **不可加**；可加的是签名级 n_of_m",
        "sig_consistent_of_total": "%d/%d" % (sig_consistent, sig_total),
        "sig_signature_stale_of_total": "%d/%d" % (sig_stale, sig_total),
        "sig_unjudgeable_of_total": "%d/%d" % (sig_unj, sig_total),
        "detail": (red + unj)[: (a.limit or 10)],
        "code": ("E_SIGN_ORDER_AMBIGUOUS" if _basis_mixed else
                 ("E_CURRENT_SIGN_STALE" if red else ("E_UNJUDGEABLE" if unj else "OK"))),
    }
    # 混合时间戳是**数据缺陷**（不是不可判）：它让"最新"无定义，且静默回退会掩盖它 ⇒ rc=20
    rc = 20 if (red or _basis_mixed) else (21 if unj else 0)
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("台账 %s｜卡 %d｜有签名的卡 %d" % (os.path.relpath(LEDGER, ROOT), len(cards),
                                                out["cards_with_agreements"]))
        print("  签名级三档（**互斥**，合计必须等于签名总数 %d）：consistent %d｜signature_stale %d｜unjudgeable %d｜互斥=%s"
              % (sig_total, sig_consistent, sig_stale, sig_unj, tier_ok))
        print("  卡级（并集，声明合计≠卡数）：current_sign_ok true %d｜false %d｜null %d｜合计 %d"
              % (len(green), len(red), len(unj), out["cards_tier_sum"]))
        print("  引用判据（只计数，不改 rc）：refs_stale_n = **%d**（旧签覆盖的内容已变）" % refs_n)
        print("  ★ 卡级红绿只问**最新那条签**；残留旧签但仍判绿的卡 = **%d 张**（这些不是缺口，是正常迭代）"
              % out["cards_current_sign_has_lingering_stale"])
        # ★ 陈方瑟 02:56 §一：零桶也打印 —— 零计数不印不是"少一行"，是**合计失去可加性**，
        #   别人没法用算术发现你漏了一档。三档各占一行（含 0）。
        print("  ① CONSISTENT        （signed_live_hash == live）: **%d 条**（%d/%d）"
              % (sig_consistent, sig_consistent, sig_total))
        print("  ② SUPERSEDED_STALE  （旧签覆盖的内容已被改过）: **%d 条**（%d/%d）"
              % (sig_stale, sig_stale, sig_total))
        print("  ③ UNJUDGEABLE       （老签没有 signed_live_hash）：**%d 条**（%d/%d）"
              % (sig_unj, sig_unj, sig_total))
        print("  合计可加性：①+②+③ = %d = 签名总数 %d ⇒ %s"
              % (sig_consistent + sig_stale + sig_unj, sig_total, "成立" if tier_ok else "**不成立**"))
        print("  卡级（**不可加**，一卡多签只落一档）：consistent %d｜signature_stale %d｜unjudgeable %d"
              % (_cards_tier["consistent"], _cards_tier["signature_stale"], _cards_tier["unjudgeable"]))
        print("  ④ hash_unavailable 行（intent_hash 算不出来的留痕）: **%d 行**" % len(hu))
        print("  ⑤ 历史空串 hash 行（旧写入路径的『算不出来』）: **%d 行**｜空串 ≠ 无变化" % len(legacy))
        print("  ★ 重签成功 ⇒ signature_stale 清空、current_sign_ok=true ⇒ **不红**；"
              "refs_stale_n 继续计数（那是报表的活，不是卡的活）")
        for r in (red + unj)[: (a.limit or 6)]:
            t = (r["signature_stale"] or r["unjudgeable"] or [{}])[0]
            print("    - %s current_sign_ok=%s role=%s %s" % (r["id"], r["current_sign_ok"],
                                                             t.get("role"), t.get("why")))
        print("[sign-supersede-audit] rc=%d（0 绿 / 20 当前签已不覆盖当前内容 / 21 覆盖率不足）" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
