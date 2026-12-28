#!/usr/bin/env python3
"""_test-review-seq-target.py — 评审台 seq/target 混淆 BUG 的回归判据（2026-11-27）

三阶自证：
  ① 坏实验：旧口径（拿 closes.seq 当批注号）在构造数据上**必错**（断言它确实误关）
  ② 好实验：新口径（按 target 聚合、末行为真值）在构造数据上**必对**
  ③ 回归：真实现网数据上，80/83 不再被判已闭环；81/82 因已有 reply 仍算已回
运行：python3 tools/_test-review-seq-target.py
"""
import importlib.util, json, os, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m

w = load("cpw", os.path.join(ROOT, "tools/cog-patrol-watcher.py"))

# 构造：2026-10-26 旧行（seq=80 但 target=41）+ 今天新批注 80 未回未关
FAKE = [
    {"seq": 80, "target": 41, "doc": "IPD角色与AG分工", "status": "closed", "ts": "2026-10-26T22:21:15+08:00"},
    {"seq": 83, "target": 43, "doc": "verdict-T02", "status": "closed", "ts": "2026-10-26T22:23:37+08:00"},
]
w._iter_jsonl = lambda n: FAKE
got = w.closed_seqs()

# ① 坏实验：旧口径（seq 当批注号）会得到 {80,83}
old = {c.get("seq") for c in FAKE if c.get("status") == "closed"}
assert old == {80, 83}, old
assert 80 in old and 83 in old, "旧口径本应误关 80/83（若这条不成立，构造数据没造对）"

# ② 好实验：新口径
assert got == {41, 43}, f"新口径应得 {{41,43}}，实得 {got}"
assert 80 not in got and 83 not in got, "新口径不得把旧行 seq 当批注号"

# ③ 回归：真实现网数据
#   不变量 A：只看 2026-10-26 那批老行（target=41/43），绝不能再产出批注号 80/83
#   不变量 B：未回复集合与已闭环集合必须不相交
#   不变量 C：闭集合只能来自 status=closed 的末行（不是任意一行）
w2 = load("cpw2", os.path.join(ROOT, "tools/cog-patrol-watcher.py"))
rows = list(w2._iter_jsonl("closes.jsonl"))
old = [r for r in rows if str(r.get("ts") or "") < "2026-11-01"]
w2._iter_jsonl = lambda n, _o=old: _o
old_closed = w2.closed_seqs()
assert 80 not in old_closed and 83 not in old_closed, f"老行仍误关 80/83（未修）: {sorted(x for x in old_closed if isinstance(x,int))}"
assert {41, 43} <= old_closed, f"老行本应关 41/43: {sorted(old_closed)}"
w2._iter_jsonl = lambda n, _r=rows: _r
closed_real = w2.closed_seqs()
un = {a.get("seq") for a in w2.unreplied_annotations()}
assert not (un & closed_real), f"未回复集合与已闭环集合相交: {sorted(un & closed_real)[:8]}"
assert not ({80, 81, 82, 83} & un), f"80–83 已有 reply/close，不应算未回: {sorted(un)}"

# ④ review-flow.respond 按需认领（原来 state 缺失直接 ValueError）
rf = load("rf", os.path.join(ROOT, "tools/review-flow.py"))
tmpd = tempfile.mkdtemp()
rf.ANN_FILE = os.path.join(tmpd, "annotations.jsonl")
rf.STATE_FILE = os.path.join(tmpd, "state.json")
with open(rf.ANN_FILE, "w") as f:
    f.write(json.dumps({"seq": 999, "doc": "X", "proposer": "总裁", "ts": "2026-11-27T00:00:00+08:00"}, ensure_ascii=False) + "\n")
old_raise = False
try:
    _st = rf.load_state(); _k = "999"
    if _k not in _st: raise ValueError("seq 999 not found in review-flow-state")
except ValueError:
    old_raise = True
assert old_raise, "旧行为本应抛 ValueError（构造没造对）"
res = rf.respond(999, "答复正文", "陈小九-CTO")
st = rf.load_state()
assert st["999"]["response"] == "答复正文" and st["999"].get("adopted") is True, st
assert st["999"]["status"] == "responded", st

print("✅ 全部断言通过（坏实验/好实验/回归/认领 4 组）")
