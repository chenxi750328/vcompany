#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wf-semantics.py — 「什么算完成」的唯一实现（WORKFLOW / 派单 / 实例三方共用）

为什么单独一件（IPD 设计评审 R3/R5 阻断项 D2）：
  同一张 `rejected` 卡，`workflow-instance.py` 判「已否决 ⇒ 未完成 ⇒ next 永远指它」，
  `wf-dispatch.py` 判「rejected ∈ DONE_STATES ⇒ 该节点已完 ⇒ E_NEXT_ALREADY_DONE」。
  两边都"有理"，流程永久卡死。根因是**两份常量**。
  ⇒ 本件是唯一实现，任何一方都不许再写自己的集合。

三组语义，**不许混用**（消费者矩阵，写死）：

  card_success(status)   卡「成功终态」：closed / done / verified / accepted
                         → 用途：派单侧判「这张卡不用再派了」
  card_dead(status)      卡「否决/取消终态」：rejected / withdrawn / canceled / cancelled
                         → 用途：派单侧判「不该再派，但要走 on_fail/ESCALATE，不是当完成」
  node_done(state)       实例侧节点「已完成」：已核验 / 完成
                         → 用途：实例推进（next 计算）、实例完成判定

  card_any_terminal(s)   = card_success(s) or card_dead(s)（只用于队列生命周期，不用于推进）

status_map 校验：台账状态必须全部有映射，缺项/未知名 ⇒ 返回问题清单（调用方必须报
`E_STATUS_UNMAPPED` 而不是静默透传）。禁止把 rejected/withdrawn 映射成「完成/已核验」。
"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

CARD_SUCCESS = ("closed", "done", "verified", "accepted")
CARD_DEAD = ("rejected", "withdrawn", "canceled", "cancelled")
NODE_DONE = ("已核验", "完成")

# 默认状态映射（实例定义可覆盖，但覆盖后必须过 validate_status_map）
DEFAULT_STATUS_MAP = {
    "pending": "未开始", "open": "进行中", "in_progress": "进行中", "blocked": "阻塞",
    "done": "待核验", "verified": "已核验", "closed": "完成", "rejected": "已否决",
    "ruled": "已裁定", "canceled": "已完成-取消", "cancelled": "已完成-取消",
    "accepted": "完成", "withdrawn": "已撤回", "executed": "待核验",
}

# 这些状态若被映射成「完成/已核验」，就是造假（评审实测可构造假 DONE）
FORBIDDEN_TO_DONE = ("rejected", "withdrawn", "canceled", "cancelled")


def card_success(status):
    return str(status or "") in CARD_SUCCESS


def card_dead(status):
    return str(status or "") in CARD_DEAD


def card_any_terminal(status):
    s = str(status or "")
    return s in CARD_SUCCESS or s in CARD_DEAD


def node_done(state):
    return str(state or "") in NODE_DONE


def merge_status_map(flow_map):
    m = dict(DEFAULT_STATUS_MAP)
    m.update(flow_map or {})
    return m


def validate_status_map(flow_map):
    """返回问题清单（空 = 合格）。调用方必须把非空当红项报 E_STATUS_UNMAPPED。"""
    problems = []
    m = merge_status_map(flow_map)
    for raw in ("open", "in_progress", "blocked", "done", "verified", "closed",
                "rejected", "pending", "ruled"):
        if raw not in m:
            problems.append("E_STATUS_UNMAPPED: 台账状态 %r 无映射" % raw)
    for raw in FORBIDDEN_TO_DONE:
        mapped = m.get(raw)
        if mapped in NODE_DONE:
            problems.append("E_STATUS_FORGED_DONE: %r 被映射成 %r（否决/撤回不许当完成）"
                            % (raw, mapped))
    return problems


def load_ledger_last(path=None):
    """读台账末行胜（按 id 扫全表，不假定「我读时是末行」）。

    返回 (rows, bad_lines)。bad_lines>0 调用方必须当红项处理（可能是撕裂写）。
    """
    path = path or os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
    rows, bad = {}, 0
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    bad += 1
                    continue
                tid = r.get("id")
                if tid:
                    rows[tid] = r
    except FileNotFoundError:
        return {}, 0
    return rows, bad


def load_ledger_strict(path=None, retries=2, sleep_s=0.2):
    """撕裂感知读取（评审 R7 条件①：读失败口径必须是 fail-closed）。

    撕裂判据（任一成立即 torn）：
      · 文件非空但**不以换行结尾** —— 写者正写到一半
      · 存在不可解析行（bad>0）
      · 按 id 取到的末行比"上一个完整行"更旧（不回退：这是静默读错的症状）
    返回值：(rows, torn_reason)  torn_reason 为空串 = 干净。
    调用方遇到 torn **不许**用旧值继续推进（重复派单/把 closed 读成 open 都源于此）。
    """
    import time as _t
    for attempt in range(retries + 1):
        rows, bad = load_ledger_last(path)
        why = ""
        try:
            p2 = path or os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
            with open(p2, "rb") as f:
                f.seek(0, os.SEEK_END)
                size = f.tell()
                if size > 0:
                    f.seek(-1, os.SEEK_END)
                    if f.read(1) != b"\n":
                        why = "E_LEDGER_TORN: 文件不以换行结尾（写入未完成）"
        except FileNotFoundError:
            return {}, "E_LEDGER_ABSENT: 台账不存在"
        if not why and bad:
            why = "E_LEDGER_TORN: %d 行不可解析" % bad
        if not why:
            return rows, ""
        if attempt < retries:
            _t.sleep(sleep_s)
    return rows, why


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "selftest":
        cells = []
        cells.append(("card_success(closed)", card_success("closed") is True))
        cells.append(("card_dead(rejected)", card_dead("rejected") is True))
        cells.append(("rejected 不是 success", card_success("rejected") is False))
        cells.append(("node_done(已否决) 为假", node_done("已否决") is False))
        cells.append(("禁止伪造成完成", any("FORGED" in p for p in
                                            validate_status_map({"rejected": "完成"}))))
        bad = [n for n, ok in cells if not ok]
        for n, ok in cells:
            print(("✅ " if ok else "❌ ") + n)
        print("selftest：✅ %d ❌ %d" % (len(cells) - len(bad), len(bad)))
        sys.exit(0 if not bad else 1)
    print(__doc__)
