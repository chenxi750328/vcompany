#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-cost-baseline.py —— 两本账口径必须能被证伪。

一阶「坏实现在哪」
  ① 单价缺失必须 None+reason（不许 0 冒充免费）② 三档加权缺任一档 ⇒ None
  ③ FT 缺失必须落 (无 FT) ⑩ **不许有第二份扫描器**（总裁：这脚本原来就有）
二阶「数对」
  ④ 三档加权手算 ⑤ 电费手算（缺参数 ⇒ None，参数齐 ⇒ = 功率×时长×电价）
  ⑥ 本地 token 照样进 token 账 ⑦ 同 FT 的两条 TASK 合并
三阶「负控」
  ⑧ 空窗口 ⇒ rc=22（未测到 ≠ 0 元 ≠ 全绿）
"""
import importlib.util
import io
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
spec = importlib.util.spec_from_file_location("cb", BASE + "/tools/cost-baseline.py")
cb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cb)
ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


P, _ = cb.load_pricing()
import re

# ① 三档单价
per, _src = cb.price_of(P, "deepseek-flash")
chk("① deepseek-flash 三档单价 {hit:0.02,miss:1.0,out:4.0}",
    per == {"hit": 0.02, "miss": 1.0, "out": 4.0}, "per=%s" % per)

# ② 别名归一（同名不同写 = 一个值答两问）
per2, _ = cb.price_of(P, "DeepSeek-V4.1-Flash-1017")
chk("② 别名归一：DeepSeek-V4.1-Flash-1017 → deepseek-flash 三档",
    per2 == per, "per=%s" % per2)

# ③ 真未知模型 ⇒ None + 理由（不许默认按 0 元算）
per3, why3 = cb.price_of(P, "some-unknown-model-x")
chk("③ 未声明模型 ⇒ None + 理由（禁止估算成免费）", per3 is None and "无此模型" in why3, why3[:40])

# ④ 三档加权手算：1M×0.02 + 1M×1.0 + 1M×4.0 = 5.02
c = cb.money({"hit": 1_000_000, "miss": 1_000_000, "out": 1_000_000}, per)
chk("④ 三档加权手算 ⇒ ¥5.02", abs(c - 5.02) < 1e-9, "cost=%.6f" % c)

# ⑤ 缺一档 ⇒ None
chk("⑤ 缺 out 单价 ⇒ 金额 None（不许把缺档当 0）",
    cb.money({"hit": 1, "miss": 1, "out": 1}, {"hit": 0.02, "miss": 1.0}) is None, "ok")

# ⑥ 电费：缺参数 ⇒ None + 点名缺哪个
e1, why1 = cb.electricity({"models": {"qwen3.8:27b-local": {"kind": "local"}}},
                          "qwen3.8:27b-local", 1_000_000)
chk("⑥ 电费参数缺失 ⇒ None 且点名缺 gpu_watts",
    e1 is None and "gpu_watts" in why1, why1[:60])

# ⑦ 电费手算：1e6 token @50 tok/s = 20000s = 5.5556h ×300W = 1.6667kWh ×0.6 = ¥1.0000
E = {"models": {"qwen3.8:27b-local": {"kind": "local", "electricity": {
    "gpu_watts": 300, "cny_per_kwh": 0.6,
    "prefill_tokens_per_sec": 1000, "decode_tokens_per_sec": 50}}}}
e2, _ = cb.electricity(E, "qwen3.8:27b-local", {"hit": 0, "miss": 0, "out": 1_000_000})
chk("⑦ 电费手算 ⇒ ¥1.0000（输出 1M @50 tok/s = 5.556h ×300W ×0.6）", e2 is not None and abs(e2 - 1.0) < 1e-3,
    "e=%.4f" % (e2 if e2 is not None else -1))

# ⑧ 本地 token 照样进 token 账 + ⑨ FT 归并 + (无 FT) 隔离
stat = {
    ("2026-11-30", "陈小九", "DP", "TSK-DEL-0001"): {"req": 2, "turns": 1, "hit": 1000, "miss": 100, "out": 10},
    ("2026-11-30", "陈小九", "DP", "TSK-DEL-0002"): {"req": 3, "turns": 2, "hit": 2000, "miss": 200, "out": 20},
    ("2026-11-30", "(未登记)", "?", "[调度唤醒]"): {"req": 1, "turns": 1, "hit": 500, "miss": 50, "out": 5},
}
titles = {"TSK-DEL-0001": "FT-ALPHA 需求一", "TSK-DEL-0002": "FT-ALPHA 需求二"}
by = cb.aggregate(stat, titles, re)
ft = [b for k, b in by["ft"].items() if k == "FT-ALPHA"][0]
chk("⑧ 同 FT 两条 TASK 合并 ⇒ hit=3000 miss=300 out=30 (本地/API 都计)",
    (ft["hit"], ft["miss"], ft["out"]) == (3000, 300, 30), "%s" % {k: ft[k] for k in ("hit", "miss", "out")})
chk("⑨ 未归属轮落 (无 FT)，不并入真 FT",
    "(无 FT)" in by["ft"] and by["ft"]["(无 FT)"]["req"] == 1, "ft 键=%s" % list(by["ft"]))
tot = cb.totals(stat)
chk("⑨b 合计 token = 命中+输入+输出（本地不免计）",
    tot["hit"] + tot["miss"] + tot["out"] == 3885,
    "%d" % (tot["hit"] + tot["miss"] + tot["out"]))

# ⑩ 复用判据：本件不许自带第二份会话日志解析器（总裁 2026-11-30：「这脚本原来就有为何又重写啊」）
src = io.open(BASE + "/tools/cost-baseline.py", encoding="utf-8").read()
chk("⑩ 无第二份扫描器：源码不含 zstd 解压 / sessions 通配，且 import usage-attrib",
    ("zstd -dc" not in src) and ("session*.jsonl" not in src) and ("usage-attrib.py" in src),
    "len(src)=%d" % len(src))

# ⑪ 三阶负控：空窗口 rc=22（in-process 打桩，不去真扫 79 个会话）
import contextlib
_real = cb.scanner
class _Empty:
    @staticmethod
    def scan(*a, **k):
        return {}
    @staticmethod
    def clones():
        return {}
cb.scanner = lambda: _Empty
_old = sys.argv
sys.argv = ["cost-baseline.py", "--from", "1999-01-01", "--to", "1999-01-02"]
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = cb.main()
sys.argv = _old
cb.scanner = _real
chk("⑪ 空窗口 ⇒ rc=22（未测到 ≠ 0 元 ≠ 全绿）", rc == 22,
    "rc=%d｜%s" % (rc, buf.getvalue().strip()[:50]))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
