#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-serve-spawn-exec.py —— 验 serve.py::Handler._spawn_exec_task 这条路真的能建单。

## 为什么单独测这个方法

2026-12-05：总裁批了 TSK-DEC-0882 [高]，台账落了 `ruling=decided`，但**没有执行单**。
根因是这个方法里写了一句 `os.path.join(base, "reviews-site")`，而 `base` 在模块级不存在
⇒ NameError ⇒ 被上层 try/except 吞掉 ⇒ 只写进一个没人读的日志。

`exec_task.spawn()` 本身是好的（`_test-ruling-exec.py` 一直绿）。**坏的正是"把 spawn 接上去"的这一行**，
所以必须在**这个方法**上验，而不是在 spawn 上验 —— 否则判据看着有、故障点走不到。

## 三阶

- 一阶：把 reviews-site 从 sys.path 拿掉，调方法 ⇒ 必须仍能建单（证明不依赖外部 sys.path 状态）
- 二阶：正常调用 ⇒ 返回的 exec 单 id 在台账里可查、parent 正确
- 三阶（负控）：让 exec_task 导入失败 ⇒ **必须抛/必须留错误痕迹**，不许静默返回 200 形状的成功
"""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_rc import declare   # noqa: E402  rc 语义三值表（SR-RC-SEMANTICS-001 要求新件必须声明）

ROOT = "/home/cx/dptest"
FAILS = []


def chk(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (("  ← " + str(detail)[:200]) if not cond else ""))
    if not cond:
        FAILS.append(name)


def load_serve():
    p = os.path.join(ROOT, "reviews-site", "serve.py")
    spec = importlib.util.spec_from_file_location("cog_serve_under_test", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def fake_self():
    """只借方法，不借 IO：这是纯函数式的路径推导 + spawn 调用。"""
    class _S:
        pass
    return _S()


def card_row(cid="TSK-DEC-T9", owner="chenxiaojiu"):
    return {"id": cid, "owner_seat": owner, "status": "pending", "title": "t",
            "ruling": {"status": "pending",
                       "options": [{"label": "C：方案三",
                                    "detail": "选后会发生什么：先出设计件。执行人：陈小九-CTO 与 陈方瑟。代价：2 天。"}]}}


def main():
    # 本件只返回 0（这一阶没红）/1（有红格）；不返回 2：它不读外部域，只造夹具，
    # "读不到"在这里等价于"夹具没造出来"，属坏项不属不可判。
    declare(uses=(0, 1), note="夹具造不出来按坏项记 rc=1，不设 rc=2（本件不依赖外部域）")
    print("[一阶] 不依赖外部 sys.path 状态也能建单")
    m = load_serve()
    # 把 reviews-site 从 sys.path 里剔掉，再清掉已导入的 exec_task，
    # 模拟"这个 handler 第一次跑、还没人把目录放进 sys.path"的真实情况。
    sys.path[:] = [p for p in sys.path if os.path.basename(p.rstrip("/")) != "reviews-site"]
    sys.modules.pop("exec_task", None)
    d = tempfile.mkdtemp(prefix="serve-spawn-")
    reg = os.path.join(d, "task-registry.jsonl")
    open(reg, "w").close()
    h = fake_self()
    # ★ 异常要落成一行 ✗，不许以 traceback 形式中断脚本 —— 否则"红了"但没人知道红在哪一格。
    got, _err = None, ""
    try:
        got = m.Handler._spawn_exec_task(h, reg, card_row(), "C", "总裁", "2026-12-05T10:00:00+08:00")
    except Exception as e:
        _err = "%s: %s" % (type(e).__name__, e)
    chk("方法能建单（不再 NameError: base）", bool(got and got.get("id")), _err or got)

    print("[二阶] 台账可查、parent 正确、owner 取自选项执行人")
    rows = [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()]
    hit = [r for r in rows if r.get("id") == (got or {}).get("id")]
    chk("台账里有这张执行单", len(hit) == 1, rows)
    if hit:
        r = hit[0]
        chk("parent 指向裁决卡", r.get("parent") == "TSK-DEC-T9", r.get("parent"))
        chk("owner 取自选项「执行人：陈小九-CTO」而不是卡片 owner", r.get("owner_seat") == "chenxiaojiu",
            r.get("owner_seat"))

    print("[三阶] 负控：spawn 崩了不许静默（必须让调用方看到）")
    # 把 exec_task 换成一个 import 时就炸的模块名，验证方法会把异常抛出去，
    # 而不是自己吞掉返回空。
    ok_raised = False
    try:
        real = os.path.join(ROOT, "reviews-site", "exec_task.py")
        broken_dir = os.path.join(d, "broken")
        os.makedirs(broken_dir, exist_ok=True)
        open(os.path.join(broken_dir, "exec_task.py"), "w").write("raise RuntimeError('boom')\n")
        sys.path.insert(0, broken_dir)
        sys.modules.pop("exec_task", None)
        try:
            m.Handler._spawn_exec_task(fake_self(), reg, card_row("TSK-DEC-T10"), "C", "总裁",
                                       "2026-12-05T10:00:01+08:00")
        except Exception:
            ok_raised = True
    finally:
        sys.path[:] = [p for p in sys.path if not p.endswith(os.path.join("serve-spawn-", "")[:-1]) and "serve-spawn-" not in p]
        sys.modules.pop("exec_task", None)
    chk("spawn 异常会向上抛（由调用方写 error 日志），方法自己不许吞", ok_raised, ok_raised)

    shutil.rmtree(d, ignore_errors=True)
    print("结果：%s（%d 条红）" % ("全部通过" if not FAILS else "有红", len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
