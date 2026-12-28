#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""三阶自证：真交付件必绿 / 结构被破坏必红 / 判据失能后同一坏件翻绿。"""
import copy, importlib.util as u, json, os, re, shutil, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
spec = u.spec_from_file_location("cn", os.path.join(ROOT, "tools/flow-sim/check-node.py"))
cn = u.module_from_spec(spec); spec.loader.exec_module(cn)
RULES = json.load(open(os.path.join(ROOT, "data/workflow/sim/node_rules_structural.json"), encoding="utf-8"))["N1"]
REAL = open(os.path.join(ROOT, "data/workflow/sim/live/live-20261202-161906/N1/design.md"), encoding="utf-8").read()
TMPL = open(os.path.join(ROOT, "data/workflow/sim/deliv/N1-1796199314509-1/design.md"), encoding="utf-8").read()

def judge(body):
    lines, secs = cn.sections(body); bad = []
    for r in RULES:
        ok, _ = cn.run_rule(lines, secs, r)
        if not ok: bad.append(r["id"])
    return bad

fails = []
def ck(n, c):
    print(("  ✓ " if c else "  ✗ ") + n); 
    if not c: fails.append(n)

print("二阶：两份**形态完全不同**的真实交付件都必须绿（不许绑模板）")
ck("真 SUBAG 交付件(23 小节, 标题带编号) ⇒ 绿", judge(REAL) == [])
ck("旧模拟模板件 ⇒ 红（它没写清入参/出参，本来就薄）", judge(TMPL) != [])

print("\n一阶：结构被破坏必须红")
def strip_sec(b, rx):
    """删掉标题含 rx 的二级/三级小节（到下一个同级或更高级标题前）"""
    out, skipping, lvl = [], False, 0
    for ln in b.split("\n"):
        m = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if m:
            level = len(m.group(1))
            if rx in m.group(2):
                skipping, lvl = True, level; continue
            if skipping and level <= lvl:
                skipping = False
        if not skipping: out.append(ln)
    return "\n".join(out)
ck("删掉「接口清单」整节 ⇒ iface_section 红", "iface_section" in judge(strip_sec(REAL, "接口清单")))
ck("删掉「失败码表」整节 ⇒ failcode_table 红", "failcode_table" in judge(strip_sec(REAL, "失败码")))
ck("把 E_ 码全换掉 ⇒ failcode_codes 红", "failcode_codes" in judge(REAL.replace("E_", "X_")))
ck("接口节里抽掉『出参』字样 ⇒ iface_section 红", "iface_section" in judge(REAL.replace("出参", "输出")))

print("\n三阶：把 codes 判据失能，同一坏件必须翻绿")
orig = cn.run_rule
def mutant(lines, secs, rule):
    if rule.get("kind") == "codes": return True, "已失能"
    return orig(lines, secs, rule)
cn.run_rule = mutant
ck("失能 codes 后，E_→X_ 的坏件不再报 failcode_codes", "failcode_codes" not in judge(REAL.replace("E_", "X_")))
ck("失能 codes 后，其它坏件仍红", "iface_section" in judge(strip_sec(REAL, "接口清单")))
cn.run_rule = orig

print(f"\n结果：失败 {len(fails)} 条"); sys.exit(1 if fails else 0)
