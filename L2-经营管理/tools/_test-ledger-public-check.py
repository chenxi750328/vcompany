#!/usr/bin/env python3
# _test-ledger-public-check.py — Z-B9 判据三阶自证（R-20261211）
#
# 一阶（坏例判红）：临时仓 + GitHub 远端 + 跟踪台账类文件 ⇒ ledger-public-check rc=1
# 二阶（净判绿）：同仓台账全部移出跟踪 ⇒ rc=0
# 三阶（反例翻绿 + 例外生效）：
#   3a. 坏例仓删掉 GitHub 远端（只剩本地远端）⇒ rc=0（不适用）——证明红是「公开远端×台账」组合所致
#   3b. 台账文件全部落在 sim/ledger/ 下 ⇒ rc=0——证明例外口径生效
#   3c. 非 git 目录 ⇒ rc=2（工具错误，不混入 0/1）
# 真实负控：当前 dptest（GitHub 远端 + 约 7860 台账文件）⇒ 必须 rc=1（方案 §8.2 Z-B9 行）
#
# 任何一阶红 = 判据坏了，先修判据再派人。
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECK = os.path.join(HERE, "ledger-public-check.py")
DP_MAIN = "/home/cx/dptest"

PASS = 0
FAIL = 0


def run_check(repo):
    r = subprocess.run(
        [sys.executable, CHECK, "--repo", repo], capture_output=True, text=True
    )
    return r.returncode, r.stdout


def expect(name, got, want):
    global PASS, FAIL
    if got == want:
        PASS += 1
        print(f"  ok: {name}（rc={got}）")
    else:
        FAIL += 1
        print(f"  FAIL: {name}：期望 rc={want}，实得 rc={got}")


def git(repo, *args):
    subprocess.run(
        ["git", "-C", repo, *args],
        capture_output=True, text=True, check=True,
    )


def mk_repo(root):
    os.makedirs(root)
    git(root, "init", "-q")
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "t")


def add_files(repo, paths):
    for p in paths:
        fp = os.path.join(repo, p)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "w") as f:
            f.write("{}\n")
    for p in paths:
        subprocess.run(["git", "-C", repo, "add", "--", p], check=True)
    git(repo, "commit", "-q", "-m", "t")


def main():
    global PASS, FAIL
    tmp = tempfile.mkdtemp(prefix="zbb9-")
    try:
        # ── 一阶：坏例判红 ──
        bad = os.path.join(tmp, "bad")
        mk_repo(bad)
        git(bad, "remote", "add", "origin", "https://github.com/x/y.git")
        ledger = [
            "data/ledger/a.jsonl",
            "reports/r.jsonl",
            "reviews-site/data/s.json",
            "config/agnet/clones.json",
        ]
        add_files(bad, ledger)
        rc, out = run_check(bad)
        expect("一阶·GitHub 远端+跟踪台账 ⇒ 判红", rc, 1)
        if "4" not in out:
            FAIL += 1
            print("  FAIL: 一阶·输出未报出台账数 4")
        else:
            PASS += 1
            print("  ok: 一阶·输出报出台账数 4")

        # ── 二阶：净判绿 ──
        for p in ledger:
            subprocess.run(
                ["git", "-C", bad, "rm", "-q", "--cached", "--", p], check=True
            )
        git(bad, "commit", "-q", "-m", "remove ledger from tracking")
        rc, _ = run_check(bad)
        expect("二阶·台账移出跟踪 ⇒ 判绿", rc, 0)

        # ── 三阶 3a：反例翻绿（删 GitHub 远端）──
        add_files(bad, ["data/ledger/b.jsonl"])
        git(bad, "remote", "remove", "origin")
        git(bad, "remote", "add", "local", "/tmp/nonexistent-remote.git")
        rc, out = run_check(bad)
        expect("三阶a·有台账但无公开远端 ⇒ 不适用判绿", rc, 0)
        if "不适用" not in out:
            FAIL += 1
            print("  FAIL: 三阶a·输出未明说『不适用』")
        else:
            PASS += 1
            print("  ok: 三阶a·输出明说『不适用』")

        # ── 三阶 3b：sim/ledger 例外生效（先把 3a 的真台账移出跟踪）──
        subprocess.run(
            ["git", "-C", bad, "rm", "-q", "--cached", "--", "data/ledger/b.jsonl"],
            check=True,
        )
        git(bad, "commit", "-q", "-m", "untrack real ledger")
        git(bad, "remote", "remove", "local")
        git(bad, "remote", "add", "origin", "https://gitee.com/x/y.git")
        add_files(bad, ["data/sim/ledger/c.jsonl", "sim/ledger/d.jsonl"])
        rc, _ = run_check(bad)
        expect("三阶b·台账全在 sim/ledger/ ⇒ 例外判绿", rc, 0)

        # ── 三阶 3c：非 git 目录 ⇒ rc=2 ──
        plain = os.path.join(tmp, "plain")
        os.makedirs(plain)
        rc, _ = run_check(plain)
        expect("三阶c·非 git 目录 ⇒ 工具错误 rc=2", rc, 2)

        # ── 真实负控：dptest 必须判红 ──
        rc, out = run_check(DP_MAIN)
        expect("负控·dptest（GitHub 远端+台账）⇒ 判红", rc, 1)
        if "github.com" not in out.lower():
            FAIL += 1
            print("  FAIL: 负控·输出未列出 github 远端")
        else:
            PASS += 1
            print("  ok: 负控·输出列出 github 远端")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print(f"--- pass={PASS} fail={FAIL}")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())