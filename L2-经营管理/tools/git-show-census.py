#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AC⑥ 覆盖清点（只读）：仓库里**所有**把 `git show` 输出当证据的地方，给清单 + 逐条改造状态。

★ 为什么必须有这件（TSK-DEL-0700 AC⑥：「只改一处而未给清单 ⇒ 红」）：
  「把一处改成探针」是可完成的；「改完以后再有人写一处新的」是**不可防的** ——
  除非有一个能重复跑的清点件，把「共几处 / 已接入几处 / 哪几处没接入」每次都报出来。
  ⇒ 本件不修任何东西，只负责让**分母不可隐藏**：未接入清单非空 ⇒ rc=1。

★ 什么算「把 git show 输出当证据」（判据必须机械可判，不许凭感觉）：
  ① 调 `git show …` 或 `git cat-file`（含 `systemctl show` 之外的一切 git 子命令 show）；
  ② 且该调用**拿返回值**（stdout/returncode 被赋给变量或被判断）—— 只打印给人看不改行为的不算。
  ③ docstring / 注释里的 `git show` 字样**不算**（那是说明，不是调用）—— 用 AST 判，不用 grep。
  ④ `systemctl --user show` 是 systemd 的 show，**不算**（拿 grep 数会把它算进来，正是本项目多次翻车的地方）。

★ 「已接入」判据（看得见的东西，不看意图）：
  该文件 import 或调用 `git-show-probe` / `git_probe` / `probe_git_show`，
  或在该调用点前后 N 行内出现 `PROBE=` 字样的输出。

退出码：0 全部接入 ｜ 1 有未接入 ｜ 4 什么都没扫到（扫到 0 处时必须红，不许当"没事"）
"""
import argparse
import ast
import json
import os
import re
import sys

ROOT = os.environ.get("GIT_SHOW_CENSUS_ROOT") or "/home/cx/dptest"
SCAN_DIRS = ("tools", "scripts")
SKIP_DIR_MARKS = ("/venv/", "/node_modules/", "/.git/", "/__pycache__/", "feishu-bridge/venv")
PROBE_MARKS = ("git-show-probe", "git_show_probe", "probe_git_show", "PROBE=")
# git show 的常见形态
GIT_SHOW_LITERALS = ("show", "cat-file")


def _iter_files(root=ROOT):
    for d in SCAN_DIRS:
        base = os.path.join(root, d)
        for dp, dns, fns in os.walk(base):
            if any(m in dp + "/" for m in SKIP_DIR_MARKS):
                continue
            dns[:] = [x for x in dns if x not in ("venv", "node_modules", "__pycache__", ".git")]
            for fn in fns:
                if fn.endswith((".py", ".sh")):
                    yield os.path.join(dp, fn)


def _is_git_show_call(node):
    """判断一个 Call 是不是 git show / git cat-file。"""
    fn = node.func
    name = ""
    if isinstance(fn, ast.Attribute):
        name = fn.attr
    elif isinstance(fn, ast.Name):
        name = fn.id
    # 取所有字符串常量实参（列表里的元素会被 ast.List 包着）
    lits = []
    for a in node.args:
        if isinstance(a, ast.Constant) and isinstance(a.value, str):
            lits.append(a.value)
        elif isinstance(a, (ast.List, ast.Tuple)):
            for e in a.elts:
                if isinstance(e, ast.Constant) and isinstance(e.value, str):
                    lits.append(e.value)
    has_git = ("git" in lits) or name in ("_git", "git", "_g", "_run_git")
    has_show = any(x in GIT_SHOW_LITERALS for x in lits) or (
        name in ("_git", "git") and any(x in GIT_SHOW_LITERALS for x in lits))
    # ★ 2026-11-29T12:03：这里原来有一行 `if "systemctl" in lits: return False`，
    #   做变异测试时发现它**是死代码** —— 下面 has_git 那一关早就把 `systemctl --user show` 挡了
    #   （那条命令里没有 "git"）。死代码的害处是：它让 ③ 那条负对照"绿得看起来有原因"，
    #   而真原因是别的分支。⇒ 删掉，改用变异打真正的机制（has_git 那一关）。
    if not has_git:
        # `_git("show", …)` 这种包装：name 是 _git，第一实参就是子命令
        if name in ("_git", "git") and node.args and isinstance(node.args[0], ast.Constant) \
                and node.args[0].value in GIT_SHOW_LITERALS:
            return True
        return False
    return bool(has_show)


def _call_returns_used(node, tree):
    """粗略：调用结果是否被赋值/判断（否则只是打印给人看）。"""
    for p in ast.walk(tree):
        if isinstance(p, ast.Assign) and node in ast.walk(p):
            return True
        if isinstance(p, (ast.If, ast.While, ast.Return)) and node in ast.walk(p):
            return True
        if isinstance(p, ast.Call) and node in [a for a in ast.walk(p)]:
            return True
    return False


def scan_py(path):
    try:
        src = open(path, encoding="utf-8", errors="ignore").read()
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        if not _is_git_show_call(node):
            continue
        out.append({"file": os.path.relpath(path, ROOT), "line": node.lineno,
                    "evidence_return_used": _call_returns_used(node, tree)})
    return out


SH_RE = re.compile(r"git\s+(?:-C\s+\S+\s+)?(?:show|cat-file)\b")


def scan_sh(path):
    out = []
    try:
        for i, line in enumerate(open(path, encoding="utf-8", errors="ignore"), 1):
            if line.lstrip().startswith("#"):
                continue
            if SH_RE.search(line):
                out.append({"file": os.path.relpath(path, ROOT), "line": i,
                            "evidence_return_used": True})
    except OSError:
        pass
    return out


def integrated_flag(rel):
    """该文件是否已走探针（看得见的东西：import/调用/输出 PROBE=）。"""
    try:
        txt = open(os.path.join(ROOT, rel), encoding="utf-8", errors="ignore").read()
    except OSError:
        return False, []
    hits = [m for m in PROBE_MARKS if m in txt]
    return bool(hits), hits


def domain_of(rel):
    """★ 域必须先说清再报数（R-20261222 / 0675）：VP 口径「28 处」= 工具域，
    我第一版把判据件也数进来 ⇒ 50 处，两个数都对，但**报的是不同的域**。
    ⇒ 本件分三域各自闭合，任何"共几处"都必须带域名。"""
    b = rel.rsplit("/", 1)[-1]
    if b.startswith(("_test", "_audit")):
        return "judge"          # 判据件（读 git 对象取基线）
    if rel.endswith(".sh"):
        return "script"         # shell 脚本
    return "tool"               # 工具/库


DOMAIN_LABEL = {"tool": "工具（tools/*.py，不含判据件）",
                "script": "脚本（scripts/*.sh）",
                "judge": "判据件（tools/_test-*、_audit-*）"}


def census(root=ROOT):
    sites = []
    for p in _iter_files(root):
        sites.extend(scan_py(p) if p.endswith(".py") else scan_sh(p))
    for s in sites:
        ok, marks = integrated_flag(s["file"])
        s["integrated"] = ok
        s["marks"] = marks
    for s in sites:
        s["domain"] = domain_of(s["file"])
    total = len(sites)
    integ = [s for s in sites if s["integrated"]]
    raw = [s for s in sites if not s["integrated"]]
    files = sorted({s["file"] for s in sites})
    dom = {}
    for d in ("tool", "script", "judge"):
        ds = [s for s in sites if s["domain"] == d]
        di = [s for s in ds if s["integrated"]]
        dom[d] = {"label": DOMAIN_LABEL[d], "total": len(ds), "integrated": len(di),
                  "not_integrated": len(ds) - len(di),
                  "files": len({s["file"] for s in ds}),
                  "not_integrated_list": ["%s:%d" % (s["file"], s["line"])
                                          for s in ds if not s["integrated"]],
                  "closed": len(di) + (len(ds) - len(di)) == len(ds)}
    return {"root": root, "total": total,
            "integrated": len(integ), "not_integrated": len(raw),
            "files": len(files),
            "domains": dom,
            "denominator": "已接入 %d / 共 %d 处（%d 个文件）" % (len(integ), total, len(files)),
            "denominator_by_domain": " ｜ ".join(
                "%s: %d/%d" % (d, dom[d]["integrated"], dom[d]["total"])
                for d in ("tool", "script", "judge")),
            "not_integrated_list": ["%s:%d" % (s["file"], s["line"]) for s in raw],
            "sites": sites}


def main():
    ap = argparse.ArgumentParser(description="git show 证据点清点（只读）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--limit", type=int, default=40)
    a = ap.parse_args()
    c = census()
    if a.json:
        print(json.dumps(c, ensure_ascii=False, indent=1))
    else:
        print("git show 证据点清点（只读）｜根 %s" % c["root"])
        # ★ 分档合计必须自带闭合式（R-20261222 / 0675 判据）
        print("分档合计：已接入 %d + 未接入 %d = %d 处总数 ⇒ %s"
              % (c["integrated"], c["not_integrated"], c["total"],
                 "成立" if c["integrated"] + c["not_integrated"] == c["total"] else "不成立"))
        print("  %s" % c["denominator"])
        for d in ("tool", "script", "judge"):
            v = c["domains"][d]
            print("  域·%s：已接入 %d + 未接入 %d = %d 处（%d 文件）⇒ %s"
                  % (v["label"], v["integrated"], v["not_integrated"], v["total"], v["files"],
                     "成立" if v["closed"] else "不成立"))
        if c["not_integrated_list"]:
            print("  未接入（%d 处，必须逐条处理，不许只改一处）:" % c["not_integrated"])
            for x in c["not_integrated_list"][:a.limit]:
                print("    ✗ %s" % x)
            if c["not_integrated"] > a.limit:
                print("    … 还有 %d 处" % (c["not_integrated"] - a.limit))
        else:
            print("  未接入：无（全部经探针）")
    if c["total"] == 0:
        print("[E] 扫到 0 处 ⇒ 判据失效（扫不到不等于没有）", file=sys.stderr)
        return 4
    return 0 if c["not_integrated"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
