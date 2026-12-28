#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0741 —— 「字段存在但恒空」必须报 field_present_empty，不许只回 0。

一阶（坏的东西必须被抓住）：夹具造「键在、值恒空」的台账 ⇒ 工具必须报 field_present_empty=N（不是 0）；
     造「键都不在」⇒ 必须报 absent_key，**与 present_empty 分开**（今天 executor_ag 就是这一种：
     VP 的 AC 前提写「字段存在但恒空」，实测是「键根本不存」—— 两者处置不同：前者写入端没写值，后者从没人建过这个键）。
二阶（正控）：造一张有值卡 ⇒ filled=1、field_present_empty=0（证明恒空判定不是「永远说恒空」）。
三阶（负控 + 变异）：空域 ⇒ 打 `field_present_empty=0 domain=0`（区分"没有对象"）；
     变异掉"恒空 ⇒ 报告"这一行 ⇒ 一阶必红。
另：AC1 写入路径（task-sign --role executor 必须落 executor_ag）：用夹具台账真签一次再回读。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "field-presence-0741.py")
SIGN = os.path.join(BASE, "tools", "task-sign.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def run_tool(reg, args):
    r = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=reg), timeout=300)
    d = {}
    for ln in (r.stdout or "").strip().splitlines():
        try:
            d = json.loads(ln)
        except Exception:                                          # noqa: BLE001
            pass
    return r.returncode, d, (r.stdout or "") + (r.stderr or "")


def fixture(rows):
    td = tempfile.mkdtemp(prefix="fp-")
    reg = os.path.join(td, "r.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return reg


def main():
    print("[① 一阶：键在值恒空 ⇒ field_present_empty=N（不是 0）]")
    reg = fixture([{"id": "A", "category": "DEL", "executor_ag": ""},
                   {"id": "B", "category": "DEL", "executor_ag": None}])
    rc, d, out = run_tool(reg, ["--field", "executor_ag", "--json"])
    ck("①-1 两张都「键在值为空」⇒ present_empty=2 且 field_present_empty=2（不是 0）",
       d.get("present_empty") == 2 and d.get("field_present_empty") == 2, d)
    ck("①-2 always_empty=True（有值 0 张）⇒ rc=3（FINDINGS，不许静默绿）", rc == 3 and d.get("always_empty") is True, (rc, d.get("always_empty")))
    _rc_t, _d_t, out_t = run_tool(reg, ["--field", "executor_ag"])   # 人读行（不带 --json）
    ck("①-3 人读行里带 `field_present_empty=2`（下游按名读，不靠数位置）",
       "field_present_empty=2" in out_t, out_t[:220])

    print("\n[② 「键都不在」必须与「键在但空」分开]")
    reg2 = fixture([{"id": "C", "category": "DEL"}])
    rc2, d2, out2 = run_tool(reg2, ["--field", "executor_ag", "--json"])
    ck("②-1 键不存在 ⇒ absent_key=1、present_empty=0（两者不同源）",
       d2.get("absent_key") == 1 and d2.get("present_empty") == 0, d2)
    ck("②-2 键不存在也要非绿（rc=3）：从没人建过这个键 ⇒ 仍是『查不到』，不是『没有人』",
       rc2 == 3, rc2)

    print("\n[③ 二阶正控：有值卡 ⇒ filled=1 且 field_present_empty 归 0]")
    reg3 = fixture([{"id": "D", "category": "DEL", "executor_ag": "chenzhengfei"}])
    rc3, d3, _ = run_tool(reg3, ["--field", "executor_ag", "--json"])
    ck("③-1 filled=1 ⇒ field_present_empty=0（证明恒空判定不是「永远说恒空」）",
       d3.get("filled") == 1 and d3.get("field_present_empty") == 0 and d3.get("always_empty") is False, d3)
    ck("③-2 rc=0（有值即可与空区分）", rc3 == 0, rc3)

    print("\n[④ 三阶负控：空域必须打 domain=0，区分『没有对象』]")
    reg4 = fixture([])
    rc4, d4, out4 = run_tool(reg4, ["--field", "executor_ag", "--json"])
    ck("④-1 空域 ⇒ field_present_empty=0 且 domain=0（同屏），rc=4 不可判",
       d4.get("domain") == 0 and d4.get("field_present_empty") == 0 and rc4 == 4, (rc4, d4))

    print("\n[⑤ AC7：空处必须给写入点分布（via/rev）+ 第三态『外层块压根没有』]")
    reg5 = fixture([
        {"id": "E", "category": "DEL", "entry": {"via": "task-register", "rev": 1, "by_session": None}},
        {"id": "F", "category": "DEL", "entry": {"via": "orchestrator-manual-append", "rev": 1, "by_session": ""}},
        {"id": "G", "category": "DEL"},                                   # 没有 entry 块
        {"id": "H", "category": "DEL", "entry": {"via": "task-register", "rev": 1, "by_session": "session-x"}},
    ])
    rc5, d5, out5 = run_tool(reg5, ["--field", "entry.by_session", "--json"])
    ck("⑤-1 via 分布出现**两个**写入端 ⇒ 判据能分辨多点（负控：单点时会只有一格）",
       set((d5.get("via") or {})) == {"task-register", "orchestrator-manual-append"}, d5.get("via"))
    ck("⑤-2 没有 entry 块的那张进「第三态」outer_block_missing=1，不并进 via 计数",
       d5.get("outer_block_missing") == 1, d5.get("outer_block_missing"))
    ck("⑤-3 有值的那张不计入空处（filled=1）", d5.get("filled") == 1, d5.get("filled"))

    print("\n[⑥ AC8：intent_hash 两处落点必须报来源，不一致必须报码]")
    reg6 = fixture([
        {"id": "I", "agreements": [{"role": "executor", "intent_hash": "aa"}]},          # 仅 agreements
        {"id": "J", "intent_hash": "bb", "agreements": [{"role": "executor", "intent_hash": "bb"}]},  # 相等
        {"id": "K", "intent_hash": "cc", "agreements": [{"role": "executor", "intent_hash": "dd"}]},  # 不一致
        {"id": "L"},                                                                     # 都没有
    ])
    rc6, d6, out6 = run_tool(reg6, ["--intent-hash", "--json"])
    ck("⑥-1 分布：相等 1 / 仅 agreements 1 / 都没有 1 / **不一致 1**",
       (d6.get("top_and_agreements_equal"), d6.get("agreements_only"), d6.get("neither"),
        d6.get("mismatch")) == (1, 1, 1, 1), d6)
    ck("⑥-2 不一致必须报 E_INTENT_HASH_SOURCE_MISMATCH（不许择一当真）",
       d6.get("code") == "E_INTENT_HASH_SOURCE_MISMATCH" and rc6 == 3, (d6.get("code"), rc6))
    ck("⑥-3 必须打印 intent_hash_source 三态", isinstance(d6.get("intent_hash_source"), dict)
       and set(d6["intent_hash_source"]) == {"top", "agreements", "none"}, d6.get("intent_hash_source"))

    print("\n[⑦ AC1 写入路径：executor 签署必须落 executor_ag（夹具台账真签一次）]")
    reg7 = fixture([{"id": "TSK-TEST-0741", "category": "DEL", "status": "open", "owner_seat": "chenzhengfei",
                     "title": "t", "acceptance_criteria": "AC",
                     # ★ 夹具必须过 intent 闸：无 test_cases ⇒ INTENT_INCOMPLETE(rc=20)，签不动
                     #   （这是"夹具错看起来像被测件错"的老形态，⑦-1 第一次就是这么红的）
                     "test_cases": [{"id": "TC1", "given": "g", "when": "w", "then": "t"}],
                     "agreements": [],
                     "dispatcher": "chenxiaojiu", "dispatcher_ag": "chenxiaojiu",
                     "process_template": "WO-FIX", "stage": "dev"}])
    r = subprocess.run([sys.executable, SIGN, "--task", "TSK-TEST-0741", "--role", "executor",
                        "--note", "AC1 夹具"], capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=reg7, DSH_SESSION_ID="session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"),
                       timeout=300)
    row = {}
    for ln in open(reg7, encoding="utf-8"):
        try:
            d = json.loads(ln)
        except Exception:                                          # noqa: BLE001
            continue
        if d.get("id") == "TSK-TEST-0741":
            row = d
    ok_signed = row.get("executor_ag") == "chenzhengfei"
    ck("⑦-1 签完回读 executor_ag == 签名 ag_id（现状 0/1511 ⇒ 这一条证明写入端已接上）",
       ok_signed, (row.get("executor_ag"), (r.stdout or "")[-200:], (r.stderr or "")[-200:]))
    ck("⑦-2 同时留 action=field_set 痕迹（否则「写了」与「一直是这个值」同形）",
       any(isinstance(h, dict) and h.get("action") == "field_set" and h.get("field") == "executor_ag"
           for h in (row.get("change_history") or [])), row.get("change_history") and len(row["change_history"]))

    print("\n[⑨ AC6 裸 null 不许同形：null 必须带 by_session_kind]")
    reg9 = fixture([
        {"id": "M", "entry": {"via": "task-register", "rev": 1, "by_session": None,
                             "by_session_kind": "unresolved_at_register"}},
        {"id": "N", "entry": {"via": "task-register", "rev": 1, "by_session": "session-abc",
                             "by_session_kind": "resolved"}},
        {"id": "O", "entry": {"via": "task-register", "rev": 1, "by_session": None}},   # 漏写 kind
    ])
    rc9, d9, out9 = run_tool(reg9, ["--session-kind", "--json"])
    ck("⑨-1 带 kind 的 null 不算问题（unresolved_at_register）",
       d9.get("by_session_kind_unresolved") == 1, d9)
    ck("⑨-2 漏写 kind 的 null ⇒ E_SESSION_UNRESOLVED_NO_KIND 且只点 O",
       d9.get("code") == "E_SESSION_UNRESOLVED_NO_KIND" and d9.get("null_without_kind_ids") == ["O"],
       (d9.get("code"), d9.get("null_without_kind_ids")))
    ck("⑨-3 rc=3（有漏写必须非绿）", rc9 == 3, rc9)

    print("\n[⑩ AC4 回填证据：无据不回填，证据不足标 unrecoverable]")
    reg10 = fixture([
        {"id": "P", "agreements": [{"role": "executor", "by": "chenzhengfei", "at": "t"}]},
        {"id": "Q", "agreements": [{"role": "executor", "by": "executor", "at": "t"}]},   # 角色名冒充人名
        {"id": "R", "agreements": []},
    ])
    rc10, d10, _ = run_tool(reg10, ["--field", "executor_ag", "--backfill", "--json"])
    ck("⑩-1 有据可回填 1 张（P），且值来自 agreements[role=executor].by",
       d10.get("evidence_n") == 1 and (d10.get("evidence") or [{}])[0].get("value") == "chenzhengfei", d10.get("evidence"))
    ck("⑩-2 角色名冒充人名（Q 的 by='executor'）不算证据 ⇒ 进 unrecoverable",
       sorted(d10.get("unrecoverable_ids") or []) == ["Q", "R"], d10.get("unrecoverable_ids"))

    print("\n[⑧ 三阶变异：拆掉「恒空 ⇒ 报告」⇒ ①-1 必红]")
    _src = open(TOOL, encoding="utf-8").read()
    _anc = '"field_present_empty": state["present_empty"] if state["filled"] == 0 else 0,'
    ck("⑧-0 变异锚点存在", _anc in _src, "锚点未命中")
    if _anc in _src:
        _mp = os.path.join(BASE, "tools", "_mut_field_presence.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_src.replace(_anc, '"field_present_empty": 0,', 1))
            r8 = subprocess.run([sys.executable, _mp, "--field", "executor_ag", "--json"],
                                capture_output=True, text=True,
                                env=dict(os.environ, TASK_REGISTRY=reg), timeout=300)
            d8 = {}
            for ln in (r8.stdout or "").strip().splitlines():
                try:
                    d8 = json.loads(ln)
                except Exception:                                  # noqa: BLE001
                    pass
            ck("⑧-1 恒空时报 0 ⇒ ①-1 必红（证明那格由这行产生，不是巧合）",
               d8.get("field_present_empty") == 0, d8.get("field_present_empty"))
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/field-presence-0741.py + tools/task-sign.py(executor_ag)",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
