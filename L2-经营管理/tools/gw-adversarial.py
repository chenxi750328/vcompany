#!/usr/bin/env python3
"""Adversarial harness for the CLI gateway (45200 route).

Runs the real gateway code against a mock agent: every assertion is
reproducible and costs no Cursor quota. Cases model DSH's real behaviour --
each round resends the FULL accumulated history. A fresh gateway process per
case keeps session state isolated.

Usage: python3 tools/gw-adversarial.py [base_port]
"""
import json, os, subprocess, sys, threading, time, urllib.request
import _cli
_cli.parse_args(prog="tools/gw-adversarial.py",
                description="Adversarial harness for the CLI gateway (45200 route).")

GW = "/home/cx/dptest/cursor-gateway.js"
MOCK = "/home/cx/dptest/tools/gw-mock-agent.py"
BASE_PORT = int(sys.argv[1] if len(sys.argv) > 1 else 45300)

SYS = {"role": "system", "content": "只回一行。"}
TS = "Time sampled while preparing turn 1, step 1: 2026-10-14T11:00:00+08:00"

def hist(*msgs):
    return [SYS] + list(msgs)

class Case:
    def __init__(self, port):
        self.port = port
        self.log = f"/tmp/gw-adv-{port}.log"
        self.pf = f"/tmp/gw-adv-{port}.prompts"
        open(self.log, "w").close()
        open(self.pf, "w").close()
        self.proc = subprocess.Popen(
            ["node", GW],
            env={**os.environ,
                 "CURSOR_GATEWAY_PORT": str(port),
                 "CURSOR_AGENT_SH": MOCK,
                 "CURSOR_GATEWAY_STATE_FILE": f"/tmp/gw-adv-{port}.state",
                 "MOCK_LOG": self.log,
                 "MOCK_PROMPT_FILE": self.pf},
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        time.sleep(2.0)

    def post(self, messages, model="cursor-grok-4.6", stream=False):
        body = json.dumps({"model": model, "messages": messages, "stream": stream}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}/v1/chat/completions",
                                     data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
        except Exception as e:
            return 0, str(e)

    def spawns(self):
        return [l.strip() for l in open(self.log)] if os.path.exists(self.log) else []

    def prompts(self):
        if not os.path.exists(self.pf): return []
        return [json.loads(l)["prompt"] for l in open(self.pf) if l.strip()]

    def resume_of(self, i):
        sp = self.spawns()
        return sp[i].split("resume=")[1].split("|")[0] if i < len(sp) else ""

    def metrics(self):
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/metrics", timeout=10) as x:
            return json.load(x)

    def close(self):
        self.proc.terminate()
        self.proc.wait(timeout=5)

results = []
def check(name, ok, detail=""):
    results.append((name, ok, detail))
    print(("PASS " if ok else "FAIL ") + name + "  -> " + str(detail)[:150])

def run(name, fn, port):
    c = Case(port)
    try:
        fn(c)
    except Exception as e:
        check(name, False, f"harness error: {e}")
    finally:
        c.close()

def c1(c):
    c.post(hist({"role": "user", "content": "冷启动问题"}))
    c.post(hist({"role": "user", "content": "冷启动问题"},
                {"role": "assistant", "content": "答"},
                {"role": "user", "content": "12345 乘以 3"},
                {"role": "user", "content": TS}))
    p = c.prompts()[-1]
    check("C1 warm prompt carries the real question", "12345 乘以 3" in p, p[:120])

def c2(c):
    c.post(hist({"role": "user", "content": "冷启动问题"}))
    n0 = len(c.spawns())
    st, _ = c.post(hist({"role": "user", "content": "冷启动问题"},
                        {"role": "assistant", "content": "答"},
                        {"role": "user", "content": TS}))
    check("C2 timestamp-only warm returns 200", st == 200, st)
    check("C2 timestamp-only warm spawns nothing", len(c.spawns()) == n0, len(c.spawns()) - n0)

def c3(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"},
                {"role": "assistant", "content": "答"},
                {"role": "user", "content": "问题A"},
                {"role": "user", "content": "问题B"},
                {"role": "user", "content": TS}))
    p = c.prompts()[-1]
    check("C3 both real messages in one round are sent", "问题A" in p and "问题B" in p, p[:120])

def c4(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"},
                {"role": "assistant", "content": "答"},
                {"role": "user", "content": "第一问"},
                {"role": "user", "content": TS}))
    c.post(hist({"role": "user", "content": "冷启动"},
                {"role": "assistant", "content": "答"},
                {"role": "user", "content": "第一问"},
                {"role": "user", "content": TS},
                {"role": "assistant", "content": "答1"},
                {"role": "user", "content": "第二问"},
                {"role": "user", "content": TS}))
    p = c.prompts()[-1]
    check("C4 warm prompt excludes already-seen turns",
          "第二问" in p and "第一问" not in p and "冷启动" not in p, p[:120])

def c5(c):
    c.post(hist({"role": "user", "content": "稳定会话"}))
    c.post(hist({"role": "user", "content": "稳定会话"},
                {"role": "assistant", "content": "答"},
                {"role": "user", "content": "Current runtime context. " + "x" * 2000},
                {"role": "user", "content": "追问"}))
    check("C5 growing injected context still resumes the same chat",
          c.resume_of(1) != "", c.spawns()[-1][:80])

def c6(c):
    c.post(hist({"role": "user", "content": "会话甲：苹果"}))
    c.post(hist({"role": "user", "content": "会话乙：香蕉"}))
    check("C6 unrelated sessions get separate chats",
          c.resume_of(1) == "", c.spawns()[1][:80])

def c7(c):
    st, _ = c.post([])
    check("C7 empty messages -> 400", st == 400, st)

def c8(c):
    st, _ = c.post(hist({"role": "user", "content": "a" * 200000}))
    check("C8 oversized prompt handled", st in (200, 400, 413, 500), st)

def c9(c):
    outs = []
    def one(i):
        outs.append(c.post(hist({"role": "user", "content": f"并发{i}"})))
    ths = [threading.Thread(target=one, args=(i,)) for i in range(5)]
    for t in ths: t.start()
    for t in ths: t.join()
    check("C9 5 concurrent requests all return 200", all(s == 200 for s, _ in outs), [s for s, _ in outs])

def c10(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"},
                {"role": "assistant", "content": "查了"},
                {"role": "tool", "content": "结果123"},
                {"role": "user", "content": "基于结果回答"},
                {"role": "user", "content": TS}))
    p = c.prompts()[-1]
    check("C10 tool-role history handled", "基于结果回答" in p, p[:120])

def c11(c):
    c.post(hist({"role": "user", "content": "会话X"}), model="cursor-grok-4.6")
    c.post(hist({"role": "user", "content": "会话X"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": "换模型后追问"}), model="cursor-claude-opus-4-7-max")
    check("C11 model switch starts a fresh chat", c.resume_of(1) == "", c.spawns()[-1][:80])

def c12(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    n0 = len(c.spawns())
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"}))
    check("C12 assistant-only round spawns nothing", len(c.spawns()) == n0, len(c.spawns()) - n0)

def c13(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": "同一个问题"}))
    n0 = len(c.spawns())
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": "同一个问题"}))
    check("C13 identical retry round does not double-spawn", len(c.spawns()) == n0, len(c.spawns()) - n0)

def c14(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": "带换行的问题\n第二行"}))
    p = c.prompts()[-1]
    check("C14 multiline user text survives intact", "带换行的问题\n第二行" in p, repr(p[:80]))

def c15(c):
    c.post(hist({"role": "user", "content": [{"type": "text", "text": "冷启动"}]}))
    c.post(hist({"role": "user", "content": [{"type": "text", "text": "冷启动"}]},
                {"role": "assistant", "content": "答"},
                {"role": "user", "content": [{"type": "text", "text": "数组形态问题"}]}))
    p = c.prompts()[-1]
    check("C15 array-content user message handled", "数组形态问题" in p, p[:80])

def c16(c):
    c.post(hist({"role": "user", "content": "你好"}))
    c.post(hist({"role": "user", "content": "你好"}, {"role": "assistant", "content": "a"},
                {"role": "user", "content": "会话A的问题"}))
    c.post(hist({"role": "user", "content": "你好"}, {"role": "assistant", "content": "b"},
                {"role": "user", "content": "会话B的问题"}))
    chats = [c.resume_of(i) for i in range(len(c.spawns()))]
    check("C16 same-opening conversations do not share a chat",
          chats[1] != chats[2], chats)

def c17(c):
    c.post(hist({"role": "user", "content": "历史被压缩前的问题"}))
    c.post(hist({"role": "user", "content": "历史被压缩前的问题"}, {"role": "assistant", "content": "答"}))
    # compaction: history is rewritten, the old prefix no longer matches
    c.post(hist({"role": "user", "content": "压缩后的新历史起点"}, {"role": "user", "content": "压缩后的追问"}))
    sp = c.spawns()
    check("C17 compacted history starts a fresh chat instead of a stale resume",
          len(sp) >= 2 and sp[-1].split("resume=")[1].split("|")[0] == "", sp[-1][:80])

def c18(c):
    # a genuinely long real question must NOT be treated as injected context
    long_q = "请审查以下代码并给出结论。" + "细节说明。" * 300
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": long_q}))
    p = c.prompts()[-1]
    check("C18 long real question is sent, not dropped", len(p) > 1000, f"len={len(p)}")

def c19(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": "# 标题式真问题"}))
    p = c.prompts()[-1]
    check("C19 markdown-heading question is sent", "标题式真问题" in p, p[:60])

def c20(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": "继续"}))
    n0 = len(c.spawns())
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "答"},
                {"role": "user", "content": "继续"}, {"role": "assistant", "content": "答2"},
                {"role": "user", "content": "继续"}))
    check("C20 repeated short turn is not deduped away", len(c.spawns()) == n0 + 1, len(c.spawns()) - n0)

def c21(c):
    huge = json.dumps({"model": "cursor-grok-4.6", "messages": [{"role": "user", "content": "x" * 5000000}]})
    try:
        r = urllib.request.Request(f"http://127.0.0.1:{c.port}/v1/chat/completions",
                                   data=huge.encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(r, timeout=20) as x: st = x.status
    except urllib.error.HTTPError as e: st = e.code
    except Exception: st = 0
    check("C21 oversized body rejected with 413, not a hang", st == 413, st)

def c22(c):
    # two rounds of the same conversation must serialize, not fork
    c.post(hist({"role": "user", "content": "串行测试"}))
    outs = []
    def one(i):
        outs.append(c.post(hist({"role": "user", "content": "串行测试"},
                                {"role": "assistant", "content": "答"},
                                {"role": "user", "content": f"分支{i}"}), stream=False))
    ths = [threading.Thread(target=one, args=(i,)) for i in range(2)]
    for t in ths: t.start()
    for t in ths: t.join()
    chats = [c.resume_of(i) for i in range(len(c.spawns()))]
    check("C22 same conversation never forks into two chats",
          len(set(x for x in chats if x)) <= 1, chats)

def c23(c):
    # real DSH shape: the runtime snapshot is dropped from the NEXT round's
    # history. The chat must still resume, not go cold.
    TS1 = "Time sampled while preparing turn 9, step 1: 2026-10-14T11:00:00+08:00"
    TS2 = "Time sampled while preparing turn 10, step 1: 2026-10-14T11:05:00+08:00"
    h1 = hist({"role": "user", "content": "冷启动"})
    h2 = h1 + [{"role": "assistant", "content": "OK"}, {"role": "user", "content": "第一问"}, {"role": "user", "content": TS1}]
    h3 = h1 + [{"role": "assistant", "content": "OK"}, {"role": "user", "content": "第一问"},
               {"role": "assistant", "content": "答1"}, {"role": "user", "content": TS2}]
    c.post(h1); c.post(h2); c.post(h3)
    sp = c.spawns()
    check("C23 snapshot dropped from history still resumes", sp[-1].split("resume=")[1].split("|")[0] != "", sp[-1][:60])

def c24(c):
    c.post(hist({"role": "user", "content": "冷启动"}))
    c.post(hist({"role": "user", "content": "冷启动"}, {"role": "assistant", "content": "OK"},
                {"role": "user", "content": "<system-reminder>please be careful</system-reminder>"},
                {"role": "user", "content": "真正的问题"}))
    p = c.prompts()[-1]
    check("C24 system-reminder is injected, real question still sent",
          "真正的问题" in p and "be careful" not in p, p[:60])

def c25(c):
    # a failing request must release its concurrency slot
    for _ in range(4):
        try:
            c.post(hist({"role": "user", "content": "冷启动"}), stream=False)
        except Exception:
            pass
    m = c.metrics()
    check("C25 concurrency active returns to 0", m["concurrency"]["active"] == 0, m["concurrency"])

def c26(c):
    # route-down shape: cursor-agent.sh prints "Cannot use this model" when the
    # 美线 proxy is unreachable and it falls back to direct. The gateway must not
    # silently present that as "model id is wrong".
    c.post(hist({"role": "user", "content": "回 OK"}))
    m = c.metrics()
    check("C26 failure reasons are observable in metrics", "fail_reasons" in m or "by_error" in m, sorted(m.keys()))

def c27(c):
    # a request whose child exits non-zero must still release the slot
    c.post(hist({"role": "user", "content": "回 OK"}))
    m = c.metrics()
    check("C27 failed request releases its slot", m["concurrency"]["active"] == 0, m["concurrency"])

CASES = [c1, c2, c3, c4, c5, c6, c7, c8, c9, c10, c11, c12, c13, c14, c15, c16, c17, c18, c19, c20, c21, c22, c23, c24, c25, c26, c27]
for i, fn in enumerate(CASES):
    run(f"case{i+1}", fn, BASE_PORT + i)

fails = [r for r in results if not r[1]]
print(f"\n=== {len(results)-len(fails)}/{len(results)} passed ===")
for n, _, g in fails: print("FAIL:", n, "->", str(g)[:200])
sys.exit(1 if fails else 0)
