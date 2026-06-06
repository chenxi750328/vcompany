#!/usr/bin/env python3
"""陈方柱 headless 执行器 — 用 cursor-agent 非-opus 模型跑单个任务，写 outbox。

0 opus token：走 cursor-agent CLI（订阅内）。供 router 对 routine 任务调用，
也可被 opus 会话用于把 routine 子任务下放给 headless。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime

ROOT = "/home/cx/vcompany/data/chenfangzhu"
CA = os.path.expanduser("~/.local/bin/cursor-agent")
TIMEOUT = int(os.environ.get("CFZ_EXEC_TIMEOUT", "300"))


def run(task_file: str) -> str:
    task = json.load(open(task_file, encoding="utf-8"))
    tid = task.get("id") or os.path.splitext(os.path.basename(task_file))[0]
    model = task.get("model_hint") or "grok-4.3"
    prompt = task["prompt"]
    cwd = task.get("cwd") or "/home/cx/vcompany"
    start = datetime.now().astimezone().isoformat()
    try:
        p = subprocess.run(
            [CA, "-p", "--trust", "--output-format", "text", "--model", model, prompt],
            cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT,
        )
        output = (p.stdout or "").strip() or (p.stderr or "").strip()
        status = "done" if p.returncode == 0 else "error"
    except subprocess.TimeoutExpired:
        output, status = f"TIMEOUT after {TIMEOUT}s", "error"
    fin = datetime.now().astimezone().isoformat()
    res = {
        "id": tid, "status": status, "route": f"headless:{model}", "model": model,
        "output": output, "startedAt": start, "finishedAt": fin,
        "tokenNote": "headless cursor-agent: subscription, 0 opus token",
    }
    out_path = os.path.join(ROOT, "outbox", f"{tid}.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    json.dump(res, open(out_path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return out_path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("usage: chenfangzhu-exec.py <taskfile.json>", file=sys.stderr)
        sys.exit(2)
    print("WROTE", run(sys.argv[1]))
