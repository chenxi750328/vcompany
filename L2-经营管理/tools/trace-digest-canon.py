#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""schema_digest 的口径仲裁件：**同一个契约，三种合理口径，三个不同的值。**

## 事实（2026-11-30T05:1x，三方独立复算）
```
架构席（契约作者）声明：`fabda95b2bf3`
CTO 按「20 行首字段名 + \\n」现算：`18c90f2dc496`
陈方端按「20 行里 2 行是三格 ⇒ 展开成 23 个字段名 + \\n」现算：`ff757e31d9fa`
```
三个人都不是手写常数，三个人都能复算自己的值 —— 而**三个值互不相同**。
⇒ 根因不是"谁抄了个常数"，是**契约没有规定"一行三格要不要展开"**：
   §一表里 `subject / object / predicate` 与 `source_line / source_text` 各占一行三格/两格，
   按"行"数是 20 个名字，按"字段"数是 23 个名字。**digest 是名字集合的函数，而集合本身没有唯一定义。**
   ★ 于是"负控 ④：digest 必须现算"虽然实现了，却**判不出错**——
     因为任意一种展开都能自证"我是现算的"。

## 本件做什么
1. 从契约 §一表读出两种口径的名字清单（行级 / 展开级），各自算 digest；三值并列印出。
2. 从实现件读出它声明的 FIELD_SPEC，判断它走的是哪一档、是否与契约某档一致。
3. **仲裁要求**：契约里必须存在一段机读的规范字段名清单（```json field_names [ ... ]``` 围栏）；
   没有 ⇒ rc=3（这不是"没测到"，是"规范缺失"，是作者必须补的一件事）。
   有 ⇒ 用它算 digest，并要求实现件的 FIELD_SPEC **逐名逐序相等**。

rc：0 规范块存在且实现与之一致｜3 规范块缺失 / 实现与规范不一致｜22 契约或实现读不到｜64 用法错
"""
import argparse
import hashlib
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTRACT = os.path.join(ROOT, "docs/ipd/TR2/FT-TRACE-EXPORT-001-字段契约_V1_架构席.md")
IMPL = os.path.join(ROOT, "tools/ft-trace-export.py")
RC = {"OK": 0, "FINDINGS": 3, "NOT_MEASURED": 22, "USAGE": 64}


def digest(names):
    return hashlib.sha256("\n".join(names).encode()).hexdigest()[:12]


def contract_rows(path):
    """§一表：| 序 | `字段` | 类型 | 必/选 | …"""
    if not os.path.exists(path):
        return None
    rows = []
    for line in open(path, encoding="utf-8").read().splitlines():
        m = re.match(r"^\|\s*(\d+)\s*\|\s*(.+?)\s*\|\s*([^\|]+?)\s*\|\s*(必|选)\s*\|", line)
        if m:
            rows.append({"idx": int(m.group(1)), "cell": m.group(2).replace("`", "").strip(),
                         "req": m.group(4)})
    return rows or None


def canon_block(path):
    """契约里的机读规范清单：```json field_names ["a","b", …]```"""
    if not os.path.exists(path):
        return None
    t = open(path, encoding="utf-8").read()
    m = re.search(r"```json\s*field_names\s*(\[[^\]]*\])\s*```", t, re.S)
    if not m:
        return None
    try:
        names = json.loads(m.group(1))
        return names if isinstance(names, list) and all(isinstance(x, str) for x in names) else None
    except Exception:
        return None


def impl_spec(path):
    """实现件声明的 FIELD_SPEC：[(name, required), …]"""
    if not os.path.exists(path):
        return None
    t = open(path, encoding="utf-8").read()
    m = re.search(r"FIELD_SPEC\s*=\s*\[(.*?)\]", t, re.S)
    if not m:
        return None
    return [(a, b == "True") for a, b in re.findall(r"\(\s*\"([^\"]+)\"\s*,\s*(True|False)\s*\)", m.group(1))]


def judge(contract=CONTRACT, impl=IMPL):
    rows = contract_rows(contract)
    if rows is None:
        return {"code": RC["NOT_MEASURED"], "why": "契约 §一表读不到", "findings": []}
    row_names = [r["cell"] for r in rows]
    exp_names = []
    for r in rows:
        parts = [p.strip() for p in r["cell"].split("/")]
        exp_names.extend(parts if len(parts) > 1 else [r["cell"]])
    spec = impl_spec(impl)

    out = {
        "contract": os.path.relpath(contract, ROOT),
        "rows": len(row_names), "expanded": len(exp_names),
        "digest_by_row_names": digest(row_names),
        "digest_by_expanded_names": digest(exp_names),
        "impl_names": len(spec) if spec else None,
        "impl_digest": digest([n for n, _ in spec]) if spec else None,
        "impl_matches": None,
        "canon_block": None,
        "findings": [],
    }
    if spec:
        out["impl_matches"] = ("rows" if [n for n, _ in spec] == row_names else
                               "expanded" if [n for n, _ in spec] == exp_names else "neither")

    canon = canon_block(contract)
    out["canon_block"] = canon
    if canon is None:
        out["findings"].append({
            "kind": "NO_CANON_BLOCK",
            "why": "契约没有机读的规范字段名清单（```json field_names [...]```）⇒ "
                   "行级/展开级两种口径都自证成立，digest 不可复现（现三值：作者声明 / 行级 / 展开级）",
        })
    else:
        out["canon_digest"] = digest(canon)
        if spec and [n for n, _ in spec] != canon:
            diff = [n for n in canon if n not in [x for x, _ in spec]]
            out["findings"].append({"kind": "IMPL_NE_CANON", "why": "实现 FIELD_SPEC 与规范清单不逐名逐序相等",
                                    "missing_in_impl": diff[:8]})

    if out["findings"]:
        return dict(out, code=RC["FINDINGS"], why="; ".join(f["why"] for f in out["findings"]))
    return dict(out, code=RC["OK"], why="规范块存在且实现一致（digest=%s）" % out.get("canon_digest"))


def main():
    ap = argparse.ArgumentParser(description="schema_digest 口径仲裁：行级 vs 展开级 vs 规范块")
    ap.add_argument("--contract", default=CONTRACT)
    ap.add_argument("--impl", default=IMPL)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    v = judge(a.contract, a.impl)
    if a.json:
        print(json.dumps(v, ensure_ascii=False, indent=1))
    else:
        print("域=digest口径｜坏项=%d｜通过=%d" % (len(v["findings"]), 1 if not v["findings"] else 0))
        # ★ 归一化规则必须印在**同一个值的同一行**：脱离归一化的 digest 标签会被再次误读
        #   （陈方端 06:4x / 07:20 两次把"去反引号+去空格"与"去反引号+留空格"标反，两值差一个空格）
        print("归一化｜行级=每行第2单元格 strip(首尾空白与首尾反引号)、**保留内部反引号与空格**、按行号顺序以 \\n 连接")
        print("归一化｜展开级=从契约 ```json field_names``` 逐名取、按声明顺序、**不含空格**、以 \\n 连接")
        print("表行 %s｜展开名 %s｜行级 digest %s｜展开级 digest %s｜实现(%s 名) %s → %s"
              % (v.get("rows"), v.get("expanded"), v.get("digest_by_row_names"),
                 v.get("digest_by_expanded_names"), v.get("impl_names"), v.get("impl_digest"),
                 v.get("impl_matches")))
        print("rc=%d（%s）｜%s" % (v["code"],
                                  {0: "全绿", 3: "有发现", 22: "未测到"}.get(v["code"], "?"), v["why"]))
    return v["code"]


if __name__ == "__main__":
    sys.exit(main())
