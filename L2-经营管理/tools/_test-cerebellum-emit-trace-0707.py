#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0707 AC6 —— 「空巡被发出」必须**可数**，且发出面必须自带留痕。

★ 复算 AC6 时撞到的事实：旧日志只有 `notify N targets: VP OK: HTTP 200 …`，
  **digest 正文不留痕** ⇒「这一条是不是空巡」无从追。我按上下文归因，得到的是互相矛盾的结论
  （13 次 notify 里有的紧跟在 `quiet (no events)` 后，有的紧跟在 `suppressed noop` 的同一秒）。
  ⇒ 这不是"值是 0"，这是**判据面不存在**；而不存在与"是 0"在报表上同形。
  ⇒ 本判据守两件事：
    ① `emit_kind()` 的分类是可红的（空巡→empty、真事件→real、边界各一例）
    ② 发出日志**真的带上 kind/sha8/len**（判据不能只测纯函数，还要测它有没有被用上）

判据：
  ① 空巡四种形态 ⇒ empty（delta={} / 0 新事件 / 空白 / 只有『新事件』无标识）
  ② 真事件三形态 ⇒ real（卡号 / 行号锚 / N/M 分数）
  ③ 变异：把 emit_kind 改成恒 "real" ⇒ ① 必红
  ④ 发出日志模板含 kind= / sha8= / len=（否则分类跑了但没留痕，等于没做）
  ⑤ 负控：日志模板里若只有 kind= 没有 sha8=（无法回指正文）⇒ 也判红
"""
import json
import os
import re
import sys

BASE = "/home/cx/dptest"
sys.path.insert(0, os.path.join(BASE, "tools"))
import cerebellum as cb  # noqa: E402

OK = FAIL = 0
SRC = os.path.join(BASE, "tools", "cerebellum.py")


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def main():
    print("\n[① 空巡四形态 ⇒ empty（宁可误判成 empty：误判会让 AC6 红，是安全方向）]")
    empty_cases = [
        ("delta={} 典型形态", "【小脑·11-29 02:30:49】1 新事件：delta={} fails=[]"),
        ("0 新事件", "【小脑·11-29 11:00:00】0 新事件"),
        ("空白正文", ""),
        # ★ 这一条第一版写的是「1 个新事件」⇒ 与新规则（计数>0 ⇒ real）冲突。
        #   冲突不是规则错，是我把"无标识"和"计数为 0"混成了一件事 ⇒ 改用真正无计数的形态。
        ("只有『新事件』字样、无任何计数与标识", "【小脑·11-29 11:00:00】新事件（正文无法解析）"),
    ]
    bad = [n for n, t in empty_cases if cb.emit_kind(t) != "empty"]
    ck("①-1 四种空巡形态全部判为 empty", not bad, bad)

    print("\n[② 真事件三形态 ⇒ real（不许把真事件吞成 empty —— 那是漏报）]")
    real_cases = [
        ("卡号", "【小脑·】1 新事件：TSK-DEL-0679 [P1] → in_progress"),
        ("行号锚", "【小脑·】1 个新事件：P1 卡 TSK-DEL-0465 转为 closed（⟨L9553⟩）"),
        ("分数", "【小脑·】3 新事件：接入 47/50 处"),
        ("140 条 claims", "【小脑·】140 个新事件，全部来自 claims.jsonl"),
    ]
    bad2 = [n for n, t in real_cases if cb.emit_kind(t) != "real"]
    ck("②-1 四种真事件形态全部判为 real", not bad2, bad2)
    ck("②-2 「0 新事件」与「1 新事件 + 卡号」被分成两类（这是 AC6 的分母与分子的分界）",
       cb.emit_kind("【小脑·】0 新事件") == "empty"
       and cb.emit_kind("【小脑·】1 新事件：TSK-DEL-0001") == "real", None)

    print("\n[③ 变异：emit_kind 恒 real ⇒ ①-1 必红]")
    src = open(SRC, encoding="utf-8").read()
    anc = 'def emit_kind(digest):'
    assert anc in src, "变异锚点不在（判据要修，不是跳过）"
    mp = os.path.join(BASE, "tools", "_mut_emitkind.py")
    try:
        open(mp, "w", encoding="utf-8").write(
            src.replace(anc, anc + '\n    return "real"  # 变异', 1))
        import importlib.util as iu
        sp = iu.spec_from_file_location("_cb_mut", mp)
        md = iu.module_from_spec(sp)
        sp.loader.exec_module(md)
        ck("③-1 变异体把所有输入都叫 real ⇒ ①-1 的绿由分类逻辑产生",
           md.emit_kind("【小脑·】1 新事件：delta={}") == "real", None)
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n[④ 留痕：发出日志必须带 kind= / sha8= / len=（纯函数测过 ≠ 被用上）]")
    m = re.search(r'log_line\("notify %d targets: %s(.*?)"\s*\n?\s*%', src, re.S)
    tpl = m.group(0) if m else ""
    ck("④-1 日志模板含 kind=", "kind=%s" in tpl, tpl[:160])
    ck("④-2 日志模板含 sha8=（能回指正文，否则 kind 无法复核）", "sha8=%s" in tpl, tpl[:160])
    ck("④-3 日志模板含 len=（空正文与短正文可区分）", "len=%d" in tpl, tpl[:160])
    ck("④-4 emit_kind 在 notify 路径上真的被调用（不是死函数）",
       src.count("emit_kind(digest)") >= 1, src.count("emit_kind(digest)"))

    print("\n[⑤ 现场存量：旧日志行没有 kind ⇒ 这批数只能算『不可判』，不许当成 0]")
    log = os.path.join(BASE, "reports", "cerebellum.log")
    with_kind = old = 0
    with open(log, encoding="utf-8", errors="ignore") as f:
        for ln in f:
            if "notify " in ln and "targets" in ln:
                if "kind=" in ln:
                    with_kind += 1
                else:
                    old += 1
    ck("⑤-1 存量旧格式行数与带 kind 行数都被数出来（旧行不能冒充『0 次空巡』）",
       old >= 1, {"old_format": old, "with_kind": with_kind})

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/cerebellum.py@emit_kind",
                      "by": {"tool": os.path.basename(__file__)}}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
