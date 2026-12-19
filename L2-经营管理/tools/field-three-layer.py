#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""field-three-layer.py —— 台账字段的三层体检

为什么要有它（2026-12-02 11:03 陈小九/VP）：
  我今晚宣称「TASK 台账全部字段覆盖 295/295 = 100%」，但那个覆盖只验了第一层：
  「台账里出现过这个字段名」。同一个「100%」下，字段的健康度天差地别：
    parent       ① 有值 0.4%   ② 无工具能写   ③ 无判据读
    owner_seat   ① 有值 92%    ② 有 --owner   ③ 有
    verified_by_ag ① 87/1800   ② 无 CLI 参数 ③ 有 RR-05 gate

三层定义：
  L1 有值   —— 台账里有多少张卡的该字段非空
  L2 可写   —— 有没有 CLI 入口能写它（扫 tools/task-update.py 与 tools/task-register.py 的 argparse）
  L3 被读   —— 有没有判据在读它（扫 tools/ 下脚本对该字段的引用次数，排除生成器自身）

判据：
  FAIL  = L1 非空率为 0 且 L2 不可写（僵尸字段：占着名字，谁都用不了）
  WARN  = L2 可写但 L3 没人读（写得进去没人看）
  WARN  = L1 < 5% 但 L2 可写（设施在，没人用）
  PASS  = 三层都成立

用法：
  python3 tools/field-three-layer.py                # 全字段表
  python3 tools/field-three-layer.py --only parent  # 单字段
  python3 tools/field-three-layer.py --summary      # 只打三格
  python3 tools/field-three-layer.py --json

红线：只读台账与源码，不写任何文件。
"""
import argparse
import ast
import collections
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
WRITERS = [os.path.join(ROOT, "tools", "task-update.py"),
           os.path.join(ROOT, "tools", "task-register.py")]

# 已知的字段 → CLI 参数名映射（argparse 的参数名不一定等于字段名）
# 接口字段 vs 内部字段（2026-12-02 11:07 修：上版把 282 条全归 WARN，parent 被淹没）
# 接口字段 = 有外部语义、建单/派单/验收要用的字段 ⇒ 必须能写，不能写就是断链
# 内部字段 = 由流程代码自己落（by_session / by_machine / discovered_ts …）⇒ 无 CLI 入口正常
INTERFACE_FIELDS = {
    "parent", "owner_seat", "status", "substage", "note", "test_cases",
    "evidence_ref", "evidence", "verified_by_ag", "acceptance_criteria",
    "dedup_key", "category", "title", "origin", "channel", "dispatcher",
    "deliverables", "reason", "closed_ts", "revert_reason", "blocked_reason",
}

FIELD_TO_FLAG = {
    "owner_seat": ["--owner"],
    "status": ["--status"],
    "substage": ["--substage"],
    "note": ["--note", "--note-append"],
    "test_cases": ["--test-cases"],
    "evidence_ref": ["--evidence-ref"],
    "parent": ["--parent"],          # 期望存在，实际不存在 —— 这正是要看出来的
    "verified_by_ag": ["--verify"],
}


def load_registry():
    last = {}
    for ln in open(REG, encoding="utf-8", errors="ignore"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            c = json.loads(ln)
        except Exception:
            continue
        if c.get("id"):
            last[c["id"]] = c
    return last


def l1_fill(cards):
    n = len(cards)
    cnt = collections.Counter()
    for c in cards.values():
        for k, v in c.items():
            if v not in (None, "", [], {}):
                cnt[k] += 1
    return n, cnt


def l2_writable():
    """收集两个写入工具能写的字段。

    task-update.py  —— 按 --flag 写（argparse）
    task-register.py —— 按 --json '{...}' 写，字段集来自 REQUIRED + 代码里读的 key
    （2026-12-02 11:11 修：上版只看 argparse，把 title/category/dedup_key 等
      建单必填字段全判成「无写入入口」，那 10 条 FAIL 里 7 条是误报）
    返回 (fields_or_flags, per_file, json_fields)
    """
    all_flags = set()
    per = {}
    json_fields = set()
    for p in WRITERS:
        if not os.path.exists(p):
            per[os.path.basename(p)] = set()
            continue
        src = open(p, encoding="utf-8", errors="ignore").read()
        flags = set(re.findall(r'add_argument\(\s*["\'](--[a-z0-9\-]+)["\']', src))
        per[os.path.basename(p)] = flags
        all_flags |= flags
        if os.path.basename(p) == "task-register.py":
            m = re.search(r'REQUIRED\s*=\s*\[([^\]]+)\]', src)
            if m:
                json_fields |= set(re.findall(r'["\']([a-z_]+)["\']', m.group(1)))
            # JSON 里额外被读的 key
            json_fields |= set(re.findall(r'task_json\.get\(\s*["\']([a-z_]+)["\']', src))
            json_fields |= set(re.findall(r'task_json\[\s*["\']([a-z_]+)["\']', src))
    return all_flags, per, json_fields


def l3_readers(field, exclude_readers=()):
    """扫 tools/*.py 里引用该字段名的文件数（排除生成器自身与台账工具）。"""
    n = 0
    who = []
    tools = os.path.join(ROOT, "tools")
    for fn in sorted(os.listdir(tools)):
        if not fn.endswith(".py"):
            continue
        if fn in exclude_readers:
            continue
        p = os.path.join(tools, fn)
        try:
            src = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        # 匹配 "field" 或 'field' 或 .field
        if re.search(r'["\']%s["\']' % re.escape(field), src) or \
           re.search(r'\.%s\b' % re.escape(field), src):
            n += 1
            who.append(fn)
    return n, who


def classify(n_cards, fill_n, writable, readers, field=None):
    rate = (fill_n / n_cards) if n_cards else 0.0
    is_iface = (field in INTERFACE_FIELDS) if field else False
    # 接口字段不能写 = 硬断链，无论填充率多少
    if is_iface and not writable:
        if readers > 0:
            return "FAIL", "接口字段无写入入口，但有 %d 个脚本在读它" % readers
        return "FAIL", "接口字段无写入入口"
    if fill_n == 0 and not writable:
        return "FAIL", "僵尸字段：零填充且无写入工具"
    if writable and readers == 0:
        return "WARN", "写得进去但没人读"
    if writable and rate < 0.05:
        return "WARN", "设施在但几乎没人用（<5%）"
    if not writable and fill_n > 0:
        return "WARN", "有值但无 CLI 入口（只能由流程内部写）"
    return "PASS", ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    ap.add_argument("--summary", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--top", type=int, default=0)
    a = ap.parse_args()

    cards = load_registry()
    n, cnt = l1_fill(cards)
    all_flags, per, json_fields = l2_writable()

    rows = []
    fields = sorted(cnt.keys())
    if a.only:
        fields = [a.only] if a.only in cnt else []
        if not fields:
            print("字段 %r 不在台账里" % a.only)
            return 2

    for f in fields:
        flags = FIELD_TO_FLAG.get(f, [])
        writable = any(fl in all_flags for fl in flags)
        # 若映射为空，按 --<field> 猜
        if not flags:
            guess = "--" + f.replace("_", "-")
            writable = guess in all_flags
        # 建单路径：task-register --json 能写的字段也算可写
        if not writable and f in json_fields:
            writable = True
        readers, who = l3_readers(f, exclude_readers=("field-three-layer.py",))
        verdict, why = classify(n, cnt[f], writable, readers, field=f)
        rows.append({"field": f, "iface": f in INTERFACE_FIELDS, "l1_fill": cnt[f], "l1_rate": cnt[f] / n if n else 0,
                     "l2_writable": writable, "l3_readers": readers,
                     "verdict": verdict, "why": why, "readers": who[:4]})

    if a.json:
        print(json.dumps({"cards": n, "fields": len(rows), "rows": rows}, ensure_ascii=False))
        return 0

    tally = collections.Counter(r["verdict"] for r in rows)
    print("台账字段三层体检 ｜ 卡片 %d ｜ 字段 %d" % (n, len(rows)))
    print("  写入入口：task-update flags=%d ／ task-register flags=%d ／ register --json 字段=%d"
          % (len(per.get("task-update.py", ())), len(per.get("task-register.py", ())), len(json_fields)))
    print()
    if not a.summary:
        bad = [r for r in rows if r["verdict"] in ("FAIL", "WARN")]
        show = sorted(bad, key=lambda r: (r["verdict"] != "FAIL", r["l1_rate"]))
        if a.top:
            show = show[:a.top]
        if show:
            print("  %-26s %-4s %-6s %-8s %-10s %s" % ("字段", "接口", "判定", "L1填充", "L2可写", "说明"))
            for r in show:
                print("  %-26s %-4s %-6s %5d/%-4d %-10s %s"
                      % (r["field"], "是" if r.get("iface") else "", r["verdict"], r["l1_fill"], n,
                         "是" if r["l2_writable"] else "否", r["why"]))
            print()
    print("RESULT: %d FAIL ／ %d WARN ／ %d PASS（共 %d 字段）"
          % (tally["FAIL"], tally["WARN"], tally["PASS"], len(rows)))
    return 1 if tally["FAIL"] else 0


if __name__ == "__main__":
    sys.exit(main())
