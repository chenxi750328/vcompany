#!/usr/bin/env python3
"""doc-card.py —— 把真源文档投影成飞书卡片（内容进飞书，不依赖公网链接）

复算结论（2026-10-08 17:45）：
  公网路径不可用：http://auth.agent-jianghu.online/ → 403 "Non-compliance ICP Filing"
  ⇒ 域名未备案，nginx 被阻断。所以「代理发链接」在大陆不可靠（DSH mobile 难用的根因）。
  ⇒ 正确做法：内容直接进飞书卡片，真源仍在 DSH。

用法:
  python3 tools/feishu-bridge/doc-card.py --doc TR2-IPD-review-package
  python3 tools/feishu-bridge/doc-card.py --doc 01-OR-list --max-chars 6000
复算:
  python3 tools/cog-reconcile.py
"""
import argparse
import hashlib
import json
import pathlib
import urllib.request

APPS = "/home/cx/.config/feishu-bridge/apps.json"
API = "https://open.feishu.cn/open-apis"
SITE = "http://127.0.0.1:8300"
SRC = pathlib.Path("/home/cx/dptest/reviews-site/data/doc-sources.json")


def md_to_card(md, max_chars):
    md = md[:max_chars]
    out = []
    in_code = False
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("```"):
            in_code = not in_code
            out.append("```" if in_code else "```")
            continue
        if in_code or not s:
            out.append(line)
            continue
        if s.startswith("#"):
            lvl = min(len(s) - len(s.lstrip("#")) + 1, 3)
            out.append("**" + s.lstrip("# ").strip() + "**")
        elif s.startswith(("-", "*", "+")):
            out.append("- " + s.lstrip("-*+ ").strip())
        elif s.startswith("|"):
            out.append("· " + " | ".join(c.strip() for c in s.strip("|").split("|")))
        else:
            out.append(s)
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", required=True)
    ap.add_argument("--max-chars", type=int, default=7000)
    a = ap.parse_args()

    cfg = json.load(open(APPS, encoding="utf-8"))
    app = next((x for x in cfg.get("apps", []) if x.get("bot") == "陈小九a"), None)
    if not app:
        print("缺凭据"); return 2
    r = urllib.request.Request("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                               data=json.dumps({"app_id": app["appId"], "app_secret": app["appSecret"]}).encode(),
                               headers={"Content-Type": "application/json"})
    T = json.loads(urllib.request.urlopen(r, timeout=15).read())["tenant_access_token"]

    src = json.loads(SRC.read_text(encoding="utf-8")).get(a.doc + ".md", {}).get("source")
    if not src or not pathlib.Path(src).exists():
        print(json.dumps({"ok": False, "error": "真源不存在: " + str(src)}, ensure_ascii=False))
        return 1
    md = pathlib.Path(src).read_text(encoding="utf-8")
    sha = hashlib.sha256(md.encode()).hexdigest()[:16]
    body = md_to_card(md, a.max_chars)

    card = {"config": {"wide_screen_mode": True},
            "elements": [
                {"tag": "div", "text": {"tag": "lark_md",
                                        "content": "📄 **" + a.doc + "**（只读投影）\n真源 `" + src + "` · sha256 `" + sha +
                                        "` · 全文 " + str(len(md)) + " 字符 · 本次投影 " + str(min(len(md), a.max_chars)) + " 字符"}},
                {"tag": "div", "text": {"tag": "lark_md", "content": body}},
                {"tag": "div", "text": {"tag": "lark_md",
                                        "content": "— 真源在 DSH 服务器；批注/裁决走评审工作台或本群审批卡片"}},
            ]}
    m = urllib.request.Request(API + "/im/v1/messages?receive_id_type=chat_id",
                               data=json.dumps({"receive_id": cfg.get("sharedChatId", ""),
                                               "msg_type": "interactive",
                                               "content": json.dumps(card, ensure_ascii=False)}).encode(),
                               headers={"Content-Type": "application/json", "Authorization": "Bearer " + T})
    res = json.loads(urllib.request.urlopen(m, timeout=15).read())
    print(json.dumps({"ok": res.get("code") == 0, "code": res.get("code"),
                      "chars": len(body), "sha": sha}, ensure_ascii=False))
    return 0 if res.get("code") == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
