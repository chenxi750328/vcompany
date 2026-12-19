#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rc_namespace.py —— rc 码命名空间声明机制（R-20261221 实现面）

为什么（R-20261221 正文，总裁 2026-11-29 批）：
  同一数字在不同工具里表不同意思（tools/rc-registry-check.py 报"同码异义"冲突）。
  但 R-20261221 裁定：这是**命名空间**问题，不是冲突——
  同一数字在**不同 namespace** 里可以表不同意思，只要**声明了 namespace**；
  跨 namespace 的同号**不得互相解释**（调用方只看 rc、不看它落在哪个 namespace = 读错）。

  ⇒ 本件就是那个"声明 namespace"的机制：件内局部码登记在 rc_namespace 里，
     跨 namespace 的同号由 same_namespace() 判"不是同一码"，不再当冲突。

三域（R-20261221 正文原值，不得擅改）：
  judge      判据件：0 通过｜1 判据自身坏｜2 崩溃/缺依赖/无法断言｜3 有发现｜4 无法自动判定需人判
             （判据件崩溃并入 2 之后，stderr 仍必须打 UNJUDGEABLE:<CODE>，
               CODE ∈ CRASH/DEP_MISSING/HANG/TIMEOUT/ENDPOINT_DOWN/DATA_MISSING）
  interface  接口件：0 replied｜2 acked_no_reply｜3 not_acked｜4 cannot_start｜20 duplicate
             （本表不动，改接口码等于改别人的客户端）
  tool       工具件：7 REFUSE（保留 strata-mutex-gate 现有语义）

用法（供其他判据件引用，实现"防撞名"）：
  from rc_namespace import rc_namespace, resolve, same_namespace
  resolve("judge", 4)                            # → "无法自动判定需人判"
  same_namespace("judge", 4, "interface", 4)     # → False（跨域同号，不得互相解释）
  same_namespace("judge", 4, "judge", 4)         # → True（同域同号，才是潜在冲突）

退出码（judge 域，本件是判据件）：
  0 = 查得到／列出成功
  3 = 查不到（该 namespace 没声明这个码）
  22 = namespace 不存在／未测到
"""
import argparse
import sys

# ★ rc_namespace 是**声明表**（AST 常量），不是注释。
#   R-20261221 要求"rc 码表必须声明 rc_namespace"，本行就是那个声明面：
#   件内局部码按域登记，跨域同号靠 same_namespace() 区分，不再靠人记得。
rc_namespace = {
    "judge": {
        0: "通过",
        1: "判据自身坏",
        2: "崩溃/缺依赖/无法断言（stderr 仍必须打 UNJUDGEABLE:<CODE>）",
        3: "有发现",
        4: "无法自动判定需人判",
    },
    "interface": {
        0: "replied",
        2: "acked_no_reply",
        3: "not_acked",
        4: "cannot_start",
        20: "duplicate",
    },
    "tool": {
        7: "REFUSE（strata-mutex-gate 现有语义）",
    },
}

# UNJUDGEABLE 的 CODE 取值（R-20261221 正文点名，判据件崩溃并入 2 后 stderr 仍必须打）
UNJUDGEABLE_CODES = ("CRASH", "DEP_MISSING", "HANG", "TIMEOUT", "ENDPOINT_DOWN", "DATA_MISSING")


def resolve(namespace, rc):
    """查某 namespace 里某 rc 码的含义。
    返回 (0, meaning) 查得到｜(3, None) 该域没声明这个码｜(22, None) namespace 不存在。
    """
    if namespace not in rc_namespace:
        return 22, None
    table = rc_namespace[namespace]
    if rc not in table:
        return 3, None
    return 0, table[rc]


def same_namespace(ns_a, rc_a, ns_b, rc_b):
    """判断两个 rc 码是不是"同一个码"。
    只有**同 namespace 且同数字**才算同一个码（才是潜在冲突）。
    跨 namespace 的同号**不是同一个码**（R-20261221：不得互相解释），返回 False。
    """
    return ns_a == ns_b and rc_a == rc_b


def declare(namespace, rc, meaning):
    """运行时在某 namespace 里声明一个 rc 码（扩展声明表，供其他工具登记件内局部码）。
    返回 0 成功｜22 namespace 未知（自动建域）。"""
    rc_namespace.setdefault(namespace, {})[rc] = meaning
    return 0


def namespaces():
    return sorted(rc_namespace)


def main():
    ap = argparse.ArgumentParser(description="rc 码命名空间声明（R-20261221）")
    ap.add_argument("--resolve", nargs=2, metavar=("NS", "RC"), help="查某 namespace 某 rc 的含义")
    ap.add_argument("--list", action="store_true", help="列出所有 namespace 及其 rc 码")
    ap.add_argument("--namespaces", action="store_true", help="只列 namespace 名")
    a = ap.parse_args()
    if a.namespaces:
        for ns in namespaces():
            print(ns)
        return 0
    if a.list:
        for ns in namespaces():
            print(f" {ns}:")
            for rc, meaning in sorted(rc_namespace[ns].items()):
                print(f"   {rc:2} = {meaning}")
        return 0
    if a.resolve:
        ns = a.resolve[0]
        try:
            rc = int(a.resolve[1])
        except ValueError:
            print("UNJUDGEABLE:DATA_MISSING rc 必须是整数", file=sys.stderr)
            return 22
        code, meaning = resolve(ns, rc)
        if code != 0:
            print(f"UNJUDGEABLE:DATA_MISSING namespace={ns} rc={rc} code={code}", file=sys.stderr)
            return code
        print(f"{ns} rc={rc} = {meaning}")
        return 0
    ap.print_help()
    return 22


if __name__ == "__main__":
    sys.exit(main())
