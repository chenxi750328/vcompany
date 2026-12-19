#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-flow-consistency.py —— FLOW 一致性判据必须能红。

三阶自证（R-20261211 要求）：
  一阶「坏实现必红」：把视图改坏（实例数/未挂数/母卡/阶段链）⇒ 必须报对应 kind
  二阶「修好必绿」：真视图 ⇒ 只剩真缺陷（当前 1 条 SIMPLE 阶段链缺口）
  三阶「负控不红」：视图缺失 ⇒ rc=22（**不许当绿**），且不等于 0/3
"""
import copy
import importlib.util
import json
import os
import sys
import tempfile

BASE = "/home/cx/dptest"
spec = importlib.util.spec_from_file_location("fc", BASE + "/tools/flow-consistency.py")
fc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fc)
ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


def run(view):
    """把视图写到临时件再判（判据只吃 --view，重算走真台账）。"""
    fd, p = tempfile.mkstemp(suffix=".json")
    os.close(fd)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(view, f, ensure_ascii=False)
    try:
        return fc.check(p)
    finally:
        os.unlink(p)


real = json.load(open(fc.VIEW, encoding="utf-8"))

# 一阶 ① 实例数少一个 ⇒ FLOW_COUNT_STALE
v = copy.deepcopy(real)
v["instances"] = v["instances"][:-1]
r = run(v)
chk("① 视图少 1 个实例 ⇒ FLOW_COUNT_STALE",
    any(x["kind"] == "FLOW_COUNT_STALE" for x in r["findings"]),
    str([x["kind"] for x in r["findings"]]))

# 一阶 ② 未挂数改掉 ⇒ UNATTACHED_MISMATCH
v = copy.deepcopy(real)
v["coverage"]["n_unattached"] = 587
r = run(v)
chk("② 未挂数被改成 587 ⇒ UNATTACHED_MISMATCH（口径必须与台账相等）",
    any(x["kind"] == "UNATTACHED_MISMATCH" for x in r["findings"]),
    str([x["kind"] for x in r["findings"]][:3]))

# 一阶 ③ 母卡清空 ⇒ NO_MAIN_TASK
v = copy.deepcopy(real)
v["instances"][0]["main_task"] = ""
r = run(v)
chk("③ 母卡清空 ⇒ NO_MAIN_TASK",
    any(x["kind"] == "NO_MAIN_TASK" for x in r["findings"]),
    str([x["kind"] for x in r["findings"]][:3]))

# 一阶 ④ 母卡不在成员里 ⇒ MAIN_NOT_MEMBER
v = copy.deepcopy(real)
i0 = v["instances"][0]
i0["members"] = [m for m in i0["members"] if m["task_id"] != i0["main_task"]]
r = run(v)
chk("④ 母卡不在本实例成员里 ⇒ MAIN_NOT_MEMBER",
    any(x["kind"] == "MAIN_NOT_MEMBER" for x in r["findings"]),
    str([x["kind"] for x in r["findings"]][:3]))

# 一阶 ⑤ 阶段链清空 ⇒ NO_STAGE_CHAIN
v = copy.deepcopy(real)
v["instances"][0]["stages"] = []
r = run(v)
chk("⑤ 阶段链清空 ⇒ NO_STAGE_CHAIN",
    any(x["kind"] == "NO_STAGE_CHAIN" for x in r["findings"]),
    str([x["kind"] for x in r["findings"]][:3]))

# 三阶 ⑥ 视图不存在 ⇒ rc=22（不许当绿，也不许当成"有发现"）
missing = os.path.join(tempfile.mkdtemp(), "nope.json")
r = fc.check(missing)
chk("⑥ 视图缺失 ⇒ rc=22（未测到 ≠ 绿 ≠ 红）", r["rc"] == 22, "rc=%s｜%s" % (r["rc"], r["why"][:60]))

# 二阶 ⑦ 真视图：J1/J2/J3 必须全绿（只剩 J4 的 SIMPLE 缺口这条真缺陷）
r = run(real)
kinds = {x["kind"] for x in r["findings"]}
chk("⑦ 真视图：实例数/未挂数/母卡三类不得有发现",
    not ({"FLOW_COUNT_STALE", "UNATTACHED_MISMATCH", "NO_MAIN_TASK",
          "MAIN_NOT_MEMBER", "MAIN_ROLE_WRONG"} & kinds),
    "kinds=%s" % sorted(kinds))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
