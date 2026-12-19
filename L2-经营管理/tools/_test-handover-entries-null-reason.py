#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：交验包的 improvement_log.entries 不许用 0 冒充「读不到」（陈方思 2026-12-09，雷达第 4 期 B1）。

现场：`handover-audit-request.py:_count_lines` 原来是 `except: return 0`。
于是审计请求里 `entries=0` 对两件事给出同一个数 ——
  ① 改进日志真的是空的（已检查、确实无条目）
  ② 这个文件根本没读到（没检查）
审计席读到 0 只会当成 ①。这是「假 0」族：容器为空被当成已检查且通过。

三阶：
  一阶 坏实现必须被拒：读不到 ⇒ entries 必须是 null 且带 entries_null_reason，
       markdown 里必须出现「本格未被检查」；若退回 return 0，本阶必红。
  二阶 真件必须过：生产库里真有该文件 ⇒ entries 是整数、无 reason。
  三阶 负控（证明不是把所有 0 都改成 null）：文件存在但 0 行 ⇒ entries==0 且**无** reason。
"""
import importlib.util
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "handover-audit-request.py"
OK, NG = [], []


def ck(name, cond, detail=""):
    (OK if cond else NG).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + (("  ← " + repr(detail)) if detail != "" else ""))


def load(base):
    """按指定 BASE 载入一份独立模块实例（不改生产文件、不跑 --ensure）。"""
    spec = importlib.util.spec_from_file_location("hreq_%d" % id(base), TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    mod.BASE = pathlib.Path(base)
    return mod


def main():
    print("一阶 读不到 ⇒ entries=null + 原因（坏实现 return 0 在此必红）")
    with tempfile.TemporaryDirectory() as d:
        mod = load(d)                                  # 空目录：reports/audit-attribution.jsonl 不存在
        payload = mod.build_payload("V100R001C99")
        cell = payload["improvement_log"]
        ck("entries is None（不是 0）", cell["entries"] is None, cell["entries"])
        ck("带 entries_null_reason=unreadable:not_found",
           cell.get("entries_null_reason") == "unreadable:not_found", cell.get("entries_null_reason"))
        md = mod.render_md(payload)
        ck("markdown 明说本格未被检查", "本格未被检查" in md,
           [l for l in md.splitlines() if "entries=" in l][:1])
        ck("markdown 不出现 entries=0（0 会被读成「已检查、无条目」）",
           "entries=0" not in md, [l for l in md.splitlines() if "entries=" in l][:1])

    print("\n二阶 真件必须过：生产库该文件存在 ⇒ entries 是整数、无原因")
    real = ROOT / "reports" / "audit-attribution.jsonl"
    if not real.exists():
        print("  ⏳ 不可判：生产库没有 reports/audit-attribution.jsonl ⇒ 本阶不判（既不算绿也不算红）")
    else:
        mod = load(ROOT)
        cell = mod.build_payload("V100R001C99")["improvement_log"]
        ck("entries 是 int", isinstance(cell["entries"], int), cell["entries"])
        ck("entries 与真实行数相等",
           cell["entries"] == sum(1 for _ in real.open(encoding="utf-8")), cell["entries"])
        ck("无 entries_null_reason（读到了就不许带原因）",
           "entries_null_reason" not in cell, cell.get("entries_null_reason"))

    print("\n三阶 负控：文件存在但 0 行 ⇒ entries==0 且无原因（证明不是把所有 0 都改成 null）")
    with tempfile.TemporaryDirectory() as d:
        os.makedirs(os.path.join(d, "reports"))
        open(os.path.join(d, "reports", "audit-attribution.jsonl"), "w").close()
        mod = load(d)
        cell = mod.build_payload("V100R001C99")["improvement_log"]
        ck("entries==0（真空集）", cell["entries"] == 0, cell["entries"])
        ck("无 entries_null_reason", "entries_null_reason" not in cell, cell.get("entries_null_reason"))

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
