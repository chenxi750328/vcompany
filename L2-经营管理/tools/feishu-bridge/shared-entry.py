#!/usr/bin/env python3
"""shared-entry.py —— 飞书「DSH 只读入口 · 共享信息」云文档（只读，可 pin 到主群）

复算（2026-10-09 10:05）：
  陈小九a/b 有 docx:document + drive:drive ✅（c/d 缺）
  建文档 POST /docx/v1/documents → code 0
  写块   POST /docx/v1/documents/{id}/blocks/{root}/children → code 0
  改块   PATCH /docx/v1/documents/{id}/blocks/{block_id}
         body {"update_text":{"style":{"align":1},"elements":[{"text_run":{"content":"…"}}],"fields":[1]}} → code 0
  权限   PATCH /drive/v1/permissions/{id}/public?type=docx
         {"link_share_entity":"tenant_readable","external_access":false,"invite_external":false} → code 0
  wiki scope 缺 ⇒ 不能用知识库；用云文档 + pin

用法:
  python3 tools/feishu-bridge/shared-entry.py            # 建/更新并 pin
  python3 tools/feishu-bridge/shared-entry.py --show     # 只读回读复算
"""
import argparse
import datetime
import json
import pathlib
import time
import urllib.request

APPS = pathlib.Path("/home/cx/.config/feishu-bridge/apps.json")
API = "https://open.feishu.cn/open-apis"
STATE = pathlib.Path("/home/cx/dptest/reviews-site/data/shared-entry.json")
URL_FILE = pathlib.Path("/home/cx/.dsh-02/url.txt")
BOT = "陈小九b"   # 复算：只有陈小九b 同时有 docx:document + drive 权限写


def reachable(url):
    """复算可达性：返回 True 仅当 HTTP 2xx/3xx。不靠叙述，靠实测。"""
    try:
        r = urllib.request.Request(url, headers={"User-Agent": "cog-reconcile/1.0"})
        code = urllib.request.urlopen(r, timeout=12).getcode()
        return 200 <= code < 400
    except Exception:
        return False


def token():
    cfg = json.loads(APPS.read_text(encoding="utf-8"))
    app = next((x for x in cfg.get("apps", []) if x.get("bot") == BOT), None)
    if not app:
        raise SystemExit("缺 " + BOT + " 凭据")
    r = urllib.request.Request("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                               data=json.dumps({"app_id": app["appId"], "app_secret": app["appSecret"]}).encode(),
                               headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())["tenant_access_token"], cfg


def call(T, path, body=None, method="POST"):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(API + path, data=data,
                                 headers={"Content-Type": "application/json; charset=utf-8",
                                         "Authorization": "Bearer " + T},
                                 method=method)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=20).read())
    except urllib.error.HTTPError as e:
        try:
            return json.loads(e.read().decode())
        except Exception:
            return {"code": e.code, "msg": "non-json"}


def run(text):
    return {"elements": [{"text_run": {"content": text}}]}


def current_token():
    try:
        u = URL_FILE.read_text(encoding="utf-8").strip()
        return u.split("token=", 1)[1].strip() if "token=" in u else None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    T, cfg = token()
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    doc = st.get("document_id")

    if a.show:
        if not doc:
            print(json.dumps({"ok": False, "error": "未建文档"}, ensure_ascii=False))
            return 1
        d = call(T, "/docx/v1/documents/%s/raw_content" % doc, None, "GET")
        print(json.dumps({"ok": d.get("code") == 0,
                          "content": (d.get("data") or {}).get("content", "")[:1200]}, ensure_ascii=False))
        return 0

    if not doc:
        d = call(T, "/docx/v1/documents", {"title": "DSH 只读入口 · 共享信息"})
        doc = (d.get("data") or {}).get("document", {}).get("document_id")
        if not doc:
            print(json.dumps({"ok": False, "stage": "create", "code": d.get("code")}, ensure_ascii=False))
            return 1

    tok = current_token()
    gateway = "https://auth.agent-jianghu.online/dsh/?token=" + (tok or "")
    # 复算 2026-10-10 00:45：该域名返回「Non-compliance ICP Filing」(HTTP 403)，
    # HTTPS 握手 45ms 失败；ECS1 侧 13081/13082 仅绑 127.0.0.1，外部不可达。
    # 落格：不写死链，复算可达性后如实标注。
    reach = reachable(gateway)
    mobile = gateway if reach else (
        "（复算不可达：auth.agent-jianghu.online 返回 ICP 备案不合规 403；"
        "需 ICP 备案域名或 ECS1 nginx 反代 13081/13082 后复算。"
        "当前只读投影 = 本文档本身）"
    )
    sections = [
        ("手机一键入口（只读）", mobile),
        ("评审工作台（只读浏览）", "http://127.0.0.1:8300/  ·  真源在 DSH 服务器，浏览器打开需内网/隧道"),
        ("会议入口", "https://vc.feishu.cn/j/605046766  ·  TR2 分解表评审（主群 pin 议程）"),
        ("审批语义", "同意 = Go；拒绝 = 打回（流程终止，批示自动生成工作项）；评论即批示。§15：编排者不可自签。"),
        ("真源与权限", "真源 = DSH 服务器（git 版本化）。飞书侧为只读投影，权限 tenant_readable，不可编辑。对账复算：python3 tools/cog-reconcile.py"),
    ]

    bl = call(T, "/docx/v1/documents/%s/blocks?block_id=%s" % (doc, doc), None, "GET")
    items = (bl.get("data") or {}).get("items", [])
    texts = [i["block_id"] for i in items if i.get("block_type") == 2]

    if len(texts) < len(sections):
        children = []
        for title, body in sections:
            children.append({"block_type": 3, "heading1": run(title)})
            children.append({"block_type": 2, "text": run(body)})
        r = call(T, "/docx/v1/documents/%s/blocks/%s/children" % (doc, doc), {"children": children})
        ins = r.get("code")
        bl = call(T, "/docx/v1/documents/%s/blocks?block_id=%s" % (doc, doc), None, "GET")
        items = (bl.get("data") or {}).get("items", [])
        texts = [i["block_id"] for i in items if i.get("block_type") == 2]
    else:
        ins = 0
        for body in [s[1] for s in sections]:
            bid = texts.pop(0)
            upd = {"update_text": {"style": {"align": 1},
                                   "elements": [{"text_run": {"content": body}}],
                                   "fields": [1]}}
            call(T, "/docx/v1/documents/%s/blocks/%s" % (doc, bid), upd, "PATCH")
            time.sleep(0.35)

    p = call(T, "/drive/v1/permissions/%s/public?type=docx" % doc,
            {"link_share_entity": "tenant_readable", "external_access": False, "invite_external": False}, "PATCH")

    url = "https://www.feishu.cn/docx/" + doc
    STATE.write_text(json.dumps({"document_id": doc, "url": url, "token": tok,
                                 "gateway": gateway, "gateway_reachable": reach,
                                 "ts": datetime.datetime.now().isoformat()}, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"ok": ins == 0 and p.get("code") == 0, "url": url,
                      "gateway_reachable": reach,
                      "permission": (p.get("data") or {}).get("permission_public"),
                      "token_updated": bool(tok)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
