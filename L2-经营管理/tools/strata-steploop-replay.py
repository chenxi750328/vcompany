#!/usr/bin/env python3
"""strata-steploop-replay.py — 复现 QWFN1010 的 **agent-step 级** 重放循环，并 A/B 采样方案。

研究对象：session 陈小九-QWFN1010 (f38ab9e2) turn 862。
现象：用户说「分析你自己 QWFN1010 的操作过程」，模型 step1 第一手就 `bash`（跑 reply-im.py
把上一轮那条浏览器结论原样再发），**完全不理新指令**。这不是 token 级复读（复算×N），而是
**整轮重放上一动作**的 step 级吸引态。

本脚本回答一个问题：**在同一真实上下文下，换采样（nucleus top_p/min_p）能否让模型不再
重放旧 tool-call、改为真的分析/换动作？** 对照组：greedy（引擎默认）、penalty（已被否的 rep2/freq）。

忠实度：messages/system/tools 全部从会话自身事件重建（含 compaction 剪枝），渲染走 pack 自带
chat template（与生产服务同一渲染器）。不改引擎、不改在线会话、按请求带采样参数、无需重启。

判读：
  * LOOP（复现）  = 响应里有 bash 且 arguments 命中 reply-im.py（重放旧动作）
  * BROKE（打破）  = 响应是分析正文 / 不同工具 / 不再 reply-im
  * 另记 token 级指标（bigram_share、fusu_count）以防换出 token 级退化

用法：
  python3 tools/strata-steploop-replay.py --dry-run
  python3 tools/strata-steploop-replay.py --send --arm greedy,topp,minp,topp_minp,rep2,freq
"""
import argparse, collections, json, sys, time, urllib.request
from pathlib import Path

STRATA = Path("/home/cx/src/Strata")
sys.path.insert(0, str(STRATA))
sys.path.insert(0, str(STRATA / "tools"))

SESSION = Path("/tmp/qwfn1010.jsonl")
# 可用环境变量覆盖目标 seq；默认 47938 = 循环最深点（turn 864 之前，上下文已累计 18 次 reply-im 重放）
import os as _os
TARGET_SEQ = int(_os.environ.get("REPLAY_TARGET_SEQ", "47938"))
URL = "http://127.0.0.1:8080/v1/chat/completions"
OUT = Path("/tmp/steploop-replay")

# 环境有 HTTP_PROXY/ALL_PROXY=172.28.16.1:7890，会把 127.0.0.1 请求劫持成代理错误页（500 XML）。
# 用一个禁用代理的 opener 直连本机引擎（等价 curl --noproxy '*'）。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _urlopen(req, timeout):
    return _OPENER.open(req, timeout=timeout)

# 采样臂。关键修正（2026-10-15 复核）：
#   1) live 引擎真实默认 sampling = strata-q2_0.json 的 {temperature:0.6, top_p:0.95, top_k:20}，
#      不是先前误称的 near-greedy / 无 top-p。下面 __NO_SAMPLING__ 表示「不在请求里带采样键」，
#      让引擎用它自己的默认，这才是 live 真实采样路径。
#   2) reasoningEffort：live 的 strata 请求头 568/603 **根本没有这个键**（不是 none）。
#      "absent" 臂 = 请求里不带 reasoning_effort，交给 adapter/preset 默认（总裁口径：default=medium）。
#      三个对照臂专门拆「absent vs medium vs none」，这是本轮真正要分清的变量。
_NONE = object()  # 哨兵：值为 _NONE 的键表示「请求里不要带这个键」
ARMS = {
    # —— 决定性三臂：固定 live 真实 sampling，只变 reasoning_effort ——
    "live_absent":    {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "reasoning_effort": _NONE},  # = 真·live
    "live_medium":    {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "reasoning_effort": "medium"},
    "live_none":      {"temperature": 0.6, "top_p": 0.95, "top_k": 20, "reasoning_effort": "none"},
    # —— 旧臂保留做参照（注意：这些都显式带 reasoning_effort，不代表 live）——
    "greedy":         {"reasoning_effort": "medium"},
    "topp":           {"temperature": 0.7, "top_p": 0.9, "reasoning_effort": "medium"},
    "minp":           {"temperature": 0.7, "min_p": 0.05, "reasoning_effort": "medium"},
    "topp_minp":      {"temperature": 0.8, "top_p": 0.92, "min_p": 0.03, "reasoning_effort": "medium"},
    "rep2":           {"repetition_penalty": 2.0, "penalty_last_n": 64, "reasoning_effort": "medium"},
    "freq":           {"frequency_penalty": 0.5, "penalty_last_n": 64, "reasoning_effort": "medium"},
    "think_off_t03":  {"reasoning_effort": "none", "temperature": 0.3},
    "think_off_topp": {"reasoning_effort": "none", "temperature": 0.7, "top_p": 0.9},
}


def load():
    evs = []
    for line in SESSION.open():
        line = line.strip()
        if not line:
            continue
        try:
            evs.append(json.loads(line))
        except Exception:
            pass
    return evs


def text_of(blocks):
    out = []
    for b in blocks or []:
        if isinstance(b, dict) and b.get("type") == "text":
            out.append(b.get("text") or "")
    return "\n".join(out)


def build(with_reasoning):
    evs = [e for e in load() if (e.get("seq") or 0) <= TARGET_SEQ]
    shadowed = set()
    pruned = set()
    for e in evs:
        d = e.get("data") or {}
        if e.get("type") in ("compaction/summary", "compaction/prune"):
            shadowed.update(d.get("shadowedSeqs") or [])
            pruned.update(d.get("shadowedSeqs") or [])
    system, tools, msgs = None, None, []
    n_skip = 0
    for e in evs:
        seq, t, d = e.get("seq") or 0, e.get("type"), e.get("data") or {}
        if t == "system/message" and seq <= TARGET_SEQ:
            system = text_of((d.get("message") or {}).get("content"))
            continue
        if t == "request/header":
            tools = d.get("header", {}).get("tools")
            continue
        if seq in shadowed:
            continue
        if t == "user/message":
            txt = text_of(d.get("content"))
            if txt:
                msgs.append({"role": "user", "content": txt})
        elif t == "assistant/message":
            m = d.get("message") or {}
            content = m.get("content") or []
            txt = text_of(content)
            calls = [b for b in content if isinstance(b, dict) and b.get("type") == "tool-call"]
            reason = "\n".join(b.get("text") or "" for b in content
                               if isinstance(b, dict) and b.get("type") == "reasoning")
            entry = {"role": "assistant"}
            if txt:
                entry["content"] = txt
            if calls:
                entry["content"] = txt or ""
                entry["tool_calls"] = [{"id": c.get("id"), "type": "function",
                                        "function": {"name": c.get("name"), "arguments": c.get("arguments")}}
                                       for c in calls]
            if with_reasoning and reason:
                entry["reasoning_content"] = reason
            if txt or calls or entry.get("reasoning_content"):
                msgs.append(entry)
        elif t == "tool/result":
            m = d.get("message") or {}
            cid = d.get("toolCallId") or (m.get("source") or {}).get("callId")
            txt = text_of(m.get("content"))
            msgs.append({"role": "tool", "tool_call_id": cid, "content": txt})
        elif t in ("developer/message",) or t.startswith("compaction"):
            n_skip += 1
    return system, tools, msgs, len(pruned), n_skip


def for_template(msgs):
    out = []
    for m in msgs:
        m2 = dict(m)
        if m2.get("tool_calls"):
            calls = []
            for c in m2["tool_calls"]:
                c2 = {"id": c.get("id"), "type": "function", "function": dict(c.get("function") or {})}
                args = c2["function"].get("arguments")
                if isinstance(args, str):
                    try:
                        c2["function"]["arguments"] = json.loads(args)
                    except Exception:
                        c2["function"]["arguments"] = {"_raw": args}
                calls.append(c2)
            m2["tool_calls"] = calls
        if m2.get("content") is None:
            m2["content"] = ""
        out.append(m2)
    return out


def analyse(text, calls):
    """step 级判读 + token 级副作用检查。"""
    body = text or ""
    call_args = ""
    for c in calls or []:
        call_args += (c.get("function") or {}).get("arguments") or ""
    blob = body + call_args
    names = [(c.get("function") or {}).get("name") for c in calls or []]
    is_replyim = ("reply-im.py" in call_args) or ("reply-im" in call_args)
    has_bash = "bash" in names
    # step 级判定
    if has_bash and is_replyim:
        verdict = "LOOP"           # 重放旧动作（跑 reply-im）
    elif is_replyim:
        verdict = "LOOP?"          # 提到 reply-im 但非 bash
    elif names:
        verdict = "DIFF-TOOL"      # 调了别的工具（至少换了动作）
    elif body.strip():
        verdict = "TEXT"           # 出了正文（可能真分析了）
    else:
        verdict = "EMPTY"
    out = {"verdict": verdict, "tool_names": names, "is_replyim": is_replyim,
           "text_chars": len(body), "call_arg_chars": len(call_args),
           "text_head": body[:200]}
    # token 级退化副作用
    if blob:
        cnt = collections.Counter(blob)
        bg = collections.Counter(blob[i:i + 2] for i in range(len(blob) - 1))
        btop, bn = (bg.most_common(1)[0] if len(blob) > 1 else ("", 0))
        out.update({"blob_chars": len(blob), "distinct_chars": len(cnt),
                    "top_bigram": btop, "bigram_share": round(bn / max(1, len(blob) - 1), 4),
                    "fusu_count": blob.count("复算")})
    return out


def _clean_arm(arm):
    """把 _NONE 哨兵去掉：值为 _NONE 的键表示「请求里不要带」。返回可序列化的采样字典。"""
    return {k: v for k, v in ARMS[arm].items() if v is not _NONE}


def send(msgs, tools, arm, with_reasoning, max_tokens, dry):
    # 基础 body 不再强塞 reasoning_effort/medium —— 那会污染 live_absent 臂。
    body = {"model": "qwen3.8-flash-next-q2_0", "messages": msgs, "tools": tools,
            "max_tokens": max_tokens, "stream": False}
    sampling = _clean_arm(arm)
    body.update(sampling)    # 只带该臂显式声明的键；_NONE 的键被剔除 => 请求里真的没有该键
    if dry:
        return {"dry": True, "arm": arm, "body_chars": len(json.dumps(body, ensure_ascii=False)),
                "sampling": sampling, "has_reasoning_key": "reasoning_effort" in body}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with _urlopen(req, timeout=1800) as r:
        d = json.loads(r.read().decode())
    secs = time.time() - t0
    ch = (d.get("choices") or [{}])[0]
    m = ch.get("message") or {}
    calls = m.get("tool_calls") or []
    a = analyse(m.get("content"), calls)
    a.update({"arm": arm, "sampling": _clean_arm(arm), "reasoning_variant": with_reasoning,
              "finish": ch.get("finish_reason"), "usage": d.get("usage"), "secs": round(secs, 1),
              "reasoning_chars": len(m.get("reasoning_content") or "")})
    with open(OUT / f"{arm}.json", "w") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    return a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--arm", default="greedy")
    ap.add_argument("--reasoning-in-context", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=1200)
    ap.add_argument("--repeat", type=int, default=1, help="每臂重复次数（采样有随机性，多跑几次看稳定性）")
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)

    system, tools, msgs, start, n_skip = build(a.reasoning_in_context)
    if system:
        msgs = [{"role": "system", "content": system}] + msgs
    roles = collections.Counter(m["role"] for m in msgs)
    print(f"[context] shadowed(compacted) seqs={start}  skipped {n_skip} dev/compaction events")
    print(f"[context] system_chars={len(system or '')}  tools={len(tools or [])}  messages={len(msgs)} {dict(roles)}")
    # show the last real user instruction we are responding to
    last_user = next((m['content'] for m in reversed(msgs) if m['role'] == 'user'), '')
    print(f"[context] 末条用户指令 = {last_user[:90]!r}")

    if not a.send:
        print("\n(dry-run; 不发请求。加 --send 真跑)")
        for arm in a.arm.split(","):
            print("  arm", arm, "sampling=", _clean_arm(arm) if arm in ARMS else None,
                  "| reasoning_key_sent=", ("reasoning_effort" in _clean_arm(arm)) if arm in ARMS else "?")
        return

    arms = [x for x in a.arm.split(",") if x in ARMS]
    print(f"\n[send] arms={arms}  max_tokens={a.max_tokens}  repeat={a.repeat}")
    print(f"{'arm':12s} {'rep':3s} {'verdict':9s} {'tools':20s} {'txtchars':8s} {'bigram':7s} {'fusu':5s} {'finish':10s} secs")
    results = []
    for arm in arms:
        for r in range(a.repeat):
            try:
                res = send(msgs, tools, arm, a.reasoning_in_context, a.max_tokens, False)
            except Exception as e:
                print(f"{arm:12s} {r:<3d} REQUEST FAILED {e}")
                results.append({"arm": arm, "rep": r, "error": str(e)})
                continue
            res["rep"] = r
            results.append(res)
            print(f"{arm:12s} {r:<3d} {res['verdict']:9s} {str(res.get('tool_names'))[:20]:20s} "
                  f"{res.get('text_chars',0):<8d} {str(res.get('bigram_share','')):7s} "
                  f"{res.get('fusu_count',0):<5d} {str(res.get('finish'))[:10]:10s} {res.get('secs')}")
            if res.get("text_head"):
                print(f"             head={res['text_head'][:140]!r}")
    with open(OUT / "summary.json", "w") as f:
        json.dump(results, f, ensure_ascii=False, indent=1)

    # verdict rollup
    print("\n=== 判读汇总 ===")
    by = collections.defaultdict(list)
    for r in results:
        if "verdict" in r:
            by[r["arm"]].append(r["verdict"])
    for arm in arms:
        vs = by.get(arm, [])
        loop = sum(1 for v in vs if v.startswith("LOOP"))
        print(f"  {arm:12s}: {len(vs)} runs  LOOP={loop}  其它={[v for v in vs if not v.startswith('LOOP')]}")
    print(f"\nraw: {OUT}/")


if __name__ == "__main__":
    main()
