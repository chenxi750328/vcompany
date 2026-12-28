#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0572 判据：提交首行没有任务号时，**跳过必须可见**（不许沉默）。

缺陷（陈方弦 2026-11-28T18:48，陈方锦 18:49 落地）：守卫 `$MSG != \\[*\\]*` 宽度是 `^\\[.*\\]`，
提取器只认 `TSK-[A-Z]+-[0-9]+` ⇒ 首行 `[DEV] …` 放过守卫、提取为空 ⇒
分支回填 / `Task:` trailer / commits[] 登记**四件事一起被跳过**，且没有一行输出提起。
实证：5 件提交在 `data/task-registry.jsonl` 里命中 0 行。

三阶：
  ① 案一 `[DEV]` ⇒ 必须打 NO_TASK_ID（warn，不阻断），且回读**没有** `Task:`（缺陷本体）
  ② 案二 `[TSK-DEL-9999]` ⇒ 不打告警，且回读有 `Task: TSK-DEL-9999`
  ③ 变异：删掉告警两行 ⇒ ① 必红（且变异体真跑得起来 = git commit 仍成功，无语法崩）
  ④ 正则常量只定义一次且提取器用它（防"守卫与提取器各写一份"复发）
  ⑤ 同条件两个入口两种强度必须显式：`commit-proof.check_task_id` 的返回是"拦"，脚本是"告警"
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
PROOF = os.path.join(BASE, "tools", "commit-proof.py")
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


def sh(cmd, cwd, env=None):
    return subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True,
                          env=dict(os.environ, **(env or {})), timeout=180)


def make_repo(root, script_text=None):
    os.makedirs(os.path.join(root, "scripts"), exist_ok=True)
    sh("git init -q . && git config user.email t@t && git config user.name t", root)
    open(os.path.join(root, "f.txt"), "w").write("a\n")
    sh("git add f.txt && git commit -qm init", root)
    sh("git switch -qc task/TSK-DEL-9999-x", root)
    txt = script_text if script_text is not None else open(SCRIPT, encoding="utf-8").read()
    open(os.path.join(root, "scripts", "vcompany-commit.sh"), "w").write(txt)
    return root


def commit_msg(repo, msg):
    open(os.path.join(repo, "f.txt"), "a").write("x\n")
    r = sh("bash scripts/vcompany-commit.sh --as 陈正飞-DEV --repo %s --paths f.txt -m %s"
           % (repo, json.dumps(msg, ensure_ascii=False)), repo)
    body = sh("git log -1 --format=%b", repo).stdout
    return r, body


def main():
    tmp = tempfile.mkdtemp(prefix="ctid-")
    try:
        print("[① 案一：首行 `[DEV]` ⇒ 必须告警（warn 不阻断），且台账侧没有归属]")
        repo = make_repo(os.path.join(tmp, "r1"))
        r, body = commit_msg(repo, "[DEV] 案一：首行不是任务号")
        err = (r.stderr or "") + (r.stdout or "")
        ck("①-1 rc=0（enforcement=warn，告警不是阻断：守卫不许被顺手收紧）", r.returncode == 0, (r.stdout or "")[-160:])
        ck("①-2 打出 NO_TASK_ID 且自报 enforcement=warn", "NO_TASK_ID" in err and "enforcement=warn" in err, err[-200:])
        ck("①-3 点名被跳过的两块（branch_backfill / commits_log）——「跳过」要写名字，不写名字的跳过等于沉默",
           "SKIPPED" in err and "branch_backfill" in err and "commits_log" in err, err[-200:])
        ck("①-4 回读无 `Task:` trailer（这就是缺陷本体：提交在台账里没有归属）",
           "Task:" not in body, body[:120])

        print("\n[② 案二：首行 `[TSK-DEL-9999]` ⇒ 不告警，且写 `Task:` trailer]")
        r2, body2 = commit_msg(repo, "[TSK-DEL-9999] 案二：有任务号")
        err2 = (r2.stderr or "") + (r2.stdout or "")
        ck("②-1 无 NO_TASK_ID 告警", "NO_TASK_ID" not in err2, err2[-200:])
        ck("②-2 回读有 `Task: TSK-DEL-9999`", "Task: TSK-DEL-9999" in body2, body2[:160])

        print("\n[③ 变异：把告警两行删掉 ⇒ ①-2 必红（证明告警来自新代码，不是别处巧合）]")
        src = open(SCRIPT, encoding="utf-8").read()
        # ★ 变异必须**语法有效**：直接删掉两行 echo 会让 `then` 后面空着 ⇒ bash 报
        #   `syntax error near unexpected token 'fi'` ⇒ 那时"变红"是语法错，不是判据变红（假绿的反面）。
        #   实验台上第一次就是这么错的，被 ③-2 抓到。改为换成 `:`（合法 no-op）。
        mut = re.sub(r'\n(\s*)echo "⚠️  NO_TASK_ID.*?\n\s*echo "     SKIPPED:.*?\n',
                     lambda m: "\n%s:  # MUTANT: 告警被摘掉\n" % m.group(1), src, count=1, flags=re.S)
        ck("③-1 变异确实改到了告警两行", mut != src, "未匹配到告警行")
        repo2 = make_repo(os.path.join(tmp, "r2"), script_text=mut)
        rm, _bm = commit_msg(repo2, "[DEV] 变异体：首行不是任务号")
        errm = (rm.stderr or "") + (rm.stdout or "")
        ck("③-2 变异体真跑起来了（git commit 仍成功，无 bash 语法崩）⇒ 不是崩溃假绿",
           rm.returncode == 0 and "committed as" in errm, errm[-160:])
        ck("③-3 变异后 NO_TASK_ID 消失 ⇒ ①-2 会红", "NO_TASK_ID" not in errm, errm[-160:])

        print("\n[④ 结构性：正则常量一处定义，提取器引用它（否则下一个人还会各写一份）]")
        n_def = len(re.findall(r"^_TASK_RE=", src, re.M))
        ck("④-1 `_TASK_RE` 恰好定义一次", n_def == 1, n_def)
        ck("④-2 提取器使用 `$_TASK_RE` 而不是又写一份字面正则",
           'grep -oE "$_TASK_RE"' in src and "grep -oE 'TSK-[A-Z]+-[0-9]+'" not in src)

        print("\n[⑤ 同条件两入口两种强度必须显式（同形不同义是今晚的主病）]")
        import importlib.util
        s = importlib.util.spec_from_file_location("_cp", PROOF)
        m = importlib.util.module_from_spec(s)
        s.loader.exec_module(m)
        t, why = m.check_task_id("[DEV] 无任务号")
        ck("⑤-1 check_task_id 对无任务号返回 (None, 原因)（= 拦，不是告警）", t is None and bool(why), (t, why))
        t2, _w2 = m.check_task_id("[TSK-DEL-9999] 有任务号")
        ck("⑤-2 对 `[TSK-DEL-9999]` 返回任务号", t2 == "TSK-DEL-9999", t2)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("\n判据：✅%d 失败 %d（计划 %d）" % (OK, FAIL, PLANNED))
    import datetime
    print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "scripts/vcompany-commit.sh 首行无任务号时的可见性",
                      "subject_mtime": datetime.datetime.fromtimestamp(os.path.getmtime(SCRIPT)).astimezone().isoformat(timespec="seconds"),
                      "measured_domain": OK + FAIL, "target_domain": PLANNED,
                      "pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
