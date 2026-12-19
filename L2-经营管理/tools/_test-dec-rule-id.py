#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DEC-RULE 三步取法（VP 2026-11-30 三次裁定）的自证。

① 有成对反引号 ⇒ 取引号内
② 否则取到第一个不属于 [A-Za-z0-9._-] 的字符
③ **被跳过的字符必须原文照录 ignored_suffix 并打印**（`WO-FIX（已废弃）` 要靠这条当场露出来）
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    spec = importlib.util.spec_from_file_location("wa_dec", os.path.join(ROOT, "tools/workflow-api.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    m = load()
    # 直接测解析器暴露出来的取法：用一张最小表走 load_templates
    import tempfile
    rows = [
        "| 模板 | 阶段链（谁） | 阶段 → state |",
        "| --- | --- | --- |",
        "| **`AAA-ONE`** | **A** → **B** → **C** | x |",          # 常规范式
        "| `DEC-RULE`（新增，DEC 唯一模板） | **A** → **B** → **C** | x |",  # ①反引号 + ③留痕
        "| BBB-TWO（已废弃） | **A** → **B** → **C** | x |",       # ②无反引号截断 + ③留痕
        # ★ 夹具必须满足解析器自身的既有约束（≥5 个模板才写出产物），
        #   否则 load_templates 返回 None，看起来像"三步取法没生效"——
        #   **夹具不满足被测件的先决条件时，失败长得跟缺陷一模一样**（今天第 N 次）。
        "| **`CCC-THREE`** | **A** → **B** → **C** | x |",
        "| **`DDD-FOUR`** | **A** → **B** → **C** | x |",
        "| **`EEE-FIVE`** | **A** → **B** → **C** | x |",
    ]
    td = tempfile.mkdtemp()
    p = os.path.join(td, "doc.md")
    open(p, "w", encoding="utf-8").write("\n".join(rows) + "\n")
    m.DOC_TEMPLATES = p
    m.IGNORED_SUFFIX.clear()
    m._TPL_DECL_ERR = ""
    tpl, err = m.load_templates()
    tpl = tpl or {}
    got = sorted(tpl)
    suf = {x["id"]: x["ignored_suffix"] for x in m.IGNORED_SUFFIX if x["ignored_suffix"]}
    fails = []
    print("解析到：%s" % got)
    print("留痕：%s" % suf)
    _want = ["AAA-ONE", "BBB-TWO", "CCC-THREE", "DDD-FOUR", "DEC-RULE", "EEE-FIVE"]
    if got != _want:
        fails.append("三个 id 都必须取出来（`DEC-RULE` 原先被静默丢弃）")
    if suf.get("DEC-RULE") != "（新增，DEC 唯一模板）":
        fails.append("①反引号内的 id 取对、且 ③后缀原文照录")
    if suf.get("BBB-TWO") != "（已废弃）":
        fails.append("②无反引号时按字符集截断、③把『（已废弃）』原文照录（这是它唯一能露出来的地方）")
    if "AAA-ONE" in suf:
        fails.append("剥了粗体标记后不该有留痕（否则留痕全是噪声）")
    for f in fails:
        print("  ✗ %s" % f)
    print("三格：域=DEC-RULE 三步自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
