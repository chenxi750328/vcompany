#!/usr/bin/env python3
"""_test-zones-check.py —— zones-check.py 三阶自证（R-20261211）

一阶：坏实例必须红，且输出指明缺哪项（反例）。
二阶：好实例必须绿（夹具 + 真实 git-policy.json）。
三阶：判据本身没坏（负控：缺 zones / 空 projects / 坏 JSON / 文件不存在 ⇒ 都红，
      证明 checker 不是空转变绿；变异：删掉好夹具一个 path ⇒ 转红）。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
CHECKER = os.path.join(HERE, "zones-check.py")
REAL_POLICY = os.path.join(os.path.dirname(HERE), "data", "git-policy.json")

PASS = FAIL = 0


def say(ok, msg):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  ✅ %s" % msg)
    else:
        FAIL += 1
        print("  ❌ %s" % msg)


def run_checker(policy_path, project=None, stage=None):
    cmd = [sys.executable, CHECKER, "--policy", policy_path, "--json"]
    if project:
        cmd += ["--project", project]
    if stage:
        cmd += ["--stage", stage]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def write_policy(tmpdir, name, zones_field):
    path = os.path.join(tmpdir, name)
    doc = {"schemaVersion": "git-policy-v1", "status": "active"}
    if zones_field is not None:
        doc["zones"] = zones_field
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    return path



def write_policy_repos(tmpdir, name, zones_field, repos):
    path = os.path.join(tmpdir, name)
    doc = {"schemaVersion": "git-policy-v1", "status": "active", "zones": zones_field, "repos": repos}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(doc, f, ensure_ascii=False)
    return path


def good_zones(tmpdir, **over):
    z = {
        "status": "proposal",
        "projects": {
            "fixture": {
                "zones": {
                    "dev": {"path": os.path.join(tmpdir, "dev"), "state": "active"},
                    "test": {"path": os.path.join(tmpdir, "test"), "state": "planned"},
                    "staging": {"path": os.path.join(tmpdir, "staging"), "state": "planned"},
                    "prod": {"path": os.path.join(tmpdir, "prod"), "state": "active"},
                },
                "git_source": {"path": tmpdir, "remote": None},
            }
        },
    }
    z.update(over)
    for sub in ("dev", "test", "staging", "prod"):
        os.makedirs(os.path.join(tmpdir, sub), exist_ok=True)
    return z


def main():
    assert os.path.isfile(CHECKER), "checker 不存在: %s" % CHECKER
    with tempfile.TemporaryDirectory() as tmp:
        # ── 一阶：坏实例必须红，且指明缺哪项 ──
        print("[一阶] 坏实例 ⇒ 红（反例）")
        bad = good_zones(tmp)
        del bad["projects"]["fixture"]["zones"]["test"]  # 缺测试区声明
        p = write_policy(tmp, "bad-missing-zone.json", bad)
        rc, out = run_checker(p)
        say(rc != 0, "缺测试区声明 ⇒ rc=%d ≠ 0" % rc)
        say("缺" in out and "测试区" in out, "输出指明缺【测试区】: %s" % [l.strip() for l in out.splitlines() if "红" in l][:1])

        bad2 = good_zones(tmp)
        bad2["projects"]["fixture"]["zones"]["dev"]["path"] = os.path.join(tmp, "不存在的目录")
        p = write_policy(tmp, "bad-missing-path.json", bad2)
        rc, out = run_checker(p)
        say(rc != 0 and "路径不存在" in out, "active 区路径不存在 ⇒ 红且报路径不存在")

        bad3 = good_zones(tmp)
        bad3["projects"]["fixture"].pop("git_source")
        p = write_policy(tmp, "bad-no-gitsource.json", bad3)
        rc, out = run_checker(p)
        say(rc != 0 and "版本真源" in out, "缺版本真源声明 ⇒ 红且报【版本真源】")

        bad4 = good_zones(tmp, status="active")  # 生效态 + planned 区
        p = write_policy(tmp, "bad-active-with-planned.json", bad4)
        rc, out = run_checker(p)
        say(rc != 0, "zones.status=active 且含 planned 区 ⇒ 红")

        # ── 二阶：好实例必须绿 ──
        print("[二阶] 好实例 ⇒ 绿")
        good = good_zones(tmp)
        p = write_policy(tmp, "good.json", good)
        rc, out = run_checker(p)
        say(rc == 0, "完整夹具（proposal，active 路径真实）⇒ rc=0")
        if os.path.isfile(REAL_POLICY):
            rc, out = run_checker(REAL_POLICY)
            say(rc == 0, "真实 data/git-policy.json ⇒ rc=0")
            rc, out = run_checker(REAL_POLICY, project="dptest")
            say(rc == 0, "真实 policy 单项目 dptest ⇒ rc=0")
            rc, out = run_checker(REAL_POLICY, project="不存在的席")
            say(rc != 0, "真实 policy 查未声明项目 ⇒ 红")
        else:
            say(False, "真实 git-policy.json 不在（%s）" % REAL_POLICY)

        # ── 三阶：判据本身没坏（负控 + 变异） ──
        print("[三阶] 判据负控 ⇒ 不许空转变绿")
        p = write_policy(tmp, "no-zones.json", None)  # 缺 zones 字段
        rc, out = run_checker(p)
        say(rc != 0 and "zones" in out, "policy 缺 zones 字段 ⇒ 红（不是空跑 0）")

        p = write_policy(tmp, "empty-projects.json", {"status": "proposal", "projects": {}})
        rc, out = run_checker(p)
        say(rc != 0, "projects 为空 ⇒ 红（零项目≠全绿）")

        broken = os.path.join(tmp, "broken.json")
        open(broken, "w").write("{not json,,")
        rc, out = run_checker(broken)
        say(rc != 0, "坏 JSON ⇒ 红")

        rc, out = run_checker(os.path.join(tmp, "不存在的.json"))
        say(rc != 0, "文件不存在 ⇒ 红")

        mut = good_zones(tmp)
        mut["projects"]["fixture"]["zones"]["prod"]["path"] = os.path.join(tmp, "dev")  # prod 指到 dev 路径
        p = write_policy(tmp, "mutant.json", mut)
        rc, out = run_checker(p)
        # prod 路径存在（=dev 目录），判据不查「区之间路径互异」——变异改为删 path：
        mut2 = good_zones(tmp)
        del mut2["projects"]["fixture"]["zones"]["staging"]["path"]
        p2 = write_policy(tmp, "mutant2.json", mut2)
        rc2, out2 = run_checker(p2)
        say(rc2 != 0, "变异：删掉 planned 区 path ⇒ 红（判据真读声明，不是只看形状）")
        say(rc != 0 and "路径相同" in out, "变异：生产区指到开发区路径 ⇒ 红")
        ro = good_zones(tmp)
        ro["projects"]["fixture"]["zones"]["prod"]["path"] = os.path.join(tmp, "dev")
        p = write_policy_repos(tmp, "ro-same-path.json", ro, {"fixture": {"managed": "read-only"}})
        rc, out = run_checker(p)
        say(rc == 0 and "路径相同" in out and "只读仓" in out, "只读仓路径相同只警告，rc 仍为 0")
        distinct = good_zones(tmp)
        p = write_policy(tmp, "distinct.json", distinct)
        rc, out = run_checker(p)
        say(rc == 0 and "路径相同" not in out, "四区路径不同 ⇒ 不报路径相同")

        # ── Z-B1 建成阶段（--stage built）三阶自证 ──
        print("[Z-B1] --stage built：planned 一律红 / 四区 active 且建成才绿")
        bz = good_zones(tmp)  # status=proposal，test/staging=planned（目录已建）
        p = write_policy(tmp, "built-with-planned.json", bz)
        rc, out = run_checker(p, stage="built")
        say(rc != 0 and "planned" in out, "built：proposal 态含 planned 区 ⇒ 红（与 zones.status 无关）")

        bz2 = good_zones(tmp)
        for zk in ("test", "staging"):
            bz2["projects"]["fixture"]["zones"][zk]["state"] = "active"
        p = write_policy(tmp, "built-all-active.json", bz2)
        rc, out = run_checker(p, stage="built")
        say(rc == 0, "built：四区全 active 且路径建成 ⇒ rc=0")

        # PL 指定负控：把一个区改回 planned 必须判红
        bz3 = good_zones(tmp)
        for zk in ("test", "staging"):
            bz3["projects"]["fixture"]["zones"][zk]["state"] = "active"
        bz3["projects"]["fixture"]["zones"]["test"]["state"] = "planned"
        p = write_policy(tmp, "built-back-to-planned.json", bz3)
        rc, out = run_checker(p, stage="built")
        say(rc != 0 and "测试区" in out and "planned" in out, "负控：把一个区改回 planned ⇒ 判红且指明测试区")

        # planned 但路径存在 ⇒ built 仍红（判的是 state 不是目录）
        p = write_policy(tmp, "built-planned-but-path.json", bz)
        rc, out = run_checker(p, stage="built")
        say(rc != 0, "built：planned 即使路径存在也判红（判 state，不靠目录巧合）")

        # 区分力：同一夹具 declared 容忍 planned（绿），built 判红 ⇒ 参数真改判据
        rc_d, _ = run_checker(p)
        say(rc_d == 0 and rc != 0, "区分力：同夹具 declared=绿 / built=红（参数不是摆设）")

        repo = os.path.join(tmp, "srcgit")
        os.makedirs(repo)
        subprocess.check_call(["git", "init", "-q", repo])
        named = good_zones(tmp)
        named["projects"]["fixture"]["git_source"] = {"path": repo, "remote": "origin"}
        p = write_policy(tmp, "remote-missing.json", named)
        rc, out = run_checker(p)
        say(rc != 0 and "不在 git remote" in out, "声明了 origin 但 git 没有这个远端 ⇒ 红")
        subprocess.check_call(["git", "-C", repo, "remote", "add", "origin", "https://example.com/fixture.git"])
        p = write_policy(tmp, "remote-present.json", named)
        rc, out = run_checker(p)
        say(rc == 0 and "不在 git remote" not in out, "git remote 里有 origin ⇒ 这条不红")

        url = "https://example.com/fixture.git"
        repos_bad = {"fixture": {"remote": "https://example.com/other.git"}}
        p = write_policy_repos(tmp, "url-mismatch.json", named, repos_bad)
        rc, out = run_checker(p)
        say(rc != 0 and "不一致" in out, "git URL 与策略登记不同 ⇒ 红")
        repos_prefix = {"fixture": {"remote": url + ".extra"}}
        p = write_policy_repos(tmp, "url-prefix.json", named, repos_prefix)
        rc, out = run_checker(p)
        say(rc != 0 and "不一致" in out, "更长 URL 不能冒充登记地址 ⇒ 红")
        repos_ok = {"fixture": {"remote": url}}
        p = write_policy_repos(tmp, "url-match.json", named, repos_ok)
        rc, out = run_checker(p)
        say(rc == 0 and "不一致" not in out, "git URL 与策略整段相同 ⇒ 这条不红")

        backup = "https://example.com/backup.git"
        subprocess.check_call(["git", "-C", repo, "remote", "add", "gitee", backup])
        p = write_policy_repos(tmp, "url-extra-remote.json", named, repos_ok)
        rc, out = run_checker(p)
        say(rc != 0 and "未写入策略" in out and backup in out, "第二条远端不在策略里 ⇒ 红")
        repos_both = {"fixture": {"remotes": [url, backup]}}
        p = write_policy_repos(tmp, "url-both.json", named, repos_both)
        rc, out = run_checker(p)
        say(rc == 0 and "未写入策略" not in out, "两条远端都整段登记 ⇒ 不红")

        only = "https://example.com/only-in-policy.git"
        repos_extra = {"fixture": {"remotes": [url, backup, only]}}
        p = write_policy_repos(tmp, "url-policy-only.json", named, repos_extra)
        rc, out = run_checker(p)
        say(rc != 0 and "git 里没有的远端" in out and only in out and "未写入策略" not in out,
            "策略多登记一条 git 没有的 URL ⇒ 红")
        subprocess.check_call(["git", "-C", repo, "remote", "set-url", "gitee", backup + ".extra"])
        p = write_policy_repos(tmp, "url-both-prefix.json", named, repos_both)
        rc, out = run_checker(p)
        say(rc != 0 and "未写入策略" in out, "第二条远端只比登记多一段 ⇒ 仍红")

    print("--- 自证结果：PASS=%d FAIL=%d ⇒ %s" % (PASS, FAIL, "ALL GREEN" if FAIL == 0 else "RED"))
    sys.exit(0 if FAIL == 0 else 1)


if __name__ == "__main__":
    main()
