#!/usr/bin/env python3
"""TSK-DEL-0569 判据：提交脚本无锁 ⇒ 并发把 git 撞死；index 模式 ⇒ 带走别人已暂存的文件。

2026-11-28 18:38 实证（同一晚两件都发生在 /home/cx/dptest）：
  ① `fatal: Unable to create '.git/index.lock': File exists`（两个会话同时提交）
  ② 我 `git add` 好 5 个文件，另一个会话的提交把它们**一起带走了**：
     f9bca67f 标题是 TSK-DEL-0478，正文却含我 TSK-DEL-0683 的 6 个文件
     ⇒ 追溯断链：按 0683 查不到这个提交，按这个提交查不到 0683。

三阶自证：
  一阶 坏实现必红：修前脚本 index 模式会把夹具里"别人已暂存"的文件带走（可复现 ②）。
  二阶 好实现必绿：`--paths` 只提交点名路径、别人暂存原样留着；flock 让别人持锁时**必须等**。
  三阶 变异必红：删掉 flock 三行 ⇒ 别人持锁时它不等待，立刻提交（= 并发撞车的原因）。
"""
import os
import subprocess
import sys
import tempfile
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(BASE, "scripts", "vcompany-commit.sh")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def git(repo, *a):
    return subprocess.run(["git", "-C", repo] + list(a), capture_output=True, text=True, timeout=120)


def fixture(tag):
    d = tempfile.mkdtemp(prefix="iso569-%s-" % tag)
    git(d, "init", "-q")
    git(d, "config", "user.email", "a@a")
    git(d, "config", "user.name", "a")
    git(d, "checkout", "-q", "-b", "task/TSK-DEL-0569-x")
    open(os.path.join(d, "base.txt"), "w").write("base")
    git(d, "add", "base.txt")
    git(d, "commit", "-qm", "init")
    # 「别人的暂存」：other.txt 已 add 未 commit
    open(os.path.join(d, "other.txt"), "w").write("别的会话暂存的东西")
    git(d, "add", "other.txt")
    # 「我的改动」：mine.txt 只写不 add
    open(os.path.join(d, "mine.txt"), "w").write("我的改动")
    return d


def run(repo, *extra, script=SCRIPT, env_extra=None):
    env = dict(os.environ, **(env_extra or {}))
    return subprocess.run(["bash", script, "--as", "陈正飞-DEV", "--repo", repo,
                           "-m", "[TSK-DEL-0569] test: 夹具"] + list(extra),
                          capture_output=True, text=True, env=env, timeout=300)


def main():
    src = open(SCRIPT, encoding="utf-8").read()

    print("[① 一阶：修前脚本（index 模式）会把别人已暂存的文件一起提交]")
    old_sha = subprocess.run(["git", "-C", BASE, "log", "--format=%H", "-1", "--before",
                              "2026-11-28T18:40:00", "--", "scripts/vcompany-commit.sh"],
                             capture_output=True, text=True).stdout.strip()
    old_src = subprocess.run(["git", "-C", BASE, "show", "%s:scripts/vcompany-commit.sh" % old_sha],
                             capture_output=True, text=True).stdout
    ck("①-1 修前脚本取到（sha %s，不是 HEAD）" % old_sha[:8], bool(old_src.strip()), "")
    # 注意：不能只 grep "--paths" —— 修前脚本里也有 `--paths-only`（那是席位可写面校验的参数），
    # 我第一次就写了这条，结果自己假红。要判的是「有没有 PATHS 数组 / --paths) 解析」。
    ck("①-2 修前脚本里没有 flock，也没有 --paths 参数解析（`--paths-only` 不算）",
       ("flock" not in old_src) and ("PATHS+=(" not in old_src)
       and ("--paths)" not in old_src.replace("--paths-only)", "")), "")
    oldp = os.path.join(tempfile.mkdtemp(prefix="old569-"), "commit_old.sh")
    open(oldp, "w", encoding="utf-8").write(old_src)
    d = fixture("old")
    r = run(d, script=oldp)
    names = git(d, "show", "--name-only", "--format=", "HEAD").stdout.split()
    # 缺陷本体：**别人的暂存**（other.txt）被我的提交带走；mine.txt 未 add 所以本来就不该进
    ck("①-3 修前：我的提交把**别人已暂存**的 other.txt 一起带走了（今晚 f9bca67f 就是这么发生的）",
       r.returncode == 0 and names == ["other.txt"], (r.returncode, names))
    # 修后默认（index 模式）行为不变，但必须**把要带走谁说出来**
    d2 = fixture("idx")
    r2 = run(d2)
    ck("①-4 修后 index 模式仍会带走（默认行为不变），但输出里**点名**了将提交的已暂存文件",
       r2.returncode == 0 and "index 模式" in r2.stdout and "other.txt" in r2.stdout, r2.stdout[-200:])

    print("\n[② 二阶：--paths 隔离模式只提交点名路径，别人暂存原样留着]")
    d3 = fixture("iso")
    r3 = run(d3, "--paths", "mine.txt")
    names3 = git(d3, "show", "--name-only", "--format=", "HEAD").stdout.split()
    staged3 = git(d3, "diff", "--cached", "--name-only").stdout.split()
    ck("②-1 提交成功", r3.returncode == 0, (r3.returncode, r3.stdout[-200:], r3.stderr[-200:]))
    ck("②-2 提交里只有 mine.txt", names3 == ["mine.txt"], names3)
    ck("②-3 other.txt 仍在暂存区（没被带走、也没被丢弃）", staged3 == ["other.txt"], staged3)
    ck("②-4 输出说明了隔离语义", "隔离模式" in r3.stdout, r3.stdout[-160:])

    print("\n[③ 锁：别人持锁时本脚本必须**等**，不是撞上去]")
    d4 = fixture("lock")
    lock = os.path.join(d4, ".git", "vcompany-commit.lock")
    holder = subprocess.Popen(["flock", lock, "-c", "sleep 5"], env=dict(os.environ))
    time.sleep(0.5)   # 让 holder 先拿到锁
    t0 = time.time()
    r4 = run(d4, "--paths", "mine.txt", env_extra={"VCOMPANY_COMMIT_LOCK_WAIT": "60"})
    waited = time.time() - t0
    holder.wait(timeout=30)
    ck("③-1 持锁期间提交确实等待（≥4s）", waited >= 4.0, "waited=%.1fs" % waited)
    ck("③-2 等到锁后提交成功（不是失败退出）", r4.returncode == 0, (r4.returncode, r4.stderr[-200:]))
    # 等锁超时必须明确失败（rc=5），不许静默继续
    d5 = fixture("locktimeout")
    lock5 = os.path.join(d5, ".git", "vcompany-commit.lock")
    h5 = subprocess.Popen(["flock", lock5, "-c", "sleep 4"], env=dict(os.environ))
    time.sleep(0.5)
    r5 = run(d5, "--paths", "mine.txt", env_extra={"VCOMPANY_COMMIT_LOCK_WAIT": "1"})
    h5.wait(timeout=30)
    ck("③-3 等锁超时 ⇒ rc=5 且提示是锁，不是别的原因",
       r5.returncode == 5 and "提交锁" in (r5.stderr + r5.stdout), (r5.returncode, r5.stderr[-200:]))

    print("\n[④ 三阶变异：删掉 flock 三行 ⇒ 持锁时它不等，直接撞上去]")
    mut = src
    for line in ('_LOCK_DIR="$(git rev-parse --git-dir 2>/dev/null || echo "$REPO/.git")"\n',
                 'exec 9>"$_LOCK_DIR/vcompany-commit.lock"\n',
                 'if ! flock -w "${VCOMPANY_COMMIT_LOCK_WAIT:-120}" 9; then\n',
                 '  echo "FAIL: 等提交锁超时（另一个会话正在提交同一仓）：$_LOCK_DIR/vcompany-commit.lock" >&2\n',
                 '  exit 5\n',
                 'fi\n'):
        mut = mut.replace(line, "", 1)
    ck("④-1 变异确实删掉了加锁段（不再有 flock -w）", "flock -w" not in mut, "")
    mp = os.path.join(tempfile.mkdtemp(prefix="mut569-"), "commit_mut.sh")
    open(mp, "w", encoding="utf-8").write(mut)
    d6 = fixture("mut")
    lock6 = os.path.join(d6, ".git", "vcompany-commit.lock")
    h6 = subprocess.Popen(["flock", lock6, "-c", "sleep 4"], env=dict(os.environ))
    time.sleep(0.5)
    t1 = time.time()
    r6 = run(d6, "--paths", "mine.txt", script=mp, env_extra={"VCOMPANY_COMMIT_LOCK_WAIT": "60"})
    w6 = time.time() - t1
    h6.wait(timeout=30)
    ck("④-2 变异后不等待（<3s）—— 这正是并发撞车的成因", w6 < 3.0, "waited=%.1fs" % w6)

    print("\nTSK-DEL-0569 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
