#!/usr/bin/env python3
"""dsh-session-repair-toolcall.py —— 修「会话日志里 tool-call id 为空」导致的打不开

## 背景（2026-11-09 事故，陈小九-Main）
cursor-sdk / grok-4.6 通道返回的 tool-call 里，id 出现空字符串（还有的 id 被拼成
`call-<uuid>-4\\nfc_<uuid>_1` 这种带换行的两段）。DSH 的 v4 校验器 `text()` 要求
tool call id 必须是**非空字符串**，于是：

    stored session "…" is corrupt: SessionFormatError: tool call id requires a nonempty string

一条坏记录 ⇒ 整个会话历史打不开。而校验只在**读**路径上，**写**路径不拦 ⇒ 坏数据照样落盘。

## 修法（已端到端验证：隔离实例 session/page 可加载 203 条记录）
1. 删掉 `assistant/message.content` 里 id 为空的 tool-call 块；
2. 删掉 id 为空的孤立 `tool/call` 事件（否则校验器报 “has no advertised tool lifecycle”）；
3. 按 DSH 的 zstd 布局重写：**第一帧只放会话头一行**，其余全部放第二帧
   （整篇压成一个帧会被判 “first frame is not exactly one header line”）。

## 用法
    dsh-session-repair-toolcall.py --check  <session.v4.jsonl.zstd>   # 只检测（退出码 1=有问题）
    dsh-session-repair-toolcall.py --repair <session.v4.jsonl.zstd>   # 修复（先备份，默认 --dry-run 之外才真写）
    dsh-session-repair-toolcall.py --repair <path> --dry-run          # 只报会改什么
    dsh-session-repair-toolcall.py --scan [--within-min 15]           # 扫最近改过的会话并修复
"""
from __future__ import annotations

import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

SESSIONS_ROOT = pathlib.Path("/home/cx/.dsh-02/sessions")
SKIP_SUFFIXES = (".bak", ".lock")


def _decode(path: pathlib.Path) -> list[str]:
    """整份解压成行（zstd -dc -- 必须带 --，会话目录名以 -- 开头会被当成选项）。"""
    r = subprocess.run(["zstd", "-dc", "--", str(path)], capture_output=True)
    if r.returncode != 0:
        raise RuntimeError(f"zstd 解压失败: {r.stderr.decode('utf-8', 'replace')[:200]}")
    return r.stdout.decode("utf-8", "replace").splitlines()


def find_bad(lines: list[str]) -> dict:
    """返回空 id 的 tool-call 块与孤立 tool/call 事件。"""
    empty_blocks: list[int] = []          # assistant/message 行号
    empty_calls: list[int] = []           # tool/call 行号
    for i, line in enumerate(lines):
        if '"tool-call"' not in line and '"tool/call"' not in line:
            continue
        try:
            e = json.loads(line)
        except Exception:
            continue
        t = e.get("type")
        d = e.get("data") or {}
        if t == "assistant/message":
            parts = ((d.get("message") or {}).get("content")) or []
            bad = [p for p in parts if isinstance(p, dict) and p.get("type") == "tool-call"
                   and not str(p.get("id") or "").strip()]
            if bad:
                empty_blocks += [i] * len(bad)
        elif t == "tool/call":
            if not str(d.get("callId") or "").strip():
                empty_calls.append(i)
    return {"blocks": empty_blocks, "calls": empty_calls}


def repair(path: pathlib.Path, dry_run: bool = False) -> dict:
    t0 = time.time()
    lines = _decode(path)
    bad = find_bad(lines)
    if not bad["blocks"] and not bad["calls"]:
        return {"ok": True, "changed": False, "lines": len(lines)}

    drop_calls = set(bad["calls"])
    fixed: list[str] = []
    dropped_blocks = 0
    for i, line in enumerate(lines):
        if i in drop_calls:
            continue
        if i in set(bad["blocks"]):
            e = json.loads(line)
            msg = (e.get("data") or {}).get("message") or {}
            parts = msg.get("content") or []
            keep = [p for p in parts if not (isinstance(p, dict) and p.get("type") == "tool-call"
                                              and not str(p.get("id") or "").strip())]
            dropped_blocks += len(parts) - len(keep)
            msg["content"] = keep
            line = json.dumps(e, ensure_ascii=False)
        fixed.append(line)

    info = {
        "ok": True,
        "changed": True,
        "lines_before": len(lines),
        "lines_after": len(fixed),
        "dropped_tool_calls": len(drop_calls),
        "dropped_blocks": dropped_blocks,
        "dry_run": dry_run,
    }
    if dry_run:
        return info

    # 备份 → 按 DSH 的帧布局重写（第一帧只放会话头）
    bak = path.with_name(path.name + f".bak-toolcall-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(path, bak)
    with tempfile.TemporaryDirectory() as td:
        hdr = pathlib.Path(td) / "hdr.jsonl"
        rest = pathlib.Path(td) / "rest.jsonl"
        f1 = pathlib.Path(td) / "f1.zst"
        f2 = pathlib.Path(td) / "f2.zst"
        hdr.write_text(fixed[0] + "\n", encoding="utf-8")
        rest.write_text("\n".join(fixed[1:]) + "\n", encoding="utf-8")
        for src, dst in ((hdr, f1), (rest, f2)):
            subprocess.run(["zstd", "-q", "-3", "-f", str(src), "-o", str(dst)], check=True)
        tmp_out = path.with_name(path.name + ".repairing")
        with open(tmp_out, "wb") as out:
            for part in (f1, f2):
                out.write(part.read_bytes())
        tmp_out.replace(path)
    info["backup"] = str(bak)
    info["seconds"] = round(time.time() - t0, 1)
    return info


def scan(within_min: int, fix: bool) -> list[dict]:
    cutoff = time.time() - within_min * 60
    out = []
    if not SESSIONS_ROOT.is_dir():
        return out
    for p in SESSIONS_ROOT.rglob("session.v4.jsonl.zstd"):
        try:
            if p.stat().st_mtime < cutoff:
                continue
            lines = _decode(p)
            bad = find_bad(lines)
            if not bad["blocks"] and not bad["calls"]:
                continue
            row = {"path": str(p), "blocks": len(bad["blocks"]), "calls": len(bad["calls"])}
            if fix:
                row.update(repair(p))
            out.append(row)
        except Exception as e:
            out.append({"path": str(p), "error": str(e)[:200]})
    return out


def main() -> int:
    ap = _UP()
    ap.add_argument("--check", metavar="LOG")
    ap.add_argument("--repair", metavar="LOG")
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--within-min", type=int, default=15)
    ap.add_argument("--fix", action="store_true", help="--scan 时真改（默认只报）")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    if a.check:
        p = pathlib.Path(a.check)
        bad = find_bad(_decode(p))
        if bad["blocks"] or bad["calls"]:
            print(f"❌ {p.name}: 空 id tool-call 块 {len(bad['blocks'])} 个 / 孤立 tool/call {len(bad['calls'])} 个")
            return 1
        print(f"✅ {p.name}: 无空 id")
        return 0

    if a.repair:
        info = repair(pathlib.Path(a.repair), dry_run=a.dry_run)
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    if a.scan:
        rows = scan(a.within_min, a.fix)
        print(json.dumps(rows, ensure_ascii=False, indent=2) if rows else "（最近会话无空 id 问题）")
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
