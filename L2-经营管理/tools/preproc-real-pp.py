#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真 PP（Preprocessing）—— 零模型规则引擎（设计 §9-P1 / SR-05~SR-11 / SR-14）。

职责（机械，零 LLM，零模型，RSS ≤100 MB）：
- 读 reports/patrol-trigger.json → 规则判级（R1 high / R9 mid / R3 low）
- 发 [PP] 行给 Main inbox（HTTP RPC，复用 cerebellum.py notify 机制）
- 写心跳 reports/preproc-heartbeat.json + session reports/preproc-session.json
- 审计日志 reports/cere-preproc.log（JSONL，12 字段）

红线：
- 零模型：禁 http 到 11434/8093、禁 import ollama/openai（SR-10/SR-11）
- 输入只 3 类：recent.md / cerebellum.log / patrol-trigger.json（SR-05）
- 禁读 session-*.jsonl*（SR-05）
- 不申请模型槽位（SR-10）

用法：
  python3 tools/preproc-real-pp.py --once          # 单次判定+发送+心跳（path unit 触发）
  python3 tools/preproc-real-pp.py --interval 30   # 常驻（每 30s 判定+心跳）
  python3 tools/preproc-real-pp.py --status        # 打印当前心跳状态
  后台常驻：nohup python3 tools/preproc-real-pp.py --interval 30 > reports/preproc-real-pp.out 2>&1 &
"""

import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.parse
from datetime import datetime, timezone

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.environ.get("DPT_ROOT") or "/home/cx/dptest"
TRIGGER = os.path.join(ROOT, "reports", "patrol-trigger.json")
HB = os.path.join(ROOT, "reports", "preproc-heartbeat.json")
SES = os.path.join(ROOT, "reports", "preproc-session.json")
LOG = os.path.join(ROOT, "reports", "cere-preproc.log")
CB_STATE = os.path.join(ROOT, "reports", "cerebellum-state.json")

PRE_SESSION = "PRE_SESSION"
VP_SESSION = "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6"
HOST, PORT = "127.0.0.1", 3081
WEB_LOG = os.path.expanduser("~/.dsh-02/web.log")

# ---- 规则表（设计 §Q1 / SR-07）----
RULES = [
    {"id": "R1", "when": {"kind_in": ["patrol-trigger"], "keyword_any": ["FAIL", "待裁", "退回", "预算"]}, "level": "high"},
    {"id": "R2", "when": {"src_in": ["cog-patrol"], "todo_top_same_scope": True}, "level": "high"},
    {"id": "R3", "when": {"kind_in": ["heartbeat", "env-scan"]}, "level": "low"},
    {"id": "R9", "when": {}, "level": "mid"},
]


def _atomic_write_json(path, obj):
    """原子写 JSON（tmp + rename），避免 CB 读到半截文件。"""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp.%d" % os.getpid()
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def _log_line(event, **extra):
    line = {"ts": int(time.time()), "event": event, "pid": os.getpid(), "session": PRE_SESSION}
    line.update(extra)
    d = os.path.dirname(LOG)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(line, ensure_ascii=False) + "\n")


def _now_iso():
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


# ---- 规则判级（SR-07 / SR-08）----
def judge_level(trigger_data, kind="patrol-trigger"):
    """规则判级：R1 high / R2 high / R3 low / R9 mid（兜底）。
    返回 (level, rule_id, evidence)。"""
    text = json.dumps(trigger_data, ensure_ascii=False) if isinstance(trigger_data, dict) else str(trigger_data)

    for rule in RULES:
        if rule["id"] == "R9":
            continue  # R9 是兜底，最后处理
        when = rule["when"]
        matched = True
        evidence = []

        # kind_in
        if "kind_in" in when and kind not in when["kind_in"]:
            matched = False
        # keyword_any
        if matched and "keyword_any" in when:
            hits = [kw for kw in when["keyword_any"] if kw in text]
            if not hits:
                matched = False
            else:
                evidence.append({"file": "reports/patrol-trigger.json", "keywords": hits})
        # src_in
        if matched and "src_in" in when:
            src = trigger_data.get("src", "") if isinstance(trigger_data, dict) else ""
            if src not in when["src_in"]:
                matched = False
        # todo_top_same_scope
        if matched and "todo_top_same_scope" in when and when["todo_top_same_scope"]:
            # 简化：检查是否有 open_annotations 或 delta（TODO 顶部同 scope）
            if isinstance(trigger_data, dict):
                if not trigger_data.get("open_annotations") and not trigger_data.get("delta"):
                    matched = False

        if matched:
            return rule["level"], rule["id"], evidence

    # R9 兜底
    return "mid", "R9", []


def _build_pp_line(level, rule_id, trigger_data):
    """SR-08 汇报格式：[PP] {level} {event_id} {一句话} ≤200 字。"""
    event_id = "patrol-trigger#%s" % (trigger_data.get("ts", "?")[:19] if isinstance(trigger_data, dict) else "?")
    delta = trigger_data.get("delta", {}) if isinstance(trigger_data, dict) else {}
    summary = "巡检 patrol: delta=%s" % json.dumps(delta, ensure_ascii=False, sort_keys=True) if delta else "巡检 patrol: 无 delta"
    line = "[PP] %s %s %s (rule=%s)" % (level, event_id, summary, rule_id)
    return line[:200]


# ---- 发 Main inbox（复用 cerebellum.py notify 机制）----
def _get_cookie():
    """从 cerebellum-state.json 读 cookie（CB 每 tick 刷新）。"""
    try:
        with open(CB_STATE, encoding="utf-8") as f:
            st = json.load(f)
        return st.get("cookie")
    except Exception:
        return None


def _get_launch_token():
    """从 dsh web 启动日志取最后一个 ?token=。"""
    try:
        with open(WEB_LOG, encoding="utf-8", errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    matches = list(re.finditer(r"\?token=([A-Za-z0-9_\-]+)", text))
    return matches[-1].group(1) if matches else None


def _exchange_cookie(token):
    """GET /?token= → 303 + Set-Cookie。"""
    conn = http.client.HTTPConnection(HOST, PORT, timeout=10)
    try:
        conn.request("GET", "/?token=" + urllib.parse.quote(token, safe=""))
        resp = conn.getresponse()
        sc = resp.getheader("Set-Cookie") or ""
        resp.read()
    finally:
        conn.close()
    if resp.status not in (302, 303, 307) or "=" not in sc:
        return None
    return sc.split(";", 1)[0].strip()


def _http_post_json(path, body, cookie):
    conn = http.client.HTTPConnection(HOST, PORT, timeout=15)
    try:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {"content-type": "application/json"}
        if cookie:
            headers["cookie"] = cookie
        conn.request("POST", path, body=data, headers=headers)
        resp = conn.getresponse()
        payload = resp.read().decode("utf-8", "replace")
        code = resp.status
    finally:
        conn.close()
    return code, payload


def notify_main(line):
    """发 [PP] 行给 Main inbox（queue 模式）。返回 (ok, detail)。"""
    cookie = _get_cookie()

    def do_send(ck):
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        return _http_post_json(
            "/api/session/prompt",
            {
                "type": "client-request",
                "rpcId": "pp-%s" % ts,
                "method": "session/prompt",
                "payload": {"args": {"request": {
                    "requestId": "pp-%s" % ts,
                    "sessionId": VP_SESSION,
                    "mode": "queue",
                    "content": [{"type": "text", "text": line}],
                    "clientTimeZone": "Asia/Shanghai",
                }}},
            },
            ck,
        )

    status, body = do_send(cookie)
    if status == 401:
        token = _get_launch_token()
        if not token:
            return False, "401 且无启动 token"
        new_cookie = _exchange_cookie(token)
        if not new_cookie:
            return False, "401 且 cookie 重换失败"
        status, body = do_send(new_cookie)
    ok = status == 200 and '"accepted":true' in body.replace(" ", "")
    return ok, ("HTTP %s %s" % (status, body[:200]))


def write_heartbeat(batch_id=None, level="mid", level_seq=1, status="READY"):
    """SR-03 心跳：{ts, status, batch_id, level_seq, session, pid}。"""
    ts = int(time.time())
    hb = {
        "ts": ts,
        "status": status,
        "batch_id": batch_id or ("real-batch-%d" % ts),
        "level_seq": level_seq,
        "session": PRE_SESSION,
        "pid": os.getpid(),
        "level": level,
    }
    _atomic_write_json(HB, hb)
    ses = {
        "session": PRE_SESSION,
        "pid": os.getpid(),
        "started_at": int(time.time()),
        "status": status,
    }
    _atomic_write_json(SES, ses)
    return ts


def run_once():
    """单次判定+发送+心跳（path unit 触发）。"""
    t0 = time.time()
    batch_id = "B-%s" % datetime.now().strftime("%Y%m%dT%H%M%S")

    # 1. 读触发文件
    try:
        with open(TRIGGER, encoding="utf-8") as f:
            trigger_data = json.load(f)
    except Exception as e:
        _log_line("run_once", outcome="error", error=str(e))
        write_heartbeat(batch_id=batch_id, level="mid", status="READY")
        return 0

    # 2. 规则判级（kind 从 trigger data 推断，默认 patrol-trigger）
    kind = trigger_data.get("kind", "patrol-trigger") if isinstance(trigger_data, dict) else "patrol-trigger"
    level, rule_id, evidence = judge_level(trigger_data, kind=kind)

    # 3. 构建 [PP] 行
    pp_line = _build_pp_line(level, rule_id, trigger_data)
    text_hash = hashlib.sha256(pp_line.encode("utf-8")).hexdigest()[:16]

    # 4. 发 Main inbox（仅 high/mid，low 不发）
    outcome = "notified_main" if level in ("high", "mid") else "skipped_low"
    if level in ("high", "mid"):
        ok, detail = notify_main(pp_line)
        if not ok:
            outcome = "notify_fail"
    else:
        detail = "low 级不发 Main（设计：宁多醒不漏事，low 仅记录）"

    # 5. 写心跳
    write_heartbeat(batch_id=batch_id, level=level, status="READY")

    # 6. 审计日志（SR-14，12 字段）
    latency_ms = int((time.time() - t0) * 1000)
    _log_line(
        "run_once",
        batch_id=batch_id,
        event_ids=["patrol-trigger#%s" % str(trigger_data.get("ts", "?"))[:19]],
        level=level,
        rule=rule_id,
        evidence=evidence,
        todo_top="?",
        model="none",
        ctx_tokens=0,
        latency_ms=latency_ms,
        outcome=outcome,
        notified_text_hash=text_hash if outcome == "notified_main" else None,
        notify_detail=detail,
    )

    print("real-pp run_once: level=%s rule=%s outcome=%s latency=%dms" % (level, rule_id, outcome, latency_ms))
    return 0


def main():
    ap = _UP(description="真 PP（零模型规则引擎，P1）")
    ap.add_argument("--interval", type=int, default=30, help="心跳间隔秒（默认 30）")
    ap.add_argument("--once", action="store_true", help="单次判定+发送+心跳后退出（path unit 用）")
    ap.add_argument("--status", action="store_true", help="打印当前心跳状态")
    args = ap.parse_args()

    if args.status:
        try:
            with open(HB, encoding="utf-8") as f:
                hb = json.load(f)
            age = int(time.time()) - int(hb.get("ts", 0))
            print(json.dumps({"ok": True, "heartbeat": hb, "age_sec": age}, ensure_ascii=False))
        except Exception as e:
            print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        return 0

    if args.once:
        return run_once()

    # 常驻：每 interval 秒判定+心跳
    print("preproc-real-pp started pid=%d interval=%ds" % (os.getpid(), args.interval), flush=True)
    seq = 1
    try:
        while True:
            run_once()
            seq += 1
            time.sleep(args.interval)
    except KeyboardInterrupt:
        _log_line("shutdown")
        return 0


if __name__ == "__main__":
    sys.exit(main())
