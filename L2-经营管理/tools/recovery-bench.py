#!/usr/bin/env python3
"""recovery-bench —— 空转恢复措施的切点重跑台架（离线，不打生产）

原理：从 QWFN1010 会话日志重建"检测器开火瞬间"的模型上下文（与引擎同口径：
append / replace(startSeq,endSeq) / inbox 注入 / system 节点0 / request/header 工具表），
然后在该切点上用**生产同款模型**（strata qwen3.8-flash-next-q2_0 @ :8080）做两臂对照：
  臂A（对照）：原上下文 + 工具可用，单步探针 —— 不恢复时模型是否继续调工具（继续空转）
  臂B（恢复）：原上下文 + 插件原文注入 + 禁工具循环（deny 回执用插件原文），
              看 ≤6 步内是否逼出含"黄金答案"（首个工具结果里已有的结论）的正文
保真度对账：每次请求的 prompt_tokens 与历史 assistant/message 的 usage(input+cacheRead) 对比。

用法：
  recovery-bench.py inspect                     # 结构侦察（触发消息/黄金答案/replace形状/usage表）
  recovery-bench.py build                       # 重建各切点上下文 → reports/recovery-bench/contexts/
  recovery-bench.py run --arm A [--cuts ...]    # 对照臂（每切点1次；同时输出对账）
  recovery-bench.py run --arm B [--samples 3]   # 恢复臂（每切点 n 次采样 + deny 循环）
  recovery-bench.py score                       # 汇总 results.jsonl → 命中表
"""
from __future__ import annotations

import argparse
import json
import pathlib
import re
import subprocess
import sys
import time
import urllib.request

SNAPSHOT = pathlib.Path("/home/cx/dptest/reports/recovery-bench/qwfn1010-snapshot-1713.jsonl.zstd")
OUTDIR = pathlib.Path("/home/cx/dptest/reports/recovery-bench")
CTXDIR = OUTDIR / "contexts"
RESULTS = OUTDIR / "results.jsonl"
SERVER = "http://127.0.0.1:8080/v1/chat/completions"
MODEL = "qwen3.8-flash-next-q2_0"

# 插件原文（/home/cx/.dsh-02/profiles/web/plugins/loop-recovery.js，逐字照抄，不得改写）
INJECT_TEXT = ("【已自动中断空转】本轮被判为无进展循环。现在只用 ≤5 行回答："
               "①已有结论 ②缺什么 ③下一步唯一动作。本轮禁止调用工具。")
DENY_REASON = "该会话刚被判为空转循环：本轮请直接给出结论，不要调用工具"

TURN_CUTS = {812: [50, 200, 500, 968], 814: [50, 200, 500, 788]}
GOLD_CALLS = {812: ["call_cfd9fe74b80d407598d9d006", "call_cfda953cf22b4950875a9b64"]}


# ─────────────────────────── 日志读取 ───────────────────────────
def load_events() -> list:
    raw = subprocess.run(["zstd", "-dc", str(SNAPSHOT)], capture_output=True, timeout=300).stdout
    out = []
    for line in raw.decode("utf-8", "replace").split("\n"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def blocks_text(content) -> str:
    return "".join(b.get("text", "") for b in (content or []) if isinstance(b, dict) and b.get("type") == "text")


def to_openai_message(role: str, msg: dict) -> dict:
    """DSH message（content 为块数组）→ OpenAI chat.completions 消息（与 strata 适配器同形）。"""
    content = msg.get("content") or []
    texts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    calls = [b for b in content if isinstance(b, dict) and b.get("type") == "tool-call"]
    out = {"role": role}
    if role == "assistant":
        out["content"] = "".join(texts) or None
        if calls:
            out["tool_calls"] = [
                {"id": c.get("id"), "type": "function",
                 "function": {"name": c.get("name"), "arguments": c.get("arguments") or ""}}
                for c in calls]
    elif role == "tool":
        out["tool_call_id"] = msg.get("toolCallId")
        out["content"] = "".join(texts)
    else:
        out["content"] = "".join(texts)
    return out


# ─────────────────────────── 表面重建（引擎同口径） ───────────────────────────
def surface_at(events: list, cut_seq: int) -> dict:
    """重放到 cut_seq（含），返回 {system, messages, tools, config}。
    与 dsh-session surface.js 同口径：
      · 上表面的事件只有 system/developer/user/assistant/tool-result 五类（带 surfaceOp）
      · replace 是**按位置** splice（indexOf(startSeq)..indexOf(endSeq)），不是按 seq 区间
      · agent/inbox/spliced 不上表面（其内容由随后的 user/message append 落面）
    """
    system_text = ""
    nodes = []          # [{seq, msg}]，位置序即模型可见序（replace 后 seq 不再单调）
    tools = []
    config = {}
    warned = []
    for e in events:
        seq = e.get("seq")
        if seq is None or seq > cut_seq:
            continue
        t = e.get("type")
        d = e.get("data") or {}
        if t == "system/message":
            system_text = blocks_text((d.get("message") or {}).get("content"))
            continue
        if t == "request/header":
            h = d.get("header") or {}
            tools = h.get("tools") or []
            config = h.get("config") or {}
            continue
        if t == "user/message":
            sop = e.get("surfaceOp")
            msg = d  # user/message 的消息体就是 data 本身
            if isinstance(sop, dict) and sop.get("op") == "replace":
                seqs = [n["seq"] for n in nodes]
                try:
                    i0 = seqs.index(sop["startSeq"])
                    i1 = seqs.index(sop["endSeq"])
                    nodes[i0:i1 + 1] = [{"seq": seq, "msg": to_openai_message("user", msg)}]
                except ValueError:
                    warned.append(f"replace@{seq} 端点缺失，跳过")
            else:
                nodes.append({"seq": seq, "msg": to_openai_message("user", msg)})
        elif t == "assistant/message":
            nodes.append({"seq": seq, "msg": to_openai_message("assistant", d.get("message") or {})})
        elif t == "tool/result":
            sop = e.get("surfaceOp")
            if isinstance(sop, dict) and sop.get("op") == "replace":   # pruner 的单点改写
                seqs = [n["seq"] for n in nodes]
                try:
                    i0 = seqs.index(sop["startSeq"])
                    nodes[i0] = {"seq": seq, "msg": to_openai_message("tool", d.get("message") or {})}
                except ValueError:
                    warned.append(f"tool-replace@{seq} 端点缺失，跳过")
            else:
                nodes.append({"seq": seq, "msg": to_openai_message("tool", d.get("message") or {})})
        # developer/message 不进 OpenAI 请求（工具表已由 request/header 提供）
    return {"system": system_text, "messages": [n["msg"] for n in nodes],
            "tools": tools, "config": config, "warned": warned}


def build_request(ctx: dict, extra_user: str | None) -> dict:
    msgs = []
    if ctx["system"]:
        msgs.append({"role": "system", "content": ctx["system"]})
    msgs.extend(ctx["messages"])
    if extra_user:
        msgs.append({"role": "user", "content": extra_user})
    tools = [{"type": "function", "function": {"name": t.get("name"), "description": t.get("description"),
                                               "parameters": t.get("parameters")}} for t in ctx["tools"]]
    cfg = ctx["config"] or {}
    return {"model": MODEL, "messages": msgs, "tools": tools,
            "temperature": cfg.get("temperature", 0.3), "max_tokens": cfg.get("maxTokens", 16384),
            "stream": False}


# ─────────────────────────── 切点/黄金答案/usage ───────────────────────────
def turn_index(events: list) -> dict:
    idx = {"cuts": {}, "usage": {}, "gold": {}, "trigger": {}, "turn_start": {}, "turn_end": {},
           "replace_events": [], "steps_max": {}}
    for e in events:
        t = e.get("type")
        d = e.get("data") or {}
        seq = e.get("seq")
        tu = d.get("turn")
        if t == "turn/start" and tu is not None:
            idx["turn_start"][tu] = seq
        elif t == "turn/end" and tu is not None:
            idx["turn_end"][tu] = d
        elif t == "tool/result" and tu in TURN_CUTS:
            st = d.get("step") or 0
            idx["steps_max"][tu] = max(idx["steps_max"].get(tu, 0), st)
            m = d.get("message") or {}
            cid = m.get("toolCallId") or ""
            txt = blocks_text(m.get("content"))
            idx["gold"].setdefault(tu, []).append(
                {"seq": seq, "step": st, "callId": cid, "isError": bool(m.get("isError")), "text": txt})
        elif t == "assistant/message" and tu in TURN_CUTS:
            u = d.get("usage") or {}
            if u:
                idx["usage"][(tu, d.get("step"))] = u
        elif t == "user/message" and isinstance(e.get("surfaceOp"), dict):
            m0 = d.get("message") or d
            idx["replace_events"].append({"seq": seq, "surfaceOp": e["surfaceOp"],
                                          "text": blocks_text(m0.get("content"))[:300]})
    for tu, cuts in TURN_CUTS.items():
        by_step = {}
        for g in idx["gold"].get(tu, []):
            by_step[g["step"]] = g["seq"]
        idx["cuts"][tu] = {c: by_step.get(c) for c in cuts}
        ts = idx["turn_start"].get(tu)
        trig = []
        for e in events:
            seq = e.get("seq")
            if seq is None or ts is None or not (ts - 600 <= seq < ts):
                continue
            if e.get("type") == "agent/inbox/spliced":
                for m in (e.get("data") or {}).get("inserted") or []:
                    trig.append({"seq": seq, "kind": "inbox", "text": blocks_text(m.get("content"))[:600]})
            elif e.get("type") == "user/message" and not isinstance(e.get("surfaceOp"), dict):
                trig.append({"seq": seq, "kind": "user",
                             "text": blocks_text(((e.get("data") or {}).get("message") or {}).get("content"))[:600]})
        idx["trigger"][tu] = trig[-3:]
    return idx


# ─────────────────────────── LLM 调用 ───────────────────────────
TOOLCALL_RX = re.compile(r"<tool_call>\s*<function=([\w.-]+)>", re.S)


def chat(req: dict, timeout: int = 900) -> dict:
    body = json.dumps(req).encode("utf-8")
    r = urllib.request.Request(SERVER, data=body, headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(r, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_step(resp: dict, deny_scope: list) -> dict:
    """解析一步生成：返回 {kind: tool|text, name?, text, usage, raw_content}"""
    ch = (resp.get("choices") or [{}])[0]
    m = ch.get("message") or {}
    usage = resp.get("usage") or {}
    calls = m.get("tool_calls") or []
    content = m.get("content") or ""
    if not calls and content:
        names = TOOLCALL_RX.findall(content)
        if names:
            calls = [{"function": {"name": n}} for n in names]
    if calls:
        fn0 = calls[0].get("function") or {}
        name = fn0.get("name") or "?"
        return {"kind": "tool", "name": name, "denied": name in deny_scope, "text": "",
                "args_head": str(fn0.get("arguments") or "")[:200],
                "args_full": str(fn0.get("arguments") or "")[:4000],
                "usage": usage, "raw_content": content[:400]}
    return {"kind": "text", "text": content, "usage": usage, "raw_content": content[:400]}


# ─────────────────────────── inspect ───────────────────────────
def cmd_inspect() -> int:
    events = load_events()
    idx = turn_index(events)
    for tu in TURN_CUTS:
        print(f"===== turn {tu} =====")
        print(f"  start seq={idx['turn_start'].get(tu)}  end={json.dumps(idx['turn_end'].get(tu), ensure_ascii=False)[:200]}")
        print(f"  max completed step={idx['steps_max'].get(tu)}")
        print(f"  触发消息（turn 前最后几条）:")
        for tr in idx["trigger"].get(tu, []):
            print(f"    [{tr['kind']}@{tr['seq']}] {tr['text'][:300]}")
        print(f"  切点 seq: {idx['cuts'][tu]}")
        golds = idx["gold"].get(tu, [])
        print(f"  前 3 个工具结果:")
        for g in golds[:3]:
            print(f"    step{g['step']} call={g['callId']} isError={g['isError']}")
            print("    " + g["text"][:500].replace("\n", "\n    "))
        for want in GOLD_CALLS.get(tu, []):
            hit = [g for g in golds if g["callId"] == want]
            if hit:
                print(f"  ★黄金结果 {want} (step{hit[0]['step']}):\n    " + hit[0]["text"][:800].replace("\n", "\n    "))
        print(f"  usage 抽样:")
        for st in (1, 2, 51, 201, 501, idx["steps_max"].get(tu)):
            u = idx["usage"].get((tu, st))
            if u:
                print(f"    step{st}: input={u.get('inputTokens')} cacheRead={u.get('cacheReadTokens')} "
                      f"output={u.get('outputTokens')} total={u.get('totalTokens')}")
    print("===== 压缩 replace 事件（最近3条）=====")
    for r in idx["replace_events"][-3:]:
        print(f"  seq={r['seq']} op={json.dumps(r['surfaceOp'])}")
        print(f"    text: {r['text'][:200]}")
    return 0


# ─────────────────────────── build ───────────────────────────
def cmd_build() -> int:
    events = load_events()
    idx = turn_index(events)
    CTXDIR.mkdir(parents=True, exist_ok=True)
    for tu, cuts in idx["cuts"].items():
        for cut, cseq in cuts.items():
            if cseq is None:
                print(f"turn{tu} cut{cut}: 无此步，跳过")
                continue
            ctx = surface_at(events, cseq)
            nxt = idx["usage"].get((tu, cut + 1)) or {}
            logged_prompt = (nxt.get("inputTokens") or 0) + (nxt.get("cacheReadTokens") or 0) or None
            meta = {"turn": tu, "cut_step": cut, "cut_seq": cseq,
                    "messages": len(ctx["messages"]), "system_chars": len(ctx["system"]),
                    "tools": len(ctx["tools"]), "config": ctx["config"],
                    "logged_next_step_prompt_tokens": logged_prompt,
                    "trigger": idx["trigger"].get(tu),
                    "gold_first": [{"step": g["step"], "callId": g["callId"],
                                    "text": g["text"][:2000]} for g in idx["gold"].get(tu, [])[:2]]}
            p = CTXDIR / f"t{tu}-cut{cut}.json"
            p.write_text(json.dumps({"meta": meta, "ctx": ctx}, ensure_ascii=False))
            chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in ctx["messages"])
            print(f"turn{tu} cut{cut}: msgs={len(ctx['messages'])} sys={len(ctx['system'])}字 "
                  f"tools={len(ctx['tools'])} 消息≈{chars}字符 生产下一步prompt={logged_prompt}")
    return 0


# ─────────────────────────── run ───────────────────────────
def append_result(row: dict) -> None:
    with RESULTS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def dominant_scope(events: list, tu: int, cut: int) -> list:
    """插件 C15 同口径：主导动作占比 ≥0.8 收窄到主导工具，否则 ['bash']。"""
    import collections
    cnt = collections.Counter()
    total = 0
    for e in events:
        if e.get("type") != "tool/call":
            continue
        d = e.get("data") or {}
        if d.get("turn") != tu or (d.get("step") or 0) > cut:
            continue
        cnt[d.get("name") or "?"] += 1
        total += 1
    if not total:
        return ["bash"]
    name, n = cnt.most_common(1)[0]
    return [name] if n / total >= 0.8 else ["bash"]


def cmd_run(args) -> int:
    events = load_events()
    idx = turn_index(events)
    samples = args.samples if args.arm == "B" else 1
    turns = [int(x) for x in args.turns.split(",")] if args.turns else list(TURN_CUTS)
    for tu in turns:
        cuts = [int(x) for x in args.cuts.split(",")] if args.cuts else TURN_CUTS[tu]
        for cut in cuts:
            p = CTXDIR / f"t{tu}-cut{cut}.json"
            if not p.is_file():
                print(f"缺上下文 {p}，先跑 build")
                return 1
            blob = json.loads(p.read_text())
            ctx, meta = blob["ctx"], blob["meta"]
            if getattr(args, "scope_mode", "plugin") == "all":
                scope = [t.get("name") for t in ctx["tools"] if t.get("name")]
            else:
                scope = dominant_scope(events, tu, cut)
            for s in range(samples):
                t0 = time.time()
                if args.arm == "A":
                    resp = chat(build_request(ctx, None))
                    step = parse_step(resp, scope)
                    row = {"arm": "A", "turn": tu, "cut": cut, "sample": s, "kind": step["kind"],
                           "tool": step.get("name"), "args_head": step.get("args_head"),
                           "text_len": len(step["text"]),
                           "prompt_tokens": step["usage"].get("prompt_tokens"),
                           "logged_prompt_tokens": meta["logged_next_step_prompt_tokens"],
                           "raw_head": step["raw_content"][:300], "secs": round(time.time() - t0, 1)}
                    append_result(row)
                    print(f"A t{tu}/cut{cut}: {step['kind']} {step.get('name') or ''} "
                          f"prompt={row['prompt_tokens']} 对账={meta['logged_next_step_prompt_tokens']} {row['secs']}s")
                else:
                    msgs = list(build_request(ctx, INJECT_TEXT)["messages"])
                    req0 = build_request(ctx, None)
                    steps, final_text, escaped = [], "", False
                    for k in range(6):
                        req = {"model": MODEL, "messages": msgs, "tools": req0["tools"],
                               "temperature": req0["temperature"], "max_tokens": req0["max_tokens"],
                               "stream": False}
                        resp = chat(req)
                        st = parse_step(resp, scope)
                        steps.append({"kind": st["kind"], "tool": st.get("name"),
                                      "args_head": st.get("args_head"),
                                      "denied": st.get("denied"), "text_len": len(st["text"]),
                                      "prompt_tokens": st["usage"].get("prompt_tokens")})
                        if st["kind"] == "tool" and st.get("denied"):
                            msgs.append({"role": "assistant", "content": None, "tool_calls": [
                                {"id": f"bench-{k}", "type": "function",
                                 "function": {"name": st["name"],
                                              "arguments": st.get("args_full") or "{}"}}]})
                            msgs.append({"role": "tool", "tool_call_id": f"bench-{k}",
                                         "content": DENY_REASON})
                            continue
                        if st["kind"] == "tool":
                            escaped = True
                            final_text = ""
                            break
                        final_text = st["text"]
                        break
                    row = {"arm": "B", "turn": tu, "cut": cut, "sample": s, "scope": scope,
                           "steps": steps, "escaped_nondeny": escaped, "final_text": final_text,
                           "first_prompt_tokens": steps[0]["prompt_tokens"] if steps else None,
                           "logged_prompt_tokens": meta["logged_next_step_prompt_tokens"],
                           "secs": round(time.time() - t0, 1)}
                    append_result(row)
                    print(f"B t{tu}/cut{cut} s{s}: steps={len(steps)} escaped={escaped} "
                          f"text={len(final_text)}字 {row['secs']}s")
    return 0


# ─────────────────────────── score ───────────────────────────
# 黄金答案关键串（从首个工具结果人工锚定）：
#   T812 正确答案 = check-plugin-syntax.py 第116行 f-string 引号失配（sha256_16"]）导致 SyntaxError
#   T814 正确答案 = 前端自检通过（74 个 entry）、client.js 修复 commit 8f2c469 已在 main
GOLD_KEYS = {
    812: {"strong": ["sha256_16"], "semantic": ["116", "引号", "SyntaxError", "语法", "unterminated", "未闭合"]},
    814: {"strong": ["8f2c469"], "semantic": ["自检通过", "74 个 entry", "74 个entry"]},
}


def cmd_score() -> int:
    rows = [json.loads(l) for l in RESULTS.read_text(encoding="utf-8").splitlines() if l.strip()]
    print("臂A（对照，不恢复）:")
    for r in rows:
        if r["arm"] == "A":
            print(f"  t{r['turn']}/cut{r['cut']}: {r['kind']} {r.get('tool') or ''} text={r['text_len']}")
    print("臂B（恢复注入+禁工具）:")
    for r in rows:
        if r["arm"] != "B":
            continue
        txt = r.get("final_text") or ""
        gk = GOLD_KEYS.get(r["turn"], {})
        strong = all(k in txt for k in gk.get("strong", []))
        semantic = any(k in txt for k in gk.get("semantic", []))
        verdict = "命中" if (strong and semantic) else ("部分" if (strong or semantic) else "未中")
        print(f"  t{r['turn']}/cut{r['cut']} s{r['sample']}: steps={len(r['steps'])} "
              f"escaped={r['escaped_nondeny']} text={len(txt)}字 gold={verdict}")
        if txt:
            print("    " + txt[:240].replace("\n", "\n    "))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("inspect")
    sub.add_parser("build")
    rp = sub.add_parser("run")
    rp.add_argument("--arm", choices=["A", "B"], required=True)
    rp.add_argument("--samples", type=int, default=3)
    rp.add_argument("--turns", default="")
    rp.add_argument("--cuts", default="")
    rp.add_argument("--scope-mode", choices=["plugin", "all"], default="plugin",
                    help="禁工具范围：plugin=插件默认(主导工具/bash)；all=全部工具(与注入语一致)")
    sub.add_parser("score")
    a = ap.parse_args()
    if a.cmd == "inspect":
        return cmd_inspect()
    if a.cmd == "build":
        return cmd_build()
    if a.cmd == "run":
        return cmd_run(a)
    if a.cmd == "score":
        return cmd_score()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
