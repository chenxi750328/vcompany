#!/usr/bin/env python3
"""decide-server.py —— URL 按钮的决策落地服务（绕开"卡片回调"权限）

原理：飞书卡片的按钮可以用 **url**（点开一个网页）而不是回调（callback）。
      本服务监听 127.0.0.1:3082，由 ECS nginx（/decide/）+ SSH 反向隧道暴露到公网。
      点按钮 → 浏览器打开 https://auth.agent-jianghu.online/decide?d=<id>&v=<key>&t=<token>
      → 本服务校验 → 写一条会话信箱记录投给 陈小九-DP（与我收到 IM 消息同一路径）
      → 返回一个"已记录"的小页面。

安全：URL 带一次性 token（decide.json 0600）；d/v 必须命中 pending-decision.json 里的合法选项。
"""
from __future__ import annotations

import datetime
import json
import pathlib
import random
import string
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CONF = pathlib.Path("/home/cx/.config/feishu-bridge/decide.json")
PENDING = pathlib.Path("/home/cx/.config/feishu-bridge/pending-decision.json")
MAILBOX = pathlib.Path("/home/cx/.dsh-02/storages/session-mail")
TARGET = "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"   # 陈小九-DP
LOG = pathlib.Path("/home/cx/dptest/reports/decide.log")
AUDIT = pathlib.Path("/home/cx/dptest/reports/decide-audit.jsonl")
PORT = 3085   # 3082 被占用（node 服务）
TTL_SEC = 6 * 3600  # 一次性 token 有效期


def audit(rec: dict) -> None:
    rec.setdefault("ts", datetime.datetime.now().isoformat())
    AUDIT.parent.mkdir(parents=True, exist_ok=True)
    with open(AUDIT, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


def log(msg: str) -> None:
    line = f"[{datetime.datetime.now():%F %T}] {msg}"
    print(line, flush=True)
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except Exception:
        pass


def token() -> str:
    """静态 token 现在只作为「签发一次性 token」的管理凭据，不能再直接执行决策。"""
    if not CONF.exists():
        CONF.parent.mkdir(parents=True, exist_ok=True)
        tok = "".join(random.choices(string.ascii_lowercase + string.digits, k=24))
        CONF.write_text(json.dumps({"token": tok, "issued": {}}, indent=2), encoding="utf-8")
        CONF.chmod(0o600)
    cfg = json.loads(CONF.read_text(encoding="utf-8"))
    if "issued" not in cfg:
        cfg["issued"] = {}
        CONF.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        CONF.chmod(0o600)
    # 复算落格（缺口四残余风险 2026-10-10 00:50）：管理凭据仍是单一静态 token。
    # 落格：独立 admin_token（32 位，可轮换），静态 token 只用于旧链接的 410 识别。
    if not cfg.get("admin_token"):
        cfg["admin_token"] = "".join(random.choices(string.ascii_lowercase + string.digits, k=32))
        cfg["admin_token_set_at"] = datetime.datetime.now().isoformat()
        CONF.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
        CONF.chmod(0o600)
    return cfg["token"]


def admin_token() -> str:
    cfg = json.loads(CONF.read_text(encoding="utf-8"))
    return cfg.get("admin_token") or cfg.get("token") or ""


def issue_token(d: str, v: str) -> str:
    cfg = json.loads(CONF.read_text(encoding="utf-8"))
    tid = "".join(random.choices(string.ascii_lowercase + string.digits, k=16))
    cfg["issued"][tid] = {
        "d": d, "v": v,
        "issued_at": datetime.datetime.now().isoformat(),
        "expires_at": (datetime.datetime.now() + datetime.timedelta(seconds=TTL_SEC)).isoformat(),
        "used": False,
    }
    CONF.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    CONF.chmod(0o600)
    return tid


def consume_token(tid: str, d: str, v: str) -> tuple[bool, str]:
    cfg = json.loads(CONF.read_text(encoding="utf-8"))
    rec = cfg.get("issued", {}).get(tid)
    if not rec:
        return False, "token 未签发"
    if rec.get("used"):
        return False, "token 已使用（一次性）"
    if rec.get("expires_at") and datetime.datetime.fromisoformat(rec["expires_at"]) < datetime.datetime.now():
        return False, "token 已过期"
    if rec.get("d") != d or rec.get("v").upper() != v.upper():
        return False, "token 与决策/选项不匹配"
    rec["used"] = True
    rec["used_at"] = datetime.datetime.now().isoformat()
    cfg["issued"][tid] = rec
    CONF.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    CONF.chmod(0o600)
    return True, "ok"


def valid_option(d: str, v: str) -> tuple[bool, str]:
    try:
        p = json.loads(PENDING.read_text(encoding="utf-8"))
    except Exception:
        return False, "无待决清单"
    for dec in p.get("decisions", []):
        if dec.get("id") == d:
            for k, meaning in (dec.get("options") or {}).items():
                if k.upper() == v.upper():
                    return True, f"{dec.get('ask')} → {k}：{meaning}"
    return False, f"未匹配待决项 {d}={v}"


def deliver(text: str) -> None:
    import uuid
    MAILBOX.mkdir(parents=True, exist_ok=True)
    rec = {"id": str(uuid.uuid4()), "from": "feishu:decision", "to": TARGET, "text": text,
           "ts": datetime.datetime.now(datetime.timezone.utc).isoformat(), "tag": "decision"}
    with open(MAILBOX / f"{TARGET}.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")


PAGE = """<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
body{{font:16px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;margin:0;padding:28px;
background:#0f1115;color:#e8eaed}} .card{{max-width:520px;margin:6vh auto;background:#171a21;border-radius:14px;
padding:22px 20px;box-shadow:0 6px 24px #0006}} .ok{{color:#4ade80}} .bad{{color:#f87171}}
code{{background:#0b0d11;padding:2px 6px;border-radius:6px;color:#93c5fd}} h1{{font-size:19px;margin:0 0 10px}}
p{{margin:8px 0;color:#c3c7cf}} .small{{color:#8b9099;font-size:13px;margin-top:14px}}</style></head>
<body><div class="card"><h1 class="{cls}">{title}</h1>{body}
<p class="small">陈小九 · DSH 决策通道 · {ts}</p></div></body></html>"""


class H(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        u = urllib.parse.urlparse(self.path)
        if u.path != "/api/token/issue":
            return self._send(404, "not found", "", "bad")
        try:
            n = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        except Exception:
            return self._send(400, "bad json", "", "bad")
        admin = str(body.get("admin_token") or "")
        if admin != admin_token():
            audit({"event": "issue_denied", "reason": "admin_token 不匹配"})
            return self._send(403, "无签发权限", "管理凭据不正确。", "bad")
        d, v = str(body.get("d") or ""), str(body.get("v") or "")
        ok, desc = valid_option(d, v)
        if not ok:
            audit({"event": "issue_denied", "reason": desc, "d": d, "v": v})
            return self._send(400, "未识别的决策项", desc, "bad")
        tid = issue_token(d, v)
        audit({"event": "issue", "token_id": tid, "d": d, "v": v})
        return self._json(200, {"ok": True, "token": tid, "url": f"/decide?d={d}&v={v}&t={tid}"})

    def _json(self, code: int, obj: dict):
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlparse(self.path)
        q = urllib.parse.parse_qs(u.query)
        d, v, t = (q.get("d") or [""])[0], (q.get("v") or [""])[0], (q.get("t") or [""])[0]
        if t and t == token():
            audit({"event": "legacy_static_token", "d": d, "v": v, "result": "410"})
            log("拒绝：静态 token 已废弃（缺口四加固）")
            return self._send(410, "静态 token 已废弃",
                             "静态 token 不再执行决策。请通过 <code>POST /api/token/issue</code> 签发一次性 token。", "bad")
        ok, why = consume_token(t, d, v)
        if not ok:
            audit({"event": "decision_denied", "token_id": t, "d": d, "v": v, "reason": why, "result": "403"})
            log(f"拒绝：token 校验失败 {why} path={self.path[:80]}")
            return self._send(403, "无效链接", f"该链接的令牌不正确或已失效：{why}。", "bad")
        ok2, desc = valid_option(d, v)
        if not ok2:
            audit({"event": "decision_denied", "token_id": t, "d": d, "v": v, "reason": desc, "result": "400"})
            log(f"拒绝：{d}={v} {desc}")
            return self._send(400, "未识别的选项", desc, "bad")
        # 判别真实点击 vs 本机自测：nginx 会带 X-Real-IP（真实来访者的公网 IP）；本机 curl 直连无该头；ECS 自测为 127.0.0.1
        real_ip = self.headers.get("X-Real-IP", "")
        is_test = (not real_ip) or real_ip in ("127.0.0.1", "::1")
        tag = "【自测·勿当真】" if is_test else "【决策·URL按钮】"
        src = "本机/ECS 自测" if is_test else f"飞书卡片按钮，来自 {real_ip}"
        text = f"{tag}{desc}（来源：{src}，{datetime.datetime.now():%F %T}）"
        if is_test:
            # 测试注入不进真源、不投递（避免占用总裁会话与 token；同 CCB 的 _test/ 规则）
            pathlib.Path("/home/cx/dptest/reports/decide-selftest.jsonl").parent.mkdir(parents=True, exist_ok=True)
            with open("/home/cx/dptest/reports/decide-selftest.jsonl", "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": datetime.datetime.now().isoformat(), "d": d, "v": v, "desc": desc},
                                    ensure_ascii=False) + "\n")
            log(f"自测请求未投递（只落 reports/decide-selftest.jsonl）：{d}={v}")
            return self._send(200, "已记录（自测）", f"<p>{desc}</p><p>本机/ECS 自测：<b>不投递到会话</b>，只写自测台账。</p>", "ok")
        deliver(text)
        log("已记录并投递(" + ("自测" if is_test else "真实") + f")：{d}={v} → {desc}")
        self._send(200, "✅ 已记录", f"<p>{desc}</p><p>已投递给 <code>陈小九-DP</code>，它会立即开始执行。</p>", "ok")

    def _send(self, code: int, title: str, body: str, cls: str):
        html = PAGE.format(title=title, body=body, cls=cls, ts=f"{datetime.datetime.now():%F %T}")
        b = html.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    token()          # 首次运行生成 token
    log(f"decide-server 启动 :{PORT}（token 已就绪）")
    ThreadingHTTPServer(("127.0.0.1", PORT), H).serve_forever()
