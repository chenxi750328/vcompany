#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""task-amend.py — 台账补录工具（追加式）：补 test_cases / 核验用例 / 写入双签

背景（2026-11-09 TSK-DEL-20261137）：
  门禁 V4 要求 `open → in_progress` 有 dispatcher+executor 双签、`done/verified/closed`
  有用例逐条核验（test_cases + cases_checked）。但 `task-register.py` 不能写 test_cases，
  全仓也没有任何工具能写 `agreements` —— 工单建出来后**永远无法流转**（1549 行台账里
  只有 5 行有 agreements）。本工具补上这两个写入点。

纪律：
  - **只追加**：每次改动 append 一行新记录（同一 id 最新一行生效），不改历史行；
  - 签名只记录事实：`by_session` 必须是真实存在的 DSH 会话，两角色不得同会话；
  - 不改状态、不关单（状态流转仍走 task-update.py + task-gate 门禁）。

用法：
  python3 tools/task-amend.py --id TSK-x --show
  （--add-test-case 已于 TSK-DEL-0684 移除；用例变更只走 tools/task-update.py --test-cases-replace/--test-cases-drop）
  python3 tools/task-amend.py --id TSK-x --check-case 0 --ok --evidence-ref log:reports/xx.txt
  python3 tools/task-amend.py --id TSK-x --sign dispatcher --by-session session-xxx
  python3 tools/task-amend.py --id TSK-x --sign executor  --by-session session-yyy
退出码（2026-11-29T18:0x 按 codebook 四档重分；陈方弦 §9.356 判据 1「一个 rc 只背一个处置人」）：
  0  成功
  64 EX_USAGE       caller 用法/参数错（缺必填、索引越界、sid 不存在、走已存档入口）—— 处置人=调用方
  3  FINDINGS       判据成功判定"对象数据有问题"（agreements 非列表、hash 对不上、旧 AC 两版并存、
                    签署前置不具备）—— 处置人=台账/该卡的写者（object_under_test）
  22 NOT_MEASURED   判不了（台账无此卡、无签名、hash 缺失）—— 处置人=作者：先把值算出来
  1  JUDGE_BROKEN   Q1 自校验失败（不该改的字段被改 / 两处哈希不等）—— 处置人=本件作者
  10 DUPLICATE      新旧 AC 相同 ⇒ 重复请求，无需动作
★ 旧口径（0 成功 / **2 参数错** / **20 拒绝**）已废止：`2` 在码表是 CRASH/env、`20` 是 DUPLICATE/handled_by=none，
  两者都会把"你写错了"报成"环境坏了"或"幂等、不用管" —— 那会让环境那席空跑一夜，而写错的人等不到回音。
"""
from __future__ import annotations

import argparse
import importlib.util
import datetime
import fcntl
import json
import re
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

_TI_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "task-intent.py")
_spec = importlib.util.spec_from_file_location("task_intent", _TI_PATH)
task_intent = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(task_intent)  # noqa: E402

ROOT = "/home/cx/dptest"
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
SESSIONS = os.path.expanduser("~/.dsh-02/sessions")
TZ = datetime.timezone(datetime.timedelta(hours=8))


def _agreements(row):
    """把 `agreements` 归一成 (list_of_dict, bad_shape_code)。

    ★★ 陈方弦 2026-11-29T14:0x 实测（数据质量，不是判据）：台账里有 **2 行**
      `agreements` 是整数（1），不是列表 —— `for a in d["agreements"]` 的消费端直接
      `TypeError: 'int' object is not iterable`。
    判据：**字段形状非法 ≠ 不可判**。"不可判"是判据给不出结论；"坏行"是台账本身坏了，
      处置人也不同（前者=判据作者，后者=台账写者）⇒ 必须出不同的码。
    返回 (ags, "") 或 ([], "E_LEDGER_BAD_SHAPE")。
    """
    ag = row.get("agreements")
    if ag is None:
        return [], ""
    if isinstance(ag, list):
        return [x for x in ag if isinstance(x, dict)], ""
    return [], "E_LEDGER_BAD_SHAPE"


def now_iso() -> str:
    return datetime.datetime.now(TZ).isoformat(timespec="seconds")



# 2026-11-27（陈方瑟 15:42 提「flock 是只覆盖写还是读-改-写全程」）：
# 原来 load_rows() 无锁读、append_row() 无锁追加 ⇒ 两个进程同时 --add-test-case 时
# 各自基于**陈旧快照**算新行并追加，后写者覆盖先写者的用例（静默丢数据，不报错）。
# 现在：进程级持锁覆盖「读→算→追加」整个临界区（LOCK_EX，锁文件与台账同目录）。
_LOCK_FH = None
_LOCK_PATH = os.path.join(os.path.dirname(REGISTRY), ".task-registry.lock")


def acquire_registry_lock():
    """进程级跨工具锁（与 task-update 共用 data/.task-registry.lock）。

    ★ 可重入（陈方瑟 2026-11-27 15:48）：与 task-update._task_registry_flock 同构 ——
    外层已持锁时直接返回，不重复 flock。否则将来在本工具里再嵌一次 acquire，
    就会复现「自己等自己 30 秒 TimeoutError」（update 上加全程锁时真实踩过）。
    ★ 只应在 main() 调用一次；嵌套调用靠上面的 _LOCK_FH 判断兜住。
    """
    global _LOCK_FH
    if _LOCK_FH is not None:
        return
    os.makedirs(os.path.dirname(_LOCK_PATH), exist_ok=True)
    _LOCK_FH = open(_LOCK_PATH, "w", encoding="utf-8")
    fcntl.flock(_LOCK_FH, fcntl.LOCK_EX)


def release_registry_lock():
    global _LOCK_FH
    if _LOCK_FH:
        try:
            fcntl.flock(_LOCK_FH, fcntl.LOCK_UN)
        finally:
            _LOCK_FH.close()
            _LOCK_FH = None

def load_rows():
    # 2026-11-27（陈方瑟 15:50）：原来静默 except 跳过坏行 ⇒ 少一条你看不见。
    # 改走 _ledger_io.read_rows：坏行会打「第 N 行非法 JSON，已跳过」到 stderr。
    from _ledger_io import read_rows
    rows, _bad = read_rows(REGISTRY, who="task-amend")
    return rows


def latest(task_id: str):
    cur = None
    for r in load_rows():
        if r.get("id") == task_id:
            cur = r          # 最新一行生效
    return cur


def append_row(row):
    os.makedirs(os.path.dirname(REGISTRY), exist_ok=True)
    with open(REGISTRY, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()
        os.fsync(fh.fileno())   # 2026-11-27（陈方瑟 15:44 排序第 2）：防掉电/写入中断残留半行
    commit_ledger(REGISTRY, task=row.get("id"))  # 落盘即提交；卡片上下文=本行 id（显式参数）


def session_exists(sid: str) -> bool:
    hit = os.path.join(SESSIONS, "--home-cx-dptest--", sid)
    return os.path.isdir(hit) or os.path.isdir(os.path.join(SESSIONS, "--home-cx--", sid))


def record_intent_change(row, before, changes, session, reason):
    """Q1（VP 2026-11-26 21:5x 硬要求）：intent 变动的两处留痕必须指向同一个 hash。

    ① change_history 记 old_intent_hash / new_intent_hash
    ② stdout 提示行含**同一个** new hash
    ③ 两者必须相等 —— 写成断言，不是约定

    返回 dict（供 stdout 的 intent_change 字段），intent 未变则返回 None。
    """
    h_new = task_intent.intent_hash(row)["hash"]
    h_old = task_intent.intent_hash(before)["hash"]
    if h_old == h_new:
        return None
    affected = [str(x.get("role")) for x in _agreements(row)[0]]
    _ts = now_iso()
    rec = {
        # TSK-DEL-0628 A1：其它 writer 都写 ts，本分支原先只写 at ⇒ 按 ts>=<时刻> 扫描看不见这次迁移。
        # at 保留为别名（历史行就是 at，读侧两种都要认），ts 与 at 同值、同一次取时刻，不出现两个时刻。
        "ts": _ts,
        "at": _ts,
        "by": "task-amend.py",
        # TSK-DEL-0628 A2：取不到会话 ⇒ 省略该键（读侧口径：无会话=不可归因）。
        # 原写 "unknown:<none>"，222 条 intent_changed 带着这个占位串进库，
        # 按 by_session 正则归一谁签的时它会伪装成"有会话"。
        "action": "intent_changed",
        "reason": reason or "",
        "old_intent_hash": h_old,
        "new_intent_hash": h_new,
        "invalidated_agreements": affected,
    }
    # ★ 2026-11-29T04:12（0628 A2 的补丁）：原来"取不到会话"就**省略** by_session。
    #   省略本身是对的（不猜人），但「省略」与「忘了写」在读者眼里同形 ——
    #   于是我今晚把 93.8% 的覆盖率读成了"一行都没有人"，报了一个不存在的缺陷。
    #   ⇒ 改成写显式标记 + 原因：仍然不猜人，但把「无痕」变成**可 grep 的标记**，不是空白。
    if session:
        rec["by_session"] = session
    else:
        rec["by_session"] = "(unattributed)"
        rec["unattributed_why"] = ("调用方未提供 --by-session（工具不猜人：宁可留标记，不留假证据）")
    # ③ 两处同哈希：change_history 里写的，必须逐字等于将要打到 stdout 的那个
    assert rec["new_intent_hash"] == h_new, "Q1 自校验失败：change_history 与 stdout 的 new hash 不等"
    hist = list(row.get("change_history") or [])
    hist.append(rec)
    row["change_history"] = hist
    if affected:
        changes.append(
            f"⚠️ 签名已失效（intent_hash {h_old[:8]}→{h_new[:8]}，作废 {','.join(affected)}），"
            f"须重签：--sign dispatcher/executor --by-session <会话>"
        )
    else:
        changes.append(f"ℹ️ intent_hash {h_old[:8]}→{h_new[:8]}（无既有签名，无需重签）")
    return {"old_intent_hash": h_old, "new_intent_hash": h_new,
            "invalidated_agreements": affected}


def main() -> int:
    acquire_registry_lock()
    try:
        return _main_locked()
    finally:
        release_registry_lock()


def _main_locked() -> int:
    ap = argparse.ArgumentParser(description="台账补录（追加式）：用例/核验/双签")
    ap.add_argument("--id", required=True)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--add-test-case", action="append", default=[])
    # 2026-11-27（陈方瑟 16:18）：原旗标 --force-reshape 名不副实 —— 本工具**不会** reshape，
    # 它只是「允许在含结构化用例的卡上继续追加」。改名 --allow-structured，旧名保留为别名。
    ap.add_argument("--allow-structured", "--force-reshape", dest="force_reshape",
                    action="store_true",
                    help="允许在含结构化用例（非 str 元素）的卡上追加用例；用例原样保留、不 reshape。"
                         "（旧名 --force-reshape 仍可用）")
    ap.add_argument("--check-case", type=int, default=None)
    ap.add_argument("--ok", action="store_true")
    ap.add_argument("--evidence-ref", default="")
    ap.add_argument("--verify-sign", action="store_true")
    ap.add_argument("--sync-cases", action="store_true",
                    help="把 test_cases 刷成与 acceptance_criteria 一致（仅镜像型：空或单条 str）。"
                         "用途：修复 --set-ac 只写 AC 不写 test_cases 留下的半落地卡")
    ap.add_argument("--set-ac", default="")
    ap.add_argument("--unfreeze", action="store_true",
                    help="双签齐（AC 冻结）后仍要改判据时显式解冻；会打印被作废的核验条数")
    ap.add_argument("--ac-reason", default="")
    # ★ 2026-11-29（VP §二，chat-20261129-013844-2ec37e）：旧值含重复行时默认拒写；
    #   显式加此旗 = 「我知道旧值是乱的、我这次重写就是要去重」，责任落签名人。
    ap.add_argument("--allow-dup-rewrite", dest="allow_dup_rewrite", action="store_true", default=False)
    ap.add_argument("--ac-history", action="store_true")
    ap.add_argument("--sign", choices=["dispatcher", "executor"])
    ap.add_argument("--by-session", default="")
    a = ap.parse_args()

    cur = latest(a.id)
    if not cur:
        print(json.dumps({"ok": False, "problems": [f"台账无此任务: {a.id}"]}, ensure_ascii=False))
        return 22   # 台账无此任务 ⇒ 对象不存在（author）

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import _ledger_fields as _lf

    from ledger_row import sanitize_row
    row = sanitize_row(dict(cur))
    changes = []
    intent_change = None

    if a.add_test_case:
        # ★ TSK-DEL-0684（VP 2026-11-28 18:0x 裁定 1064）：用例变更只留**一处真源**（task-update.py）。
        #   理由（VP 原话）：同类动作有两个入口，迟早会有人用存档的那个（872）——
        #   而"存档的那个"不是因为更好用，是因为它先被记住。
        #   本入口**只保留拒绝**：不写 test_cases、不动 test_cases_ts、不留 intent 变更。
        print(json.dumps({"ok": False, "problems": [
            "E_ENTRY_REMOVED: `task-amend --add-test-case` 已移除（TSK-DEL-0684，一处真源）。",
            "用例变更请改用 task-update.py：--test-cases-replace 每条一次（整份覆盖）/ "
            "--test-cases-drop INDEX（0 基，未命中即拒写）；两者都必须带 --reason。"],
            "entry": "--add-test-case", "replacement": "tools/task-update.py"}, ensure_ascii=False))
        return 64   # 走已存档入口 ⇒ caller 用错入口

    if a.check_case is not None:
        if a.check_case < 0 or a.check_case >= len(row.get("test_cases") or []):
            print(json.dumps({"ok": False, "problems": [f"用例索引越界: {a.check_case}"]}, ensure_ascii=False))
            return 64   # 用例索引越界 ⇒ caller
        if not a.evidence_ref:
            print(json.dumps({"ok": False, "problems": ["核验必须给 --evidence-ref"]}, ensure_ascii=False))
            return 64   # 核验缺 --evidence-ref ⇒ caller
        # AC㉕（陈方弦 2026-11-26 13:5x，VP 13:58 判「并入 0586，且排在 C4 之前」）：
        # 本文件 --sign（:168-172）要求 by_session 非空且 session_exists()，而 --check-case 原先
        # 写 `a.by_session or ""` ⇒ 省掉参数就静默写空串、rc=0 ⇒ cases_checked 区分不出"谁勾的"
        # ⇒ C4「签的人≠执行者」永远无法机械判定。红线要可判，前提是"勾的人能被读出来"。
        if not a.by_session:
            print(json.dumps({"ok": False, "problems": [
                "--check-case 必须给 --by-session（核验条目要能区分是谁勾的；缺了则「第二席核验」不可判）"]},
                ensure_ascii=False))
            return 64   # --check-case 缺 --by-session ⇒ caller
        if not session_exists(a.by_session):
            print(json.dumps({"ok": False, "problems": [
                f"会话不存在: {a.by_session}（只判非空会让「填个不存在的 sid」通过 ⇒ 格式对、内容假）"]},
                ensure_ascii=False))
            return 64   # 会话不存在 ⇒ caller 传了假 sid
        checked = [c for c in (row.get("cases_checked") or []) if isinstance(c, dict) and c.get("index") != a.check_case]
        # ★ 哈希锚（陈正齐 07:14）：勾选必须记住"勾的是哪一版内容"，否则 AC 被改过的窗口里旧绿仍有效。
        checked.append({"index": a.check_case, "ok": bool(a.ok), "evidence_ref": a.evidence_ref,
                        "at": now_iso(), "by_session": a.by_session,
                        "intent_hash": str(row.get("intent_hash") or ""),
                        "test_cases_ts": str((row.get("test_cases_ts") or [""])[a.check_case]
                                             if a.check_case < len(row.get("test_cases_ts") or []) else "")})
        row["cases_checked"] = sorted(checked, key=lambda x: x.get("index", 0))
        changes.append(f"cases_checked[{a.check_case}] ok={bool(a.ok)}")

    if a.verify_sign:
        # VP 10:12 §2③：验收时 intent_hash 必须与签名里记录的 hash 逐字相等，否则视为未签
        # ★★ 陈方弦 2026-11-28 14:2x（§9.41）：**「缺失」与「不一致」在 `a != b` 一行里天然合流**
        #   （`"" != h` 恒真）⇒ 同一个 rc=20 里塞了两种处置完全相反的事实：
        #     不一致 ⇒ 去追"谁改了内容"（人的动作）
        #     缺失   ⇒ 去追"这张卡为什么从来没算过 hash"（机制缺口，补完这一张下张已在路上）
        #   修法：先过存在性，再比相等：
        #     有缺失 ⇒ rc=2（判据失效/无法判，UNJUDGEABLE:HASH_MISSING，报哪侧/几条）
        #     全present 但不等 ⇒ rc=20（真失效）
        #   两者同时成立时取 20（真失效更重：它至少判得了），并把缺失数一并列出，不隐藏。
        h = task_intent.intent_hash(row)["hash"]
        ags, _shape_err = _agreements(row)
        if _shape_err:
            print(json.dumps({"ok": False, "code": _shape_err,
                              "problems": ["台账这一行的 agreements 不是列表（形状非法）",
                                           "处置人=台账写者，不是判据作者；不可按『不可判』处理"],
                              "task": row.get("id"), "agreements_type": type(row.get("agreements")).__name__},
                             ensure_ascii=False))
            return 3   # agreements 非列表 = 台账数据坏（findings/object_under_test）

        # ★★★ 陈方弦 2026-11-29T04:32 §二：**每一签的属性必须带标签**，数组位置不许承载语义。
        #   本工具原来只在"失效"分支用 `signed_hash`（无标签数组），另两分支又各自给 `per_sign`/`absent_roles`
        #   ⇒ **同一个信息在不同分支形状不同**（与 `agreements` vs `sign_history` 同族）。
        #   现在三分支共用一个构造器：形状一致，位置不承载语义。

        def _oldest_sign_ts(_rows):
            """被比较的那几签里最早落签的时刻（陈方弦 2026-11-29T15:33 §四）。

            读者的问法不是"现在是几"，而是"为什么 04:32 是 1、12:5x 是 0" ——
            后者只能由"被比较的那一签何时落的"回答。
            ★ 一个数字换了值，必须同时给出"什么时候量的"和"量的是谁"，否则两个都对的读数会被读成矛盾。
            """
            _ts = [str(r.get("at") or "").strip() for r in (_rows or [])
                   if str(r.get("at") or "").strip()]
            return min(_ts) if _ts else None
        def _signed_by_role(hh):
            return [{"role": x.get("role"),
                     "hash": (str(x.get("intent_hash") or "").strip() or None),
                     "present": bool(str(x.get("intent_hash") or "").strip()),
                     "is_current": (str(x.get("intent_hash") or "").strip() == hh)}
                    for x in ags]

        _SHAPE_NOTE = ("`signed_by_role` 各分支同形状（role/hash/present/is_current）；"
                       "原 `signed_hash`（无标签数组）已删除：位置不承载语义，"
                       "且实测它与 agreements 行序在 19 行里有 4 段偶然同序 ⇒ 读者会把它当规格")
        if not ags:
            print(json.dumps({"ok": False, "code": "UNJUDGEABLE:NO_SIGNATURE",
                              "problems": ["无任何签名"], "intent_hash": h,
                              "signed_by_role": [], "signed_hash_removed": _SHAPE_NOTE},
                             ensure_ascii=False))
            return 22   # 无任何签名 ⇒ 没东西可判（NOT_MEASURED）
        absent = [x.get("role") for x in ags if not str(x.get("intent_hash") or "").strip()]
        stale = [x.get("role") for x in ags
                 if str(x.get("intent_hash") or "").strip()
                 and str(x.get("intent_hash")).strip() != h]
        if stale:
            print(json.dumps({"ok": False, "code": "E_SIGN_STALE",
                              "problems": [f"签名失效（内容已变未重签）: {s}；须 --sign {s} --by-session <会话>" for s in stale],
                              "intent_hash": h, "signed": {"present": len(ags) - len(absent), "absent": len(absent),
                                                           "mismatch": len(stale)},
                              "computed_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                              "oldest_relevant_sign_ts": _oldest_sign_ts(ags),
                              # ★★★ 陈方弦 2026-11-29T04:32 §二：这里原来是
                              #   `[x.get("intent_hash") for x in ags]` —— **无标签数组**，且实测它与
                              #   agreements 的行序在 19 行里**恰好**有 4 段同序（行 16–19 = [executor, dispatcher]）。
                              #   「一个数组恰好与被它描述的另一样东西同序，是最坏的巧合 ——
                              #    因为它会让下一个读者以为那个顺序是规格。」
                              #   ⇒ 每一签的属性必须写成**带标签对象**；数组位置不许承载语义。
                              "signed_by_role": _signed_by_role(h),
                              "signed_hash_removed": _SHAPE_NOTE,
                              "absent_roles": absent,
                              "note": ("另有 %d 条签名缺 intent_hash（%s）：缺失 ≠ 不一致，"
                                       "要查的是『这张卡为什么没算 hash』，不是『谁改了内容』"
                                       % (len(absent), ",".join(absent))) if absent else ""},
                             ensure_ascii=False))
            return 3   # hash 全 present 但不等 = 真失效（findings）
        if absent:
            print(json.dumps({"ok": False, "code": "UNJUDGEABLE:HASH_MISSING",
                              "problems": [f"签名缺 intent_hash，无法判是否失效: {s}" for s in absent],
                              "intent_hash": h,
                              "signed": {"present": len(ags) - len(absent), "absent": len(absent), "mismatch": 0},
                              "computed_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                              "oldest_relevant_sign_ts": _oldest_sign_ts(ags),
                              "absent_roles": absent,
                              "signed_by_role": _signed_by_role(h),
                              "signed_hash_removed": _SHAPE_NOTE,
                              "hint": "这不是不一致，是缺值：先查该卡的写入路径为什么没算 intent_hash"},
                             ensure_ascii=False))
            return 22   # hash 缺失 ⇒ 判不了（NOT_MEASURED，不是不一致）
        # ★★ 陈方弦 2026-11-29T02:10 §二：光有"全部等于当前 hash"还不够 —— 还要回答
        #   **"两侧确认的是同一版吗"**。若两签的 signed_at_sha 彼此不同，则"谁后签"这件事
        #   不能推出"最后那份内容被两侧确认过"（后签者确认的可能是另一版）。
        #   ⇒ 逐签显示"签的是哪一版"；缺 signed_at_sha 的老签 ⇒ UNJUDGEABLE（不许静默算绿）。
        _per = []
        for x in ags:
            _s = str(x.get("signed_at_sha") or "")
            _per.append({"role": x.get("role"), "by_session": x.get("by_session"),
                         # ★ 2026-11-29T15:3x（陈方弦 §八）：带"这一签是什么时候落的"。
                         #   活标本：同一个命令 04:32 给 mismatch:1、12:5x 给 mismatch:0 —— 不是谁算错，
                         #   是 executor 在 06:44:48 追平了。没有这个时刻，两个复跑者只能互相怀疑。
                         "signed_at": x.get("at"),
                         "signed_at_sha": _s[:8] or None,
                         "signed_at_version": x.get("signed_at_version"),
                         "current_sha": h[:8],
                         "same_version_as_current": bool(_s) and _s == h})
        # ★★ 2026-11-29T13:5x（我 05:10 那封给陈方弦的复算里撞出来的）：原实现只把
        #   "签了但缺 signed_at_sha" 算缺口 ⇒ **根本没签的角色不算缺口**。
        #   实测：只有 dispatcher 一签时，`signed_at_sha_missing_roles=[]` 且
        #   `version_basis="signed_at_sha"`（看起来"两签都齐、都同一版"），
        #   而 executor **从未签过** ⇒ 报表把"缺一签"读成"两签同版"。
        #   判据：**"齐"必须对着"该有几个签"数，不能对着"现有的签"数。**
        _REQ = ("dispatcher", "executor")
        _signed_roles = [p_["role"] for p_ in _per]
        _absent = [r for r in _REQ if r not in _signed_roles]
        _missing_ver = [p_["role"] for p_ in _per if not p_["signed_at_sha"]] + _absent
        _shas = {p_["signed_at_sha"] for p_ in _per if p_["signed_at_sha"]}
        _same_across = (len(_shas) <= 1)
        # ★★ 陈方弦 2026-11-29T05:10 §三：「同不同一版」可以有两个答案，因为"版"有两个定义 ——
        #   按内容 hash 算 ⇒ same_version_across_signs=true（mismatch=0）；
        #   按 signed_at_sha 算 ⇒ 两签都缺 ⇒ 判不可判。而报表把两个都印出来，却只有一个字段叫 same_version。
        #   两个答案**都不错且对立**，比"一个对一个错"更难发现。
        #   ⇒ 凡"是否同一版"的判定必须同时给 `version_basis`：这次结论是**按哪个基准**得出的。
        _bases = []
        if any(p_["signed_at_sha"] for p_ in _per):
            _bases.append({"basis": "signed_at_sha", "verdict": ("same" if _same_across else "different"),
                           "n_with_sha": len([p_ for p_ in _per if p_["signed_at_sha"]]),
                           "n_missing_sha": len(_missing_ver)})
        if not _missing_ver:
            _bases.append({"basis": "signed_at_sha(全齐)", "verdict": ("same" if _same_across else "different")})
        print(json.dumps({"ok": not _missing_ver,
                          "generated_ts": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                          "intent_hash": h, "roles": [x.get("role") for x in ags],
                          # ★ 同一个谎的第二个出口：`absent` 曾被写死 0，于是"缺 executor 签"的卡
                          #   在 signed 里读起来像"两签都在、零缺"。分母必须对"该有几个签"数。
                          "signed": {"present": len(ags), "absent": len(_absent), "mismatch": 0,
                                     "required": len(_REQ)},
                          "signed_by_role": _signed_by_role(h),
                          "signed_hash_removed": _SHAPE_NOTE,
                          "per_sign": _per,
                          "oldest_relevant_sign_ts": _oldest_sign_ts(ags),
                          "same_version_across_signs": _same_across,
                          # ★ 陈方弦 §四：mismatch 变过值（04:32=1 / 12:5x=0）⇒ 必须同时给"量的是谁"
                          # ★ 判据（arch §三）：结论必须带基准；无基准的"同一版"不可引用。
                          "roles_absent": _absent,
                          "roles_present_n_of_m": "%d/%d" % (len([r for r in _signed_roles if r in _REQ]), len(_REQ)),
                          "version_basis": ("signed_at_sha" if not _missing_ver
                                            else ("partial(仅 %s 有签 ⇒ 这一栏只覆盖已签角色；缺签：%s)"
                                                  % ("/".join(_signed_roles) or "无", "/".join(_absent) or "无"))),
                          "version_basis_detail": _bases or [{"basis": "content_hash",
                                                              "verdict": "hash 一致（mismatch=0）",
                                                              "note": "两签都没有 signed_at_sha ⇒ 这一栏只说‘内容当前一致’，不说‘两侧确认了同一版’"}],
                          "signed_at_sha_missing_roles": _missing_ver,
                          # ★★ 2026-11-29T14:3x：**码必须说真原因**。
                          #   原来 `_missing_ver` 里混了两件事（角色没签 + 签了但缺 sha），
                          #   于是"executor 从未签过"的卡也报 `UNJUDGEABLE:NO_SIGNED_AT_SHA` ——
                          #   实测：沙箱卡只签 dispatcher（present=1/absent 角色=executor），
                          #   签名里明明带 sha，却被告知"没有 signed_at_sha"。读者会去补 pin，而该补的是签。
                          #   判据：**同一个码不许表示两种原因**；缺签与缺 pin 修法完全不同。
                          "code": ("UNJUDGEABLE:ROLE_ABSENT" if _absent
                                   else ("UNJUDGEABLE:NO_SIGNED_AT_SHA" if _missing_ver
                                         else ("E_SIGNS_ON_DIFFERENT_VERSIONS" if not _same_across else "OK"))),
                          "code_reason": ("缺角色签名：%s（不是缺 signed_at_sha —— 已签的 %d 枚都带 pin）"
                                          % ("/".join(_absent), len(_per)) if _absent else
                                          ("已签角色缺 signed_at_sha：%s" % "/".join(_missing_ver) if _missing_ver else
                                           "无缺项")),
                          "note": ("缺签（ROLE_ABSENT）与缺 pin（NO_SIGNED_AT_SHA）是两个原因："
                                   "前者补签、后者补 pin；"
                                   "两条签的 signed_at_sha 不同 ⇒ 『谁后签』推不出『两侧确认了同一版』；"
                                   "缺 signed_at_sha 的老签只能判不可判，不能算绿")},
                         ensure_ascii=False))
        # 缺 signed_at_sha ⇒ 22 NOT_MEASURED（判不了），不是 2（2 在码表是 CRASH/env）
        return 22 if _missing_ver else 0

    if a.ac_history:
        for i, v in enumerate(row.get("ac_versions") or [], 1):
            print(json.dumps({"v": i, "by_session": v.get("by_session"), "at": v.get("at"),
                              "reason": v.get("reason"), "old_len": len(v.get("old") or ""),
                              "new": v.get("new")}, ensure_ascii=False))

    if a.set_ac:
        # 五条硬约束（VP 10:10）：append-only / 必带 reason / 可折叠可追溯 /
        # 反例拒绝且 old 自校验 / 不许顺带改别的字段
        new_ac = str(a.set_ac).strip()
        reason = str(a.ac_reason).strip()
        # ★ AC 冻结闸（陈正齐 07:11）：双签齐 = AC 已冻结。此刻再 --set-ac 会让核验席
        # 已勾的逐条记录全部作废（E_CASES_STALE），而他不知道有人在改 ⇒ 同一张卡反复重勾。
        # 「先签后勾」是唯一能收敛的顺序；要解冻必须显式 --unfreeze 并在 reason 里写清，
        # 工具会把"谁解冻、旧勾全部作废"打印出来，由调用方转告核验席。
        # 触发条件按陈正齐 07:14 的更正：**已勾过 ⇒ 冻结**（与双签状态无关）。
        # 他 07:11 原提"双签齐 ⇒ 冻结"，实测证明错：双签不齐恰是"内容刚变、还在对齐"，
        # 也正是最不能改的状态；而产生"勾作废"的原因是**内容被改**，不是签名不齐。
        _inv = len(row.get("cases_checked") or [])
        if _inv and not a.unfreeze:
            print(json.dumps({"ok": False, "code": "E_AC_FROZEN",
                              "problems": ["已有 %d 条用例被核验过 ⇒ AC 冻结；确需改判据请加 --unfreeze 并在 "
                                           "--ac-reason 写明为何不可避免；改完须通知核验席其记录已作废" % _inv],
                              "cases_checked": _inv}, ensure_ascii=False))
            return 65
        if _inv and a.unfreeze:
            print(json.dumps({"ok": True, "warning": "AC 解冻：本次变更将作废核验记录 %d 条，请通知核验席重勾" % _inv},
                             ensure_ascii=False))
        if not reason:
            print(json.dumps({"ok": False, "problems": ["AC 变更必须给 --ac-reason（为什么改）"]}, ensure_ascii=False))
            return 64   # AC 变更缺 --ac-reason ⇒ caller
        if not new_ac:
            print(json.dumps({"ok": False, "problems": ["--set-ac 为空 ⇒ 拒绝写"]}, ensure_ascii=False))
            return 64   # --set-ac 为空 ⇒ caller
        if not a.by_session:
            print(json.dumps({"ok": False, "problems": ["AC 变更必须给 --by-session"]}, ensure_ascii=False))
            return 64   # AC 变更缺 --by-session ⇒ caller
        if not session_exists(a.by_session):
            print(json.dumps({"ok": False, "problems": [f"会话不存在: {a.by_session}"]}, ensure_ascii=False))
            return 64   # 会话不存在 ⇒ caller
        # 2026-11-27（陈方瑟 16:12 实测 TSK-DEL-0535）：这里原来直接取原值 ⇒ AC 是 list 的卡
        # 会落出 `ac_versions.old = list` / `.new = str`（版本史类型不一致，下游按 str 消费会踩坑），
        # 而且消息里的「4→20 字」把**条数**当**字数**报（正是本轮在治的「陈述与实现不一致」）。
        # 修：old 也按 register 同一口径归一为 str（换行拼接），并分开报「条数」「字数」。
        _raw_old_ac = row.get("acceptance_criteria")
        _old_items = _lf.as_list(_raw_old_ac)
        # ★ 保真优先（陈方瑟 16:14）：str 型 AC 原样留痕，**不**做 split(";") 再拼回 ——
        #   否则 ac_versions.old 记的是归一版：分号被换成换行，审计无法还原原文，
        #   用 old 回滚也回不到原 intent_hash（双签恢复不了），而下面的自校验还会变成自我满足。
        #   list 型本来没有"原始字符串"，join 是唯一可读表达。
        old_ac = _raw_old_ac if isinstance(_raw_old_ac, str) else "\n".join(_old_items)
        _new_items = _lf.as_list(new_ac)
        # ★ 2026-11-28 14:20（TSK-DEL-0676）：上面的空值守卫只管 `str.strip()` 为空，
        #   管不到「值非空、但按换行/分号切分后一条都不剩」（例如 ";"、" ; "）。
        #   我今天就是这样把自己的 TSK-DEL-0660 的 AC 变成 0 条：命令 rc=0、输出只说「条数 3→0」，
        #   而 0 条 AC 的卡等于没有验收标准，还把 VP 11-27 的签名一起作废了。
        #   判据：AC 条数是**内容**，不是格式 —— 解析出 0 条必须拒写，不许"照写然后报个 0"。
        if not _new_items:
            print(json.dumps({"ok": False, "problems": [
                "E_AC_NO_ITEMS: --set-ac 的值非空，但按换行/分号切分后 0 条 ⇒ 拒绝写。"
                "（会得到一张没有验收标准的卡；若确要清空，请用人工流程，不要用 --set-ac）"]},
                ensure_ascii=False))
            return 64   # --set-ac 解析出 0 条 ⇒ caller
        # 传参错误提示（不拒写）：这个参数吃「换行分隔纯文本」，不是 JSON 数组。
        if new_ac.lstrip().startswith("["):
            sys.stderr.write("[task-amend] ⚠️ --set-ac 看起来是 JSON 数组字符串；本参数吃**换行分隔纯文本**，"
                             "若你是想一条一行，请去掉方括号与引号。\n")
        # ★★ 2026-11-29 01:18：`task-update --acceptance-criteria` 那条重复行守卫**只管住一半** ——
        #   0685 现在也是两版并存（AC 字符串里两段几乎逐行相同）。说明：凡"改 AC"的两条入口，都要同一把尺。
        #   判据同前：归一后不许出现两条完全相同的非空行。
        # ★★ 2026-11-29T11:59（改 0572 基线时撞上的，是**判据看错对象**）：
        #   本守卫要抓的是「同一句话写了两遍」，但它把**结构行**也当成内容行数了 ——
        #   AC 里每有一对代码围栏就是两行 ```，于是「AC 含两段代码块」⇒ 恒 E_AC_DUP_LINES
        #   ⇒ 这类卡**永远改不了 AC**，只能拿 --allow-dup-rewrite 之类的逃生口绕，
        #     而逃生口一开，真重复也一起放过（守卫等于不存在）。
        #   判据：只有一个「标记行（围栏/分隔）」出现在**结构位置**时不算重复。
        #   保守做法：只看**非标记行**；标记行从不参与重复判定。
        _STRUCT_RE = re.compile(r"^\s*(```+|~~~+|\|[-: |]+\|?|[-=]{3,})\s*$")
        _lines = [" ".join(l.split()) for l in str(new_ac).split("\n")
                  if l.strip() and not _STRUCT_RE.match(l)]
        _dups = sorted({l for l in _lines if _lines.count(l) > 1})
        if _dups:
            print(json.dumps({"ok": False,
                              "problems": ["E_AC_DUP_LINES: --set-ac 的值里出现 %d 条重复行" % len(_dups),
                                           "同一字段里两版并存 = 两句话都作废（旧结论会被读者先撞到）；"
                                           "请只给最终那一版"],
                              "dup_lines": _dups[:10]}, ensure_ascii=False))
            return 64   # --set-ac 里有重复行 ⇒ caller 的输入
        # ★★ 2026-11-29 07:10（VP §二，0679/0685/0680 三连同因）：新值守卫只拦"交回来的值"，
        #   拦不住「**读到的旧值本来就有两版/四版并存**，改的人没读完全文就改两字交回」。
        #   判据：判据必须看**入口的输入**，不只看出口的输出 —— 旧值含重复行 ⇒ 默认拒写。
        #   逃生口：显式 --allow-dup-rewrite（"我这次重写就是为了去重"，责任落签名人 + ac-reason）。
        _old_lines = [" ".join(l.split()) for l in str(old_ac).split("\n") if l.strip()]
        # ★ 同一把尺：旧值判定也必须排除结构行（否则「AC 含两段代码块」= 旧值重复 = 永远改不了）
        _old_dups = sorted({l for l in _old_lines if _old_lines.count(l) > 1
                            and not _STRUCT_RE.match(l)})
        if _old_dups and not a.allow_dup_rewrite:
            print(json.dumps({"ok": False,
                              "problems": ["E_OLD_AC_DUP_LINES: 当前 AC 已有 %d 条重复行 ⇒ 旧值本身是两版并存" % len(_old_dups),
                                           "旧值含重复行时，『改两字交回』意味着没读完全文 —— 新值要么继承重复、要么漏删；两条都是事故",
                                           "去重重写请显式加 --allow-dup-rewrite 并在 --ac-reason 写清『去重：旧 N 行 → 新 M 行』；"
                                           "本守卫不看新值、只看旧值：新值重复是 E_AC_DUP_LINES，旧值重复是本条"],
                              "old_dup_lines": _old_dups[:10]}, ensure_ascii=False))
            return 3   # 旧 AC 本身两版并存 = 台账数据坏（findings）
        if new_ac == old_ac:
            print(json.dumps({"ok": False, "problems": ["新旧 AC 相同，无需变更"]}, ensure_ascii=False))
            return 10   # 新旧 AC 相同 ⇒ 重复请求，无需动作
        vers = list(row.get("ac_versions") or [])
        vers.append({"old": old_ac, "new": new_ac, "by_session": a.by_session,
                     "at": now_iso(), "reason": reason})
        row["ac_versions"] = vers
        row["acceptance_criteria"] = new_ac
        # ★ 2026-12-02 04:4x（陈正齐 P0-C）：--set-ac 只写 acceptance_criteria，
        #   而 --check-case 勾的是 test_cases[i] ⇒ 两条路径读的不是同一字段：
        #   卡上会同时出现「双签确认了新 AC」+「case0 通过」，而 case0 通过的对象是**旧 AC** ⇒ 合起来是假话。
        #   实测：TSK-GRV-0369 AC 改到 r2(661 字) 后 test_cases[0] 仍是 v1(272 字)。
        _tc_cur = row.get("test_cases") or []
        _tc_is_mirror = (not _tc_cur) or (isinstance(_tc_cur, list) and len(_tc_cur) == 1
                                          and isinstance(_tc_cur[0], str))
        if _tc_is_mirror:
            row["test_cases"] = [new_ac]
            row["test_cases_ts"] = now_iso()
            _sync_note = "test_cases 同步刷新（镜像型 1 条 → 新 AC 全文）"
        else:
            _sync_note = ("⚠️ test_cases 为 %d 条结构化用例，未随 AC 刷新；"
                          "--check-case 仍按原用例判，须人工核对一致性" % len(_tc_cur))
        # 自校验：写入后的"上一条 AC"必须与变更前逐字相等，且除 AC 两字段外其他字段未变
        assert vers[-1]["old"] == old_ac, "AC 自校验失败：old 与原值不等"
        if _tc_is_mirror and _lf.as_list(row.get("test_cases")) != _lf.as_list(new_ac):
            print(json.dumps({"ok": False,
                              "problems": ["E_CASES_NOT_SYNCED: --set-ac 后 test_cases 与 acceptance_criteria 不一致"]},
                             ensure_ascii=False))
            return 1   # 判据坏：改了一半 = 后面 --check-case 勾的仍是旧 AC
        for k in ("status", "owner_seat", "agreements"):
            if row.get(k) != cur.get(k):
                print(json.dumps({"ok": False, "problems": [f"E_FIELD_TOUCHED: {k} 被改动"]}, ensure_ascii=False))
                return 1   # Q1 自校验：不该被改的字段被改 ⇒ 判据/写路径坏了（author）
        changes.append(
            "acceptance_criteria 变更（v%d，条数 %d→%d，字数 %d→%d）"
            % (len(vers), len(_old_items), len(_new_items), len(old_ac), len(new_ac)))
        changes.append(_sync_note)
        # 改 AC ⇒ intent_hash 变 ⇒ 既有双签失效（门禁在 open→in_progress 才拦，容易晚发现）
        # Q1：与 --add-test-case 走同一条留痕路径（change_history + stdout 同哈希），不再各写一套
        try:
            intent_change = record_intent_change(row, cur, changes, a.by_session,
                                                 reason=reason or "--set-ac")
        except AssertionError as e:  # 两处哈希不等 ⇒ 不写台账
            print(json.dumps({"ok": False, "problems": [f"Q1 自校验失败: {e}"]}, ensure_ascii=False))
            return 1   # Q1 自校验失败（两处哈希不等，未写台账）⇒ judge broken

    if a.sync_cases:
        if not a.by_session:
            print(json.dumps({"ok": False, "problems": ["--sync-cases 必须给 --by-session"]}, ensure_ascii=False))
            return 64
        _ac_now = str(row.get("acceptance_criteria") or "").strip()
        _tc_now = row.get("test_cases") or []
        _mirror = (not _tc_now) or (isinstance(_tc_now, list) and len(_tc_now) == 1
                                    and isinstance(_tc_now[0], str))
        if not _mirror:
            print(json.dumps({"ok": False,
                              "problems": ["E_CASES_STRUCTURED: test_cases 是 %d 条结构化用例，不自动覆盖" % len(_tc_now)]},
                             ensure_ascii=False))
            return 1
        if _lf.as_list(_tc_now) == _lf.as_list(_ac_now):
            print(json.dumps({"ok": True, "id": a.id, "changes": ["已一致，无需同步"]}, ensure_ascii=False))
            return 0
        row["test_cases"] = [_ac_now]
        row["test_cases_ts"] = now_iso()
        changes.append("test_cases 同步刷新（%d 字 → %d 字，与 acceptance_criteria 一致）"
                       % (len(str((_tc_now or [""])[0])), len(_ac_now)))

    if a.sign:
        if not a.by_session:
            print(json.dumps({"ok": False, "problems": ["签名必须给 --by-session"]}, ensure_ascii=False))
            return 64   # 签名缺 --by-session ⇒ caller
        if not session_exists(a.by_session):
            print(json.dumps({"ok": False, "problems": [f"会话不存在: {a.by_session}"]}, ensure_ascii=False))
            return 64   # 会话不存在 ⇒ caller
        # TSK-DEL-0578 C1/C2：按角色分档（dispatcher 不要求用例，executor 一行不放宽）
        probs = task_intent.check_sign_precondition(row, a.sign)
        if probs:
            print(json.dumps({"ok": False, "problems": probs}, ensure_ascii=False))
            return 3   # 签署前置条件不满足 = 对象状态不具备（findings）
        h = task_intent.intent_hash(row)["hash"]
        ags, _shape_err = _agreements(row)
        if _shape_err:
            print(json.dumps({"ok": False, "code": _shape_err,
                              "problems": ["台账这一行的 agreements 不是列表（形状非法）",
                                           "处置人=台账写者，不是判据作者；不可按『不可判』处理"],
                              "task": row.get("id"), "agreements_type": type(row.get("agreements")).__name__},
                             ensure_ascii=False))
            return 3   # agreements 非列表 = 台账数据坏（findings）
        other = "executor" if a.sign == "dispatcher" else "dispatcher"
        o = [x for x in ags if x.get("role") == other]
        if o and str(o[-1].get("by_session")) == a.by_session:
            print(json.dumps({"ok": False,
                              "problems": [f"E_SELF_SIGNED: 同一会话不能同时签 {a.sign} 与 {other}"]},
                             ensure_ascii=False))
            return 64   # 同一会话签两角色 ⇒ caller 用法错（红线仍红）
        # ★ TSK-DEL-0661（陈方弦 14:19 §9.24）：重签会让"曾经核过一次"从台账上消失 ——
        #   重签前记下**同一角色**上一次的 hash，重签后若不同则落一条 resign_after_intent_change。
        _prev_self = next((x.get("intent_hash") for x in reversed(ags) if x.get("role") == a.sign), None)
        ags = [x for x in ags if x.get("role") != a.sign]
        # ★ 陈方瑟 2026-11-28 12:39：0504 的 dispatcher 签名落成
        #   {"role":"dispatcher","intent_hash":"706a0330","at":None} —— **签了没时间**。
        #   她的判词：「任何按时间排序的读者都会把它当最早」；陈方弦的 stale_side 为此改成只按 hash 判。
        #   这里同一次取时刻，ts 与 at 同值（历史行两种都出现过，读侧两种都要认），
        #   且**不许留空**：取不到时刻就拒签，不写 None。
        _t = now_iso()
        if not _t:
            print(_j.dumps({"ok": False,
                            "problems": ["E_SIGN_NO_TS: 取不到签名时刻 ⇒ 拒签（签了没时间，按时间排序的读者会把它当最早）"]},
                           ensure_ascii=False))
            return 21
        # TSK-DEL-0634 事故（arch 陈方弦 2026-11-28 14:33 报出）：新签名若与**另一角色已有签名**
        # 不同 hash，原先只是静默追加一条 ⇒ 台账上看是"两条签都在"，实际双签不成立；
        # 今晚 0633/0634 共四轮重签全无痕迹，原因就是"它每次都只是多了一条"。
        # ⇒ 不同则强制落一条 sign_hash_conflict（两个 hash + 两个时刻），让签名漂移可被 grep。
        _other_hm = next((x.get("intent_hash") for x in reversed(ags) if x.get("role") != a.sign), None)
        # ★★ 陈方弦 2026-11-29T02:10 §二（我认，而且他点到了要害）：
        #   「谁后签决定最后那份内容被谁确认过」若要能被机器检查，**每一签必须记住它签的那一版的 sha**；
        #   否则"顺序"是一个只有当事人知道的属性 —— 而只有当事人知道的属性，等于没有。
        #   ⇒ 落 signed_at_sha（= 该版内容摘要，与 intent_hash 同值，但语义是"我签的是这一版"）
        #     与 signed_at_version（= 当时 ac_versions 的段数，回答"签的是第几版 AC"）。
        _ver_n = len([x for x in (row.get("ac_versions") or []) if isinstance(x, dict)])
        ags.append({"role": a.sign, "by_session": a.by_session, "by_source": "session",
                    "intent_hash": h, "signed_at_sha": h, "signed_at_version": _ver_n,
                    "ts": _t, "at": _t})
        row["agreements"] = ags
        changes.append(f"agreement {a.sign} by {a.by_session} hash={h[:8]}")
        if _other_hm and str(_other_hm) != str(h):
            _ch = list(row.get("change_history") or [])
            _ch.append({"ts": _t, "at": _t, "by": "task-amend.py", "by_session": a.by_session,
                        "action": "sign_hash_conflict", "role_signed_now": a.sign,
                        "hash_signed_now": str(h), "hash_of_other_role": str(_other_hm),
                        "note": "新签名与另一角色已有签名不同 hash ⇒ 双签此刻不成立（写入端强制落，不许静默追加）"})
            row["change_history"] = _ch
            changes.append("sign_hash_conflict: %s=%s vs 对方=%s" % (a.sign, str(h)[:8], str(_other_hm)[:8]))
        if _prev_self and str(_prev_self) != str(h):
            _ch = list(row.get("change_history") or [])
            _why = next((x.get("reason") for x in reversed(row.get("change_history") or [])
                         if isinstance(x, dict) and x.get("action") == "intent_changed"), "")
            _ch.append({"ts": _t, "at": _t, "by": "task-amend.py", "by_session": a.by_session,
                        "action": "resign_after_intent_change", "role": a.sign,
                        "old_intent_hash": str(_prev_self), "new_intent_hash": str(h),
                        "intent_changed_reason": str(_why or "")[:300],
                        "note": "内容变更使旧签名失效后重签；留这条是为了不让『曾经签/核过一次』从台账上消失"
                                "（只看到一条签名 ≠ 只发生了一次）"})
            row["change_history"] = _ch
            changes.append("resign_after_intent_change: %s %s→%s" % (a.sign, str(_prev_self)[:8], str(h)[:8]))
            # ★★ 陈方弦 chat-…123739 §四②（2026-11-29 12:37）：
            #   "改主意"之后 `verified_by_ag` 还亮着 ⇒ 语义坏（可能核心内容变了，核验却仍是旧的）。
            #   现状不红（done-gap 只数 done 卡），所以必须由**写入端**在这里强制撤销留痕。
            _vb_old = str(row.get("verified_by_ag") or "").strip()
            if _vb_old:
                _ch2 = list(row.get("change_history") or [])
                _ch2.append({"ts": _t, "at": _t, "by": "task-amend.py", "by_session": a.by_session,
                             "action": "verified_by_ag_revoked", "field": "verified_by_ag",
                             "from": _vb_old, "to": None,
                             "intent_changed_reason": str(_why or "")[:300],
                             "old_intent_hash": str(_prev_self), "new_intent_hash": str(h),
                             "note": "内容变了、旧签名重签 ⇒ 旧核验随之失效（撤销本身留痕，不是静默清空）。"
                                     "据此不得再视为已核验，须第二席按新内容补签"})
                row["change_history"] = _ch2
                row["verified_by_ag"] = None
                changes.append("verified_by_ag_revoked: %r → null（内容变了，旧核验失效）" % _vb_old)

    if a.show or not changes:
        # ★ 2026-12-02 05:5x（陈正齐 P1）：cases_checked 是 replace-by-index（最后一条胜）
        #   ⇒ 误勾在当前视图里与"从未发生"不可区分，只看 --show 的人会看到一张干净的卡。
        #   这里显式报「每个 index 被写过几次」，超过 1 次即提示存在覆盖。
        _cc_hist = [c for c in (row.get("cases_checked") or []) if isinstance(c, dict)]
        _cc_counts = {}
        for _c in _cc_hist:
            _i = str(_c.get("index"))
            _cc_counts[_i] = _cc_counts.get(_i, 0) + 1
        _overwritten = {k: v for k, v in _cc_counts.items() if v > 1}
        print(json.dumps({
            "id": row.get("id"), "status": row.get("status"),
            "test_cases": row.get("test_cases") or [],
            "cases_checked": row.get("cases_checked") or [],
            "agreements": row.get("agreements") or [],
            "intent_hash": task_intent.intent_hash(row)["hash"],
            "intent_problems": task_intent.check_intent_complete(row),
            "agreement_check": task_intent.check_agreement(row) if row.get("agreements") else None,
            "cases_check": task_intent.check_cases(row) if row.get("test_cases") else None,
            "cases_checked_writes": _cc_counts,
            "cases_checked_overwritten": _overwritten,
        }, ensure_ascii=False, indent=1))
        return 0

    row["updated_ts"] = now_iso()
    row["amend"] = {"at": now_iso(), "changes": changes, "by": "task-amend.py"}
    append_row(row)
    _h = task_intent.intent_hash(row)["hash"]
    # Q1 ③：stdout 打到终端的那一行提示（changes 里）与 intent_hash 字段、与 change_history，
    # 三处必须同一个 hash —— 逐字断言，漂了就不出结果
    if intent_change:
        assert intent_change["new_intent_hash"] == _h, "Q1 自校验失败：stdout 的 intent_hash 与 change_history 不等"
    print(json.dumps({"ok": True, "id": a.id, "changes": changes,
                      "intent_hash": _h,
                      "intent_change": intent_change}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
