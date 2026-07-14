#!/usr/bin/env python3
"""Unit tests for wo-git-worktree-precheck.py (P0/P1/P2)."""
from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

VC = Path(__file__).resolve().parents[2]
PRECHECK = VC / "scripts/wo-git-worktree-precheck.py"


def _run_git(repo: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _init_repo(tmp: Path) -> Path:
    repo = tmp / "repo"
    repo.mkdir()
    _run_git(repo, "init", "-b", "main")
    _run_git(repo, "config", "user.email", "test@test.local")
    _run_git(repo, "config", "user.name", "Test")
    (repo / "tracked.txt").write_text("hello\n", encoding="utf-8")
    _run_git(repo, "add", "tracked.txt")
    _run_git(repo, "commit", "-m", "init")
    return repo


class TestWoGitWorktreePrecheck(unittest.TestCase):
    def test_gate_clean_repo(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _init_repo(Path(td))
            p = subprocess.run(
                [sys.executable, str(PRECHECK), "--gate"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
                env={**dict(__import__("os").environ), "VCOMPANY_ROOT": str(repo)},
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_require_tracked_pass(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _init_repo(Path(td))
            p = subprocess.run(
                [sys.executable, str(PRECHECK), "--require-tracked", "tracked.txt", "--gate"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
                env={**dict(__import__("os").environ), "VCOMPANY_ROOT": str(repo)},
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_require_tracked_fail_untracked(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _init_repo(Path(td))
            (repo / "new.txt").write_text("x\n", encoding="utf-8")
            p = subprocess.run(
                [sys.executable, str(PRECHECK), "--require-tracked", "new.txt", "--gate"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
                env={**dict(__import__("os").environ), "VCOMPANY_ROOT": str(repo)},
            )
            self.assertEqual(p.returncode, 1, p.stdout + p.stderr)

    def test_expect_branch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = _init_repo(Path(td))
            p = subprocess.run(
                [sys.executable, str(PRECHECK), "--expect-branch", "main", "--gate"],
                cwd=repo,
                capture_output=True,
                text=True,
                check=False,
                env={**dict(__import__("os").environ), "VCOMPANY_ROOT": str(repo)},
            )
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)


if __name__ == "__main__":
    raise SystemExit(unittest.main())
