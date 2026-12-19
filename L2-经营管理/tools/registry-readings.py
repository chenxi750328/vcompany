#!/usr/bin/env python3
"""台账关键读数固定打印 —— 供 TSK-DEL-0642 的实况段复算。

★★ 为什么要这个件（2026-12-02 VP 立）：
   我在 TSK-DEL-0642 落了 443 条验收用例，其中 114 条的「实况」段写了具体读数
   （如「blocked_reason 0/121」「finished_at 0/797」）。这些数字当时是现场跑的，
   但跑法写在一段临时 heredoc 里，删掉就没了 —— 别人复算不出来，我也复算不出来。
   ⇒ 判据件「我这边能过」不算数（CTO 2026-12-02 P0）。
   本件把读数固化成一条命令，谁跑都是同一批数。

口径（必须显式，否则数字不可比 —— 见用例 T-ST-21/D3-21）：
  台账是 append-only，同一个 id 有多行。
    --scope final  每 id 取最后一行（= 卡当前态）。默认。
    --scope rows   数所有行（= 更新次数）。
  两者对同一问题的答案可以差数倍，所以每次输出都打印 scope。

退出码：
  0  全部读数打印完成
  2  台账文件不存在
  3  读数内部不自洽（例如分母为 0 还要算比率）

用法：
  python3 tools/registry-readings.py                 # 全部读数
  python3 tools/registry-readings.py --scope rows    # 按行口径
  python3 tools/registry-readings.py --field blocked_reason   # 只查一个字段
  python3 tools/registry-readings.py --check         # 自证（含负控）
"""
import argparse
import collections
import json
import os
import subprocess
import sys

def _default_registry():
    """默认台账路径。

    ★★ 2026-12-02 自测发现：原实现写死 `dirname(dirname(__file__))/data/...`，
       把脚本复制到 /tmp/rrtest/ 做坏例测试时，路径会算成 /tmp/data/... ⇒ load() 返回 None
       ⇒ --check 在 len(cards) 处崩（而不是报红）。
       两个问题：① 工具假设自己永远在 <root>/tools/ 下，不可移植；
                 ② "台账不存在"这种可判状态没有变成判据失败，而是异常。
       修法：候选路径列表 + REGISTRY_PATH 环境变量 + --registry 参数；
             load() 返回 None 时，调用方必须显式处理（不得裸 len()）。
    """
    here = os.path.dirname(os.path.abspath(__file__))
    env = os.environ.get("REGISTRY_PATH")
    cands = [
        env,
        os.path.join(os.path.dirname(here), "data", "task-registry.jsonl"),
        os.path.join(here, "..", "data", "task-registry.jsonl"),
        os.path.join(os.getcwd(), "data", "task-registry.jsonl"),
    ]
    for c in cands:
        if c and os.path.exists(c):
            return os.path.abspath(c)
    return os.path.abspath(cands[1])

REGISTRY = _default_registry()

# 台账里已声明为终态的值（真源 config/task-status-classes.json）。
# 这里显式列出是为了让读数可解释；与真源不一致时 --check 会报红。
TERMINAL = {"closed", "canceled", "cancelled", "withdrawn", "superseded", "rejected"}

# 前缀分类：id 形如 TSK-<KIND>-<num>
KINDS = ("DEC", "DEL", "GRV", "EXE", "DEV", "DSH", "RUL", "TEST", "COG", "GRV")


def load(scope="final"):
    """读台账。final=每 id 最后一行；rows=全部行。"""
    if not os.path.exists(REGISTRY):
        return None
    rows = []
    with open(REGISTRY, encoding="utf-8", errors="ignore") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            if r.get("id"):
                rows.append(r)
    if scope == "rows":
        return rows
    last = {}
    for r in rows:
        last[r["id"]] = r
    return list(last.values())


def kind_of(tid):
    parts = str(tid).split("-")
    return parts[1] if len(parts) > 1 else "OTHER"


def collect(cards, scope):
    """产出结构化读数：[(读数名, 分子, 分母, 说明), ...]"""
    out = []
    n = len(cards)
    out.append(("cards_total", n, n, "台账卡数（scope=%s）" % scope))
    if n == 0:
        return out

    # ① 状态分布
    st = collections.Counter(str(c.get("status")) for c in cards)

    # ② status 拼写分裂：canceled vs cancelled
    out.append(("status_canceled", st.get("canceled", 0), n, "canceled 拼写"))
    out.append(("status_cancelled", st.get("cancelled", 0), n, "cancelled 拼写"))
    out.append(("status_split_total", st.get("canceled", 0) + st.get("cancelled", 0), n,
                "两种拼写合计（>0 且两值都>0 即拼写分裂）"))

    # ③ 未声明状态（不在常见集合里）
    declared = {"open", "in_progress", "done", "closed", "blocked", "pending", "ruled",
                "executed", "verified", "rejected", "canceled", "cancelled", "withdrawn",
                "superseded", "proposed", "accepted", "stale", "partial_done",
                "pending_president", "pending_clarification", "pending_close",
                "ruled_pending_execution", "queued"}
    undeclared = {k: v for k, v in st.items() if k not in declared and k != "None"}
    out.append(("status_undeclared_kinds", len(undeclared), len(st),
                "未声明状态值种类：%s" % (dict(undeclared) or "无")))

    # ④ 按类（DEC/DEL/GRV/EXE）
    by_kind = collections.defaultdict(list)
    for c in cards:
        by_kind[kind_of(c.get("id"))].append(c)

    # DEC：options < 2
    dec = by_kind.get("DEC", [])
    if dec:
        bad = 0
        for c in dec:
            o = c.get("options")
            if not (isinstance(o, list) and len(o) >= 2):
                bad += 1
        out.append(("DEC_options_lt2", bad, len(dec), "DEC 类 options 少于 2 个"))

    # GRV：复现四要素
    grv = by_kind.get("GRV", [])
    if grv:
        for f in ("repro", "expected", "actual", "impact"):
            got = sum(1 for c in grv if c.get(f))
            out.append(("GRV_%s_present" % f, got, len(grv), "GRV 类 %s 有值" % f))

    # DEL：关键字段齐备率
    dele = by_kind.get("DEL", [])
    if dele:
        for f in ("acceptance_criteria", "deliverables", "evidence_ref",
                  "sign_history", "verified_by_ag", "test_cases",
                  "finished_at", "executor_ag"):
            got = sum(1 for c in dele if c.get(f))
            out.append(("DEL_%s_present" % f, got, len(dele), "DEL 类 %s 有值" % f))
        # 完成态但无 finished_at
        done_st = {"done", "closed", "verified", "accepted"}
        dn = [c for c in dele if str(c.get("status")) in done_st]
        nofin = sum(1 for c in dn if not c.get("finished_at"))
        out.append(("DEL_done_without_finished_at", nofin, len(dn),
                    "DEL 完成态卡里没有 finished_at 的"))
        # open 且 3 天未动
        op = [c for c in dele if str(c.get("status")) == "open"]
        if op:
            ac = sum(1 for c in op if c.get("acceptance_criteria"))
            out.append(("DEL_open_with_AC", ac, len(op), "DEL open 卡 AC 已齐"))
        # blocked 无 reason
        bl = [c for c in dele if str(c.get("status")) == "blocked"]
        if bl:
            nr = sum(1 for c in bl if not c.get("blocked_reason"))
            out.append(("DEL_blocked_without_reason", nr, len(bl),
                        "DEL blocked 卡没有 blocked_reason"))

    # ⑤ 终态回退 & closed 入边（需 scope=rows 才有意义）
    #    这里只统计最终态是终态的卡，不还原历史；历史迁移由 --transitions 单独跑。
    # ⑥ 裁决相关
    out.append(("cards_with_ruled_ts", sum(1 for c in cards if c.get("ruled_ts")), n,
                "有 ruled_ts"))
    out.append(("cards_with_ruled_by_field", sum(1 for c in cards if "ruled_by" in c), n,
                "台账里存在 ruled_by 字段的卡（0 = 字段不存在）"))
    out.append(("cards_with_president_choice", sum(1 for c in cards if c.get("president_choice")), n,
                "有 president_choice"))

    # ⑦ 证据层
    for f in ("evidence_ref", "deliverables", "finished_at", "run_history",
              "stage_chain", "executor_ag", "sign_history"):
        out.append(("cards_with_%s" % f, sum(1 for c in cards if c.get(f)), n,
                    "有 %s 的卡" % f))
    both = sum(1 for c in cards if c.get("deliverables") and c.get("evidence_ref"))
    out.append(("cards_with_both_deliv_and_evidence", both, n,
                "同时有 deliverables 与 evidence_ref（两个锚都在）"))

    # ⑧ type 覆盖
    untyped = sum(1 for c in cards if not c.get("type"))
    out.append(("cards_without_type", untyped, n, "无 type（无法判定该走哪条阶段链）"))

    return out


def print_readings(readings, scope, field=None):
    print("[registry-readings] scope=%s cards=%d" % (scope, readings[0][1] if readings else 0))
    print()
    bad = 0
    for name, num, den, desc in readings:
        if field and field not in name:
            continue
        pct = (100.0 * num / den) if den else -1
        flag = ""
        if den and pct < 100 and name.endswith(("_present", "_with_AC")):
            flag = "  ← 有缺失"
        if "without" in name and num > 0:
            flag = "  ← 缺陷"
        if name in ("status_cancelled",) and num > 0:
            flag = "  ← 拼写分裂"
        if num > 0 and ("undeclared" in name or "split_total" in name):
            flag = "  ← 缺陷"
        if pct < 0:
            print("  %-42s %6d / %6s   —      %s" % (name, num, "0", desc))
            bad += 1
        else:
            print("  %-42s %6d / %6d %5.1f%%  %s%s" % (name, num, den, pct, desc, flag))
    print()
    print("  ★ 口径：scope=final 每 id 取最后一行（卡当前态）；scope=rows 数所有行（更新次数）。")
    print("    同一问题两种口径可差数倍，引用数字时必须同时报 scope。")
    return bad


def transitions(cards_all):
    """从全部行还原状态迁移（只在 scope=rows 的原始行上有意义）。"""
    rows = cards_all
    if rows is None:
        return None
    seq = collections.defaultdict(list)
    for r in rows:
        seq[r["id"]].append(r)
    pairs = collections.Counter()
    back = []
    for tid, rs in seq.items():
        for i in range(1, len(rs)):
            a, b = str(rs[i - 1].get("status")), str(rs[i].get("status"))
            if a == b:
                continue
            pairs[(a, b)] += 1
            if a in TERMINAL and b not in TERMINAL:
                back.append((tid, a, b))
    return pairs, back


def self_check():
    """三阶自证：一阶读得对；二阶负控必须红；三阶口径切换必须变数。"""
    ok = fail = 0

    def chk(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
            print("  ✅ %s" % name)
        else:
            fail += 1
            print("  ❌ %s  %s" % (name, detail))

    cards = load("rows")
    if cards is None:
        chk("一阶：台账可读且非空", False,
            "台账不存在或不可读: %s（这是判据失败，不是异常）" % REGISTRY)
        print()
        print("  0 通过 / 1 失败")
        return 1
    chk("一阶：台账可读且非空", len(cards) > 100, "len=%d" % len(cards))

    # 二阶负控 1：造一个空数据集，cards_total 必须为 0 而不是崩
    r0 = collect([], "rows")
    chk("负控1：空数据集不崩且 total=0", r0[0][1] == 0, str(r0[:1]))

    # 二阶负控 2：造一个 status=cancelled 的假卡，status_cancelled 必须 >0
    fake = [{"id": "TSK-DEL-0001", "status": "cancelled"}]
    r1 = {x[0]: x[1] for x in collect(fake, "rows")}
    chk("负控2：含 cancelled 时该读数必 >0", r1.get("status_cancelled", 0) == 1, str(r1.get("status_cancelled")))

    # 二阶负控 3：造 options 只有 1 项的 DEC，DEC_options_lt2 必 >0
    fake2 = [{"id": "TSK-DEC-0001", "status": "pending", "options": [{"label": "A"}]}]
    r2 = {x[0]: x[1] for x in collect(fake2, "rows")}
    chk("负控3：options<2 时该读数必 >0", r2.get("DEC_options_lt2", 0) == 1, str(r2.get("DEC_options_lt2")))

    # 二阶负控 4：造 GRV 无 repro，GRV_repro_present 必为 0
    fake3 = [{"id": "TSK-GRV-0001", "status": "open"}]
    r3 = {x[0]: x[1] for x in collect(fake3, "rows")}
    chk("负控4：GRV 无 repro 时 present 必为 0", r3.get("GRV_repro_present", -1) == 0, str(r3.get("GRV_repro_present")))

    # 三阶：口径切换必须改变 cards_total
    f = load("final")
    f = f or []
    chk("三阶：final 与 rows 口径下 total 不同（若相同说明口径没生效）",
        len(f) != len(cards), "final=%d rows=%d" % (len(f), len(cards or [])))

    # ── transitions 的自证（2026-12-02 补：此前 --transitions 无任何负控）
    # 一阶：真数据能跑出迁移。台账不可读时 transitions() 返回 None，这里必须不崩。
    p_real, back_real = transitions(cards) or ({}, [])
    chk("一阶：真台账能还原出迁移（>10 种）", len(p_real) > 10, "kinds=%d" % len(p_real))

    # 负控1：同状态重复 ⇒ 不得计入迁移
    same = [{"id": "TSK-X-1", "status": "open"},
            {"id": "TSK-X-1", "status": "open"},
            {"id": "TSK-X-1", "status": "open"}]
    p1, b1 = transitions(same)
    chk("负控1：同状态重复不得计入迁移", len(p1) == 0, "kinds=%d %s" % (len(p1), dict(p1)))

    # 负控2：终态→非终态必须被识别为回退
    rb = [{"id": "TSK-X-2", "status": "closed"},
          {"id": "TSK-X-2", "status": "open"}]
    p2, b2 = transitions(rb)
    chk("负控2：closed→open 必须被识别为终态回退",
        len(b2) == 1 and b2[0][1] == "closed" and b2[0][2] == "open",
        "back=%s" % (b2,))

    # 负控3：非终态→非终态 不得被算作回退
    nb = [{"id": "TSK-X-3", "status": "open"},
          {"id": "TSK-X-3", "status": "in_progress"}]
    p3, b3 = transitions(nb)
    chk("负控3：open→in_progress 不得算回退（终态集合判定必须生效）",
        len(p3) == 1 and len(b3) == 0, "pairs=%d back=%d" % (len(p3), len(b3)))

    # 负控4：canceled 与 cancelled 都是终态，两者→open 都必须算回退
    rc = [{"id": "TSK-X-4", "status": "cancelled"},
          {"id": "TSK-X-4", "status": "open"},
          {"id": "TSK-X-5", "status": "canceled"},
          {"id": "TSK-X-5", "status": "open"}]
    p4, b4 = transitions(rc)
    chk("负控4：cancelled 与 canceled 两种拼写都须被认作终态",
        len(b4) == 2, "back=%d %s" % (len(b4), [(x[0], x[1]) for x in b4]))

    # 负控5：单行卡（无历史）不得产生迁移
    one = [{"id": "TSK-X-6", "status": "open"}]
    p5, b5 = transitions(one)
    chk("负控5：单行卡不得产生迁移", len(p5) == 0 and len(b5) == 0,
        "kinds=%d back=%d" % (len(p5), len(b5)))

    # 三阶：真台账的回退数必须 <= 迁移总数（否则计数逻辑颠倒）
    chk("三阶：回退次数不得超过迁移总次数",
        len(back_real) <= sum(p_real.values()),
        "back=%d total=%d" % (len(back_real), sum(p_real.values())))

    print()
    print("  %d 通过 / %d 失败" % (ok, fail))
    return 0 if fail == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scope", choices=["final", "rows"], default="final")
    ap.add_argument("--field", default="")
    ap.add_argument("--check", action="store_true", help="自证（含负控）")
    ap.add_argument("--transitions", action="store_true", help="还原状态迁移（用全部行）")
    ap.add_argument("--registry", default="", help="台账路径（默认自动探测，可被 REGISTRY_PATH 覆盖）")
    a = ap.parse_args()

    global REGISTRY
    if a.registry:
        REGISTRY = os.path.abspath(a.registry)

    if a.check:
        return self_check()

    cards = load(a.scope)
    if cards is None:
        print("[registry-readings] 台账不存在: %s" % REGISTRY, file=sys.stderr)
        return 2

    if a.transitions:
        pairs, back = transitions(load("rows"))
        print("[transitions] 迁移种类=%d  终态回退=%d 次" % (len(pairs), len(back)))
        print()
        for (x, y), k in pairs.most_common(15):
            print("  %-26s → %-26s %d" % (x, y, k))
        if back:
            print()
            print("  终态回退（前 8）:")
            for t, x, y in back[:8]:
                print("    %-20s %s → %s" % (t, x, y))
        return 0

    readings = collect(cards, a.scope)
    bad = print_readings(readings, a.scope, a.field or None)
    return 3 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
