#!/usr/bin/env python3
"""签名行单一真源自测：python3 scripts/check/test_ruling_signature.py"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from ruling_signature import signature_class, is_president_ruling, latest_valid_signs  # noqa: E402

P = F = 0


def ok(name, cond, extra=""):
    global P, F
    if cond:
        P += 1
        print("  ✓ " + name)
    else:
        F += 1
        print("  ✗ %s %s" % (name, extra))


print("A. 分类（只吃结构化标记）")
ok("void_marker 优先", signature_class({"id": "TSK-DEC-TEST-CONC", "choice": None, "voided": True}) == "void_marker")
ok("id 含 TEST → test", signature_class({"id": "TSK-DEC-TEST-CONC", "choice": "B"}) == "test")
ok("choice 空 → malformed", signature_class({"id": "TSK-DEC-1", "choice": ""}) == "malformed")
ok("note 写'测试'但 id 正常 → ok（反向对照）",
   signature_class({"id": "TSK-DEC-0500", "choice": "A", "note": "测试议题：允许总裁自建"}) == "ok")
ok("总裁可裁 → 有效", is_president_ruling({"id": "TSK-DEC-1", "choice": "A", "by": "总裁"})[0] is True)
ok("VP 签不算 → 无效", is_president_ruling({"id": "TSK-DEC-1", "choice": "A", "by": "chenxiaojiu(VP)"})[0] is False)

print("A2. 签者（代签/别名）—— CAL-04 撞的同一类洞")
from ruling_signature import signer_is_president  # noqa: E402
ok("陈菩提 算总裁", signer_is_president("陈菩提")[0] is True)
ok("陈菩提（C） 剥限定后算总裁", signer_is_president("陈菩提（C）")[0] is True)
ok("陈菩提（代签） 必须拒（剥括号前先查原文）", signer_is_president("陈菩提（代签）")[0] is False)
ok("总裁(代) 必须拒（括号短式）", signer_is_president("总裁(代)")[0] is False)
ok("总裁（拟） 必须拒", signer_is_president("总裁（拟）")[0] is False)
ok("空署名 必须拒", signer_is_president("")[0] is False)
ok("拒绝原因不静默", "代签" in signer_is_president("总裁（代签）")[1])

print("B. 折叠（latest_valid_signs）")
rows = [
    {"id": "A", "choice": "A", "by": "总裁"},
    {"id": "A", "choice": None, "voided": True, "by": "chenxiaojiu(VP)"},
    {"id": "B", "choice": "B", "by": "总裁"},
    {"id": "B", "choice": "C", "by": "总裁"},
    {"id": "TSK-DEC-TEST-X", "choice": "D", "by": "总裁", "note": "自测"},
    {"id": "C", "choice": "E", "by": "总裁"},
    {"id": "C", "choice": "F", "by": "总裁", "note": "并发自测"},
    {"id": "D", "choice": "A", "by": "助理(代签)"},
    {"id": "E", "choice": "A", "by": "chenxiaojiu(VP)"},
    {"id": "F", "choice": "A", "by": "总裁"},
    {"id": "F", "choice": "作废", "by": "总裁"},
]
signs, stats = latest_valid_signs(rows)
ok("作废的 id 被取消（A 不在）", "A" not in signs)
ok("后写合法签名生效（B=C）", (signs.get("B") or {}).get("choice") == "C")
ok("测试行不进表（TEST-X 不在）", "TSK-DEC-TEST-X" not in signs)
# 反向对照（我第一版断言写错了，被这条测试自己抓出来）：
# C 的第二行 note="并发自测" 但 id 无 TEST 标记 ⇒ 按判据它**是**合法裁决，必须生效（C=F）
ok("note 含'并发自测'不使其失效（刻意如此：只吃 id 标记）", (signs.get("C") or {}).get("choice") == "F")
# TSK-DEL-0406 夹具撞出来的洞：形状 ok 但签者不合法（代签 / 非总裁）曾直接入表
ok("代签行不入表（D 不在）", "D" not in signs)
ok("非总裁行不入表（E 不在）", "E" not in signs)
ok("choice=作废 取消同 id 既有签名（F 不在）", "F" not in signs)
ok("统计不静默", stats == {"ok": 8, "test": 1, "void_marker": 2, "malformed": 0,
                         "non_president": 2, "voided_ids": 2}, str(stats))

print("\n结果：%d 通过 / %d 失败" % (P, F))
sys.exit(0 if F == 0 else 1)
