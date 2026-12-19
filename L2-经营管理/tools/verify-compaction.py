#!/usr/bin/env python3
"""验证压缩是否恢复：向指定会话投一条消息，轮询会话日志看 compaction 事件是否出现。

背景：0.2 的 dsh-compaction-basic 因默认 headroomTokens=65536，对 64K 窗口模型算出
负的压力预算 → 永不压缩 → 上下文涨满 → 单轮只剩 ~130 token 可写 → max-tokens 级联。
修好后（headroomTokens: 4096）应立刻在该会话下一次请求上看到 compaction/start。

用法：
    python3 verify-compaction.py --session session-<id> [--prompt 继续] [--timeout 900]
退出码：0 看到压缩；1 超时未见；2 协议错误
"""
from __future__ import annotations

import argparse
import glob
import http.cookiejar
import json
import subprocess
import sys
import time
import urllib.request
import uuid
from pathlib import Path

URL = "http://127.0.0.1:3081"
HOME = Path.home() / ".dsh-02" / "sessions"


def login_token() -> str:
    txt = (Path.home() / ".dsh-02" / "url.txt").read_text(encoding="utf-8").strip()
    return txt.split("token=", 1)[1]


def rpc(opener, endpoint: str, args: dict, timeout: int = 120):
    body = {"type": "client-request", "rpcId": str(uuid.uuid4()), "method": endpoint,
            "payload": {"args": args}}
    req = urllib.request.Request(f"{URL}/api/{endpoint}", data=json.dumps(body).encode(),
                                headers={"content-type": "application/json"}, method="POST")
    with opener.open(req, timeout=timeout) as resp:
        out = json.loads(resp.read())
    res = out.get("result", {})
    if not res.get("ok", True):
        raise RuntimeError(f"{endpoint}: {json.dumps(res.get('error'), ensure_ascii=False)[:200]}")
    return res.get("value")


def session_file(sid: str) -> Path | None:
    hits = glob.glob(str(HOME / "*" / f"{sid}" / "session.v4.jsonl.zstd"))
    return Path(hits[0]) if hits else None


def counts(path: Path) -> dict:
    try:
        raw = subprocess.run(["zstd", "-dc", str(path)], capture_output=True, timeout=90).stdout.decode("utf-8", "replace")
    except Exception:
        return {}
    c = {"start": raw.count('"compaction/start"'), "end": raw.count('"compaction/end"'),
         "prune": raw.count('"compaction/prune"'), "summary": raw.count('"compaction/summary"'),
         "maxtok": raw.count('"kind": "max-tokens"')}
    return c


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--prompt", default="继续")
    ap.add_argument("--timeout", type=int, default=900)
    ap.add_argument("--skip-prompt", action="store_true")
    args = ap.parse_args()

    sid = args.session if args.session.startswith("session-") else "session-" + args.session
    path = session_file(sid)
    if path is None:
        print(f"找不到会话文件: {sid}", file=sys.stderr)
        return 2
    before = counts(path)
    print(f"会话 {sid}\n  日志: {path}\n  投递前: {before}", flush=True)

    jar = http.cookiejar.CookieJar()
    op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    tok = login_token()
    try:
        op.open(f"{URL}/?token={tok}", timeout=20).read()
    except Exception:
        pass

    if not args.skip_prompt:
        try:
            rpc(op, "session/prompt", {"request": {
                "requestId": str(uuid.uuid4()), "sessionId": sid, "mode": "queue",
                "content": [{"type": "text", "text": args.prompt}]}})
            print(f"  已投递: {args.prompt!r}", flush=True)
        except Exception as e:
            print(f"  投递失败: {e}", file=sys.stderr)
            return 2

    deadline = time.time() + args.timeout
    while time.time() < deadline:
        time.sleep(20)
        now = counts(path)
        grew = now.get("start", 0) > before.get("start", 0)
        print(f"  [{time.strftime('%H:%M:%S')}] {now}" + ("   ← 压缩已触发 ✅" if grew else ""), flush=True)
        if grew:
            print("✅ 结论：压缩恢复（compaction/start 出现）")
            return 0
    print(f"⚠️ {args.timeout}s 内未见到 compaction/start（最后: {counts(path)}）")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
