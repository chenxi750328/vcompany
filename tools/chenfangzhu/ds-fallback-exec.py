#!/usr/bin/env python3
"""DeepSeek fallback executor — 路由器降级时调此脚本跑任务。

用法：python3 ds-fallback-exec.py <taskfile.json>
环境变量：DEEPSEEK_API_KEY
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from urllib.request import Request, urlopen

API = "https://api.deepseek.com/chat/completions"


def get_key() -> str | None:
    """从环境或 openclaw.json 读取 DEEPSEEK_API_KEY。"""
    key = os.environ.get("DEEPSEEK_API_KEY")
    if key:
        return key
    try:
        raw = Path("/root/.openclaw/openclaw.json").read_text(encoding="utf-8")
        import re
        m = re.search(r'"DEEPSEEK_API_KEY"\s*:\s*"(sk-[^"]+)"', raw)
        return m.group(1) if m else None
    except Exception:
        return None


def call_ds(prompt: str, key: str, model: str = "deepseek-chat") -> tuple[str, str]:
    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.7,
        "max_tokens": 4096,
    }).encode()
    req = Request(API, data=body, headers={
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    })
    try:
        resp = urlopen(req, timeout=120)
        data = json.loads(resp.read())
        text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
        return text.strip(), "done"
    except Exception as e:
        return str(e)[:500], "error"


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: ds-fallback-exec.py <taskfile.json>", file=sys.stderr)
        sys.exit(2)

    tf = Path(sys.argv[1])
    task = json.loads(tf.read_text(encoding="utf-8"))
    tid = task.get("id", tf.stem)
    prompt = task.get("prompt", "")
    key = get_key()

    if not key:
        result = "NO DEEPSEEK_API_KEY", "error"
    else:
        result = call_ds(prompt, key, os.environ.get("DS_FALLBACK_MODEL", "deepseek-chat"))

    output, status = result
    res = {
        "id": tid,
        "persona": task.get("persona", "?"),
        "status": status,
        "route": "ds-fallback",
        "model": "deepseek-chat",
        "output": output,
        "tokenNote": "DS Pro API fallback (Cursor超配额时期)",
    }
    out_dir = tf.parent.parent / "outbox"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{tid}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    done_dir = tf.parent.parent / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    try:
        os.replace(tf, done_dir / tf.name)
    except OSError:
        import shutil
        shutil.copy2(tf, done_dir / tf.name)
        tf.unlink(missing_ok=True)

    print(f"[ds-fallback] {tid} -> {status}")


if __name__ == "__main__":
    main()
