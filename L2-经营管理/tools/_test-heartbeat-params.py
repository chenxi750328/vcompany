#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-heartbeat-params.py — 判据：执行期真的在心跳（评审 D5 / B3）

要证的命题：
  ① 轮询期间每轮都发心跳（否则服务端 `heartbeat_timeout` 会在槽位等待/长轮询时硬杀，
     且`async activity` + `to_thread` 的形态下，被杀后线程还在跑 = 真重复执行）；
  ② activity 必须是**同步 def**（Temporal 对 async activity 的 heartbeat 会 create_task，
     非事件循环线程直接 RuntimeError）；
  ③ 执行期异常必须映射成 `verdict=exec_error`，不许把整个实例打成 FAILED。

做法：全桩（不建真会话、不占真槽位、不连 Temporal）：
  · 用计数 heartbeat 桩跑 node_runner，轮询循环跑 3 轮 ⇒ 心跳次数必须 ≥3；
  · 静态检查 wf_worker.run_node 是同步函数（ast 判 AsyncFunctionDef）；
  · 注入 node_runner 抛异常 ⇒ run_node 必须返回 exec_error 而不是抛出。

只读：不写生产文件。
用法：python3 tools/_test-heartbeat-params.py
"""
import ast
import json
import os
import sys
import tempfile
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


def stub_all(running_seq):
    """桩：会话/模型/prompt/命令全假；running() 按序列返回（True 表示还在跑）。"""
    seq = list(running_seq)
    node_runner.create_session = lambda t: "S-FAKE"
    node_runner.select_model = lambda sid, p, m: {"provider": p, "model": m}
    node_runner.prompt = lambda sid, text: None
    node_runner.sh = lambda args, timeout=90, cwd=None: (0, "", "")
    node_runner._release_slot = lambda sid: None
    node_runner.running = lambda sid: (seq.pop(0) if seq else False)


def main():
    print("=" * 72)
    print("判据：执行期心跳 + 同步 activity + 异常映射")
    print("=" * 72)

    tmp = tempfile.mkdtemp(prefix="hb-")
    rel = os.path.relpath(tmp, ROOT)
    brief = os.path.join(tmp, "brief.txt")
    open(brief, "w", encoding="utf-8").write("心跳判据简报\n")
    os.makedirs(os.path.join(tmp, "N1"), exist_ok=True)
    open(os.path.join(tmp, "N1", "design.md"), "w", encoding="utf-8").write("交付件\n")

    # ① 轮询 3 轮 ⇒ 心跳 ≥3
    stub_all([True, True, True, False])
    beats = []
    p = SimpleNamespace(node="N1", run_dir=rel, brief_file=brief, timeout=10, poll=1,
                        provider="ollama", model="qwen3.8:27b-32k", no_judge=True,
                        precheck_cmd=None, context_dir=None, backend="dsh",
                        dry_run=False, feedback_file=None)
    rc, row = node_runner.run_one_node(p, heartbeat=lambda: beats.append(1))
    cell("① 轮询 3 轮 ⇒ 心跳次数 ≥3（执行期真在被压住）", len(beats) >= 3,
         "心跳=%d 次 ｜ rc=%d verdict=%s" % (len(beats), rc, row.get("verdict")))

    # ①b 心跳回调抛异常不许影响执行
    stub_all([True, False])
    def boom():
        raise RuntimeError("heartbeat down")
    rc2, row2 = node_runner.run_one_node(p, heartbeat=boom)
    cell("①b 心跳回调异常被吞掉，节点照常走完", rc2 in (0, 1) and row2.get("verdict") in ("pass", "fail"),
         "rc=%d verdict=%s" % (rc2, row2.get("verdict")))

    # ② wf_worker.run_node 必须是同步 def
    src = open(os.path.join(ROOT, "tools/flow-sim/wf_worker.py"), encoding="utf-8").read()
    tree = ast.parse(src)
    kind = None
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "run_node":
            kind = "sync" if isinstance(n, ast.FunctionDef) else "async"
    cell("② wf_worker.run_node 是同步 def（async 会让 heartbeat 炸）", kind == "sync", "实际=%s" % kind)

    # ③ 执行期异常 ⇒ exec_error，不整实例 FAILED
    def boom2(*a, **k):
        raise RuntimeError("模拟建会话失败")
    node_runner.create_session = boom2
    import importlib.util
    spec = importlib.util.spec_from_file_location("wf_worker_mod",
                                                  os.path.join(ROOT, "tools/flow-sim/wf_worker.py"))
    try:
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        out = m.run_node({"node": "N1", "run_dir": rel, "brief_file": brief})
        verdict = (out.get("row") or {}).get("verdict")
        cell("③ 建会话失败 ⇒ verdict=exec_error（不抛、不整实例 FAILED）",
             verdict == "exec_error", "verdict=%s rc=%s" % (verdict, out.get("rc")))
    except ModuleNotFoundError:
        cell("③ 建会话失败 ⇒ verdict=exec_error", False, "环境缺 temporalio，无法导入 wf_worker")
    except Exception as e:
        cell("③ 建会话失败 ⇒ verdict=exec_error", False, "抛出未捕获异常：%r" % (e,))

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
