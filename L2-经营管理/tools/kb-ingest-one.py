#!/usr/bin/env python3
# ROLE: tool（无 rc 契约；失败返回非 0 供调用方判）
# -*- coding: utf-8 -*-
"""单文件进知识库（mem0 file 通道）· 陈正秋（llmops）

为什么单独写：`kb-ingest-docs.py` 只能整批扫 docs/ + reports/（2899 篇），
日报上站后需要「当天这一份立刻可检索」，不能等整批。

用法：
  python3 tools/kb-ingest-one.py reports/llm-daily/2026-12-07.md
  python3 tools/kb-ingest-one.py <路径> --scope company
  python3 tools/kb-ingest-one.py <路径> --dry-run

判据：成功打印 `[kb] <name> 切片 N 片 / 写入 M 条`；N==0 视为失败（rc=2）。
"""
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
COG = os.environ.get("COG_URL") or "http://127.0.0.1:8768"


def post(url: str, body: dict, timeout: int = 300) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__); return 1
    p = Path(args[0])
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        print(f"[kb] FATAL 文件不存在 {p}"); return 1
    scope = "company"
    if "--scope" in sys.argv:
        scope = sys.argv[sys.argv.index("--scope") + 1]
    name = str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else p.name
    content = p.read_text(encoding="utf8")
    if "--dry-run" in sys.argv:
        print(f"[kb] dry-run {name} {len(content)} 字符 scope={scope}"); return 0
    try:
        r = post(f"{COG}/ingest", {"content": content, "name": name, "scope": scope})
    except Exception as e:
        print(f"[kb] FATAL 入库失败 {e}"); return 1
    n = int(r.get("written") or r.get("chunks") or 0)
    print(f"[kb] {name} 切片 {r.get('chunks', '?')} 片 / 写入 {r.get('written', '?')} 条")
    return 0 if n > 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
