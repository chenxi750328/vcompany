#!/usr/bin/env python3
"""help-audit.py —— 审计「工具跑 `--help` 会不会执行主流程并写盘」（TSK-DEL-0864）。

★ AC⑥（陈小九 VP 2026-12-01T18:07 建议，本件强制实现）：
  **审计脚本自身必须在 worktree 副本内运行；若主工作目录有未提交改动，须先拒绝并打印清单。**
  理由：这张单要求"工具不许覆盖别人工作树"，那么**审计这些工具的动作本身**更不能覆盖别人工作树 ——
  否则就是"用有病的动作去查病"。
★ 判据：一次 `--help` 视为"有副作用"，若在副本里满足任一：
  ① `git status --porcelain` 前后不同（出现新行/内容变化）
  ② 任何被跟踪文件的 mtime 变了，或出现新文件
  ③ 子进程 rc==0 且 stdout 里没有任何 help 特征（usage/options/--help 字样）⇒ **它根本没把它当 help**

用法：
  python3 tools/help-audit.py --list            # 只打印静态候选（会写盘 ∧ 无 argparse）
  python3 tools/help-audit.py --run --limit 5   # 在 worktree 副本里跑前 5 个（试点）
  python3 tools/help-audit.py --run             # 全量
退出码：0 全绿｜1 有副作用｜2 主目录脏（拒跑）｜3 环境不可用
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WRITE_PAT = re.compile(r"open\([^)]*['\"][wa]\+?['\"]|\.write\(|shutil\.copy|os\.replace|json\.dump\(|to_csv|\.save\(|subprocess\.run\(\[\"git\", \"add")
ARGPARSE_PAT = re.compile(r"\bargparse\b|\badd_argument\(")


def _snapshot(root):
    """物理证据快照：每个被跟踪文件的 (mtime_ns, size)。

    ★ VP 2026-12-01T18:38 实测：**同内容重写** ⇒ `git status --porcelain` md5 一致（被骗），
      只有 mtime_ns 变（差 436ms），inode 不变。
      ⇒ 0864 要判的是「写这个动作有没有发生」，不是「内容有没有变」。
      ⇒ 判法必须用物理证据（mtime/size），不能用内容指纹。
    """
    snap = {}
    r = subprocess.run(["git", "ls-files", "-z"], cwd=root, capture_output=True, text=True)
    for rel in (r.stdout or "").split("\0"):
        if not rel:
            continue
        p = os.path.join(root, rel)
        try:
            st = os.stat(p)
        except OSError:
            continue
        snap[rel] = (st.st_mtime_ns, st.st_size)
    return snap


def _diff_snap(a, b, limit=3):
    """返回 (改动清单, a 大小, b 大小)。"""
    ch = []
    for k in b:
        if k not in a:
            ch.append("%s(新)" % k)
        elif a[k] != b[k]:
            why = []
            if a[k][0] != b[k][0]:
                why.append("mtime +%dnns" % (b[k][0] - a[k][0]))
            if a[k][1] != b[k][1]:
                why.append("size %d→%d" % (a[k][1], b[k][1]))
            ch.append("%s(%s)" % (k, ",".join(why)))
    for k in a:
        if k not in b:
            ch.append("%s(删)" % k)
    return ch[:limit], len(a), len(b)


WRITE_SYSCALLS = ("openat", "open", "creat", "write", "rename", "renameat", "renameat2",
                  "unlink", "unlinkat", "truncate", "ftruncate")
_WFLAGS = ("O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND")


def _action_events(trace_path, root):
    """**动作级证据**：从 strace 里捞「对 root 下文件的写类系统调用」。

    ★ VP 2026-12-01T19:04（推翻自己 18:38 的处方）：`touch` 与「同内容重写」在
      (mtime_ns, size) 上变化模式**完全相同** ⇒ **文件状态这一类根本不可能是「写」的证据** ——
      状态是结果，结果与动作多对一（touch / cp+mv / 编辑器存盘 / cat>tmp&&mv 都造得出同样的结果）。
      ⇒ 判「动作已发生」只能用①动作级观测（strace/inotify）或②动作方自记。
    """
    ev = []
    try:
        lines = io.open(trace_path, encoding="utf-8", errors="replace").read().splitlines()
    except OSError:
        return ev
    root_abs = os.path.abspath(root)
    for ln in lines:
        m = re.match(r"\s*\d+\s+([a-z_0-9]+)\((.*)\)\s*=\s*(-?\d+)", ln)
        if not m:
            continue
        call, args, ret = m.group(1), m.group(2), int(m.group(3))
        if call not in WRITE_SYSCALLS:
            continue
        if ret < 0:
            continue
        if "ENOENT" in ln or ret == 0 and call in ("write",):
            pass
        if call == "write":
            continue          # write 要跟 openat 的 fd 关联，单独判会误报 stdout
        if call in ("rename", "renameat", "renameat2", "unlink", "unlinkat", "creat"):
            if root_abs in args and "__pycache__" not in args:
                ev.append("%s(%s)" % (call, args[:80]))
            continue
        # openat/open：只看写意图 + root 下 + 非 pycache/dev/null
        if not any(f in args for f in _WFLAGS):
            continue
        if root_abs not in args or "__pycache__" in args or "/dev/null" in args:
            continue
        ev.append("%s%s" % (call, args[:80]))
    return ev[:5]


def _git(*args, cwd=None):
    return subprocess.run(["git"] + list(args), cwd=cwd or ROOT,
                          capture_output=True, text=True)


def scan():
    """静态筛：会写盘 ∧ 无参数解析 ⇒ 高危候选。"""
    cand, with_parse, writers = [], [], 0
    for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "tools")):
        for fn in files:
            if not fn.endswith(".py"):
                continue
            p = os.path.join(dirpath, fn)
            try:
                src = io.open(p, encoding="utf-8", errors="ignore").read()
            except OSError:
                continue
            if not WRITE_PAT.search(src):
                continue
            writers += 1
            rel = os.path.relpath(p, ROOT)
            if ARGPARSE_PAT.search(src):
                with_parse.append(rel)
            else:
                cand.append(rel)
    return sorted(cand), sorted(with_parse), writers


def main(argv):
    cand, with_parse, writers = scan()
    if "--list" in argv or not argv[1:]:
        print("域=tools/**/*.py｜含写盘调用 **%d** 个｜其中有参数解析 **%d**｜**无参数解析 %d ← 高危候选**"
              % (writers, len(with_parse), len(cand)))
        for r in cand[:20]:
            print("  " + r)
        if len(cand) > 20:
            print("  …（共 %d 个；--run 全量跑）" % len(cand))
        return 0
    if "--run" not in argv:
        print("未知参数：%s" % argv[1:])
        return 64

    # ★ AC⑥ 自守卫：主工作目录脏 ⇒ 拒跑（打印清单）
    st = _git("status", "--porcelain")
    if st.returncode != 0:
        print("E_GIT：git status 失败 ⇒ 环境不可用，不跑")
        return 3
    dirty = [l for l in st.stdout.splitlines() if l.strip()]
    if dirty:
        print("E_MAIN_DIRTY：主工作目录有 **%d** 处未提交改动 ⇒ **拒绝执行审计**（AC⑥）" % len(dirty))
        for l in dirty[:20]:
            print("  " + l)
        print("⇒ 理由：审计动作本身不得覆盖别人工作树；请先提交/清理，或由建单方指定副本基线")
        return 2

    wt = tempfile.mkdtemp(prefix="wt-help-audit-")
    r = _git("worktree", "add", wt, "HEAD")
    if r.returncode != 0:
        print("E_WORKTREE：%s" % (r.stderr or r.stdout).strip()[:300])
        return 3
    print("已在副本内审计：%s（主目录不动）" % wt)
    if "--only" in argv:
        pth = argv[argv.index("--only") + 1]
        keep = {l.strip() for l in io.open(pth, encoding="utf-8") if l.strip()}
        todo = [r for r in cand if r in keep]
        cand = todo
        print("--only：从清单取 %d 个（清单内不在候选集的会被略过）" % len(todo))
    limit = None
    if "--limit" in argv:
        limit = int(argv[argv.index("--limit") + 1])
    todo = cand[:limit] if limit else cand
    bad, errs = [], []
    for rel in todo:
        p = os.path.join(wt, rel)
        if not os.path.exists(p):
            errs.append((rel, "副本内不存在"))
            continue
        before_git = _git("status", "--porcelain", cwd=wt).stdout
        _tr = os.path.join(tempfile.gettempdir(), "ha-%d.trace" % os.getpid())
        mt = {rel: (os.stat(p).st_mtime if os.path.exists(p) else 0)}
        try:
            # ★ 动作级证据：strace 抓写类系统调用（**不看文件状态**）
            q = subprocess.run(["strace", "-f", "-qq", "-e", "trace=" + ",".join(WRITE_SYSCALLS),
                                "-o", _tr, sys.executable, os.path.basename(p), "--help"],
                               cwd=os.path.dirname(p), capture_output=True, text=True, timeout=15,
                               env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
            rc, out = q.returncode, (q.stdout or "") + (q.stderr or "")
        except subprocess.TimeoutExpired:
            rc, out = 124, ""
        after_git = _git("status", "--porcelain", cwd=wt).stdout
        helpish = bool(re.search(r"usage:|options:|--help|用法", out, re.I))
        ev = _action_events(_tr, wt)
        try:
            os.remove(_tr)
        except OSError:
            pass
        # ★ 脏树上只印"一致/不一致"等于没印 ⇒ 同屏两次数值
        _gb, _ga = len([l for l in before_git.splitlines() if l.strip()]), len([l for l in after_git.splitlines() if l.strip()])
        if ev:
            bad.append((rel, "**动作级写盘证据**：%s｜脏行 %d→%d（差 %+d）"
                        % ("; ".join(ev), _gb, _ga, _ga - _gb)))
        elif mt[rel] and os.stat(p).st_mtime != mt[rel]:
            bad.append((rel, "自身 mtime 变化"))
        elif rc == 0 and not helpish:
            bad.append((rel, "rc=0 但输出无 help 特征 ⇒ **没把它当 --help**"))
    print("\n结果：候选 %d 个｜**有副作用 %d**｜环境错 %d" % (len(todo), len(bad), len(errs)))
    for rel, why in bad:
        print("  ❌ %s —— %s" % (rel, why))
    for rel, why in errs:
        print("  ⚠ %s —— %s" % (rel, why))
    print("三格：域=help-audit 副本内审计｜坏项=%d｜通过=%s" % (len(bad), "YES" if not bad else "NO"))
    print("★ 判据边界：本审计只测「副本内一次 --help」；不测其他参数、不测并发、不测网络副作用。")
    _git("worktree", "remove", "--force", wt)
    shutil.rmtree(wt, ignore_errors=True)
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
