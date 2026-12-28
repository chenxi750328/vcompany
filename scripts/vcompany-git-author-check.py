#!/usr/bin/env python3
"""校验 git commit Author 与 message 任务号 — 供 hook / vcompany-commit 调用。"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

def repo_root() -> Path:
    """触发 commit 的 worktree 根；勿用 Path(__file__)（hook 可能从主检出 scripts 被调用）。"""
    try:
        out = subprocess.check_output(
            ["git", "rev-parse", "--show-toplevel"],
            text=True,
        ).strip()
        if out:
            return Path(out)
    except (subprocess.CalledProcessError, FileNotFoundError):
        pass
    return Path(__file__).resolve().parents[1]


def authors_path(root: Path | None = None) -> Path:
    # TSK-DEL-0976 AC③: 老 data/ 已移出软件树；白名单随 L4 模板，data/ 仅兜底
    base = root or repo_root()
    for p in (
        base / "L4-能力资源" / "config" / "vcompany-git-authors.json",
        base / "data" / "vcompany-git-authors.json",
    ):
        if p.is_file():
            return p
    return base / "L4-能力资源" / "config" / "vcompany-git-authors.json"


def load_cfg(root: Path | None = None) -> dict:
    return json.loads(authors_path(root).read_text(encoding="utf-8"))


def git_author_ident(root: Path | None = None) -> str:
    cwd = str(root or repo_root())
    try:
        return subprocess.check_output(
            ["git", "var", "GIT_AUTHOR_IDENT"],
            cwd=cwd,
            text=True,
        ).strip()
    except subprocess.CalledProcessError:
        return ""


def parse_ident(ident: str) -> tuple[str, str]:
    m = re.match(r"^(.+?)\s+<([^>]+)>(?:\s+\d+\s+[+-]\d+)?$", ident.strip())
    if not m:
        return ident.strip(), ""
    return m.group(1).strip(), m.group(2).strip()


def allowed_names(cfg: dict) -> dict[str, dict]:
    authors = cfg.get("authors") or {}
    phase = cfg.get("phase") or {}
    if phase.get("allow_extra_authors"):
        return authors
    active = set(phase.get("active_roles") or ["president", "vp", "pm"])
    return {
        name: meta
        for name, meta in authors.items()
        if any(r in active for r in (meta.get("roles") or []))
    }


def check_author(cfg: dict, root: Path | None = None) -> list[str]:
    ident = git_author_ident(root)
    if not ident:
        return ["无法读取 GIT_AUTHOR_IDENT"]
    name, email = parse_ident(ident)
    allowed = allowed_names(cfg)
    if name not in allowed:
        hint = ", ".join(sorted(allowed))
        return [
            f"Author 非法: «{name}» <{email}>",
            f"建仓期允许: {hint}",
            "请用: scripts/vcompany-commit.sh --as vp|pm|syseng|president -m '[TASK] type: 摘要'",
        ]
    expect = allowed[name].get("email", "")
    if expect and email != expect:
        return [f"Author email 不符: 期望 <{expect}> 实际 <{email}>"]
    return []


def check_message(cfg: dict, msg: str) -> list[str]:
    if not cfg.get("require_task_id"):
        return []
    pat = cfg.get("task_id_pattern") or r"^\[[A-Z0-9"
    first = (msg.strip().splitlines() or [""])[0]
    if not re.match(pat, first):
        return [
            f"Commit 首行须含任务号，匹配 {pat}",
            "示例: [ORG-001] fix(vp): 小脑 wake 回收",
        ]
    return []


def main() -> int:
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--msg-file", help="commit-msg hook 传入的文件")
    args = p.parse_args()
    root = repo_root()
    ap = authors_path(root)
    if not ap.is_file():
        print(f"FAIL missing {ap} (repo_root={root})", file=sys.stderr)
        return 1
    cfg = load_cfg(root)
    errs: list[str] = []
    errs.extend(check_author(cfg, root))
    if args.msg_file:
        msg = Path(args.msg_file).read_text(encoding="utf-8")
        errs.extend(check_message(cfg, msg))
    if errs:
        print("vcompany git hook FAIL:", file=sys.stderr)
        for e in errs:
            print(f"  · {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
