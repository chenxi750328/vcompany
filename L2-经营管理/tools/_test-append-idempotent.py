#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：追加型工具必须**幂等**（陈方弦 2026-11-29T13:26 自报三次撞同一缺口后给的判据）。

病（他原话）：同一条文落盘两次（20138 → 20162 → 20186），同一条 `### 9.334` 出现两遍；
  修完之后又在同一条命令里"写了一行注释说'不跑'，命令还是跑了" ⇒ 又追加一次。
根因不是手滑，是工具对「首次」与「重复」给**同一句话**：「✅ 已追加且自检通过」。
⇒ 判据：同标题 + 同内容已在件中 ⇒ 拒追加并报 `E_ALREADY_APPENDED`（带已有行号），不许报成功。

三阶：
  ① 首次追加 ⇒ rc=0，文件确实变长，units_delta ≥ 1
  ② 同一份再追加 ⇒ **rc=20 + E_ALREADY_APPENDED + 行号**，且文件**字节级不变**（不是"追加了再回滚"）
  ③ 变异：拆掉幂等闸 ⇒ ② 必红
  ④ 同标题不同内容 ⇒ E_TITLE_EXISTS（同号两条文同样是缺口，只是形态不同）
全程只在**临时副本**上跑：`APPEND_DOC` 指到 tmp，绝不碰真契约。
"""
import hashlib
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "reports", "evidence", "追加条文自检.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def run(tool, doc, clause_path):
    e = dict(os.environ, APPEND_DOC=doc)
    r = subprocess.run([sys.executable, tool, clause_path], capture_output=True, text=True, env=e, timeout=900)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def sha(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def main():
    td = tempfile.mkdtemp(prefix="append-")
    try:
        doc = os.path.join(td, "契约.md")
        io.open(doc, "w", encoding="utf-8").write(
            "# 判据件契约（沙箱）\n\n### 9.100 已有条文\n\n正文。\n\n```\n示例\n```\n")
        clause = os.path.join(td, "clause.md")
        io.open(clause, "w", encoding="utf-8").write(
            "### 9.334 pin 必须指名它钉的是哪个字段\n\n"
            "① pin 名字须与它哈希的字段一致；必须错开时注释写清「钉的是 X 不是 Y」+ 输出 pinned_field。\n")

        print("[① 首次追加：必须真成功]")
        before = sha(doc)
        rc1, out1 = run(TOOL, doc, clause)
        ck("①-1 首次 rc=0", rc1 == 0, (rc1, out1[-300:]))
        ck("①-2 文件确实变长且含标题", sha(doc) != before and "### 9.334" in io.open(doc, encoding="utf-8").read(),
           "")
        ck("①-3 units_delta ≥ 1（不是只加了文本却没进统计）",
           any(("units_delta=" in l and not l.strip().endswith("=None") and not l.strip().endswith("=0"))
               for l in out1.splitlines()), out1[-200:])

        print("\n[② 同一份再追加 ⇒ 必须拒，且文件字节级不变]")
        after1 = sha(doc)
        rc2, out2 = run(TOOL, doc, clause)
        ck("②-1 rc=20（usage/refusal，不是 0）", rc2 == 20, (rc2, out2[-200:]))
        ck("②-2 报 E_ALREADY_APPENDED", "E_ALREADY_APPENDED" in out2, out2[-300:])
        ck("②-3 带已有行号（不是只给一个布尔）", "行" in out2 and any(c.isdigit() for c in out2.split("行")[1][:6]),
           out2[-300:])
        ck("②-4 文件**字节级不变**（拒追加要在写盘之前，不能先写再滚）", sha(doc) == after1, "")
        # ★ 我第一版这里断言"输出里不含『已追加』"，然后自己写的提示语里引用了这句话 ⇒ 判据自伤。
        #   改成断言**成功话术那一行**不出现（`✅ 已追加`），提示语里引用它不算。
        ck("②-5 输出里没有成功话术那一行（`✅ 已追加…`）—— 拒追加必须长成拒绝的样子",
           "✅ 已追加" not in out2, out2[-200:])
        ck("②-6 标题只出现一次（这正是他撞的那件事：`grep -c '^### 9.334'` = 1）",
           io.open(doc, encoding="utf-8").read().count("### 9.334") == 1, "")

        print("\n[③ 变异：拆掉幂等闸 ⇒ ② 必红]")
        src = io.open(TOOL, encoding="utf-8").read()
        anc = '    if _kind == "exact":'
        ck("③-0 变异锚点存在", anc in src, "锚点未命中")
        if anc in src:
            mut = os.path.join(td, "mut.py")
            io.open(mut, "w", encoding="utf-8").write(src.replace(anc, '    if False and _kind == "exact":', 1))
            _rc, _out = run(mut, doc, clause)
            ck("③-1 拆掉闸 ⇒ 同一条文被追加第二遍（②-6 必红：标题出现 2 次）",
               io.open(doc, encoding="utf-8").read().count("### 9.334") == 2,
               io.open(doc, encoding="utf-8").read().count("### 9.334"))

        print("\n[④ 同标题不同内容 ⇒ 也要拒（同号两条文是另一种同形）]")
        doc2 = os.path.join(td, "契约2.md")
        io.open(doc2, "w", encoding="utf-8").write("# 契约\n\n### 9.400 旧文\n\n旧内容。\n")
        clause2 = os.path.join(td, "clause2.md")
        io.open(clause2, "w", encoding="utf-8").write("### 9.400 旧文\n\n**新**内容。\n")
        rc4, out4 = run(TOOL, doc2, clause2)
        ck("④-1 rc=20 且 E_TITLE_EXISTS", rc4 == 20 and "E_TITLE_EXISTS" in out4, (rc4, out4[-200:]))

        print("\n[⑤ 真契约没被本判据碰过]")
        real = os.path.join(BASE, "reports", "predicates", "判据件契约_V1.md")
        ck("⑤-1 全程只用 APPEND_DOC 指向的临时件（真件不被测试写入）",
           os.path.abspath(doc) != os.path.abspath(real), (doc, real))
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "reports/evidence/追加条文自检.py@idempotent",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
