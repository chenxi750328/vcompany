#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：doc 校验**与它自己的例证一致**，且**两派哲学的差别被记录下来而不是被判成绿/红**
（陈方瑟 2026-11-29T04:14 §二/§三）。

背景（我的一次越界）：我把「空白 = 拒」写进代码，`_test-doc-field-0670.py` 立刻从 ✅55 掉到 **✅52 失败 7**
（②-6 ②-9 ③-4 ⑧-1 ⑧-2 ⑪-2 ⑫-4）—— 那七条全编码了**判据①「能被机器解析就算合法」**。
⇒ 这是**判据哲学之争**（① 可解析 / ② 字段里不许人读散文），不是机制 BUG；单方面改代码
  等于用代码替总裁裁了一个还没裁的问题。已回退，行为回到①。

本件因此只判三件事：
  一阶 **代码 ↔ 自己的例证一致**：docstring 明文举的非法例子必须全部 error（`见 TSK-…` / `见 docs/x.md 第 3 节`）
  二阶 **两种哲学的分歧点被显式记录**：`path + 中文说明` 今日**放行**（判据①），
       而判据②下它应被拒 —— 这一格进 `PENDING_RULING`，**不许被算成绿**，也不许被算成红
  三阶 **owner 判据件必须是绿的**：`_test-doc-field-0670.py` rc=0（否则我的件与它就不是同一口径）
"""
import importlib.util as ilu
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK, NG, PENDING = [], [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def load(path=None, name="tr"):
    sp = ilu.spec_from_file_location(name, path or os.path.join(ROOT, "tools", "task-register.py"))
    m = ilu.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def main():
    v = load()._validate_doc_field

    print("一阶 代码 ↔ 自己的例证（docstring 举的非法例子必须真被拒）")
    for s in ("见 TSK-DEL-0496", "见 docs/x.md 第 3 节", "见 tools/task-register.py 第 3 节",
              "data/task-registry.jsonl#TSK-DEC-0230-L1525 + 说明", "tools/task-register.py#TSK-DEC-0230"):
        got = v(s)[0]
        ck("非法例证「%s」⇒ error" % s[:40], got == "error", got)

    print("\n二阶 放行侧（判据①口径）+ 分歧点显式记录")
    for s, exp in (("reports/evidence/TSK-DEL-0393/c22-probe.md", None),
                   ("tools/task-register.py", None),
                   ("tools/task-register.py#L123", None),
                   ("", None)):
        got = v(s)[0]
        ck("合法形状「%s」⇒ %s" % (s[:40] or "<空>", exp), got == exp, got)
    got = v("tools/task-register.py 第 3 节")[0]
    PENDING.append({"shape": "path + 中文说明", "today": got, "if_ruling_2": "error",
                    "reason": "判据①可解析即合法 vs 判据②字段里不许人读散文 —— 未裁，不进绿也不进红",
                    "card": "TSK-DEC-0713 / RUL-GATE-SIGNOFF-GAP"})
    print("  ⏳ PENDING_RULING：`path + 中文说明` 今天=%r（判据①放行）；判据②下应为 error —— **不判**" % (got,))
    print("     ★ 陈方瑟的判据（供裁时用）：**\"我能解析它\"不能证明\"它属于这个字段\"** —— "
          "②-6 的括号理由把实现能力当成了字段契约")

    print("\n三阶 owner 判据件必须同口径（否则我的件与它必有一个在撒谎）")
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "_test-doc-field-0670.py")],
                       capture_output=True, text=True, timeout=300)
    ck("_test-doc-field-0670.py rc=0（七条哲学相关断言全绿 ⇒ 行为已回到判据①）", r.returncode == 0,
       (r.returncode, (r.stdout or "").strip().splitlines()[-1:]))

    print("\n判定：PASS=%d FAIL=%d PENDING_RULING=%d" % (len(OK), len(NG), len(PENDING)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
