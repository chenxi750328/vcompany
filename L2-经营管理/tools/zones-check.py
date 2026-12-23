#!/usr/bin/env python3
"""zones-check.py —— 四区声明机检（TSK-DEL-0970 · 总裁 /GOAL「建立四区分离和CI/CD流程」）

读 data/git-policy.json 的 zones 字段，逐项目机检：
  ① 五声明齐全：开发区(dev)/测试区(test)/预发区(staging)/生产区(prod) + 版本真源(git_source)
  ② state=active 的区，path 必须真实存在（isdir）
  ③ zones.status=active 时不允许 planned 区（proposal 阶段容忍 planned，记为缺口警告）
  ④ git_source.path 必须存在；remote=null 记缺口警告（远端备份是验收标准 §5.5）

阶段参数：--stage declared（Z-G1：repos 登记项目必须有声明）；
          --stage built（Z-B1 建成阶段：planned 区一律判红，判据=六个项目无 planned 区、四区实际建成，
          负控=把一个区改回 planned 必须判红）。

rc：0=全部声明项目通过；1=有红项。--project 可单项目跑（逐项目 rc）。
命名纪律（总裁 2026-12-11）：一律 开发区/测试区/预发区/生产区，禁止说「工作区」。
真源：docs/04-ops/四区分离与CI-CD建设方案_V1.md §5.1
自证：tools/_test-zones-check.py（R-20261211 三阶：一阶坏实例红 / 二阶好实例绿 / 三阶判据没坏）
"""
import argparse
import json
import os
import re
import subprocess
import sys

ZONE_KEYS = ("dev", "test", "staging", "prod")
CN = {"dev": "开发区", "test": "测试区", "staging": "预发区", "prod": "生产区", "git_source": "版本真源"}
VALID_STATES = ("active", "planned")


def default_policy_path():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(root, "data", "git-policy.json")


def load_policy(path):
    """返回 (policy_dict, err)。err 非 None ⇒ 读不了/坏了。"""
    if not os.path.isfile(path):
        return None, "policy 文件不存在: %s" % path
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except json.JSONDecodeError as e:
        return None, "policy JSON 解析失败: %s (%s)" % (path, e)


def recorded_https_urls(record):
    """从 repos 条目抽出完整 URL。没有这条记录就返回 None，调用方不拿 URL 做比对。"""
    if not isinstance(record, dict):
        return None
    blob = json.dumps({"remote": record.get("remote"), "remotes": record.get("remotes")}, ensure_ascii=False)
    return set(re.findall(r"https?://[^\s\"'）)]+", blob))


def check_project(name, proj, zones_status, errs, warns, repo_record=None, stage=None):
    """单项目判据。红进 errs，缺口/警告进 warns。"""
    if not isinstance(proj, dict):
        errs.append("[%s] 项目声明不是对象" % name)
        return
    z = proj.get("zones")
    if not isinstance(z, dict):
        errs.append("[%s] 缺 zones 声明表（dev/test/staging/prod 四区声明）" % name)
    else:
        for zk in ZONE_KEYS:
            ent = z.get(zk)
            if ent is None:
                errs.append("[%s] 缺%s（%s）声明" % (name, CN[zk], zk))
                continue
            if not isinstance(ent, dict):
                errs.append("[%s] %s 声明不是对象" % (name, CN[zk]))
                continue
            state = ent.get("state")
            path = ent.get("path")
            if state not in VALID_STATES:
                errs.append("[%s] %s state 非法: %r（须 active|planned）" % (name, CN[zk], state))
            if not path or not isinstance(path, str):
                errs.append("[%s] %s 缺 path 声明（声明齐全=路径写明，含 planned 的预期路径）" % (name, CN[zk]))
                continue
            if state == "active":
                if not os.path.isdir(path):
                    errs.append("[%s] %s(active) 路径不存在: %s" % (name, CN[zk], path))
            elif state == "planned":
                if stage == "built" or zones_status == "active":
                    errs.append("[%s] %s 仍为 planned（建成阶段/Z-B1 或生效态不允许未建区）" % (name, CN[zk]))
                else:
                    warns.append("[%s] %s planned（待建）: %s" % (name, CN[zk], path))
        for extra in sorted(set(z) - set(ZONE_KEYS)):
            warns.append("[%s] zones 有未知键: %s" % (name, extra))
        by_path = {}
        for zk in ZONE_KEYS:
            ent = z.get(zk)
            if not isinstance(ent, dict):
                continue
            path = ent.get("path")
            if not path or not isinstance(path, str):
                continue
            by_path.setdefault(os.path.realpath(path), []).append(zk)
        readonly = isinstance(repo_record, dict) and repo_record.get("managed") == "read-only"
        for rp, keys in by_path.items():
            if len(keys) < 2:
                continue
            msg = "[%s] %s 路径相同: %s" % (name, "、".join(CN[k] for k in keys), rp)
            if readonly:
                warns.append(msg + "（只读仓，不能在本仓拆目录）")
            else:
                errs.append(msg)
    gs = proj.get("git_source")
    if not isinstance(gs, dict):
        errs.append("[%s] 缺版本真源（git_source）声明" % name)
    else:
        gpath = gs.get("path")
        if not gpath or not isinstance(gpath, str) or not os.path.isdir(gpath):
            errs.append("[%s] 版本真源路径不存在或未声明: %r" % (name, gpath))
        remote = gs.get("remote")
        if remote in (None, ""):
            warns.append("[%s] 版本真源无远端备份（验收 §5.5 要求 git push --dry-run 通）" % name)
        elif isinstance(remote, str) and gpath and os.path.exists(os.path.join(gpath, ".git")):
            proc = subprocess.run(["git", "-C", gpath, "remote"], capture_output=True, text=True)
            names = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()] if proc.returncode == 0 else None
            if names is None or remote not in names:
                errs.append("[%s] 版本真源声明的远端 %r 不在 git remote 里" % (name, remote))
            else:
                urls = recorded_https_urls(repo_record)
                if urls is not None:
                    got = subprocess.run(["git", "-C", gpath, "remote", "get-url", remote],
                                         capture_output=True, text=True)
                    actual = got.stdout.strip()
                    registered = []
                    if isinstance(repo_record, dict):
                        reg = repo_record.get("remote")
                        if isinstance(reg, str) and reg:
                            registered.append(reg)
                        extra = repo_record.get("remotes")
                        if isinstance(extra, dict):
                            registered.extend(v for v in extra.values() if isinstance(v, str) and v)
                        elif isinstance(extra, list):
                            registered.extend(v for v in extra if isinstance(v, str) and v)
                    allowed = set(urls) | set(registered)
                    if got.returncode != 0 or actual not in allowed:
                        errs.append("[%s] 远端 %s 的 URL 与策略登记不一致: %s" % (name, remote, actual or "读不到"))
                    listed = subprocess.run(["git", "-C", gpath, "remote", "-v"],
                                            capture_output=True, text=True)
                    missing = []
                    for line in listed.stdout.splitlines():
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].startswith(("http://", "https://")) and parts[1] not in urls:
                            label = "%s %s" % (parts[0], parts[1])
                            if label not in missing:
                                missing.append(label)
                    if listed.returncode != 0 or missing:
                        errs.append("[%s] 有远端 URL 未写入策略: %s" % (name, missing[0] if missing else "git remote -v 失败"))
                    got_urls = set()
                    for line in listed.stdout.splitlines():
                        parts = line.split()
                        if len(parts) >= 2 and parts[1].startswith(("http://", "https://")):
                            got_urls.add(parts[1])
                    extra = [u for u in sorted(urls) if u not in got_urls]
                    if listed.returncode == 0 and extra:
                        errs.append("[%s] 策略登记了 git 里没有的远端: %s" % (name, extra[0]))


def run(policy_path, project_filter=None, stage=None):
    """返回 (ok, results)。results=[{project, ok, errs, warns}]

    stage="declared"（§8.1 Z-G1 声明阶段）：额外强制 repos 里登记的每个项目都必须
    在 zones.projects 有声明（负控：删掉一个项目的声明必须判红）。
    stage="built"（§8.2 Z-B1 建成阶段）：planned 区一律判红（与 zones.status 无关，
    「六个项目无 planned 区，四区实际建成」）；负控：把一个区改回 planned 必须判红。
    """
    policy, err = load_policy(policy_path)
    if err:
        return False, [{"project": "*", "ok": False, "errs": [err], "warns": []}]
    zones = policy.get("zones")
    if not isinstance(zones, dict):
        return False, [{"project": "*", "ok": False, "errs": ["policy 缺 zones 字段（四区声明机读件未建）"], "warns": []}]
    zones_status = zones.get("status")
    if zones_status not in ("proposal", "active"):
        return False, [{"project": "*", "ok": False,
                        "errs": ["zones.status 非法: %r（须 proposal|active）" % zones_status], "warns": []}]
    projects = zones.get("projects")
    if not isinstance(projects, dict) or not projects:
        return False, [{"project": "*", "ok": False, "errs": ["zones.projects 为空（没有任何项目声明）"], "warns": []}]
    results = []
    for name in sorted(projects):
        if project_filter and name != project_filter:
            continue
        errs, warns = [], []
        check_project(name, projects[name], zones_status, errs, warns,
                      repo_record=(policy.get("repos") or {}).get(name), stage=stage)
        results.append({"project": name, "ok": not errs, "errs": errs, "warns": warns})
    if project_filter and not results:
        return False, [{"project": project_filter, "ok": False,
                        "errs": ["项目 %s 不在 zones.projects 声明中" % project_filter], "warns": []}]
    if stage == "declared" and not project_filter:
        repos = policy.get("repos")
        if isinstance(repos, dict) and repos:
            for rname in sorted(repos):
                if rname not in projects:
                    results.append({"project": rname, "ok": False,
                                    "errs": ["[%s] 声明阶段(Z-G1)：在 repos 登记但缺 zones 声明" % rname],
                                    "warns": []})
    return all(r["ok"] for r in results), results


def main():
    ap = argparse.ArgumentParser(description="四区声明机检（TSK-DEL-0970）")
    ap.add_argument("--policy", default=None, help="git-policy.json 路径（默认: 本仓 data/git-policy.json）")
    ap.add_argument("--project", default=None, help="只检一个项目")
    ap.add_argument("--stage", default=None, choices=["declared", "built"],
                    help="阶段判据：declared=Z-G1 声明阶段（repos 登记项目必须有 zones 声明）；"
                         "built=Z-B1 建成阶段（planned 区一律判红，四区实际建成）")
    ap.add_argument("--json", action="store_true", help="机器可读输出")
    a = ap.parse_args()
    policy_path = a.policy or default_policy_path()
    ok, results = run(policy_path, a.project, stage=a.stage)
    if a.json:
        print(json.dumps({"ok": ok, "policy": policy_path, "results": results}, ensure_ascii=False, indent=1))
    else:
        print("=== zones-check %s ===" % policy_path)
        for r in results:
            mark = "✅" if r["ok"] else "❌"
            print("%s %s" % (mark, r["project"]))
            for e in r["errs"]:
                print("   红: %s" % e)
            for w in r["warns"]:
                print("   ⚠️  %s" % w)
        n_red = sum(1 for r in results if not r["ok"])
        print("--- 项目 %d 个，红 %d 个 ⇒ %s" % (len(results), n_red, "PASS" if ok else "FAIL"))
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
