#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-dryrun-no-side-effect.py — 判据：`--dry-run` 真的零副作用（评审 E2-2）

要证的命题：
  `--dry-run` 必须在**建会话、占槽位、写台账/执行行之前**返回；
  否则两次 dry-run 就能吃满 2 个 QW27B 槽位（各 600s），还在 DSH 里留下真会话。

做法（不去连真 DSH、不碰真槽位）：
  把 `node_runner` 的四个外部动作全部换成计数桩：create_session / select_model / prompt / sh。
  ① 干跑：dry_run=True ⇒ 四个桩**一次都不能被调**，且返回 rc=0 且 row 带 dry_run 与 prompt 预览。
  ② 正控（防止"零调用"是空转）：dry_run=False ⇒ create_session/select_model/prompt 必须被调，
     证明桩确实接在执行路径上；否则 ① 的"零调用"没有意义。

只读：全程不建真会话、不占真槽位、不写任何生产文件。
用法：python3 tools/_test-dryrun-no-side-effect.py
"""
import json
import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "flow-sim"))
import node_runner  # noqa: E402

FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


class Counter:
    def __init__(self):
        self.calls = []

    def install(self, fake_running_after=1):
        """装桩：记录调用；create_session 返回假 sid；running 立刻返回 False（=已完成）。"""
        c = self
        node_runner.create_session = lambda title: (c.calls.append("create_session"), "S-FAKE")[1]
        node_runner.select_model = lambda sid, p, m: (c.calls.append("select_model"),
                                                      {"provider": p, "model": m})[1]
        node_runner.prompt = lambda sid, text: c.calls.append("prompt")
        node_runner.running = lambda sid: False
        node_runner.sh = lambda args, timeout=90, cwd=None: (
            c.calls.append("sh:" + " ".join(str(x) for x in args)[-40:]), (0, "", ""))[1]
        node_runner._release_slot = lambda sid: c.calls.append("release_slot")


def params(dry_run, run_dir, brief):
    return SimpleNamespace(node="N1", run_dir=run_dir, brief_file=brief, timeout=5, poll=1,
                           provider="ollama", model="qwen3.8:27b-32k", no_judge=False,
                           precheck_cmd=None, context_dir=None, backend="dsh",
                           dry_run=dry_run, feedback_file=None)


def prep(tmp):
    """造交付件目录 + 简报；RUN_DIR 用相对仓库根的临时相对路径（node_runner 会 join ROOT）。"""
    rel = os.path.relpath(tmp, ROOT)
    brief = os.path.join(tmp, "brief.txt")
    open(brief, "w", encoding="utf-8").write("判据用简报\n")
    return rel, brief


def main():
    print("=" * 72)
    print("判据：--dry-run 零副作用")
    print("=" * 72)
    import tempfile
    tmp = tempfile.mkdtemp(prefix="dry-")
    rel, brief = prep(tmp)

    # ① 干跑：零调用
    cnt = Counter(); cnt.install()
    rc, row = node_runner.run_one_node(params(True, rel, brief))
    cell("① dry-run：rc=0 且返回 dry_run/prompt 预览",
         rc == 0 and row.get("dry_run") is True and row.get("prompt"),
         "rc=%d keys=%s" % (rc, sorted(row)[:4]))
    cell("①b dry-run：create_session/select_model/prompt/sh 一次都没被调",
         cnt.calls == [], "调用=%s" % cnt.calls)

    # ② 正控：非 dry-run 必须真的走执行路径（证明桩接在路径上，① 不是空转）
    cnt2 = Counter(); cnt2.install()
    os.makedirs(os.path.join(tmp, "N1"), exist_ok=True)
    open(os.path.join(tmp, "N1", "design.md"), "w", encoding="utf-8").write("交付件\n")
    rc2, _row2 = node_runner.run_one_node(params(False, rel, brief))
    joined = " ".join(cnt2.calls)
    cell("② 正控：非 dry-run 时 create_session/select_model/prompt 均被调用",
         "create_session" in joined and "select_model" in joined and "prompt" in joined,
         "调用=%s" % cnt2.calls[:5])

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
