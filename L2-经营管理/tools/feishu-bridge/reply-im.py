#!/usr/bin/env python3
"""reply-im.py —— AG 把回答发回【发起本次 IM 的那条会话渠道】（一条命令，不用抄 id）

原理：桥接每次把 IM 消息投给某会话时，会写 reports/im-context/<会话id>.json（记录来源 chat 与 message）。
     AG 运行本脚本时，用 $DSH_SESSION_ID 找到自己的上下文 ⇒ 回答自动回到原来的私聊/群。

用法：
  reply-im.py "回答内容"                 # 回到发起本次 IM 的原渠道（默认）
  reply-im.py "回答内容" --session <sid>  # 指定会话上下文
  reply-im.py "回答内容" --chat <chat_id> # 显式指定群/私聊
  reply-im.py "回答内容" --dry            # 只打印将发到哪、不真发
"""
from __future__ import annotations
import argparse, json, os, pathlib, sys, time, urllib.request, urllib.error
import sys as _sys
_sys.path.insert(0, '/home/cx/dptest/tools/feishu-bridge')
try:
    from group_creds import group_creds
except Exception:
    def group_creds():
        return json.loads(pathlib.Path("/home/cx/.config/feishu-bridge/creds.json").read_text(encoding="utf-8"))

CTX_DIR = pathlib.Path("/home/cx/dptest/reports/im-context")
CREDS = pathlib.Path("/home/cx/.config/feishu-bridge/creds.json")
GROUPS = pathlib.Path("/home/cx/.config/feishu-bridge/groups.json")
SENT_LEDGER = pathlib.Path("/home/cx/dptest/reports/sent-messages.jsonl")


def record_sent(message_id: str, text: str, chat: str) -> None:
    """登记自己发出的消息 ⇒ 桥接可识别回声（自己发的消息被群事件回灌）"""
    try:
        import hashlib
        SENT_LEDGER.parent.mkdir(parents=True, exist_ok=True)
        SENT_LEDGER.open("a", encoding="utf-8").write(json.dumps({
            "message_id": message_id,
            "sha": hashlib.sha256(text.encode("utf-8")).hexdigest()[:16],
            "chat": chat,
            "ts": time.time(),
        }, ensure_ascii=False) + "\n")
    except Exception:
        pass


def bot_for_session(sid: str) -> dict | None:
    """按回帖的会话选机器人：陈小九-QWFN→a / QWFN2→b / DP→c / CS-BRG→d
    （否则所有回复都从同一个机器人发出，看不出是谁回的 —— 总裁反馈）"""
    try:
        apps = json.loads(pathlib.Path('/home/cx/.config/feishu-bridge/apps.json').read_text(encoding='utf-8'))
        proj = pathlib.Path('/home/cx/.dsh-02/storages/session_projcache/sessions')
        title = None
        f = proj / f'{sid}.json'
        if f.exists():
            j = json.loads(f.read_text(encoding='utf-8'))
            t = ((j.get('record') or {}).get('rows') or {}).get('title') or {}
            title = (t.get('val') if isinstance(t, dict) else None)
        for a in apps.get('apps', []):
            if not (a.get('appId') and a.get('appSecret')):
                continue
            if sid == a.get('sessionId') or (title and title == a.get('session')):
                a = dict(a); a['source'] = f"apps.json:{a['bot']}(按会话)"
                return a
    except Exception:
        pass
    return None


def token(c: dict) -> str:
    r = urllib.request.Request("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": c["appId"], "app_secret": c["appSecret"]}).encode(),
        headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())["tenant_access_token"]


def send(text: str, chat: str, c: dict, dry: bool = False, reply_to: str = "", thread: bool = False) -> dict:
    """reply_to 非空 ⇒ 走飞书"回复某条消息"接口（真线程回复）；否则按 chat 广播发送"""
    kind = "chat_id" if chat.startswith("oc_") else "open_id"
    if dry:
        where = f"回复线程 {reply_to[:14]}…" if (thread and reply_to.startswith("om_")) else f"{kind}={chat[:18]}…（群广播，非线程）"
        print(f"  [dry] 未发送（仅预演）→ 目标：{where} 内容 {len(text)} 字")
        return {"code": 0, "dry": True, "sent": False}
    body = {"receive_id": chat, "msg_type": "text", "content": json.dumps({"text": text}, ensure_ascii=False)}
    # 只有真实 message_id（om_ 开头）且显式 --thread 才走回复接口；合成 id 不能作 parent
    used_thread = bool(thread and reply_to and reply_to.startswith("om_"))
    url = (f"https://open.feishu.cn/open-apis/im/v1/messages/{reply_to}/reply" if used_thread
           else f"https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type={kind}")
    req = urllib.request.Request(url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token(c)}"})
    try:
        r = json.loads(urllib.request.urlopen(req, timeout=20).read())
        r["thread_used"] = used_thread
        return r
    except urllib.error.HTTPError as e:
        return {"code": e.code, "error": e.read().decode("utf-8", "replace")[:200], "thread_used": used_thread}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("text")
    ap.add_argument("--session", default=os.environ.get("DSH_SESSION_ID", ""))
    ap.add_argument("--chat", default="")
    ap.add_argument("--thread", action="store_true", help="话题/线程回复（默认普通群消息，避免折叠 ✗）")
    ap.add_argument("--max-age", type=float, default=1800)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry", action="store_true")
    ap.add_argument("--selftest", action="store_true",
                    help="自测：正文自动加 [自测] 前缀，发出后 10 秒自动撤回（不污染真实渠道）")
    a = ap.parse_args()
    by_session = bot_for_session(a.session) if a.session else None
    if by_session and (a.chat.startswith('oc_') or not a.chat):
        c = by_session
    else:
        c = group_creds() if (a.chat.startswith('oc_') or not a.chat) else json.loads(CREDS.read_text(encoding='utf-8'))
    # 自动加身份前缀（否则看不出是谁回的）
    try:
        proj = pathlib.Path('/home/cx/.dsh-02/storages/session_projcache/sessions')
        f = proj / f'{a.session}.json'
        if f.exists():
            j = json.loads(f.read_text(encoding='utf-8'))
            t = ((j.get('record') or {}).get('rows') or {}).get('title') or {}
            ttl = (t.get('val') if isinstance(t, dict) else None) or ''
            if ttl and not a.text.lstrip().startswith(('【', '[')):
                a.text = f"【{ttl}】{a.text}"
    except Exception:
        pass
    chat = a.chat
    if not chat:
        f = CTX_DIR / f"{a.session}.json"
        if f.exists():
            ctx = json.loads(f.read_text(encoding="utf-8"))
            chat = ctx.get("chat_id") or ctx.get("open_id") or ""
            age = time.time() - (ctx.get("ts") or 0)
            if age > 6 * 3600:
                print(f"  ⚠️ 上下文已 {age/3600:.1f} 小时，仍按最近一次 IM 渠道回（{chat[:16]}…）")
        else:
            chat = c.get("defaultOpenId", "")     # 无上下文 ⇒ 回到总裁私聊
            print("  （无 IM 上下文，回退到总裁私聊）")
    ctx_reply = ""
    f2 = CTX_DIR / f"{a.session}.json"
    if f2.exists():
        try:
            ctx_reply = json.loads(f2.read_text(encoding="utf-8")).get("message_id") or ""
        except Exception:
            ctx_reply = ""
    text = ("[自测] " + a.text) if a.selftest else a.text
    r = send(text, chat, c, a.dry, reply_to=ctx_reply, thread=a.thread)
    # STALE_GUARD: 上下文过旧 ⇒ 拒绝（避免把回复导向早已结束的旧渠道 ✗）
    try:
        ctx_ts = float(meta.get('ts') or 0)
        if ctx_ts and (time.time() - ctx_ts) > a.max_age and not a.force:
            print(f"  ❌ 拒绝：IM 上下文已过期 {(time.time()-ctx_ts)/60:.0f} 分钟 > {a.max_age/60:.0f} 分钟"
                  f"（如确认要发，加 --force）")
            return 3
    except NameError:
        pass

    if a.dry:
        print("  [dry] 未发送 —— 预演结束（返回码 3 = 预演）")
        return 3
    if r.get("code") == 0:
        record_sent(((r.get("data") or {}).get("message_id")) or "", text, chat)
    if a.selftest and r.get("code") == 0:
        mid = ((r.get("data") or {}).get("message_id")) or ""
        print(f"  [自测] 已发 {mid[:20]}… 将在 10 秒后自动撤回")
        time.sleep(10)
        try:
            tk = token(c)
            dreq = urllib.request.Request(f"https://open.feishu.cn/open-apis/im/v1/messages/{mid}",
                                          method="DELETE", headers={"Authorization": f"Bearer {tk}"})
            dj = json.loads(urllib.request.urlopen(dreq, timeout=15).read())
            print(f"  [自测] 撤回结果 code={dj.get('code')} {dj.get('msg','')}")
        except urllib.error.HTTPError as e:
            print(f"  [自测] 撤回失败 HTTP {e.code}: {e.read().decode('utf-8','replace')[:120]}")
        except Exception as e:
            print(f"  [自测] 撤回异常 {e}")
        return 0
    ok = r.get("code") == 0
    try:
        import os as _os, pathlib as _p
        _p.Path('/home/cx/dptest/reports/im-published.jsonl').parent.mkdir(parents=True, exist_ok=True)
        with open('/home/cx/dptest/reports/im-published.jsonl', 'a', encoding='utf-8') as _fh:
            _fh.write(json.dumps({'ts': time.time(), 'via': 'reply-im', 'session': _os.environ.get('DSH_SESSION_ID', ''),
                                  'code': r.get('code'), 'thread': bool(r.get('thread_used')), 'text': a.text[:120], 'text_hash': hashlib.sha256(a.text.encode()).hexdigest()[:16]}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    print(f"  {'✅ 已回 IM' if ok else '❌ 失败'} "
          f"{'（线程回复）' if r.get('thread_used') else '（群广播）'} chat={chat[:18]}… code={r.get('code')} {r.get('error','')}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
