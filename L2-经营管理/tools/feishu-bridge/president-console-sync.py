#!/usr/bin/env python3
"""president-console-sync.py —— 总裁工作台的飞书镜像。

判据：Feishu 侧 docx/sheets/calendar/drive 权限未开通（复算见下），
所以镜像只能用 IM 群消息：把 /api/president-todo 渲染成一条群消息摘要。

复算（权限现状）：
  docx create  -> 400 需要 docx:document / docx:document:create
  sheets create-> 400 需要 sheets:spreadsheet:create
  calendar     -> 400 需要 calendar:calendar:readonly
  drive        -> 400 需要 drive:drive
  im chats     -> 200 ✅
  im messages  -> 200 ✅

用法：
  python3 tools/feishu-bridge/president-console-sync.py            # 发摘要到群
  python3 tools/feishu-bridge/president-console-sync.py --dry      # 只打印，不发送
"""
import json
import sys
import urllib.request

APPS = "/home/cx/.config/feishu-bridge/apps.json"
CHAT = "oc_365603dbdca4b8dc5b9d95cb36e4e729"
API = "http://127.0.0.1:8300/api/president-todo"


def token():
    c = json.load(open(APPS, encoding="utf-8"))
    a = (c.get("apps") or [])[0]
    r = urllib.request.Request(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": a["appId"], "app_secret": a["appSecret"]}).encode(),
        headers={"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(r, timeout=15))["tenant_access_token"]


def render(todo):
    lines = ["总裁工作台 · 待办 " + str(todo["total"]) + " 项（" + todo["generated"] + "）"]
    for k, v in sorted(todo["by_kind"].items()):
        lines.append("  · " + k + ": " + str(v))
    lines.append("")
    for i, it in enumerate(todo["items"][:12], 1):
        lines.append(str(i) + ") [" + it["severity"] + "] " + it["kind"] + " " + str(it["id"]) +
                     " — " + str(it["title"])[:90])
        lines.append("     状态: " + it["status"] + "  链接: http://127.0.0.1:8300" + it["link"])
    if todo["total"] > 12:
        lines.append("… 其余 " + str(todo["total"] - 12) + " 项见评审台")
    return "\n".join(lines)


def main():
    dry = "--dry" in sys.argv
    todo = json.load(urllib.request.urlopen(urllib.request.Request(API), timeout=15))
    text = render(todo)
    if dry:
        print(text)
        return 0
    tok = token()
    body = json.dumps({"text": text}).encode()
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/im/v1/messages?receive_id_type=chat_id&receive_id=" + CHAT,
        method="POST", data=body,
        headers={"Authorization": "Bearer " + tok, "Content-Type": "application/json"})
    resp = json.load(urllib.request.urlopen(req, timeout=20))
    print("code", resp.get("code"), "message_id", resp.get("data", {}).get("message_id"))
    return 0 if resp.get("code") == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
