#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-inherited-action-gate.py —— AC⑦ 写门「不追溯存量行」的三阶自证。

来由（2026-12-04）：
  陈小九-AP 报 TSK-GRV-0383 关单被 E_ACTION_UNDECLARED 阻断，建议「加 EXEMPT / 清 action 字段 / supersede」。
  查证发现真因是**门本身**：task-update.append_row 拿新规则校验整行（含存量顶层 action），
  于是历史行带 note / status_fix / note_append 的卡一旦要更新就被永久拒写。
  全表实测 3 张卡处于该状态（TSK-DEC-0007 / TSK-DEC-0041 / TSK-DEC-0728）。

三阶判据（R-20261211）：
  一阶 坏实现必红：直接拿声明表 check_write 校验「继承来的 action=note 的行」→ 必须报 E_ACTION_UNDECLARED
                  （证明这个洞真实存在，且本测能抓到它）
  二阶 修后必绿  ：走 append_row 真实写路径，存量 action=note 的卡可正常更新（不再拒写）
  三阶 负控仍红  ：写门没被放空 —— 本次**新增/改动**成未声明的 action 仍必须拒（E_ACTION_UNDECLARED）
                  且声明表内的动作（sign_verdict）仍放行（正控）

跑法：python3 tools/_test-inherited-action-gate.py    rc=0 全过
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if (not cond and detail) else ""))
    if not cond:
        FAILS.append(name)


def load_task_update(registry):
    """按 TASK_REGISTRY 指向临时账本加载 task-update 模块（模块级 REGISTRY 在 import 时求值）。"""
    os.environ["TASK_REGISTRY"] = registry
    spec = importlib.util.spec_from_file_location("task_update_under_test",
                                                 os.path.join(ROOT, "tools", "task-update.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write_registry(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def main():
    from ledger_action_contract_shim import check_write

    # ── 一阶：坏实现必红（证明洞存在） ───────────────────────────────
    print("[一阶] 坏实现：按旧口径校验整行（含继承来的 action）")
    inherited = {"id": "T-LEGACY-1", "status": "open", "action": "note", "change_history": []}
    errs = check_write(inherited, "row", "tools/task-update.py")
    chk("继承 action=note 的行被声明门拒（洞真实存在）",
        any("E_ACTION_UNDECLARED" in e for e in errs), errs)

    # ── 二阶：修后必绿（真实写路径放行存量卡） ───────────────────────
    print("[二阶] 修后：存量行带 action=note，正常更新不被追溯拒写")
    tmpd = tempfile.mkdtemp(prefix="ac7-inherited-")
    reg = os.path.join(tmpd, "task-registry.jsonl")
    write_registry(reg, [inherited])
    tu = load_task_update(reg)
    ok, err = True, ""
    tu._acquire_process_lock()          # 真实写路径的持锁次序：先进程锁，append_row 复用其 fd
    try:
        tu.append_row({"id": "T-LEGACY-1", "status": "in_progress", "action": "note",
                       "change_history": []})
    except Exception as e:  # noqa: BLE001
        ok, err = False, e
    finally:
        tu._release_process_lock()
    chk("append_row 放行（不再 E_ACTION_UNDECLARED）", ok, err)
    if ok:
        last = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]
        chk("新行确实落盘且状态已变", last.get("status") == "in_progress", last.get("status"))

    # ── 三阶：负控（门没被放空） ────────────────────────────────────
    print("[三阶] 负控：本次引入/改动成未声明 action ⇒ 仍必须拒")
    reg2 = os.path.join(tmpd, "task-registry-2.jsonl")
    write_registry(reg2, [{"id": "T-NEW-1", "status": "open", "action": None, "change_history": []}])
    tu2 = load_task_update(reg2)
    code = ""
    tu2._acquire_process_lock()
    try:
        tu2.append_row({"id": "T-NEW-1", "status": "open", "action": "bogus_action",
                        "change_history": []})
    except Exception as e:  # noqa: BLE001
        code = "%s: %s" % (type(e).__name__, e)
    finally:
        tu2._release_process_lock()
    chk("新引入未声明 action=bogus_action 被拒且码为 E_ACTION_UNDECLARED",
        "E_ACTION_UNDECLARED" in code, code)
    n_before = sum(1 for l in open(reg2, encoding="utf-8") if l.strip())
    chk("被拒后未写半行（账本行数不变）",
        n_before == 1, n_before)

    print("[三阶·正控] 声明表内的动作仍放行")
    reg3 = os.path.join(tmpd, "task-registry-3.jsonl")
    write_registry(reg3, [{"id": "T-POS-1", "status": "open", "change_history": []}])
    tu3 = load_task_update(reg3)
    ok3, err3 = True, ""
    tu3._acquire_process_lock()
    try:
        tu3.append_row({"id": "T-POS-1", "status": "open", "action": "sign_verdict",
                        "change_history": []})
    except Exception as e:  # noqa: BLE001
        ok3, err3 = False, e
    finally:
        tu3._release_process_lock()
    chk("sign_verdict（row 域已声明）放行", ok3, err3)

    print()
    if FAILS:
        print("结果：%d 条红 → %s" % (len(FAILS), FAILS))
        return 1
    print("结果：三阶全过（一阶红证洞 / 二阶绿证修 / 三阶负控未被放空）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
