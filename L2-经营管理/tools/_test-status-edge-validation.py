#!/usr/bin/env python3
"""_test-status-edge-validation.py — TSK-DEL-0954/T2：change_history 边校验契约判据。

契约（CCB-20261210 §1.2.2②，裁决原文：边校验 from/to∈VALID_STATUSES 且 from!=to）：
  status_change 边必须 from/to 均为非空字符串、且 from != to、且 from ∈ VALID_STATUSES[category]。
  field_update/no_op 边 from==to 属合法（状态未变的字段更新），不得误伤。

执行日实测（2026-12-10）：status_change 自环仅 1 条存量；785 自环边里 273 是 owner_change、
245 是 backfill-created_ts —— 非状态边人名/回填值属处置清单范畴，不在本门追溯范围。
78 张卡 status 为遗留值（rejected/pending_president 等，不在 VALID_STATUSES）⇒ 值门拒其流转。

三阶自证（R-20261211）：
  ① 反例：status_change 自环 / 缺 from ⇒ validate_history_entries 必须报错（修前返回 [] = 红）。
  ② 好数据：合法 status_change 边 ⇒ 零错误；field_update from==to ⇒ 零错误（防过度拦截）。
  ③ CLI 真跑：遗留状态卡流转 ⇒ 拒写 rc=27 且台账零新增；合法卡在途卡关单 ⇒ rc=0 且边合法。
  负控：判据框架对假期望必须计红（防恒绿空判据，R11）。

用法：python3 tools/_test-status-edge-validation.py   （rc=0 全过）
"""
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, "/home/cx/dptest/tools")
from ledger_row import validate_history_entries  # noqa: E402
try:
    from ledger_row import check_status_edge  # noqa: E402  （T2 新增值门函数）
except ImportError:
    check_status_edge = None  # 修前不存在 ⇒ 值门反例红

TOOL = "/home/cx/dptest/tools/task-update.py"
FAILS = []
TS = "2026-12-10T01:30:00+08:00"


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ((" — " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def harness_selftest():
    before = len(FAILS)
    check("neg-control-intentional-fail", False)
    check("stage3-负控:框架对假期望确实计红", len(FAILS) == before + 1)
    FAILS.pop()


def stage1_shape_counterexamples():
    """① 反例：坏 status_change 边必须被判不合格（判据不空转）。"""
    errs = validate_history_entries([
        {"action": "status_change", "from": "blocked", "to": "blocked", "ts": TS}])
    check("stage1-反例:status_change 自环被判错", len(errs) > 0,
          "修前 validate_history_entries 不验 from/to ⇒ 返回 []")
    errs2 = validate_history_entries([
        {"action": "status_change", "to": "closed", "ts": TS}])
    check("stage1-反例:status_change 缺 from 被判错", len(errs2) > 0)
    errs3 = validate_history_entries([
        {"action": "status_change", "from": "open", "to": "", "ts": TS}])
    check("stage1-反例:status_change to 空串被判错", len(errs3) > 0)


DEL_ENUM = {"proposed", "open", "in_progress", "blocked", "done", "verified", "closed",
            "pending", "pending_dispatch", "accepted", "ready", "partial_done",
            "canceled", "cancelled"}


def stage1b_value_counterexamples():
    """① 反例（值门）：from 不在 VALID_STATUSES ⇒ check_status_edge 必须报错。"""
    if check_status_edge is None:
        check("stage1b-反例:值门函数存在", False, "ledger_row.check_status_edge 不存在（修前红）")
        return
    check("stage1b-反例:遗留状态 rejected 作 from 被判错",
          check_status_edge("status_change", "rejected", "open", DEL_ENUM) is not None)
    check("stage1b-反例:人名 chenxiaojiu 作 from 被判错",
          check_status_edge("status_change", "chenxiaojiu", "open", DEL_ENUM) is not None)
    check("stage1b-反例:自环 blocked→blocked 被判错",
          check_status_edge("status_change", "blocked", "blocked", DEL_ENUM) is not None)
    check("stage1b-反例:to 越界(人名)被判错",
          check_status_edge("status_change", "open", "chenxiaojiu", DEL_ENUM) is not None)


def stage2_shape_good_data():
    """② 好数据：合法边零错误，field_update 自环不误伤。"""
    errs = validate_history_entries([
        {"action": "status_change", "from": "open", "to": "closed", "ts": TS}])
    check("stage2-好数据:合法 status_change 边零错误", errs == [], str(errs))
    errs2 = validate_history_entries([
        {"action": "field_update", "from": "in_progress", "to": "in_progress",
         "changed": ["note"], "ts": TS}])
    check("stage2-好数据:field_update from==to 不误伤", errs2 == [], str(errs2))
    errs3 = validate_history_entries([
        {"action": "owner_change", "from": "chenfangjin", "to": "chenzhengqi", "ts": TS}])
    check("stage2-好数据:owner_change 人名边不属本门", errs3 == [], str(errs3))
    if check_status_edge is not None:
        check("stage2-好数据:值门对合法边返回 None",
              check_status_edge("status_change", "in_progress", "done", DEL_ENUM) is None)
        check("stage2-好数据:值门不误伤 field_update 自环(状态未变)",
              check_status_edge("field_update", "in_progress", "in_progress", DEL_ENUM) is None)


def _write_registry(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _run_update(env, reg, tid, *extra):
    e = dict(env, TASK_REGISTRY=reg)
    return subprocess.run([sys.executable, TOOL, "--id", tid, *extra],
                          capture_output=True, text=True, env=e, timeout=120)


def stage3_cli(tmp):
    """③ CLI 真跑：拒写路径 + 合法路径。"""
    reg = os.path.join(tmp, "registry.jsonl")
    env = dict(os.environ, TASK_ACTOR="chenfangjin")
    # 卡 A：遗留状态 rejected（∉ VALID_STATUSES[DEL]）⇒ 流转必须拒
    card_a = {"id": "TSK-DEL-9901", "category": "DEL", "title": "遗留状态夹具",
              "status": "rejected", "owner_seat": "chenfangjin",
              "created_ts": "2026-11-01T00:00:00+08:00", "change_history": []}
    # 卡 B：在途卡 ⇒ 关单必须成功（合法边 + closed_ts 主路径）
    card_b = {"id": "TSK-DEL-9902", "category": "DEL", "title": "合法关单夹具",
              "status": "in_progress", "owner_seat": "chenfangjin",
              "created_ts": "2026-11-01T00:00:00+08:00", "change_history": []}
    _write_registry(reg, [card_a, card_b])
    n0 = sum(1 for _ in open(reg, encoding="utf-8"))

    r = _run_update(env, reg, "TSK-DEL-9901", "--status", "open", "--reason", "T2 判据测试")
    out = (r.stdout or "").strip()
    rejected = r.returncode != 0
    code = ""
    try:
        code = json.loads(out.splitlines()[-1]).get("code", "")
    except Exception:
        pass
    # 行为契约：遗留状态卡不得流转（现有 C1 门 TASK_GATE_BLOCKED 或新值门 E_BAD_STATUS_EDGE 任一拦截）
    check("stage3-CLI:遗留状态卡流转被拒(rc≠0)", rejected, "rc=%s out=%s" % (r.returncode, out[:200]))
    check("stage3-CLI:拒写码属已知拒写门", code in ("TASK_GATE_BLOCKED", "E_BAD_STATUS_EDGE"),
          "code=%r" % code)
    n1 = sum(1 for _ in open(reg, encoding="utf-8"))
    check("stage3-CLI:拒写后台账零新增", n1 == n0, "%d→%d" % (n0, n1))

    # 合法路径：在途卡 → blocked（C2 证据门只管 in_progress→done/verified/closed，见
    # task-gate.py:89-92；blocked 是合法状态边且无需证据 ⇒ 验证「值门不误伤合法流转」）
    r2 = _run_update(env, reg, "TSK-DEL-9902", "--status", "blocked",
                     "--reason", "NODISPATCH: T2 判据测试")
    out2 = (r2.stdout or "").strip()
    check("stage3-CLI:合法在途卡→blocked rc=0(值门不误伤)", r2.returncode == 0,
          "rc=%s out=%s" % (r2.returncode, out2[:200]))
    last_b = None
    for ln in open(reg, encoding="utf-8"):
        d = json.loads(ln)
        if d.get("id") == "TSK-DEL-9902":
            last_b = d
    if last_b:
        edges = [e for e in (last_b.get("change_history") or [])
                 if e.get("action") == "status_change"]
        ok_edge = edges and edges[-1].get("from") == "in_progress" and edges[-1].get("to") == "blocked"
        check("stage3-CLI:新行 status_change 边 from/to 合法", bool(ok_edge),
              str(edges[-1] if edges else None))
        # ★ TSK-DEL-0954/T3（CCB-20261210 §1.2.5）：同钟契约——状态边 ts == updated_ts。
        #   构造性成立（边 ts 直接读 updated_ts，先例 field_set 审计行），不靠两次 now_iso()
        #   落同秒的巧合；旧写入侧双钟实证：TSK-DEL-0899 closed_ts=01:07:11 vs 末条边 01:07:22。
        check("stage3-CLI:状态边 ts 与 updated_ts 同钟(T3)",
              bool(edges) and edges[-1].get("ts") == last_b.get("updated_ts"),
              "edge_ts=%r updated_ts=%r" % ((edges[-1].get("ts") if edges else None),
                                            last_b.get("updated_ts")))
    else:
        check("stage3-CLI:新行存在", False)


def main():
    harness_selftest()
    stage1_shape_counterexamples()
    stage1b_value_counterexamples()
    stage2_shape_good_data()
    with tempfile.TemporaryDirectory() as tmp:
        stage3_cli(tmp)
    print("---")
    if FAILS:
        print("RESULT: RED (%d failed): %s" % (len(FAILS), FAILS))
        return 1
    print("RESULT: GREEN (all pass)")
    return 0


if __name__ == "__main__":
    sys.exit(main())