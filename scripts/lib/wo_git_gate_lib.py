#!/usr/bin/env python3
"""Shared Git helpers for wo-git-*-gate.py scripts."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

VC = Path(__file__).resolve().parents[2]


def repo_root(start: Path | None = None) -> Path:
    candidates: list[Path] = []
    if start is not None:
        candidates.append(start)
    candidates.extend([Path.cwd(), VC])
    seen: set[str] = set()
    for root in candidates:
        key = str(root.resolve()) if root.exists() else str(root)
        if key in seen:
            continue
        seen.add(key)
        p = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            check=False,
        )
        if p.returncode == 0:
            return Path(p.stdout.strip())
    raise RuntimeError(f"not a git repository (tried: {candidates})")


def git_cmd(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    p = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if check and p.returncode != 0:
        err = (p.stderr or p.stdout or "").strip()
        raise RuntimeError(f"git {' '.join(args)} failed ({p.returncode}): {err}")
    return p


def current_branch(repo: Path) -> str:
    p = git_cmd(repo, "rev-parse", "--abbrev-ref", "HEAD", check=False)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or p.stdout).strip())
    return p.stdout.strip()


def is_tracked(repo: Path, rel_path: str) -> bool:
    p = git_cmd(repo, "ls-files", "--error-unmatch", "--", rel_path, check=False)
    return p.returncode == 0


def normalize_repo_path(repo: Path, path: str) -> str:
    p = Path(path)
    if p.is_absolute():
        try:
            return str(p.resolve().relative_to(repo.resolve()))
        except ValueError as e:
            raise ValueError(f"path outside repo: {path}") from e
    return path.replace("\\", "/")


def list_dirty_paths(repo: Path) -> dict[str, list[str]]:
    """Return staged/unstaged/untracked path lists (repo-relative)."""
    staged: set[str] = set()
    unstaged: set[str] = set()
    untracked: set[str] = set()

    diff_cached = git_cmd(repo, "diff", "--cached", "--name-only", check=False)
    if diff_cached.returncode == 0 and diff_cached.stdout.strip():
        staged.update(diff_cached.stdout.strip().splitlines())

    diff = git_cmd(repo, "diff", "--name-only", check=False)
    if diff.returncode == 0 and diff.stdout.strip():
        unstaged.update(diff.stdout.strip().splitlines())

    status = git_cmd(repo, "status", "--porcelain", check=False)
    if status.returncode == 0:
        for line in status.stdout.splitlines():
            if len(line) < 4:
                continue
            path = line[3:].strip()
            if " -> " in path:
                path = path.split(" -> ", 1)[1]
            if line.startswith("??"):
                untracked.add(path)
    return {
        "staged": sorted(staged),
        "unstaged": sorted(unstaged),
        "untracked": sorted(untracked),
    }


def path_in_scope(rel: str, scope_prefixes: list[str]) -> bool:
    rel = rel.replace("\\", "/")
    for prefix in scope_prefixes:
        prefix = prefix.rstrip("/")
        if rel == prefix or rel.startswith(prefix + "/"):
            return True
    return False


def load_wo(wo_id_or_path: str) -> tuple[dict, Path]:
    p = Path(wo_id_or_path)
    if p.suffix == ".json" and p.is_file():
        fp = p.resolve()
    else:
        wid = wo_id_or_path.strip()
        name = wid if wid.endswith(".json") else f"{wid}.json"
        if not name.startswith("WO-"):
            name = f"WO-{name}"
        fp = (VC / "data/work-orders" / name).resolve()
    if not fp.is_file():
        raise FileNotFoundError(fp)
    return json.loads(fp.read_text(encoding="utf-8")), fp


def gate_report(ok: bool, checks: list[dict], failures: list[str]) -> dict:
    return {"ok": ok, "checks": checks, "failures": failures}


def emit_report(report: dict, gate: bool) -> int:
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if gate:
        return 0 if report.get("ok") else 1
    return 0 if report.get("ok") else 1
