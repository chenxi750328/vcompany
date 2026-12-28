#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：引用一行代码，必须能说出它**在什么条件下执行**。

立法理由（陈方瑟 2026-11-29T05:06，她差点第四次报假缺陷）：
  `git grep -n "E_AC_SHAPE_UNSUPPORTED"` 只给 `:2241` 那行拼串，她第一眼判「洞还在」，
  读上下文才发现那是 **`else` 兜底分支** ⇒
  **「洞」与「修洞的兜底分支」用的是同一段字面**，而 `git grep` 只回答"哪里出现"，
  从不回答"在什么条件下执行"。
一阶 分类：活代码 / 兜底分支 / 死分支 / 注释 四类各自可判
二阶 真实文件（本仓库）：她那 5 处命中**没有一处是活代码** ⇒ 不能用它们证明"还是老样子"
三阶 rc 契约：存在不可引用命中 ⇒ rc=3；只有活代码 ⇒ rc=0；--ctx<5 ⇒ rc=2（贴上下文必须够看到控制流）
变异 分类器恒返回 live ⇒ 一阶与二阶必须变红（否则这批断言只是在测它自己）
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "grep-context.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


FIXTURE = '''def f(_ec):
    _h_err = "E_LIVE_CODE_MARKER"          # 活代码
    if _ec:
        pass
    else:
        _h_err = "E_FALLBACK_MARKER:%s" % _ec   # 兜底分支（与洞同形）
    if False:
        _h_err = "E_DEAD_MARKER"           # 死分支
    return _h_err
# 注释里的 "E_COMMENT_MARKER" 只是字面
'''


def run(args, cwd=ROOT):
    r = subprocess.run([sys.executable, TOOL] + args, cwd=cwd, capture_output=True, text=True, timeout=60)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def hits(pattern, fpath):
    rc, out = run(["--pattern", pattern, "--file", fpath, "--json"])
    try:
        d = json.loads(out.strip().splitlines()[-1])
    except Exception:
        return rc, None
    return rc, d


def main():
    tmpd = tempfile.mkdtemp(prefix="gc-")
    fx = "tools/_grep-context-fixture-tmp.py"
    open(os.path.join(ROOT, fx), "w", encoding="utf-8").write(FIXTURE)
    try:
        print("一阶 四类控制流各自可判")
        for pat, want in (("E_LIVE_CODE_MARKER", "live"), ("E_FALLBACK_MARKER", "fallback"),
                          ("E_DEAD_MARKER", "dead"), ("E_COMMENT_MARKER", "comment")):
            rc, d = hits(pat, fx)
            k = (d or {}).get("hits", [{}])[0].get("kind")
            ck("%s ⇒ kind=%s" % (pat, want), k == want, k)
        rc_l, d_l = hits("E_LIVE_CODE_MARKER", fx)
        ck("只有活代码 ⇒ rc=0", rc_l == 0, rc_l)
        rc_f, d_f = hits("E_FALLBACK_MARKER", fx)
        ck("有兜底分支命中 ⇒ rc=3（不可当证据）", rc_f == 3, rc_f)
        ck("citable 里不含兜底行", (d_f or {}).get("citable") == [], (d_f or {}).get("citable"))
        ck("not_citable 点名行号+种类", list(((d_f or {}).get("not_citable") or {}).values()) == ["fallback"],
           (d_f or {}).get("not_citable"))

        print("\n二阶 真实仓库：她那 5 处命中没有一处能当证据（这一条是本工具的存在理由）")
        rc2, d2 = hits("E_AC_SHAPE_UNSUPPORTED", "tools/task-update.py")
        ck("命中 5 处", len((d2 or {}).get("hits") or []) == 5, len((d2 or {}).get("hits") or []))
        ck("citable 为空（活代码命中 0）", (d2 or {}).get("citable") == [], (d2 or {}).get("citable"))
        ck("不可引用种类 = 注释×3 + 兜底×2",
           sorted(((d2 or {}).get("not_citable") or {}).values()) == ["comment", "comment", "comment", "fallback", "fallback"],
           (d2 or {}).get("not_citable"))
        ck("带 blob8（行号会漂，blob 不漂）", bool((d2 or {}).get("blob8")), (d2 or {}).get("blob8"))

        print("\n二阶b 『已不在』必须带『它何时不在』（陈方瑟 05:06 §一 第三条）")
        rc_g, dg = hits('_h_new = _h_old = ""', "tools/task-update.py")
        ck("当前 blob 里命中 0（这正是她 04:47 的读数，当时是对的）", (dg or {}).get("hits") == [],
           len((dg or {}).get("hits") or []))
        _gh = (dg or {}).get("gone_history") or []
        ck("必须给出 git log -S 的提交（空清单 = 『早就不在』与『刚被改掉』同形）", bool(_gh), _gh[:1])
        ck("最近的那次是 de55965e 且带该提交的 blob8（她要的三件：字符串+提交+blob）",
           _gh and _gh[0].get("commit") == "de55965e" and bool(_gh[0].get("blob8")), _gh[:1])
        rc_n, dn = hits("这个字符串从未在仓库里出现过_XYZ", "tools/task-update.py")
        ck("从未出现过 ⇒ 命中 0 且 gone_history 为空（『没有历史』与『没查』必须分开）",
           (dn or {}).get("hits") == [] and (dn or {}).get("gone_history") == [], (dn or {}).get("gone_history"))

        print("\n三阶 rc 契约")
        rc3, out3 = run(["--pattern", "E_LIVE_CODE_MARKER", "--file", fx, "--ctx", "3"])
        ck("--ctx<5 ⇒ rc=2（贴上下文必须够看到控制流）", rc3 == 2, rc3)
        rc4, out4 = run(["--pattern", "x", "--file", "tools/__nope__.py"])
        ck("文件不存在 ⇒ rc=2", rc4 == 2, rc4)

        print("\n变异 分类器恒返回 live ⇒ 一阶与二阶必须变红")
        src = open(TOOL, encoding="utf-8").read()
        mut = src.replace('    cur = lines[idx]\n    if cur.lstrip().startswith("#"):\n        return "comment", None',
                          '    return "live", None  # MUTANT\n    cur = lines[idx]\n    if cur.lstrip().startswith("#"):\n        return "comment", None', 1)
        ck("变异落在被断言的那条路上", mut != src, "替换未生效 ⇒ 本题无效")
        mp = os.path.join(ROOT, "tools", "_mut-grep-context-tmp.py")
        try:
            open(mp, "w", encoding="utf-8").write(mut)
            r = subprocess.run([sys.executable, mp, "--pattern", "E_FALLBACK_MARKER", "--file", fx, "--json"],
                               cwd=ROOT, capture_output=True, text=True, timeout=60)
            try:
                dm = json.loads((r.stdout or "").strip().splitlines()[-1])
            except Exception:
                dm = {}
            ck("变异体把兜底判成 live（⇒ 一阶的 fallback 断言必红）",
               (dm.get("hits") or [{}])[0].get("kind") == "live", (dm.get("hits") or [{}])[0].get("kind"))
            ck("变异体 rc=0（把不可引用当可引用 ⇒ 二阶 rc=3 的断言必红）", r.returncode == 0, r.returncode)
        finally:
            if os.path.exists(mp):
                os.unlink(mp)
    finally:
        if os.path.exists(os.path.join(ROOT, fx)):
            os.unlink(os.path.join(ROOT, fx))
        os.rmdir(tmpd)
    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
