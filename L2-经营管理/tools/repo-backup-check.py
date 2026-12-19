#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""软件仓远端备份机检（TSK-DEL-0969 · §8.2 Z-B5 / Z-R5 · 建成阶段）。

判据（派单 chat-20261216-124841-bfe29c · 陈小九-CTO）：
  软件仓远端最新提交与本地发布 tag 一致 ⇒ rc=0。逐仓三条，全过才绿：
    R1 本地存在发布 tag（HEAD 可达的最近 tag）；无 tag ⇒ 判红（判据不可满足）。
    R2 远端最新提交 == 本地发布 tag 所指提交（git ls-remote <远端> HEAD）；
       远端不可达 ⇒ 判红（fail-closed，核不了就是没备份）。
    R3 本地无未推送提交（负控：本地多一个未推送提交 ⇒ 必须判红）。
       remote head 对象在本地 ⇒ rev-list <remote>..HEAD 计数；
       不在本地（远端领先）⇒ 退回 HEAD --not --remotes 计数。

仓单真源：data/git-policy.json 的 repos（path 取首个空白前 token，容忍注记；
remotes 兼容 str / list，取首个 https URL）。

退出码：0 = 全部仓绿；1 = 有红（合法发现）；2 = 工具自身错误（policy 缺失/坏 JSON）。
黄不适用：本判据无「无真源挂账」语义，核不了一律红。

自证：python3 tools/_test-repo-backup-check.py（R-20261211 三阶：坏例红/好例绿/判别性）。
红线：只读检查（不 fetch/不 push/不写被检仓）；不写 /home/cx/vcompany。
"""
import argparse
import json
import os
import re
import subprocess
import sys

LSREMOTE_TIMEOUT = 30  # 秒；网络不可达不吊死门禁


def repo_root():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def default_policy_path():
    return os.path.join(repo_root(), "data", "git-policy.json")


def _git(repo, *args, timeout=60):
    """在 repo 内跑 git，返回 (rc, stdout, stderr)。"""
    p = subprocess.run(["git", "-C", repo] + list(args),
                       capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def _path_token(path_val):
    """path 字段可能带中文注记（全角/半角括号或空格），在首个分隔符处截断。"""
    s = str(path_val or "")
    return re.split(r"[\s（(]", s, 1)[0]


def _remote_candidates(path, spec):
    """收集远端候选（按序）：remotes 列表 URL → remote 值（URL/路径直接用；
    远端名如 origin/github 用 git remote get-url 解析）→ origin 兜底。"""
    cands = []

    def _add(u):
        if u and u not in cands:
            cands.append(u)

    remotes = spec.get("remotes")
    if isinstance(remotes, list):
        for r in remotes:
            if isinstance(r, dict):
                for v in r.values():
                    m = re.search(r"https?://\S+", str(v))
                    if m:
                        _add(m.group(0))
            else:
                m = re.search(r"https?://\S+", str(r))
                if m:
                    _add(m.group(0))
                elif str(r).strip().startswith("/") or "://" in str(r):
                    _add(str(r).strip())
    rv = spec.get("remote")
    if isinstance(rv, str) and rv.strip():
        s = rv.strip()
        m = re.search(r"https?://\S+", s)
        if m:
            _add(m.group(0))
        elif s.startswith("/") or "://" in s:
            _add(s)
        elif path:
            for name in (s, "origin"):
                rc, url, _ = _git(path, "remote", "get-url", name)
                if rc == 0 and url:
                    _add(url)
    return cands


def check_repo(name, path, spec):
    """返回 (ok: bool|None, reasons: list[str])。ok=None ⇒ 工具级不可判（计红）。"""
    reasons = []
    if not path or not os.path.isdir(path):
        return False, ["仓目录不存在: %s" % path]
    rc, _, err = _git(path, "rev-parse", "--git-dir")
    if rc != 0:
        return False, ["不是 git 仓: %s（%s）" % (path, err)]

    # R1 本地发布 tag
    rc, tag, _ = _git(path, "describe", "--tags", "--abbrev=0", "HEAD")
    if rc != 0 or not tag:
        return False, ["本地无发布 tag（HEAD 不可达任何 tag），判据不可满足"]
    rc, tag_sha, _ = _git(path, "rev-list", "-n", "1", tag)
    if rc != 0 or not tag_sha:
        return False, ["tag %s 无法解析提交" % tag]

    # R2 远端最新提交 == 本地发布 tag（候选远端按序试，第一个应答者为准；全不可达 fail-closed）
    cands = _remote_candidates(path, spec)
    if not cands:
        return False, ["git-policy 未声明可解析的远端，无法核对备份"]
    remote_sha = ""
    used = ""
    errs = []
    for url in cands:
        try:
            p = subprocess.run(["git", "ls-remote", url, "HEAD"],
                               capture_output=True, text=True, timeout=LSREMOTE_TIMEOUT)
        except subprocess.TimeoutExpired:
            errs.append("%s 不可达（%ds 超时）" % (url, LSREMOTE_TIMEOUT))
            continue
        if p.returncode != 0:
            errs.append("%s 查询失败: %s" % (url, p.stderr.strip()[:100]))
            continue
        sha = p.stdout.split()[0] if p.stdout.split() else ""
        if not sha:
            errs.append("%s 无 HEAD" % url)
            continue
        remote_sha, used = sha, url
        break
    if not remote_sha:
        return False, ["全部远端不可达/不可查（fail-closed 判红）：" + "；".join(errs)]
    if remote_sha != tag_sha:
        return False, ["远端 %s 最新提交 %s ≠ 本地发布 tag %s（%s）"
                       % (used, remote_sha[:12], tag_sha[:12], tag)]

    # R3 本地无未推送提交（负控判据）
    rc, obj_ok, _ = _git(path, "cat-file", "-e", remote_sha + "^{commit}")
    if rc == 0:
        rc2, n, _ = _git(path, "rev-list", "--count", remote_sha + "..HEAD")
        if rc2 == 0 and int(n or 0) > 0:
            return False, ["本地有 %s 个未推送提交（负控命中）" % n]
    else:
        rc2, n, _ = _git(path, "rev-list", "--count", "HEAD", "--not", "--remotes")
        if rc2 == 0 and int(n or 0) > 0:
            return False, ["本地有 %s 个未推送提交（对 remote-tracking 计）" % n]
    return True, ["远端 %s 最新 %s == 本地 tag %s，无未推送提交" % (used, remote_sha[:12], tag_sha[:12])]


def load_policy(path):
    if not os.path.isfile(path):
        return None, "policy 不存在: %s" % path
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (json.JSONDecodeError, OSError) as e:
        return None, "policy 不是合法 JSON: %s" % e
    repos = doc.get("repos") if isinstance(doc, dict) else None
    if not isinstance(repos, dict) or not repos:
        return None, "policy 缺 repos 字典"
    return repos, None


def main():
    ap = argparse.ArgumentParser(description="软件仓远端备份机检（Z-B5）")
    ap.add_argument("--policy", default=default_policy_path())
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()

    repos, err = load_policy(a.policy)
    if err:
        print("[repo-backup-check] 工具错误：%s" % err, file=sys.stderr)
        return 2

    results = []
    n_red = 0
    for name in sorted(repos):
        spec = repos[name] or {}
        path = _path_token(spec.get("path"))
        ok, reasons = check_repo(name, path, spec)
        results.append({"repo": name, "path": path,
                        "ok": bool(ok), "reasons": reasons})
        if not ok:
            n_red += 1

    total = len(results)
    if a.json:
        print(json.dumps({"total": total, "red": n_red, "rc": 1 if n_red else 0,
                          "repos": results}, ensure_ascii=False, indent=1))
    else:
        print("[repo-backup-check] Z-B5 远端备份机检（判据：远端最新提交==本地发布 tag 且无未推送提交）")
        for r in results:
            mark = "绿" if r["ok"] else "红"
            print("  [%s] %s（%s）" % (mark, r["repo"], r["path"]))
            for reason in r["reasons"]:
                print("        %s" % reason)
        print("汇总：仓 %d 个，红 %d 个 ⇒ %s" % (total, n_red, "PASS" if n_red == 0 else "FAIL"))
    return 1 if n_red else 0


if __name__ == "__main__":
    sys.exit(main())
