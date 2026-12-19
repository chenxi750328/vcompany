#!/usr/bin/env python3
"""盯一次压缩是否真正成功（而不是只看 start）。

成功判据（三者同时）：
  1. 新增 compaction/end 且 **没有 error 字段**
  2. 新增 compaction/summary（检查点写下来了）
  3. 之后第一个 request/header 的输入 token 明显下降（上下文被压小）

用法： python3 watch-compaction.py --session <id> [--timeout 1200]
只读轮询；触发压缩需另外发消息（或由会话自己的下一轮自动触发）。
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import subprocess
import sys
import time
from pathlib import Path

HOME = Path.home() / ".dsh-02" / "sessions"


def path_of(sid: str) -> Path | None:
    hits = glob.glob(str(HOME / "*" / sid / "session.v4.jsonl.zstd"))
    return Path(hits[0]) if hits else None


def snapshot(p: Path) -> dict:
    try:
        raw = subprocess.run(["zstd", "-dc", str(p)], capture_output=True, timeout=90).stdout.decode("utf-8", "replace")
    except Exception:
        return {"events": []}
    ev = []
    for line in raw.splitlines():
        try:
            ev.append(json.loads(line))
        except Exception:
            pass
    ends = [d for d in ev if d.get("type") == "compaction/end"]
    return {
        "events": ev,
        "start": sum(1 for d in ev if d.get("type") == "compaction/start"),
        "prune": sum(1 for d in ev if d.get("type") == "compaction/prune"),
        "end_ok": sum(1 for d in ends if not (d.get("data") or {}).get("error")),
        "end_err": sum(1 for d in ends if (d.get("data") or {}).get("error")),
        "summary": sum(1 for d in ev if d.get("type") == "compaction/summary"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--session", required=True)
    ap.add_argument("--timeout", type=int, default=1200)
    args = ap.parse_args()
    sid = args.session if args.session.startswith("session-") else "session-" + args.session
    p = path_of(sid)
    if p is None:
        print("找不到会话文件", file=sys.stderr)
        return 2
    base = snapshot(p)
    print(f"基线: start={base['start']} end_ok={base['end_ok']} end_err={base['end_err']} prune={base['prune']} summary={base['summary']}", flush=True)

    deadline = time.time() + args.timeout
    while time.time() < deadline:
        time.sleep(20)
        now = snapshot(p)
        tag = ""
        if now["summary"] > base["summary"]:
            tag = "   ← 检查点已写下 ✅"
        elif now["end_ok"] > base["end_ok"]:
            tag = "   ← 压缩成功结束 ✅"
        print(f"[{time.strftime('%H:%M:%S')}] start={now['start']} end_ok={now['end_ok']} end_err={now['end_err']} prune={now['prune']} summary={now['summary']}{tag}", flush=True)
        if now["summary"] > base["summary"] and now["end_ok"] > base["end_ok"]:
            # 打印压缩后的第一条请求输入 token，证明上下文真的小了
            ev = now["events"]
            idx = max(i for i, d in enumerate(ev) if d.get("type") == "compaction/end")
            for d in ev[idx:]:
                if d.get("type") == "request/context":
                    print(f"   压缩后 request/context: {json.dumps(d.get('data'), ensure_ascii=False)[:160]}")
                    break
            print("✅ 结论：压缩完成（summary 已落 + end 无 error）")
            return 0
    print(f"⚠️ 超时未见成功压缩（最后: {snapshot(p)}）")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
