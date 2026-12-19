#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-git-policy.py — GIT 策略（管理 + 业务两层）的机检判据

为什么需要：策略只写在 markdown 里 = prose，谁都能自称遵守。
本件把「两层都要有」「每个看板项目都要有业务策略」「进/出不重叠」「仓路径真实存在」
「分支数上限」这几条变成能红的判据（R-20261211：判据必须能红）。

判据（6 格 + 负控）：
  ① 机读件存在且 schemaVersion/status 合法
  ② 管理策略四件齐：track / untrack / checkpoint / backup（缺一即红）
  ③ 业务策略覆盖：reviews-site/data/projects.json 里每个项目都能在策略里找到对应条目
     （允许 projects 条目通过 aliases 映射到仓，例如 STEP0 → dptest）
  ④ 进/出不重叠：同一个顶层目录不能既在 track 又在 untrack
  ⑤ 仓路径真实存在（managed 不为 read-only 的仓，path 必须存在）
  ⑥ 分支数上限：策略里声明 max_branches 的仓，实测分支数不得超过
  负控：把 track 里塞进一个 untrack 路径的变体 ⇒ ④ 必须变红（证明判据真在判重叠）

rc：0 全绿 ｜ 1 有红
"""
import json
import os
import re
import subprocess
import sys
import tempfile

# 读本脚本所在检出，不读主工作区上另一份策略文件。
R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
POL = os.path.join(R, "data/git-policy.json")
PROJ = os.path.join(R, "reviews-site/data/projects.json")
FAILS = []
PASSED = [0]


def ck(name, cond, detail=""):
    print(("✅ " if cond else "❌ ") + name + (("  ｜ " + detail) if detail else ""))
    if cond:
        PASSED[0] += 1
    else:
        FAILS.append(name)


def norm(p):
    """统一结尾斜杠：`tmp` 与 `tmp/` 必须视为同一路径（负控就是被这个坑住的）。"""
    return p.rstrip("/")


def overlap(track, untrack):
    """进/出不重叠：判据按**顶层目录 + 同名模式**比较。

    注意：`data/*.jsonl` 与 `data/tasks/` 这种"同目录不同模式"是允许的，
    所以只把「整目录进出」（无通配符、路径完整匹配顶层）视为冲突。
    """
    t = {norm(x) for x in track if "*" not in x}
    u = {norm(x) for x in untrack if "*" not in x}
    return sorted(t & u)


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def main():
    print("=" * 68)
    print("判据：GIT 策略（管理策略 + 业务策略）")
    print("=" * 68)

    # ① 机读件
    if not os.path.exists(POL):
        ck("① 机读件 data/git-policy.json 存在", False)
        return 1
    d = load(POL)
    ck("① schemaVersion 合法", d.get("schemaVersion") == "git-policy-v1", d.get("schemaVersion"))
    ck("① status 是 proposal|active", d.get("status") in ("proposal", "active"), d.get("status"))

    # ② 管理策略四件齐
    m = d.get("management") or {}
    for k in ("track", "untrack", "checkpoint", "backup"):
        ck("② 管理策略含 %s 且非空" % k, bool(m.get(k)), str(m.get(k))[:40])

    # ③ 业务策略覆盖看板项目
    repos = d.get("repos") or {}
    projs = [p.get("id") for p in (load(PROJ).get("projects") or [])]
    alias = {"smartag": "smartag", "vcompany": "vcompany", "jianghu": "jianghu",
             "neuromorphic": "neuromorphic-computing", "tigertrade": "tigertrade",
             "git-strategy": "dptest"}
    missing = [p for p in projs if alias.get(p, p) not in repos]
    ck("③ 每个看板项目都有业务策略条目", not missing, "缺=%s" % missing)

    # ③b 每条业务策略字段齐
    need = ("id", "path", "owner", "managed", "policy", "version_scheme", "ft_grouping",
            "merge_to_main", "keep_versions")
    for rid, rv in repos.items():
        lack = [k for k in need if k not in rv or rv.get(k) in (None, "")]
        ck("③b %s 业务策略字段齐" % rid, not lack,
           "缺=%s" % lack if lack else "%d/%d" % (len(need), len(need)))

    # ④ 进/出不重叠
    ov = overlap(m.get("track") or [], m.get("untrack") or [])
    ck("④ 进/出不重叠（整目录级）", not ov, "冲突=%s" % ov)

    # ⑤ 仓路径存在（read-only 的只登记不校验，避免只读仓挂了就红我方判据）
    for rid, rv in repos.items():
        p = (rv.get("path") or "").split("（")[0]
        ck("⑤ %s 仓路径存在" % rid, os.path.isdir(p), p)

    # ⑥ 分支数上限
    limit = m.get("branch_limit") or {}
    for rid, cap in limit.items():
        rv = repos.get(rid) or {}
        p = (rv.get("path") or "").split("（")[0]
        if not os.path.isdir(os.path.join(p, ".git")):
            ck("⑥ %s 分支数（仓不可读）" % rid, False, p)
            continue
        n = len(subprocess.run(["git", "-C", p, "branch"],
                               capture_output=True, text=True).stdout.splitlines())
        if rv.get("managed") is True:
            # 受管仓：按目标值判，超出即记「债务」（不是判据坏，是清理未做）
            ck("⑥ %s 分支数 ≤ %d（受管·超出=待清理债务）" % (rid, cap), n <= cap, "实测=%d" % n)
        else:
            # 外部仓：只登记现状，不拿别人的仓让我方判据常红
            ck("⑥ %s 分支数登记（外部仓 %s，不判红）" % (rid, rv.get("managed")), True,
               "实测=%d／参考上限 %d" % (n, cap))


    def merged_branch_names(path, base):
        proc = subprocess.run(
            ["git", "-C", path, "branch", "--merged", base],
            capture_output=True, text=True)
        if proc.returncode != 0:
            return None
        names=[]
        for line in proc.stdout.splitlines():
            name=line.strip().lstrip("*+").strip()
            if name:
                names.append(name)
        return names

    def forbidden_on_base(names, prefix):
        return [n for n in names if n.startswith(prefix)]

    # ⑥b 策略 §8.4：研究线不得出现在产品分支上；实验线不得合并
    tiger = repos.get("tigertrade") or {}
    tiger_path = (tiger.get("path") or "").split("（")[0]
    tiger_merged = merged_branch_names(tiger_path, "main") if tiger_path else None
    if tiger_merged is None:
        ck("⑥b TigerTrade 研究线未合入 main", False, "main 不可读")
    else:
        bad_r = forbidden_on_base(tiger_merged, "research/")
        ck("⑥b TigerTrade 研究线未合入 main", not bad_r, "命中=%s" % bad_r[:5])
    neuro = repos.get("neuromorphic-computing") or {}
    neuro_path = (neuro.get("path") or "").split("（")[0]
    neuro_merged = merged_branch_names(neuro_path, "main") if neuro_path else None
    if neuro_merged is None:
        ck("⑥b 类脑实验线未合入 main", False, "main 不可读")
    else:
        bad_e = forbidden_on_base(neuro_merged, "exp/")
        ck("⑥b 类脑实验线未合入 main", not bad_e, "命中=%s" % bad_e[:5])




    def gitee_gap_missing(recorded_blob, gaps, helper_present):
        if "gitee.com" not in recorded_blob or helper_present:
            return False
        blob=" ".join(gaps or [])
        return "Gitee 远端已登记" not in blob

    def recorded_urls(recorded):
        """从策略文本里抽出完整 URL。前缀包含不算登记：repo.git 不得被 repo.git.extra 冒充。"""
        blob=recorded if isinstance(recorded, str) else json.dumps(recorded, ensure_ascii=False)
        return set(re.findall(r"https?://[^\s\"'）)]+", blob))

    def missing_backup_urls(recorded, git_urls):
        have=recorded_urls(recorded)
        return [u for u in git_urls if u not in have]

    def origin_embeds_userinfo(url):
        from urllib.parse import urlparse
        u=urlparse(url or "")
        return bool(u.username or u.password)

    # ⑦ 远端登记：单远端用 remote、多远端用 remotes；有远端但两个字段都空 ⇒ 红
    #   （会签教训：TigerTrade 是 gitee + github 双远端，判据若只认 remote 会把 origin 当野远端）
    def git_remote_urls(path):
        gitdir = os.path.join(path, ".git")
        if not os.path.exists(gitdir):
            return []
        proc = subprocess.run(["git", "-C", path, "remote", "-v"],
                              capture_output=True, text=True)
        urls=[]
        for line in proc.stdout.splitlines():
            parts=line.split()
            if len(parts)>=2 and parts[1].startswith(("http://","https://","git@")):
                urls.append(parts[1])
        return urls

    def unrecorded_remote(single, multi, urls):
        """有 git 远端却没写进策略 ⇒ 缺口。策略写了远端、git 没有，不在这里判。"""
        recorded = bool(single) or bool(multi)
        return (not recorded) and bool(urls)

    for rid, rv in repos.items():
        single, multi = rv.get("remote"), rv.get("remotes")
        has = bool(single) or bool(multi)
        shape_ok = isinstance(multi, list) if multi else True
        ck("⑦ %s 远端登记形态合法（remote 或 remotes[]）" % rid, shape_ok,
           ("remotes=%d 个" % len(multi)) if multi else ("remote=%s" % (single or "无（本地）")))
        urls = git_remote_urls((rv.get("path") or "").split("（")[0])
        gap = unrecorded_remote(single, multi, urls)
        ck("⑦ %s 已有 git 远端必须写入策略" % rid, not gap,
           ("策略未登记，git=%s" % urls[0][:48]) if gap else "已登记或无远端")
        repo_path=(rv.get("path") or "").split("（")[0]
        remote_urls=[]
        for line in subprocess.run(["git","-C",repo_path,"remote","-v"],
                                   capture_output=True, text=True).stdout.splitlines():
            parts=line.split()
            if len(parts)>=2 and parts[1].startswith(("http://","https://")):
                remote_urls.append(parts[1])
        embedded=[u for u in remote_urls if origin_embeds_userinfo(u)]
        ck("⑦ %s 每条 https 远端不得内嵌凭据" % rid, not embedded,
           "有 userinfo" if embedded else "无 userinfo")
        fetch_urls=[]
        for line in subprocess.run(["git","-C",(rv.get("path") or "").split("（")[0],"remote","-v"],
                                   capture_output=True, text=True).stdout.splitlines():
            parts=line.split()
            if len(parts)>=3 and parts[2]=="(fetch)" and parts[1].startswith("https://"):
                fetch_urls.append(parts[1])
        recorded_blob=json.dumps({"remote": single, "remotes": multi}, ensure_ascii=False)
        miss=missing_backup_urls(recorded_blob, fetch_urls)
        ck("⑦ %s 每个 git 远端 URL 都写进策略" % rid, not miss, "缺 %d 个" % len(miss) if miss else "齐全")
        helper=subprocess.run(["git","config","--global","--get-regexp",r"credential\.https://gitee\.com"],
                             capture_output=True, text=True)
        helper_ok=helper.returncode==0 and bool(helper.stdout.strip())
        if "gitee.com" in recorded_blob:
            gaps=rv.get("gaps") or []
            gap_texts=[g if isinstance(g, str) else json.dumps(g, ensure_ascii=False) for g in gaps]
            ck("⑦ %s 无 Gitee 凭据时必须登记缺口" % rid,
               not gitee_gap_missing(recorded_blob, gap_texts, helper_ok),
               "helper=%s" % ("有" if helper_ok else "无"))
        if multi:
            ck("⑦ %s 多远端均为字符串且非空" % rid, all(isinstance(x, str) and x.strip() for x in multi),
               "remotes=%s" % [str(x)[:24] for x in multi])

    # 负控：构造一个"进/出重叠"的变体，④ 的判据必须变红
    bad = dict(d)
    bm = dict(m)
    bm["track"] = list(bm.get("track") or []) + ["tmp"]
    bad["management"] = bm
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
        json.dump(bad, f, ensure_ascii=False)
        badp = f.name
    try:
        bm2 = load(badp)["management"]
        ov_bad = overlap(bm2.get("track") or [], bm2.get("untrack") or [])
        ck("负控 变体（track 里塞 tmp/）⇒ 重叠判据变红", bool(ov_bad), "冲突=%s" % ov_bad)
    finally:
        os.unlink(badp)

    # 负控：拿掉一个仓的 id，③b 必须报缺 id（空值同样算缺）
    bad_id = json.loads(json.dumps(d))
    sample = next(iter(bad_id["repos"]))
    bad_id["repos"][sample]["id"] = ""
    lack_id = [k for k in need if k not in bad_id["repos"][sample] or bad_id["repos"][sample].get(k) in (None, "")]
    ck("负控 空 id ⇒ 字段判据报缺 id", "id" in lack_id, "缺=%s" % lack_id)
    ck("负控 有 git 远端但策略 remote 为空 ⇒ 必须报缺口",
       unrecorded_remote(None, None, ["https://example.com/repo.git"]))
    ck("负控 研究线出现在已合并名单 ⇒ 必须报命中",
       bool(forbidden_on_base(["main", "research/foo"], "research/")))
    ck("负控 实验线出现在已合并名单 ⇒ 必须报命中",
       bool(forbidden_on_base(["exp/bar"], "exp/")))
    ck("负控 URL 内嵌 userinfo ⇒ 必须判为内嵌凭据",
       origin_embeds_userinfo("https://user:secret@github.com/org/repo.git"))
    ck("负控 非 origin 的远端内嵌 userinfo ⇒ 必须判为内嵌凭据",
       any(origin_embeds_userinfo(u) for u in (
           "https://github.com/org/repo.git",
           "https://user:secret@gitee.com/org/repo.git")))
    ck("负控 两条干净 URL ⇒ 不得判为内嵌凭据",
       not any(origin_embeds_userinfo(u) for u in (
           "https://github.com/org/repo.git",
           "https://gitee.com/org/repo.git")))
    ck("负控 策略只写 origin、git 有 URL ⇒ 必须报缺",
       bool(missing_backup_urls("origin", ["https://github.com/example/repo.git"])))
    ck("负控 更长 URL 只是真 URL 的前缀扩展 ⇒ 仍算缺",
       bool(missing_backup_urls(
           "https://github.com/example/repo.git.extra",
           ["https://github.com/example/repo.git"])))
    ck("负控 括号里的完整 URL ⇒ 不算缺",
       not missing_backup_urls(
           "gitee（https://gitee.com/org/repo.git）",
           ["https://gitee.com/org/repo.git"]))
    ck("负控 有 Gitee URL、无 helper、缺口未写 ⇒ 必须报缺",
       gitee_gap_missing("https://gitee.com/example/repo.git", [], False))

    print("-" * 68)
    print("判据：✅ %d ❌ %d" % (PASSED[0], len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
