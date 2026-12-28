#!/usr/bin/env python3
"""usage-ledger.py —— 从 DSH 会话 transcript 复算 token 与成本

真源：/home/cx/.dsh-02/sessions/<slug>/session.v4.jsonl.zstd
（网关没有 UsageEvent 账本，所以 token 是从 transcript 复算的估算，不是计费数据。）

标定（实测，本机 Strata tokenizer）：
  纯中文 2.29 chars/token；纯英文 4.73；混合 markdown 1.73；代码 2.67
  ⇒ 会话 transcript 是混合类型，取 CPT = 2.0（并落格标定值，可改）

输出：reviews-site/data/usage-ledger.jsonl（每会话一行）
"""
import json, pathlib, subprocess, sys, time

SESSIONS = pathlib.Path("/home/cx/.dsh-02/sessions")
OUT = pathlib.Path("/home/cx/dptest/reviews-site/data/usage-ledger.jsonl")
CPT = 2.0                      # chars per token（标定见 docstring）
CONTEXT_CAP = 256_000          # 单次上下文上限（超过则按上限计）
LOCAL_KINDS = {"strata", "ollama", "local"}


def read_lines(p: pathlib.Path):
    try:
        raw = subprocess.run(["zstd", "-dc", str(p)], capture_output=True, timeout=180).stdout
    except Exception:
        return []
    for line in raw.splitlines():
        try:
            yield json.loads(line)
        except Exception:
            continue


def analyze(session_dir: pathlib.Path) -> dict:
    tp = session_dir / "session.v4.jsonl.zstd"
    if not tp.exists():
        return None
    backend = None
    model = None
    turns = steps = 0
    out_chars = 0
    tool_result_chars = 0
    tool_call_chars = 0
    ag_chars = 0
    compactions = 0
    # 上下文估算：累计内容，遇到 compaction 重置
    running = 0
    input_est = 0
    for r in read_lines(tp):
        t = r.get("type")
        if t == "request/header":
            cfg = (r.get("data", {}).get("header") or {}).get("config") or {}
            backend = cfg.get("provider") or backend
            model = cfg.get("model") or model
        elif t == "turn/start":
            turns += 1
        elif t == "assistant/message":
            steps += 1
            n = len(json.dumps(r, ensure_ascii=False))
            out_chars += n
            running += n
            input_est += min(running / CPT, CONTEXT_CAP)
        elif t == "tool/call":
            tool_call_chars += len(json.dumps(r, ensure_ascii=False))
            running += len(json.dumps(r, ensure_ascii=False))
        elif t == "tool/result":
            tool_result_chars += len(json.dumps(r, ensure_ascii=False))
            running += len(json.dumps(r, ensure_ascii=False))
        elif t == "user/message":
            running += len(json.dumps(r, ensure_ascii=False))
        elif t == "compaction/summary":
            compactions += 1
            running = len(json.dumps(r, ensure_ascii=False))
        elif t == "agent/inbox/spliced":
            for it in r.get("data", {}).get("inserted", []):
                if (it.get("source") or {}).get("kind") in ("agent-message", "team-message", "session-mail"):
                    ag_chars += len("".join(c.get("text", "") for c in it.get("content", []) if isinstance(c, dict)))
    local = (backend in LOCAL_KINDS) or (model or "").startswith("qwen3.8")
    return {
        "session": session_dir.name,
        "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        "backend": backend,
        "model": model,
        "kind": "local" if local else "remote",
        "turns": turns,
        "steps": steps,
        "compactions": compactions,
        "chars_assistant": out_chars,
        "chars_tool_result": tool_result_chars,
        "chars_tool_call": tool_call_chars,
        "chars_ag_interaction": ag_chars,
        "tokens_out_est": int(out_chars / CPT),
        "tokens_in_est": int(input_est / CPT),
        "ag_share_pct": round(ag_chars / out_chars * 100, 2) if out_chars else 0,
    }


def main():
    import _cli
    _cli.parse_args(prog="tools/usage-ledger.py",
                    description="从会话 transcript 复算 token/成本（慢；写 reviews-site/data/usage-ledger.jsonl）")
    rows = []
    for d in sorted(SESSIONS.iterdir()):
        if not d.is_dir():
            continue
        # 结构：sessions/<slug>/<session-id>/session.v4.jsonl.zstd
        for sub in sorted(d.iterdir()):
            if not sub.is_dir():
                continue
            a = analyze(sub)
            if a:
                a["workspace"] = d.name
                rows.append(a)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    tot_in = sum(r["tokens_in_est"] for r in rows)
    tot_out = sum(r["tokens_out_est"] for r in rows)
    local_in = sum(r["tokens_in_est"] for r in rows if r["kind"] == "local")
    local_out = sum(r["tokens_out_est"] for r in rows if r["kind"] == "local")
    print(json.dumps({
        "sessions": len(rows),
        "tokens_total_in_est": tot_in,
        "tokens_total_out_est": tot_out,
        "tokens_local_est": local_in + local_out,
        "tokens_remote_est": (tot_in - local_in) + (tot_out - local_out),
        "cpt_calibration": CPT,
        "out": str(OUT),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
