#!/usr/bin/env python3
"""_test-receipt-footer.py —— TSK-DEL-0579 判据（类别 / 前提 / 状态 三感知）。

为什么需要它（缺陷本体）：
  tools/receipt-footer.py 的旧 _selftest 只查「输出里有没有某几个字符串」，
  于是「类别盲 / 前提盲 / 状态盲」三条全绿通过：
    · DEC 卡被指示 --status done —— DEC 状态机里根本没有 done（必然被拒）；
    · DEL 卡被指示 --status done 却不提 --evidence-ref —— 命中 C2 ⇒ rc=20；
    · 已 done/closed 的卡仍被指示 --status done —— 那句提示本身就是错的。

本脚本把三条写成**可分辨的断言**，并提供 --against：同一条判据跑在旧版本上必须红。
「改完能过」+「旧版必红」两个证据合起来，才排除「判据本身没区分力」。

用法：
  python3 tools/_test-receipt-footer.py                       # 测 tools/receipt-footer.py，应 rc=0
  python3 tools/_test-receipt-footer.py --against /tmp/old.py  # 测旧版，应 rc=1（区分力自证）
  python3 tools/_test-receipt-footer.py --verbose

硬约束：只读 /tmp 台账（TASK_REGISTRY 指向隔离夹具），并在跑前跑后核对生产台账行数不变。
"""
import argparse
import importlib.util
import json
import os
import re
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DEFAULT_SUT = os.path.join(HERE, "receipt-footer.py")
PROD_REGISTRY = os.path.join(REPO, "data", "task-registry.jsonl")
FIXTURE = "/tmp/_rf0579-ledger.jsonl"
DONE_STATES = ("done", "closed", "verified")


def _load(path):
    spec = importlib.util.spec_from_file_location("_rf_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _contract_required():
    """必填字段真源：tools/check-receipt.py 的 REQUIRED（不复制字面量）。"""
    spec = importlib.util.spec_from_file_location("_cr_contract", os.path.join(HERE, "check-receipt.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return list(mod.REQUIRED)


def _write_fixture():
    rows = [
        {"id": "TSK-TEST-DEL-91", "category": "DEL", "status": "in_progress"},
        {"id": "TSK-TEST-DEC-91", "category": "DEC", "status": "executed"},
        {"id": "TSK-TEST-DEL-92", "category": "DEL", "status": "done"},
        {"id": "TSK-TEST-DEC-92", "category": "DEC", "status": "closed"},
        {"id": "TSK-TEST-NOCAT-91", "status": "open"},
    ]
    with open(FIXTURE, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _wc(path):
    if not os.path.exists(path):
        return -1
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.strip())


def _call_footer(mod, tid, cat, st):
    """优先走新签名（category/state 显式注入）；旧版没有这两个 kwarg ⇒ 降级为位置参数。"""
    try:
        return mod.footer(tid, origin="session-x", ag="chenzhengqi", category=cat, state=st)
    except TypeError:
        return mod.footer(tid, origin="session-x", ag="chenzhengqi")


def _instructs(txt, status):
    """「被指示置 status」的机械定义：同一行既有 task-update.py 又有 --status <status>。

    不能用裸 substring —— DEC 的说明句里合法地出现 `别照抄 DEL 的 --status done`，
    那是**否定式提及**，不是指令；按裸串判会把正确输出误判成红（判据自己不许靠巧合）。
    """
    pat = re.compile(r"task-update\.py\b[^\n]*--status\s+" + re.escape(status) + r"\b")
    return bool(pat.search(txt))


def _assertions(txt, cat, st, req):
    """返回 [(ok, msg)]。每条都是**可分辨**判据：换类别/换状态必须换结论。"""
    out = []
    has = lambda s: s in txt

    def need(cond, msg):
        out.append((bool(cond), msg))
        return bool(cond)

    # ① 必填字段单一出处（集合比较，不比字面顺序）
    for f in req:
        need(has(f), f"输出缺必填字段 {f}")
    need("finished_ts" not in txt, "仍出现已废弃字段名 finished_ts（真源是 finished_at）")

    # ② 类别感知（只在「还需要推进」的状态下要求指令；终态由 ③ 管）
    if cat == "DEC":
        need(not _instructs(txt, "done"), "DEC 卡被指示 --status done（DEC 状态机无 done）")
        if st in DONE_STATES:
            need(not _instructs(txt, "closed"), f"DEC 已 {st} 却仍指示 --status closed")
        else:
            need(_instructs(txt, "closed"), "DEC 卡未指示 --status closed（DEC 的正常收口态）")
        need("没有 done" in txt or "无 done" in txt, "未说明 DEC 没有 done 这一步")
    elif cat in ("DEL", "GRV"):
        if st in DONE_STATES:
            need(not _instructs(txt, "done"), f"{cat} 已 {st} 却仍指示 --status done")
        else:
            need(_instructs(txt, "done"), f"{cat} 卡未提示 --status done")
            need("--evidence-ref" in txt, f"{cat} 卡未提示 --evidence-ref（C2 前提缺失时必被拦）")
    else:
        need("未识别" in txt or "查不到" in txt, "类别未识别却未显式说明无法判定")
        need(not _instructs(txt, "done") and not _instructs(txt, "closed"),
             "类别未识别却仍给出具体状态指令")

    # ③ 状态感知：已是终态不许再指示推进
    if st in DONE_STATES:
        need("无需" in txt, f"台账已是 {st} 却未说明无需再置")
        need(not _instructs(txt, "done"), f"台账已是 {st} 却仍指示 --status done")

    # ④ rc 数字只在同一行给出复跑命令时才允许出现
    for ln in txt.splitlines():
        if "rc=" in ln:
            need("tools/task-update.py" in ln,
                 f"出现 rc= 的行未自带复跑命令：{ln.strip()[:80]}")

    # ⑤ 幂等哨兵必须在（收口侧按它判重）
    need("回执要求（不写 = 未完成）" in txt, "缺幂等哨兵，重投会叠加")
    return out


CASES = [
    # (task_id, category, state, tag)
    ("TSK-TEST-DEL-91", "DEL", "in_progress", "DEL/进行中"),
    ("TSK-TEST-DEC-91", "DEC", "executed", "DEC/已执行"),
    ("TSK-TEST-DEL-92", "DEL", "done", "DEL/已done"),
    ("TSK-TEST-DEC-92", "DEC", "closed", "DEC/已关单"),
    ("TSK-TEST-NOCAT-91", None, "open", "类别缺失"),
]


def main():
    ap = _UP()
    ap.add_argument("--against", default=None, help="测另一个版本（旧版应红）")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    sut = a.against or DEFAULT_SUT

    _write_fixture()
    os.environ["TASK_REGISTRY"] = FIXTURE
    req = _contract_required()
    prod_before = _wc(PROD_REGISTRY)

    mod = _load(sut)
    print(f"被测: {sut}")
    print(f"必填真源(check-receipt.REQUIRED): {req}")
    fails = []
    for tid, cat, st, tag in CASES:
        txt = _call_footer(mod, tid, cat, st)
        res = _assertions(txt, cat, st, req)
        bad = [m for ok, m in res if not ok]
        if bad:
            fails += [f"[{tag}] {m}" for m in bad]
            print(f"  ❌ {tag}: {len(bad)} 条不成立")
            for m in bad:
                print(f"     - {m}")
            if a.verbose:
                print("     输出原文:\n" + "\n".join("       | " + l for l in txt.splitlines()))
        else:
            print(f"  ✅ {tag}: {len(res)} 条全成立")

    # 幂等（重投不叠加）
    once = mod.with_footer("派单 X", "TSK-TEST-DEL-91", origin="s", ag="a")
    twice = mod.with_footer(once, "TSK-TEST-DEL-91", origin="s", ag="a")
    if once == twice:
        print("  ✅ 幂等：重投不叠加")
    else:
        fails.append("[幂等] 重复 with_footer 叠加了脚注")
        print("  ❌ 幂等：重复 with_footer 叠加了脚注")

    # 无 task_id ⇒ 不许编脚注
    if mod.footer(None) == "":
        print("  ✅ 无 task_id ⇒ 不生成脚注")
    else:
        fails.append("[空task] 无 task_id 却生成了脚注")
        print("  ❌ 无 task_id 却生成了脚注")

    prod_after = _wc(PROD_REGISTRY)
    if prod_after == prod_before:
        print(f"  ✅ 生产台账行数不变: {prod_before}")
    else:
        fails.append(f"[副作用] 生产台账行数 {prod_before} → {prod_after}")
        print(f"  ❌ 生产台账行数变了 {prod_before} → {prod_after}")

    print()
    if fails:
        print(f"红：{len(fails)} 条不成立")
        return 1
    print("绿：判据全部成立")
    return 0


if __name__ == "__main__":
    sys.exit(main())
