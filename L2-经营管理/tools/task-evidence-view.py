#!/usr/bin/env python3
"""读侧复数读：一张卡到底有哪些"证据"，各自是谁的、为的是哪件事。

为什么需要它（陈方弦 2026-11-28 13:56 的洞）：一个 `evidence_ref` 字符串装不下三件事 ——
  ① 代码被改好（evidence[]）、② 判据逐条跑绿（cases_checked[].evidence_ref）、
  ③ 独立复跑件（提交本身）。写侧取 evidence[0] 落成影子字段，等于**替读者选了一个"那个证据"**，
  而且选的是数组顺序决定的第 0 条。
裁决（VP 2026-11-28 14:45）：影子字段已撤，evidence_ref 恒 None；「有没有证据」由读者判。
本工具就是那个"读者"：**不落盘、每次现算、每一类都自报来源位置（origin）**。

用法：
  python3 tools/task-evidence-view.py --id TSK-DEL-0632
  python3 tools/task-evidence-view.py --id TSK-DEL-0632 --json
退出码：0 有证据｜1 无证据（**无证据不是绿，是"没有"**）｜2 台账读不到
"""
import argparse, json, os, sys

REG = os.environ.get("TASK_REGISTRY") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "task-registry.jsonl")


def fold(tid):
    cur = {}
    n = 0
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") == tid:
                cur.update(d)
                n += 1
    return cur, n


def collect(cur):
    out = []
    for i, e in enumerate(cur.get("evidence") or []):
        if isinstance(e, dict):
            out.append({"origin": "evidence[%d]" % i, "for": "fix",
                        "kind": e.get("kind"), "ref": e.get("sha") or e.get("id") or e.get("ref"),
                        "author": e.get("author"), "at": e.get("at_iso") or e.get("at")})
    for i, c in enumerate(cur.get("cases_checked") or []):
        if isinstance(c, dict) and c.get("evidence_ref"):
            out.append({"origin": "cases_checked[%d]" % i, "for": "verify",
                        "kind": "case", "ref": c.get("evidence_ref"),
                        "author": c.get("by_ag") or c.get("by"), "at": c.get("ts") or c.get("at"),
                        "ok": c.get("ok")})
    v = cur.get("verification")
    if isinstance(v, dict):
        for i, r in enumerate(v.get("refs") or []):
            if isinstance(r, dict):
                out.append({"origin": "verification.refs[%d]" % i, "for": "verify",
                            "kind": r.get("kind"), "ref": r.get("sha") or r.get("id"),
                            "author": v.get("by_ag"), "at": r.get("at_iso") or v.get("at")})
    for i, c in enumerate(cur.get("change_history") or []):
        if isinstance(c, dict) and c.get("action") == "status_change" and c.get("to") == "closed":
            pass
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", required=True)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    try:
        cur, n = fold(a.id)
    except OSError as e:
        print(json.dumps({"ok": False, "code": "E_REGISTRY", "message": str(e)}, ensure_ascii=False))
        return 2
    if not cur:
        print(json.dumps({"ok": False, "code": "E_NO_CARD", "id": a.id}, ensure_ascii=False))
        return 2
    ev = collect(cur)
    # 「替人做选择」的反面：把**互不相同**的所指数量报出来，读者不用自己数
    distinct = len({(e.get("for"), str(e.get("ref"))) for e in ev})
    payload = {"id": a.id, "rows": n, "status": cur.get("status"),
               "verified_by_ag": cur.get("verified_by_ag"),
               "evidence_ref_field": cur.get("evidence_ref"),
               "evidence": ev, "n": len(ev), "distinct_refs": distinct,

               "note": ("evidence_ref 字段恒 None 是**故意**的（影子字段已撤）："
                        "要判有没有证据，读本工具或直接读 evidence[]/cases_checked[]")}
    _groups, _order = {}, []
    for e in ev:
        _k = (e.get("for"), str(e.get("ref")))
        _groups.setdefault(_k, []).append(e)
        if len(_groups[_k]) == 1:
            _order.append(_k)
    payload["dup_groups"] = [{"for": k[0], "ref": k[1], "count": len(_groups[k]),
                              "origins": [x["origin"] for x in _groups[k]]}
                             for k in _order if len(_groups[k]) > 1]
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("%s｜行 %d｜status=%s｜vba=%s" % (a.id, n, cur.get("status"), cur.get("verified_by_ag")))
        print("证据 %d 条，互不相同的所指 %d 个：" % (len(ev), distinct))
        # ★ 陈方弦 2026-11-29T00:57（实测 0632/0634）：摘要报"互不相同的所指 2 个"是对的，
        #   但明细把三条 case 印成三行并列 ⇒ **读者数的是行数，不是所指数**，
        #   于是"三条互不相同的证据"与"三条同指一处"在同一块输出上长得一样。
        #   他给的判据：`distinct == len(refs)` 才算互不相同；若摘要给数而明细给行，
        #   摘要那个数必须写在明细每一行旁边。
        #   最小改法（他的原话）：同指的折叠成一行 `[0..2] 同指 X（dup 3/3）` —— **一行比三行更难数错**。
        for _k in _order:
            _items = _groups[_k]
            _first = _items[0]
            _dup = len(_items)
            _tail = ("by " + str(_first.get("author"))) if _first.get("author") else ""
            if _dup == 1:
                print("  - %-22s for=%-6s %s %s %s" % (_first["origin"], _first["for"],
                      (_first.get("kind") or ""), str(_first.get("ref"))[:24], _tail))
            else:
                _span = ("%s..%s" % (_items[0]["origin"].split("[")[0] + "[%s]" % _items[0]["origin"].split("[")[1].rstrip("]"),
                                     _items[-1]["origin"].split("[")[1].rstrip("]")))
                print("  - %-22s for=%-6s %s %s %s  ⚠ 同指一处 dup %d/%d（不是 %d 条独立证据）"
                      % (_span, _first["for"], (_first.get("kind") or ""), str(_first.get("ref"))[:24],
                         _tail, _dup, _dup, _dup))
        if not ev:
            print("  （无）—— ★ 无证据不是绿，是『没有』")
    return 0 if ev else 1


if __name__ == "__main__":
    sys.exit(main())
