#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：AC 形态读取层兼容 + 写侧拒绝（陈方弦 2026-11-29T05:10 §四）。

一阶 正例：旧 str 卡按新形态读 ⇒ [{text, stale_ok:null}]，basis=legacy_str，n=1
二阶 反例 A：旧 str 卡上写 stale_ok ⇒ **拒写** E_AC_SHAPE_OLD（不能靠"大家记得别写"）
二阶 反例 B：旧 str 卡上写普通文本 ⇒ 放行（守卫不能把正常写入也拦掉）
二阶 反例 C：新形态卡（AC 已是 list）写 stale_ok ⇒ 放行（守卫只管"旧卡 + 新语义"）
二阶 反例 D：入参是 list[str]（argparse action=append 的真实形状）且元素是 JSON ⇒ 仍要拒
三阶 自证：①把 normalize 结果喂进 intent_hash ⇒ 旧卡 hash **必须变**（证明"不参与 hash"不是空话，
        而是本件真的没喂它）②守卫若只判 isinstance(str) ⇒ D 格必须翻红（证明入参归一不是装饰）
"""
import importlib.util as u
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load(name, path):
    sp = u.spec_from_file_location(name, path)
    m = u.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def main():
    acs = load("acs", os.path.join(ROOT, "tools", "ac_shape.py"))
    ti = load("ti", os.path.join(ROOT, "tools", "task-intent.py"))

    print("一阶 正例：旧 str 按新形态读")
    n = acs.normalize("AC1 旧文本")
    ck("basis=legacy_str、n=1、stale_ok 读作 None（『当时没有这个概念』）",
       n["basis"] == "legacy_str" and n["n"] == 1 and n["clauses"][0]["stale_ok"] is None
       and n["clauses"][0]["text"] == "AC1 旧文本", n["clauses"])

    print("\n二阶 A：旧 str 卡写 stale_ok ⇒ 拒写")
    card_old = {"id": "X", "acceptance_criteria": "AC1 旧文本"}
    p1 = acs.check_write(card_old, [{"text": "AC2", "stale_ok": True}])
    ck("返回 E_AC_SHAPE_OLD", (p1 or {}).get("code") == "E_AC_SHAPE_OLD", p1)

    print("\n二阶 B：旧 str 卡写普通文本 ⇒ 放行（守卫不许把正常写入也拦了）")
    ck("返回 None", acs.check_write(card_old, ["AC3 普通追加"]) is None, "")

    print("\n二阶 C：新形态卡写 stale_ok ⇒ 放行")
    card_new = {"id": "Y", "acceptance_criteria": [{"text": "AC1", "stale_ok": False}]}
    ck("返回 None", acs.check_write(card_new, [{"text": "AC2", "stale_ok": True}]) is None, "")

    print("\n二阶 D：入参是 list[str]（argparse action=append 的真实形状）⇒ 仍要拒")
    ck("['[{\"text\":..,\"stale_ok\":true}]'] ⇒ E_AC_SHAPE_OLD",
       (acs.check_write(card_old, ['[{"text":"AC2","stale_ok":true}]']) or {}).get("code")
       == "E_AC_SHAPE_OLD", "")

    print("\n三阶 自证①：normalize 不参与 intent_hash（否则旧卡的签名会被读取层作废）")
    h_raw = ti.intent_hash(card_old)["hash"]
    _ = acs.normalize(card_old["acceptance_criteria"])
    h_after = ti.intent_hash(card_old)["hash"]
    # 反例：把 normalize 结果当作 AC 喂进去 ⇒ 必须变（证明这条断言真的能红）
    fed = dict(card_old, acceptance_criteria=acs.normalize(card_old["acceptance_criteria"])["clauses"])
    h_fed = ti.intent_hash(fed)["hash"]
    ck("读一遍后 hash 不变", h_raw == h_after, (h_raw[:8], h_after[:8]))
    ck("★ 把读法的产物喂进 hash ⇒ hash 必须变（证明上一格不是恒真）", h_fed != h_raw,
       (h_raw[:8], h_fed[:8]))

    print("\n三阶 自证②：守卫若只判 isinstance(str) ⇒ D 格翻红")
    src = open(os.path.join(ROOT, "tools", "ac_shape.py"), encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-acs-%d.py" % os.getpid())
    # 变异：把入参归一退化成"只处理 str"，这正是我前一版的实现
    bad = src.replace("def _flatten(x):", "def _flatten(x):  # MUT\n        return [x] if isinstance(x, str) else ([_i for _i in x] if isinstance(x, (list, tuple)) else [x])\n    def _unused_flatten(x):", 1)
    open(mut, "w", encoding="utf-8").write(bad)
    try:
        mx = load("acs_mut", mut)
        got = (mx.check_write(card_old, ['[{"text":"AC2","stale_ok":true}]']) or {}).get("code")
        ck("变异体在 D 格返回 None（放行）⇒ D 格不是装饰", got is None, got)
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
