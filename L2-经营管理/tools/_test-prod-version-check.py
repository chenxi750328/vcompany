#!/usr/bin/env python3
"""prod-version-check 三阶自证（R-20261211）。
一阶：sha 对不上必须红
二阶：sha 等于该检出 HEAD 必须绿
三阶：只看文件在不在会放过错 sha；真判据必须拒绝同一份错文件
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
import importlib.util
spec = importlib.util.spec_from_file_location(
    "prod_version_check", os.path.join(HERE, "prod-version-check.py"))
pvc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pvc)


def main():
    fail = 0
    with tempfile.TemporaryDirectory() as td:
        repo = os.path.join(td, "repo")
        os.makedirs(repo)
        subprocess.check_call(["git", "init", "-q", repo])
        subprocess.check_call(["git", "-C", repo, "config", "user.email", "t@example.com"])
        subprocess.check_call(["git", "-C", repo, "config", "user.name", "t"])
        open(os.path.join(repo, "a.txt"), "w").write("a\n")
        subprocess.check_call(["git", "-C", repo, "add", "a.txt"])
        subprocess.check_call(["git", "-C", repo, "commit", "-q", "-m", "a"])
        sha = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD"], text=True).strip()
        policy = {"zones": {"projects": {"dptest": {"zones": {"prod": {"state": "active", "path": repo}}}}}}
        ev = os.path.join(td, "evidence")
        os.makedirs(os.path.join(ev, "zones-dptest"))
        bad = os.path.join(ev, "zones-dptest", "prod-version.txt")
        open(bad, "w").write("sha=0123456789abcdef0123456789abcdef01234567\n")
        errs, oks = pvc.check(policy, ev)
        if errs and not oks:
            print("✅ 一阶：错 sha ⇒ 红")
        else:
            print("❌ 一阶：错 sha 被判绿", errs, oks)
            fail += 1
        open(bad, "w").write("sha=%s\n" % sha)
        errs, oks = pvc.check(policy, ev)
        if oks and not errs:
            print("✅ 二阶：当前 HEAD ⇒ 绿")
        else:
            print("❌ 二阶：当前 HEAD 被判红", errs, oks)
            fail += 1
        open(bad, "w").write("sha=0123456789abcdef0123456789abcdef01234567\n")
        exists_only = os.path.isfile(bad)
        errs, oks = pvc.check(policy, ev)
        if exists_only and errs and not oks:
            print("✅ 三阶：文件在但 sha 错，仍红")
        else:
            print("❌ 三阶：存在性被当成通过")
            fail += 1
        pol = os.path.join(td, "policy.json")
        json.dump(policy, open(pol, "w"))
        cli = os.path.join(HERE, "prod-version-check.py")
        bad_name = subprocess.run([sys.executable, cli, "--policy", pol, "--evidence-root", ev, "--project", "nosuch"], capture_output=True, text=True)
        good_name = subprocess.run([sys.executable, cli, "--policy", pol, "--evidence-root", ev, "--project", "dptest"], capture_output=True, text=True)
        # 三阶结束后文件里是错 sha，所以 --project dptest 必须红；nosuch 也必须红
        if bad_name.returncode != 0 and good_name.returncode != 0 and "nosuch" in bad_name.stdout:
            print("✅ 单项目：未知项目红，错 sha 的 dptest 也红")
        else:
            print("❌ 单项目过滤", bad_name.returncode, good_name.returncode, bad_name.stdout, good_name.stdout)
            fail += 1
        open(bad, "w").write("sha=%s\n" % sha)
        good_name = subprocess.run([sys.executable, cli, "--policy", pol, "--evidence-root", ev, "--project", "dptest"], capture_output=True, text=True)
        if good_name.returncode == 0 and "PASS dptest" in good_name.stdout:
            print("✅ 单项目：--project dptest 只放行这一条")
        else:
            print("❌ 单项目放行", good_name.returncode, good_name.stdout)
            fail += 1
    print("--- 自证 fail=%d ⇒ %s" % (fail, "PASS" if fail == 0 else "FAIL"))
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
