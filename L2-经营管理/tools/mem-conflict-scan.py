#!/usr/bin/env python3
"""冲突扫描（不预先配对：整批喂给模型，让模型自己指认矛盾）

设计要点（总裁 2026-11-05：既然要大模型判，就别自己挑配对）：
  · 每批 N 条（默认 30），整批原样给模型，要求它输出"批内互相矛盾的条目下标对"
  · 不做任何相似度预筛；覆盖靠分批 + 第二轮乱序重分组（catch 跨批冲突）
  · 输出冲突对 → 权威级裁决 / 同级 → disputed + 上台
用法：
  python3 tools/mem-conflict-scan.py                # 扫 2 批，只看结果
  python3 tools/mem-conflict-scan.py --batches 8 --apply
"""
from __future__ import annotations

import json, random, re, urllib.request, time, datetime
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

API = "http://127.0.0.1:8766"
LLM = "http://127.0.0.1:8310/v1/chat/completions"
MODEL = "qwen3.8:27b-16k"
H = {"content-type": "application/json", "x-ag-id": "conflict-scan"}

SYS = ("你会收到一批记忆条目，编号 [0] [1] ...。找出其中互相矛盾的条目："
       "指同一个对象的同一个属性、但取值或结论不同（例：端口 3081 与 3082；岗位 PL 与 开发）。"
       '只输出 JSON：{"conflicts":[{"a":<下标>,"b":<下标>,"why":"一句话"}]}'
       '；没有矛盾就输出 {"conflicts":[]}。不要输出其他内容。')


def get(p):
    return json.loads(urllib.request.urlopen(urllib.request.Request(API + p, headers=H), timeout=120).read())


def post(p, b):
    req = urllib.request.Request(API + p, data=json.dumps(b).encode(), headers=H)
    return json.loads(urllib.request.urlopen(req, timeout=120).read())


def ask_batch(items):
    lines = "\n".join(f"[{i}] {re.sub(chr(10), ' ', str(x.get('memory')))[:180]}" for i, x in enumerate(items))
    body = {"model": MODEL, "temperature": 0, "max_tokens": 600,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": lines}]}
    req = urllib.request.Request(LLM, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    d = json.loads(urllib.request.urlopen(req, timeout=300).read())
    txt = d["choices"][0]["message"].get("content") or ""
    m = re.search(r"\{[\s\S]*\}", txt)
    if not m:
        return []
    try:
        return (json.loads(m.group(0)) or {}).get("conflicts", []) or []
    except Exception:
        return []


def resolve(a, b, why):
    rank = {"ruling": 4, "rule": 4, "policy": 3, "doc": 3, "session": 2, "auto": 2, "machine": 1}

    def auth(x):
        tags = [str(t).lower() for t in ((x.get("metadata") or {}).get("tags") or [])]
        return max([rank.get(t, 1) for t in tags] or [1])
    ai, bi = auth(a), auth(b)
    if ai != bi:
        win, lose = (a, b) if ai > bi else (b, a)
        return {"action": "supersede", "keep": win["id"], "drop": lose["id"], "rule": f"authority({max(ai,bi)}>{min(ai,bi)})"}
    return {"action": "disputed", "a": a["id"], "b": b["id"], "rule": "escalate"}


def main():
    ap = _UP()
    ap.add_argument("--batch-size", type=int, default=30)
    ap.add_argument("--batches", type=int, default=2)
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--seed", type=int, default=11)
    a = ap.parse_args()

    rows = []
    for uid in ("vcompany", "seat:chenxiaojiu", "chenxiaojiu"):
        try:
            rows += [x for x in (get(f"/list?user_id={uid}&limit=900&all_states=1").get("items") or [])
                     if (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected", "superseded")]
        except Exception:
            pass
    print(f"参与扫描 {len(rows)} 条；批大小 {a.batch_size}；本轮扫 {a.batches} 批")
    random.seed(a.seed)
    random.shuffle(rows)
    found = []
    t0 = time.time()
    for bi in range(a.batches):
        chunk = rows[bi * a.batch_size:(bi + 1) * a.batch_size]
        if len(chunk) < 3:
            break
        try:
            pairs = ask_batch(chunk)
        except Exception as e:
            print(f"  批{bi} LLM 失败: {str(e)[:60]}")
            continue
        print(f"  批{bi}（{len(chunk)} 条）→ 模型报告 {len(pairs)} 处矛盾")
        for p in pairs:
            try:
                ia, ib = int(p.get("a")), int(p.get("b"))
                if ia == ib or not (0 <= ia < len(chunk) and 0 <= ib < len(chunk)):
                    continue
            except Exception:
                continue
            xa, xb = chunk[ia], chunk[ib]
            r = resolve(xa, xb, p.get("why", ""))
            found.append({"a": xa["id"], "b": xb["id"], "why": p.get("why", ""), **r})
            print(f"    ⚠️ {str(xa.get('memory'))[:40]!r} ⨯ {str(xb.get('memory'))[:40]!r} → {r['action']}（{p.get('why','')[:40]}）")
            if a.apply:
                if r["action"] == "supersede":
                    post("/mem/update", {"id": r["drop"], "metadata": {
                        "state": "superseded", "superseded_by": r["keep"],
                        "supersede_reason": f"冲突裁决：{p.get('why','')[:60]}"}})
                else:
                    for x in (xa, xb):
                        post("/mem/update", {"id": x["id"], "metadata": {
                            "state": "disputed", "conflict_with": [xa["id"], xb["id"]]}})
    print(f"\n本轮耗时 {time.time()-t0:.0f}s｜发现冲突 {len(found)} 处｜{'已执行裁决' if a.apply else 'dry-run 未改数据'}")
    if found:
        with open("/home/cx/dptest/reports/mem-conflicts.jsonl", "a", encoding="utf-8") as f:
            for x in found:
                f.write(json.dumps({**x, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")},
                                   ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
