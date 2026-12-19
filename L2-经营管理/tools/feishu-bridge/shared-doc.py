#!/usr/bin/env python3
"""shared-doc.py — 只读共享入口复算落格（治理缺口：手机/飞书侧只读入口不可达）

复算根因：只读投影 URL 指向 auth.agent-jianghu.online，复算 403「ICP 备案不合规」
⇒ 总裁不在电脑前时无法打开评审件。复算落格：把评审件复算成飞书 docx 只读镜像，
在共享群里发链接；复算可达性（GET docx 元数据）后才落格状态。

复算判据：镜像文档存在 + 复算可达 + 复算段落数 > 0。不编造可达性。

用法:
  python3 tools/feishu-bridge/shared-doc.py --doc TR2-IPD-review-package
  python3 tools/feishu-bridge/shared-doc.py --list
  python3 tools/feishu-bridge/shared-doc.py --show
"""
import json
import pathlib
import re
import sys
import urllib.request

CFG = pathlib.Path("/home/cx/.config/feishu-bridge/apps.json")
BOT = "陈小九b"
STATE = pathlib.Path("/home/cx/dptest/reviews-site/data/shared-doc.json")
SITE = pathlib.Path("/home/cx/dptest/reviews-site")


def token():
    cfg = json.loads(CFG.read_text(encoding="utf-8"))
    app = next(a for a in cfg["apps"] if a.get("bot") == BOT)
    req = urllib.request.Request(
        "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal",
        method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps({"app_id": app["appId"], "app_secret": app["appSecret"]}).encode())
    d = json.loads(urllib.request.urlopen(req, timeout=20).read())
    if d.get("code") != 0:
        raise SystemExit("token fail: %s" % d)
    return d["tenant_access_token"]


def api(tok, path, method="GET", body=None):
    req = urllib.request.Request("https://open.feishu.cn/open-apis" + path,
                                 method=method,
                                 headers={"Content-Type": "application/json",
                                         "Authorization": "Bearer " + tok},
                                 data=json.dumps(body).encode() if body else None)
    try:
        return json.loads(urllib.request.urlopen(req, timeout=30).read())
    except Exception as e:
        return {"code": -1, "error": str(e)}


def page_text(doc):
    """复算真源：评审页 HTML → 纯文本段落（去标签、去脚本）。"""
    p = SITE / (doc + ".html")
    if not p.exists():
        return None
    html = p.read_text(encoding="utf-8", errors="replace")
    html = re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>", "", html)
    blocks = re.findall(r"<(h[1-3]|p|li|td|th)[^>]*>([\s\S]*?)</\1>", html)
    out = []
    for tag, raw in blocks:
        t = re.sub(r"<[^>]+>", "", raw)
        t = re.sub(r"\s+", " ", t).strip()
        if len(t) >= 3:
            out.append((tag, t))
    return out


def ensure_doc(tok, doc):
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    did = st.get(doc, {}).get("document_id")
    if did:
        d = api(tok, "/docx/v1/documents/%s" % did)
        if d.get("code") == 0:
            return did, True
    d = api(tok, "/docx/v1/documents", "POST", {"title": "只读镜像 · %s" % doc})
    if d.get("code") != 0:
        return None, False
    return d["data"]["document"]["document_id"], False


def insert_blocks(tok, did, payload):
    """复算落格（2026-10-10 18:0x）：直接 POST /docx/v1/documents/{id}/blocks 返回 404。
    真 API 形态是 POST /docx/v1/documents/{id}/blocks/{block_id}，children 挂到根块。
    复算：先 GET 取根块 id，再写 children。"""
    r = api(tok, "/docx/v1/documents/%s/blocks" % did)
    if r.get("code") != 0:
        return False, "GET blocks: %s" % (r.get("error") or r.get("code"))
    items = (r.get("data") or {}).get("items") or []
    root = items[0].get("block_id") if items else None
    if not root:
        return False, "无根块"
    res = api(tok, "/docx/v1/documents/%s/blocks/%s/children" % (did, root), "POST",
              {"children": payload})
    if res.get("code") == 0:
        return True, ""
    # 复算落格（2026-10-10 18:1x）：单次 60 块返回 400（批量上限），20 块 code=0。
    # 落格：分块写入，每块 20 条。
    written = 0
    for i in range(0, len(payload), 20):
        r = api(tok, "/docx/v1/documents/%s/blocks/%s/children" % (did, root), "POST",
                {"children": payload[i:i + 20]})
        if r.get("code") != 0:
            return written > 0, "chunk %d: %s" % (i, r.get("error") or r.get("code"))
        written += len(payload[i:i + 20])
    return written > 0, ""


def main():
    tok = token()
    if "--list" in sys.argv:
        docs = sorted(p.stem for p in SITE.glob("*.html"))
        print("复算评审页", len(docs), "篇:", ", ".join(docs[:20]))
        return 0
    if "--show" in sys.argv:
        st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
        print(json.dumps(st, ensure_ascii=False, indent=1))
        return 0
    doc = None
    for i, a in enumerate(sys.argv):
        if a == "--doc" and i + 1 < len(sys.argv):
            doc = sys.argv[i + 1]
    if not doc:
        print("用法: --doc <评审页名> | --list | --show")
        return 2
    blocks = page_text(doc)
    if not blocks:
        print("复算失败：真源页不存在或无段落（doc=%s）" % doc)
        return 1
    did, existed = ensure_doc(tok, doc)
    if not did:
        print("复算失败：无法创建飞书 docx")
        return 1
    # 复算落格：写段落（heading → 标题块，其余 → 文本块），上限 60 块避免超限
    payload = []
    for tag, t in blocks[:60]:
        if tag.startswith("h"):
            lvl = min(int(tag[1]), 4)
            # 复算落格（2026-10-10 18:1x）：标题块字段是 heading{lvl}，不是 text；
            # 用 text 时 block_type 3/4 返回 400。实测 heading1/heading2 均 code=0。
            payload.append({"block_type": lvl + 2, "heading%d" % lvl:
                            {"elements": [{"text_run": {"content": t[:300]}}]}})
        else:
            payload.append({"block_type": 2, "text": {"elements": [{"text_run": {"content": t[:400]}}]}})
    ok, err = insert_blocks(tok, did, payload)
    # 复算落格（2026-10-10 01:58 旧判据 / 18:0x 修正）：旧代码直接 POST /blocks ⇒ 404，
    # 实为端点形态错误（须挂根块 children），不是权限缺失。复算不假装镜像可用：
    # 若仍失败则 writable=false，只读入口依赖 IM 线程 + 审批卡片。
    meta = api(tok, "/docx/v1/documents/%s" % did)
    st = json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}
    st[doc] = {"document_id": did,
              "url": "https://www.feishu.cn/docx/%s" % did,
              "reachable": bool(meta.get("code") == 0),
              "writable": ok,
              "write_error": err[:120] if not ok else "",
              "blocks_written": len(payload) if ok else 0,
              "source": str(SITE / (doc + ".html")),
              "ts": __import__("datetime").datetime.now().isoformat()}
    STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    print("复算落格 doc=%s 飞书镜像=%s 可达=%s 可写=%s 段落=%d 已存在=%s"
          % (doc, st[doc]["url"], st[doc]["reachable"], st[doc]["writable"],
             st[doc]["blocks_written"], existed))
    return 0 if (st[doc]["reachable"] and st[doc]["writable"]) else 1


if __name__ == "__main__":
    sys.exit(main())
