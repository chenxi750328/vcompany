#!/usr/bin/env python3
"""doc2feishu.py —— 真源 md → 飞书云文档（只读），返回手机可打开的 URL

复算（2026-10-08 17:55）：
  陈小九a docx create → 99991672 缺 scope；陈小九b → code 0 ✅ ⇒ 用陈小九b
  块插入：POST /docx/v1/documents/{id}/blocks/{block_id}/children  (block_type 2 文本 / 3-11 标题 / 12 无序 / 13 有序)
  权限：PATCH /drive/v1/permissions/{id}/public?type=docx
        {"link_share_entity":"tenant_readable","external_access":false,"invite_external":false}
  复算返回：{"link_share_entity":"tenant_readable","external_access":false} ✅

用法:
  python3 tools/feishu-bridge/doc2feishu.py --doc 01-OR-list
  python3 tools/feishu-bridge/doc2feishu.py --doc 01-OR-list --share tenant_readable
"""
import argparse
import datetime
import hashlib
import json
import pathlib
import time
import urllib.request

APPS = "/home/cx/.config/feishu-bridge/apps.json"
API = "https://open.feishu.cn/open-apis"
SRC = pathlib.Path("/home/cx/dptest/reviews-site/data/doc-sources.json")
REG = pathlib.Path("/home/cx/dptest/reviews-site/data/doc-mirror.jsonl")
BOT = "陈小九b"


def token():
    cfg = json.load(open(APPS, encoding="utf-8"))
    app = next((x for x in cfg.get("apps", []) if x.get("bot") == BOT), None)
    if not app:
        raise SystemExit("缺 " + BOT + " 凭据")
    r = urllib.request.Request("https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
                               data=json.dumps({"app_id": app["appId"], "app_secret": app["appSecret"]}).encode(),
                               headers={"Content-Type": "application/json"})
    return json.loads(urllib.request.urlopen(r, timeout=15).read())["tenant_access_token"], cfg


def call(T, path, body=None, method="POST"):
    req = urllib.request.Request(API + path,
                                 data=json.dumps(body, ensure_ascii=False).encode() if body is not None else None,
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


def md_to_blocks(md):
    blocks, in_code, code = [], False, []
    def flush():
        if code:
            blocks.append({"block_type": 2, "text": {"elements": [{"text_run": {"content": "\n".join(code)}}]}})
            code.clear()
    for line in md.splitlines():
        s = line.strip()
        if s.startswith("```"):
            if in_code:
                flush()
            in_code = not in_code
            continue
        if in_code:
            code.append(line)
            continue
        if not s:
            continue
        if s.startswith("#"):
            lvl = min(len(s) - len(s.lstrip("#")) + 2, 6)
            key = "heading%d" % (lvl - 2)
            blocks.append({"block_type": lvl, key: {"elements": [{"text_run": {"content": s.lstrip("# ").strip()}}]}})
        elif s.startswith(("-", "*", "+")):
            blocks.append({"block_type": 12, "bullet": {"elements": [{"text_run": {"content": s.lstrip("-*+ ").strip()}}]}})
        else:
            blocks.append({"block_type": 2, "text": {"elements": [{"text_run": {"content": s}}]}})
    flush()
    return blocks


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", required=True)
    ap.add_argument("--share", default="tenant_readable",
                    choices=["tenant_readable", "anyone_readable", "specific"])
    ap.add_argument("--max-chars", type=int, default=20000)
    ap.add_argument("--send", action="store_true", help="发卡片到主群（带可点击链接）")
    a = ap.parse_args()

    src = json.loads(SRC.read_text(encoding="utf-8")).get(a.doc + ".md", {}).get("source")
    if not src or not pathlib.Path(src).exists():
        print(json.dumps({"ok": False, "error": "真源不存在: " + str(src)}, ensure_ascii=False))
        return 1
    md = pathlib.Path(src).read_text(encoding="utf-8")
    sha = hashlib.sha256(md.encode()).hexdigest()[:16]

    T, cfg = token()
    d = call(T, "/docx/v1/documents", {"title": a.doc})
    if d.get("code") != 0:
        print(json.dumps({"ok": False, "stage": "create", "code": d.get("code"), "msg": d.get("msg")}, ensure_ascii=False))
        return 1
    doc_id = (d.get("data") or {}).get("document", {}).get("document_id")

    blocks = md_to_blocks(md[:a.max_chars])
    ins = 0
    chunk = 30
    for i in range(0, len(blocks), chunk):
        r = call(T, "/docx/v1/documents/%s/blocks/%s/children" % (doc_id, doc_id),
                 {"children": blocks[i:i + chunk]})
        if r.get("code") != 0:
            ins = r.get("code")
            break
        time.sleep(0.35)   # 复算：单应用 3 次/秒，单文档编辑 3 次/秒

    p = call(T, "/drive/v1/permissions/%s/public?type=docx" % doc_id,
            {"link_share_entity": a.share, "external_access": False, "invite_external": False}, "PATCH")

    info = call(T, "/drive/v1/files/%s?type=docx" % doc_id, None, "GET")
    url = ((info.get("data") or {}).get("file", {}) or {}).get("url") or ("https://www.feishu.cn/docx/" + doc_id)

    rows = []
    if REG.exists():
        rows = [json.loads(l) for l in REG.read_text(encoding="utf-8").splitlines() if l.strip()]
    rows.append({"doc": a.doc, "source": src, "sha256": sha, "document_id": doc_id, "url": url,
                 "share": a.share, "blocks": len(blocks), "insert_code": ins,
                 "permission_code": p.get("code"), "ts": datetime.datetime.now().isoformat()})
    REG.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in rows) + "\n", encoding="utf-8")
    result = {"ok": ins == 0 and p.get("code") == 0, "url": url, "doc_id": doc_id,
              "blocks": len(blocks), "insert_code": ins,
              "permission": (p.get("data") or {}).get("permission_public")}

    if a.send:
        card = {"config": {"wide_screen_mode": True},
                "elements": [{"tag": "div", "text": {"tag": "lark_md",
                    "content": "📄 **" + a.doc + "**（只读云文档）\n" + url + "\n真源 `" + src + "` · sha256 `" + sha +
                               "` · 权限 " + a.share + "（不可编辑）"}}]}
        s = call(T, "/im/v1/messages?receive_id_type=chat_id",
                 {"receive_id": cfg.get("sharedChatId", ""), "msg_type": "interactive",
                  "content": json.dumps(card, ensure_ascii=False)})
        result["sent"] = s.get("code") == 0

    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
