#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""step0-weekly-refresh.py — STEP0 主计划（TSK-DEL-0641）每周实测数字刷新。

为什么要有它：主单验收标准第 1 条要求「每周刷新一次实测数字，旧数字留痕不覆盖」。
手工数会漂：同一批数据能算出 24/100、24/45 三个都「有道理」的数（见计划 §2.1）。
本工具把四个必刷数字与五域归属**一次读完、一次算完**，并强制每个数带四件套：

    分子 / 分母名 / 过滤条件 / 采样时刻

四件套缺一项 = 不算数（打印时会显式标 MISSING）。

口径（与计划 §2.1 一致，不新增解释）：
  - RUN 表 append-only：同一 run_id 取**最后一行**为真值（不看 updated_ts，runs 无该字段）。
  - 终态 = completed / failed / timeout / cannot_start / cancelled / ended_no_output；
    其余（starting/running/unknown…）算 live。unknown 单列，不判好坏。
  - 交付率 = completed / (completed + failed + ended_no_output + timeout)（分母只含真执行过的）。
  - cannot_start 不计失败，单独按 reason 细分；空 reason 数 = S0-3 的唯一红绿判据。
  - 僵尸 = 终态 run 里 reaped_at 为空（调度器看不见成果）。
  - 五域子单宇宙 = sched-scope.py 判为 kind=step0 且未终态的卡，减去主单 0641 与 FT 父单 0642。
    归属：文档 §3 点名的卡沿用文档域（anchor），其余按标题关键词规则（rule），依据逐行印出。

用法：
  python3 tools/step0-weekly-refresh.py                 # 人读（四件套 + 表）
  python3 tools/step0-weekly-refresh.py --json          # 机读
  python3 tools/step0-weekly-refresh.py --check-report reports/step0/STEP0-主计划-20261201.md
                                                        # 核该报告是否覆盖全部子单 + 六条判据
退出码：0 正常 / 1 报告缺项 / 2 自身故障（读不到数据源）
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import sys
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent
RUNS = ROOT / "data/dispatch/runs.jsonl"
LEDGER = ROOT / "data/task-registry.jsonl"
MAIN = "TSK-DEL-0641"
FT = "TSK-DEL-0642"

TERMINAL = {"completed", "failed", "timeout", "cannot_start", "cancelled", "ended_no_output"}
DELIVERY_DEN = ("completed", "failed", "ended_no_output", "timeout")
S6 = ["S0-1", "S0-2", "S0-3", "S0-4", "S0-5a", "S0-5b"]

# 文档 docs/05-design/STEP0_项目计划_V1.md §3 点名的卡：沿用文档域，注释里写明来源
DOC_ANCHOR = {
    # A 设计/接口
    "TSK-DEL-0558": "A", "TSK-DEL-0541": "A", "TSK-DEL-0542": "A", "TSK-DEL-0607": "A",
    # B 实现/缺陷
    "TSK-DEL-0611": "B", "TSK-DEL-0609": "B", "TSK-DEL-0610": "B", "TSK-DEL-0549": "B",
    "TSK-DEL-0570": "B", "TSK-DEL-0571": "B", "TSK-DEL-0552": "B", "TSK-DEL-0555": "B",
    "TSK-DEL-0563": "B", "TSK-DEL-0576": "B",
    # C 验证/复核
    "TSK-DEL-0548": "C", "TSK-DEL-0539": "C", "TSK-DEL-0553": "C",
    "TSK-DEL-0625": "C", "TSK-DEL-0626": "C",
    # D 裁决/机制
    "TSK-DEL-0536": "D", "TSK-DEL-0636": "D", "TSK-DEL-0562": "D",
    "TSK-DEL-0556": "D", "TSK-DEL-0557": "D",
    # E 收尾
    "TSK-DEL-0518": "E",
}

# 关键词规则（只在文档未点名时生效；顺序即优先级，命中即停）。
# D（裁决/机制）先判：category=DEC 的卡本身就是「向总裁要裁决」，不靠标题猜。
RULES = [
    ("E", "收尾", r"闭环实证|闭环正例|收尾"),
    ("A", "设计/接口", r"设计|接口|契约|状态机|架构|REV|边集|V1\.[0-9]"),
    ("C", "验证/复核", r"复核|核验|批注|判据|用例|验证|回归|复现|答复|独立"),
    ("B", "实现/缺陷", r".*"),
]

DOMAIN_NAME = {"A": "A 设计/接口", "B": "B 实现/缺陷", "C": "C 验证/复核",
               "D": "D 裁决/机制", "E": "E 收尾"}


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


def fingerprint(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    st = os.stat(path)
    return {"path": os.path.relpath(path, ROOT), "bytes": st.st_size,
            "mtime": datetime.fromtimestamp(st.st_mtime).astimezone().isoformat(timespec="seconds"),
            "sha256_16": h.hexdigest()[:16]}


def load_runs():
    rows, bad = [], 0
    with open(RUNS, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                bad += 1
    last = {}
    for r in rows:
        last[r.get("run_id")] = r
    return rows, last, bad


def load_cards():
    best, lines, bad = {}, 0, 0
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            lines += 1
            try:
                d = json.loads(line)
            except Exception:
                bad += 1
                continue
            tid = d.get("id") or d.get("task_id")
            if not tid:
                continue
            # 口径：updated_ts 最新行 = 真值；**同 ts 时取末行**（append-only 状态机转换会写同 ts 两行，
            # 例：DEC-0531/0539/0659 的 pending→rejected。用严格 > 会留下旧状态，把已 rejected 的卡算回范围内。）
            if tid not in best or (d.get("updated_ts") or "") >= (best[tid].get("updated_ts") or ""):
                best[tid] = d
    return best, lines, bad


def import_sched_scope():
    spec = importlib.util.spec_from_file_location("sched_scope", ROOT / "tools/sched-scope.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run_metrics(ts):
    rows, last, bad = load_runs()
    st = collections.Counter(r.get("state") for r in last.values())
    live = {k: r.get("state") for k, r in last.items() if r.get("state") not in TERMINAL}
    term = {k: r for k, r in last.items() if r.get("state") in TERMINAL}
    zomb = [k for k, r in term.items() if not r.get("reaped_at")]
    cs = [r for r in last.values() if r.get("state") == "cannot_start"]
    empty = [r["run_id"] for r in cs if not str(r.get("reason") or "").strip()]
    reasons = collections.Counter(str(r.get("reason") or "<EMPTY>") for r in cs)
    den = [r for r in last.values() if r.get("state") in DELIVERY_DEN]
    comp = sum(1 for r in den if r.get("state") == "completed")
    to = [r for r in last.values() if r.get("state") == "timeout"]
    tri = collections.Counter(str(r.get("target_still_running_at_deadline", "<absent>")) for r in to)
    m = {
        "sampled_at": ts,
        "runs_lines": len(rows),
        "runs_unique": len(last),
        "runs_bad_lines": bad,
        "states": dict(st),
        "live": len(live),
        "live_ids": live,
        "terminal": len(term),
        "zombies": len(zomb),
        "zombie_ids": zomb,
        "cannot_start": len(cs),
        "cannot_start_empty_reason": len(empty),
        "cannot_start_empty_ids": empty,
        "cannot_start_reasons": dict(reasons),
        "delivery_den": len(den),
        "delivery_completed": comp,
        "delivery_rate": round(comp / len(den), 4) if den else None,
        "timeout_tri": {"still_running": tri.get("True", 0), "not_finished": tri.get("False", 0),
                        "unavailable": tri.get("<absent>", 0)},
        "per_day": dict(collections.Counter((r.get("started_at") or "")[:10] for r in last.values())),
    }
    # 四件套自检：每个数都必须能说出 分子/分母名/过滤条件
    m["four_parts"] = {
        "RUN 表 run 数": {"分子": len(last), "分母名": "runs.jsonl 全部行去重后 run_id",
                          "过滤条件": "全表；同 run_id 取最后一行", "采样时刻": ts},
        "RUN 表行数": {"分子": len(rows), "分母名": "runs.jsonl 物理行",
                       "过滤条件": "非空行全取（append-only 历史）", "采样时刻": ts},
        "S0-3 空 reason 数": {"分子": len(empty), "分母名": "cannot_start run 数",
                              "过滤条件": "state=='cannot_start' 且 reason 去空格为空",
                              "采样时刻": ts},
        "僵尸 run 数": {"分子": len(zomb), "分母名": "终态 run 数",
                        "过滤条件": "state∈终态 且 reaped_at 为空", "采样时刻": ts},
        "交付率": {"分子": comp, "分母名": "执行并收口 run 数(completed+failed+ended_no_output+timeout)",
                   "过滤条件": "排除 cannot_start/cancelled/unknown（计划 §2.1）", "采样时刻": ts},
    }
    return m


def domain_table(cards, ts):
    ss = import_sched_scope()
    cfg = ss.load_cfg()
    inside, outside = [], []
    for tid, row in cards.items():                      # 与 sched-scope 同语义：末行/最新行
        side, why = ss.decide(tid, row, cfg)
        if side == "in" and why == "step0":
            inside.append(tid)
    subs = sorted(t for t in inside if t not in (MAIN, FT))
    rows = []
    for tid in subs:
        row = cards[tid]
        title = str(row.get("title") or "")
        dom, basis = None, None
        if tid in DOC_ANCHOR:
            dom, basis = DOC_ANCHOR[tid], "文档§3点名"
        elif tid.startswith("TSK-DEC-"):
            dom, basis = "D", "规则:裁决(category=DEC)"
        else:
            for d_, label, pat in RULES:
                if re.search(pat, title):
                    dom, basis = d_, "规则:" + label
                    break
        rows.append({"id": tid, "domain": dom, "basis": basis,
                     "status": row.get("status"), "owner": row.get("owner_seat"),
                     "title": title[:60]})
    by = collections.Counter(r["domain"] for r in rows)
    anchors = sum(1 for r in rows if r["basis"] == "文档§3点名")
    return {"sampled_at": ts, "in_scope_step0": len(inside), "sub_cards": len(subs),
            "domain_counts": {k: by.get(k, 0) for k in "ABCDE"},
            "anchored_by_doc": anchors, "rule_assigned": len(rows) - anchors,
            "rows": rows,
            "parent_field": {p: sum(1 for c in cards.values()
                                    if str(c.get("parent") or c.get("parent_id") or "") == p)
                             for p in (MAIN, FT, "TSK-DEL-0640", "TSK-DEL-0558")}}


def print_human(m, d):
    print("=== STEP0 主计划每周刷新 · 采样时刻 %s ===" % m["sampled_at"])
    print("快照｜runs.jsonl %(bytes)d B sha=%(sha256_16)s mtime=%(mtime)s" % d["runs_fp"])
    print("快照｜task-registry.jsonl %(bytes)d B sha=%(sha256_16)s mtime=%(mtime)s" % d["ledger_fp"])
    print()
    print("① RUN 表：%d 行 / %d 个 run（去重）｜坏行 %d" %
          (m["runs_lines"], m["runs_unique"], m["runs_bad_lines"]))
    print("   状态分布：%s" % json.dumps(m["states"], ensure_ascii=False, sort_keys=True))
    print("   live（非终态）= %d %s｜终态 = %d" % (m["live"], list(m["live_ids"]), m["terminal"]))
    print("② S0-3 空 reason：%d / %d 条 cannot_start（%s）" %
          (m["cannot_start_empty_reason"], m["cannot_start"],
           json.dumps(m["cannot_start_reasons"], ensure_ascii=False, sort_keys=True)))
    print("③ 僵尸 run：%d / %d 条终态（%s）" % (m["zombies"], m["terminal"], m["zombie_ids"] or "无"))
    print("④ 交付率：%d/%d = %.2f%%（timeout 三态 %s）" %
          (m["delivery_completed"], m["delivery_den"], 100.0 * (m["delivery_rate"] or 0),
           json.dumps(m["timeout_tri"], ensure_ascii=False)))
    print()
    print("⑤ 五域子单归属：范围内 step0 = %d 张，去主单/FT ⇒ 子单 %d 张｜%s" %
          (d["in_scope_step0"], d["sub_cards"],
           json.dumps(d["domain_counts"], ensure_ascii=False)))
    print("   归属依据：文档§3点名 %d 张 / 关键词规则 %d 张" % (d["anchored_by_doc"], d["rule_assigned"]))
    print("   parent 字段命中：%s（AC③ 括号里的 0640 系编号漂移，见报告 §0）" %
          json.dumps(d["parent_field"], ensure_ascii=False))
    print("   %-16s %-3s %-9s %-12s %-22s %s" % ("id", "域", "状态", "owner", "归属依据", "标题"))
    for r in d["rows"]:
        print("   %-16s %-3s %-9s %-12s %-22s %s" % (r["id"], r["domain"], r["status"],
                                                     r["owner"], r["basis"], r["title"]))
    print()
    print("⑥ 四件套（缺一项即不算数）：")
    for k, v in m["four_parts"].items():
        miss = [x for x in ("分子", "分母名", "过滤条件", "采样时刻") if x not in v]
        print("   %-14s 分子=%s｜分母=%s｜过滤=%s｜采样=%s%s" %
              (k, v["分子"], v["分母名"], v["过滤条件"], v["采样时刻"],
               "  ← MISSING " + ",".join(miss) if miss else ""))


def check_report(path, d, m):
    txt = pathlib.Path(path).read_text(encoding="utf-8")
    miss_ids = [r["id"] for r in d["rows"] if r["id"] not in txt]
    miss_s0 = [s for s in S6 if s not in txt]
    print("核报告：%s（%d 字节）" % (path, len(txt.encode())))
    print("  五域子单 %d 张，缺 %d：%s" % (d["sub_cards"], len(miss_ids), miss_ids[:12]))
    print("  六条判据 %s，缺 %d：%s" % ("/".join(S6), len(miss_s0), miss_s0))
    print("  采样时刻出现：%s" % ("是" if m["sampled_at"] in txt else "否（报告里的采样时刻与本次不同，属旧段可接受）"))
    ok = not miss_ids and not miss_s0
    print("  结论：%s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--ts", default=None, help="覆盖采样时刻（复算历史时用）")
    ap.add_argument("--check-report", default=None)
    a = ap.parse_args()
    if not RUNS.exists() or not LEDGER.exists():
        print("数据源缺失", file=sys.stderr)
        return 2
    ts = a.ts or now_iso()
    try:
        m = run_metrics(ts)
        cards, _lines, _bad = load_cards()
        d = domain_table(cards, ts)
        d["runs_fp"] = fingerprint(RUNS)
        d["ledger_fp"] = fingerprint(LEDGER)
        d["ledger_cards"] = len(cards)
    except Exception as e:  # 判不了也必须红，不许 unknown 混过去
        print("自身故障：%s: %s" % (type(e).__name__, e), file=sys.stderr)
        return 2
    if a.check_report:
        return check_report(a.check_report, d, m)
    if a.json:
        print(json.dumps({"metrics": m, "domains": d}, ensure_ascii=False, indent=1))
    else:
        print_human(m, d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
