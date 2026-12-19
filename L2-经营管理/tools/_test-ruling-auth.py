#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ruling-auth.py —— 裁决写路径鉴权的三阶自证（R-20261211）。

缺陷（总裁 2026-12-04 截图：「失败: API不可用」）：
  总裁点裁决 A，按钮变成「失败：API不可用」。看着像接口挂了，其实服务端好好的——
  浏览器里没令牌：auth-fetch 在 ensureToken() 抛异常 ⇒ fetch promise reject ⇒
  页面 .catch() 一律写「API不可用」。更糟的是 auth-fetch 见 403 就清 localStorage，
  一次对不上就永久失效，之后每次点都只剩这句话。

修：
  服务端把「没带令牌 / 令牌不对」分成 TOKEN_MISSING / TOKEN_INVALID（原来一律 FORBIDDEN）；
  auth-fetch 只在 TOKEN_INVALID 时清缓存，并按码给人话；
  todo.html 把友好的原因写在按钮上，并给「🔑 设置令牌」入口 + 令牌状态。

一阶 坏件必红：无令牌 ⇒ 403 TOKEN_MISSING；错令牌 ⇒ 403 TOKEN_INVALID（都不是含糊的 FORBIDDEN）
二阶 好件必绿：真令牌 + 不存在的 id ⇒ 404 NOT_FOUND（说明鉴权已过、服务端在办正事）
三阶 负控在场：① 探针不得落任何裁决（账本字节数不变）② 用错令牌绝不能被当成"通过了"
"""
import json
import os
import pathlib
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
BASE = os.environ.get("REVIEWS_LOCAL", "http://127.0.0.1:8300")
TOKEN = open(os.path.expanduser("~/.config/cog/web-token"), encoding="utf-8").read().strip()
RUL = ROOT / "reviews-site" / "data" / "rulings.jsonl"

FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if not cond and detail else ""))
    if not cond:
        FAILS.append(name)


def post(body, token=None):
    req = urllib.request.Request(BASE + "/api/rulings/choice", method="POST",
                                data=json.dumps(body).encode("utf-8"),
                                headers={"Content-Type": "application/json"})
    if token is not None:
        req.add_header("X-Cog-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        raw = e.read()
        try:
            return e.code, json.loads(raw or b"{}")
        except Exception:
            return e.code, {"raw": raw[:120].decode("utf-8", "replace")}


def code_of(j):
    e = j.get("error")
    if isinstance(e, dict):
        return e.get("code") or e.get("reason") or ""
    return j.get("code") or ""


def main():
    body = {"id": "__probe_no_such_id__", "choice": "A", "by": "总裁", "note": ""}

    print("[一阶] 坏件必红：错误必须能分辨")
    s, j = post(body)
    chk("无令牌 ⇒ 403 + TOKEN_MISSING（不再是含糊的 FORBIDDEN）",
        s == 403 and code_of(j) == "TOKEN_MISSING", (s, code_of(j), j))
    s, j = post(body, "wrong-token")
    chk("错令牌 ⇒ 403 + TOKEN_INVALID", s == 403 and code_of(j) == "TOKEN_INVALID", (s, code_of(j), j))
    s, j = post({"id": "x", "choice": "A", "by": "陈小九"})
    chk("冒充他人身份（无令牌）⇒ 仍 403", s == 403, (s, code_of(j)))

    print("[二阶] 好件必绿：鉴权通过、服务端办正事")
    s, j = post(body, TOKEN)
    chk("真令牌 + 不存在 id ⇒ 404 NOT_FOUND（不是 403）", s == 404 and code_of(j) == "NOT_FOUND", (s, code_of(j), j))
    s, j = post({"id": "__probe__", "choice": "Z", "by": "总裁"}, TOKEN)
    chk("真令牌 + 非法 choice ⇒ 4xx 参数校验（证明已过鉴权）", 400 <= s < 500 and code_of(j) != "TOKEN_INVALID",
        (s, code_of(j)))

    print("[三阶] 负控：探针不许留下裁决")
    before = RUL.stat().st_size if RUL.exists() else 0
    post(body, TOKEN)
    post(body)
    after = RUL.stat().st_size if RUL.exists() else 0
    chk("裁决账本字节数不变（探针未落任何东西）", before == after, (before, after))

    print("[前端接线] 页面自身可判的部分")
    html = urllib.request.urlopen(BASE + "/todo.html", timeout=15).read().decode("utf-8", "replace")
    chk("todo.html 不再把一切失败说成「API不可用」", 'error:"API不可用"' not in html)
    chk("todo.html 有 TOKEN_MISSING 的人话提示", "缺总裁令牌" in html)
    chk("todo.html 有「设置令牌」入口", "设置令牌" in html and "cogTokenPrompt" in html)
    af = urllib.request.urlopen(BASE + "/auth-fetch.js", timeout=15).read().decode("utf-8", "replace")
    chk("auth-fetch 只在 TOKEN_INVALID 时清缓存", 'code === "TOKEN_INVALID" && method !== "GET"' in af)
    chk("auth-fetch 提供一键设置（cogTokenSet/Prompt）", "cogTokenSet" in af and "cogTokenPrompt" in af)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（错令牌红且可分辨 / 真令牌绿 / 探针不落账）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
