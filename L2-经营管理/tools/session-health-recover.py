#!/usr/bin/env python3
"""会话级健康巡检 + 自动恢复（陈小九 2026-11-19）
背景：27B 单槽+长上下文下，会话可能「悬空 turn」或「每轮 400」而服务本身健康，
      单纯看 proxy/kv-lanes 指标的体检查不出来（总裁 2026-11-19 手工恢复过两次）。
本脚本 0-token 运行（systemd timer 每 5 分钟），只做两件事：
  ① 找出「悬空 turn > DANGLING_ALERT_MIN」或「最后一轮 error 且无后续 > ERROR_MIN」的会话
  ② 对每个会话限频投一条恢复指令（走 session-mail，由批量派发器合并投递）
所有动作落 reports/evidence/session-recovery.jsonl。
"""
import json, os, re, subprocess, sys, time, glob, zstandard

ROOT = "/home/cx/dptest"
MAIL = os.path.expanduser("~/.dsh-02/storages/session-mail")
STATE = os.path.join(ROOT, "reports/monitor/session-recover-state.json")
LOG = os.path.join(ROOT, "reports/evidence/session-recovery.jsonl")
DANGLING_ALERT_MIN = float(os.environ.get("RECOVER_DANGLING_ALERT_MIN", "60"))  # 只告警不恢复
ERROR_MIN = float(os.environ.get("RECOVER_ERROR_MIN", "10"))
COOLDOWN_MIN = float(os.environ.get("RECOVER_COOLDOWN_MIN", "30"))

def load_state():
    try:
        return json.load(open(STATE, encoding="utf-8"))
    except Exception:
        return {}

def save_state(s):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(s, open(STATE, "w", encoding="utf-8"))

TAIL_BYTES = int(os.environ.get("RECOVER_TAIL_BYTES", str(4 << 20)))  # 只保留解压后的尾部 4MiB

def tail_records(path, n=400):
    """只读会话日志尾部（有界内存）。

    2026-11-19 事故：旧实现 d.stream_reader(f).read() 把整个会话一次性解压进内存，
    最大会话解压后 802MB，27 个会话 × 每 5 分钟 = 数 GB 峰值 ⇒ 触发内存压力 ⇒
    DSH（peak 7.1G）SIGABRT，13:00–14:31 崩溃 10 次。必须改成流式读尾部。
    """
    try:
        d = zstandard.ZstdDecompressor()
        buf = b""
        with open(path, "rb") as f:
            reader = d.stream_reader(f)
            while True:
                chunk = reader.read(1 << 20)
                if not chunk:
                    break
                buf += chunk
                if len(buf) > TAIL_BYTES * 2:      # 滚动丢弃，内存恒定
                    buf = buf[-TAIL_BYTES:]
        buf = buf[-TAIL_BYTES:]
        lines = [l for l in buf.decode("utf-8", "ignore").split("\n") if l.strip()]
        return lines[-n:]
    except Exception:
        return []

def analyse(path):
    """返回 (问题类型, 细节) 或 (None, None)"""
    lines = tail_records(path)
    if not lines:
        return None, None
    last_start = last_end = None
    last_kind = None
    last_error = ""
    exceed = 0
    for l in lines:
        try:
            o = json.loads(l)
        except Exception:
            if "exceed_context_size_error" in l:
                exceed += 1
            continue
        t = (o.get("time") or 0) / 1000
        ty = o.get("type") or ""
        if ty == "turn/start":
            last_start = t
        elif ty == "turn/end":
            last_end = t
            _r = ((o.get("data") or {}).get("reason") or {})
            last_kind = _r.get("kind")
            _e = _r.get("error")
            last_error = str(_e) if _e else ""
        if "exceed_context_size_error" in l:
            exceed += 1
    now = time.time()
    # 2026-11-19 总裁纠正：**「还在等」≠「报错停止」**。
    # 悬空 turn 可能只是在等 27B 排队（单槽 + 长上下文，等几分钟很正常）⇒ 只记录，不恢复。
    # 只有「turn/end kind=error（显式报错后停下）」才是故障 ⇒ 才做恢复。
    if last_start and (not last_end or last_start > last_end):
        mins = (now - last_start) / 60
        if mins > DANGLING_ALERT_MIN:      # 默认 60 分钟才算异常，仅告警不投递
            return "dangling_slow", {"minutes": round(mins, 1), "exceed_hits": exceed}
        return None, None                  # 正常等待，不干预
    if last_end and last_kind == "error":
        mins = (now - last_end) / 60
        if mins > ERROR_MIN:
            return "error_stalled", {"minutes": round(mins, 1), "exceed_hits": exceed,
                                     "error": last_error[:200]}
    return None, None

def recover(sid, why, detail):
    """投一条恢复指令到该会话信箱（由派发器合并投递，1 轮）"""
    os.makedirs(MAIL, exist_ok=True)
    rec = {
        "id": "auto-recover-%s-%d" % (sid[8:16], int(time.time())),
        "from": "chenxiaojiu(auto)",
        "to": sid,
        "text": "【自动恢复】检测到本会话%s（%s）。请只回一句「已恢复」，不要执行其它任务。"
                % ("turn 悬空" if why == "dangling_turn" else "上一轮以错误结束", detail),
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "tag": "auto-recover",
    }
    with open(os.path.join(MAIL, sid + ".jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

def main():
    import _cli
    _cli.parse_args(prog="tools/session-health-recover.py", description="DSH 会话健康恢复（timer 驱动）")
    state = load_state()
    now = time.time()
    checked = actions = 0
    for p in glob.glob(os.path.expanduser("~/.dsh-02/sessions/*/*/session.v4.jsonl.zstd")):
        try:
            if now - os.path.getmtime(p) > 86400:
                continue
        except OSError:
            continue
        sid = os.path.basename(os.path.dirname(p))
        if not re.fullmatch(r"session-[0-9a-f-]{36}", sid):
            continue
        checked += 1
        why, detail = analyse(p)
        if not why:
            continue
        if why == "dangling_slow":
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "session": sid,
                                    "why": why, "detail": detail, "action": "alert-only"},
                                   ensure_ascii=False) + "\n")
            continue
        last = float(state.get(sid) or 0)
        if (now - last) / 60 < COOLDOWN_MIN:
            continue
        try:
            recover(sid, why, detail)
            state[sid] = now
            actions += 1
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "session": sid,
                                    "why": why, "detail": detail, "action": "sent-recover"},
                                   ensure_ascii=False) + "\n")
        except Exception as e:
            with open(LOG, "a", encoding="utf-8") as f:
                f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "session": sid,
                                    "why": why, "error": str(e)[:200]}, ensure_ascii=False) + "\n")
    save_state(state)
    print(f"[session-recover] checked={checked} recovered={actions} "
          f"(dangling>{DANGLING_ALERT_MIN}m / error>{ERROR_MIN}m, cooldown {COOLDOWN_MIN}m)")
    return 0

if __name__ == "__main__":
    sys.exit(main())
