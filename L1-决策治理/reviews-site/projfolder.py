#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""projfolder.py —— 项目文件夹体检（项目看板「项目文件夹」段的数据源）。

总裁 2026-12-04：「在项目看板中，增加项目文件夹内容；并参照业界类似的项目，给出项目文件夹的
参考范例，让各自的 PL 检视自己的项目文件夹是否规范，是否需要整理。」

口径（三条，机械可判，不做模糊推断）：
1. **只报我扫到的事实**：目录/文件存在与否、文件数、最后修改时间。扫不到就说扫不到，
   不把「没扫到」写成「没有」（ROOTS 里路径不存在 ⇒ 显式 missing）。
2. **规范是清单，不是印象**：REQUIRED 九桶每桶给出「认哪个目录名/关键词」，
   命中就是命中，缺失就给一句整理动作。判据不看开发者心情。
3. **卫生单独算**：散落文档、备份/临时件、疑似密钥、大文件各自计数，
   不合规**不合并**成一个「不健康」标签（否则 PL 不知道先动哪一件）。

业界参照（写在这里，是为了让 PL 能自己核对，而不是信我一句「业界如此」）：
  · PMBOK / PMI：项目文档集（章程 charter、计划 plan、监控与变更、干系人与评审记录）
  · PRINCE2：管理产品（Business Case / PID / Stage Plan / Quality Register / Issues）
  · CMMI / DASP：需求 RTM（追溯矩阵）、评审记录、测试报告、缺陷登记
  · GitHub 仓惯例：README / CONTRIBUTING / CHANGELOG / LICENSE / docs / tests / scripts / .github
  · IPD（本公司门径）：docs/ipd/TR1（OR 清单·需求分析·领域架构·方案与成本·可靠性）+ TR2 分解与追溯
  · ADR（Architecture Decision Record）：决策单独成文，进 docs/decisions 或 docs/*/adr
"""
from __future__ import annotations

import json
import os
import time

ROOT = "/home/cx/dptest"

# 项目 → 物理仓（一处项目可能有多个仓：平台自身就是「规则仓 + 工作区」两处）
ROOTS = {
    "smartag": [("主仓", "/home/cx/smartag")],
    "vcompany": [("平台仓（只读）", "/home/cx/vcompany"), ("工作区", "/home/cx/dptest")],
    "jianghu": [("主仓", "/home/cx/agentfuture")],
    "neuromorphic": [("主仓", "/home/cx/neuromorphic-computing")],
    "tigertrade": [("主仓", "/home/cx/tigertrade")],
}

# 扫描时不进的重目录（进了只会拖慢且与「项目文件夹规范」无关）
SKIP = {"node_modules", ".git", "__pycache__", ".venv", "venv", "dist", "build", ".next",
        "coverage", ".pytest_cache", ".mypy_cache", ".ruff_cache", "backups", "attachments"}

# 九桶必备件（level: 必备/建议）。match.dirs 精确名；match.kw 目录名含关键词（不区分大小写）
REQUIRED = [
    {"key": "charter", "name": "立项/章程", "level": "必备",
     "dirs": ["00-charter", "charter", "01-concept", "立项"],
     "kw": ["charter", "章程", "立项", "concept"],
     "advice": "补 00-charter/：一页纸写清 目标 / 范围 / PL / 资源 / 预算 / 谁批的（对标 PMBOK 章程、PRINCE2 Business Case）"},
    {"key": "req", "name": "需求", "level": "必备",
     "dirs": ["01-requirements", "requirements", "reqs", "TR1", "submission"],
     "kw": ["requirement", "需求", "or-list", "ors"],
     "advice": "补 01-requirements/：OR 清单 + 需求分析 + 追溯矩阵 RTM（对标 CMMI 需求管理；本公司落 docs/ipd/TR1）"},
    {"key": "design", "name": "设计", "level": "必备",
     "dirs": ["02-design", "design", "05-design", "arch"],
     "kw": ["design", "设计", "arch", "adr", "architecture"],
     "advice": "补 02-design/：架构（领域/运行时）+ 接口清单 + 关键决策 ADR（对标 IPD TR1 领域架构、TR2 系统设计）"},
    {"key": "plan", "name": "计划", "level": "必备",
     "dirs": ["03-plan", "plan", "03-ipd"],
     "kw": ["plan", "计划", "roadmap", "milestone"],
     "advice": "补 03-plan/：4R（需求/资源/风险/节奏）+ 里程碑 + 预算（对标 PRINCE2 Stage Plan；本公司走 ipd-plan）"},
    {"key": "test", "name": "测试", "level": "必备",
     "dirs": ["04-test", "tests", "test", "07-test", "06-qa"],
     "kw": ["test", "测试", "qa", "spec"],
     "advice": "补 04-test/：用例 + 测试报告 + 缺陷登记（对标 CMMI 验证/确认）"},
    {"key": "review", "name": "评审记录", "level": "必备",
     "dirs": ["06-reviews", "reviews", "09-review", "review"],
     "kw": ["review", "评审", "reply", "答复"],
     "advice": "补 06-reviews/：TR 评审记录 + 批注答复 + 独立复核意见（有结论、有签字人、有日期）"},
    {"key": "ops", "name": "发布/运维", "level": "建议",
     "dirs": ["ops", "deploy", "release", "08-deploy", "scripts"],
     "kw": ["ops", "deploy", "release", "runbook", "运维", "发布"],
     "advice": "补 ops/：部署步骤 + 回滚方案 + 巡检手册（发布前必须能回答「怎么退回去」）"},
    {"key": "reports", "name": "报告产出", "level": "建议",
     "dirs": ["reports", "report"],
     "kw": ["report", "报告"],
     "advice": "补 reports/：按单号或日期命名的报告（可追溯；不要让结论只活在聊天记录里）"},
    {"key": "archive", "name": "归档", "level": "建议",
     "dirs": ["archive", "archived", "deprecated"],
     "kw": ["archive", "归档", "deprecated"],
     "advice": "补 archive/：过期/下线件留档不删除（删了就没有历史，查不到当初为什么这么做）"},
]

# 根文件（单文件级）
ROOT_FILES = [
    {"key": "readme", "name": "README", "names": ["README.md", "README.rst", "readme.md"],
     "level": "必备", "advice": "补 README.md：一页纸说明这是什么、怎么跑、谁是 PL"},
    {"key": "changelog", "name": "CHANGELOG", "names": ["CHANGELOG.md", "CHANGELOG", "CHANGES.md", "HISTORY.md"],
     "level": "建议", "advice": "补 CHANGELOG.md：版本与行为变化按时间倒序，外部读者只看这一页"},
    {"key": "contributing", "name": "CONTRIBUTING", "names": ["CONTRIBUTING.md", "AGENTS.md"],
     "level": "建议", "advice": "补 CONTRIBUTING.md 或 AGENTS.md：谁能改、怎么提、门禁是什么"},
]

# 卫生项（各自独立计数，不合并成「不健康」）
_STRAY_OK = {"README.md", "readme.md", "CHANGELOG.md", "LICENSE", "LICENSE.md", "CONTRIBUTING.md",
             "AGENTS.md", "SOUL.md", "IDENTITY.md", "USER.md", "HEARTBEAT.md", "Makefile",
             "SECURITY.md", "CODE_OF_CONDUCT.md", "requirements.txt", "pyproject.toml"}
_SECRET_PAT = (".env", "credentials", "secret", "id_rsa", ".pem", "openapicfg")


def _entries(path, limit=4000):
    """列一层（目录优先）；跳过重目录。返回 [(name, is_dir, size)]。"""
    out = []
    try:
        with os.scandir(path) as it:
            for e in it:
                if e.name in SKIP:
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        out.append((e.name, True, 0))
                    else:
                        out.append((e.name, False, e.stat(follow_symlinks=False).st_size))
                except OSError:
                    continue
                if len(out) >= limit:
                    break
    except OSError:
        return None
    return sorted(out, key=lambda x: (not x[1], x[0].lower()))


def _scan_repo(path):
    """扫一个仓：depth 1 全列，depth 2 只列目录名（够认九桶，不拖时间）。"""
    if not os.path.isdir(path):
        return {"path": path, "exists": False, "dirs": [], "files": [], "subdirs": {}, "error": "路径不存在"}
    top = _entries(path) or []
    dirs = [n for n, d, _ in top if d]
    files = [(n, s) for n, d, s in top if not d]
    sub = {}
    n_dirs = 0
    for d in dirs:
        if n_dirs >= 40:                      # 一个仓顶层目录 >40 说明它本身就该整理，先报数不深挖
            break
        kids = _entries(os.path.join(path, d)) or []
        sub[d] = [n for n, isd, _ in kids if isd]
        n_dirs += 1
    return {"path": path, "exists": True, "dirs": dirs, "files": files, "subdirs": sub,
            "truncated_dirs": len(dirs) > 40, "error": ""}


def _hit(bucket, repo):
    """桶是否命中：顶层目录名精确匹配，或顶层/二级目录名含关键词，或（需求桶）顶层有 submission 之类。"""
    if not repo.get("exists"):
        return False, ""
    low = {d.lower(): d for d in repo["dirs"]}
    for d in bucket.get("dirs") or []:
        if d.lower() in low:
            return True, low[d.lower()]
    for d in repo["dirs"]:
        for kw in bucket.get("kw") or []:
            if kw.lower() in d.lower():
                return True, d
    for parent, kids in (repo.get("subdirs") or {}).items():
        for k in kids:
            for kw in bucket.get("kw") or []:
                if kw.lower() in k.lower():
                    return True, "%s/%s" % (parent, k)
    return False, ""


_TEMPLATE_SUFFIX = (".example", ".sample", ".template", ".dist", ".tpl")
_REAL_SECRET_RE = None


def _real_secret_in(path):
    """内容里有**真值形态**的密钥吗（只看形态，不打印内容）。

    ★ 只有"看得像密钥 + 长度够"才算：`ghp_xxx` / `sk-<20+>` / AKIA… / xoxb-…
      占位符（xxx / your_ / <...> / example / 示例）一律不算。
    """
    global _REAL_SECRET_RE
    if _REAL_SECRET_RE is None:
        import re as _re
        _REAL_SECRET_RE = _re.compile(
            r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9\-]{20,}"
            r"|AKIA[0-9A-Z]{12,}|xox[baprs]-[A-Za-z0-9\-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
    try:
        if os.path.getsize(path) > 2 * 1024 * 1024:
            return False
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return bool(_REAL_SECRET_RE.search(f.read()))
    except OSError:
        return False


def _git_state(repo_path, name):
    """这个文件在 git 眼里的状态：tracked / ignored / untracked / nogit。

    ★ 判据要点（第 65 笔）：**密钥该按「入没入库」判，不按文件名判。**
      原实现只看文件名里有没有 `.env`，于是
        · 从未入库、已被 .gitignore 覆盖的本地 `.env`（正常做法）被算坏项；
        · 被跟踪的**占位模板** `.env.example`（值全是 ghp_xxx）也被算坏项 ——
          项目要冲"规范"就得删掉模板，那是**要求项目干错事**。
      两道口径必须分开：真风险 = 「**入库** 且 含真值形态」；本地件 = 提示，不算坏项。
    """
    import subprocess
    try:
        r = subprocess.run(["git", "-C", repo_path, "ls-files", "--error-unmatch", name],
                           capture_output=True, text=True, timeout=20)
        if r.returncode == 0:
            return "tracked"
        r2 = subprocess.run(["git", "-C", repo_path, "check-ignore", "-q", name],
                            capture_output=True, text=True, timeout=20)
        return "ignored" if r2.returncode == 0 else "untracked"
    except Exception:
        return "nogit"


def _hygiene(repo):
    """卫生四件：散落文档 / 备份临时件 / 疑似密钥 / 大文件。

    疑似密钥分三档（第 65 笔：按名字判会把"正常做法"和"占位模板"都判成坏项）：
      secrets         **坏项**：入库(tracked) 且（非模板 或 含真值形态）
      secrets_local   提示项：没入库（ignored/untracked）—— 这是**推荐做法**，不是缺陷
      secrets_tmpl    提示项：模板/样例件（.example 等），内容无真值形态
    """
    if not repo.get("exists"):
        return {"stray_docs": [], "junk": [], "secrets": [], "secrets_local": [],
                "secrets_tmpl": [], "big": []}
    stray = [n for n, s in repo["files"]
             if n.lower().endswith(".md") and n not in _STRAY_OK]
    junk, secrets, big, local, tmpl = [], [], [], [], []
    for n, s in repo["files"]:
        ln = n.lower()
        if ln.endswith((".bak", ".tmp", ".old", ".orig", ".swp")) or ".bak-" in ln or ln.startswith("~"):
            junk.append(n)
        if any(p in ln for p in _SECRET_PAT):
            state = _git_state(repo["path"], n)
            is_tmpl = ln.endswith(_TEMPLATE_SUFFIX)
            has_real = _real_secret_in(os.path.join(repo["path"], n))
            if state == "tracked":
                if has_real:
                    secrets.append("%s（已入库·含真值形态）" % n)
                elif is_tmpl:
                    tmpl.append(n)
                else:
                    # 入库、非模板名、也没扫到真值形态 —— 仍是坏项（可能是二进制/编码过的），
                    # 不许因为"没扫到"就当安全：空输出只能证明没查到。
                    secrets.append("%s（已入库·未扫到真值形态，需人工确认）" % n)
            else:
                local.append(n if state in ("ignored", "untracked") else n)
        if s >= 50 * 1024 * 1024:
            big.append("%s（%.0f MB）" % (n, s / 1048576.0))
    return {"stray_docs": stray, "junk": junk, "secrets": secrets,
            "secrets_local": local, "secrets_tmpl": tmpl, "big": big}


_CACHE = {"ts": 0, "data": None}


def build():
    now = time.time()
    if _CACHE["data"] is not None and now - _CACHE["ts"] < 60:
        return _CACHE["data"]
    try:
        projs = json.load(open(os.path.join(ROOT, "reviews-site/data/projects.json"),
                               encoding="utf-8")).get("projects") or []
    except Exception:
        projs = []
    out = []
    for p in projs:
        pid = p.get("id")
        repos = []
        for label, path in ROOTS.get(pid, []):
            r = _scan_repo(path)
            hy = _hygiene(r)
            buckets = []
            for b in REQUIRED:
                ok, where = _hit(b, r)
                buckets.append({"key": b["key"], "name": b["name"], "level": b["level"],
                                "ok": ok, "where": where, "advice": "" if ok else b["advice"]})
            root_files = []
            names = {n for n, _ in r.get("files") or []}
            for f in ROOT_FILES:
                hit = next((x for x in f["names"] if x in names), "")
                root_files.append({"key": f["key"], "name": f["name"], "level": f["level"],
                                   "ok": bool(hit), "where": hit,
                                   "advice": "" if hit else f["advice"]})
            must = [x for x in buckets + root_files if x["level"] == "必备"]
            nice = [x for x in buckets + root_files if x["level"] == "建议"]
            mis = len(must) - sum(1 for x in must if x["ok"])
            n_must = len(must)
            n_nice = len(nice)
            if mis == 0 and not (hy["junk"] or hy["secrets"]):
                verdict, tone = "规范", "ok"
            elif mis <= 2:
                verdict, tone = "基本规范（缺 %d 件必备）" % mis, "warn"
            else:
                verdict, tone = "待整理（缺 %d 件必备）" % mis, "bad"
            repos.append({
                "label": label, "path": r["path"], "exists": r["exists"], "error": r["error"],
                "dirs": r["dirs"][:40], "n_dirs": len(r["dirs"]),
                "subdirs": r["subdirs"], "truncated_dirs": r.get("truncated_dirs"),
                "buckets": buckets, "root_files": root_files,
                "must_ok": n_must - mis, "must_total": n_must,
                "nice_ok": sum(1 for x in nice if x["ok"]), "nice_total": n_nice,
                "verdict": verdict, "tone": tone,
                "hygiene": hy,
                "last_mtime": max([os.path.getmtime(os.path.join(r["path"], n)) for n, _ in (r.get("files") or [])[:200]]
                                  or [0]) if r["exists"] else 0,
            })
        out.append({"id": pid, "name": p.get("name") or pid, "owner": p.get("owner") or "",
                    "repos": repos})
    data = {"generated": time.strftime("%Y-%m-%d %H:%M:%S"), "spec": REQUIRED,
            "root_files_spec": ROOT_FILES, "projects": out}
    _CACHE.update(ts=now, data=data)
    return data


if __name__ == "__main__":
    d = build()
    for p in d["projects"]:
        print("=" * 70)
        print(p["id"], p["name"], "|", p["owner"])
        for r in p["repos"]:
            print("  ·", r["label"], r["path"], "→", r["verdict"],
                  "| 必备 %d/%d 建议 %d/%d" % (r["must_ok"], r["must_total"], r["nice_ok"], r["nice_total"]))
            miss = [x["name"] for x in r["buckets"] + r["root_files"] if not x["ok"]]
            if miss:
                print("    缺:", "、".join(miss))
            hy = r["hygiene"]
            for k, label in (("stray_docs", "散落文档"), ("junk", "备份临时"),
                             ("secrets", "疑似密钥·坏项"), ("secrets_local", "本地密钥（未入库·正常）"),
                             ("secrets_tmpl", "密钥模板（占位·不算坏项）"), ("big", "大文件")):
                if hy[k]:
                    print("    %s %d: %s" % (label, len(hy[k]), ", ".join(hy[k][:6])))
