#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-doc-count-stale.py —— 散文里的「N 行」对账件必须能红、能区分历史与过期。
# FIXTURE-HISTORICAL: 契约加规范块后 202→213 行，全仓「202 行」引用无人重扫 @2026-11-30T05:05 — 判据打印「rc=22 未测到」而实际存在 5 条引用
"""
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "doc-count-stale.py")
ok = bad = 0


def chk(name, cond, detail=""):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


def tree(doc_lines, refs):
    """refs: [(子路径, 文本)]；返回 (root, doc 绝对路径)"""
    root = tempfile.mkdtemp(prefix="dcount-")
    doc = os.path.join(root, "docs", "target_doc.md")
    os.makedirs(os.path.dirname(doc), exist_ok=True)
    with open(doc, "w", encoding="utf-8") as f:
        f.write("".join("line %d\n" % i for i in range(doc_lines)))
    for rel, txt in refs:
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(txt + "\n")
    return root, doc


def run(root, doc, *extra):
    p = subprocess.run([sys.executable, TOOL, "--doc", doc, "--root", root, *extra],
                       capture_output=True, text=True, timeout=120)
    return p.returncode, p.stdout + p.stderr


# ① 活文档写错行数 ⇒ rc=3
root, doc = tree(50, [("docs/a.md", "见 `target_doc.md`（40 行）")])
rc, out = run(root, doc)
chk("① 活文档里旧行数 ⇒ rc=3", rc == 3 and "40" in out, "rc=%s" % rc)

# ② 活文档写对 ⇒ rc=0
root2, doc2 = tree(50, [("docs/a.md", "见 `target_doc.md`（50 行）")])
rc2, out2 = run(root2, doc2)
chk("② 行数一致 ⇒ rc=0", rc2 == 0, "rc=%s" % rc2)

# ③ 台账/记忆里的旧数 ⇒ 不算过期（历史读数），rc=0 且打印计数
root3, doc3 = tree(50, [("data/x/memory/recent.md", "见 `target_doc.md`（40 行）")])
rc3, out3 = run(root3, doc3)
chk("③ 记忆流里的旧数 ⇒ 历史读数不算过期（rc=0）",
    rc3 == 0 and "历史读数 1" in out3, "rc=%s" % rc3)

# ④ 全仓无引用 ⇒ rc=22（空跑不许绿）
root4, doc4 = tree(50, [("docs/b.md", "与本件无关")])
rc4, out4 = run(root4, doc4)
chk("④ 无任何引用 ⇒ rc=22 未测到（不是绿）", rc4 == 22, "rc=%s" % rc4)

# ⑤ 一件三价：同一行里既写了别的数字（"16 行"）又提了件名 ⇒ 不许被判过期（邻近窗）
root5, doc5 = tree(50, [("docs/c.md", "`target_doc.md` 有 50 行；另 16 行是别的表，差 3 行")])
rc5, out5 = run(root5, doc5)
chk("⑤ 同行无关数字不得被当成行数声称（邻近窗生效）",
    rc5 == 0 and "16" not in out5.split("rc=")[0], "rc=%s" % rc5)

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(0 if bad == 0 else 1)
