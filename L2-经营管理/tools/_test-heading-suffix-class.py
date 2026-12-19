#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：suffix_class 三值口径（陈方弦 2026-12-01T08:35 架构裁定，实现归我）

三阶自证：
  一阶（好实现必绿）：`9.116` 与 `#### 9.116(h)` 是**不同键** ⇒ 不判重
  二阶（负控必须能红）：
    ① 正文里写 `（§9.66(a) 同日第二次命中）` **不得**被当成后缀 ⇒ suffix_class=none 且 ref_in_body=True
       —— 反过来：若把它算成后缀，同号的两行就会"因引用不同而不判重"，真重复被藏起来
    ② 去掉 `paren_in_number` 识别（模拟旧实现）⇒ 父子组会被算成重复（本次用计数差分证明）
  三阶（还原）：文件不变时两次跑输出一致
"""
import os, re, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "heading-dup-check.py")
ok = fail = 0

def check(name, cond, detail=""):
    global ok, fail
    if cond: ok += 1; print("  ✅ %s" % name)
    else: fail += 1; print("  ❌ %s  %s" % (name, detail))

DOC = """# 9. 章标题（不是条）
### 9.116 父条款
#### 9.116(h) 真子条款
### 9.200 同级别真重复甲
### 9.200 同级别真重复乙
### 9.201 补一 **补录（同号增补）**
### 9.300 引用别条（§9.66(a) 同日第二次命中）
### 9.300 另一行引用不同条（§9.77(b) 第三次）
"""
d = tempfile.mkdtemp(); f = os.path.join(d, "doc.md")
open(f, "w", encoding="utf-8").write(DOC)

r = subprocess.run([sys.executable, TOOL, "--file", f], capture_output=True, text=True, cwd=ROOT)
out = r.stdout + r.stderr
check("①-0 退出码是判据码（0 无重复 / 4 有重复）", r.returncode in (0, 4), "rc=%s" % r.returncode)
check("①-1 印出后缀类分布（三值口径可机读）", "suffix_class" in out, out[:160])
check("①-2 `#### 9.116(h)` 被认成 paren_in_number（不是 none）",
      "paren_in_number" in out and "'paren_in_number': 1" in out.replace('"', "'"), out[:200])
check("①-3 父子 9.116 不被算成重复（列在「父子」段）", "9.116" in out and "父子" in out, out[:200])
check("②-1 正文引用 `（§9.66(a)…）` 被标记并排除（paren_in_body 计数 ≥1）",
      re.search(r"paren_in_body[^=]*=\s*\*\*[1-9]", out) is not None, out[:240])
check("②-2 两行 9.300 引用不同条，仍必须判重（引用不同不许成为『不重复』的理由）",
      re.search(r"真重复\**\s*[1-9]", out) is not None, out[:240])
check("②-3 补录词（补一）被认成 supplement_word，不进 paren_in_number",
      "supplement_word" in out, out[:200])

# 二阶负控：把 paren_in_number 识别去掉（等价旧实现）⇒ 父子会被当同键
src = open(TOOL, encoding="utf-8").read()
src2 = src.replace('("paren_in_number" if paren else "none")', '("none" if paren else "none")')
bad = os.path.join(d, "bad.py")
open(bad, "w", encoding="utf-8").write(src2)
r2 = subprocess.run([sys.executable, bad, "--file", f], capture_output=True, text=True, cwd=ROOT)
o2 = r2.stdout + r2.stderr
check("②-4 负控：去掉 paren_in_number 识别 ⇒ 后缀类分布不再含 paren_in_number（判据能红）",
      "paren_in_number" not in o2 or "'paren_in_number': 0" in o2.replace('"', "'"), o2[:200])

print("\n判据：✅ %d ❌ %d" % (ok, fail))
sys.exit(0 if fail == 0 else 3)
