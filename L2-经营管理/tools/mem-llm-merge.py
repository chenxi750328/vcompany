#!/usr/bin/env python3
"""语义级合并（C）：余弦在 [lo, hi) 的"像但不完全一样"的对，交给 27B 判是否同一事实。

频率控制（总裁要求）：
  --max-calls N     本轮最多调多少次 LLM（默认 40）
  --budget-sec S    本轮最多耗多少秒（默认 600）
  --lo/--hi         余弦区间，默认 0.86~0.95（≥0.95 已由规则门处理）
定时器按夜跑一次，不会频繁打扰模型。
"""
from __future__ import annotations
import argparse, itertools, json, re, time, urllib.request, os

API = "http://127.0.0.1:8766"
LLM = "http://127.0.0.1:8310/v1/chat/completions"
MODEL = "qwen3.8:27b-16k"
H = {"content-type": "application/json", "x-ag-id": "llm-merge"}
IDENT = re.compile(r"[A-Z]{2,}-[A-Z0-9]+-\d+|chen[a-z]{3,}|R-\d{3}|\b\d{3,}\b")


def get(path):
    return json.loads(urllib.request.urlopen(urllib.request.Request(API + path, headers=H), timeout=120).read())


def post(path, body):
    req = urllib.request.Request(API + path, data=json.dumps(body).encode(), headers=H)
    return json.loads(urllib.request.urlopen(req, timeout=120).read())


SYS = ("你是记忆一致性判定器。比较两条记忆，输出一行 JSON：{\"verdict\":\"SAME|CONFLICT|DIFF\"}。\n"
       "判定标准：\n"
       "- SAME：同一件事的不同措辞（同一主语+同一属性+同一取值，或一方被另一方包含且不矛盾）\n"
       "- CONFLICT：同一主语+同一属性但取值/结论互相矛盾（端口 3081 vs 3082、岗位 PL vs 开发）\n"
       "- DIFF：主语不同，或属性不同，或互补信息 → 可共存\n"
       "示例：\n"
       'A: 陈正共是 PL，负责类脑项目 | B: 陈正共：岗位 PL，负责类脑项目 → {"verdict":"SAME"}\n'
       'A: 端口是 3081 | B: 端口是 3082 → {"verdict":"CONFLICT"}\n'
       'A: 陈正共负责类脑项目 | B: 陈正落负责 agent江湖项目 → {"verdict":"DIFF"}\n'
       "只输出 JSON，不要解释。")


def ask(a: str, b: str) -> str:
    body = {"model": MODEL, "temperature": 0, "max_tokens": 120,
            "messages": [{"role": "system", "content": SYS},
                         {"role": "user", "content": f"A：{a}\nB：{b}"}]}
    req = urllib.request.Request(LLM, data=json.dumps(body).encode(), headers={"content-type": "application/json"})
    d = json.loads(urllib.request.urlopen(req, timeout=200).read())
    content = (d["choices"][0]["message"].get("content") or "")
    m = re.search(r'\{"verdict"\s*:\s*"(SAME|CONFLICT|DIFF)"\}', content)
    if m:
        return m.group(1)
    m2 = re.search(r"(SAME|CONFLICT|DIFF)", content.upper())
    return m2.group(1) if m2 else "UNKNOWN"


def stage_conflict(a_id: str, b_id: str, ta: str, tb: str) -> None:
    """同级冲突无法自动裁决 → 上台请总裁裁。§10.4：判 returncode；20/2 落 stage-failures+重试1次。"""
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import stage_client
    note = f"记忆冲突待裁：{a_id[:8]} vs {b_id[:8]}｜A：{ta[:80]}｜B：{tb[:80]}"
    args = ["--category", "GATE_SIGNOFF_GAP", "--doc", "rules/RULES.md",
            "--note", note[:200], "--by", "chenxiaojiu"]
    ok, rc, out = stage_client.call_stage(args, caller="mem-llm-merge.stage_conflict", timeout=35)
    if not ok:
        print(f"[mem-llm-merge] stage 上台失败 rc={rc}（已落 reports/stage-failures.jsonl）：{out[:200]}",
              file=sys.stderr)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-calls", type=int, default=40)
    ap.add_argument("--budget-sec", type=int, default=600)
    ap.add_argument("--lo", type=float, default=0.86)
    ap.add_argument("--hi", type=float, default=0.95)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()

    from fastembed import TextEmbedding
    import numpy as np
    model = TextEmbedding(model_name="BAAI/bge-small-zh-v1.5")
    rows = []
    for uid in ("vcompany", "seat:chenxiaojiu"):
        try:
            rows += [x for x in (get(f"/list?user_id={uid}&limit=900&all_states=1").get("items") or [])
                     if (x.get("metadata") or {}).get("state") not in ("tombstone", "rejected")]
        except Exception as e:
            print(f"[mem-llm-merge] 拉取 user_id={uid} 记忆失败，跳过：{str(e)[:80]}")
    texts = [(x, re.sub(r"\s+", " ", str(x.get("memory"))).strip()) for x in rows]
    texts = [(x, t) for x, t in texts if len(t) >= 12]
    vecs = {}
    for x, t in texts:
        v = np.asarray(list(model.embed([t]))[0], dtype=np.float32)
        vecs[x["id"]] = v / (np.linalg.norm(v) + 1e-9)

    pairs = []
    for (x1, t1), (x2, t2) in itertools.combinations(texts, 2):
        if frozenset(IDENT.findall(t1)) != frozenset(IDENT.findall(t2)):
            continue
        c = float(np.dot(vecs[x1["id"]], vecs[x2["id"]]))
        if a.lo <= c < a.hi:
            pairs.append((c, x1, t1, x2, t2))
    pairs.sort(key=lambda p: -p[0])
    print(f"候选对 {len(pairs)} 个（余弦 {a.lo}~{a.hi}）；本轮上限 {a.max_calls} 次调用 / {a.budget_sec}s")

    t0 = time.time()
    calls = 0
    same = []
    conflicts = []
    for c, x1, t1, x2, t2 in pairs:
        if calls >= a.max_calls or time.time() - t0 > a.budget_sec:
            print("[预算用尽，停止]")
            break
        try:
            verdict = ask(t1[:600], t2[:600])
        except Exception as e:
            print(f"  LLM 失败: {str(e)[:60]}")
            break
        calls += 1
        older, newer = sorted([x1, x2], key=lambda x: str(x.get("created_at") or ""))
        if verdict.startswith("SAME"):
            same.append((newer["id"], older["id"], t1[:60]))
            print(f"  SAME     cos={c:.3f} → 合并 {newer['id'][:8]} → {older['id'][:8]}")
            if a.apply:
                post("/tombstone", {"id": newer["id"], "reason": f"语义重复于 {older['id']}（LLM）"})
        elif verdict.startswith("CONFLICT"):
            # 冲突：先看权威级（标签），再看时间；同级且无法判定 → disputed + 上台
            rank = {"ruling": 4, "rule": 4, "policy": 3, "doc": 3, "session": 2, "auto": 2, "machine": 1}

            def auth(x):
                tags = [str(t).lower() for t in ((x.get("metadata") or {}).get("tags") or [])]
                return max([rank.get(t, 1) for t in tags] or [1])
            ai, bi = auth(older), auth(newer)
            if ai != bi:
                win, lose = (older, newer) if ai > bi else (newer, older)
                print(f"  CONFLICT cos={c:.3f} → 按权威级保留 {win['id'][:8]}（{max(ai,bi)} > {min(ai,bi)}）")
                conflicts.append({"older": older["id"], "newer": newer["id"], "resolved": win["id"],
                                  "rule": "authority", "text": t1[:60]})
                if a.apply:
                    post("/mem/update", {"id": lose["id"], "metadata": {
                        "state": "superseded", "superseded_by": win["id"],
                        "supersede_reason": "冲突：权威级较低（LLM 判定）"}})
            else:
                print(f"  CONFLICT cos={c:.3f} → 同级无法裁决，标记 disputed 并上台")
                conflicts.append({"older": older["id"], "newer": newer["id"], "resolved": None,
                                  "rule": "escalate", "text": t1[:60]})
                if a.apply:
                    for x in (older, newer):
                        post("/mem/update", {"id": x["id"], "metadata": {
                            "state": "disputed", "conflict_with": [older["id"], newer["id"]]}})
                    stage_conflict(older["id"], newer["id"], t1, t2)
        else:
            print(f"  DIFF     cos={c:.3f}")
    print(f"\n调用 {calls} 次｜重复 {len(same)} 对｜冲突 {len(conflicts)} 对"
          f"（可裁 {sum(1 for c in conflicts if c['resolved'])} / 待裁 {sum(1 for c in conflicts if not c['resolved'])}）"
          f"｜{'已执行' if a.apply else 'dry-run 未改数据'}")
    if conflicts:
        with open("/home/cx/dptest/reports/mem-conflicts.jsonl", "a", encoding="utf-8") as f:
            for c in conflicts:
                f.write(json.dumps(c, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
