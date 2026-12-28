#!/usr/bin/env python3
"""task-history-backfill.py —— 补记一条**因机制缺陷丢失**的 change_history 动作行（重建行）

背景：2026-11-29 06:44:48 有一次 executor 重签（TSK-DEL-0680）落盘了 `agreements`，
而 `change_history` 里没有对应 action —— 当时的 task-sign.py 不写动作行（机制已修，历史不可追）。
陈方弦 2026-11-29 §9.363（commit 70f322d1）裁定：**可以补记，但必须自标为重建**，六条边界：

  ① 只能追加，绝不改原行（重建行是"新的一行"，不是"把旧行补全"）
  ② 必须自标 reconstructed=true + reconstructed_from（可 grep 的依据）+ reconstructed_by
  ③ ★ 必须两个时间戳：event_ts（事件发生时刻）+ event_ts_kind（observed/inferred）
     ＋ ts（这一行**实际写入**时刻）—— 只有一个时间戳时，读者会把它当成当时写下的
  ④ 原文空白必须仍可见：original_action=null + gap_acknowledged=true
  ⑤ 命名复用：只许 history_backfill_reconstructed / history_backfill_retracted
  ⑥ 可撤回：追加 history_backfill_retracted 引用前一条 ts，绝不删行

本件的判据全部机械执行（不是注释）：
  E_NOT_A_GAP        —— 该 event_ts 已经有一条 action ⇒ 不存在缺口，拒补（防"凭空补一条"）
  E_BASIS_UNGREPPABLE —— reconstructed_from 指向的文件不存在，或文件里 grep 不到 task_id 与 event_ts
  E_BAD_EVENT_TS_KIND —— event_ts_kind 不在 {observed, inferred}
  E_NAME_NOT_ALLOWED  —— action 不在固定词表
  E_RETRACT_NEEDS_REF —— 撤回必须给 --retract-of（被撤回那条的 ts）
零写保证：任何一条不满足 ⇒ 台账 sha256 不变（测试里断言）。

用法：
  python3 tools/task-history-backfill.py --task TSK-DEL-0680 \
      --event-ts 2026-11-29T06:44:48+08:00 --event-ts-kind inferred \
      --from "data/task-registry.jsonl#TSK-DEL-0680.agreements[role=executor].at=2026-11-29T06:44:48.136049+08:00" \
      --why "当时 task-sign.py 不写动作行（机制 2026-11-29 已修），此行为据 agreements 重建" \
      --by chenxiaojiu/DP [--dry-run]
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")

ALLOWED_ACTIONS = ("history_backfill_reconstructed", "history_backfill_retracted")
ALLOWED_TS_KIND = ("observed", "inferred")


def now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def rows():
    out = []
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out


def last_row(task):
    got = None
    for r in rows():
        if str(r.get("id")) == task:
            got = r
    return got


def sha_of_registry():
    h = hashlib.sha256()
    with open(REG, "rb") as f:
        h.update(f.read())
    return h.hexdigest()


def _norm_ts(ts):
    """把 '2026-11-29T06:44:48+08:00' 与 '2026-11-29T06:44:48.136049+08:00' 归一到同一分钟级前缀。"""
    s = str(ts or "").strip()
    return s[:19]


def check_basis(basis, task, event_ts):
    """reconstructed_from 必须可 grep：文件存在，且文件里同时能搜到 task_id 与 event_ts 的前 19 位。"""
    if "#" not in basis:
        return False, "E_BASIS_UNGREPPABLE"
    path = basis.split("#", 1)[0]
    ap = path if os.path.isabs(path) else os.path.join(ROOT, path)
    if not os.path.exists(ap):
        return False, "E_BASIS_UNGREPPABLE"
    try:
        body = open(ap, encoding="utf-8", errors="ignore").read()
    except OSError:
        return False, "E_BASIS_UNGREPPABLE"
    if task not in body or _norm_ts(event_ts) not in body:
        return False, "E_BASIS_UNGREPPABLE"
    return True, ""


def basis_is_machine_readable(basis):
    """`--from` 的 fragment 必须是 **JSON Pointer（RFC 6901）**，不是 prose。

    反例（我 15:42 那一行就是这么写的）：
      `data/task-registry.jsonl#TSK-DEL-0680.agreements[role=executor].at=2026-11-29T06:44:48`
      ⇒ 人读得懂，**机器解析不了**；要复算只能再问一次写这行的人 = 依据没有真正交出去。
    正例：
      `data/task-registry.jsonl#/agreements/-1/at`
      （`-1` 取末元素：末行才是真值，这就是台账口径）

    这条与 §9.362 ② 同族：**位置（人能读的串）冒充归属（机器能解析的指针）**。
    """
    if "#" not in basis:
        return False, "缺少 '#' 片段"
    frag = basis.split("#", 1)[1].strip()
    if not frag:
        return False, "# 后为空"
    if not frag.startswith("/"):
        return False, "片段不是 JSON Pointer（应以 / 开头）：%r" % frag[:60]
    return True, ""


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--task", required=True)
    ap.add_argument("--event-ts", required=True)
    ap.add_argument("--event-ts-kind", required=True)
    ap.add_argument("--from", dest="basis", required=True)
    ap.add_argument("--why", required=True)
    ap.add_argument("--by", required=True)
    ap.add_argument("--action", default="history_backfill_reconstructed")
    ap.add_argument("--retract-of", default="")
    ap.add_argument("--allow-prose-basis", action="store_true",
                    help="允许非 JSON Pointer 的依据串（历史行兼容）；用它就必须在 --why 里写清为什么不能给指针")
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    def bad(code, msg, rc=64, disposition="caller", **kw):
        """拒绝出口：**码只装一个态，处置人由 disposition 点名**（陈方弦 §9.378 通则）。

        ★ 2026-11-29T18:4x 修正：旧实现一律 `return 20`。
          码表 20 = DUPLICATE / handled_by=**none**（幂等，不用管），而这些拒绝每一处都要求有人改东西
          ⇒ 发一个"没人管"的号给一件"必须有人改"的事。arch 给的一句判据：
          **「这条拒绝，重跑一次就过去了吗？」** 是 ⇒ 幂等（10/20）；必须有人先改 ⇒ 不是 20。
        """
        print(json.dumps({"ok": False, "code": code, "rc": rc, "disposition": disposition,
                          "message": msg, **kw}, ensure_ascii=False, indent=1))
        return rc

    if a.action not in ALLOWED_ACTIONS:
        return bad("E_NAME_NOT_ALLOWED", "action 只许 %s（⑤ 命名复用）" % (ALLOWED_ACTIONS,))
    if a.event_ts_kind not in ALLOWED_TS_KIND:
        return bad("E_BAD_EVENT_TS_KIND", "event_ts_kind 只许 %s（③）" % (ALLOWED_TS_KIND,))
    if a.action == "history_backfill_retracted" and not a.retract_of:
        return bad("E_RETRACT_NEEDS_REF", "撤回必须给 --retract-of <被撤回那条的 ts>（⑥）")

    row = last_row(a.task)
    if row is None:
        # 对象不存在 ⇒ 22 NOT_MEASURED（不是"你用法错"，也不是"环境坏"）；卡号是调用方给的 ⇒ caller
        return bad("E_TASK_NOT_FOUND", "台账里没有这张卡：%s" % a.task, rc=22, disposition="caller")

    hist = list(row.get("change_history") or [])
    if a.action == "history_backfill_reconstructed":
        # E_NOT_A_GAP：event_ts 那一刻若已有 action ⇒ 没有缺口，不许补
        same = [h for h in hist if _norm_ts(h.get("ts")) == _norm_ts(a.event_ts)
                or _norm_ts(h.get("event_ts")) == _norm_ts(a.event_ts)]
        if same:
            # 「重跑一次就过去了吗？」⇒ 是：已经有动作了，不需要任何人改 ⇒ 10 ALREADY_EXISTS_IDEMPOTENT
            return bad("E_NOT_A_GAP", "该时刻已有 %d 条动作 ⇒ 不存在缺口，拒补" % len(same),
                       rc=10, disposition="none",
                       existing=[h.get("action") for h in same])
        ok, code = check_basis(a.basis, a.task, a.event_ts)
        if not ok:
            return bad(code, "reconstructed_from 不可 grep（文件不存在，或文件里搜不到 task_id / event_ts）"
                       "：%s" % a.basis)
        _mr, _why_bad = basis_is_machine_readable(a.basis)
        if not _mr and not a.allow_prose_basis:
            # 依据串是**入参取值**，改它的人就是调用方 ⇒ 64 caller（不是 20：这条必须有人改）
            return bad("E_BASIS_NOT_MACHINE_READABLE", rc=64, disposition="caller", msg=
                       "依据串机器解析不了（%s）⇒ 第二席要复算还得再问你一次，等于依据没交出去。"
                       "请写成 RFC 6901 指针，如 `<文件>#/agreements/-1/at`；"
                       "确实只能给人读时加 --allow-prose-basis 并在 --why 里写清原因" % _why_bad)

    entry = {"ts": now(), "action": a.action, "reconstructed": True,
             "reconstructed_from": a.basis, "reconstructed_by": a.by,
             "why": a.why,
             "shape_note": "重建行：ts=实际写入时刻，event_ts=事件发生时刻（%s）—— 只有一个时间戳时，"
                           "读者会把它当成当时写下的（§9.363 ③）" % a.event_ts_kind}
    if a.action == "history_backfill_reconstructed":
        entry.update({"event_ts": a.event_ts, "event_ts_kind": a.event_ts_kind,
                      "original_action": None, "gap_acknowledged": True})
    else:
        entry.update({"event_ts": a.event_ts, "event_ts_kind": a.event_ts_kind,
                      "retract_of": a.retract_of})

    out = dict(row)
    out["change_history"] = hist + [entry]
    sha_before = sha_of_registry()
    if a.dry_run:
        print(json.dumps({"dry_run": True, "task": a.task, "would_append": entry,
                          "registry_sha256": sha_before[:16], "history_n": len(out["change_history"])},
                         ensure_ascii=False, indent=1))
        return 0
    with open(REG, "a", encoding="utf-8") as f:
        f.write(json.dumps(out, ensure_ascii=False) + "\n")
    print(json.dumps({"ok": True, "task": a.task, "appended": entry,
                      "registry_sha256_before": sha_before[:16],
                      "registry_sha256_after": sha_of_registry()[:16]}, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
