#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-sanitize-row-action.py — sanitize_row 剥离继承顶层 action 的三阶自证

背景（2026-12-04 TSK-GRV-0383 收口阻塞）：
  任务最后一行若带顶层 action（如第二席复核写入的 'note'），task-update 全量重写
  （new_row = sanitize_row(dict(current))）会把该 action 继承进新行 ⇒
  append_row 的 row 命名空间事前门（ledger-action-contract.py，row 域只声明
  sign_verdict）拒写 E_ACTION_UNDECLARED ⇒ 该任务永久流不动。
  修复：sanitize_row 统一剥离顶层 action（与 correction 字段同类的 dict(cur) 继承 bug）。

三阶自证（R-20261211）：
  ① 坏例真被拦：带顶层 action 的行过 check_write(row 域) 必红 —— 证明门本身仍有效
     （不是"把门拆了"，是"让新行不携带旧标注"）。
  ② 修复后放行：同一行经 sanitize_row 剥离 action 后过 check_write 必绿；
     且 sanitize_row 不丢其他字段、不误伤 change_history 条目里的 action。
  ③ 无副作用：真台账文件指纹前后不变（本测试零写台账）；
     correction 条目的 4 字段仍按原逻辑剥离（回归原行为）；
     4 个调用写入器源码不写顶层 action（语义不受影响的静态证据）。

退出码：0=全绿；1=有红。
"""
import hashlib
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
sys.path.insert(0, TOOLS)

from ledger_row import sanitize_row  # noqa: E402
from ledger_action_contract_shim import check_write  # noqa: E402  # 真源 tools/ledger-action-contract.py（连字符名经 shim 转接）

FAILS = []


def ck(name, cond, detail=""):
    print("[%s] %s%s" % ("绿" if cond else "红", name, ("｜" + str(detail)) if (detail and not cond) else ""))
    if not cond:
        FAILS.append(name)


# ---- ① 坏例真被拦（门本身有效） -------------------------------------------
row_with_action = {
    "id": "TSK-TEST-ACTION", "status": "open", "action": "note",
    "note": "第二席复核（测试行）", "change_history": [],
}
errs_raw = check_write(row_with_action, "row", "tools/task-update.py")
ck("① 带顶层 action='note' 的行被事前门拒（E_ACTION_UNDECLARED）",
   any("E_ACTION_UNDECLARED" in e for e in errs_raw), errs_raw)
errs_sv = check_write({"id": "TSK-TEST-ACTION", "action": "sign_verdict"}, "row", "tools/task-update.py")
ck("① 反例：action='sign_verdict'（row 域已声明）放行 —— 证明门只认声明表",
   errs_sv == [], errs_sv)

# ---- ② 修复后放行 -----------------------------------------------------------
clean = sanitize_row(dict(row_with_action))
ck("② sanitize_row 剥离顶层 action", clean.get("action") is None, clean.get("action"))
errs_clean = check_write(clean, "row", "tools/task-update.py")
ck("② 剥离后同行过事前门（绿）", errs_clean == [], errs_clean)

# 其他字段不丢
ck("② 其他字段保留（status/note/id）",
   clean.get("status") == "open" and clean.get("id") == "TSK-TEST-ACTION" and "测试行" in clean.get("note", ""))

# 不误伤 change_history 条目里的 action（history 域是另一套枚举）
row_hist = dict(row_with_action)
row_hist["change_history"] = [{"action": "status_change", "field": "status", "from": "open", "to": "done",
                               "ts": "2026-12-04T00:00:00+08:00"}]
clean_hist = sanitize_row(row_hist)
ck("② change_history 条目里的 action 不受影响",
   clean_hist["change_history"][0]["action"] == "status_change", clean_hist["change_history"])
errs_hist = check_write({"action": "status_change"}, "history", "tools/task-update.py")
ck("② 反例：history 域声明表仍认 status_change", errs_hist == [], errs_hist)

# sign_verdict 继承也剥离（auto-president-todo 签过、task-update 再流转的场景）
clean_sv = sanitize_row({"id": "TSK-X", "action": "sign_verdict", "status": "open"})
ck("② action='sign_verdict' 的继承值同样剥离（新行不冒充签核行）",
   clean_sv.get("action") is None, clean_sv)

# ---- ③ 无副作用 -------------------------------------------------------------
def fp(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        h.update(f.read())
    return h.hexdigest()[:16]

before = fp(LEDGER)
# correction 回归：真条目（correction+4 字段）保留字段（原行为），action 仍剥离（新行为）
corr = {"id": "TSK-Y", "status": "open", "correction": "ts_restored",
        "corrected_at": "x", "corrected_by": "y", "correction_reason": "z", "action": "note"}
clean_corr = sanitize_row(dict(corr))
ck("③ 真 correction 条目 4 字段保留（原行为不变）",
   clean_corr.get("correction") == "ts_restored" and clean_corr.get("corrected_by") == "y")
ck("③ 真 correction 条目的继承 action 仍剥离", clean_corr.get("action") is None, clean_corr.get("action"))
# 伪 correction 残留（缺 4 字段）⇒ 原逻辑剥离残留字段
debris = {"id": "TSK-Z", "status": "open", "correction": "ts_restored", "corrected_at": "x"}
clean_debris = sanitize_row(dict(debris))
ck("③ 伪 correction 残留字段按原逻辑剥离",
   "corrected_at" not in clean_debris and "correction" not in clean_debris)
after = fp(LEDGER)
ck("③ 台账文件指纹前后一致（零写）", before == after, (before, after))

# 4 个调用写入器源码不写顶层 action（静态证据：语义不受剥离影响）
pat_assign = re.compile(r'"\s*action\s*"\s*:\s*"(?!sign_verdict|status_change|field_set|note|note_append|note_cleared|note_overwritten|unverify|verified_by|reverified|owner_change|assign|deliverables_append|deliverables_drop|deliverables_replace|intent_changed|spec_gap_clear|stage_state|verification_voided|resign_after_intent_change|sign_hash_conflict|signed_first|signed_same_version_again|verified_by_ag_revoked|no_op)')
writers = ["task-update.py", "task-sign.py", "task-amend.py", "task-set-stage.py"]
for w in writers:
    src = io.open(os.path.join(TOOLS, w), encoding="utf-8", errors="replace").read()
    # 找形如  "action": "..."  的顶层行写入（排除 change_history 字面表里的合法值）
    bad = []
    for ln, line in enumerate(src.split("\n"), 1):
        m = re.search(r'"action"\s*:\s*"([^"]+)"', line)
        if not m:
            continue
        val = m.group(1)
        # 合法 history 域值 + sign_verdict 白名单；其余视为「写入器自写顶层 action」嫌疑
        legal = {"status_change", "field_set", "note", "note_append", "note_cleared", "note_overwritten",
                 "unverify", "verified_by", "reverified", "owner_change", "assign", "deliverables_append",
                 "deliverables_drop", "deliverables_replace", "intent_changed", "spec_gap_clear",
                 "stage_state", "verification_voided", "no_op", "sign_verdict", "dual_sign_na_stamped",
                 "resign_after_intent_change", "sign_hash_conflict", "signed_first",
                 "signed_same_version_again", "verified_by_ag_revoked"}
        if val not in legal:
            bad.append((ln, val))
    ck("③ %s 无自写顶层 action 的非法值（剥离不影响其语义）" % w, not bad, bad)

# ---- 汇总 -------------------------------------------------------------------
print()
if FAILS:
    print("域=sanitize_row剥离顶层action｜坏项=%d｜通过=NO" % len(FAILS))
    for f in FAILS:
        print("  ★ " + f)
    sys.exit(1)
print("域=sanitize_row剥离顶层action｜坏项=0｜通过=YES")
sys.exit(0)
