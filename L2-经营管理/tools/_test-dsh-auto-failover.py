#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
dsh-auto-failover 2026-12-08 加固的三阶自证（R-20261211）。

一阶：坏输入必须被拦住 —— 陈旧的 error（超出 trigger_window_min）+ 10 分钟以上无声，
      加固前会走 B（停摆）路径直接换后端；加固后必须不换。
二阶：好输入必须放行 —— error 在窗口内且 >10 分钟无声，B 路径必须仍然可触发（别把救停摆的能力也砍了）。
三阶：负控 —— 没有 config/local-backend.json（或 active 不认识）时 pick_fallback 必须返回 None，
      不能凭空造一个后端出来。

另测：静音后端不做原地重试（2026-12-08 66 次请求 65 失败的洞）。
"""
import importlib.util, json, os, sys, time

BASE = "/home/cx/dptest"
spec = importlib.util.spec_from_file_location("daf", f"{BASE}/tools/dsh-auto-failover.py")
daf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(daf)

FAILS = []


def ck(name, cond, detail=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""))
    if not cond:
        FAILS.append(name)


def evs(streak_err_ms_ago, win_silence_extra_min=0, kind="error", msg="upstream HTTP 503",
        provider=None, model=None):
    """构造一段会话事件：最后一轮是 error，结束于 streak_err_ms_ago 毫秒前。"""
    now = int(time.time() * 1000)
    end = now - streak_err_ms_ago * 1000
    out = []
    if provider:
        out.append({"time": end - 120000, "type": "request/header",
                    "data": {"header": {"config": {"provider": provider, "model": model}}}})
    out += [
        {"time": end - 60000, "type": "turn/start", "data": {}},
        {"time": end, "type": "turn/end", "data": {"reason": {"kind": kind,
         "error": {"code": "", "message": msg}}}},
    ]
    if win_silence_extra_min:
        out.append({"time": end + win_silence_extra_min * 60000, "type": "tool/result", "data": {}})
    return out


def run_main_with(evs_list, cfg_override=None):
    """把 main() 跑在合成会话上（dry-run），返回 results。"""
    cfg = dict(daf.load_cfg())
    if cfg_override:
        cfg.update(cfg_override)
    daf.load_cfg = lambda: cfg
    daf.load_roster = lambda: [("testag", "测试席", "session-test0000-1111-2222-3333-444455556666", "ops")]
    daf.session_file = lambda sid: "/fake/session.v4.jsonl.zstd"
    daf.tail_events = lambda path, want_bytes=4_000_000: evs_list
    daf.ledger_rows = lambda: []
    daf.manual_override_block = lambda ag, sid, rows, cfg: (False, "")
    sys.argv = ["x", "--dry-run", "--json"]
    import io, contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        daf.main()
    return json.loads(buf.getvalue())


def main_action(evs_list):
    """端到端：跑真 main()（dry-run），返回该会话的 action。"""
    res = run_main_with(evs_list)
    return res[0]["action"], res[0].get("reason", "")


print("一阶：陈旧 error 不得触发换后端（加固前的洞）")
# error 40 分钟前（> 30 分钟窗口），且之后无声 40 分钟 ⇒ 加固前 B 路径会命中并换后端
act, why = main_action(evs(40 * 60))
ck("40 分钟前的 error → main 不动它", act == "none", f"action={act} reason={why}")
info = daf.analyze(evs(40 * 60), daf.load_cfg())
ck("analyze 仍认出这是 error 尾巴（判据没瞎）",
   info["last_turn_end_kind"] == "error" and info["tail_error_streak"] == 1,
   json.dumps({k: info[k] for k in ("last_turn_end_kind", "tail_error_streak")}, ensure_ascii=False))

print("二阶：窗口内的停摆仍可触发（别把救停摆的能力砍了）")
# error 12 分钟前：> 10 分钟无声，且 ≤ 30 分钟窗口 ⇒ B 必须仍然放行
act, why = main_action(evs(12 * 60))
ck("12 分钟前的 error → B 路径放行", act in ("would-retry-same", "would-switch"),
   f"action={act} reason={why}")

print("三阶：负控 —— 没有 local-backend.json 时不得凭空造后端")
orig = daf.LOCAL_BACKEND
daf.LOCAL_BACKEND = "/nonexistent/local-backend.json"
ck("缺配置文件 → active_local_target None", daf.active_local_target() is None)
ck("缺配置文件 → pick_fallback None",
   daf.pick_fallback("cursor-sdk-proxy", "claude-opus-5", "SERVER: upstream HTTP 503", daf.load_cfg()) is None)
daf.LOCAL_BACKEND = "/nonexistent/dir/x.json"
ck("active 不认识 → pick_fallback None",
   daf.pick_fallback("qwen4", "qwen4-35b-a3b-128k", "x", daf.load_cfg()) is None)
daf.LOCAL_BACKEND = orig

print("附加：活跃本地后端兜底 + 静音后端不原地重试")
act = daf.active_local_target()
ck("active_local_target = qwen4/128k",
   act and act["provider"] == "qwen4" and act["model"] == "qwen4-35b-a3b-128k" and not act["_muted"],
   json.dumps(act, ensure_ascii=False))
ck("muted_local_ids 含 ollama（27B 静音中）", "ollama" in daf.muted_local_ids(),
   str(daf.muted_local_ids()))
# 链空 + 云后端 503 ⇒ 应落回活跃本地后端
t = daf.pick_fallback("cursor-sdk-proxy", "claude-opus-5", "SERVER: upstream HTTP 503", daf.load_cfg())
ck("云 503 → 落回活跃本地后端", t and t["provider"] == "qwen4", json.dumps(t, ensure_ascii=False))
# 当前就是活跃后端 ⇒ 不该再"切"回自己
t2 = daf.pick_fallback("qwen4", "qwen4-35b-a3b-128k", "SERVER: upstream HTTP 503", daf.load_cfg())
ck("已在活跃后端 → 不返回自己", t2 is None, json.dumps(t2, ensure_ascii=False))

print("附加：静音后端不得原地重试（2026-12-08 的 65 次白烧）")
m_ev = evs(12 * 60, msg="TRANSPORT: upstream down http://127.0.0.1:8093 ([Errno 111] Connection refused)",
           provider="ollama", model="qwen3.8:27b-128k")
act, why = main_action(m_ev)
ck("静音 27B 上的瞬时错 → 不原地重试，改投活跃后端", act == "would-switch",
   f"action={act} reason={why}")
# 对照：非静音后端上的同类瞬时错 ⇒ 仍走原地重试（别把保手工选择的能力也砍了）
c_ev = evs(12 * 60, msg="TRANSPORT: Connection error.", provider="cursor-sdk-proxy", model="claude-opus-5")
act2, why2 = main_action(c_ev)
ck("非静音后端的瞬时错 → 仍原地重试", act2 == "would-retry-same", f"action={act2} reason={why2}")

print()
print(f"自证结论：{'PASS' if not FAILS else 'FAIL ' + str(FAILS)}")
sys.exit(0 if not FAILS else 1)
