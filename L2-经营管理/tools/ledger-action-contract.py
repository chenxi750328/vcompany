#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ledger-action-contract.py —— 台账 `action` 字段的**写入器声明表**（真源）

为什么不是"某个工具的枚举"（VP 2026-11-30 07:22 纠正）：
  我原判据「action ∉ task-update 的枚举 ⇒ 越界」上线即恒红 1662 条 ——
  因为 task-update **根本不写顶层 action**。它写的是 `change_history[].action`
  （status_change / field_update / no_op，见 tools/task-update.py:2093）。
  ⇒ 同一个字段名在两个域里是两套枚举。判据锚错域，第一天就红，然后被豁免，最后连真缺陷都不看。

★ 所以声明表必须分两个命名空间（**同名不同域**）：
  ① row     —— 台账每行的**顶层** `action`
  ② history —— 该行 `change_history[]` 里每条的 `action`

每条声明都必须指明**写入器文件 + 该文件里写这个值的位置**，并且可机检：
  `--verify` 会去那些文件里看这个字面还在不在；不在 ⇒ 声明失效（红），
  而不是默默把旧值当成合法（这正是"豁免清单会腐烂"的入口）。

用法：
  python3 tools/ledger-action-contract.py --list          # 印声明表
  python3 tools/ledger-action-contract.py --verify        # 机检声明是否仍有效
  python3 tools/ledger-action-contract.py --selftest      # 正控/负控（AC⑦ 事前门）
  python3 tools/ledger-action-contract.py --undeclared    # 扫台账，按 action 分组列未声明项

rc：0 全绿｜1 有未声明/声明失效｜2 判据不可用
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data/task-registry.jsonl")

# ── 声明表（唯一真源）。加一行必须同时写写入器与证据位置，否则 --verify 会红。
DECLARED = {
    "row": {
        # action: [(写入器文件, 证据行号, 说明)]
        # ★ 2026-11-30T08:3x：改成 **needle（内容锚）** —— 行为本身会漂，行号必漂。
        #   （我第一次给的是行号 2093/2094，加了个事前门就漂到 2112/2113，--verify 当场红。）
        "sign_verdict": [
            ("tools/auto-president-todo.py", '"action": "sign_verdict"', "上台卡落签"),
        ],
    },
    # ★ 2026-11-30T08:2x：--verify 当场抓出我三条声明是错的（把同一行 2093 当成三个动作的证据；
    #   `tools/task-assign.py` 根本不存在）。⇒ **声明也是"作者手写期望"，必须自证**。
    #   以下行号由 --verify 逐条机检通过（"该行仍含该字面"）后才算成立。
    "history": {
        "status_change": [("tools/task-update.py", '= "status_change" if', "status 真变")],
        "field_update": [("tools/task-update.py", '"field_update" if', "status 未变但字段变")],
        "no_op": [("tools/task-update.py", 'else "no_op"', "无变化")],
        "intent_changed": [
            ("tools/task-update.py", '"action": "intent_changed"', "意图变化留痕"),
            ("tools/task-amend.py", '"action": "intent_changed"', "amend 通道"),
        ],
        # ★ 2026-12-01T09:0x（我实测踩到）：`task-update --note` 覆盖写会落
        #   `change_history[].action=note_overwritten`（tools/task-update.py:2315），
        #   而本声明表**没有它** ⇒ AC⑦ 事前门把**每一次覆盖 note 的写入**都拒了
        #   （E_ACTION_UNDECLARED，rc=27）。这不是"少一条声明"，是 note 通道整体不可用：
        #   实测 `task-update --id <任意卡> --note x` 100% 被拒。
        #   判据：**声明表要覆盖"写入器真的会写的每个值"，含失败/覆盖这类兜底动作**，
        #   否则事前门会把正常业务拒成事故（比漏放一条更坏：它让所有人在同一条路上撞墙）。
        "note": [("tools/task-update.py", '"action": "note"', "备注留痕")],
        "note_overwritten": [("tools/task-update.py", '"action": "note_overwritten"',
                              "覆盖旧 note 时留痕（带旧长度/旧 sha8/丢字量）")],
        "assign": [
            ("tools/task-update.py", '"action": "assign"', "派单/改 owner 留痕"),
            ("tools/rotation-table.py", '"action": "assign"', "轮值表派单"),
        ],
        # ── TSK-GRV-0351（2026-12-01）────────────────────────────────────────────
        # 现场：AC⑦ 事前门把**生产关单链整体拒成事故**（rc=27），因为下面这些值**确实由写入器写**、
        #   而声明表没有登记。它不是"越界"，是声明表漏登记；漏登记的代价不是"少放一条"，
        #   是「所有人在同一条正常业务路径上撞墙」。
        # 登记纪律（本卡 AC②）：每个值必须回答 **谁写｜什么条件下写｜字段 schema**；
        #   needle 必须仍能在写入器里找到（--verify 逐条机检），否则声明失效转红，不许默默算合法。
        # 对账方法：AST 扫写入器的 `{"action": …}` 字面（动态值取 `%`/映射的那一层），
        #   与台账 `change_history[].action` 值域核对 —— 两处都点名才算"确认存在"。
        "field_set": [
            ("tools/task-update.py", '"action": "field_set"',
             "task-update｜append_field_sets：任意 FIELD_SET_TRACED 字段的值**真变**时自动补（含 "
             "verified_by_ag / status / reason / ruling / blocked_by …；一次写入可落多条；没变不伪造）｜"
             "schema: action, field, from, to, by, via, by_session?, ts"),
            ("tools/task-sign.py", '"action": "field_set"',
             "task-sign｜签署落 executor_ag / dispatcher_ag / *_clone 且旧值不同｜"
             "schema: ts, by, by_session, action, field, from, to, reason, why"),
        ],
        "verified_by": [
            ("tools/task-update.py", '"reverified" if _same else "verified_by"',
             "task-update｜`--verified-by` 且核验人**变了**（首次写入或换人）；写前必须过 "
             "verifier_gate（L0 身份）+ C4 独立性（≠执行者/派单方）+ 必须带 --reason｜"
             "schema: action, field=verified_by_ag, from, to, by, via=task-update --verified-by, "
             "by_session?, reason, verifier_canonical?, note_sha8, reason_sha8, reason_len, ts, note"),
        ],
        "reverified": [
            ("tools/task-update.py", '"reverified" if _same else "verified_by"',
             "task-update｜`--reverify`：同一核验人再核一遍（必须带 --reason，落不可区分的"
             "『复签』而不是换人）｜schema 同 verified_by；reason_sha8 钉这一版依据"),
        ],
        "unverify": [
            ("tools/task-update.py", '"action": "unverify"',
             "task-update｜`--clear-verified-by`（必须带 --reason）把 verified_by_ag 清成 null；"
             "与 field_set 成对出现（结构变化 vs 语义撤销是两个问题，两个名字）｜"
             "schema: action, field, from, to, by, via, by_session?, reason, ts, note"),
        ],
        "verification_voided": [
            ("tools/task-update.py", '"action": "verification_voided"',
             "task-update｜改 test_cases 使 intent_hash 变化、而卡上已有 verified_by_ag ⇒ 旧核验作废"
             "（_append_verification_voided；只记『作废』事实，不记新结论）｜"
             "schema: ts, at, by, action, voided_by(cause), voided_ag, reason, by_session, note"),
        ],
        "stage_state": [
            ("tools/task-update.py", '"action": "stage_state"',
             "task-update｜`--mark-stage-state`：值必须在 STAGE_STATE_ENUM 内（不 strip/不强转，"
             "程序化调用同样拒）｜schema: ts, at, by, action, from, to, reason, by_session?"),
        ],
        "owner_change": [
            ("tools/task-update.py", '"action": "owner_change"',
             "task-update｜`--owner-only`（必须 --reason-msg；目标 owner 过 canonical 校验 A4，"
             "retired 拒 A5；只改 owner_seat 一个字段）｜schema: from, to, ts, by=task-update --owner-only, "
             "reason_msg, action, by_session?"),
        ],
        "spec_gap_clear": [
            ("tools/task-update.py", '"action": "spec_gap_clear"',
             "task-update｜`--clear-spec-gap`（必须带 --reason）撤销误标的缺口标签｜"
             "schema: from(list), to(list), ts, by, reason, action"),
        ],
        "note_cleared": [
            ("tools/task-update.py", '"action": "note_cleared"',
             "task-update｜`--note ''` 且旧 note 非空（清空必须留痕；args 上『空串』与『没传』同形，"
             "故判据看原始 argv + --note-clear-reason）｜"
             "schema: action, ts, by, by_clone, by_session, old_len, old_sha8, reason"),
        ],
        # 交付物三条通道互斥（E_DELIVERABLES_MODE_CONFLICT），一次调用只落其中一条。
        "deliverables_append": [
            ("tools/task-update.py", '"deliverables_append"',
             "task-update｜`--deliverables`（追加；closed 卡拒绝 E_DELIVERABLES_LOCKED_ON_CLOSED）｜"
             "schema: ts, action, reason, before_n, after_n, by_session"),
        ],
        "deliverables_replace": [
            ("tools/task-update.py", '"deliverables_replace"',
             "task-update｜`--deliverables-replace`（必须带 --reason；与 append/drop 互斥）｜"
             "schema: ts, action, reason, before_n, after_n, by_session"),
        ],
        "deliverables_drop": [
            ("tools/task-update.py", '"deliverables_drop"',
             "task-update｜`--deliverables-drop`（必须带 --reason；一条都没删到 ⇒ "
             "E_DELIVERABLES_DROP_MISS，不写）｜schema: ts, action, reason, before_n, after_n, by_session"),
        ],
        # ── 以下几行的写入器**不经过 append_row 事前门**（各自直接追加台账）。登记它们是为了让
        #    声明表与「真的写 history 的写入器」对齐，不是给门扩权：task-update 从不写这些值。
        "signed_first": [
            ("tools/task-sign.py", '_act, _why = "signed_first"',
             "task-sign｜该角色首次签署（agreements 里没有本角色旧签）｜"
             "schema: ts, at, by, by_session, action, role, old_intent_hash, new_intent_hash, "
             "signed_live_hash, why, shape_note"),
        ],
        "signed_same_version_again": [
            ("tools/task-sign.py", '_act, _why = "signed_same_version_again"',
             "task-sign｜同版本重复签（幂等/补写字段），签名行不得静默消失｜schema 同 signed_first"),
        ],
        "resign_after_intent_change": [
            ("tools/task-sign.py", '_act, _why = "resign_after_intent_change"',
             "task-sign｜本角色重签且 intent_hash 与上次不同｜"
             "schema: ts, at, by, by_session, action, role, old_intent_hash, new_intent_hash, "
             "signed_live_hash, why, shape_note"),
            ("tools/task-amend.py", '"action": "resign_after_intent_change"',
             "task-amend｜`--sign` 时本角色旧 hash ≠ 新 hash｜"
             "schema: ts, at, by, by_session, action, role, old_intent_hash, new_intent_hash, "
             "intent_changed_reason, note"),
        ],
        "sign_hash_conflict": [
            ("tools/task-amend.py", '"action": "sign_hash_conflict"',
             "task-amend｜新签名与另一角色已有签名的 intent_hash 不同（旧实现只静默追加 ⇒ "
             "台账上两条签都在，双签其实不成立）｜"
             "schema: ts, at, by, by_session, action, role_signed_now, hash_signed_now, "
             "hash_of_other_role, note"),
        ],
        "verified_by_ag_revoked": [
            ("tools/task-amend.py", '"action": "verified_by_ag_revoked"',
             "task-amend｜内容变更导致本角色重签、且卡上仍有 verified_by_ag ⇒ 旧核验失效并被清空｜"
             "schema: ts, at, by, by_session, action, field, from, to=null, intent_changed_reason, "
             "old_intent_hash, new_intent_hash, note"),
        ],
        "dual_sign_na_stamped": [
            ("tools/stamp-dual-sign-na.py", '"action": "dual_sign_na_stamped"',
             "stamp-dual-sign-na --apply｜裁决卡不适用双签（裁定 A）：只加标记，不动 "
             "status/note/AC/agreements；幂等（重跑应为 0 张）｜"
             "schema: action, ts, by, sub_type, note"),
        ],
    },
}

# 豁免清单：只能吸收「有认领人（by 字段非空）」的历史行。
# **不得吸收"无人认领"的 action** —— 那等于把"没人认账"制度化（VP 07:22 明确）。
EXEMPT = [
    {
        "id": "TSK-DEC-0728",
        "by": "chenfangsi",
        "action": "note_append",
        "reason": "2026-11-29 本席直接写台账遗留（未经 task-update 通道）；本席认账，不再重犯",
        "approved_by": "chenxiaojiu",
        "card": "TSK-DEL-0801",
    },
]

# 这些目录里的 _test-*.py 会向临时台账写各种 action，**不算写入器**（不入声明表，也不参与扫描）。
SCAN_DIRS = ["tools", "scripts"]
SCAN_EXCLUDE = re.compile(r"(^|/)(_?test)[-_]")   # ★ 2026-11-30T08:3x：原只排 _test-，漏了 test-0479-*.py
                                                   #   （它写 status_change ⇒ 判据把测试件当成了生产写入器）

# ★ 2026-11-30T08:2x：第一版把 `note_append` 的写入器认成了我自己的两个判据件 ——
#   它们**提到**这个值是为了"禁止"，不是"写入"。这正是"出现字面 ≠ 写入台账"。
#   ⇒ 判据件必须自证不是写入器：显式列在这里，并在输出里说明为什么。
MENTION_ONLY = {
    "tools/ledger-action-contract.py": "声明表/豁免清单里出现该值 = 禁止它，不是写它",
    "tools/ledger-action-policy-check.py": "事后判据里出现该值 = 检出它，不是写它",
}


# ── 第三面/主面用的棘轮基线（2026-11-30T08:3x 现测冻结）
# ★ 为什么要有基线：台账里 26 个 ch 动作值**查不到任何写入器**，覆盖 1989 条。
#   若判"每个 ch 条目都必须有声明" ⇒ 恒红 1989 条（VP 那 14 个枚举更糟：恒红 4886 条 = 32.6%）。
#   ⇒ 恒红与不看同形。**第三路：基线冻结历史 + 只对增量红**（棘轮）。
#   基线是历史事实（append-only 不可改），增量是新写入（可拦）。
#   ★ 基线只能通过人工复核后"上移"，不允许工具自己吸收新值 —— 否则棘轮变成橡皮筋。
BASELINE_NO_WRITER = {
    "backfill-created_ts-B": 536, "backfill-created_ts": 422, "commits_pruned": 256,
    "extend": 193, "deliverables_append": 178, "commits_restored": 129,
    "add_steps_done_criteria": 68, "deliverables_replace": 44, "fix": 22,
    "normalize_cases": 19, "set_dispatcher_ag": 15, "ruled": 14, "signed_first": 12,
    "rewrite_restage": 11, "ruling_humanized": 10, "humanize_restage": 9,
    "ruling_background_fixed": 9, "restore-fields-after-partial-row": 9,
    "ledger_settle": 8, "closed": 6, "signed_same_version_again": 5, "repair": 4,
    "migrate": 3, "history_backfill_reconstructed": 3, "vp-fill-card": 2, "correction": 2,
}
TRACE_THRESHOLD_SEC = 120       # updated_ts 晚于末条 ch > 此值 ⇒ 疑似无痕写入（VP 07:38 口径）


def enumerate_ch_actions(path=LEDGER):
    """从台账值域出发，到代码里找**谁在写这个值**。返回 (有写入器 dict, 无写入器 dict)。

    ★ 不做"手写枚举"：值域来自台账，写入器来自源码扫描（排除 test 件与本判据件自身）。
    ★ 匹配两种形态：`"action": "X"` / `"action": ("X" if …)` / `"action": _var` 而上游
      `_var = "X" if …`（status_change/field_update/no_op 就是这种，第一版漏了）。
    """
    counts = {}
    for _ln, r in _read_rows(path):
        if not isinstance(r, dict):
            continue
        for e in (r.get("change_history") or []):
            if isinstance(e, dict) and e.get("action"):
                counts[e["action"]] = counts.get(e["action"], 0) + 1
    have, none = {}, {}
    for val, n in counts.items():
        w = find_writers(val)
        (have if w else none)[val] = (n, w)
    return have, none


def trace_rows(path=LEDGER):
    """第三面：updated_ts 与末条 ch 时间对账。唯一能抓"无对应记录的写入"的机械手段。"""
    import datetime as _dt

    def _p(s):
        if not isinstance(s, str) or not s:
            return None
        t = s.strip().replace("Z", "+00:00")
        # 兼容 +0800（无冒号）
        m = re.match(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})([+-])(\d{2})(\d{2})$", t)
        if m:
            t = "%s%s%s:%s" % (m.group(1), m.group(2), m.group(3), m.group(4))
        try:
            return _dt.datetime.fromisoformat(t)
        except ValueError:
            return None

    rows = []
    for ln, r in _read_rows(path):
        if not isinstance(r, dict):
            continue
        ch = [e for e in (r.get("change_history") or []) if isinstance(e, dict)]
        upd = _p(r.get("updated_ts"))
        if not ch or upd is None:
            rows.append({"line": ln, "id": r.get("id"), "kind": "no_ch" if not ch else "no_upd",
                         "lag_s": None})
            continue
        last = None
        for e in ch:
            t = _p(e.get("ts"))
            if t and (last is None or t > last):
                last = t
        if last is None:
            rows.append({"line": ln, "id": r.get("id"), "kind": "ch_no_ts", "lag_s": None})
            continue
        lag = (upd - last).total_seconds()
        rows.append({"line": ln, "id": r.get("id"),
                     "kind": "lag" if lag > TRACE_THRESHOLD_SEC else ("ch_ahead" if lag < 0 else "ok"),
                     "lag_s": lag})
    return rows


def _read_rows(path=LEDGER):
    rows = []
    with io.open(path, encoding="utf-8") as f:
        for i, line in enumerate(f, 1):
            s = line.strip()
            if not s:
                continue
            try:
                rows.append((i, json.loads(s)))
            except json.JSONDecodeError:
                rows.append((i, None))
    return rows


def declared_set(ns):
    return set(DECLARED.get(ns, {}).keys())


def find_writers(action, ns="row"):
    """在 scan 域内找还有谁在写这个 action 值（排除 _test-*）。返回 [(file, line)]。"""
    hits = []
    # ★ 三种写法都要认（第一版只认第一种，于是把 status_change/field_update/no_op 判成"无写入器"，
    #   因为它们是 `_action = "status_change" if …` 这种经变量的写法）：
    #   ① "action": "X"   ② "action": ("X" if … else "Y")   ③ _action = "X" if …（行内含 action 与字面）
    lit = '"%s"' % re.escape(action)
    pat = re.compile(r'"action"\s*:\s*(?:%s|\()|_action\s*=|action\s*=\s*(?:%s|\()|^\s*%s\s+if\b'
                     % (lit, lit, lit))   # ④ 三元续行：`            "field_update" if _changed else "no_op")`
    for d in SCAN_DIRS:
        base = os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for dp, dns, fns in os.walk(base):
            for fn in fns:
                if not fn.endswith(".py"):
                    continue
                p = os.path.join(dp, fn)
                rel = os.path.relpath(p, ROOT)
                if SCAN_EXCLUDE.search(rel) or rel in MENTION_ONLY:
                    continue
                try:
                    for ln, line in enumerate(io.open(p, encoding="utf-8", errors="replace"), 1):
                        if lit in line and pat.search(line):
                            hits.append((rel, ln))
                except OSError:
                    continue
    return hits


def verify_declarations():
    """声明是否仍有效：写入器文件存在 + 对应行仍是那个字面。"""
    bad = []
    for ns, acts in DECLARED.items():
        for act, refs in acts.items():
            for rel, ln, _note in refs:
                p = os.path.join(ROOT, rel)
                if not os.path.exists(p):
                    bad.append({"ns": ns, "action": act, "writer": rel, "why": "写入器文件不存在"})
                    continue
                if ln is None:
                    continue      # 位置待补：不判失效，但会在 --list 里标 TODO
                try:
                    lines = io.open(p, encoding="utf-8", errors="replace").read().split("\n")
                    if isinstance(ln, str):
                        # needle：按内容找行（行号会漂，内容不会）
                        if not any(ln in L for L in lines):
                            bad.append({"ns": ns, "action": act, "writer": "%s（needle %s）" % (rel, ln),
                                        "why": "写入器里已找不到该内容锚（写入器改了或该动作被删）"})
                    elif ln > len(lines) or ('"%s"' % act) not in lines[ln - 1]:
                        bad.append({"ns": ns, "action": act, "writer": "%s:%s" % (rel, ln),
                                    "why": "该行已不含 \"%s\"（行号漂了或写入器改了）" % act})
                except OSError as e:
                    bad.append({"ns": ns, "action": act, "writer": rel, "why": str(e)})
    return bad


def scan_ledger(path=LEDGER):
    """按 action 分组统计未声明项，并给每组填「写入器」列。"""
    rows = _read_rows(path)
    exempt_keys = {(e["id"], e["by"], e["action"]) for e in EXEMPT}
    groups = {}
    total_rows = len(rows)
    for lineno, r in rows:
        if not isinstance(r, dict):
            continue
        act = r.get("action")
        if act is None:
            continue
        if act in declared_set("row"):
            continue
        key = (r.get("id") or r.get("task_id"), r.get("by") or r.get("updated_by"), act)
        g = groups.setdefault(act, {"n": 0, "rows": [], "bys": set(), "exempt_n": 0, "unclaimed_n": 0})
        g["n"] += 1
        g["rows"].append({"line": lineno, "id": key[0], "by": key[1], "ts": r.get("updated_ts")})
        if key[1]:
            g["bys"].add(key[1])
        if key in exempt_keys:
            g["exempt_n"] += 1
    for act, g in groups.items():
        writers = find_writers(act)
        g["writers"] = writers
        g["unclaimed_n"] = g["n"] - g["exempt_n"]
        # 无写入器且无认领人 ⇒ "无写入器可声明"
        g["no_writer"] = (not writers)
        g["no_claimant"] = (not g["bys"])
    return {"total_rows": total_rows, "groups": groups}


def check_write(row, ns="row", writer="tools/task-update.py"):
    """AC⑦ 事前门：写侧调用。返回错误列表（空=放行）。

    只管得到**经过本门**的通道；绕过门的直写门看不见 —— 所以事前门不能替代事后判据。
    """
    errs = []
    act = row.get("action") if ns == "row" else row.get("action")
    if act is not None and act not in declared_set(ns):
        errs.append("E_ACTION_UNDECLARED: %s 的 action=%r 不在声明表（写入器 %s）" % (ns, act, writer))
    return errs


def cmd_list():
    print("声明表（%d 个命名空间）" % len(DECLARED))
    for ns, acts in DECLARED.items():
        print("  [%s] %d 个动作值" % (ns, len(acts)))
        for act, refs in sorted(acts.items()):
            w = ", ".join("%s[%s]" % (r[0], r[1] if r[1] else "待补") for r in refs)
            print("    %-16s ← %s" % (act, w))
    print("  豁免清单 %d 条（只收有认领人的历史行）" % len(EXEMPT))
    for e in EXEMPT:
        print("    %s by=%s action=%s card=%s" % (e["id"], e["by"], e["action"], e["card"]))
    return 0


def cmd_verify():
    bad = verify_declarations()
    print("域=%s｜坏项(声明失效)=%d｜通过=%s" % ("声明表", len(bad), "YES" if not bad else "NO"))
    for b in bad:
        print("  ★ %s/%s ← %s：%s" % (b["ns"], b["action"], b["writer"], b["why"]))
    return 0 if not bad else 1


def cmd_undeclared(path=LEDGER):
    r = scan_ledger(path)
    total_bad = sum(g["unclaimed_n"] for g in r["groups"].values())
    print("域=%s｜坏项(未声明未豁免)=%d｜通过=%s" % (
        os.path.relpath(path, ROOT) if path.startswith(ROOT) else path,
        total_bad, "YES" if not total_bad else "NO"))
    print("  台账 %d 行｜未声明动作值 %d 组" % (r["total_rows"], len(r["groups"])))
    for act, g in sorted(r["groups"].items(), key=lambda x: -x[1]["n"]):
        wcol = ("%s" % ", ".join("%s:%s" % w for w in g["writers"])) if g["writers"] else "**无写入器可声明**"
        if not g["writers"] and g["bys"]:
            wcol += "（有认领人，无工具通道 ⇒ 人工直写）"
        print("  「%s」%d 条（豁免 %d｜未豁免 %d）｜写入器：%s｜认领人：%s" % (
            act, g["n"], g["exempt_n"], g["unclaimed_n"], wcol,
            ", ".join(sorted(g["bys"])) or "**无认领人**"))
        for row in g["rows"][:3]:
            print("      行%-6d %-22s by=%-12s %s" % (row["line"], row["id"], row["by"], row["ts"]))
        if g["n"] > 3:
            print("      … 另 %d 条" % (g["n"] - 3))
    if any(g["no_writer"] and g["unclaimed_n"] for g in r["groups"].values()):
        print("  ★ 有动作值「查不到写入器」且未豁免 —— 不得因'历史上就有'进豁免清单（否则把没人认账制度化）")
    return 0 if not total_bad else 1


def cmd_enumerate(path=LEDGER):
    have, none = enumerate_ch_actions(path)
    known = set(BASELINE_NO_WRITER)
    new_none = sorted(set(none) - known)
    n_have = sum(v[0] for v in have.values())
    n_none = sum(v[0] for v in none.values())
    print("域=%s（change_history[].action）｜坏项=新增无写入器动作值 %d 个｜通过=%s" % (
        os.path.relpath(path, ROOT) if path.startswith(ROOT) else path,
        len(new_none), "YES" if not new_none else "NO"))
    print("  值域 %d 个｜有写入器 %d 个（%d 条）｜无写入器 %d 个（%d 条，其中基线内 %d 个）" % (
        len(have) + len(none), len(have), n_have, len(none), n_none, len(set(none) & known)))
    print("  ★ 量法：值域取自台账；写入器取自 tools/ scripts/ 源码扫描（排除 test 件与本判据件）")
    print("  ★ 棘轮：无写入器**基线 %d 个值已冻结**（历史事实，append-only 不可改）；只对**新增值**判红" % len(known))
    if new_none:
        print("  【新增无写入器动作值】")
        for v in new_none:
            print("    ★ %-30s %d 条" % (v, none[v][0]))
    gone = sorted(known - set(none))
    if gone:
        print("  （基线内已消失 %d 个值：%s）" % (len(gone), ", ".join(gone[:5])))
    return 0 if not new_none else 1


def cmd_trace(path=LEDGER):
    rows = trace_rows(path)
    lag = [r for r in rows if r["kind"] == "lag"]
    ahead = [r for r in rows if r["kind"] == "ch_ahead"]
    ok = [r for r in rows if r["kind"] == "ok"]
    noch = [r for r in rows if r["kind"] == "no_ch"]
    # 卡级：按 id 折叠（取该 id 最后一行）
    byid = {}
    for r in rows:
        byid[r["id"]] = r
    card_lag = [r for r in byid.values() if r["kind"] == "lag"]
    print("域=%s（updated_ts vs 末条 ch ts，阈值 %ds）｜坏项(行级滞后)=%d｜通过=%s" % (
        os.path.relpath(path, ROOT) if path.startswith(ROOT) else path,
        TRACE_THRESHOLD_SEC, len(lag), "NO" if lag else "YES"))
    print("  行级：总 %d｜ok %d｜滞后 %d｜ch 领先(不算无痕) %d｜ch 空 %d" % (
        len(rows), len(ok), len(lag), len(ahead), len(noch)))
    print("  卡级：fold %d｜滞后 %d（★ 行级与卡级必须分开报：同一批数据两个分母）" % (
        len(byid), len(card_lag)))
    for r in sorted(lag, key=lambda x: -(x["lag_s"] or 0))[:12]:
        print("    行%-6d %-24s 滞后 %.1f h" % (r["line"], r["id"], (r["lag_s"] or 0) / 3600))
    return 0 if not lag else 1


def cmd_selftest():
    """AC⑦ 正控/负控。不碰真台账：只测纯函数 + 真 append_row 的拒写路径。"""
    ok, bad = 0, []

    def chk(name, cond, detail=""):
        nonlocal ok
        if cond:
            ok += 1
        else:
            bad.append("%s %s" % (name, detail))

    # 负控 1：未声明 action 必须被拒
    chk("负控 直写未声明 action=note_append 被拒",
        bool(check_write({"action": "note_append"})), check_write({"action": "note_append"}))
    # 负控 2：编一个从未出现过的 action 也必须被拒
    chk("负控 编造 action=xxx_new 被拒", bool(check_write({"action": "xxx_new"})))
    # 正控 1/2：两个合法写入器各写一次须放行
    chk("正控 写入器A sign_verdict 放行", not check_write({"action": "sign_verdict"}, "row", "tools/auto-president-todo.py"))
    chk("正控 写入器B status_change 放行", not check_write({"action": "status_change"}, "history", "tools/task-update.py"))
    # 命名空间隔离：sign_verdict 不是 history 的合法值
    chk("域隔离 sign_verdict 在 history 域被拒", bool(check_write({"action": "sign_verdict"}, "history")))
    chk("域隔离 status_change 在 row 域被拒", bool(check_write({"action": "status_change"}, "row")))
    # 声明有效性
    bad_decl = verify_declarations()
    chk("所有声明仍指向真实字面", not bad_decl, bad_decl[:2])
    # 豁免清单不得吸收无认领人
    chk("豁免清单每条都有 by 与 approved_by",
        all(e.get("by") and e.get("approved_by") for e in EXEMPT))

    print(json.dumps({"rc": 0 if not bad else 1, "ok": ok, "bad": len(bad), "failed": bad,
                      "_note": "事前门只管经过 append_row 的通道；绕过门的直写门看不见"},
                     ensure_ascii=False, indent=1))
    return 0 if not bad else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--undeclared", action="store_true")
    ap.add_argument("--ledger", default=LEDGER)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--enumerate", action="store_true")
    ap.add_argument("--trace", action="store_true")
    a = ap.parse_args()
    if a.list:
        return cmd_list()
    if a.verify:
        return cmd_verify()
    if a.undeclared:
        return cmd_undeclared(a.ledger)
    if a.enumerate:
        return cmd_enumerate(a.ledger)
    if a.trace:
        return cmd_trace(a.ledger)
    if a.selftest:
        return cmd_selftest()
    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
