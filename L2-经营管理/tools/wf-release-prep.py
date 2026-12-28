#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wf-release-prep.py — STEP0 发布准备（默认只演练，不合并、不打 tag、不 push）

为什么要有这一件：
  「合并 main + 打 tag」是红线动作（须总裁 approve），但它前面的**检查**不该靠人记。
  这把检查固化成一条命令，并且**默认 dry-run**，只有 `--confirm` 才真动；动了也能一键回滚。

纪律（与本仓红线对齐）：
  * 不在主工作目录 `git checkout` / `rebase` / `reset --hard`：合并放到临时 worktree 里做
    （`git worktree add /tmp/wt-release-<ts> main`），主工作树一个文件都不动。
  * `--ff-only` 优先：能快进就快进；需要真合并时用 `--no-ff -s ours` 之类必须显式 `--allow-no-ff`。
  * push 与发布公告**不在本件范围内**：打完 tag 就停，由人来推。

用法：
  wf-release-prep.py                      # 演练：列 commit/文件/判据，打印将执行的命令
  wf-release-prep.py --confirm            # 真做：worktree 合并 + 打 tag
  wf-release-prep.py --confirm --tag X    # 自定义 tag
  wf-release-prep.py --rollback <tag>     # 删 tag（合并回滚只给命令，不自动 reset）

rc：0 成功 ｜ 2 参数/前置不满足（工作树脏、tag 已存在）｜ 3 git 操作失败
"""
import argparse
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC_BRANCH = os.environ.get("WF_RELEASE_SRC") or "feat/TSK-DEL-0432"
DST_BRANCH = os.environ.get("WF_RELEASE_DST") or "main"
DEFAULT_TAG = "step0-2026.12.06"
SCALE_PATHS = ("tools/", "openspec/", "docs/", "reports/", "VERSION", "CHANGELOG.md",
               "data/release/")


def sh(argv, cwd=ROOT, check=False):
    p = subprocess.run(argv, capture_output=True, text=True, cwd=cwd)
    if check and p.returncode != 0:
        print("❌ %s\n%s" % (" ".join(argv), (p.stderr or p.stdout)[:500]), file=sys.stderr)
        raise SystemExit(3)
    return p


def main():
    ap = argparse.ArgumentParser(description="STEP0 发布准备（默认演练）")
    ap.add_argument("--confirm", action="store_true", help="真做：合并 + 打 tag")
    ap.add_argument("--tag", default=DEFAULT_TAG)
    ap.add_argument("--allow-no-ff", action="store_true", help="允许非快进合并（默认只允许 ff）")
    ap.add_argument("--rollback", default=None, metavar="TAG", help="删掉某个 tag")
    ap.add_argument("--tag-only", action="store_true",
                    help="只打 tag 不合并（目标分支已与源分叉时的正确姿势）")
    ap.add_argument("--allow-diverged", action="store_true",
                    help="允许在目标分支落后很多时仍做合并（危险，需明确理由）")
    a = ap.parse_args()

    if a.rollback:
        p = sh(["git", "tag", "-d", a.rollback])
        print((p.stdout or p.stderr).strip())
        print("合并回滚不在本件自动执行；如需回退分支，请人工在临时 worktree 里操作（见文件头）。")
        return 0 if p.returncode == 0 else 3

    # ── 前置检查 ──────────────────────────────────────────────
    print("=" * 72)
    print("STEP0 发布准备 · 源=%s → 目标=%s · tag=%s · 模式=%s"
          % (SRC_BRANCH, DST_BRANCH, a.tag, "真做" if a.confirm else "演练"))
    print("=" * 72)

    problems = []
    v = sh(["git", "rev-parse", "--exists", "refs/tags/%s" % a.tag])
    if v.returncode == 0 and (v.stdout or "").strip() == "0":
        problems.append("tag %s 已存在（要重打请先 --rollback %s）" % (a.tag, a.tag))
    for ref in (SRC_BRANCH, DST_BRANCH):
        if sh(["git", "rev-parse", "--verify", ref]).returncode != 0:
            problems.append("分支不存在：%s" % ref)

    # 分叉体检：目标分支若不是源分支的祖先，合并会把"别人那些提交"一起搬过去
    ahead = int((sh(["git", "rev-list", "--count", "%s..%s" % (DST_BRANCH, SRC_BRANCH)]).stdout or "0").strip() or 0)
    behind = int((sh(["git", "rev-list", "--count", "%s..%s" % (SRC_BRANCH, DST_BRANCH)]).stdout or "0").strip() or 0)
    is_anc = sh(["git", "merge-base", "--is-ancestor", DST_BRANCH, SRC_BRANCH]).returncode == 0
    print("\n分叉体检：源领先目标 %d 条 ｜ 目标领先源 %d 条 ｜ 目标是否为源祖先 = %s"
          % (ahead, behind, "是（可快进）" if is_anc else "否（已分叉）"))
    if not is_anc and ahead > 100 and not a.allow_diverged and not a.tag_only:
        problems.append(
            "目标分支 %s 已与源分叉且落后 %d 条：直接合并会把 %d 条提交（%s 个文件）一并搬进 %s。"
            "若只想交付版本，请用 --tag-only；若确需合并，加 --allow-diverged 并说明理由。"
            % (DST_BRANCH, ahead, ahead, "大量", DST_BRANCH))

    log = sh(["git", "log", "--oneline", "%s..%s" % (DST_BRANCH, SRC_BRANCH)])
    commits = [l for l in (log.stdout or "").splitlines() if l.strip()]
    if not commits and not a.tag_only:
        problems.append("目标分支已包含源分支全部提交（没有要合的东西）")

    stat = sh(["git", "diff", "--stat", "%s...%s" % (DST_BRANCH, SRC_BRANCH)])
    files = [l for l in (stat.stdout or "").splitlines() if l.strip()]

    print("\n将合入的提交（%d 条）：" % len(commits))
    for c in commits[:40]:
        print("  " + c)
    if len(commits) > 40:
        print("  …（共 %d 条）" % len(commits))
    print("\n将带入的改动（末尾统计行）：\n  " + (files[-1] if files else "（无）"))

    dirty = sh(["git", "status", "--porcelain", "--", *SCALE_PATHS])
    dirty_lines = [l for l in (dirty.stdout or "").splitlines() if l.strip()]
    if dirty_lines:
        print("\n⚠️ 工作树在交付路径上有 %d 处未提交改动（不影响合并，但发布前应说明）：" % len(dirty_lines))
        for l in dirty_lines[:8]:
            print("   " + l)

    if problems:
        print("\n❌ 前置不满足，未做任何动作：")
        for p_ in problems:
            print("   - " + p_)
        return 2

    if a.tag_only:
        cmd = ["git", "tag", "-a", a.tag, "-m",
               "STEP0 任务调度 WORKFLOW FT（见 CHANGELOG）", SRC_BRANCH]
        if not a.confirm:
            print("\n只打 tag 模式（不合并）：将执行\n  $ %s" % " ".join(cmd))
            print("回滚：$ python3 tools/wf-release-prep.py --rollback %s" % a.tag)
            return 0
        p = sh(cmd)
        if p.returncode != 0:
            print("❌ 打 tag 失败：" + (p.stderr or p.stdout)[:300], file=sys.stderr)
            return 3
        print("✅ 已在 %s（%s）打 tag %s（**未合并、未 push**）"
              % (SRC_BRANCH, sh(["git", "rev-parse", "--short", SRC_BRANCH]).stdout.strip(), a.tag))
        return 0

    # ── 演练：只打印将执行的命令 ─────────────────────────────
    wt = "/tmp/wt-release-%s" % time.strftime("%Y%m%d%H%M%S")
    plan = [
        "git worktree add %s %s" % (wt, DST_BRANCH),
        "cd %s && git merge %s %s -m 'merge: %s → %s'" % (
            wt, "" if a.allow_no_ff else "--ff-only", SRC_BRANCH, SRC_BRANCH, DST_BRANCH),
        "cd %s && git tag -a %s -m 'STEP0 任务调度 WORKFLOW FT（见 CHANGELOG）'" % (wt, a.tag),
        "cd %s && python3 tools/wf-deploy-verify.py --all   # 合并后复验" % wt,
        "git worktree remove %s   # 收尾（合并结果留在 %s 分支引用上）" % (wt, DST_BRANCH),
    ]
    if not a.confirm:
        print("\n演练模式：以下命令**未执行**，确认后加 --confirm 再跑：")
        for c in plan:
            print("  $ " + c)
        print("\n回滚：$ python3 tools/wf-release-prep.py --rollback %s" % a.tag)
        return 0

    # ── 真做 ─────────────────────────────────────────────────
    print("\n▶ 创建临时 worktree：%s" % wt)
    p = sh(["git", "worktree", "add", wt, DST_BRANCH])
    if p.returncode != 0:
        print((p.stderr or p.stdout)[:500], file=sys.stderr)
        return 3
    try:
        merge_cmd = ["git", "merge"] + ([] if a.allow_no_ff else ["--ff-only"]) + \
            [SRC_BRANCH, "-m", "merge: %s → %s" % (SRC_BRANCH, DST_BRANCH)]
        p = sh(merge_cmd, cwd=wt)
        print((p.stdout or "") + (p.stderr or ""))
        if p.returncode != 0:
            print("❌ 合并失败；worktree 保留在 %s 供你排查" % wt, file=sys.stderr)
            return 3
        p = sh(["git", "tag", "-a", a.tag, "-m", "STEP0 任务调度 WORKFLOW FT（见 CHANGELOG）"], cwd=wt)
        if p.returncode != 0:
            print("❌ 打 tag 失败：" + (p.stderr or p.stdout)[:300], file=sys.stderr)
            return 3
        print("✅ 已合并 %s → %s 并打 tag %s（**未 push**）" % (SRC_BRANCH, DST_BRANCH, a.tag))
        print("   下一步（人工）：复验 → push → 公告；回滚 tag：--rollback %s" % a.tag)
        return 0
    finally:
        r = sh(["git", "worktree", "remove", "--force", wt])
        if r.returncode == 0:
            print("   临时 worktree 已移除（合并结果在 %s 分支引用上）" % DST_BRANCH)


if __name__ == "__main__":
    sys.exit(main())
