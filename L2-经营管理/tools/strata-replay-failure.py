#!/usr/bin/env python3
"""strata-replay-failure.py — replay the REAL failing context of session 陈小九-QWFN at turn 286
onto the live Strata engine, and A/B a repetition penalty on it.

Why this is faithful (and where it is not):
  * messages  : rebuilt from the session's own events (user/message, assistant/message, tool/result)
  * system    : the session's recorded system/message (turn 15)
  * tools     : the exact 53-tool table from the session's request/header before turn 286
  * rendering : the real pack chat template (serve/frontend.ChatTemplate) - the same renderer the
                production server uses on DSH's OpenAI-format requests
  NOT faithful: DSH's compaction/prune is approximated by starting at the last compaction boundary;
  whether DSH resends assistant reasoning is unknown, so both variants are measured (--dry-run).

Usage:
  python3 tools/strata-replay-failure.py --dry-run
  python3 tools/strata-replay-failure.py --send --arm greedy
  python3 tools/strata-replay-failure.py --send --arm freq
"""
import argparse, collections, json, sys, time, urllib.request
from pathlib import Path

STRATA = Path("/home/cx/src/Strata")
sys.path.insert(0, str(STRATA))
sys.path.insert(0, str(STRATA / "tools"))

SESSION = Path("/tmp/qwfn1004.jsonl")
TARGET_SEQ = 29941          # the real user text (29940) + its time injection (29941)
URL = "http://127.0.0.1:8080/v1/chat/completions"
OUT = Path("/tmp/failure-replay")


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
    # last compaction boundary before the target: everything older is already summarised/pruned
    # DSH's compaction shadows a set of seqs and replaces them with the summary. The live context is
    # therefore every message MINUS the union of every compaction's shadowedSeqs (plus the checkpoint
    # messages, which are ordinary user messages and stay).
    shadowed = set()
    pruned = set()
    for e in evs:
        d = e.get("data") or {}
        if e.get("type") in ("compaction/summary", "compaction/prune"):
            shadowed.update(d.get("shadowedSeqs") or [])
            pruned.update(d.get("shadowedSeqs") or [])
    start = 0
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
    """The pack's chat template raises on a JSON-string `arguments`: serve parses them first."""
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


def render_and_count(system, tools, msgs):
    from serve.frontend import ChatTemplate
    from strata_tokenizer import Tokenizer
    tpath = Path("/home/cx/strata-data/packs/q2_0/tokenizer")
    tpl = ChatTemplate(tpath / "chat_template.jinja")
    vocab = json.loads((tpath / "vocab.json").read_text(encoding="utf-8"))
    tokens = [None] * len(vocab)
    for t, i in vocab.items():
        tokens[i] = t
    tok = Tokenizer(tokens, (tpath / "merges.txt").read_text(encoding="utf-8").split("\n"),
                    json.loads((tpath / "token_type.json").read_text()))
    prompt = tpl.render(for_template(msgs), tools=tools, add_generation_prompt=True,
                        enable_thinking=True, reasoning_effort="medium")
    ids = tok.encode(prompt, parse_special=True)
    return prompt, len(ids)


def analyse(text, calls):
    body = text or ""
    for c in calls or []:
        body += (c.get("function") or {}).get("arguments") or ""
    if not body:
        return {"chars": 0}
    cnt = collections.Counter(body)
    top2 = sum(n for _, n in cnt.most_common(2))
    bg = collections.Counter(body[i:i + 2] for i in range(len(body) - 1))
    btop, bn = bg.most_common(1)[0]
    return {"chars": len(body), "distinct_chars": len(cnt), "top_char": cnt.most_common(1)[0][0],
            "top2share": round(top2 / len(body), 4), "top_bigram": btop,
            "bigram_share": round(bn / max(1, len(body) - 1), 4),
            "fusu_count": body.count("复算"), "head": body[:160], "tail": body[-80:]}


ARMS = {
    "greedy": {},
    "freq": {"frequency_penalty": 0.5, "penalty_last_n": 64},
    "rep2": {"repetition_penalty": 2.0, "penalty_last_n": 64},
}


def send(msgs, tools, arm, with_reasoning, max_tokens, dry):
    body = {"model": "qwen3.8-flash-next-q2_0", "messages": msgs, "tools": tools,
            "max_tokens": max_tokens, "stream": False, "reasoning_effort": "medium"}
    body.update(ARMS[arm])
    if dry:
        return {"dry": True, "body_chars": len(json.dumps(body, ensure_ascii=False))}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=1800) as r:
        d = json.loads(r.read().decode())
    secs = time.time() - t0
    ch = (d.get("choices") or [{}])[0]
    m = ch.get("message") or {}
    calls = m.get("tool_calls") or []
    a = analyse(m.get("content"), calls)
    a.update({"arm": arm, "reasoning_variant": with_reasoning, "finish": ch.get("finish_reason"),
              "usage": d.get("usage"), "secs": round(secs, 1),
              "tool_names": [(c.get("function") or {}).get("name") for c in calls],
              "reasoning_chars": len(m.get("reasoning_content") or "")})
    return a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--send", action="store_true")
    ap.add_argument("--arm", default="greedy", choices=list(ARMS))
    ap.add_argument("--reasoning-in-context", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=2048)
    a = ap.parse_args()
    OUT.mkdir(exist_ok=True)

    system, tools, msgs, start, n_skip = build(a.reasoning_in_context)
    if system:
        msgs = [{"role": "system", "content": system}] + msgs
    roles = collections.Counter(m["role"] for m in msgs)
    if not a.send:
        print(f"shadowed (compacted away) seqs: {start}; skipped {n_skip} developer/compaction events")
        print(f"system chars: {len(system or '')}  tools: {len(tools or [])}  messages: {len(msgs)} {dict(roles)}")
        for variant in (False, True):
            s2, t2, m2, _, _ = build(variant)
            if s2:
                m2 = [{"role": "system", "content": s2}] + m2
            try:
                _, n = render_and_count(s2, t2, m2)
                print(f"rendered prompt with reasoning_content={variant}: {n:,} tokens")
            except Exception as ex:
                print(f"render failed (reasoning={variant}): {ex}")
        print("real turn-286 prompt was 120,718 tokens (engine log)")
        return

    print(f"messages={len(msgs)} {dict(roles)} tools={len(tools or [])} arm={a.arm} "
          f"reasoning_in_context={a.reasoning_in_context} max_tokens={a.max_tokens}", flush=True)
    res = send(msgs, tools, a.arm, a.reasoning_in_context, a.max_tokens, False)
    # ★ 2026-11-29T14:0x：下面已经把**完整** res 写进 OUT/name.json，
    #   这里再剪一刀只会让"屏幕上看过"与"文件里有"变成两份不同的东西 ⇒ 屏幕也给全文。
    print(json.dumps(res, ensure_ascii=False), flush=True)
    name = f"{a.arm}{'_r' if a.reasoning_in_context else ''}.json"
    (OUT / name).write_text(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
