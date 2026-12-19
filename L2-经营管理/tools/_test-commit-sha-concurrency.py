#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0572 判据：提交后回显的 sha 必须是**我的**提交，不是"此刻的 HEAD"。

现场（陈方思 2026-11-28T18:53 实测）：他 18:52 提交，脚本回显 `commit=39cdf3e0`，
而 `git log -1 -- <他的件>` = fe27248c；39cdf3e0 是**同刻隔壁会话**的提交。
根因：`expert-signature-commit-refresh.py:61` 在 `git commit` **之后**解析 HEAD。

一个字段两种含义，且在输出上同形 —— 这是今晚第三次同形状。

三阶：
  ① 无插队 ⇒ commit=<我的 sha> 且 concurrent=false
  ② 插队（post-commit 钩子里让"隔壁会话"再提交一次）⇒ 回显仍是我的 sha，并显式 CONCURRENT=true
     ★ 这条是本案的**唯一**真判据：没有插队场景时，两种实现（HEAD / 父指针反查）输出完全一样
  ③ 变异：把解析退回 HEAD ⇒ ② 必红
  ④ 结构：台账登记与快照刷新两处都不得再写死 `HEAD`；refresh 未显式传 --commit 时必须自报 commit_source
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SCRIPT = os.path.join(BASE, "scripts", "vcompany-commit.sh")
REFRESH = os.path.join(BASE, "tools", "expert-signature-commit-refresh.py")
OK = FAIL = 0
PLANNED = 13


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def sh(cmd, cwd):
    return subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True, timeout=180)


def make_repo(root, intrude=False, script_text=None):
    os.makedirs(os.path.join(root, "scripts"), exist_ok=True)
    sh("git init -q . && git config user.email t@t && git config user.name t", root)
    open(os.path.join(root, "f.txt"), "w").write("a\n")
    sh("git add f.txt && git commit -qm init && git switch -qc task/TSK-DEL-9999-x", root)
    txt = script_text if script_text is not None else open(SCRIPT, encoding="utf-8").read()
    open(os.path.join(root, "scripts", "vcompany-commit.sh"), "w").write(txt)
    if intrude:
        hook = os.path.join(root, ".git", "hooks", "post-commit")
        open(hook, "w").write(
            '#!/bin/bash\n'
            'mv .git/hooks/post-commit .git/hooks/post-commit.off\n'
            'git -c core.hooksPath=/dev/null commit -q --allow-empty -m "[TSK-DEL-8888] 隔壁会话插队"\n')
        os.chmod(hook, 0o755)
    return root


def commit(repo, msg):
    open(os.path.join(repo, "f.txt"), "a").write("x\n")
    r = sh("bash scripts/vcompany-commit.sh --as 陈正飞-DEV --repo %s --paths f.txt -m %s"
           % (repo, json.dumps(msg, ensure_ascii=False)), repo)
    mine = sh("git log -1 --format=%h -- f.txt", repo).stdout.strip()
    head = sh("git rev-parse --short HEAD", repo).stdout.strip()
    return r, mine, head


def main():
    tmp = tempfile.mkdtemp(prefix="ctsha-")
    try:
        print("[① 无插队：回显 = 我的提交，且不报 CONCURRENT]")
        r1 = make_repo(os.path.join(tmp, "a"))
        p1, mine1, head1 = commit(r1, "[TSK-DEL-9999] 无并发")
        out1 = (p1.stdout or "") + (p1.stderr or "")
        ck("①-1 rc=0", p1.returncode == 0, out1[-160:])
        ck("①-2 回显 commit= 等于我的件那次提交", ("commit=%s" % mine1) in out1, (mine1, out1[-200:]))
        ck("①-3 无插队时不打 CONCURRENT", "CONCURRENT:" not in out1, out1[-200:])

        print("\n[② 插队（钩子里隔壁会话先/后提交）⇒ 回显必须仍是**我的** sha]")
        r2 = make_repo(os.path.join(tmp, "b"), intrude=True)
        p2, mine2, head2 = commit(r2, "[TSK-DEL-9999] 有并发")
        out2 = (p2.stdout or "") + (p2.stderr or "")
        ck("②-0 夹具真的造出了并发（HEAD != 我的提交）", mine2 != head2, (mine2, head2))
        ck("②-1 回显 commit= 仍是**我的**提交（不是插队者）", ("commit=%s" % mine2) in out2, (mine2, out2[-260:]))
        ck("②-2 显式打出 CONCURRENT 且提示别用 HEAD",
           "CONCURRENT:" in out2 and "不要用 HEAD" in out2, out2[-260:])

        print("\n[③ 变异：把解析退回 HEAD ⇒ ②-1 必红（证明这条判据真在判并发）]")
        src = open(SCRIPT, encoding="utf-8").read()
        # ★ 变异要**语法有效且只关掉反查**：把父指针反查的 if 条件换成 false，
        #   等价于"退回提交后取 HEAD"（这就是陈方思实测到的行为）。
        _ANCHOR = 'if [[ -n "$_HEAD_BEFORE" && -n "$_MY_SHA" ]]; then'
        ck("③-0 找到了反查段的锚点（否则变异无从下手）", _ANCHOR in src, "未找到锚点")
        mut = src.replace(_ANCHOR, 'if false; then  # MUTANT: 退回"提交后取 HEAD"', 1)
        ck("③-1 变异确实改到解析段", mut != src, "未匹配")
        r3 = make_repo(os.path.join(tmp, "c"), intrude=True, script_text=mut)
        p3, mine3, head3 = commit(r3, "[TSK-DEL-9999] 变异体")
        out3 = (p3.stdout or "") + (p3.stderr or "")
        ck("③-2 变异体真跑起来（commit 成功，无 bash 语法崩）",
           p3.returncode == 0 and "committed as" in out3, out3[-200:])
        ck("③-3 变异后回显的是插队者 sha（≠ 我的）⇒ ②-1 会红",
           ("commit=%s" % mine3) not in out3 and ("commit=%s" % head3) in out3, (mine3, head3))

        print("\n[④ 结构：别再写死 HEAD；refresh 未显式传 --commit 必须自报来源]")
        ck("④-1 脚本里不再出现 `--sha HEAD`", "--sha HEAD" not in src)
        ck("④-2 脚本里不再出现 `--commit HEAD`", "--commit HEAD" not in src)
        out4 = subprocess.run([sys.executable, REFRESH, "--dry-run"], capture_output=True,
                              text=True, cwd=BASE, timeout=300)
        ck("④-3 未传 --commit 时 refresh 打出 commit_source=HEAD(default)",
           "commit_source=HEAD(default)" in (out4.stdout or ""), (out4.stdout or "")[-200:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n判据：✅%d 失败 %d（计划 %d）" % (OK, FAIL, PLANNED))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "scripts/vcompany-commit.sh 提交 sha 归属（并发）",
                      "subject_mtime": datetime.datetime.fromtimestamp(os.path.getmtime(SCRIPT)).astimezone().isoformat(timespec="seconds"),
                      "measured_domain": OK + FAIL, "target_domain": PLANNED,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
