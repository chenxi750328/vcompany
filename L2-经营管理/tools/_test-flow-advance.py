#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：flow-advance.py（workflow 执行器的纯函数 + 词表缺口报表）。

三阶自证（R-20261211）：
 一阶「坏实现会红」：非法阶段名、模板外、终态卡混入 —— 全部必须有对应断言
 二阶「好实现会绿」：WO-FIX 全链 5 阶段每步都给出确定动作
 三阶「反向」：未登记的中文 stage 必须判"不可判"而不是猜一个阶段
"""
import importlib.util, json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "flow-advance.py")
_fail = []
_n = 0


def check(name, cond, detail=""):
    global _n
    _n += 1
    print("  %s %s  %s" % ("✅" if cond else "❌", name, detail if not cond else detail))
    if not cond:
        _fail.append(name)


def load():
    spec = importlib.util.spec_from_file_location("fa", TOOL)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    fa = load()
    tpls = fa.load_templates()
    aliases = fa.load_aliases()
    wo = tpls["WO-FIX"]
    print("[一] 纯函数 next_actions：全链正例")
    for i, st in enumerate(wo["stages"]):
        acts, why = fa.next_actions(wo, st, {}, True, True, "chenzhengfei")
        want = "CLOSE" if i + 1 == len(wo["stages"]) else "DISPATCH"
        check("①-%d %s 证据齐+已核验 ⇒ %s" % (i + 1, st, want), acts == [want], str(acts))
    print("[二] 负控：必须红")
    acts, why = fa.next_actions(wo, "不存在的阶段", {}, True, True, "chenzhengfei")
    check("②-1 非法阶段名 ⇒ BLOCK（不猜）", acts == ["BLOCK"] and "不可判" in why, str(acts) + why)
    acts, why = fa.next_actions(wo, "FIX", {}, True, True, "")
    check("②-2 无 owner ⇒ BLOCK", acts == ["BLOCK"] and "owner" in why, str(acts) + why)
    acts, why = fa.next_actions(wo, "FIX", {}, False, True, "chenzhengfei")
    check("②-3 无证据 ⇒ REQUEST_EV（不是 DISPATCH）", acts == ["REQUEST_EV"], str(acts))
    acts, why = fa.next_actions(wo, "FIX", {}, True, False, "chenzhengfei")
    check("②-4 无第二席核验 ⇒ VERIFY（不是 CLOSE/DISPATCH）", acts == ["VERIFY"], str(acts))
    print("[三] 别名表：中文 stage 可映射；**未登记的中文词不得被猜**")
    check("③-1 修复→FIX", fa.stage_of(wo, "修复", "open", "WO-FIX", aliases) == "FIX",
          str(fa.stage_of(wo, "修复", "open", "WO-FIX", aliases)))
    check("③-2 未登记中文词 ⇒ None（不猜）", fa.stage_of(wo, "随便写的阶段", "open", "WO-FIX", aliases) is None,
          str(fa.stage_of(wo, "随便写的阶段", "open", "WO-FIX", aliases)))
    check("③-3 别名不跨模板借用（GOV-CHANGE 的词不给 WO-FIX 用）",
          fa.stage_of(wo, "提案", "open", "WO-FIX", aliases) is None)
    print("[四] 报表一致性：--gaps 的缺口数 = --dry-run 里 BLOCK 的阶段不可判数")
    j = subprocess.run([sys.executable, TOOL, "--json", "--limit", "99999"],
                       capture_output=True, text=True)
    rows = json.loads(j.stdout) if j.stdout.strip().startswith("[") else []
    blocks = [r for r in rows if "BLOCK" in (r.get("actions") or []) and "阶段不可判" in (r.get("why") or "")]
    g = subprocess.run([sys.executable, TOOL, "--gaps"], capture_output=True, text=True)
    num = None
    for line in (g.stdout or "").splitlines():
        if "未关且判不出阶段的卡" in line:
            num = int("".join(ch for ch in line.split("：")[-1] if ch.isdigit()))
    check("④-1 两处缺口数一致", num == len(blocks), "gaps=%r blocks=%d" % (num, len(blocks)))
    check("④-2 终态卡不参与推进判断（closed 不得出现在输出）",
          not any(str(r.get("status") or "").lower() == "closed" for r in rows),
          "含 closed 的行数=%d" % sum(1 for r in rows if str(r.get("status")).lower() == "closed"))
    check("④-3 每条结论都带理由（无空 why）", all(str(r.get("why") or "").strip() for r in rows),
          "空 why 行数=%d" % sum(1 for r in rows if not str(r.get("why") or "").strip()))
    print("\n合计 %d 条断言，失败 %d 条" % (_n, len(_fail)))
    if _fail:
        for f in _fail:
            print("  ❌", f)
    return 0 if not _fail else 1


if __name__ == "__main__":
    sys.exit(main())
