#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wt.py — 一分支一工作树（总裁 2026-11-23 10:4x 选 A；10:45 更正：按分支不按任务）

问题：所有人都在 /home/cx/dptest 一个文件夹里改东西，谁提交都落到"当前分支"上
      ⇒ 我的分支策略改动落进了别人的 fix/remove-agent-list-sidebar（实测）
办法：每张单开独立工作树，路径与分支都绑定单号 ⇒ 物理隔离，想踩都踩不到

为什么按分支不按任务（总裁算过账）：一个工作树要 checkout 164M 已跟踪文件；
在途 30 张单 → 约 4.9G；按 FT 分支 5~8 个 → 约 1.0G。同分支的多张单（0440/0441/0442）共用一个工作树，
提交时各带自己的 [TSK-xxx]。git 对象库 173M 是所有工作树共享的，不重复。

用法：
  python3 tools/wt.py new --branch feat/F-INF-06-vB      建 .worktrees/wt-F-INF-06-vB（分支不存在则从 main 建）
  python3 tools/wt.py new --branch task/TSK-DEL-0441-x --from feat/F-INF-06-vB
  python3 tools/wt.py list                                列出工作树 → 分支/单号
  python3 tools/wt.py done --branch feat/F-INF-06-vB      干完：检查干净 → 打印合并命令 → 提示移除
  python3 tools/wt.py check                               体检：主工作树是否在主干；工作树是否共享真源

真源不分叉（实测结论）：**不要**在工作树里再放一份 data/reports，也不要用软链（data/ 含嵌套 git 仓库，
sparse-checkout reapply 会报错、1952 条脏状态清不掉）。做法是：台账与工具**一律用主仓库绝对路径调用**
  python3 /home/cx/dptest/tools/task-update.py ...      ← 工具按自身位置定位 ROOT，与 CWD 无关
  ⇒ 工具读写的永远是主仓库那一份台账；工作树里只改代码，不动 data/

纪律：不 checkout / rebase / reset 主工作树；只用 git worktree 增删。
"""
from __future__ import annotations
import argparse, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WT_BASE = os.environ.get("VCOMPANY_WT_BASE") or os.path.join(ROOT, ".worktrees")


def sh(*args, cwd=ROOT, check=False):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True)
    if check and p.returncode != 0:
        raise SystemExit(f"命令失败: {' '.join(args)}\n{p.stderr}")
    return p


def slug_of(task):
    # 用台账标题生成 slug（无标题就用单号）
    try:
        last = None
        with open(os.path.join(ROOT, "data", "task-registry.jsonl"), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("id") == task:
                    last = d
        if last and last.get("title"):
            t = re.sub(r"[^0-9A-Za-z\u4e00-\u9fa5]+", "-", str(last["title"]))[:24].strip("-")
            return t or task
    except Exception:
        pass
    return task


def branch_of(task, slug):
    return f"task/{task}-{slug}"


def existing_branches():
    p = sh("git", "for-each-ref", "--format=%(refname:short)", "refs/heads")
    return set(p.stdout.split())


def worktrees():
    p = sh("git", "worktree", "list", "--porcelain")
    out, cur = [], {}
    for line in p.stdout.splitlines():
        if line.startswith("worktree "):
            if cur:
                out.append(cur)
            cur = {"path": line.split(" ", 1)[1]}
        elif line.startswith("branch "):
            cur["branch"] = line.split(" ", 1)[1].replace("refs/heads/", "")
        elif line.strip() == "detached":
            cur["branch"] = "(detached)"
    if cur:
        out.append(cur)
    return out


def cmd_new(a):
    br = a.branch.strip()
    if not br:
        print(json.dumps({"ok": False, "code": "E_BRANCH_REQUIRED",
                          "error": "必须给 --branch（一分支一工作树）", "rc": 20}, ensure_ascii=False))
        return 20
    safe = br.replace("/", "__")
    path = os.path.join(WT_BASE, f"wt-{safe}")
    if os.path.exists(path):
        print(f"已存在: {path}（分支 {br}）→ cd 进去干活")
        return 0
    base = a.from_ or "main"
    if br in existing_branches():
        p = sh("git", "worktree", "add", path, br)
    else:
        p = sh("git", "worktree", "add", "-b", br, path, base)
    if p.returncode != 0:
        print("建工作树失败:\n" + (p.stderr or p.stdout))
        return 2
    st = sh("git", "status", "--porcelain", cwd=path).stdout.strip()
    print(f"✅ 工作树: {path}\n   分支:   {br}\n   基线:   {base}\n   记账:   一律用 /home/cx/dptest/tools/... 绝对路径（台账只有主仓库一份）")
    if st:
        print("⚠️ 建完不干净（可能有残留）:\n" + st[:400])
    # 台账登记分支（分支名含单号才登记）
    m = re.search(r"(?i)TSK-[A-Z]+-\d+", br)
    tool = os.path.join(ROOT, "tools", "task-set-branch.py")
    if m and os.path.exists(tool):
        q = sh(sys.executable, tool, "--task", m.group(0), "--branch", br, cwd=ROOT)
        if q.returncode == 0:
            print(f"   台账: 已把 {m.group(0)} 的分支登记为 {br}")
        else:
            print("   ⚠️ 台账未写（" + (q.stdout or "").strip()[:120] + "）")
    print(f"   干活:   cd {path}")
    return 0


def cmd_list(_a):
    for w in worktrees():
        m = re.search(r"(?i)TSK-[A-Z]+-\d+", w.get("branch", "")) or re.search(r"TSK-[A-Z]+-\d+", w["path"])
        print(f"{w['path']:<44}{w.get('branch','?'):<46}{m.group(0) if m else '—'}")
    return 0


def cmd_done(a):
    path = os.path.join(WT_BASE, "wt-" + a.branch.replace("/", "__"))
    if not os.path.exists(path):
        print(f"没有这个分支的工作树: {path}")
        return 2
    st = sh("git", "status", "--porcelain", cwd=path)
    if st.stdout.strip():
        print("⚠️ 工作树不干净，先提交或丢弃：\n" + st.stdout[:800])
        return 2
    br = sh("git", "rev-parse", "--abbrev-ref", "HEAD", cwd=path).stdout.strip()
    print(f"分支 {br} 干净。接下来按策略合并（不代做）：")
    print(f"  git merge --no-ff {br}      # 到 feat/* 或 main，按 docs/04-ops/Git分支策略_V1_20261123.md")
    print(f"  git worktree remove {path}")
    return 0


def cmd_check(_a):
    wts = worktrees()
    main_wt = next((w for w in wts if os.path.realpath(w["path"]) == os.path.realpath(ROOT)), None)
    bad = 0
    if main_wt and main_wt.get("branch") not in ("main", "(detached)"):
        print(f"⚠️ 主工作树停在 '{main_wt.get('branch')}'（不是 main）⇒ 谁在这提交都会落到这条分支上")
        bad += 1
    for w in wts:
        if w is main_wt:
            continue
        if not re.search(r"(?i)TSK-[A-Z]+-\d+", w.get("branch", "")):
            print(f"⚠️ 工作树 {w['path']} 的分支名不含任务号: {w.get('branch')}")
            bad += 1
    print(f"工作树 {len(wts)} 个，问题 {bad} 个")
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("new"); p.add_argument("--branch", required=True)
    p.add_argument("--from", dest="from_", default=""); p.set_defaults(fn=cmd_new)
    p = sub.add_parser("list"); p.set_defaults(fn=cmd_list)
    p = sub.add_parser("done"); p.add_argument("--branch", required=True); p.set_defaults(fn=cmd_done)
    p = sub.add_parser("check"); p.set_defaults(fn=cmd_check)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
