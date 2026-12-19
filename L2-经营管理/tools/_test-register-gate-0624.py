#!/usr/bin/env python3
"""TSK-DEL-0624 回归判据：task-register 建单入口门禁（A）+ 名称提示（B）。

VP 2026-11-27 turn 515 裁定：
  A：dispatcher 无法解析为编制表 ag_id ⇒ 建单非零退出 + **不写台账行** + 提示 --dispatcher <ag_id>。
     口径（VP）：一个字段如果在 T0 允许任意字符串、在 T1 要求严格解析，那它不是门，是定时炸弹。
  B：中文名命中**只提示、不静默采用** —— names 源自 dsh_title（可变）⇒ 别名只能是提示，不能是门。
     提示条目：dsh_title 派生 names ∪ 显式 _DISPATCHER_NAME_HINTS（补裸「陈小九→main」洞）。

判据自带反例（R-20261211 三阶自证之「坏实现会被误判」反例见 G4/G5/G6）。
自测：python3 tools/_test-register-gate-0624.py   （全绿 ⇒ exit 0）
"""
import importlib.util
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PASS = 0
FAIL = 0


def ok(cond, name, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name}  ({detail})")


def load_mod(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def payload(dispatcher, extra=None):
    d = {
        "category": "DEL",
        "title": "入口门禁自测（dispatcher 反例，不应落账）",
        "dedup_key": "gate-test-0624-%s" % dispatcher,
        "origin": "president",
        "channel": "TSK-DEL-0624 自测",
        "dispatcher": dispatcher,
        "owner_seat": "chenzhengfei",
        "stage": "开发",
        "acceptance_criteria": "门禁自测反例：仅用于验证 dispatcher 入口门禁行为（不少于十字）",
        "severity": "P3",
    }
    if extra:
        d.update(extra)
    return d


def main():
    m = load_mod(os.path.join(HERE, "task-register.py"), "reg_0624_gate")

    print("== G1（TC-1，VP 反例A）：dispatcher=陈小九 ⇒ 拒 + 提示 main")
    errs, _ = m.validate(payload("陈小九"))
    joined = " ".join(errs)
    ok("陈小九" in joined and "对应 ag_id 是 main" in joined, "G1a 命中提示 main", joined)
    # 11-27 修：原断言「--dispatcher main」已过期 —— 陈方弦 20:09 裁定「报错必须给一条真的能跑的路径」，
    # 文案改为 --json 字段改法（本工具没有 --dispatcher 参数）。断言随之对齐能跑的改法。
    ok('把 --json 里的 "dispatcher" 字段改成 "main"' in joined,
       "G1b 给出能跑的改法（--json 字段改法）", joined)
    ok("已记为" not in joined and "已签" not in joined, "G1c 无采用语义", joined)

    print("== G2（TC-2，VP 反例B/C）：dispatcher='' 与 巡查 ⇒ 拒")
    errs, _ = m.validate(payload(""))
    ok(any("占位符" in e for e in errs), "G2a 空值占位符拒", " ".join(errs))
    errs, _ = m.validate(payload("巡查"))
    joined = " ".join(errs)
    ok("不是有效 ag_id" in joined, "G2b 巡查拒 + 列有效 ag_id", joined)

    print("== G3（TC-3）：dispatcher=陈小九-VP（names 派生名）⇒ 提示 main，不静默采用")
    errs, _ = m.validate(payload("陈小九-VP"))
    joined = " ".join(errs)
    ok("对应 ag_id 是 main" in joined, "G3 提示指向 main", joined)
    ok("已记为" not in joined, "G3 无采用语义", joined)

    print("== G4（TC-5）：编制表不可读 ⇒ 拒单（变严不变松）")
    real = m._registry_ags
    try:
        m._registry_ags = lambda: (set(), {})
        errs, _ = m.validate(payload("main"))
        ok(any("编制表" in e and "不可读" in e for e in errs), "G4a main 也拒（门禁优先）", " ".join(errs))
        errs, _ = m.validate(payload("陈小九"))
        ok(any("编制表" in e and "不可读" in e for e in errs), "G4b 名字也拒（不靠猜）", " ".join(errs))
    finally:
        m._registry_ags = real

    print("== G5（A 设计）：dispatcher 与 dispatcher_ag 双写且不一致 ⇒ 拒（签名归属唯一）")
    errs, _ = m.validate(payload("main", {"dispatcher_ag": "DP"}))
    ok(any("不一致" in e for e in errs), "G5 双身份字段不一致拒", " ".join(errs))

    print("== G6（语义固化）：dispatcher=陈小九 + dispatcher_ag=main ⇒ 门禁放行（显式字段已解析）")
    errs, _ = m.validate(payload("陈小九", {"dispatcher_ag": "main"}))
    ok(not any("dispatcher=" in e or "dispatcher 入口" in e or "占位符" in e for e in errs),
       "G6 显式 ag_id 在场 ⇒ 不按名字拒", " ".join(errs))

    print("== G7（e2e）：子进程走生产台账 ⇒ 拒单不写行（反例复现路径）")
    reg = os.path.join(ROOT, "data", "task-registry.jsonl")
    before = sum(1 for _ in open(reg, encoding="utf-8"))
    for disp in ("陈小九", "巡查"):
        p = subprocess.run([sys.executable, os.path.join(HERE, "task-register.py"),
                            "--json", json.dumps(payload(disp), ensure_ascii=False)],
                           capture_output=True, text=True, cwd=ROOT)
        after = sum(1 for _ in open(reg, encoding="utf-8"))
        ok(p.returncode != 0 and '"success": false' in p.stdout, f"G7 rc!=0 ({disp})",
           f"rc={p.returncode} out={p.stdout[:120]}")
        ok(before == after, f"G7 台账行数不变 ({disp})", f"{before}->{after}")
    ok(before == after, "G7 收尾行数=基线", f"{before}->{after}")

    print("== G8（B 接线）：autosign 对名字命中 ⇒ 不签 + 原因带 hint（fail-closed）")
    agr, why = m.autosign_dispatcher(payload("陈小九"))
    ok(agr is None and "hint: main" in why, "G8a 不签且原因带 hint: main", str(why))
    ag, how = m._resolve_dispatcher_ag({"dispatcher": "陈小九"}, m._registry_ags()[0], m._registry_ags()[1])
    ok(ag == "unresolved" and how == "name_hint:main", "G8b resolver 契约 2 元组 + name_hint", f"{ag},{how}")
    ag, how = m._resolve_dispatcher_ag({"dispatcher": "main"}, m._registry_ags()[0], m._registry_ags()[1])
    ok(ag == "main" and how == "dispatcher_field", "G8c 有效 id 正常解析", f"{ag},{how}")

    print("== G9（B 反例，VP 2026-11-27：改 dsh_title 后再解析同一串中文名 ⇒ 解析结果必须不变）")
    ids, names_real = m._registry_ags()
    # 状态1 = dsh_title 现状（names 含派生条目）；状态2 = dsh_title 被改 ⇒ dsh_title 派生 names 全部消失。
    a1, h1 = m._resolve_dispatcher_ag({"dispatcher": "陈小九"}, ids, names_real)
    a2, h2 = m._resolve_dispatcher_ag({"dispatcher": "陈小九"}, ids, {})
    ok((a1, h1) == (a2, h2) and (a1, h1) == ("unresolved", "name_hint:main"),
       "G9a 同一串中文名：dsh_title 状态变化 ⇒ 解析结果不变", f"{a1},{h1} vs {a2},{h2}")
    b1, k1 = m._resolve_dispatcher_ag({"dispatcher": "陈小九-VP"}, ids, names_real)
    b2, k2 = m._resolve_dispatcher_ag({"dispatcher": "陈小九-VP"}, ids, {})
    ok(b1 == "unresolved" and b2 == "unresolved",
       "G9b dsh_title 派生名：改标题后判据不变（恒 unresolved，不解析、不采用）", f"{b1},{k1} vs {b2},{k2}")
    real = m._registry_ags
    try:
        m._registry_ags = lambda: (ids, names_real)
        agr1, why1 = m.autosign_dispatcher(payload("陈小九"))
        m._registry_ags = lambda: (ids, {})
        agr2, why2 = m.autosign_dispatcher(payload("陈小九"))
    finally:
        m._registry_ags = real
    ok(agr1 is None and agr2 is None, "G9c 两态均 fail-closed（不签、不猜）", f"{agr1} / {agr2}")
    ok(why1 == why2 and "hint: main" in why1 and "已记为" not in why1 and "已签" not in why1,
       "G9d 提示与原因不变，且不作签名依据", f"{why1!r} vs {why2!r}")
    errs, _ = m.validate(payload("陈小九"))
    joined = " ".join(errs)
    ok("dsh_title" in joined and "不静默采用" in joined, "G9e 提示注明来源是 dsh_title、非签名依据", joined)

    print(f"== 结果：{PASS} 通过 / {FAIL} 失败 / 共 {PASS + FAIL}")
    if FAIL:
        print("红：先修判据/实现，再谈验收")
        sys.exit(1)
    print("全绿")


if __name__ == "__main__":
    main()
