#!/usr/bin/env python3
"""总裁工作台 · 确定性检查引擎（判定链内零 LLM）
输入: 页面文本文件（browser innerText dump）｜或 8300 API JSON（F1，TSK-GRV-0383）
输出: JSON（含证据 hash、逐卡六段 present+quote、规则判定）
原则: 抽取=正则/字段；判定=规则；LLM 不参与判定。

v1:  engine.py <text文件>                    # 文本取词面（0343 起行首卡号分卡）
v2:  engine.py --api <url>                   # 8300 API JSON 取词面（GET 只读）
     engine.py --api-file <path>             # 同一 JSON 面的离线快照（证据可复跑）
F1（TSK-GRV-0383，2026-12-03）：取词面从 innerText 改为 8300 GET /api/president-todo
的 president_items 结构化字段（title+note+background+options(label+detail)+impact+recommendation
拼 body 查六段）。判据与 v1 同一 SEC 六段、同一 present/quote 语义；quote_ok 校验不变。
"""
import hashlib, json, re, sys, datetime, os, urllib.request

SEC = ["【问题】","【背景】","【描述】","【根因】","【措施】","【决策建议】"]
# 0343 修复：只把「行首的卡号」当分卡点。
# 原文 CARD_RE 会命中正文里引用的卡号（如证据段提到别的 TSK-…），把一张卡切碎 ⇒ engine 误判缺段。
CARD_RE = re.compile(r"(?m)^\s*(?:[^\n]{0,40}?[·\t]\s*)?(TSK-(?:DEC|DEL|GRV|DEV)-\d+|MTG-[\w-]+)")

def capture_meta(path):
    raw = open(path, "rb").read()
    return {"source": path, "sha256": hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw),
            "captured_at": datetime.datetime.fromtimestamp(
                __import__("os").path.getmtime(path)).isoformat(timespec="seconds")}

def split_cards(text):
    """按卡号切段：每段到下一张卡之前"""
    marks = [(m.start(), m.group(1)) for m in CARD_RE.finditer(text)]
    out = []
    for i, (pos, cid) in enumerate(marks):
        end = marks[i+1][0] if i+1 < len(marks) else len(text)
        out.append((cid, text[pos:end]))
    dedup = {}
    for cid, seg in out:                      # 同卡多次出现取最长段
        if cid not in dedup or len(seg) > len(dedup[cid]): dedup[cid] = seg
    return list(dedup.items())

def extract(seg):
    """六段抽取：present + 原文引文（引文必须是原文子串，供校验器验证）"""
    res = {}
    for s in SEC:
        i = seg.find(s)
        if i < 0:
            res[s] = {"present": False, "quote": None}
        else:
            res[s] = {"present": True, "quote": seg[i:i+60].strip()}
    return res

def verdict(card):
    secs = card["sections"]
    got = sum(1 for v in secs.values() if v["present"])
    return {"sections_hit": got, "complete": got == len(SEC),
            "missing": [k for k, v in secs.items() if not v["present"]]}


# ---------- F1 · 8300 API JSON 取词面（TSK-GRV-0383） ----------

def item_body(it):
    """F1 取词口径：title+note+background+options(label+detail)+impact+recommendation 拼 body。
    与总裁工作台 /api/president-todo 的 president_items 字段对齐（现场快照验证过 232 卡基线）。"""
    parts = [str(it.get("title") or ""), str(it.get("note") or ""),
             str(it.get("background") or ""), str(it.get("impact") or ""),
             str(it.get("recommendation") or "")]
    for o in (it.get("options") or []):
        if isinstance(o, dict):
            parts.append(str(o.get("label") or "") + " " + str(o.get("detail") or ""))
        else:
            parts.append(str(o))
    return "\n".join(parts)


def cards_from_items(items):
    cards = []
    for it in items:
        body = item_body(it)
        secs = {}
        for s in SEC:
            i = body.find(s)
            secs[s] = {"present": i >= 0, "quote": body[i:i+60].strip() if i >= 0 else None}
        c = {"id": str(it.get("id") or ""), "sections": secs}
        c.update(verdict(c))
        c["quote_ok"] = all((v["quote"] is None) or (v["quote"] in body) for v in secs.values())
        cards.append(c)
    return cards


def summarize_json_cards(cards):
    complete = sum(1 for c in cards if c["complete"])
    missing_by_section = {}
    for s in SEC:
        missing_by_section[s] = sum(1 for c in cards if not c["sections"][s]["present"])
    return {"cards": len(cards),
            "complete": complete,
            "complete_ratio": f"{complete}/{len(cards)}",
            "incomplete_ids": [c["id"] for c in cards if not c["complete"]],
            "missing_by_section": missing_by_section,
            "all_quotes_verified": all(c["quote_ok"] for c in cards)}


def run_api_mode(source, label):
    raw_text = source
    data = json.loads(raw_text)
    items = data.get("president_items")
    if not isinstance(items, list):
        print(json.dumps({"engine": "deskcheck/v1-json", "error": "president_items 缺失或不是数组",
                          "source": label}, ensure_ascii=False))
        return 2
    cards = cards_from_items(items)
    out = {
        "engine": "deskcheck/v1", "mode": "api-json", "llm_in_verdict": False,
        "evidence": {"source": label,
                     "sha256": hashlib.sha256(raw_text.encode("utf-8")).hexdigest(),
                     "bytes": len(raw_text.encode("utf-8")),
                     "captured_at": datetime.datetime.now().isoformat(timespec="seconds"),
                     "fetch": "GET 只读" if label.startswith("http") else "本地快照（同 API 响应）"},
        "cards": cards,
        "summary": summarize_json_cards(cards),
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0


def fetch_api(url, timeout=30):
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8")


def main():
    args = sys.argv[1:]
    if not args:
        print("用法: engine.py <text文件> | --api <url> | --api-file <json快照> | --help", file=sys.stderr)
        return 2
    if args[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if args[0] == "--api":
        if len(args) < 2:
            print("缺 --api 的 url", file=sys.stderr)
            return 2
        try:
            raw = fetch_api(args[1])
        except Exception as e:
            print(json.dumps({"engine": "deskcheck/v1-json", "error": f"GET 失败: {e}",
                              "source": args[1]}, ensure_ascii=False), file=sys.stderr)
            return 2
        return run_api_mode(raw, args[1])
    if args[0] == "--api-file":
        if len(args) < 2:
            print("缺 --api-file 的路径", file=sys.stderr)
            return 2
        try:
            raw = open(args[1], encoding="utf-8").read()
        except OSError as e:
            print(json.dumps({"engine": "deskcheck/v1-json", "error": f"读快照失败: {e}"},
                             ensure_ascii=False), file=sys.stderr)
            return 2
        return run_api_mode(raw, f"file:{args[1]}")

    # v1 文本模式（0343 行首卡号分卡，行为不变）
    path = args[0]
    text = open(path, encoding="utf-8", errors="ignore").read()
    cards = []
    for cid, seg in split_cards(text):
        secs = extract(seg)
        c = {"id": cid, "sections": secs}
        c.update(verdict(c))
        # 引文校验：必须是本段原文子串
        c["quote_ok"] = all((v["quote"] is None) or (v["quote"] in seg) for v in secs.values())
        cards.append(c)
    complete = sum(1 for c in cards if c["complete"])
    out = {
        "engine": "deskcheck/v1", "mode": "text", "llm_in_verdict": False,
        "evidence": capture_meta(path),
        "cards": cards,
        "summary": {"cards": len(cards), "complete": complete,
                    "complete_ratio": f"{complete}/{len(cards)}",
                    "all_quotes_verified": all(c["quote_ok"] for c in cards)},
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 0

if __name__ == "__main__":
    sys.exit(main())
