#!/usr/bin/env python3
"""check-tool-perms · tools/*.py 权限顾问检查（VP 2026-11-24 批：advisory 模式）

背景：`tools/` 下 `.py` 权限实测分布 `664×159 / 600×154 / 775×71 / 711×33 / 644×5`。
600 的文件换个用户就复核不了判据件——共享树上这是真实障碍，但**批量 chmod 别人的文件属越界**。
所以本工具只做顾问：列出暂存/新增的 `tools/*.py` 里权限不合适的，**不拦提交（rc=0）**。

用法：
  python3 tools/check-tool-perms.py --staged      # 只查本次暂存的新增/修改 py 文件（hook 用）
  python3 tools/check-tool-perms.py --all         # 全量盘点（只读）
  python3 tools/check-tool-perms.py --selftest    # 2 正 2 负

退出码：一律 0（顾问模式）。要"拦"需显式 `--strict`（目前无 VP 批准，未经批准不要接进 hook）。
"""
import os
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

GOOD = {"644", "664", "755", "775"}          # 可读、他人可复核
TOOLS_DIR = "tools"


def _modes(paths):
    out = {}
    for p in paths:
        try:
            m = os.stat(p).st_mode & 0o777
        except FileNotFoundError:
            continue
        out[p] = format(m, "03o")
    return out


def _staged_py():
    try:
        r = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=AM"],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return []
    return [l.strip() for l in (r.stdout or "").splitlines()
            if l.strip().startswith("tools/") and l.strip().endswith(".py")]


def _all_py():
    d = os.path.join(os.getcwd(), TOOLS_DIR)
    if not os.path.isdir(d):
        return []
    return [os.path.join(TOOLS_DIR, f) for f in sorted(os.listdir(d)) if f.endswith(".py")]


def report(paths, label):
    modes = _modes(paths)
    bad = {p: m for p, m in modes.items() if m not in GOOD}
    print(f"[perms-advisory] {label}: 检查 {len(modes)} 个文件，权限不在 {sorted(GOOD)} 的 {len(bad)} 个")
    for p, m in sorted(bad.items())[:20]:
        print(f"[perms-advisory]    {m}  {p}")
    if len(bad) > 20:
        print(f"[perms-advisory]    …另有 {len(bad)-20} 个")
    if bad:
        print("[perms-advisory] 修法：chmod 644 <文件>（本条**不阻塞提交**，rc=0）")
    return len(bad)


def selftest():
    """2 正 2 负：判定逻辑自测（不依赖真实文件权限）。"""
    cases = [
        ("正1 644 合规", "644", True),
        ("正2 664 合规", "664", True),
        ("负1 600 不合规", "600", False),
        ("负2 711 不合规", "711", False),
    ]
    ok = 0
    for name, mode, want in cases:
        got = mode in GOOD
        ok += (got == want)
        print(f"[{'PASS' if got == want else 'FAIL'}] {name} :: 合规={got} 期望={want}")
    print(f"\n自测 {ok}/{len(cases)} 通过")
    return 0 if ok == len(cases) else 1


def main():
    ap = _UP(description="tools/*.py 权限顾问检查")
    ap.add_argument("--staged", action="store_true", help="只查本次暂存新增/修改的 py")
    ap.add_argument("--all", action="store_true", help="全量盘点（只读）")
    ap.add_argument("--strict", action="store_true", help="不合规时 rc=1（默认不拦；须 VP 批准后才可接 hook）")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.all:
        n = report(_all_py(), "全量盘点")
    elif a.staged:
        paths = _staged_py()
        if not paths:
            print("[perms-advisory] 暂存区无 tools/*.py 变更")
            return 0
        n = report(paths, "暂存区")
    else:
        print("用法：--staged | --all | --selftest", file=sys.stderr)
        return 2
    return 1 if (a.strict and n) else 0


if __name__ == "__main__":
    sys.exit(main())
