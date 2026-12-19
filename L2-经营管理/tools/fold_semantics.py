#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fold_semantics.py —— 折叠语义声明机制（R-20261223 实现面）

为什么（R-20261223 正文，总裁 2026-11-29 批）：
  凡把多行折叠成一个值的判据，必须在声明里写明 fold_semantics=overwrite|union，
  且输出两种语义的数。
  理由：折叠语义不声明，读者分不清"最后一行"还是"所有行的并集"，
       误把覆盖当并集（或反之）会得出相反的结论。

  ⇒ 本件就是那个"声明折叠语义"的机制：
     折叠件引用 fold_semantics 声明自己是 overwrite 还是 union，
     并用 both_counts() 输出两种语义的数（让读者看到差别，不靠猜）。

两语义（R-20261223 正文原值，不得擅改）：
  overwrite  末行胜：同 id 取最后一行（新行覆盖旧行）
  union      顺序折叠：同 id 合并所有行（并集，不覆盖）

用法（供其他折叠件引用）：
  from fold_semantics import fold_semantics, fold, declare, check_declaration, both_counts
  declare("ledger", "union")              # 声明 ledger 折叠用 union 语义
  check_declaration("ledger")             # → True（已声明）
  fold(rows, "union")                     # 按 union 语义折叠
  fold(rows, "overwrite")                 # 按 overwrite 语义折叠
  both_counts(rows)                       # → {'overwrite': N, 'union': M}

退出码（judge 域，本件是判据件）：
  0 = 声明成功／折叠成功／列出
  3 = 折叠语义未声明／无效
"""
import sys

# ★ fold_semantics 是**声明表**（AST 常量），不是注释。
#   R-20261223 要求"折叠语义不声明，读者分不清'最后一行'还是'所有行的并集'"，
#   本行就是那个声明面：overwrite = 末行胜、union = 顺序折叠（并集）。
#   折叠件引用 fold_semantics 声明自己是哪个语义，并用 both_counts() 输出两种语义的数。
fold_semantics = {
    "overwrite": "末行胜：同 id 取最后一行（新行覆盖旧行）",
    "union": "顺序折叠：同 id 合并所有行（并集，不覆盖）",
}

# 运行时声明表：criterion → semantics
_declarations = {}


def declare(criterion, semantics):
    """声明某折叠件用哪个语义。返回 0 成功｜3 无效语义。"""
    if semantics not in fold_semantics:
        return 3
    _declarations[criterion] = semantics
    return 0


def check_declaration(criterion):
    """检查某折叠件是否声明了折叠语义。返回 True/False。"""
    return criterion in _declarations


def get_declaration(criterion):
    """取某折叠件声明的折叠语义。返回 'overwrite'/'union'/None。"""
    return _declarations.get(criterion)


def fold(rows, semantics, key="id"):
    """按指定语义折叠多行。
    rows: 列表，每个元素是一行（dict）。
    semantics: 'overwrite'（末行胜）或 'union'（顺序折叠）。
    key: 折叠键（默认 'id'）。
    返回折叠后的 dict（key → 行）。
    无效语义抛 ValueError。
    """
    if semantics not in fold_semantics:
        raise ValueError(f"无效语义 {semantics!r}（已声明：{list(fold_semantics)}）")
    out = {}
    for row in rows:
        k = row.get(key)
        if k is None:
            continue
        if semantics == "overwrite":
            out[k] = row
        else:  # union：顺序折叠，合并所有行（并集，不覆盖）
            if k in out:
                merged = dict(out[k])
                merged.update({kk: vv for kk, vv in row.items() if kk != key})
                out[k] = merged
            else:
                out[k] = dict(row)
    return out


def both_counts(rows, key="id"):
    """输出两种语义的数（R-20261223 要求"输出两种语义的数"）。
    返回 {'overwrite': N, 'union': M}，让读者看到"末行胜"和"并集"折叠出来的键数差别。
    """
    return {"overwrite": len(fold(rows, "overwrite", key)),
            "union": len(fold(rows, "union", key))}


def main():
    import argparse
    import json
    ap = argparse.ArgumentParser(description="折叠语义声明（R-20261223）")
    ap.add_argument("--list", action="store_true", help="列出两语义")
    ap.add_argument("--declare", nargs=2, metavar=("CRITERION", "SEMANTICS"), help="声明某折叠件用哪个语义")
    ap.add_argument("--check", metavar="CRITERION", help="检查某折叠件是否声明")
    ap.add_argument("--both", metavar="JSON_PATH", help="读 JSON 行列表，输出两种语义的数")
    a = ap.parse_args()
    if a.list:
        for sem, meaning in fold_semantics.items():
            print(f" {sem} = {meaning}")
        return 0
    if a.declare:
        criterion, semantics = a.declare
        rc = declare(criterion, semantics)
        if rc == 0:
            print(f" {criterion} → {semantics}")
        else:
            print(f"UNJUDGEABLE:DATA_MISSING semantics={semantics}（已声明：{list(fold_semantics)}）", file=sys.stderr)
        return rc
    if a.check:
        sem = get_declaration(a.check)
        if sem:
            print(f" {a.check} → {sem}")
            return 0
        print(f"UNJUDGEABLE:DATA_MISSING {a.check} 未声明折叠语义", file=sys.stderr)
        return 3
    if a.both:
        with open(a.both, encoding='utf-8') as f:
            rows = json.load(f)
        print(json.dumps(both_counts(rows), ensure_ascii=False))
        return 0
    ap.print_help()
    return 3


if __name__ == "__main__":
    sys.exit(main())
