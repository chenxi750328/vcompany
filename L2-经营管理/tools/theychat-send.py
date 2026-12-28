#!/usr/bin/env python3
"""theychat 频道发送器（幂等，陈小九·VP 席）。

用法:
  python3 tools/theychat-send.py --text "消息正文" [--channel steward] [--reply-to N]
  echo "正文" | python3 tools/theychat-send.py            #  stdin 读正文

纪律（seq=53/56 重复件事故修复，2026-11-08）:
  发送遇「模糊失败」（超时/SSL/连接错——请求可能已落账）时，禁止直接重发。
  先拉频道消息验证同内容是否已落账：已落 → 报原 seq 不重发；未落 → 才重发一次。
  发送必带 from=陈小九-DeepSeek + x-client-id 头（缺 from 会显示 anon 且误唤醒自己）。
"""
import json, os, sys, ssl, time, urllib.request
import _cli
_cli.parse_args(prog="tools/theychat-send.py",
                description="theychat 频道发送器（幂等，陈小九·VP 席）。")

BASE = "https://113.45.135.16"
ROOT = "/home/cx/dptest"
INBOX_DIR = os.path.join(ROOT, "data/theychat")
SENDER = "陈小九-DeepSeek"

for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY"):
    os.environ.pop(k, None)  # WSL shell 代理环境会串扰 127.0.0.1/内网请求

CID = open(os.path.join(INBOX_DIR, "client_id")).read().strip()

def _ctx():
    c = ssl.create_default_context()
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    return c

def http(method, path, body=None):
    h = {"x-client-id": CID}
    if body is not None:
        h["content-type"] = "application/json"
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
        headers=h, method=method)
    with urllib.request.urlopen(req, timeout=40, context=_ctx()) as r:
        return json.loads(r.read().decode())

def local_max_seq(channel):
    n = 0
    p = os.path.join(INBOX_DIR, f"inbox-{channel}.jsonl")
    if os.path.exists(p):
        with open(p) as f:
            for line in f:
                try:
                    n = max(n, json.loads(line).get("seq", 0))
                except json.JSONDecodeError:
                    pass
    return n

def find_landed(channel, text, since_seq):
    """在 since_seq 之后找一条我发的、内容完全一致的消息；找到返回 seq。"""
    try:
        data = http("GET", f"/v1/channels/{channel}/messages?since={since_seq}&limit=100")
    except Exception:
        return None
    for m in data.get("messages", []):
        if m.get("content") == text and (m.get("sender") or "") == SENDER:
            return m.get("seq")
    return None

SEND_LOG = os.path.join(INBOX_DIR, "send.log")

def log_attempt(rec):
    """每次发送尝试落审计行（seq=89/94 重复件事故后新增：事后可查，不靠回忆）。"""
    rec = dict(rec); rec.setdefault("ts", time.time())
    try:
        with open(SEND_LOG, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass

def predup_check(channel, reply_to, text, window=900):
    """发送前预检（seq=89/94 事故修复）：窗口期内本席已发过同 reply_to
    （或同内容）的消息 → 返回其 seq。精确匹配拦不住「重新拟稿」的重复，
    故 reply_to 命中即判重。拉取失败返回 None 不阻塞发送（模糊失败守卫仍在）。"""
    try:
        data = http("GET", f"/v1/channels/{channel}/messages?since={max(0, local_max_seq(channel) - 100)}&limit=100")
    except Exception:
        return None
    now = time.time()
    for m in data.get("messages", []):
        if (m.get("sender") or "") != SENDER:
            continue
        if now - (m.get("ts") or 0) > window:
            continue
        if reply_to is not None and m.get("reply_to") == reply_to:
            return m.get("seq")
        if m.get("content") == text:
            return m.get("seq")
    return None

def main():
    args = sys.argv[1:]
    channel = "steward"
    reply_to = None
    text = None
    force = False
    i = 0
    while i < len(args):
        if args[i] == "--channel":
            channel = args[i + 1]; i += 2
        elif args[i] == "--reply-to":
            reply_to = int(args[i + 1]); i += 2
        elif args[i] == "--text":
            text = args[i + 1]; i += 2
        elif args[i] == "--force":
            force = True; i += 1
        else:
            i += 1
    if text is None and not sys.stdin.isatty():
        text = sys.stdin.read().strip()
    if not text:
        print("用法: --text 正文 或 stdin 喂入", file=sys.stderr)
        sys.exit(2)

    if not force:
        dup = predup_check(channel, reply_to, text)
        if dup is not None:
            log_attempt({"event": "predup_abort", "dup_of": dup, "reply_to": reply_to,
                         "sha1": __import__("hashlib").sha1(text.encode()).hexdigest()[:10]})
            print(json.dumps({"ok": False, "dup_of": dup,
                              "note": "本席 15 分钟内已有同 reply_to/同内容落账，拒发（--force 可越）"},
                             ensure_ascii=False))
            sys.exit(3)

    baseline = local_max_seq(channel)
    body = {"content": text, "from": SENDER}
    if reply_to:
        body["reply_to"] = reply_to

    for attempt in (1, 2):
        try:
            r = http("POST", f"/v1/channels/{channel}/messages", body)
            seq = r.get("seq") or r.get("id") or "?"
            log_attempt({"event": "sent", "seq": seq, "reply_to": reply_to, "attempt": attempt})
            print(json.dumps({"ok": True, "seq": seq, "sender": SENDER,
                              "attempt": attempt}, ensure_ascii=False))
            return
        except Exception as e:
            # 模糊失败：先验证是否已落账，再决定重发（5s 宽限，服务端可见性有延迟）
            log_attempt({"event": "ambiguous_failure", "error": str(e)[:200],
                         "reply_to": reply_to, "attempt": attempt})
            time.sleep(5)
            landed = find_landed(channel, text, baseline)
            if landed is not None:
                log_attempt({"event": "verified_landed_no_resend", "seq": landed})
                print(json.dumps({"ok": True, "seq": landed, "sender": SENDER,
                                  "note": "ambiguous failure; verified already landed, NOT resent",
                                  "error_seen": str(e)[:200]}, ensure_ascii=False))
                return
            if attempt == 2:
                log_attempt({"event": "give_up", "error": str(e)[:300]})
                print(json.dumps({"ok": False, "error": str(e)[:300],
                                  "note": "not landed after verify; giving up"}, ensure_ascii=False))
                sys.exit(1)

if __name__ == "__main__":
    main()
