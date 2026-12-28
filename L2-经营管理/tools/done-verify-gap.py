#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""done 卡的「核验人」缺口测量（VP 895：`done` 不证明有人核过，只证明有人写了证据引用）。

★ 本件**不能**回答什么（陈方弦 §9.81c，写在这里因为读者最容易在这里越界）：
  · 它不判「有没有人核过」—— 它只判「台账里有没有记核验人」。
    有人核了但没记账、记了但没真核过，在这件里**长得一样**。要判真假，得看会话锚与第二席回执。
  · 它不判该不该关单（881：双签齐 ≠ 可关单，同理有核验人 ≠ 该关）。
  · 它不追溯证据内容，只数三个键：status / verified_by_ag / agreements[].at。

★ 字段三态必须分开（VP 859「判不了自成一档」/ 870「字段不存在 ≠ 值为空」）：
    「字段缺失」   = 写这张卡的那条路径**根本没有这个字段**（门禁没要求）
    「字段在=None」= 写了这个键，值是空（有人填过表，但留白了）
    「有核验人」   = 真有人名
  三者在一张报表上如果不是三行，读者会把「没要求填」读成「填了但没人」。
"""
import argparse
import datetime as _dt
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


def now_iso():
    return _dt.datetime.now(_dt.timezone(_dt.timedelta(hours=8))).replace(microsecond=0).isoformat()


def load_last(path):
    last = {}
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if isinstance(d, dict) and d.get("id"):
                last[d["id"]] = d
    return last


def _signed(row, role, need_at=True):
    """role 是否有签名。need_at=False 时只要求**签名行在**，不要求有 at。

    ★ 2026-11-28 17:11 VP 897 现场：他的「双签齐 47」与我的「39」都没错 ——
      我用「两端都有 at」，他用「两个角色都在」。差出来的那 10 张是**签名行在、时刻缺**。
      ⇒ 这一档必须单列：它既不是"没签"，也不是"可核"（没有时刻就没法说清是哪一刻签的，876）。
    """
    for a in (row.get("agreements") or []):
        if isinstance(a, dict) and a.get("role") == role and (a.get("at") or not need_at):
            return True
    return False


def measure(rows):
    done = [r for r in rows if str(r.get("status")) == "done"]
    absent, nulled, named = [], [], []
    for r in done:
        if "verified_by_ag" not in r:
            absent.append(r["id"])
        elif r.get("verified_by_ag") is None or str(r["verified_by_ag"]).strip() == "":
            nulled.append(r["id"])
        else:
            named.append(r["id"])
    gap = set(absent) | set(nulled)
    signed_gap = [r["id"] for r in done
                  if r["id"] in gap and _signed(r, "executor") and _signed(r, "dispatcher")]
    signed_no_at = [r["id"] for r in done
                    if r["id"] in gap and r["id"] not in signed_gap
                    and _signed(r, "executor", need_at=False) and _signed(r, "dispatcher", need_at=False)]
    never_signed = [r["id"] for r in done
                    if r["id"] in gap and r["id"] not in signed_gap and r["id"] not in signed_no_at]
    return {
        "measured_at": now_iso(),
        "registry": REG,
        "done_total": len(done),
        "verified_named": len(named),
        "gap_total": len(gap),
        "gap_field_absent": len(absent),
        "gap_field_null": len(nulled),
        "gap_signed_both": len(signed_gap),
        "gap_signed_both_ids": sorted(signed_gap)[:20],
        # ★ 三档签名状态，缺一档就会把两种不同工作量算成一种
        "gap_signed_both": len(signed_gap),          # 两端都有时刻 ⇒ 可直接补核
        "gap_signed_no_at": len(signed_no_at),       # 签名行在、**时刻缺** ⇒ 先补时刻才谈补核
        "gap_never_signed": len(never_signed),       # 连角色都不全 ⇒ 先追签名
        "gap_signed_no_at_ids": sorted(signed_no_at)[:20],
        "sign_partition_ok": len(signed_gap) + len(signed_no_at) + len(never_signed) == len(gap),
        "partition_ok": len(named) + len(absent) + len(nulled) == len(done),
        # 分档口径（不许把三态加成两个数）
        "note": "缺口 = 字段缺失 + 字段为null；两者分列，因为它们指向不同的改法（补门禁 / 补填写）",
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not os.path.exists(REG):
        print(json.dumps({"status": "error", "code": "E_NO_REGISTRY", "registry": REG},
                         ensure_ascii=False) if a.json else "E_NO_REGISTRY: %s" % REG)
        return 2
    m = measure(load_last(REG).values())
    if a.json:
        print(json.dumps(m, ensure_ascii=False, indent=1))
        return 0
    print("done 卡 %d 张｜有核验人 %d｜缺口 %d（字段缺失 %d + 字段为null %d）｜缺口里双签齐 %d"
          % (m["done_total"], m["verified_named"], m["gap_total"],
             m["gap_field_absent"], m["gap_field_null"], m["gap_signed_both"]))
    print("签名三档：两端都有时刻 %d｜**签名行在但缺时刻 %d**｜连角色都不全 %d（合计必须 == 缺口 %d：%s）"
          % (m["gap_signed_both"], m["gap_signed_no_at"], m["gap_never_signed"], m["gap_total"],
             "OK" if m["sign_partition_ok"] else "**不齐**"))
    print("measured_at=%s｜★ 本件只判『台账里有没有记核验人』，不判『有没有人核过』" % m["measured_at"])
    if m["gap_signed_both_ids"]:
        print("缺口且双签齐（可补核的优先队列）：%s%s"
              % (", ".join(m["gap_signed_both_ids"][:10]),
                 "…" if len(m["gap_signed_both_ids"]) > 10 else ""))
    return 0 if m["partition_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
