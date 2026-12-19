#!/usr/bin/env python3
"""全库一次性冲突扫描（131072 上下文，不分块、不预筛、一次看完）"""
from __future__ import annotations
import json, re, time, urllib.request, datetime, os, sys

API = "http://127.0.0.1:8766"
LLM = "http://127.0.0.1:8310/v1/chat/completions"
MODEL = "qwen3.8:27b"
H = {"content-type": "application/json", "x-ag-id": "fullscan"}
OUT = "/home/cx/dptest/reports/mem-conflict-fullscan.json"

SYS = ('下面是一批记忆条目，每条前面是编号 [i]。找出其中**互相矛盾**的条目：'
       '指同一个对象的同一个属性、但取值或结论不同（例：端口 3081 与 3082；岗位 PL 与 开发；'
       '某人已离职却又被当作在职负责人）。注意：只是措辞不同、信息互补的不算矛盾。'
       '只输出 JSON：{"conflicts":[{"a":<编号>,"b":<编号>,"why":"一句话说清矛盾点"}]}；'
       '没有矛盾输出 {"conflicts":[]}。不要输出任何解释性文字。')


def get(p):
    return json.loads(urllib.request.urlopen(urllib.request.Request(API + p, headers=H), timeout=120).read())


def main():
    import _cli
    _cli.parse_args(prog="tools/mem-fullscan-once.py",
                    description="全库一次性冲突扫描（131072 上下文，不分块、不预筛、一次看完）")
    rows = []
    for uid in ("vcompany", "seat:chenxiaojiu", "chenxiaojiu", "chenxiaojiu-dp",
                "chenzhenggong", "seat:chenzhenggong"):
        try:
            rows += [x for x in (get(f"/list?user_id={uid}&limit=900&all_states=1").get("items") or [])
                     if (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected", "superseded")]
        except Exception:
            pass
    seen, uniq = set(), []
    for x in rows:
        k = re.sub(r"\s+", "", str(x.get("memory")))[:80]
        if k in seen:
            continue
        seen.add(k)
        uniq.append(x)
    lines = "\n".join(f"[{i}] {re.sub(chr(10), ' ', str(x.get('memory')))[:200]}" for i, x in enumerate(uniq))
    chars = len(lines)
    print(f"条目 {len(uniq)}｜输入 {chars:,} 字（≈{chars*0.7/1000:.1f}k token）｜模型 {MODEL}")

    body = {"model": MODEL, "temperature": 0, "max_tokens": 6000,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": lines + "\n/no_think\n只输出 JSON。"}]}
    req = urllib.request.Request(LLM, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    t0 = time.time()
    d = json.loads(urllib.request.urlopen(req, timeout=1500).read())
    took = time.time() - t0
    m = d["choices"][0]["message"]
    txt = (m.get("content") or "") + "\n" + (m.get("reasoning_content") or "")
    print(f"耗时 {took:.0f}s｜finish={d['choices'][0].get('finish_reason')}｜usage={d.get('usage')}")

    mm = re.search(r'\{"conflicts"[\s\S]*\}\]?\s*\}', txt)
    cs = []
    if mm:
        try:
            cs = (json.loads(mm.group(0)) or {}).get("conflicts", [])
        except Exception:
            try:
                cs = (json.loads(mm.group(0) + "}") or {}).get("conflicts", [])
            except Exception:
                cs = []
    res = []
    for c in cs:
        try:
            ia, ib = int(c["a"]), int(c["b"])
            if not (0 <= ia < len(uniq) and 0 <= ib < len(uniq)):
                continue
        except Exception:
            continue
        res.append({"a": uniq[ia]["id"], "ta": str(uniq[ia].get("memory"))[:120],
                    "b": uniq[ib]["id"], "tb": str(uniq[ib].get("memory"))[:120],
                    "why": c.get("why", "")})
    print(f"报告冲突 {len(res)} 处")
    for r in res[:20]:
        print(f"  ⚠️ {r['ta'][:44]!r}\n     ⨯ {r['tb'][:44]!r}\n     → {r['why'][:60]}")
    json.dump({"at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "entries": len(uniq), "chars": chars, "took_sec": round(took),
               "usage": d.get("usage"), "conflicts": res},
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"已写入 {OUT}")


if __name__ == "__main__":
    main()
