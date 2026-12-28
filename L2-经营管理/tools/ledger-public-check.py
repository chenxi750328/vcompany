#!/usr/bin/env python3
# ledger-public-check.py — Z-B9「真台账不出公司」机检
#
# 判据真源：docs/04-ops/四区分离与CI-CD建设方案_V2-草案.md §8.2 Z-B9（追溯 Z-R8；
#           §3.2 生产四个面 / V1.1 §9.1 总裁 2026-12-12「真台账不上 GitHub/Gitee」）
# 口径：配了 GitHub/Gitee 远端的仓，**跟踪的**台账类文件数为 0 ⇒ rc=0。
#   台账类口径（与方案 L36/L67 一致）：
#     git ls-files data/ reports/ reviews-site/data/ config/agnet/clones.json
#   例外：sim/ledger/（模拟台账，拆分方案数据面）不计。
#   无 GitHub/Gitee 远端的仓 ⇒ 不适用 ⇒ rc=0（明说「不适用」，不算绿也不算红）。
# 退出码：0=通过或不适用；1=违例（台账类文件 > 0）；2=用法/工具错误。
#
# 负控（R-20261211）：当前 dptest（约 7860 个台账类文件 + GitHub 远端）必须判红。
# 自证：tools/_test-ledger-public-check.py（坏例判红 / 净判绿 / 反例翻绿 + sim 例外）。
import argparse
import re
import subprocess
import sys

LEDGER_PATHS = ["data/", "reports/", "reviews-site/data/", "config/agnet/clones.json"]
PUBLIC_HOST_RE = re.compile(r"github\.com|gitee\.com", re.I)
SIM_EXCLUDE_RE = re.compile(r"(^|/)sim/ledger/")


def git(repo: str, *args):
    return subprocess.run(
        ["git", "-C", repo, *args], capture_output=True, text=True
    )


def public_remotes(repo: str):
    """返回 (远端列表, 错误)。None 列表 = 不是 git 仓或命令失败。"""
    r = git(repo, "remote", "-v")
    if r.returncode != 0:
        return None, r.stderr.strip()
    urls = set()
    for line in r.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            urls.add(parts[1])
    return sorted(urls), None


def ledger_files(repo: str):
    """返回 (kept, excluded_sim, 错误)。kept = 非 sim/ledger 的台账类跟踪文件。"""
    r = git(repo, "ls-files", "--", *LEDGER_PATHS)
    if r.returncode != 0:
        return None, None, r.stderr.strip()
    files = [f for f in r.stdout.splitlines() if f.strip()]
    kept = [f for f in files if not SIM_EXCLUDE_RE.search(f)]
    sim = [f for f in files if SIM_EXCLUDE_RE.search(f)]
    return kept, sim, None


def main() -> int:
    ap = argparse.ArgumentParser(description="Z-B9 真台账不出公司机检")
    ap.add_argument("--repo", default=".", help="仓库路径（默认当前目录）")
    ap.add_argument("--samples", type=int, default=5, help="判红时最多列几条样例")
    args = ap.parse_args()

    remotes, err = public_remotes(args.repo)
    if remotes is None:
        print(f"[ledger-public-check] 工具错误：不是 git 仓或 git 失败：{err}")
        return 2

    pub = [u for u in remotes if PUBLIC_HOST_RE.search(u)]
    if not pub:
        print(
            f"[ledger-public-check] {args.repo}：无 GitHub/Gitee 远端 ⇒ 不适用 ⇒ rc=0"
            f"（远端：{', '.join(remotes) or '无'}）"
        )
        return 0

    kept, sim, err = ledger_files(args.repo)
    if kept is None:
        print(f"[ledger-public-check] 工具错误：ls-files 失败：{err}")
        return 2

    print(f"[ledger-public-check] 仓库：{args.repo}")
    print(f"  公开远端：{', '.join(pub)}")
    print(
        f"  台账类跟踪文件：{len(kept)} 个（sim/ledger/ 例外 {len(sim)} 个已排除）"
        f"｜口径：{' '.join(LEDGER_PATHS)}"
    )
    if kept:
        for f in kept[: args.samples]:
            print(f"    ❌ {f}")
        if len(kept) > args.samples:
            print(f"    …（另 {len(kept) - args.samples} 个，--samples 可调）")
        print(
            "  ⇒ 违例（Z-B9）：真台账不得出现在 GitHub/Gitee 远端的仓里。"
            "处置方向：台账移出跟踪（git rm --cached + .gitignore）或换非公开远端，"
            "由仓 owner 裁决，本工具只判。"
        )
        return 1
    print("  ⇒ 通过：公开远端仓跟踪的台账类文件为 0")
    return 0


if __name__ == "__main__":
    sys.exit(main())