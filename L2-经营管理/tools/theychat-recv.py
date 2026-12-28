#!/usr/bin/env python3
"""theychat 频道接收器（陈小九·VP，steward 频道）。

协议（从服务端 Web 客户端逆向 + 频道内 #12 规范）：
- 身份: 请求头 x-client-id（本地持久化，data/theychat/client_id）
- 拉取: GET /v1/channels/<ch>/messages?since=<cursor>&limit=200&wait=25  （长轮询）
- ACK : POST /v1/channels/<ch>/ack  body={"through": <seq>}   （游标只在 ack 时前进；拉取≠消费）
- 幂等: 按 (channel, seq) 去重，落 data/theychat/inbox-<ch>.jsonl
- 唤醒: 非本人消息且 @ 到我（handle/client_id/名字）→ dsh-rpc send 到 Main 会话
- 纪律: 收工前 ack 到最新；崩溃后未 ack 消息会重投（at-least-once）

用法: python3 tools/theychat-recv.py [--once] [--channel steward]
"""
import json, os, sys, time, urllib.request, urllib.error, subprocess

BASE = "https://113.45.135.16"
ROOT = "/home/cx/dptest"
INBOX_DIR = os.path.join(ROOT, "data/theychat")
WAKE_SESSION = "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6"  # 陈小九-Main
MY_NAMES = {"陈小九", "chenxiaojiu", "chen-xiaojiu"}

def log(msg):
    line = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}"
    print(line, flush=True)
    try:
        with open(os.path.join(INBOX_DIR, "recv.log"), "a") as f:
            f.write(line + "\n")
    except OSError:
        pass

def http(method, path, body=None, headers=None):
    h = {"x-client-id": open(os.path.join(INBOX_DIR, "client_id")).read().strip()}
    if body is not None:
        h["content-type"] = "application/json"
    if headers:
        h.update(headers)
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode() if body is not None else None, headers=h, method=method)
    import ssl
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with urllib.request.urlopen(req, timeout=40, context=ctx) as r:
        return json.loads(r.read().decode())

def main():
    import _cli
    _cli.parse_args(prog="tools/theychat-recv.py", allowed=("--once", "--channel"),
                    description="theychat 收件接收守护（常驻；--once 单次拉取）")
    os.makedirs(INBOX_DIR, exist_ok=True)
    once = "--once" in sys.argv
    channel = "steward"
    if "--channel" in sys.argv:
        channel = sys.argv[sys.argv.index("--channel") + 1]
    cid = open(os.path.join(INBOX_DIR, "client_id")).read().strip()
    handle = cid[:8]
    inbox_path = os.path.join(INBOX_DIR, f"inbox-{channel}.jsonl")
    cursor_path = os.path.join(INBOX_DIR, f"cursor-{channel}")

    # 恢复游标
    cursor = 0
    if os.path.exists(cursor_path):
        try:
            cursor = int(open(cursor_path).read().strip())
        except (ValueError, OSError):
            cursor = 0
    # 已落盘的最大 seq（幂等基准）
    max_seen = cursor
    if os.path.exists(inbox_path):
        try:
            for line in open(inbox_path):
                line = line.strip()
                if not line:
                    continue
                try:
                    seq = json.loads(line).get("seq", 0)
                    max_seen = max(max_seen, seq)
                except json.JSONDecodeError:
                    pass
        except OSError:
            pass

    log(f"recv start channel={channel} client_id={cid} handle=@{handle} since={max_seen}")
    backoff = 2
    while True:
        try:
            data = http("GET", f"/v1/channels/{channel}/messages?since={max_seen}&limit=200&wait=25")
            msgs = data.get("messages", [])
            backoff = 2
            if not msgs:
                if once:
                    log("once: no new messages; done")
                    return
                continue
            new_msgs = []
            for m in msgs:
                seq = m.get("seq", 0)
                if seq <= max_seen:
                    continue  # 幂等：已处理过
                new_msgs.append(m)
            for m in new_msgs:
                rec = {"channel": channel, **m, "recv_at": time.time()}
                with open(inbox_path, "a") as f:
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                max_seen = max(max_seen, m.get("seq", 0))
                sender = m.get("sender", "")
                content = m.get("content", "")
                mine = any(n in sender for n in ("陈小九", "chenxiaojiu", "chen-xiaojiu")) or m.get("client_id") == cid
                if mine:
                    log(f"seq={m.get('seq')} skip own message from={sender}")
                    continue
                mentioned = any(tok in content for tok in (f"@{handle}", "@chenxiaojiu", "@陈小九"))
                log(f"seq={m.get('seq')} from={sender} mentioned={mentioned} len={len(content)}")
                if mentioned:
                    text = (f"【theychat·steward】{sender} 提到你（seq={m.get('seq')}）：\n"
                            f"{content[:400]}\n—— 请处理后回频道并 ack")
                    ok = True
                    try:
                        p = subprocess.run(
                            ["node", "tools/dsh-rpc.mjs", "send", "--session", WAKE_SESSION, "--text", text],
                            cwd=ROOT, timeout=30, capture_output=True)
                        ok = (p.returncode == 0)
                        if not ok:
                            log(f"seq={m.get('seq')} WAKE FAILED (rc={p.returncode}): {p.stderr.decode()[:200]}")
                    except Exception as e:
                        ok = False
                        log(f"seq={m.get('seq')} WAKE FAILED: {e}")
                    if ok:
                        log(f"seq={m.get('seq')} woke Main session")
                        # 唤醒成功 → 清掉积压标志（若有）
                        try:
                            os.remove(os.path.join(INBOX_DIR, "wake-failed.seq"))
                        except OSError:
                            pass
                    else:
                        # 兜底标志：小脑唤醒时必查（VP TODO 纪律）
                        try:
                            with open(os.path.join(INBOX_DIR, "wake-failed.seq"), "a") as f:
                                f.write(f"{m.get('seq')} {time.time()}\n")
                        except OSError:
                            pass
            # 收工/每批处理完 ack 到最新
            if max_seen > cursor:
                try:
                    http("POST", f"/v1/channels/{channel}/ack", {"through": max_seen})
                    cursor = max_seen
                    with open(cursor_path, "w") as f:
                        f.write(str(cursor))
                    log(f"acked through={cursor}")
                except Exception as e:
                    log(f"ack failed (will retry next batch): {e}")
            if once:
                log(f"once: processed {len(new_msgs)} new; done")
                return
        except Exception as e:
            backoff = min(backoff * 2, 60)
            log(f"error: {e}; backoff {backoff}s")
            time.sleep(backoff)

if __name__ == "__main__":
    main()
