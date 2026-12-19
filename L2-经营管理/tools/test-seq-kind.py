#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_seq_kind 四类用例回归（VP 2026-11-23 00:33 判据：四类必须齐全，且 ok 一例要断言 kind=='ok'）

教训：只造错误输入，测不出"把正确输入判错"。本脚本强制 ok 正例存在，缺则视为用例不全。
用法：python3 tools/test-seq-kind.py [session_id]
退出码 0=四类全过；1=有失败或缺类。
"""
import importlib.util as u, os, sys
import _cli
_cli.parse_args(prog="tools/test-seq-kind.py",
                description="_seq_kind 四类用例回归（VP 2026-11-23 00:33 判据：四类必须齐全，且 ok 一例要断言 ki")

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sp = u.spec_from_file_location("tg", os.path.join(BASE, "tools/task-gate.py"))
tg = u.module_from_spec(sp); sp.loader.exec_module(tg)

sid = sys.argv[1] if len(sys.argv) > 1 else "session-f610f467-db52-4cd2-9245-40fe8da26fa5"
CASES = [("40574", "not_dialog"), ("40585", "empty_text"), ("40533", "ok"), ("99999999", "absent")]
REQUIRED = {"absent", "not_dialog", "empty_text", "ok"}

fail = 0
for seq, expect in CASES:
    kind, etype = tg._seq_kind(sid, seq)
    ok, info, probs = tg.channel_message(f"{sid}:{seq}")
    good = (kind == expect)
    if expect == "ok":
        good = good and ok and bool(info.get("excerpt"))   # ok 必须真的取到正文
    fail += 0 if good else 1
    print(f"  seq={seq:>8} 期望={expect:<11} 实际={kind:<11} {'✅' if good else '❌'}"
          + (f"  正文 {len(info.get('excerpt',''))} 字符" if ok else f"  {probs[0][:70] if probs else ''}"))

missing = REQUIRED - {e for _, e in CASES}
if missing:
    print(f"❌ 用例缺类：{missing} —— 只有错误输入测不出「把正确输入判错」")
    fail += 1
print("四类用例：", "全过" if fail == 0 else f"{fail} 例失败")
sys.exit(0 if fail == 0 else 1)
