#!/usr/bin/env python3
"""读取 DSH 0.2.x Web 实例的"预设名册"（agentPresets/list），报告哪些预设激活失败。

为什么需要它：**预设的激活失败不进 boot 日志**。
    boot 只报 Loader 条目失败（"dsh: warning: N entry did not activate"），
    而预设是 `@deepseek-ai/dsh-agent-preset` 注册的定义，它的失败记录在名册里
    （`broken` 字段）——早期实测：boot 日志干净，但 30 个预设全是 broken。

协议（源码定位：dsh-client-connection/lib/client.js → client/rpc.js）：
    POST /api/<endpoint>   body={"type":"client-request","rpcId":<uuid>,
                                 "method":"<endpoint>","payload":{"args":{...}}}
    鉴权：先访问 /?token=<启动 token> 拿 dsh-auth-* cookie
    endpoint = "<namespace>/<method>"（dsh-typert-registry: typertEndpoint）

用法：
    python3 dsh02-check-roster.py --url http://127.0.0.1:3099 --token <token>
    python3 dsh02-check-roster.py --url ... --log-file /tmp/boot.log   # 从日志里抓 token
退出码：0 全部正常；1 有 broken；2 连接/协议错误。
"""
from __future__ import annotations

import http.cookiejar
import json
import re
import sys
import urllib.request
import uuid
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402


def opener_with_cookies() -> urllib.request.OpenerDirector:
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def login(opener, url: str, token: str) -> None:
    try:
        opener.open(f"{url}/?token={token}", timeout=20).read()
    except urllib.error.HTTPError as e:      # 303 跳转会被自动跟随；非 2xx 也继续试
        if e.code not in (301, 302, 303, 307, 308):
            raise


def rpc(opener, url: str, endpoint: str, args: dict | None = None):
    body = {
        "type": "client-request",
        "rpcId": str(uuid.uuid4()),
        "method": endpoint,
        "payload": {"args": args or {}},
    }
    req = urllib.request.Request(
        f"{url}/api/{endpoint}",
        data=json.dumps(body).encode(),
        headers={"content-type": "application/json"},
        method="POST",
    )
    with opener.open(req, timeout=60) as resp:
        out = json.loads(resp.read())
    result = out.get("result", {})
    if not result.get("ok", True):
        raise RuntimeError(f"{endpoint} 失败: {json.dumps(result.get('error'), ensure_ascii=False)}")
    return result.get("value", result)


def main() -> int:
    ap = _UP()
    ap.add_argument("--url", default="http://127.0.0.1:3099")
    ap.add_argument("--token", default="")
    ap.add_argument("--log-file", default="")
    ap.add_argument("--prefix", default="vcompany", help="只关注这些前缀的预设")
    ap.add_argument("--json", action="store_true", help="原样输出 JSON")
    args = ap.parse_args()

    token = args.token
    if not token and args.log_file:
        m = re.search(r"token=([A-Za-z0-9_-]+)", Path(args.log_file).read_text(errors="ignore"))
        token = m.group(1) if m else ""
    if not token:
        print("需要 --token 或 --log-file（从里面抓启动 token）", file=sys.stderr)
        return 2

    op = opener_with_cookies()
    try:
        login(op, args.url, token)
        value = rpc(op, args.url, "agentPresets/list")
    except Exception as e:
        print(f"RPC 失败: {type(e).__name__}: {e}", file=sys.stderr)
        return 2

    rows = value.get("presets", [])
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    mine = [r for r in rows if r["id"].startswith(args.prefix)]
    others = [r for r in rows if not r["id"].startswith(args.prefix)]
    broken = [r for r in mine if r.get("broken")]

    print(f"名册共 {len(rows)} 个预设：关注前缀 '{args.prefix}' {len(mine)} 个，其它 {len(others)} 个")
    print(f"默认预设：{[r['id'] for r in rows if r.get('isDefault')]}")
    print(f"其它预设：{[r['id'] for r in others]}")
    print()
    if not broken:
        print(f"✅ {len(mine)} 个预设全部激活正常")
        for r in mine:
            print(f"   OK  {r['id']:<34} {r.get('name','')}")
        return 0
    print(f"❌ {len(broken)}/{len(mine)} 个预设激活失败：")
    for r in broken:
        print(f"   BROKEN {r['id']}")
        for line in str(r["broken"]).splitlines():
            print(f"          {line}")
    ok = [r for r in mine if not r.get("broken")]
    if ok:
        print(f"\n（另有 {len(ok)} 个正常：{[r['id'] for r in ok]}）")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
