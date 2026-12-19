#!/usr/bin/env python3
"""PB-006 判据④ CI 门禁 —— tools/*.py 的 `--help` 必须 exit 0 且零写。

用法：
  python3 tools/help-gate.py                     # 全扫 tools/*.py（顶层）
  python3 tools/help-gate.py <tool.py ...>        # 指定工具（相对仓库根的路径）
  python3 tools/help-gate.py --timeout 30         # 单工具超时秒数（默认 20）
  python3 tools/help-gate.py --strict             # 不排除 timer 备份噪声

红判据（任一命中 = 红，进程 exit 1）：
  R1 `--help` 前后 git status 集合出现新增/变更条目（写产物）
  R2 退出码非 0（`--help` 必须 exit 0）
  R3 超时挂起（daemon 型工具 `--help` 挂起即违规）
绿：全过，exit 0。

已知噪声排除（非 --strict）：reports/version-audit/pending-rulings-backup-*
  （auto-president-todo timer 周期性产物，与本门禁无关；--strict 下不排除）。
"""
import fnmatch
import os
import subprocess
import sys
import time
from pathlib import Path

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
NOISE_PATTERNS = ("reports/version-audit/pending-rulings-backup-*",)


def git_status_set():
    """仓库脏文件集合（相对路径；含 M / ?? / D / A 等全部条目）"""
    out = subprocess.run(
        ["git", "-C", str(ROOT), "status", "--porcelain"],
        capture_output=True, text=True, timeout=90).stdout
    s = set()
    for line in out.splitlines():
        if len(line) > 3 and line[3:]:
            s.add(line[3:].strip())
    return s


def is_noise(p):
    return any(fnmatch.fnmatch(p, pat) for pat in NOISE_PATTERNS)


def check_tool(rel, timeout, strict):
    """返回 (red: bool, detail: str)"""
    tool = ROOT / rel
    if not tool.exists():
        return True, f"文件不存在: {rel}"
    before = git_status_set()
    t0 = time.time()
    try:
        proc = subprocess.run(
            [sys.executable, str(tool), "--help"],
            capture_output=True, text=True, timeout=timeout, cwd=ROOT)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        return True, f"R3 超时挂起（>{timeout}s，daemon 型 `--help` 挂起即违规）"
    after = git_status_set()
    writes = after - before
    if not strict:
        writes = {w for w in writes if not is_noise(w)}
    dt = round(time.time() - t0, 1)
    if writes:
        sample = ", ".join(sorted(writes)[:3])
        return True, f"R1 `--help` 有写产物: {sample}" + (f" …共 {len(writes)}" if len(writes) > 3 else "")
    if rc != 0:
        stderr_tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-1:]
        return True, f"R2 退出码 {rc}（须为 0）{(' | ' + stderr_tail[0]) if stderr_tail else ''}"
    return False, f"rc=0 零写（{dt}s）"


def main():
    ap = _UP(description="PB-006 判据④：`--help` 零写 + exit 0 CI 门禁")
    ap.add_argument("tools", nargs="*", help="要检查的工具（默认全扫 tools/*.py 顶层）")
    ap.add_argument("--timeout", type=int, default=20, help="单工具超时秒数（默认 20）")
    ap.add_argument("--strict", action="store_true", help="不排除 timer 备份噪声")
    a = ap.parse_args()

    if a.tools:
        targets = [t if t.startswith("tools/") else os.path.join("tools", t) for t in a.tools]
    else:
        targets = sorted("tools/" + p for p in os.listdir(ROOT / "tools") if p.endswith(".py"))

    reds = []
    for rel in targets:
        red, detail = check_tool(rel, a.timeout, a.strict)
        print(f"{'RED' if red else 'OK '}  tools/{os.path.basename(rel):<42} {detail}")
        if red:
            reds.append((rel, detail))

    print(f"\nTOTAL: {len(targets) - len(reds)}/{len(targets)} GREEN"
          + (f" | {len(reds)} RED: " + "; ".join(f"{r} ({d})" for r, d in reds[:5]) if reds else ""))
    sys.exit(1 if reds else 0)


if __name__ == "__main__":
    main()
