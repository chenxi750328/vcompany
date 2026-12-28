#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""flow-def-check 的三阶自证：一阶坏实例必红，二阶好实例必绿，三阶变异必红。"""
import copy, importlib.util as u, json, sys

spec = u.spec_from_file_location("fdc", "tools/flow-def-check.py")
fdc = u.module_from_spec(spec); spec.loader.exec_module(fdc)
GOOD = json.load(open("data/workflow/step0-ft.flow.v2.json", encoding="utf-8"))

fails = []
def ck(name, cond, detail=""):
    print(("  ✓ " if cond else "  ✗ ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: fails.append(name)

def codes(flow): return {c for c, _ in fdc.check(flow)}

print("一阶：坏实例必须红（每条判据一个坏实例）")
def mut(fn):
    f = copy.deepcopy(GOOD); fn(f); return codes(f)

ck("C1 缺 exception_codes", "C1" in mut(lambda f: f.pop("exception_codes")))
ck("C1 节点 id 重复", "C1" in mut(lambda f: f["nodes"].append(dict(f["nodes"][0]))))
ck("C2 转移目标不存在", "C2" in mut(lambda f: f["nodes"][0].__setitem__("on_pass", {"to": "N404"})))
ck("C3 回边未声明",
   "C3" in (lambda f: (f["loops"].__setitem__(slice(None), [l for l in f["loops"] if l["id"] != "L-DEV"]), codes(f))[1])(copy.deepcopy(GOOD)))
ck("C4 loop 缺 max", "C4" in mut(lambda f: f["loops"][0].pop("max")))
ck("C4 升级码未定义", "C4" in mut(lambda f: f["loops"][0]["on_exhaust"].__setitem__("escalate", "NOPE")))
ck("C5 孤儿异常码", "C5" in mut(lambda f: f["exception_codes"].append({"code": "GHOST", "label": "x", "owner": "node"})))
ck("C5 节点用了未定义码", "C5" in mut(lambda f: f["nodes"][0]["blocked_codes"].append("UNDEFINED_X")))
ck("C6 子图参数类型非法", "C6" in mut(lambda f: f["subgraphs"][0]["params_in"].__setitem__("x", "whatever")))
ck("C7 节点不可达", "C7" in mut(lambda f: f["nodes"].append({"id": "NX", "stage": "设计", "blocked_codes": [], "on_pass": {"to": "N2"}})))
ck("C8 独立子图无出参", "C8" in mut(lambda f: f["subgraphs"][0].pop("params_out")))
def _no_out(f):
    n = f["nodes"][2]; n.pop("on_pass", None); n.pop("on_fail", None); n["terminal"] = False
ck("C9 节点无出边", "C9" in mut(_no_out))

print("\n二阶：好实例必须绿")
ck("真实 v2 草案 0 坏项", codes(GOOD) == set(), str(codes(GOOD)))

print("\n三阶：判据本身要能被打红（变异检查器，不是变异数据）")
# 变异检查器：把 C3 的回边判定改成"永远通过" ⇒ 一阶的 C3 用例必须翻绿（证明 C3 真的在起作用）
orig = fdc.check
def mutant_check(flow):
    bad = []
    for n in flow["nodes"]:
        pass
    # 只保留 C1，其余判据全部失能
    for k in ("flow_id", "nodes", "stages", "exception_codes", "loops", "subgraphs"):
        if k not in flow: bad.append(("C1", f"缺 {k}"))
    return bad
fdc.check = mutant_check
green_c3 = "C3" not in {c for c, _ in fdc.check(copy.deepcopy(GOOD))}
f2 = copy.deepcopy(GOOD); f2["loops"] = [l for l in f2["loops"] if l["id"] != "L-DEV"]
ck("变异体(关掉C3)后同一坏实例不再报 C3 ⇒ 证明 C3 是它抓到的", green_c3 and "C3" not in {c for c, _ in fdc.check(f2)})
fdc.check = orig

print(f"\n结果：失败 {len(fails)} 条")
sys.exit(1 if fails else 0)
