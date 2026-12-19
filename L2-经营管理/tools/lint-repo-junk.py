#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据产物写进仓库的普查（只读）：把"仓库里长出来的垃圾"变成一个**会变的数**。

★ 起因（陈方锦 2026-11-29T00:19 实测 + 我 04:40 复查）：
  某判据把修前基线写进 `tools/_baseline-task-sign-<pid>.py` ⇒ 堆到 **48,205 个 / 1.04 GB**，
  且 `ls tools/*.py` 直接 `Argument list too long`；任何"扫 N 个 .py"的判据分母被灌满
  （陈方锦的 lint 报"扫了 45564 个"，真工具只有 684 个）。
  我复查时那批已清空，但同一族的**新残留**还在：`tools/tmpi2itjndo/`（tempfile.mkdtemp() 在 cwd=tools 下建的）、
  `tools/reports/evidence/TSK-DEL-0524/`（证据用相对路径写，cwd=tools）。
  ⇒ 结论：**"清掉一次"不是修，能长回来的形状必须被数出来。**

判据（本件自己遵守）：
  - 只报 **未跟踪物**（`git ls-files --others --exclude-standard`）：已跟踪的文件是仓库内容，不是垃圾
  - 三格分开报：件数 / 总字节 / 最老大（否则"没长"与"没扫"同形）
  - 没有未跟踪物 ⇒ rc=0 且**明写「扫了 N 个未跟踪物 = 0」**（hits=0 也要打）

退出码：0 干净 ｜ 1 有未跟踪物 ｜ 4 什么都没看（git 取不到）
"""
import argparse
import json
import os
import subprocess
import sys

ROOT = os.environ.get("REPO_JUNK_ROOT") or "/home/cx/dptest"
DEFAULT_SCOPES = ["tools", "reports", "docs"]


def _others(roots):
    r = subprocess.run(["git", "-C", ROOT, "ls-files", "--others", "--exclude-standard", "--"]
                       + list(roots), capture_output=True, text=True)
    if r.returncode != 0:
        return None
    return [x for x in r.stdout.splitlines() if x.strip()]


def census(roots=None, limit=20):
    roots = roots or DEFAULT_SCOPES
    files = _others(roots)
    if files is None:
        return {"error": "E_GIT", "checked": 0}
    import time
    now = time.time()
    items = []
    total = 0
    oldest = None
    for f in files:
        p = os.path.join(ROOT, f)
        try:
            st = os.stat(p)
        except OSError:
            continue
        total += st.st_size
        age_h = (now - st.st_mtime) / 3600.0
        it = {"file": f, "bytes": st.st_size, "age_hours": round(age_h, 2)}
        items.append(it)
        if oldest is None or age_h > oldest["age_hours"]:
            oldest = it
    items.sort(key=lambda x: -x["bytes"])
    cat = by_category(files)
    return {"scopes": roots, "checked": len(files), "untracked": len(items), "by_category": cat,
            "bytes": total, "mb": round(total / 1048576.0, 2),
            "oldest": oldest, "top": items[:limit], "limit": limit}


# ── 分类：3.78 GB 未跟踪物里，**大部分不是垃圾** ────────────────────────────
# ★ 我第一版差点把它们全报成"垃圾"——那会教人删掉浏览器 profile 与备份。
#   判据：**"未跟踪" ≠ "垃圾"**；只有"判据自己长出来的"才是垃圾，其余必须单列并写理由。
CATEGORIES = [
    ("baseline_probe", lambda f: os.path.basename(f).startswith("_baseline-"),
     "判据修前基线（**真垃圾**：名字含 pid，跑一次长一批）"),
    ("tmpdir_in_repo", lambda f: "/tmp" in os.path.basename(f)[:3] or os.path.basename(f).startswith("tmp"),
     "仓库内的临时目录（mkdtemp 在 cwd=tools 下建的）"),
    ("pycache", lambda f: "__pycache__" in f or f.endswith(".pyc"), "Python 字节码（可删，但别当成判据问题）"),
    ("browser_profile", lambda f: "chrome-profile" in f, "browserctl 浏览器 profile（**运行数据，不是垃圾**）"),
    ("backup_snapshot", lambda f: "backup" in f or "pending-rulings-backup" in f,
     "备份快照（看是谁每次跑都存一份 ⇒ 那是**增长率问题**，不是清理问题）"),
]


def by_category(files, root=ROOT):
    out = {}
    for name, pred, why in CATEGORIES:
        sel = [f for f in files if pred(f)]
        b = 0
        for f in sel:
            try:
                b += os.stat(os.path.join(root, f)).st_size
            except OSError:
                pass
        out[name] = {"files": len(sel), "mb": round(b / 1048576.0, 2), "why": why}
    other = [f for f in files if not any(pred(f) for _, pred, _ in CATEGORIES)]
    b = 0
    for f in other:
        try:
            b += os.stat(os.path.join(root, f)).st_size
        except OSError:
            pass
    out["other"] = {"files": len(other), "mb": round(b / 1048576.0, 2),
                    "why": "未归类（**必须先看再动手**：未跟踪不等于垃圾）"}
    return out


def main():
    ap = argparse.ArgumentParser(description="判据产物写进仓库的普查（只读）")
    ap.add_argument("--scopes", default=",".join(DEFAULT_SCOPES))
    ap.add_argument("--limit", type=int, default=20,
                    help="人读模式最多列多少条（默认 20；输出会写明谁定的）")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    scopes = [x.strip() for x in a.scopes.split(",") if x.strip()]
    out = census(scopes, a.limit)
    if out.get("error"):
        print(json.dumps(out, ensure_ascii=False))
        return 4
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("仓库垃圾普查（只读）｜扫面 %s｜未跟踪 **%d** 个｜共 **%.2f MB**"
              % (",".join(scopes), out["untracked"], out["mb"]))
        if out["oldest"]:
            print("  最老一个：%s（%.1f 小时前）" % (out["oldest"]["file"], out["oldest"]["age_hours"]))
        print("  listed %d/%d（--limit 决定；当前 %d）"
              % (min(len(out["top"]), a.limit), out["untracked"], a.limit))
        for nm, c in (out.get("by_category") or {}).items():
            print("  %-16s %6d 个 %9.2f MB  —— %s" % (nm, c["files"], c["mb"], c["why"]))
        for it in out["top"]:
            print("  ⚠️ %s  %.1f KB  %.1fh" % (it["file"], it["bytes"] / 1024.0, it["age_hours"]))
        if out["untracked"] == 0:
            print("  ✅ 未跟踪物 0 个 —— 这是「扫了 %d 个未跟踪物 = 0」，不是「没扫」" % out["checked"])
    return 0 if out["untracked"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
