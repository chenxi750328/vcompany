#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-ledger-check 自证（只读体检工具的三阶自证）。

为什么单独一个文件（陈方瑟 2026-11-27 16:18 定）：_test-ledger-field-types.py 是会写沙箱数据的自证套件，
      体检工具是**只读**的，两者目的不同，混在一起会让"只读"这个性质失去证据。

三阶：
  一阶 造 fake 卡（dict 用例 + list 型 AC）⇒ 必须被数出来（cards=1），否则判据没牙
  二阶 删掉 fake 卡 ⇒ 归零（证明不是常量/写死）
  三阶 造异常形状（AC 是数字）⇒ 默认就判红 rc=1（other_shapes 不是历史遗留，是真异常）
      同时验：结构化用例卡/list 型 AC 在**非 strict** 下只告警不判红（否则有人会去洗数据 ⇒ 废双签），
      --strict 下才判红。
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "task-ledger-check.py")
PASS, FAIL = [], []


def ck(name, ok, got=""):
    (PASS if ok else FAIL).append(name)
    print(("  \u2713 " if ok else "  \u2717 ") + name + ("" if ok else f"  \u2190 {got}"))


def run(reg, *args):
    p = subprocess.run([sys.executable, TOOL, "--json"] + list(args),
                       capture_output=True, text=True, env=dict(os.environ, TASK_REGISTRY=reg), cwd=ROOT)
    try:
        j = json.loads(p.stdout) if p.stdout.strip().startswith("{") else {}
    except json.JSONDecodeError:
        j = {}
    return p.returncode, j


d = tempfile.mkdtemp()
reg = os.path.join(d, "task-registry.jsonl")

# 一阶：fake 卡必须被数出来
with open(reg, "w", encoding="utf-8") as f:
    f.write(json.dumps({"id": "TSK-T-ONE", "status": "open", "acceptance_criteria": ["甲;乙", "丙"],
                        "test_cases": [{"id": "T1"}, {"id": "T2"}, "普通用例"], "change_history": []},
                       ensure_ascii=False) + "\n")
rc, j = run(reg)
sc = j.get("shapes", {}).get("structured_cases", {})
la = j.get("shapes", {}).get("list_typed_ac", {})
ck("一阶 fake 卡：结构化用例卡 1 张", sc.get("cards") == 1, str(sc))
ck("一阶 fake 卡：结构化用例 2 条", sc.get("cases") == 2, str(sc))
ck("一阶 fake 卡：list 型 AC 1 张", la.get("cards") == 1, str(la))
ck("非 strict：形状提示不判红（rc=0）", rc == 0, f"rc={rc}")
rc_s, _ = run(reg, "--strict")
ck("--strict：形状问题判红（rc=1）", rc_s == 1, f"rc={rc_s}")

# 二阶：删掉 fake 卡 ⇒ 归零（证明不是写死）
with open(reg, "w", encoding="utf-8") as f:
    f.write(json.dumps({"id": "TSK-T-TWO", "status": "open", "acceptance_criteria": "str 型判据",
                        "test_cases": ["普通用例"], "change_history": []}, ensure_ascii=False) + "\n")
rc2, j2 = run(reg)
ck("二阶 删掉后结构化用例归零", j2.get("shapes", {}).get("structured_cases", {}).get("cards") == 0,
   str(j2.get("shapes", {}).get("structured_cases")))
ck("二阶 list 型 AC 归零", j2.get("shapes", {}).get("list_typed_ac", {}).get("cards") == 0)
ck("二阶 无问题时 rc=0", rc2 == 0, f"rc={rc2}")

# 三阶：异常形状默认就红
with open(reg, "a", encoding="utf-8") as f:
    f.write(json.dumps({"id": "TSK-T-BAD", "status": "open", "acceptance_criteria": 123,
                        "test_cases": ["用例"], "change_history": []}, ensure_ascii=False) + "\n")
rc3, j3 = run(reg)
ck("三阶 异常形状（AC 数字）默认 rc=1", rc3 == 1, f"rc={rc3}")
ck("三阶 other_shapes 点名该卡",
   any(x.get("id") == "TSK-T-BAD" for x in j3.get("shapes", {}).get("other_shapes", {}).get("list", [])),
   str(j3.get("shapes", {}).get("other_shapes")))

# 坏行仍按原口径判红
with open(reg, "w", encoding="utf-8") as f:
    f.write(json.dumps({"id": "TSK-T-OK", "status": "open", "acceptance_criteria": "判据内容够长",
                        "test_cases": ["用例"], "change_history": []}, ensure_ascii=False) + "\n")
    f.write('{"id": "BAD, "x": 1')
rc4, j4 = run(reg)
ck("坏行 ⇒ rc=1 且计数可见", rc4 == 1 and len(j4.get("bad") or []) == 1, f"rc={rc4} bad={j4.get('bad')}")

print(f"\n结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
sys.exit(1 if FAIL else 0)
