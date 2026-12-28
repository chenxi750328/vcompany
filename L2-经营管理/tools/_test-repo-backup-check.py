#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""repo-backup-check.py 三阶自证（R-20261211：坏例红 / 好例绿 / 判别性）。

夹具全部在临时目录内自建（bare 远端 + clone），不碰真实仓、不碰 /home/cx/vcompany。
跑法：python3 tools/_test-repo-backup-check.py  ⇒ 全绿 rc=0；任一红 rc=1。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOL = os.path.join(HERE, "repo-backup-check.py")
PASS = 0
FAIL = 0


def git(repo, *args):
    p = subprocess.run(["git", "-C", repo] + list(args), capture_output=True, text=True)
    assert p.returncode == 0, "git %s 失败: %s" % (args, p.stderr)
    return p.stdout.strip()


def run_tool(policy):
    p = subprocess.run([sys.executable, TOOL, "--policy", policy, "--json"],
                       capture_output=True, text=True)
    try:
        doc = json.loads(p.stdout)
    except json.JSONDecodeError:
        doc = None
    return p.returncode, doc


def make_fixture(base):
    """建 bare 远端 + clone + 一次提交 + tag + push。返回 (work, bare, tag)。"""
    bare = os.path.join(base, "remote.git")
    work = os.path.join(base, "work")
    subprocess.run(["git", "init", "--bare", "-b", "main", bare],
                   capture_output=True, check=True)
    subprocess.run(["git", "clone", bare, work], capture_output=True, check=True)
    git(work, "config", "user.email", "t@t")
    git(work, "config", "user.name", "t")
    with open(os.path.join(work, "a.txt"), "w") as f:
        f.write("v1\n")
    git(work, "add", ".")
    git(work, "commit", "-m", "c1")
    git(work, "tag", "v1.0")
    git(work, "push", "origin", "main", "--tags")
    return work, bare


def write_policy(base, work, bare, name="fx"):
    policy = os.path.join(base, "policy.json")
    with open(policy, "w", encoding="utf-8") as f:
        json.dump({"repos": {name: {"path": work, "remotes": [bare]}}}, f)
    return policy


def check(cond, label):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  [绿] %s" % label)
    else:
        FAIL += 1
        print("  [红] %s" % label)


def main():
    base = tempfile.mkdtemp(prefix="rbcheck-")
    try:
        work, bare = make_fixture(base)
        policy = write_policy(base, work, bare)

        # ── 阶② 好例绿：同步 + 有 tag ⇒ rc=0 ──
        print("阶② 好例绿（同步且 tag==远端最新）：")
        rc, doc = run_tool(policy)
        check(rc == 0, "好例 rc=0（实得 %s）" % rc)
        check(doc and doc["repos"][0]["ok"] is True, "好例判绿")

        # ── 阶① 坏例红：本地多一个未推送提交 ⇒ 必须判红（派单负控） ──
        print("阶① 坏例红（本地多一个未推送提交）：")
        with open(os.path.join(work, "b.txt"), "w") as f:
            f.write("unpushed\n")
        git(work, "add", ".")
        git(work, "commit", "-m", "unpushed c2")
        rc, doc = run_tool(policy)
        check(rc == 1, "未推送提交 rc=1（实得 %s）" % rc)
        check(doc and doc["repos"][0]["ok"] is False, "未推送提交判红")
        check(doc and any("未推送" in r for r in doc["repos"][0]["reasons"]),
              "红因明说『未推送』（负控可识别）")
        # 复原：推送 + tag 前移后回到好例（证明红是未推送本身造成，非夹具损坏）
        git(work, "push", "origin", "main")
        git(work, "tag", "-f", "v1.0")
        git(work, "push", "-f", "origin", "--tags")
        rc2, _ = run_tool(policy)
        check(rc2 == 0, "推送+tag 前移后复绿（红因确为未推送）")

        # ── 阶③ 判别性：三种坏形态各自判红且红因不同 ──
        print("阶③ 判别性（无 tag / 远端领先 / 目录不存在 各判红）：")
        # 3a 无 tag
        base2 = tempfile.mkdtemp(prefix="rbcheck-notag-", dir=base)
        w2, b2 = make_fixture(base2)
        git(w2, "tag", "-d", "v1.0")
        git(w2, "push", "origin", ":refs/tags/v1.0")
        p2 = write_policy(base2, w2, b2, name="fx2")
        rc3, doc3 = run_tool(p2)
        check(rc3 == 1 and doc3["repos"][0]["ok"] is False, "无 tag 判红")
        check(doc3 and any("无发布 tag" in r for r in doc3["repos"][0]["reasons"]),
              "红因明说『无发布 tag』")
        # 3b 远端领先（另一 clone 推新提交，tag 落后）
        base3 = tempfile.mkdtemp(prefix="rbcheck-ahead-", dir=base)
        w3, b3 = make_fixture(base3)
        w3b = os.path.join(base3, "work2")
        subprocess.run(["git", "clone", b3, w3b], capture_output=True, check=True)
        git(w3b, "config", "user.email", "t@t")
        git(w3b, "config", "user.name", "t")
        with open(os.path.join(w3b, "c.txt"), "w") as f:
            f.write("c3\n")
        git(w3b, "add", ".")
        git(w3b, "commit", "-m", "c3")
        git(w3b, "push", "origin", "main")
        p3 = write_policy(base3, w3, b3, name="fx3")
        rc4, doc4 = run_tool(p3)
        check(rc4 == 1 and doc4["repos"][0]["ok"] is False, "远端领先（tag≠远端最新）判红")
        check(doc4 and any("本地发布 tag" in r for r in doc4["repos"][0]["reasons"]),
              "红因明说 tag 与远端不一致")
        # 3c 目录不存在
        p4 = write_policy(base, os.path.join(base, "no-such-dir"), bare, name="fx4")
        rc5, doc5 = run_tool(p4)
        check(rc5 == 1 and doc5["repos"][0]["ok"] is False, "仓目录不存在判红")
        # 判别性总断言：好例 rc=0 与任一坏例 rc=1 不同
        check(rc2 == 0 and rc3 == 1, "判别性：同步绿 vs 坏例红 rc 可区分")

        # ── 工具级错误：policy 缺失 ⇒ rc=2（不是 1） ──
        rc6, _ = run_tool(os.path.join(base, "missing.json"))
        check(rc6 == 2, "policy 缺失 rc=2（工具错误与合法红区分）")
    finally:
        shutil.rmtree(base, ignore_errors=True)

    print("汇总：%d 绿 / %d 红" % (PASS, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
