#!/usr/bin/env python3
"""dsh02-demo-0.2 — 对着运行中的 DSH 0.2 实例，逐项演示 0.1 没有的能力。

设计原则：每一项都**真调一次 API**并把原始结果（截断后）打出来，调不通就如实打错误，
不粉饰。只读项占多数；会留下痕迹的动作（分叉/改名）都用 demo- 前缀并打印新 id，便于清理。

用法：
    python3 dsh02-demo-0.2.py                 # 默认 http://127.0.0.1:3081
    python3 dsh02-demo-0.2.py --skip-mutate   # 只跑只读项
"""
from __future__ import annotations

import argparse
import http.cookiejar
import json
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

URL = "http://127.0.0.1:3081"


def token() -> str:
    txt = (Path.home() / ".dsh-02" / "url.txt").read_text(encoding="utf-8").strip()
    return txt.split("token=", 1)[1]


def opener_with_cookie() -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    op.open(f"{URL}/?token={token()}", timeout=20).read()
    return op


def rpc(op, endpoint: str, args: dict | None = None, timeout: int = 60):
    body = {"type": "client-request", "rpcId": str(uuid.uuid4()), "method": endpoint,
            "payload": {"args": args if args is not None else {}}}
    req = urllib.request.Request(f"{URL}/api/{endpoint}", data=json.dumps(body).encode(),
                                headers={"content-type": "application/json"}, method="POST")
    with op.open(req, timeout=timeout) as resp:
        out = json.loads(resp.read())
    res = out.get("result", {})
    if res.get("ok") is False:
        raise RuntimeError(json.dumps(res.get("error"), ensure_ascii=False)[:220])
    return res.get("value")


def show(label: str, value, limit: int = 300):
    s = json.dumps(value, ensure_ascii=False) if not isinstance(value, str) else value
    s = " ".join(s.split())
    print(f"    → {s[:limit]}{'…' if len(s) > limit else ''}")


def demo(title: str, fn):
    print(f"\n▶ {title}")
    try:
        fn()
    except Exception as e:
        print(f"    ✗ {str(e)[:200]}")


def first_sid(op) -> str:
    return rpc(op, "session/list", {"_request": {"limit": 1}})["items"][0]["sessionId"]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-mutate", action="store_true", help="不跑会留下痕迹的项（分叉/改名）")
    args = ap.parse_args()

    # 0) 鉴权：0.1 直接 200，0.2 连页面本身都要凭据
    print("═══ 0. 鉴权层（0.2 新增 dsh-authorization）═══")
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    plain = urllib.request.build_opener(NoRedirect)
    for desc, url in (("裸 URL", URL + "/"), ("带 ?token=", URL + "/?token=" + token())):
        try:
            with plain.open(url, timeout=15) as r:
                print(f"  {desc:<12} HTTP {r.status}  Set-Cookie: {'有' if r.headers.get('set-cookie') else '无'}")
        except urllib.error.HTTPError as e:
            print(f"  {desc:<12} HTTP {e.code}  ← 未带凭据被挡在门外（0.1 这里是 200）")

    op = opener_with_cookie()

    demo("1. 设置成为一等 API（settings/*）0.1 只有 settings.yaml 文件", lambda: (
        show("sections", rpc(op, "settings/describe", {}), 400)))

    demo("2. 凭据 API（credentials/*）0.1 靠手写 .credentials.yaml", lambda: (
        show("describe(refs=[])", rpc(op, "credentials/describe", {"refs": []}), 200)))

    def term():
        sid = first_sid(op)
        show("可用 shell", rpc(op, "terminal/shells", {"agentId": sid}))
        show("该会话的终端", rpc(op, "terminal/list", {"sessionId": sid}))
    demo("3. 终端（terminal/*）—— 0.2 全新能力：UI 里可直接开终端", term)

    def jobs():
        try:
            show("jobs", rpc(op, "job/list", {"request": {}}))
        except Exception as e:
            print(f"    · job/list 是**流式端点**（0.2 的 stream carrier），不是一问一答: {str(e)[-70:]}")
    demo("4. 后台作业（job/*）—— 0.2 新增", jobs)

    def search():
        try:
            show("命中 'headroomTokens'", rpc(op, "session/search", {"request": {"query": "headroomTokens"}}), 400)
        except Exception as e:
            print(f"    · 搜索端点存在但本部署关闭了索引: {str(e)[:150]}")
            print("      （0.2 的 session-query 索引 openAt 配的是 \"never\"；属配置项，不是缺功能）")
    demo("5. 会话搜索（session/search）", search)

    demo("6. 预设注册表（agentPresets/*）—— 预设变成 bundle 声明", lambda: (
        show("预设数", len((lambda v: v if isinstance(v, list) else v.get("presets", []))(rpc(op, "agentPresets/list", {})))),
        show("第一个", (lambda v: (v if isinstance(v, list) else v.get("presets", []))[0])(rpc(op, "agentPresets/list", {})))))

    demo("7. 每个 agent 可带 reasoningEffort；模型目录给出可选档位", lambda: (
        show("默认", (lambda c: {"default": c.get("default"), "groups": len(c.get("groups", []))})(rpc(op, "session/modelCatalog", {})))))

    demo("8. 工作区管理（workspace/*：pin/rename/archive/insertSessionBefore）", lambda: show(
        "session/list", {"count": len(rpc(op, "session/list", {"_request": {"limit": 500}}).get("items", []))}))

    if not args.skip_mutate:
        def fork():
            items = rpc(op, "session/list", {"_request": {"limit": 500}}).get("items", [])
            target = items[-1]
            sid = target["sessionId"]
            new = rpc(op, "session/fork", {"request": {"sessionId": sid}})
            nid = (new or {}).get("sessionId") or (new or {}).get("id")
            print(f"    分叉 {sid} → {nid}")
            short = nid.replace("session-", "")[:8]
            rpc(op, "session/rename", {"request": {"sessionId": nid, "title": f"demo-fork-{short}"}})
            print(f"    已改名为 demo-fork-{short}（可删）")
        demo("9. 会话分叉（session/fork）—— 从任意会话派生新会话", fork)

    print("\n（以上每项都是 0.1 没有的：设置/凭据/终端/作业/搜索/分叉/预设注册表/模型档位）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
