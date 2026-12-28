#!/usr/bin/env python3
"""_test-backfill-closed-ts.py — TSK-DEL-0954/T5：closed_ts 补录工具判据。

范围（CCB-20261210 §1.2.2① 漏写路径残留处置）：
  status=closed ∧ closed_ts 空 ∧ change_history 有 ≥1 条 to=closed 边 ∧ 末条 to=closed 边 ts ≥ --since
  ⇒ 用**边上的原始 ts 串**补 closed_ts（append 新行，绝不重写存量行）。
  since 之前关单的存量卡 ⇒ 不补（归处置清单 closure-fields-disposition.jsonl）。

三阶自证（R-20261211）：
  ① 反例：夹具卡（closed/无 closed_ts/有 to=closed 边）⇒ 必须被 plan 选中且 apply 后
     closed_ts == 边 ts（不是 now）；原行字节不变（append-only）。
  ② 好数据：已有 closed_ts 的卡 no-op；无边卡 skip；since 前卡 skip；幂等（补完再 plan 为空）。
  负控：判据框架对假期望必须计红（R11）。

用法：python3 tools/_test-backfill-closed-ts.py   （rc=0 全过）
"""
import importlib.util
import json
import os
import sys
import tempfile

sys.path.insert(0, "/home/cx/dptest/tools")
from ledger_row import validate_history_entries  # noqa: E402

TOOL_PATH = "/home/cx/dptest/tools/backfill-closed-ts.py"
SINCE = "2026-11-29T00:00:00+08:00"
FAILS = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + ((" — " + detail) if detail else ""))
    if not cond:
        FAILS.append(name)


def harness_selftest():
    before = len(FAILS)
    check("neg-control-intentional-fail", False)
    check("stage0-负控:框架对假期望确实计红", len(FAILS) == before + 1)
    FAILS.pop()


def _load_tool():
    if not os.path.exists(TOOL_PATH):
        return None
    spec = importlib.util.spec_from_file_location("bcts", TOOL_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fixture_rows():
    return [
        # X：迁移期漏写（11-30 关单，有 to=closed 边）⇒ 必须补
        {"id": "TSK-DEL-9910", "category": "DEL", "title": "夹具X", "status": "closed",
         "closed_ts": None, "created_ts": "2026-11-20T00:00:00+08:00",
         "updated_ts": "2026-11-30T07:55:25+08:00",
         "change_history": [{"action": "status_change", "from": "verified", "to": "closed",
                             "ts": "2026-11-30T07:55:25+08:00", "by": "fixture"}]},
        # Y：已有 closed_ts ⇒ no-op
        {"id": "TSK-DEL-9911", "category": "DEL", "title": "夹具Y", "status": "closed",
         "closed_ts": "2026-11-30T08:00:00+08:00", "created_ts": "2026-11-20T00:00:00+08:00",
         "updated_ts": "2026-11-30T08:00:00+08:00",
         "change_history": [{"action": "status_change", "from": "verified", "to": "closed",
                             "ts": "2026-11-30T08:00:00+08:00", "by": "fixture"}]},
        # Z：closed 但无 to=closed 边（10 月种子卡形态）⇒ skip（归处置清单，不伪造）
        {"id": "TSK-DEL-9912", "category": "DEL", "title": "夹具Z", "status": "closed",
         "closed_ts": None, "created_ts": "2026-10-01T00:00:00+08:00",
         "updated_ts": "2026-10-01T00:00:00+08:00",
         "change_history": [{"action": "status_change", "from": "open", "to": "verified",
                             "ts": "2026-10-01T00:00:00+08:00", "by": "fixture"}]},
        # W：since 前关单 ⇒ skip（存量归处置清单）
        {"id": "TSK-DEL-9913", "category": "DEL", "title": "夹具W", "status": "closed",
         "closed_ts": None, "created_ts": "2026-11-10T00:00:00+08:00",
         "updated_ts": "2026-11-20T00:00:00+08:00",
         "change_history": [{"action": "status_change", "from": "verified", "to": "closed",
                             "ts": "2026-11-20T00:00:00+08:00", "by": "fixture"}]},
    ]


def _write_reg(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def _read_rows(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            ln = ln.strip()
            if ln:
                out.append(json.loads(ln))
    return out


def main():
    harness_selftest()
    bcts = _load_tool()
    if bcts is None:
        check("stage1-反例:工具模块存在", False, "tools/backfill-closed-ts.py 不存在（修前红）")
        print("RESULT: RED (%d failed): %s" % (len(FAILS), FAILS))
        return 1

    with tempfile.TemporaryDirectory() as tmp:
        reg = os.path.join(tmp, "registry.jsonl")
        _write_reg(reg, _fixture_rows())
        raw_before = open(reg, encoding="utf-8").read()

        # ① 反例：plan 必须选中 X（且只选中 X）
        plan = bcts.plan_targets(reg, since=SINCE)
        plan_ids = [p[0] for p in plan]
        check("stage1-反例:漏写卡 X 被 plan 选中", "TSK-DEL-9910" in plan_ids, str(plan_ids))
        check("stage1-反例:已有 closed_ts 的 Y 不选中", "TSK-DEL-9911" not in plan_ids)
        check("stage1-反例:无边卡 Z 不选中(不伪造)", "TSK-DEL-9912" not in plan_ids)
        check("stage1-反例:since 前卡 W 不选中", "TSK-DEL-9913" not in plan_ids)
        x_edge_ts = dict((p[0], p[1]) for p in plan).get("TSK-DEL-9910")
        check("stage1-反例:plan 携带边 ts", x_edge_ts == "2026-11-30T07:55:25+08:00",
              repr(x_edge_ts))

        # ① apply：append 新行，closed_ts==边 ts（不是 now），原行字节不变
        n_before = len(_read_rows(reg))
        res = bcts.apply_backfill(reg, plan, by="chenfangjin",
                                  now="2026-12-10T02:00:00+08:00")
        check("stage1-反例:apply 补了 1 张卡", res.get("backfilled") == 1, str(res))
        rows = _read_rows(reg)
        check("stage1-反例:台账只增一行(append-only)", len(rows) == n_before + 1,
              "%d→%d" % (n_before, len(rows)))
        check("stage1-反例:原行字节不变", open(reg, encoding="utf-8").read().startswith(raw_before))
        last_x = [r for r in rows if r.get("id") == "TSK-DEL-9910"][-1]
        check("stage1-反例:closed_ts==边 ts(非 now)",
              last_x.get("closed_ts") == "2026-11-30T07:55:25+08:00",
              repr(last_x.get("closed_ts")))
        new_edges = [e for e in (last_x.get("change_history") or [])
                     if isinstance(e, dict) and e.get("action") == "backfill_closed_ts"]
        check("stage1-反例:新边 action=backfill_closed_ts", len(new_edges) == 1)
        check("stage1-反例:新行过 ledger_row 形状门",
              validate_history_entries(last_x.get("change_history")) == [],
              str(validate_history_entries(last_x.get("change_history"))))

        # ② 幂等：补完再 plan ⇒ 空
        plan2 = bcts.plan_targets(reg, since=SINCE)
        check("stage2-好数据:补完再 plan 为空(幂等)",
              [p[0] for p in plan2 if p[0] == "TSK-DEL-9910"] == [], str(plan2))
        # ② 其余卡仍不被触碰
        check("stage2-好数据:Y/Z/W 仍无新行",
              len([r for r in rows if r.get("id") in ("TSK-DEL-9911", "TSK-DEL-9912", "TSK-DEL-9913")]) == 3)

    print("---")
    if FAILS:
        print("RESULT: RED (%d failed): %s" % (len(FAILS), FAILS))
        return 1
    print("RESULT: GREEN (all pass)")
    return 0


if __name__ == "__main__":
    sys.exit(main())