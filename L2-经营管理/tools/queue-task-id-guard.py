#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""上台队列 `task_id` 的双向守卫 + "空"的分档（陈方弦 2026-11-29T01:33 §9.233）。

来由（我复跑一致）：
  `reports/president-pending-queue.jsonl` 的 2026-11-28 空族 = **8 行 = 6 个唯一 id**，
  而这 8 行混了两档：**缺 `task_id` 键 1 行**（这版没这个字段）+ **键存在且空串 7 行**（写过但写空了）。
  合并成"空 8 行"= 把 schema 问题与数据问题写成一个数。

两条判据（他落，本工具执行）：
  ① **双向**：task_id 空 ⇒ `no_task_reason` 必须存在且取值在枚举内；**task_id 非空 ⇒ `no_task_reason` 必须不存在/为 null**。
     单向守卫会被"顺手补一个字段"绕过 —— 既然要它填，就不许它乱填。
  ② 枚举必须 ≥2 个**当前真实取值**，且同屏能举出 ≥2 个样本 id；举不出 ⇒ 它不是原因字段，是"这个字段存在过"的标记。

rc：0 干净｜20 有违规（单向违规 / 越界枚举 / 缺键与空串未分档报出）｜2 判据不可用（队列文件读不到）
用法：tools/queue-task-id-guard.py [--json] [--since YYYY-MM-DD] [--enum v1,v2]
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.environ.get("QUEUE_FILE") or os.path.join(ROOT, "reports", "president-pending-queue.jsonl")
# 枚举真源：允许用 --enum 覆盖；默认取自 queue 里实际出现过的取值（≥2 才承认它是"原因字段"）
DEFAULT_ENUM = ("generated_by_trigger", "no_task_linkable", "manual_no_task", "duplicate_superseded")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--since", default="")
    ap.add_argument("--enum", default=",".join(DEFAULT_ENUM))
    a = ap.parse_args()
    enum = tuple(x.strip() for x in a.enum.split(",") if x.strip())

    try:
        rows = [json.loads(l) for l in open(QUEUE, encoding="utf-8") if l.strip()]
    except OSError as e:
        print(json.dumps({"code": "E_QUEUE_UNREADABLE", "detail": str(e)}, ensure_ascii=False))
        return 2

    # ★★★ 第三层（陈方瑟 2026-11-29T04:41）：**"过滤后报数"必须同屏给"过滤前同一个数"。**
    #   `--since` 是过滤：8（窗口内）与 98（全文件）指的是同一件事，只报前者会让读者按 8 去估体量。
    #   ⇒ 两个分母都算一遍、同屏印出（这一步不是加解释，是加两个数）。
    _all_rows = list(rows)
    def _buckets(rs):
        _fam = [r for r in rs if not str(r.get("task_id") or "").strip()]
        return {"rows": len(rs), "empty_family": len(_fam),
                "missing_key": sum(1 for r in _fam if "task_id" not in r),
                "empty_str": sum(1 for r in _fam if "task_id" in r)}
    _buckets_all = _buckets(_all_rows)
    if a.since:
        rows = [r for r in rows if str(r.get("staged_at") or r.get("ts") or "")[:10] >= a.since]
    _buckets_window = _buckets(rows)

    fam = [r for r in rows if not str(r.get("task_id") or "").strip()]
    missing_key = [r for r in fam if "task_id" not in r]
    empty_str = [r for r in fam if "task_id" in r]
    # ① 双向
    need = [r for r in fam if not str(r.get("no_task_reason") or "").strip()]
    has_but_not_needed = [r for r in rows
                          if str(r.get("task_id") or "").strip() and r.get("no_task_reason") not in (None, "")]
    bad_enum = [r for r in fam if str(r.get("no_task_reason") or "").strip()
                and str(r.get("no_task_reason")).strip() not in enum]
    # ② 枚举里"当前真实取值"必须 ≥2 且各能举出样本 id
    used = collections.Counter(str(r.get("no_task_reason")).strip() for r in fam
                               if str(r.get("no_task_reason") or "").strip())
    real_vals = [v for v, n in used.items() if n >= 1]
    samples = {v: [r.get("id") for r in fam if str(r.get("no_task_reason") or "").strip() == v][:2] for v in used}

    problems = []
    if need:
        problems.append({"code": "E_NO_TASK_REASON_MISSING", "n": len(need),
                         "ids": [r.get("id") for r in need][:5],
                         "why": "task_id 空 ⇒ no_task_reason 必须存在且在枚举内（单向守卫会被顺手补字段绕过）"})
    if has_but_not_needed:
        problems.append({"code": "E_NO_TASK_REASON_ON_TASKED_ROW", "n": len(has_but_not_needed),
                         "ids": [r.get("id") for r in has_but_not_needed][:5],
                         "why": "task_id 非空 ⇒ no_task_reason 必须不存在/为 null（反向守卫）"})
    if bad_enum:
        problems.append({"code": "E_NO_TASK_REASON_OUT_OF_ENUM", "n": len(bad_enum),
                         "ids": [r.get("id") for r in bad_enum][:5], "enum": list(enum)})
    if len(real_vals) < 2:
        problems.append({"code": "W_ENUM_DEGENERATE", "n": len(real_vals), "used": dict(used),
                         "why": "原因字段若只取到 0/1 个真实值，它不是原因字段，是『这个字段存在过』的标记"})

    out = {
        "queue": os.path.relpath(QUEUE, ROOT) if QUEUE.startswith(ROOT) else QUEUE,
        "rows": len(rows),
        "empty_family": len(fam),
        "empty_missing_key": len(missing_key),
        "empty_empty_str": len(empty_str),
        "empty_unique_ids": len({r.get("id") for r in fam}),
        "denominators": {
            "window": dict(_buckets_window, since=(a.since or None)),
            "whole_file": _buckets_all,
            "note": ("同一个谓词两个分母：窗口内 %d 行 / 全文件 %d 行 —— 只报窗口会让读者按前者估体量；"
                     "恒等式/桶分档再准，也只证『没丢行』，不证『这个数没偏』"
                     % (_buckets_window["rows"], _buckets_all["rows"])),
        },
        "split_note": "空必须分档：缺键=这版没这个字段（schema），空串=写过但写空了（数据）。合并成一个数=把两件事写成一件。",
        "enum": list(enum),
        "reason_used": dict(used),
        "reason_samples": samples,
        "problems": problems,
        "code": (problems[0]["code"] if problems else "OK"),
    }
    _hard = [p for p in problems if str(p.get("code", "")).startswith("E_")]
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("队列 %s｜行 %d" % (out["queue"], out["rows"]))
        print("task_id 空族 %d 行 = **缺键 %d + 空串 %d**（唯一 id %d）"
              % (len(fam), len(missing_key), len(empty_str), out["empty_unique_ids"]))
        print("no_task_reason 已用取值：%s" % (dict(used) or "（一个都没有）"))
        for p in problems:
            print("  ✗ %s n=%d %s" % (p["code"], p["n"], p.get("why", "")))
        print("[queue-task-id-guard] rc=%d code=%s（硬问题 %d／提醒 %d）"
              % (20 if _hard else 0, out["code"], len(_hard), len(problems) - len(_hard)))
    # 分档：E_* 才是红（20）；只有 W_*（枚举退化）不改 rc —— 否则"提醒"与"违规"同码
    _hard = [p for p in problems if str(p.get("code", "")).startswith("E_")]
    return 20 if _hard else 0


if __name__ == "__main__":
    sys.exit(main())
