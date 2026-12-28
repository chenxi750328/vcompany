#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""证据探针：把 `git show` 的**空输出**拆成"对象丢了"与"内容没变"两种。

★ 起因（TSK-DEL-0700 / VP 2026-11-29T00:18）：
  `git show 22bea355` 对**不存在的对象**输出为空（或报错），调用方无法从输出区分
  「对象丢了」与「内容没变」⇒ **空输出被读成『没改』**。
  今晚我自己就踩了：`git log --diff-filter=R` 撞上读不到的旧对象（rc=128）时，
  我第一版写成 `if rc != 0: return []` ⇒ 静默变成"0 组重命名"，看起来像"这仓没有重命名"。

判据（本件自己遵守）：
  - **每一份引用 git 对象的内容，前面必须有一行 `PROBE=alive|missing`**；
  - 缺 `PROBE` 行 ⇒ 调用方必须判「未举证」（rc≠0），**不得默认放行**；
  - `PROBE=missing` ⇒ 判「**无法举证**」，不是"通过"、不是"无差异"。

退出码：0 alive（内容可用）｜3 PROBE=missing（结论级：无法举证）｜4 什么都没看（未给对象）
"""
import argparse
import json
import re
import os
import subprocess
import sys

ROOT = os.environ.get("GIT_PROBE_ROOT") or "/home/cx/dptest"


def probe(obj, root=ROOT):
    r = subprocess.run(["git", "-C", root, "cat-file", "-e", obj], capture_output=True)
    return "alive" if r.returncode == 0 else "missing"


def show(obj, root=ROOT):
    r = subprocess.run(["git", "-C", root, "show", obj], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


# ── ② 缺 PROBE 行必须拒（"缺省 = 合法"的防线）───────────────────────────────
PROBE_RE = re.compile(r"^PROBE=(alive|missing)\s*$", re.M)


def check_output(text):
    """一份当作证据的输出：**没有 PROBE 行就等于没有证据**，不得默认放行。"""
    m = PROBE_RE.search(text or "")
    if not m:
        return {"ok": False, "code": "E_NO_PROBE",
                "msg": "该输出没有 PROBE=alive|missing 行 ⇒ 判『未举证』（不得默认放行）"}
    return {"ok": True, "probe": m.group(1)}


# ── ③ 全库清点：哪些地方把 `git show` 输出当证据，逐条改造状态 ────────────────
def census(root=ROOT):
    """AC⑥：只改一处而未给清单 ⇒ 红。探针门必须一次覆盖全库。"""
    import glob as _g
    rows = []
    for pth in sorted(_g.glob(os.path.join(root, "tools", "*.py"))):
        try:
            lines = open(pth, encoding="utf-8", errors="ignore").read().splitlines()
        except OSError:
            continue
        for i, line in enumerate(lines, 1):
            if "git show" not in line:
                continue
            if line.lstrip().startswith("#"):
                continue
            wrapped = ("git-show-probe" in line) or ("probe(" in line)
            rows.append({"file": os.path.relpath(pth, root), "line": i,
                         "status": "wrapped" if wrapped else "unwrapped",
                         "text": line.strip()[:120]})
    return rows


def main():
    ap = argparse.ArgumentParser(description="证据探针：git 对象存在性 + 内容（PROBE 行必现）")
    ap.add_argument("--rev", default="", help="要读的 git 对象（commit/tree/blob 均可）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check-output", default="", help="检查一份输出有没有 PROBE 行（无则 rc=5）")
    ap.add_argument("--census", action="store_true", help="清点全库把 git show 当证据的地方")
    ap.add_argument("--no-content", action="store_true", help="只打印 PROBE 行，不打印内容")
    a = ap.parse_args()
    if a.census:
        rows = census()
        unwrapped = [r for r in rows if r["status"] == "unwrapped"]
        if a.json:
            print(json.dumps({"checked": len(rows), "unwrapped": len(unwrapped), "items": rows},
                             ensure_ascii=False, indent=1))
        else:
            print("git show 证据清点（只读）｜命中 **%d** 处（已包探针 %d / 未包 %d）"
                  % (len(rows), len(rows) - len(unwrapped), len(unwrapped)))
            for r in rows:
                print("  %s %s:%d  %s" % ("✅" if r["status"] == "wrapped" else "❌", r["file"], r["line"],
                                          r["text"]))
        return 0 if rows else 4
    if a.check_output:
        try:
            text = open(a.check_output, encoding="utf-8", errors="ignore").read()
        except OSError as e:
            print(json.dumps({"ok": False, "code": "E_READ", "msg": str(e)}, ensure_ascii=False))
            return 4
        res = check_output(text)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 5
    if not a.rev:
        print(json.dumps({"ok": False, "code": "E_NOTHING_CHECKED",
                          "msg": "未给 --rev ⇒ 这一屏不是『全绿』，是『什么都没看』"}, ensure_ascii=False))
        return 4
    p = probe(a.rev)
    rc_show, out, err = (0, "", "") if p == "missing" else show(a.rev)
    if a.json:
        print(json.dumps({"probe": p, "rev": a.rev, "rc_show": rc_show,
                          "bytes": len(out), "stderr": err[-300:]}, ensure_ascii=False))
    else:
        # ★ PROBE 行**先于内容**：读者先看到"这是活着还是丢了"，再看到内容。
        print("PROBE=%s" % p)
        if p == "missing":
            print("⇒ **无法举证**：该对象在库中不存在。这不是『内容没变』，也不是『通过』。")
        elif not a.no_content:
            sys.stdout.write(out)
    if p == "missing":
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
