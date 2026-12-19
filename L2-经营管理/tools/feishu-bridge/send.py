#!/usr/bin/env python3
"""feishu-send —— 直连飞书 REST 发消息（**不经过 openclaw**）。

用法:
    send.py "正文"                      # 发给默认收件人（creds.json 里的 defaultOpenId）
    send.py "正文" --to ou_xxx          # 指定 open_id
    echo "多行正文" | send.py -          # 从 stdin 读正文

凭据: /home/cx/.config/feishu-bridge/creds.json (0600, {appId,appSecret,defaultOpenId,...})
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import urllib.error
import urllib.request

CREDS_PATH = pathlib.Path("/home/cx/.config/feishu-bridge/creds.json")
BASE = "https://open.feishu.cn/open-apis"


def _post(url: str, payload: dict, token: str | None = None, timeout: int = 20) -> dict:
    req = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            **({"Authorization": f"Bearer {token}"} if token else {}),
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.load(r)


def tenant_token(creds: dict) -> str:
    r = _post(
        f"{BASE}/auth/v3/tenant_access_token/internal",
        {"app_id": creds["appId"], "app_secret": creds["appSecret"]},
    )
    if r.get("code") != 0:
        raise RuntimeError(f"tenant_access_token 失败: {r}")
    return r["tenant_access_token"]


def send_text(text: str, to: str | None = None) -> dict:
    creds = json.loads(CREDS_PATH.read_text(encoding="utf-8"))
    token = tenant_token(creds)
    receive_id = to or creds.get("defaultOpenId")
    if not receive_id:
        raise RuntimeError("没有收件人：请在 creds.json 里配 defaultOpenId 或用 --to")
    return _post(
        f"{BASE}/im/v1/messages?receive_id_type=open_id",
        {"receive_id": receive_id, "msg_type": "text", "content": json.dumps({"text": text}, ensure_ascii=False)},
        token=token,
    )


def send_card_fold(text: str, title: str = "陈小九的回复") -> dict:
    """长回复发【卡片 2.0】：摘要 + collapsible_panel 折叠全文（业主反馈：长文本要能点开看全文）"""
    head, rest = text[:300], text[300:]
    els = [{"tag": "markdown", "content": head + ("…" if rest else "")}]
    if rest:
        els.append({"tag": "collapsible_panel", "expanded": False,
                    "header": {"title": {"tag": "markdown", "content": f"**展开全文**（共 {len(text)} 字）"}},
                    "elements": [{"tag": "markdown", "content": rest[:12000]}]})
    card = {"schema": "2.0", "config": {"update_multi": True},
            "header": {"template": "blue", "title": {"tag": "plain_text", "content": title}},
            "body": {"elements": els}}
    import json as _j, urllib.request as _u
    c = _j.loads(pathlib.Path('/home/cx/.config/feishu-bridge/creds.json').read_text(encoding='utf-8'))
    tok = _tok(c) if '_tok' in globals() else None
    if tok is None:
        r = _u.Request('https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal',
                       data=_j.dumps({'app_id': c['appId'], 'app_secret': c['appSecret']}).encode(),
                       headers={'Content-Type': 'application/json'})
        tok = _j.loads(_u.urlopen(r, timeout=15).read())['tenant_access_token']
    body = {"receive_id": c['defaultOpenId'], "msg_type": "interactive", "content": _j.dumps(card, ensure_ascii=False)}
    req = _u.Request('https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=open_id',
                     data=_j.dumps(body, ensure_ascii=False).encode('utf-8'),
                     headers={'Content-Type': 'application/json', 'Authorization': f'Bearer {tok}'})
    return _j.loads(_u.urlopen(req, timeout=20).read())


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("text", help="消息正文；用 - 从 stdin 读")
    ap.add_argument("--to", default=None, help="收件人 open_id（默认用 creds.json 的 defaultOpenId）")
    args = ap.parse_args()

    text = sys.stdin.read().rstrip("\n") if args.text == "-" else args.text
    if not text.strip():
        print("空消息，不发", file=sys.stderr)
        return 2
    try:
        r = send_text(text, args.to)
    except urllib.error.HTTPError as e:
        print(f"发送失败 HTTP {e.code}: {e.read()[:200]!r}", file=sys.stderr)
        return 1
    except Exception as e:  # noqa: BLE001
        print(f"发送失败: {e}", file=sys.stderr)
        return 1
    if r.get("code") == 0:
        print(f"sent message_id={r.get('data', {}).get('message_id')}")
        return 0
    print(f"飞书返回错误: {r}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
