#!/usr/bin/env python3
"""假忙巡检（0 token，只读）：把"看起来在忙"和"真的有产出"分开。

背景（VP 2026-11-22 09:2x 批准，DP 落地）：
  「❌ 8 小时」那次，三个席位都显示 status=active、都有 token 进出，但一个回合产物都没有。
  ⇒ status=active / 有 token = **便宜信号**；真事实是"这一轮有没有完成、有没有文本产出、压缩有没有成功"。

判据（窗口内，默认 30 分钟；会话日志事件级，不看台账）：
  1 no_turn               窗口内 turn/start == 0（标称 active 却整天没起过回合）
  2 no_completed_turn     turn/start > 0 且 turn/end(reason=completed) == 0
  3 no_text_output        turn/start > 0 且 有 text 的 assistant/message == 0（只有 reasoning/工具调用不算产出）
  4 compaction_open       最后一次 compaction/start 之后没有 compaction/end
  5 compaction_never_ok   compaction/start > 0 且 成功的 compaction/end == 0（压缩每轮都失败）
  6 turn_failed_context_full  最后回合 end=max-tokens 且（输出 ≤1 token 或 输入 ≥99% 窗口）
                             ⇒ **病是"没地方写"，不是"答案太长"**；界面「发送继续」对这类无效
  7 turn_failed_max_tokens    最后回合 end=max-tokens 但输出有实质长度 ⇒ 答案真的写太长
  8 turn_failed_error         最后回合 end=error
  9 compaction_running_eta    压缩在飞，且按 plan 事件自报的 estSlotSeconds 算"还没到预计完成时刻"
                             ⇒ **不是假忙**，是"这台机器此刻真的被压缩占着"（VP 2026-11-22 批的排队可见性）
                             数据源：compaction/sharded kind="plan" 的 estSlotSeconds（插件层自报，非估算猜测）
【6/7 必须分开】证据：pi-ai 的 isContextOverflow Case 3 要求 `usage.output === 0`
（overflow.js:152），实测失败回合是 1 个 token ⇒ 差一个常数就被判成"答案太长"，
下游界面文案/巡检/告警三处跟着判错。

【判据来源 · 必读】本判据由 **VP 初稿 + DP 按真样本修正**；VP 初稿（completed=0 / compaction 有 start 无 end）
**漏 chenfangjin 型**（有 completed 回合但压缩全失败），经 VP 2026-11-22 09:4x 确认「原稿错」，故在此留痕：
判据不是"谁写的"，是"能不能在真样本上抓出真问题"。

为什么有 4/5（VP 原判据只写了 1/2/4，实测会漏掉真样本）：
  chenfangjin 09:25:58 有一个 completed 回合 ⇒ 按原判据「completed 次数=0」不会被报；
  但它 30 分钟内 2 次压缩全失败（truncated at the token cap）⇒ 上下文只增不减，下一轮就会撞 max-tokens。
  ⇒ 判据的准入条件必须与"假忙"的语义同源：**压缩全部失败 = 产出不可持续**，同样算假忙。

用法：
  python3 tools/fake-busy-patrol.py                      # 人读
  python3 tools/fake-busy-patrol.py --json               # 机读
  python3 tools/fake-busy-patrol.py --window 30 --json    # 改窗口
  python3 tools/fake-busy-patrol.py --self-test          # 用合成事件自检 5 条规则 + 正负例
退出码：0 = 无假忙；3 = 有假忙（供 timer/巡检直接判）
"""
import argparse
import glob
import hashlib
import json
import os
import sys
import tempfile
import zlib
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))
ROOT = "/home/cx/dptest"
ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")
OUT = os.path.join(ROOT, "reports", "fake-busy-patrol.json")
HIST = os.path.join(ROOT, "reports", "fake-busy-patrol.jsonl")
STATE = os.path.join(ROOT, "reports", "fake-busy-patrol-state.json")
TURNCLASS = os.path.join(ROOT, "reports", "turn-classify.json")
TURNCACHE = os.path.join(ROOT, "reports", "turn-classify-cache.json")
DSH_HOME = os.environ.get("DSH_HOME") or os.path.expanduser("~/.dsh-02")


# ───────────────────────── 事件统计（纯函数，便于自检） ─────────────────────────
def analyze_events(events, window_min, now_ms, open_min=10):
    """events: [(ts_ms, type, data_dict)] —— 只统计窗口内。返回计数与判定用的原始数。"""
    cut = now_ms - window_min * 60 * 1000
    c = {
        "turn_start": 0, "turn_end": 0, "turn_completed": 0,
        "assistant_text": 0, "compaction_start": 0, "compaction_end": 0,
        "compaction_ok": 0, "compaction_err": 0,
        # 失败分类用（VP 2026-11-22 09:5x 批：context_full 与「答案长」必须分开）
        "turn_failed_context_full": 0, "turn_failed_max_tokens": 0, "turn_failed_error": 0,
    }
    last_event = None
    last_compaction_start = None
    last_plan_ts = None
    last_plan_est_s = None
    last_compaction_end = None
    last_turn_start = None
    last_turn_end = None
    last_turn_end_reason = None
    last_text_ts = None     # 最近一条"有 text"的 assistant/message 时刻
    last_window = None      # request/context.contextWindow（该路由的窗口）
    last_usage = None       # 最近一条 assistant/message 的 usage
    for ev in events:
        ts = ev[0]
        if ts < cut:
            continue
        ty = ev[1]
        data = ev[2] or {}
        last_event = (ts, ty)
        if ty == "turn/start":
            c["turn_start"] += 1
            last_turn_start = ts
        elif ty == "turn/end":
            c["turn_end"] += 1
            last_turn_end = ts
            reason = data.get("reason") or {}
            kind = reason.get("kind") if isinstance(reason, dict) else None
            last_turn_end_reason = kind
            if kind == "completed":
                c["turn_completed"] += 1
        elif ty == "request/context":
            if data.get("contextWindow"):
                last_window = data["contextWindow"]
        elif ty == "assistant/message":
            if isinstance(data.get("usage"), dict):
                last_usage = data["usage"]
            msg = data.get("message") or {}
            blocks = msg.get("content") or []
            if any(b.get("type") == "text" and str(b.get("text") or "").strip() for b in blocks):
                c["assistant_text"] += 1
                last_text_ts = ts
        elif ty == "compaction/start":
            c["compaction_start"] += 1
            last_compaction_start = ts
        elif ty == "compaction/sharded":
            # 插件层自报：kind=plan ⇒ {shards, estSlotSeconds, callMedianSeconds}
            if data.get("kind") == "plan":
                _est = data.get("estSlotSeconds")
                if isinstance(_est, (int, float)):
                    last_plan_ts = ts
                    last_plan_est_s = float(_est)
        elif ty == "compaction/end":
            c["compaction_end"] += 1
            last_compaction_end = ts
            if data.get("error"):
                c["compaction_err"] += 1
            else:
                c["compaction_ok"] += 1
    kinds = []
    idle = (c["turn_start"] == 0 and c["compaction_start"] == 0)
    if not idle:
        # 回合开着没结束（turn/start 之后没有 turn/end）——"在忙"的最强假象
        # 宽限 open_min：正在跑的回合/压缩不算假忙（chenkelao 09:32 有回合在飞，误报过一次）
        _grace = open_min * 60 * 1000
        _in_flight = (last_turn_start is not None
                      and (last_turn_end is None or last_turn_start > last_turn_end))
        _running = _in_flight and (now_ms - last_turn_start) <= _grace
        # 当前回合**已经吐过文本** ⇒ 它在干活，只是长（chenkelao 09:47 实测：回合在飞 20 分钟但有产出）
        _produced_in_turn = (last_text_ts is not None and last_turn_start is not None
                             and last_text_ts >= last_turn_start)
        if _in_flight and _running:
            pass                     # 在宽限内：还没结束不等于失败
        elif _in_flight and _produced_in_turn:
            pass                     # 有产出：长回合不算假忙
        elif _in_flight:
            kinds.append("turn_open")   # 开着、超宽限、且没有任何文本产出
        else:
            if c["turn_start"] > 0:
                if c["turn_completed"] == 0:
                    kinds.append("no_completed_turn")
                if c["assistant_text"] == 0:
                    kinds.append("no_text_output")
            if last_turn_end_reason == "error":
                kinds.append("turn_failed_error")
                c["turn_failed_error"] += 1
            elif last_turn_end_reason == "max-tokens":
                # 拆两类（VP 2026-11-22 09:5x 批）。判据：
                #   context_full = 输出被压到 ≤1 个 token，或 输入已占到窗口 99%
                #                  ⇒ 病在"没地方写"，界面「发送继续」对这类无效
                #   max_tokens   = 其余 ⇒ 病在"答案真的写太长"
                _out = (last_usage or {}).get("outputTokens")
                _in = (last_usage or {}).get("inputTokens")
                _isfull = (_out is not None and _out <= 1) or \
                          (_in is not None and last_window and _in >= last_window * 0.99)
                if _isfull:
                    kinds.append("turn_failed_context_full")
                    c["turn_failed_context_full"] += 1
                else:
                    kinds.append("turn_failed_max_tokens")
                    c["turn_failed_max_tokens"] += 1
    if (last_compaction_start is not None and (last_compaction_end is None or last_compaction_end < last_compaction_start)
            and now_ms - last_compaction_start > open_min * 60 * 1000):
        kinds.append("compaction_open")
        c["compaction_open"] = 1
    # 只统计**已落地**的压缩：正在跑的那次不算失败（chenkelao 09:41 压缩在飞被误报过一次，
    # 与 turn_open 同一类假阳性：把"还没结束"当成"失败"）
    if c["compaction_err"] > 0 and c["compaction_ok"] == 0:
        kinds.append("compaction_never_ok")
    # 9 压缩在飞 + 插件自报的预计完成时刻还没到（数据源：compaction/sharded kind="plan" 的 estSlotSeconds）
    # 与 open_min 无关：刚起 1 分钟的压缩也要可见 —— "现在被占着"本身就是巡逻要显示的事实
    # （VP 2026-11-22 批：占用率低但突发堵，可见性比平均值有用）
    _in_flight_c = (last_compaction_start is not None
                    and (last_compaction_end is None or last_compaction_end < last_compaction_start))
    if _in_flight_c and last_plan_ts is not None and last_plan_est_s is not None and last_plan_ts >= last_compaction_start:
        _remain = int(round((last_plan_ts + last_plan_est_s * 1000 - now_ms) / 1000.0))
        c["compaction_eta_remaining_s"] = _remain
        if _remain > 0:
            kinds.append("compaction_running_eta")
    c["idle"] = idle
    return c, kinds, last_event, last_compaction_start, last_compaction_end


# ─────────────────── 逐回合「为什么撞 cap」分类（界面文案用，0 token） ───────────────────
def classify_turns(events):
    """返回 {turn: "context_full"|"max_tokens"}，只收 max-tokens 收尾的回合。

    判据与巡检 6/7 同源（同一份代码逻辑，避免"界面说一套、巡检说另一套"）：
      context_full = 输出 ≤1 token 或 输入 ≥99% 窗口 ⇒ 病在"没地方写"
      max_tokens   = 其余 ⇒ 病在"答案真的写太长"
    """
    out = {}
    cur_turn = None
    cur_usage = None
    cur_window = None
    for ts, ty, data in events:
        data = data or {}
        if ty == "turn/start":
            cur_turn = data.get("turn")
            cur_usage = None
            cur_window = None
        elif ty == "request/context":
            if data.get("contextWindow"):
                cur_window = data["contextWindow"]
        elif ty == "assistant/message":
            if isinstance(data.get("usage"), dict):
                cur_usage = data["usage"]
        elif ty == "turn/end":
            reason = data.get("reason") or {}
            kind = reason.get("kind") if isinstance(reason, dict) else None
            if kind == "max-tokens" and cur_turn is not None:
                _out = (cur_usage or {}).get("outputTokens")
                _in = (cur_usage or {}).get("inputTokens")
                isfull = (_out is not None and _out <= 1) or \
                         (_in is not None and cur_window and _in >= cur_window * 0.99)
                out[str(cur_turn)] = "context_full" if isfull else "max_tokens"
            cur_turn = None
    return out


# ───────────────────────── 读会话日志 ─────────────────────────
def session_log_path(session_id):
    pats = [os.path.join(DSH_HOME, "sessions", "*", session_id, "session.v4.jsonl.zstd")]
    for p in pats:
        hits = glob.glob(p)
        if hits:
            return hits[0]
    return None


def iter_events(path):
    """流式解 zstd：交给 zstd 子进程，避免把整份解压进内存（16M 压缩 ≈ 数百 MB 明文）。"""
    import subprocess
    proc = subprocess.run(["zstd", "-dc", path], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    for line in (proc.stdout or b"").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except Exception:
            continue
        yield (d.get("time") or 0, d.get("type"), d.get("data"))


def collect(session_id, window_min, now_ms):
    path = session_log_path(session_id)
    if not path:
        return None, None, None
    events = list(iter_events(path))
    c, kinds, last_event, lcs, lce = analyze_events(events, window_min, now_ms)
    # 窗口外尾态：最后一回合/最后一次压缩的结局 + 之后有没有恢复过的成功
    tail = {"last_turn_end_kind": None, "last_turn_end_ts": None, "recovered": False,
            "last_compaction_ok_ts": None, "last_compaction_err_ts": None,
            "compaction_ok_all": 0, "compaction_err_all": 0}
    for ts, ty, data in events:
        data = data or {}
        if ty == "turn/end":
            kind = ((data.get("reason") or {}).get("kind") if isinstance(data.get("reason"), dict) else None)
            tail["last_turn_end_kind"] = kind
            tail["last_turn_end_ts"] = ts
            tail["recovered"] = (kind == "completed")
        elif ty == "compaction/end":
            if data.get("error"):
                tail["last_compaction_err_ts"] = ts
                tail["compaction_err_all"] = (tail.get("compaction_err_all") or 0) + 1
            else:
                tail["last_compaction_ok_ts"] = ts
                tail["compaction_ok_all"] = (tail.get("compaction_ok_all") or 0) + 1
    return c, kinds, {"path": path, "size_bytes": os.path.getsize(path), "last_event": last_event,
                      "last_compaction_start": lcs, "last_compaction_end": lce,
                      "turns": classify_turns(events), "tail": tail}


def _compaction_state(tail):
    """压缩健康是**独立于假忙**的事实：能出文本 ≠ 压缩正常。"""
    ok = tail.get("compaction_ok_all") or 0
    err = tail.get("compaction_err_all") or 0
    if ok == 0 and err == 0:
        return "无压缩记录"
    if ok == 0 and err >= 3:
        return "恒失败（0 成功 / %d 失败）" % err
    if ok == 0:
        return "从未成功（0/%d）" % err
    if (tail.get("last_compaction_err_ts") or 0) > (tail.get("last_compaction_ok_ts") or 0):
        return "最近失败（%d 成 / %d 败）" % (ok, err)
    return "正常（%d 成 / %d 败）" % (ok, err)


def build_turn_classify(agents, now_ms):
    """给界面的条件文案准备：{session: {turns: {turn: kind}}}。
    只重读 size/mtime 变过的日志（40MB 会话解压一次几秒，15 分钟一轮不能全量重读）。"""
    try:
        with open(TURNCACHE, encoding="utf-8") as f:
            cache = json.load(f)
    except Exception:
        cache = {}
    sessions = {}
    reread = 0
    for a in agents:
        if not isinstance(a, dict):
            continue
        sid = a.get("session")
        if not sid:
            continue
        path = session_log_path(sid)
        if not path:
            continue
        try:
            st = os.stat(path)
        except OSError:
            continue
        key = str(int(st.st_size)) + ":" + str(int(st.st_mtime))
        hit = cache.get(sid)
        if isinstance(hit, dict) and hit.get("key") == key:
            sessions[sid] = {"turns": hit.get("turns") or {}, "ag": a.get("ag")}
            continue
        turns = classify_turns(list(iter_events(path)))
        reread += 1
        cache[sid] = {"key": key, "turns": turns}
        sessions[sid] = {"turns": turns, "ag": a.get("ag")}
    out = {"generated_at": datetime.fromtimestamp(now_ms / 1000, TZ).isoformat(timespec="seconds"),
           "sessions": sessions, "reread": reread}
    try:
        with open(TURNCLASS, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        with open(TURNCACHE, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False)
    except OSError:
        pass
    return out


def load_roster():
    with open(ROSTER, encoding="utf-8") as f:
        d = json.load(f)
    return d.get("agents") or d


def digest_of(flagged):
    """状态摘要：只由"谁假忙 + 哪几类 + 关键计数"决定，用于判"这轮和上轮一样吗"。"""
    items = []
    for r in sorted(flagged, key=lambda x: x["ag"]):
        c = r["counts"]
        items.append([r["ag"], sorted(r["kinds"]),
                      c["turn_start"], c["turn_completed"], c["assistant_text"],
                      c["compaction_start"], c["compaction_ok"], c["compaction_err"]])
    return hashlib.sha256(json.dumps(items, ensure_ascii=False).encode()).hexdigest()


def load_prev():
    try:
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def ts_str(ms):
    return datetime.fromtimestamp((ms or 0) / 1000, TZ).strftime("%H:%M:%S") if ms else ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--window", type=int, default=30, help="窗口分钟数（默认 30）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--only", default="", help="只查这些 ag（逗号分隔）")
    ap.add_argument("--no-write", action="store_true", help="只打印，不落 reports/")
    ap.add_argument("--no-classify", action="store_true",
                    help="跳过逐回合分类（reports/turn-classify.json，界面条件文案用）")
    args = ap.parse_args()

    if args.self_test:
        return self_test()

    now_ms = int(datetime.now(TZ).timestamp() * 1000)
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    agents = [a for a in load_roster() if isinstance(a, dict)]
    if only:
        agents = [a for a in agents if a.get("ag") in only]

    samples, flagged = [], []
    for a in agents:
        ag = a.get("ag")
        sid = a.get("session")
        status = str(a.get("status") or "").strip()
        # 只看"标称 active/independent"的（standby/空表示未建会话，不参与假忙判定）
        if status not in ("active", "independent"):
            continue
        if not sid:
            continue
        c, kinds, extra = collect(sid, args.window, now_ms)
        if c is None:
            samples.append({"ag": ag, "session": sid, "status": status, "note": "会话日志未找到"})
            continue
        _tail = extra.get("tail") or {}
        row = {"ag": ag, "session": sid, "status": status, "backend": a.get("backend"),
               "compaction": {"ok_all": _tail.get("compaction_ok_all") or 0,
                              "err_all": _tail.get("compaction_err_all") or 0,
                              "last_ok_at": ts_str(_tail.get("last_compaction_ok_ts")),
                              "last_err_at": ts_str(_tail.get("last_compaction_err_ts")),
                              "state": _compaction_state(_tail)},
               "tail": {"last_turn_end_kind": _tail.get("last_turn_end_kind"),
                        "last_turn_end_at": ts_str(_tail.get("last_turn_end_ts")),
                        "last_compaction_ok_at": ts_str(_tail.get("last_compaction_ok_ts"))},
               "counts": c, "kinds": kinds,
               "size_mb": round((extra["size_bytes"] or 0) / 1048576, 1),
               "last_event": ts_str(extra["last_event"][0] if extra["last_event"] else None),
               "last_event_type": (extra["last_event"][1] if extra["last_event"] else None),
               "last_compaction_start": ts_str(extra["last_compaction_start"]),
               "last_compaction_end": ts_str(extra["last_compaction_end"])}
        samples.append(row)
        if kinds:
            flagged.append(row)

    # 仍坏着（窗口外也必须可见）：最后一回合结局是失败类，且之后没有成功回合
    broken = [r for r in samples if r.get("tail")
              and r["tail"].get("last_turn_end_kind") in ("max-tokens", "error")]
    result_extra = {"broken_unrecovered": broken,
                    "broken_note": "这些席位**不在假忙名单里**（窗口内可能没动静），"
                                   "但最后一回合是失败收尾且之后没有成功回合 ⇒ 仍坏着，别把「无假忙」读成「都好了」"}
    result = {**result_extra, "generated_at": datetime.now(TZ).isoformat(timespec="seconds"),
              "window_min": args.window, "checked": len(samples),
              "flagged_count": len(flagged), "flagged": flagged, "samples": samples}

    if not args.no_write and not args.no_classify:
        build_turn_classify(agents, now_ms)

    digest = digest_of(flagged)
    prev = load_prev()
    prev_flags = {r["ag"]: r["kinds"] for r in (prev or {}).get("flagged", [])}
    cur_flags = {r["ag"]: r["kinds"] for r in flagged}
    added = [a for a in cur_flags if a not in prev_flags]
    resolved = [a for a in prev_flags if a not in cur_flags]
    changed_kinds = [a for a in cur_flags if a in prev_flags and cur_flags[a] != prev_flags[a]]
    changed = (prev is None) or (digest != (prev or {}).get("digest")
                                 or added or resolved or changed_kinds)
    result["changed"] = changed
    result["digest"] = digest
    result["diff"] = {"added": added, "resolved": resolved, "kinds_changed": changed_kinds}
    result["prev_generated_at"] = (prev or {}).get("generated_at")

    if not args.no_write:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(result, f, ensure_ascii=False, indent=1)
        with open(STATE, "w", encoding="utf-8") as f:
            json.dump({"generated_at": result["generated_at"], "digest": digest,
                       "flagged": [{"ag": r["ag"], "kinds": r["kinds"]} for r in flagged]},
                      f, ensure_ascii=False, indent=1)
        # VP 2026-11-22 09:4x：连跑两次若状态未变，不动 jsonl（不刷屏）；变化才追加一行
        if changed:
            with open(HIST, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": result["generated_at"], "window_min": args.window,
                                    "changed": True, "diff": result["diff"],
                                    "flagged": [{"ag": r["ag"], "kinds": r["kinds"]} for r in flagged]},
                                   ensure_ascii=False) + "\n")

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
    else:
        print(f"假忙巡检（窗口 {args.window} 分钟，检查 {len(samples)} 个 active 席位）")
        if flagged and not changed:
            print(f"  状态未变（与上轮 {result['prev_generated_at']} 一致）")
        if flagged and changed:
            print(f"  变化：新增 {result['diff']['added'] or '无'}｜恢复 {result['diff']['resolved'] or '无'}"
                  f"｜类别变化 {result['diff']['kinds_changed'] or '无'}")
        if not flagged:
            print("  ✅ 无假忙")
        for r in flagged:
            c = r["counts"]
            print(f"  ⚠ {r['ag']} ({r['session'][:20]}…)  {'/'.join(r['kinds'])}")
            print(f"     回合 start/end/completed = {c['turn_start']}/{c['turn_end']}/{c['turn_completed']}"
                  f" ｜ 有文本产出 = {c['assistant_text']}"
                  f" ｜ 压缩 start/成功/失败 = {c['compaction_start']}/{c['compaction_ok']}/{c['compaction_err']}"
                  f" ｜ 最后事件 {r['last_event']} {r['last_event_type']} ｜ {r['size_mb']}MB")
        # ── 独立列：压缩健康（与「假忙」是两个互不蕴含的事实）──
        # VP 2026-11-22 10:1x：「不在名单 ≠ 好了」的延长 —— 同一席位可以「能出文本」且「压缩恒坏」
        bad_c = [r for r in samples if (r.get("compaction") or {}).get("state", "").startswith(("恒失败", "从未成功"))]
        warn_c = [r for r in samples if (r.get("compaction") or {}).get("state", "").startswith("最近失败")]
        print(f"  压缩健康（全量，非窗口；与上面的假忙名单互不蕴含）")
        if bad_c:
            for r in bad_c:
                print(f"    ✗ {r['ag']}  {r['compaction']['state']}"
                      f" ｜ 最后成功 {r['compaction']['last_ok_at'] or '从未'}")
        if warn_c:
            print(f"    ! 最近一次压缩失败：{', '.join(r['ag'] + '(' + r['compaction']['state'] + ')' for r in warn_c)}")
        if not bad_c and not warn_c:
            print("    ✓ 无「恒失败/最近失败」席位")
        print("    说明：能出文本 ≠ 压缩正常；掉出假忙名单的主因是尾回合 completed，不代表压缩问题消失")
    return 3 if flagged else 0


# ───────────────────────── 自检（合成事件，不依赖真实会话） ─────────────────────────
def self_test():
    now = int(datetime.now(TZ).timestamp() * 1000)
    W = 30
    min_ms = 60 * 1000

    def ev(mins_ago, ty, data=None):
        return (now - int(mins_ago * min_ms), ty, data or {})

    cases = [
        ("正例·chenfangjin 形态：有 completed 回合但压缩全失败",
         [ev(9, "turn/start"), ev(9, "compaction/start"), ev(8, "compaction/end", {"error": "truncated at the token cap"}),
          ev(7, "turn/start"), ev(6, "compaction/start"), ev(5, "compaction/end", {"error": "truncated at the token cap"}),
          ev(5, "assistant/message", {"message": {"content": [{"type": "text", "text": "BACKEND_OK"}]}}),
          ev(5, "turn/end", {"reason": {"kind": "completed"}})],
         {"compaction_never_ok"}),
        ("反例·chenfangxian 形态：干净完成、无压缩失败",
         [ev(4, "turn/start"), ev(3, "assistant/message", {"message": {"content": [{"type": "text", "text": "OK"}]}}),
          ev(3, "turn/end", {"reason": {"kind": "completed"}})],
         set()),
        ("正例·chenfangsi 形态：回合撞 max-tokens、输出 1 token、压缩全失败 ⇒ context_full",
         [ev(12, "turn/start"), ev(12, "request/context", {"contextWindow": 262144}),
          ev(11, "compaction/start"), ev(10, "compaction/end", {"error": "truncated"}),
          ev(9, "assistant/message", {"usage": {"inputTokens": 505981, "outputTokens": 1},
                                      "message": {"content": [{"type": "reasoning", "text": "First"}]}}),
          ev(9, "turn/end", {"reason": {"kind": "max-tokens"}})],
         {"no_completed_turn", "no_text_output", "compaction_never_ok", "turn_failed_context_full"}),
        ("反例·窗口内只有 model/selection（空闲，不算假忙）", [ev(20, "model/selection", {})], set()),
        ("正例·输入占满窗口（input ≥99% window）⇒ context_full",
         [ev(9, "turn/start"), ev(9, "request/context", {"contextWindow": 262144}),
          ev(8, "assistant/message", {"usage": {"inputTokens": 261000, "outputTokens": 40},
                                      "message": {"content": [{"type": "text", "text": "半句"}]}}),
          ev(8, "turn/end", {"reason": {"kind": "max-tokens"}})],
         {"no_completed_turn", "turn_failed_context_full"}),
        ("正例·答案真的写太长（输出 9000 tokens）⇒ max_tokens，不能归 context_full",
         [ev(9, "turn/start"), ev(9, "request/context", {"contextWindow": 1000000}),
          ev(8, "assistant/message", {"usage": {"inputTokens": 12000, "outputTokens": 9000},
                                      "message": {"content": [{"type": "text", "text": "长答案……"}]}}),
          ev(8, "turn/end", {"reason": {"kind": "max-tokens"}})],
         {"no_completed_turn", "turn_failed_max_tokens"}),
        ("正例·回合以 error 收尾",
         [ev(9, "turn/start"), ev(8, "assistant/message", {"message": {"content": [{"type": "reasoning", "text": "x"}]}}),
          ev(8, "turn/end", {"reason": {"kind": "error"}})],
         {"no_completed_turn", "no_text_output", "turn_failed_error"}),
        ("正例·回合开了 15 分钟还没结束、也没有任何文本（超过宽限）",
         [ev(15, "turn/start")], {"turn_open"}),
        ("反例·回合刚开始 2 分钟（在飞，不算假忙）",
         [ev(2, "turn/start")], set()),
        ("反例·回合跑了 25 分钟但已经吐出文本（在干活，不算假忙）",
         [ev(30, "turn/start"), ev(5, "assistant/message",
                                   {"message": {"content": [{"type": "text", "text": "正在核"}]}})],
         set()),
        ("正例·压缩有 start 无 end（卡在半路）",
         # 有 start 无 end ⇒ compaction_open；同时窗口内成功次数=0 ⇒ 必然也带 compaction_never_ok（不互斥）
         [ev(30, "turn/start"), ev(25, "compaction/start")],
         {"compaction_open", "turn_open"}),
        # 9 压缩在跑且 plan 自报 estSlotSeconds 还没到 ⇒ compaction_running_eta（不是假忙，是"真被占着"）
        ("正例·压缩刚起 1 分钟、计划占 9 分钟 ⇒ 可见：预计还剩 8 分多钟",
         [ev(1, "compaction/start"),
          ev(1, "compaction/sharded",
             {"kind": "plan", "shards": 3, "estSlotSeconds": 530, "callMedianSeconds": 176.9})],
         {"compaction_running_eta"}),
        ("反例·计划占用已过（est 530s，但压缩起了 25 分钟）⇒ 不再报 ETA，只留 compaction_open",
         [ev(30, "turn/start"), ev(25, "compaction/start"),
          ev(25, "compaction/sharded",
             {"kind": "plan", "shards": 3, "estSlotSeconds": 530, "callMedianSeconds": 176.9})],
         {"compaction_open", "turn_open"}),
    ]
    ok = True
    for name, events, expect in cases:
        c, kinds, _le, _lcs, _lce = analyze_events(events, W, now)
        got = set(kinds)
        passed = (got == set(expect)) if isinstance(expect, set) else (got == {expect})
        ok = ok and passed
        print(("  ✅ " if passed else "  ❌ ") + name + f"  期望 {sorted(expect)} 得到 {sorted(got)}")
    print("自检 " + ("通过" if ok else "失败"))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
