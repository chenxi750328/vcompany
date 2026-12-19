#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「AC 能不能被指认」写成可执行的四问（陈方瑟 2026-11-29T01:49 §四）。

她的技术定义（这是她拒绝在 0661 上签 AC3b 的全部理由）：
  问一张卡「AC3b 的原文是什么？」，四种"答不出"必须可分辨 —— 今天它们在字段层面**同形**：
    ① 无 ac_clauses 且无 acceptance_criteria  ⇒ absent_reason=**no_field**   （整卡没有）
    ② 有 acceptance_criteria 但是 str          ⇒ absent_reason=**unstructured**（文本里可能有 "AC3b" 字样，但不能担保那段就是那一条）
    ③ ac_clauses 里没有 cid==AC3b              ⇒ absent_reason=**no_such_cid**（有别条，没这条）
    ④ cid 有但 text 为空                        ⇒ absent_reason=**empty_text**
  另外她要求（§三）：**cid 必须 stored、且必须与 text 同屏存（同一 dict）**。
  只存序号 = 把判据钉在一个会变的整数上。

本工具只做只读判定，不改任何卡；`--require-stored-cid` 会把"用序号顶替 cid"的条目标成 E_CID_NOT_STORED。
rc：0 全部可指认｜20 存在答不出（四档之一）｜2 台账不可读｜64 用法错
用法：tools/ac-clause-locate.py --card TSK-DEL-0661 --cid AC3b [--json]
      tools/ac-clause-locate.py --census            # 全库四档分布
"""
import argparse
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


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
            cid = r.get("id")
            if cid:
                cards[cid] = r          # 文件序末行 = overwrite
    return cards


# ---------------------------------------------------------------------------
# ★★ 陈方瑟 2026-11-29T03:12 §三/§四：`unstructured` 是**三格合一**。她实测分母=1312 张 str 卡：
#   ① 行首 `AC<k>（…` 连注 ⇒ 可机器切段            **3 张**（0661 在内）
#   ② 行首有 AC 头、但无连注 ⇒ 切不干净            **82 张**
#   ③ 全文无 AC 字样 ⇒ 无从下手                    **1227 张**
#   ⇒ 三格处置完全不同（①能签附引用｜②要人补连注｜③必须改卡），合并成一格等于"同一格里三种处置"。
# 并且她把"可指认"的**担保类型**说清了：①的依据是**文本约定**（行首 `AC<k>（` 起、下一个行首 AC 止），
#   不是 schema —— schema 由写入端保证，文本约定由写卡的人自觉保证 ⇒ **谁都能破坏，且破坏时不报警**。
#   所以每一条 marker 命中都必须带 `marker_span={start,end,sha8}`，让"我指的是哪一段"可复算；
#   否则这个新档只是把 unstructured 换了个名字。
# 规则宽度声明（她的自查教训：窄模式只数到 2 张，宽模式 85/124）：本件三种宽度都数，且各自标名。
_MARK_HEAD = re.compile(r"^[ \t]*AC(\d+)([a-z]?)", re.M)          # 行首 AC 头（任何形态）
_MARK_CJK = re.compile(r"^[ \t]*AC(\d+)([a-z]?)[（(]", re.M)        # 行首 AC 头 + 连注（可切段的约定）
_ANY_AC = re.compile(r"AC\d+")                                       # 任何 AC 字样（最宽，只作参考）


def _span_of(ac, want):
    """按文本约定切出 want 那一段：起点=行首 `AC<k>（`，终点=下一个行首 `AC` 或文末。"""
    hits = [m for m in _MARK_CJK.finditer(ac)]
    for i, m in enumerate(hits):
        cid = "AC" + m.group(1) + m.group(2)
        if cid != want:
            continue
        start = m.start()
        end = hits[i + 1].start() if i + 1 < len(hits) else len(ac)
        seg = ac[start:end].rstrip("\n")
        return {"start": start, "end": end, "len": len(seg), "text": seg,
                "sha8": __import__("hashlib").sha256(seg.encode("utf-8")).hexdigest()[:8],
                "basis": "text_marker(AC<k>（ 起、下一个 \\nAC 止)"}
    return None


def _str_kind(ac, want):
    """str 型 AC 的三格（她说必须分开数）：locatable_by_marker / headed_not_delimited / no_ac_marker。"""
    if _MARK_CJK.search(ac):
        return "locatable_by_marker"
    if _MARK_HEAD.search(ac):
        return "headed_not_delimited"
    return "no_ac_marker"


def locate(card, want, marker_rule=False, expect_sha8=""):
    """返回 (ok, payload)。ok=False 时 payload 带 absent_reason（四档之一）+ 证据。"""
    w = str(want or "").strip()
    if not w:
        return False, {"absent_reason": "E_USAGE", "detail": "--cid 不能为空"}
    has_field = "acceptance_criteria" in card
    ac = card.get("acceptance_criteria")
    clauses = card.get("ac_clauses")
    idx = [c for c in (clauses or []) if isinstance(c, dict)]
    # ③④ 先看 ac_clauses（结构化通道优先；str 永远不参与"指认"）
    if idx:
        hit = [c for c in idx if str(c.get("cid") or "").strip() == w]
        if not hit:
            return False, {"absent_reason": "no_such_cid", "cids_present": [c.get("cid") for c in idx][:20],
                           "detail": "结构化条款里有 %d 条，但没有 cid==%s" % (len(idx), w)}
        h = hit[-1]
        # ★ 她 03:12 §六第六档：现有五档**全部是"指不住"**；"指住了、内容却不是我以为的那条"这一格没有码。
        #   ⇒ E_SPAN_MISMATCH：按规则切出来的段 sha8 ≠ 引用里写的 sha8（也能用于 ac_clauses 的 stored_sha8）。
        _want_sha = str(h.get("stored_sha8") or h.get("sha8") or "").strip()
        txt = str(h.get("text") or "").strip()
        if _want_sha:
            _got = __import__("hashlib").sha256(txt.encode("utf-8")).hexdigest()
            if not _got.startswith(_want_sha.split(":")[-1][:8]):
                return False, {"absent_reason": "E_SPAN_MISMATCH", "cid": w,
                               "stored_sha8": _want_sha[:12], "computed_sha8": _got[:12],
                               "detail": "指住了这一条，但内容与记录里的摘要不一致 ⇒ 『指住了』不等于『内容没变』"}
        if not txt:
            return False, {"absent_reason": "empty_text", "cid": w,
                           "detail": "cid 存在但 text 为空"}
        # 她 §三：cid 必须 stored —— 用序号顶替的不算可指认
        if "cid" not in h or not str(h.get("cid")).strip():
            return False, {"absent_reason": "E_CID_NOT_STORED", "detail": "该条没有 stored cid（只用序号）"}
        return True, {"cid": w, "text": txt, "source": "ac_clauses",
                      "index": idx.index(h), "clauses_total": len(idx)}
    # ① 两个字段都没有
    if not has_field:
        return False, {"absent_reason": "no_field",
                       "detail": "既无 ac_clauses 也无 acceptance_criteria（键不在，不是值为空）"}
    # ② 有 acceptance_criteria：str ⇒ 不可指认（哪怕文本里出现目标字样）
    if isinstance(ac, str):
        mentioned = bool(re.search(re.escape(w), ac))
        kind = _str_kind(ac, w)
        span = _span_of(ac, w) if kind == "locatable_by_marker" else None
        if marker_rule and span:
            # ★ 第六档（她 §六）：现有五档**全部是"指不住"**；"指住了、内容却不是我以为的那条"没有码。
            #   调用方给了期望摘要 ⇒ 切出来的段必须与之一致，否则 E_SPAN_MISMATCH。
            _exp = str(expect_sha8 or "").strip()
            if _exp and not span["sha8"].startswith(_exp[:8]):
                return False, {"absent_reason": "E_SPAN_MISMATCH", "cid": w,
                               "expected_sha8": _exp[:12], "computed_sha8": span["sha8"],
                               "span": {"start": span["start"], "end": span["end"], "len": span["len"]},
                               "detail": "按约定**指住了**这一条，但切出来的段与期望摘要不同 ⇒ 『指住了』不等于『内容没变』"}
            # ★ D 档（她的第四选项）：不改卡、不改 schema，按文本约定指认 —— 但必须带 span 才可复算
            return True, {"cid": w, "text": span["text"], "source": "text_marker",
                          "marker_span": {"start": span["start"], "end": span["end"],
                                          "len": span["len"], "sha8": span["sha8"]},
                          "basis": span["basis"],
                          "guarantee": "约定担保（写卡的人自觉）≠ schema 担保",
                          "warn": "读者必须知道：这一条不是机器担保的；任何人改这段文本都不会触发任何报警"}
        if marker_rule and kind == "headed_not_delimited":
            return False, {"absent_reason": "headed_not_delimited", "mentioned_in_text": mentioned,
                           "text_len": len(ac),
                           "detail": "行首有 AC 头但**没有连注** ⇒ 切不干净（要人补 `AC<k>（` 形式），不是改卡"}
        if marker_rule and kind == "no_ac_marker":
            return False, {"absent_reason": "no_ac_marker", "mentioned_in_text": mentioned,
                           "text_len": len(ac),
                           "detail": "全文没有任何 AC 头 ⇒ 无从下手（这一格才是真缺口：必须改卡）"}
        return False, {"absent_reason": "unstructured",
                       "str_kind": kind,          # ★ 三格必须在同一份 payload 里分开（不许只报 unstructured）
                       "mentioned_in_text": mentioned,
                       "text_len": len(ac),
                       "detail": "acceptance_criteria 是 str：文本里%s出现 %s 字样，但不能担保那段就是那一条"
                                 % ("确实" if mentioned else "没有", w)}
    if isinstance(ac, list):
        if not ac:
            return False, {"absent_reason": "empty_list",
                           "detail": "acceptance_criteria 是空 list（今天全库 0 例；空 list 与『没有』不可同形）"}
        return False, {"absent_reason": "unstructured",
                       "list_len": len(ac),
                       "detail": "acceptance_criteria 是 list 但无 cid 通道 ⇒ 只能按序数，序数会变（她 §三）"}
    return False, {"absent_reason": "E_SHAPE", "type": type(ac).__name__}


def census(cards):
    """全库：每张卡落在哪一档（以 cid='AC1' 为探针，问『这张卡能不能被指认』）。

    ★ 陈方瑟 03:12 §二：`unstructured` 必须拆三格 —— 三格处置不同（能签附引用 / 补连注 / 改卡）。
    ★ 她的自查教训（模式宽度改结论）：三种宽度各自计数并标名，读数必须带宽度。
    """
    dist = collections.Counter()
    widths = collections.Counter()
    for cid, r in cards.items():
        ok, p = locate(r, "AC1")
        dist["ok" if ok else p["absent_reason"]] += 1
        ac = r.get("acceptance_criteria")
        if isinstance(ac, str):
            dist["str_kind:" + _str_kind(ac, "AC1")] += 1
            if _MARK_CJK.search(ac):
                widths["w1_head_plus_cjk(可切段)"] += 1
        if isinstance(ac, str) and _MARK_HEAD.search(ac):
            widths["w2_head_any"] += 1
        if isinstance(ac, str) and _ANY_AC.search(ac):
            widths["w3_any_ac(最宽,仅参考)"] += 1
    return dist, widths


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--card", default="")
    ap.add_argument("--cid", default="")
    ap.add_argument("--census", action="store_true")
    # ★ D 档开关（陈方瑟 03:12 §四）：不改卡、不改 schema，按文本约定指认；
    #   命中必须带 marker_span={start,end,sha8}，否则只是把 unstructured 换个名字。
    ap.add_argument("--marker-rule", action="store_true")
    ap.add_argument("--expect-sha8", default="", help="期望的段摘要（判 E_SPAN_MISMATCH 用）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        cards = load_cards(LEDGER)
    except OSError as e:
        print(json.dumps({"code": "E_LEDGER_UNREADABLE", "detail": str(e)}, ensure_ascii=False))
        return 2
    if a.census:
        d, widths = census(cards)
        # ★ 三格必须分开报（她 §二）：①locatable_by_marker ②headed_not_delimited ③no_ac_marker
        _kinds = {k.split(":", 1)[1]: v for k, v in d.items() if k.startswith("str_kind:")}
        _str_n = sum(_kinds.values())
        out = {"cards": len(cards), "dist": {k: v for k, v in d.items() if not k.startswith("str_kind:")},
               "str_cards": _str_n,
               "str_kinds": _kinds,
               "str_kinds_sum_eq_str_cards": _str_n == (_kinds.get("locatable_by_marker", 0)
                                                        + _kinds.get("headed_not_delimited", 0)
                                                        + _kinds.get("no_ac_marker", 0)),
               "patterns": {"w1_head_plus_cjk": r"^[ \t]*AC(\d+)([a-z]?)[（(]",
                            "w2_head_any": r"^[ \t]*AC(\d+)([a-z]?)",
                            "w3_any_ac": r"AC\d+"},
               "pattern_widths": dict(widths),
               "note": ("三格处置不同：①能签（附 222 字引用 + span）｜②要人补连注｜③必须改卡；"
                        "宽度不同结论不同 ⇒ 读数必须带模式（她 §二 自查）"),
               "code": "E_UNIDENTIFIABLE" if any(k != "ok" for k in d
                                                if not k.startswith("str_kind:")) else "OK"}
        print(json.dumps(out, ensure_ascii=False, indent=1) if a.json else
              "卡 %d｜可指认 %d｜不可指认 %d\n  str 卡 %d ⇒ 三格：①可切段 %d｜②有头无连注 %d｜③无 AC 头 %d\n  宽度：%s"
              % (len(cards), d.get("ok", 0),
                 sum(v for k, v in d.items() if k != "ok" and not k.startswith("str_kind:")),
                 _str_n, _kinds.get("locatable_by_marker", 0), _kinds.get("headed_not_delimited", 0),
                 _kinds.get("no_ac_marker", 0), dict(widths)))
        return 0 if not any(k != "ok" for k in d if not k.startswith("str_kind:")) else 20
    if not a.card or not a.cid:
        print("用法：--card <id> --cid <AC3b>｜或 --census", file=sys.stderr)
        return 64
    card = cards.get(a.card)
    if card is None:
        print(json.dumps({"code": "E_NO_CARD", "card": a.card}, ensure_ascii=False))
        return 20
    ok, p = locate(card, a.cid, marker_rule=a.marker_rule, expect_sha8=a.expect_sha8)
    if a.json:
        print(json.dumps({"card": a.card, "cid": a.cid, "ok": ok, **p}, ensure_ascii=False, indent=1))
    else:
        if ok and p.get("source") == "text_marker":
            _sp = p["marker_span"]
            print("✅ 指认成功（**约定担保**，不是 schema 担保）：%s 的 %s" % (a.card, a.cid))
            print("   依据：%s" % p["basis"])
            print("   span：start=%d end=%d len=%d sha8=%s" % (_sp["start"], _sp["end"], _sp["len"], _sp["sha8"]))
            print("   原文：%s" % p["text"])
            print("   ⚠️ %s" % p["warn"])
        elif ok:
            print("✅ 指认成功：%s 的 %s\n   原文：%s\n   来源：%s（第 %d/%d 条）"
                  % (a.card, a.cid, p["text"], p["source"], p["index"] + 1, p["clauses_total"]))
        else:
            print("❌ 指认不出：%s 的 %s ⇒ absent_reason=**%s**" % (a.card, a.cid, p["absent_reason"]))
            print("   %s" % p.get("detail", ""))
    return 0 if ok else 20


if __name__ == "__main__":
    sys.exit(main())
