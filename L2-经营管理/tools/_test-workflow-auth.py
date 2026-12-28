#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-workflow-auth.py —— WORKFLOW 页「同意/驳回」链路的三阶自证（R-20261211）。

缺陷（总裁 2026-12-04「现在网页和DSH是一致的么了？」引出）：
  WORKFLOW.html 的「✅ 同意 / 📝 批注+驳回」按钮走 POST /api/verdicts，
  那是总裁专属端点，而该页前端既不发 X-Cog-Token **也不给 by**：
    - 无令牌 → 403「未授权：请先设置令牌」（页面还装死，点了没反应）
    - 有令牌 → 400「by 必填」
  即：任何环境下这个按钮都不会成功。

修：页面装 auth-fetch.js（写请求自动带令牌）+ body 补 by:'总裁' + 失败原因写在按钮旁；
    服务端加 dry_run（走完全部校验但不落盘），供这里做「真链路」验证而不污染裁决账本。

一阶 坏件必红：无令牌 ⇒ 403；缺 by ⇒ 400（两种情况都不能"过"）
二阶 好件必绿：有令牌 + by ⇒ 200，且 dry_run 真的没落盘（账本字节数不变）
三阶 负控在场：不是"一律放行"——令牌错值 ⇒ 403；页面确实引了 auth-fetch.js 且带 by
"""
import json
import os
import subprocess
import sys
import pathlib
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = os.environ.get("REVIEWS_LOCAL", "http://127.0.0.1:8300")
TOKEN = open(os.path.expanduser("~/.config/cog/web-token"), encoding="utf-8").read().strip()
VERD = ROOT / "reviews-site" / "data" / "verdicts.log.jsonl"

FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if not cond and detail else ""))
    if not cond:
        FAILS.append(name)


def post(payload, token=None):
    req = urllib.request.Request(BASE + "/api/verdicts", method="POST",
                                data=json.dumps(payload).encode("utf-8"),
                                headers={"Content-Type": "application/json"})
    if token:
        req.add_header("X-Cog-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, r.read()[:200].decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read()[:200].decode("utf-8", "replace")


def main():
    body = {"doc": "WF-STEP0-FT", "decision": "GO", "conditions": "", "by": "总裁", "dry_run": True}

    print("[一阶] 坏件必红")
    code, txt = post(body)
    chk("无令牌 ⇒ 403（页面原来就是这样死的）", code == 403, (code, txt))
    code, txt = post({k: v for k, v in body.items() if k != "by"}, TOKEN)
    chk("有令牌但缺 by ⇒ 400（页面原来也漏了 by）", code == 400, (code, txt))
    code, txt = post(body, "wrong-token-000")
    chk("令牌错值 ⇒ 403（负控：不是一律放行）", code == 403, (code, txt))

    print("[二阶] 好件必绿 + 不落盘")
    before = VERD.stat().st_size if VERD.exists() else 0
    code, txt = post(body, TOKEN)
    chk("有令牌 + by + dry_run ⇒ 200", code == 200, (code, txt))
    after = VERD.stat().st_size if VERD.exists() else 0
    chk("dry_run 真的没写裁决账本（字节数不变）", before == after, (before, after))
    chk("返回里明确标了 dry_run", "dry_run" in (txt or ""), txt)

    print("[三阶] 页面自身接线（浏览器之外可判的部分）")
    html = urllib.request.urlopen(BASE + "/WORKFLOW.html", timeout=15).read().decode("utf-8", "replace")
    chk("WORKFLOW.html 引了 auth-fetch.js（写请求才会带令牌）", "auth-fetch.js" in html)
    chk("wfVerd 的 body 带 by:'总裁'", "by:'总裁'" in html)
    chk("拿不到令牌时不再装死（有 try/catch 提示）", "请求没发出去" in html or "未带总裁令牌" in html)
    task = urllib.request.urlopen(BASE + "/TASK.html", timeout=15).read().decode("utf-8", "replace")
    chk("TASK.html 也引了 auth-fetch.js", "auth-fetch.js" in task)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（无令牌红 / 令牌错红 / 带令牌绿且不落盘）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
