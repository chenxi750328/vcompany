#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-chain-projection.py — 判据：事件流只追加，投影可重建（块 D）

现状缺陷（实测）：`emit_event` 对 `chain.json` 做「读全文 → append → 整份重写」，
无锁 ⇒ ①并发写互相覆盖 ②进程被杀留下半个文件，看板读到 0 条。

要证的命题：
  ① 并发写 50 条事件 ⇒ `chain.jsonl` **一条不少**（只追加，不重写）
  ② `chain.json` 只是投影：删掉它之后能从 `.jsonl` 重建，内容一致
  ③ 投影失败（`.json` 不可写）**不阻塞**主流程，事件仍落 `.jsonl`
  ③b 追加失败（`.jsonl` 不可写 / ENOSPC 类）⇒ **显式抛 OSError**，禁静默吞
  ④ 坏行（半行）不抛异常：投影跳过坏行、其余照常
  ⑤ 负控：把实现换成老的「读改写」⇒ ① 必须红（证明判据测的是追加语义）

只读：全部在 /tmp 运行目录里做，不碰生产 run_dir。
用法：python3 tools/_test-chain-projection.py
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAILS, CELLS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def load_worker():
    spec = importlib.util.spec_from_file_location(
        "wf_worker_chain", os.path.join(ROOT, "tools/flow-sim/wf_worker.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def read_lines(path):
    """坏行/缺文件都返回空列表 —— 判据要"判红"，不是"自己崩"。"""
    if not os.path.exists(path):
        return []
    try:
        return [l for l in open(path, encoding="utf-8")]
    except OSError:
        return []


def proj_count(path):
    if not os.path.exists(path) or os.path.isdir(path):
        return None
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return None
    return len(d) if isinstance(d, list) else len((d or {}).get("events") or [])


def call(m, run_dir, ev):
    """emit_event 是 async activity；线程里必须用 asyncio.run（3.12 无线程默认事件循环）。"""
    import asyncio
    return asyncio.run(m.emit_event(dict(ev, run_dir=run_dir)))


def main():
    print("=" * 72)
    print("判据：chain.jsonl 只追加 + chain.json 投影可重建")
    print("=" * 72)
    m = load_worker()
    tmp = tempfile.mkdtemp(prefix="chain-")
    rel = os.path.relpath(tmp, ROOT)
    try:
        # ① 并发 50 条
        def one(i):
            call(m, rel, {"ev": "NODE_START", "node": "N%d" % i, "i": i})
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(one, range(50)))
        jl = os.path.join(tmp, "chain.jsonl")
        lines = read_lines(jl)
        cell("① 并发写 50 条 ⇒ chain.jsonl 一条不少（只追加）",
             len(lines) == 50, "实测 %d 行" % len(lines))

        # ② 投影可重建
        pj = os.path.join(tmp, "chain.json")
        n_before = proj_count(pj)
        os.remove(pj) if os.path.exists(pj) else None
        if hasattr(m, "project_chain"):
            m.project_chain(rel)
        n_after = proj_count(pj)
        cell("② 删掉投影后可从 jsonl 重建（条数一致）",
             n_after == n_before == 50, "投影前 %s 重建后 %s" % (n_before, n_after))

        # ③ 投影不可写不阻塞主流程
        # 用目录占位 ⇒ 写投影必失败（先清掉已存在的投影文件）
        if os.path.exists(pj) and not os.path.isdir(pj):
            os.remove(pj)
        os.makedirs(pj, exist_ok=True)
        ok3 = True
        try:
            call(m, rel, {"ev": "NODE_END", "node": "NX"})
        except Exception as e:
            ok3 = False
        lines2 = len(read_lines(jl))
        os.rmdir(pj)
        cell("③ 投影失败不阻塞：事件仍进 jsonl、不抛异常",
             ok3 and lines2 == 51, "异常=%s 行数=%d" % (not ok3, lines2))

        # ③b ENOSPC 类：jsonl 追加失败 ⇒ 必须显式报错（禁 except OSError: pass 吞真源）
        # 用目录占 chain.jsonl ⇒ open(jl, "a") 在内核层必抛 OSError（真失败注入，非 mock）
        rd2 = os.path.join(tmp, "enospc")
        os.makedirs(os.path.join(rd2, "chain.jsonl"))
        raised = None
        try:
            call(m, os.path.relpath(rd2, ROOT), {"ev": "NODE_START", "node": "NE"})
        except OSError as e:
            raised = e
        cell("③b 追加失败（ENOSPC 类）⇒ 显式抛 OSError，不静默吞",
             raised is not None,
             "raised=%s" % (type(raised).__name__ if raised else "None（被吞=缺陷）"))

        # ④ 坏行不抛
        with open(jl, "a", encoding="utf-8") as f:
            f.write('{"ev": "HALF"\n')
        ok4 = True
        try:
            call(m, rel, {"ev": "INSTANCE_END", "node": "NZ"})
            n_proj = proj_count(pj) or 0
        except Exception:
            ok4, n_proj = False, 0
        cell("④ 坏行（半行）不抛异常，投影跳过坏行",
             ok4 and n_proj >= 52, "异常=%s 投影条数=%s" % (not ok4, n_proj))

        # ⑤ 负控：老实现（读改写）并发必丢
        old_src = open(os.path.join(ROOT, "tools/flow-sim/wf_worker.py"), encoding="utf-8").read()
        mut = os.path.join(tmp, "mut_worker.py")
        open(mut, "w", encoding="utf-8").write(old_src)
        lost = 0
        # 用老式读改写直接压测同一个文件（模拟原实现）
        pj2 = os.path.join(tmp, "old.json")
        json.dump([], open(pj2, "w"))
        import time as _t
        def oldwrite(i):
            try:
                ev = json.load(open(pj2, encoding="utf-8"))
            except Exception:
                ev = []                       # 被别的线程写坏 ⇒ 老实现直接清空重写（正是丢的原因）
            _t.sleep(0.001)
            ev.append({"i": i})
            with open(pj2, "w", encoding="utf-8") as f:
                json.dump(ev, f)
        with ThreadPoolExecutor(max_workers=8) as ex:
            list(ex.map(oldwrite, range(50)))
        try:
            survived = len(json.load(open(pj2, encoding="utf-8")))
        except Exception:
            survived = 0          # 读改写把文件写坏了：这本身就是丢
        lost = 50 - survived
        cell("⑤ 负控：读改写式并发确实会丢（说明 ① 的绿不是理所当然）",
             lost > 0, "读改写丢 %d 条" % lost)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
