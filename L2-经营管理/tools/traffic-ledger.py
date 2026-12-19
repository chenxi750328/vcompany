#!/usr/bin/env python3
"""0层/1层流量台账：从会话日志逐事件聚合，回答「一个任务需要多少次 AG 处理、多少 token」。

口径（务必按此读）：
- 时间窗按事件 time(ms) 过滤，默认 24h
- fresh vs inherited：inherited = cacheReadTokens（命中缓存的历史上下文），fresh = inputTokens - cacheReadTokens
- injected：command/run 且 source.kind=user（cron/客户端注入，不是模型自己发起）
- empty_turn：一个 turn 内既没有 tool/call 也没有 outputTokens（纯空转）
- rework：同一 step 内出现多次 assistant/attempt 或 turn/end reason=error
用法：python3 tools/traffic-ledger.py [--hours 24] [--json out.json]
"""
import argparse, json, os, subprocess, sys, collections, datetime

SESS_ROOT = os.path.expanduser("~/.dsh-02/sessions")


def iter_sessions():
    # 实际布局：sessions/<workspace>/<session-id>/session.v4.jsonl.zstd
    for root, dirs, files in os.walk(SESS_ROOT):
        if "session.v4.jsonl.zstd" in files:
            yield os.path.basename(root), os.path.join(root, "session.v4.jsonl.zstd")


def scan(path, cutoff_ms):
    st = dict(user_msgs=0, asst_msgs=0, turns=0, turn_err=0, injected=0, tool_calls=0,
              in_tok=0, out_tok=0, cache_tok=0, attempts=0, empty_turns=0, turns_ok=0,
              turn_no_tool=0, turn_few_tool=0, turn_many_tool=0, first=None, last=None, model=None)
    cur_turn_tools = 0
    cur_turn_out = 0
    cur_turn_has = False
    p = subprocess.Popen(["zstdcat", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for raw in p.stdout:
        try:
            e = json.loads(raw)
        except Exception:
            continue
        t = int(e.get("time") or 0)
        if not t or t < cutoff_ms:
            continue
        ty = e.get("type"); d = e.get("data") or {}
        st["first"] = t if not st["first"] else min(st["first"], t)
        st["last"] = t if not st["last"] else max(st["last"], t)
        if ty == "request/header":
            c = (d.get("header") or {}).get("config") or {}
            if c.get("model"):
                st["model"] = "%s/%s" % (c.get("provider"), c.get("model"))
        elif ty == "user/message":
            st["user_msgs"] += 1
        elif ty == "assistant/message":
            st["asst_msgs"] += 1
            u = d.get("usage") or {}
            o = int(u.get("outputTokens") or 0)
            st["out_tok"] += o
            st["in_tok"] += int(u.get("inputTokens") or 0)      # 新鲜输入（未命中缓存）
            st["cache_tok"] += int(u.get("cacheReadTokens") or 0)  # 继承上下文（缓存命中）
            cur_turn_out += o
        elif ty == "assistant/attempt":
            st["attempts"] += 1
        elif ty == "turn/start":
            st["turns"] += 1; cur_turn_tools = 0; cur_turn_out = 0; cur_turn_has = False
        elif ty == "turn/end":
            r = d.get("reason") or {}
            if r.get("kind") == "error":
                st["turn_err"] += 1
            else:
                st["turns_ok"] += 1
            if cur_turn_tools == 0 and cur_turn_out == 0:
                st["empty_turns"] += 1
            if cur_turn_tools == 0:
                st["turn_no_tool"] += 1
            elif cur_turn_tools <= 2:
                st["turn_few_tool"] += 1
            else:
                st["turn_many_tool"] += 1
        elif ty == "tool/call":
            st["tool_calls"] += 1; cur_turn_tools += 1
        elif ty == "command/run":
            if (d.get("source") or {}).get("kind") == "user":
                st["injected"] += 1
        elif ty == "step/end" or ty == "assistant/attempt":
            pass
        # usage 聚合（多数在 assistant/message 的 usage，少数在 attempt 的 chunk）
    p.wait()
    return st


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=float, default=24)
    ap.add_argument("--json", default="reports/traffic-ledger.json")
    a = ap.parse_args()
    cutoff = int((datetime.datetime.now().timestamp() - a.hours * 3600) * 1000)
    rows = {}
    for name, f in iter_sessions():
        try:
            r = scan(f, cutoff)
        except Exception as ex:
            print("skip", name, ex); continue
        if r["turns"] or r["asst_msgs"]:
            rows[name] = r
    tot = collections.Counter()
    for r in rows.values():
        for k, v in r.items():
            if isinstance(v, int):
                tot[k] += v
    out = {"generated": datetime.datetime.now().isoformat(timespec="seconds"),
           "window_hours": a.hours, "sessions": rows, "total": dict(tot)}
    os.makedirs(os.path.dirname(a.json), exist_ok=True)
    json.dump(out, open(a.json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("%-16s %5s %5s %5s %6s %6s %7s %7s %7s  %s" %
          ("session", "turn", "ok", "err", "empty", "inj", "in_tok", "cache", "out_tok", "model"))
    for name, r in sorted(rows.items(), key=lambda kv: -kv[1]["turns"]):
        print("%-16s %5d %5d %5d %6d %6d %7d %7d %7d  %s" %
              (name[:16], r["turns"], r["turns_ok"], r["turn_err"], r["empty_turns"],
               r["injected"], r["in_tok"], r["cache_tok"], r["out_tok"], (r["model"] or "")[:28]))
    print("\n合计（%gh）：turn=%d ok=%d err=%d empty=%d injected=%d attempts=%d tools=%d" %
          (a.hours, tot["turns"], tot["turns_ok"], tot["turn_err"], tot["empty_turns"],
           tot["injected"], tot["attempts"], tot["tool_calls"]))
    print("tokens：input=%d cache=%d fresh=%d output=%d" %
          (tot["in_tok"], tot["cache_tok"], max(tot["in_tok"] - tot["cache_tok"], 0), tot["out_tok"]))


if __name__ == "__main__":
    main()
