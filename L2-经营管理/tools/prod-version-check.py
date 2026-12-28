#!/usr/bin/env python3
"""prod-version-check.py —— 方案 §5.4 后半句：生产区版本文件必须写着当前 git HEAD。

不改 systemd、不重启。ExecStart 仍是无版本号路径时，本检查只认版本文件。
版本文件在 reports/evidence/<别名>/prod-version.txt，必须有一行 sha=<prod 路径的 git rev-parse HEAD>。
sha 对不上、文件缺失、路径不是 git 检出 → 红。planned 的生产区不查。
"""
import argparse
import json
import os
import subprocess
import sys

ALIASES = {
    "dptest": "zones-dptest",
    "smartag": "zones-smartag",
    "vcompany": "zones-vcompany",
    "jianghu": "zones-jianghu",
    "neuromorphic-computing": "zones-neuromorphic",
    "tigertrade": "zones-tigertrade",
}


def repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git_head(path):
    if not os.path.isdir(path):
        return None, "路径不存在"
    proc = subprocess.run(
        ["git", "-C", path, "rev-parse", "HEAD"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "git rev-parse 失败").strip().splitlines()
        return None, err[-1] if err else "git rev-parse 失败"
    sha = proc.stdout.strip()
    if len(sha) < 7:
        return None, "HEAD 为空"
    return sha, None


def load_policy(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def check(policy, evidence_root):
    errs = []
    oks = []
    projects = ((policy.get("zones") or {}).get("projects") or {})
    if not isinstance(projects, dict) or not projects:
        return ["zones.projects 为空"], oks
    for name in sorted(projects):
        proj = projects[name]
        prod = ((proj.get("zones") or {}).get("prod") or {})
        if not isinstance(prod, dict):
            errs.append("[%s] 生产区声明不是对象" % name)
            continue
        if prod.get("state") != "active":
            continue
        path = prod.get("path") or ""
        sha, err = git_head(path)
        if err:
            errs.append("[%s] 生产区读不到 HEAD: %s (%s)" % (name, path, err))
            continue
        alias = ALIASES.get(name)
        if not alias:
            errs.append("[%s] 没有证据目录别名" % name)
            continue
        ev = os.path.join(evidence_root, alias, "prod-version.txt")
        if not os.path.isfile(ev):
            errs.append("[%s] 缺版本文件 %s（当前 HEAD %s）" % (name, ev, sha))
            continue
        lines = open(ev, encoding="utf-8").read().splitlines()
        if ("sha=%s" % sha) not in lines:
            errs.append("[%s] 版本文件 sha 不是当前 HEAD %s" % (name, sha))
            continue
        oks.append("%s sha=%s" % (name, sha[:12]))
    return errs, oks


def narrow(policy, project):
    if not project:
        return policy, None
    projects = ((policy.get("zones") or {}).get("projects") or {})
    if project not in projects:
        return None, "[%s] 不在 zones.projects" % project
    zones = dict(policy.get("zones") or {})
    zones["projects"] = {project: projects[project]}
    out = dict(policy)
    out["zones"] = zones
    return out, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--policy", default=os.path.join(repo_root(), "data", "git-policy.json"))
    ap.add_argument("--evidence-root", default=os.path.join(repo_root(), "reports", "evidence"))
    ap.add_argument("--project", default="")
    args = ap.parse_args(argv)
    policy = load_policy(args.policy)
    policy, err = narrow(policy, args.project)
    if err:
        print("FAIL", err)
        print("通过 0 ｜ 失败 1")
        return 1
    errs, oks = check(policy, args.evidence_root)
    for line in oks:
        print("PASS", line)
    for line in errs:
        print("FAIL", line)
    print("通过 %d ｜ 失败 %d" % (len(oks), len(errs)))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
