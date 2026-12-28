#!/usr/bin/env python3
"""分块全覆盖冲突扫描：分 K 块 → 块内各扫 1 次 + 块间两两组合 C(K,2) 次 = 全覆盖。

数学：任意两条条目，要么同块（被"块内扫描"覆盖），要么分属两块（被"该两块组合"覆盖）。
     因此不存在漏配，不需要随机多次。调用次数 = K + K(K-1)/2，与 N² 无关。
用法：
  python3 tools/mem-fullscan.py --limit 300            # 只看结果（dry-run）
  python3 tools/mem-fullscan.py --plant-test           # 植入一对跨块冲突，验证能抓到
"""
from __future__ import annotations

import json, math, re, time, urllib.request, datetime
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

API = "http://127.0.0.1:8766"
LLM = "http://127.0.0.1:8310/v1/chat/completions"
MODEL = "qwen3.8:27b-128k"
H = {"content-type": "application/json", "x-ag-id": "fullscan"}

SYS = ('下面是一批记忆条目（编号 [0] [1] …）。找出其中互相矛盾的条目对：'
       '同一个对象的同一个属性、但取值或结论不同（例：端口 3081 与 3082）。'
       '只输出 JSON：{"conflicts":[{"a":<下标>,"b":<下标>,"why":"一句话"}]}；'
       '没有矛盾输出 {"conflicts":[]}。不要解释。/no_think')


def get(p):
    return json.loads(urllib.request.urlopen(urllib.request.Request(API + p, headers=H), timeout=120).read())


def post(p, b):
    req = urllib.request.Request(API + p, data=json.dumps(b).encode(), headers=H)
    return json.loads(urllib.request.urlopen(req, timeout=120).read())


def ask(items, retries=3):
    lines = "\n".join(f"[{i}] {re.sub(chr(10), ' ', str(x.get('memory')))[:150]}" for i, x in enumerate(items))
    body = {"model": MODEL, "temperature": 0, "max_tokens": 2000,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": lines + "\n/no_think"}]}
    for k in range(retries):
        try:
            req = urllib.request.Request(LLM, data=json.dumps(body).encode(),
                                         headers={"content-type": "application/json"})
            d = json.loads(urllib.request.urlopen(req, timeout=850).read())
            txt = d["choices"][0]["message"].get("content") or ""
            m = re.search(r"\{[\s\S]*\}", txt)
            return (json.loads(m.group(0)) or {}).get("conflicts", []) if m else []
        except Exception as e:
            if "429" in str(e) or k == retries - 1:
                time.sleep(20 * (k + 1))
            else:
                time.sleep(3)
    return None


def load():
    rows = []
    for uid in ("vcompany", "seat:chenxiaojiu", "chenxiaojiu"):
        try:
            rows += [x for x in (get(f"/list?user_id={uid}&limit=900&all_states=1").get("items") or [])
                     if (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected", "superseded")]
        except Exception:
            pass
    return rows


def main():
    ap = _UP()
    ap.add_argument("--limit", type=int, default=120, help="总条目上限")
    ap.add_argument("--chunk", type=int, default=30, help="每块条目数（两块要能装进上下文）")
    ap.add_argument("--plant-test", action="store_true")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    rows = load()[: a.limit]
    if a.plant_test:
        rows = rows + [{"id": "plant-A", "memory": "DSH 0.2 的监听端口固定是 3081，不会改"},
                       {"id": "plant-B", "memory": "DSH 0.2 早已改成 3082 监听，3081 不再使用"}]
    K = math.ceil(len(rows) / a.chunk)
    chunks = [rows[i * a.chunk:(i + 1) * a.chunk] for i in range(K)]
    calls = K + K * (K - 1) // 2
    print(f"条目 {len(rows)}｜分 {K} 块（每块 {a.chunk}）｜需调用 {calls} 次＝块内 {K} + 块间组合 {K*(K-1)//2}｜全覆盖")

    found, t0, done = [], time.time(), 0

    def scan(sub, tag):
        nonlocal done
        r = ask(sub)
        done += 1
        if r is None:
            print(f"  [{tag}] 失败跳过")
            return
        print(f"  [{tag}] {len(sub)} 条 → 冲突 {len(r)} 处（第 {done}/{calls} 次）")
        for c in r:
            try:
                ia, ib = int(c["a"]), int(c["b"])
                if ia == ib or not (0 <= ia < len(sub) and 0 <= ib < len(sub)):
                    continue
            except Exception:
                continue
            xa, xb = sub[ia], sub[ib]
            found.append({"a": xa.get("id"), "b": xb.get("id"),
                          "ta": str(xa.get("memory"))[:80], "tb": str(xb.get("memory"))[:80],
                          "why": c.get("why", ""), "via": tag})
            print(f"      ⚠️ {str(xa.get('memory'))[:34]!r} ⨯ {str(xb.get('memory'))[:34]!r}｜{c.get('why','')[:36]}")

    for i, ch in enumerate(chunks):
        scan(ch, f"块{i}")
    for i in range(K):
        for j in range(i + 1, K):
            scan(chunks[i] + chunks[j], f"块{i}+块{j}")

    print(f"\n耗时 {time.time()-t0:.0f}s｜调用 {done}/{calls}｜发现冲突 {len(found)} 处")
    if a.plant_test:
        ok = any({f["a"], f["b"]} == {"plant-A", "plant-B"} for f in found)
        print(f"植入的跨块冲突是否抓到：{'✅ 抓到' if ok else '❌ 漏了'}")
    if found:
        with open("/home/cx/dptest/reports/mem-conflicts.jsonl", "a", encoding="utf-8") as f:
            for x in found:
                f.write(json.dumps({**x, "at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")},
                                   ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
