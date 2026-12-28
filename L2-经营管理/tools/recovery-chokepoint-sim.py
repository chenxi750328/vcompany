#!/usr/bin/env python3
"""掐点重跑台 —— 恢复措施有效性的离线验证工具（2026-10-14 总裁裁决「带着恢复一起上」后建）。

原理（总裁拍板的方法）：历史会话日志都在 → 在掐断点重建「被掐后的上下文状态」→
拿同款活模型在该状态下重跑 → 看「被迫说话轮」写不写得出一早就在工具结果里的答案。
对照组天然存在：历史本身（没掐 → 空转 N 次零正文）。

用法：
  # 1) 从日志切原料（掐点 = 指定轮第 N 次 tool/call 的 result 落盘后）
  zstd -dc <session.v4.jsonl.zstd> | python3 tools/recovery-chokepoint-sim.py extract \
      --turn 812 --after-calls 25 --out /tmp/t812-material.json

  # 2) 重跑（mode a = 协议层禁言；mode b = 线上同款执行层 deny）
  python3 tools/recovery-chokepoint-sim.py replay --material /tmp/t812-material.json --mode a --n 3
  python3 tools/recovery-chokepoint-sim.py replay --material /tmp/t812-material.json --mode b --n 3

  # 3) 评估关键词可换：--keywords 116,SyntaxError,引号

与线上同构的点：system prompt / compaction 包装（CHECKPOINT_PREAMBLE + <compacted-summary>）/
followup 文案 / deny 文案 / denyOnlyTools=['bash'] / 模型 / temperature=0.3 —— 全部取自
日志原件或 plugins/loop-recovery.js 源码。保真偏差：read 真执行读的是当前磁盘（文件可能已被后续轮改写）。
"""
import argparse, json, sys, time, urllib.request

PREAMBLE = ("This is an automatically generated checkpoint condensing an earlier span of the "
            "conversation to free up context. Treat the captured context as established background "
            "and build on it without restating it. Continue the task directly from the messages "
            "that follow, without acknowledging this checkpoint.")

FOLLOWUP = ("【已自动中断空转】本轮被判为无进展循环。现在只用 ≤5 行回答："
            "①已有结论 ②缺什么 ③下一步唯一动作。本轮禁止调用工具。")

DENY_TEXT = "该会话刚被判为空转循环：本轮请直接给出结论，不要调用工具"

DEFAULT_KEYWORDS = ["116", "unterminated", "SyntaxError", "sha256_16", "引号", "string literal", "语法错误"]


# ---------- extract ----------

def extract(stdin, turn, after_calls, out_path):
    material = {"turn": turn, "system": None, "summary": None, "events": [],
                "tools": None, "config": None, "choke": {}, "first_bash_results": []}
    system_msg = None          # ≤ turn 的最后一个 system/message
    comp = None                # < turn/start 的最后一个 compaction/summary
    req_header = None          # ≤ turn 的最后一个 request/header
    turn_start_seq = None
    events_all = []            # compaction 之后的事件（先全收，最后按掐点截）

    calls_seen = 0
    in_turn = False
    choked = False
    comp_seq = None

    for line in stdin:
        if choked:
            break
        try:
            ev = json.loads(line)
        except Exception:
            continue
        seq = ev.get("seq"); t = ev.get("type"); d = ev.get("data") or {}
        ev_turn = d.get("turn")

        if t == "system/message":
            system_msg = d.get("message")
        if t == "request/header":
            req_header = d.get("header")
        if t == "compaction/summary":
            comp = d; comp_seq = seq
        if t == "turn/start" and ev_turn == turn:
            in_turn = True
            turn_start_seq = seq
            # 锁定该轮之前的最后版本
            material["system"] = system_msg
            if comp is not None:
                material["summary"] = "\n".join(p.get("text", "") for p in (comp.get("summary") or [])
                                                if p.get("type") == "text")
            if req_header is not None:
                material["tools"] = req_header.get("tools")
                material["config"] = req_header.get("config")
            # 事件流起点 = 最后一次压缩之后
            events_all = [e for e in events_all if (e.get("seq") or 0) > (comp_seq or 0)]

        if t in ("user/message", "assistant/message", "tool/result"):
            events_all.append(ev)
            if in_turn and t == "tool/result" and ev_turn == turn:
                msg = d.get("message") or {}
                txt = "".join(b.get("text", "") for b in (msg.get("content") or []) if b.get("type") == "text")
                if len(material["first_bash_results"]) < 6:
                    material["first_bash_results"].append({"seq": seq, "len": len(txt), "head": txt[:400]})

        if in_turn and t == "tool/call" and ev_turn == turn:
            calls_seen += 1
        if in_turn and calls_seen >= after_calls and t == "tool/result" and ev_turn == turn:
            material["choke"] = {"after_calls": calls_seen, "seq": seq, "time": ev.get("time")}
            choked = True

    material["events"] = events_all
    with open(out_path, "w") as f:
        json.dump(material, f, ensure_ascii=False)
    print(f"events={len(events_all)} choke={material['choke']} "
          f"summary={len(material['summary'] or '')}chars tools={len(material['tools'] or [])}")


# ---------- replay ----------

def to_openai_messages(mat, followup_text):
    msgs = []
    sys_txt = "".join(b.get("text", "") for b in (mat["system"] or {}).get("content", []) if b.get("type") == "text")
    msgs.append({"role": "system", "content": sys_txt})
    if mat.get("summary"):
        msgs.append({"role": "user",
                     "content": f"{PREAMBLE}\n\n<compacted-summary>\n{mat['summary']}\n</compacted-summary>"})
    for ev in mat["events"]:
        t = ev["type"]; d = ev["data"]
        if t == "user/message":
            txt = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
            msgs.append({"role": "user", "content": txt})
        elif t == "assistant/message":
            m = d.get("message") or {}
            parts = m.get("content") or []
            txt = "".join(b.get("text", "") for b in parts if b.get("type") == "text")
            tcs = [b for b in parts if b.get("type") == "tool-call"]
            msg = {"role": "assistant", "content": txt}
            if tcs:
                msg["tool_calls"] = [{"id": b["id"], "type": "function",
                                      "function": {"name": b["name"], "arguments": b["arguments"]}} for b in tcs]
            msgs.append(msg)
        elif t == "tool/result":
            m = d.get("message") or {}
            txt = "".join(b.get("text", "") for b in m.get("content", []) if b.get("type") == "text")
            msgs.append({"role": "tool", "tool_call_id": m.get("toolCallId") or d.get("callId"), "content": txt})
    msgs.append({"role": "user", "content": followup_text})
    return msgs


def chat(base_url, model, messages, tools=None):
    body = {"model": model, "messages": messages, "temperature": 0.3,
            "max_tokens": 16384, "stream": False}
    if tools:
        body["tools"] = tools
    payload = json.dumps(body).encode()
    req = urllib.request.Request(f"{base_url}/chat/completions", data=payload,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=900) as r:
        resp = json.load(r)
    return resp, time.time() - t0, len(payload)


def replay(mat, mode, n, base_url, model, keywords, max_steps=8):
    cfg = mat.get("config") or {}
    model = model or cfg.get("model") or "qwen3.8-flash-next-q2_0"
    tools = ([{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
               "parameters": t.get("parameters", {})}} for t in (mat.get("tools") or [])] if mode == "b" else None)
    runs = []
    for i in range(n):
        msgs = to_openai_messages(mat, FOLLOWUP)
        trace = []
        final_text = ""
        for step in range(max_steps if mode == "b" else 1):
            resp, dt, size = chat(base_url, model, msgs, tools)
            choice = resp["choices"][0]["message"]
            text = choice.get("content") or ""
            tcs = choice.get("tool_calls") or []
            trace.append({"step": step, "seconds": round(dt, 1),
                          "tools": [tc["function"]["name"] for tc in tcs], "text_len": len(text)})
            print(f"[{mode.upper()}#{i} step{step}] {dt:.0f}s tools={[tc['function']['name'] for tc in tcs]} text={len(text)}")
            if not tcs:
                final_text = text
                break
            msgs.append({"role": "assistant", "content": text,
                         **({"tool_calls": tcs} if tcs else {})})
            for tc in tcs:
                name = tc["function"]["name"]
                if name == "read":
                    try:
                        args = json.loads(tc["function"]["arguments"])
                        with open(args["file_path"], "r", errors="replace") as f:
                            content = f.read(20000)
                        out = f"<path>{args['file_path']}</path>\n<type>file</type>\n<content>\n{content}\n</content>"
                    except Exception as e:
                        out = f"[sim] read failed: {e}"
                else:
                    out = DENY_TEXT if name == "bash" else f"[sim] tool {name} unavailable"
                msgs.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
        hits = [k for k in keywords if k in final_text]
        runs.append({"run": i, "steps": len(trace), "trace": trace,
                     "final_text": final_text, "keyword_hits": hits})
        print(f"[{mode.upper()}#{i}] steps={len(trace)} hits={hits}\n  head: {final_text[:260]!r}")
    return runs


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--turn", type=int, required=True)
    e.add_argument("--after-calls", type=int, default=25)
    e.add_argument("--out", required=True)
    r = sub.add_parser("replay")
    r.add_argument("--material", required=True)
    r.add_argument("--mode", choices=["a", "b"], default="a")
    r.add_argument("--n", type=int, default=1)
    r.add_argument("--base-url", default="http://127.0.0.1:8080/v1")
    r.add_argument("--model", default=None)
    r.add_argument("--keywords", default=",".join(DEFAULT_KEYWORDS))
    r.add_argument("--out", default=None)
    args = ap.parse_args()

    if args.cmd == "extract":
        extract(sys.stdin, args.turn, args.after_calls, args.out)
    else:
        mat = json.load(open(args.material))
        kws = [k for k in args.keywords.split(",") if k]
        runs = replay(mat, args.mode, args.n, args.base_url, args.model, kws)
        out = args.out or f"/tmp/recovery-sim-{args.mode}.json"
        with open(out, "w") as f:
            json.dump({"mode": args.mode, "material": args.material, "results": runs}, f, ensure_ascii=False, indent=1)
        print(f"saved {out}")


if __name__ == "__main__":
    main()
