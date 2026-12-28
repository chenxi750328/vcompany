#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEC-0682 判据：done 卡的核验人缺口测量必须诚实（895）。

★ 本件不能回答什么：不判有没有人真的核过、不判该不该关单、不判存量该不该补
  —— 只判这把尺子会不会把「没要求填」读成「填了但没人」。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "done-verify-gap.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:220]))


def run(reg, tool=None):
    env = {k: v for k, v in os.environ.items() if k != "TASK_REGISTRY"}
    env["TASK_REGISTRY"] = reg
    r = subprocess.run([sys.executable, tool or TOOL, "--json"], capture_output=True, text=True,
                       timeout=120, env=env)
    try:
        return r.returncode, json.loads(r.stdout or "{}"), r.stdout + r.stderr
    except Exception:
        return r.returncode, {}, r.stdout + r.stderr


def row(cid, status="done", **kw):
    d = {"id": cid, "status": status, "title": "夹具"}
    d.update(kw)
    return d


def main():
    tmp = tempfile.mkdtemp(prefix="dv0682-")
    reg = os.path.join(tmp, "reg.jsonl")
    sig = [{"role": "executor", "at": "2026-11-28T10:00:00+08:00", "intent_hash": "aaaa"},
           {"role": "dispatcher", "at": "2026-11-28T10:05:00+08:00", "intent_hash": "aaaa"}]
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(row("TSK-DEL-9001", agreements=sig), ensure_ascii=False) + "\n")       # 字段缺失 + 双签齐
        f.write(json.dumps(row("TSK-DEL-9002", verified_by_ag=None), ensure_ascii=False) + "\n")  # 字段=null
        f.write(json.dumps(row("TSK-DEL-9003", verified_by_ag="chenzhengqi", agreements=sig),
                           ensure_ascii=False) + "\n")                                           # 有核验人
        f.write(json.dumps(row("TSK-DEL-9004", status="open"), ensure_ascii=False) + "\n")        # 非 done，不计
        f.write(json.dumps(row("TSK-DEL-9005", agreements=sig), ensure_ascii=False) + "\n")       # 字段缺失 + 双签齐
        # 签名行在、**at 缺失** ⇒ 既不是"可核"，也不是"没签"（VP 897 现场差出来的那一档）
        f.write(json.dumps(row("TSK-DEL-9006", agreements=[
            {"role": "executor"}, {"role": "dispatcher"}]), ensure_ascii=False) + "\n")

    print("\n[① 三态必须分列（870：字段不存在 ≠ 值为空）]")
    rc, d, raw = run(reg)
    ck("①-1 rc=0", rc == 0, raw[-200:])
    ck("①-2 done 计 5 张（非 done 不计）", d.get("done_total") == 5, d.get("done_total"))
    ck("①-3 字段缺失 3（9001/9005/9006）", d.get("gap_field_absent") == 3, d.get("gap_field_absent"))
    ck("①-4 字段=null 1（9002）单列，不与缺失合并", d.get("gap_field_null") == 1, d.get("gap_field_null"))
    ck("①-5 有核验人 1（9003）", d.get("verified_named") == 1, d.get("verified_named"))
    ck("①-6 缺口 = 缺失 + null = 4", d.get("gap_total") == 4, d.get("gap_total"))
    ck("①-7 partition_ok（1+3+1 == 5，三态不重不漏）", d.get("partition_ok") is True, d.get("partition_ok"))

    print("\n[② 双签齐的缺口必须单列（VP 说的『可核的优先队列』）]")
    ck("②-1 gap_signed_both=2（9001/9005 双签齐）", d.get("gap_signed_both") == 2, d.get("gap_signed_both"))
    ck("②-2 队列里不含 9002（它没签名，不是同一档）",
       "TSK-DEL-9002" not in (d.get("gap_signed_both_ids") or []), d.get("gap_signed_both_ids"))

    print("\n[②b 签名三档必须分列（VP 897：他的 47 与我的 39 都不是错的，是三个问题）]")
    ck("②b-1 三档之和 == 缺口", d.get("sign_partition_ok") is True,
       {"both": d.get("gap_signed_both"), "no_at": d.get("gap_signed_no_at"),
        "never": d.get("gap_never_signed"), "gap": d.get("gap_total")})
    ck("②b-2 双签齐(有at)=2｜缺时刻=1（9006）｜连角色都不全=1（9002）",
       (d.get("gap_signed_both"), d.get("gap_signed_no_at"), d.get("gap_never_signed")) == (2, 1, 1),
       (d.get("gap_signed_both"), d.get("gap_signed_no_at"), d.get("gap_never_signed")))

    print("\n[③ 反例自证：把「字段缺失」算成「有核验人」⇒ ①-3/①-6 必须变红]")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('        if "verified_by_ag" not in r:\n            absent.append(r["id"])',
                      '        if "verified_by_ag" not in r:\n            named.append(r["id"])  # 变异', 1)
    ck("③-1 mutation 打到判别处", mut != src, "找不到字段缺失分支")
    mp = os.path.join(tmp, "mut.py")
    open(mp, "w", encoding="utf-8").write(mut)
    rc2, d2, raw2 = run(reg, tool=mp)
    ck("③-2 变异后 缺口不再等于 4（证明缺口是算出来的）",
       d2.get("gap_total") != 4, d2.get("gap_total"))

    print("\n[④ 数值必须带时刻与口径（876/842）]")
    ck("④-1 带 measured_at", bool(d.get("measured_at")), d.get("measured_at"))
    ck("④-2 note 明说缺口=缺失+null 且两者指向不同改法",
       "补门禁" in str(d.get("note")) and "补填写" in str(d.get("note")), d.get("note"))

    print("\n[⑤ 严进：台账不存在 ⇒ rc=2，不许报 0 缺口]")
    rc3, d3, raw3 = run(os.path.join(tmp, "nope.jsonl"))
    ck("⑤-1 缺台账 ⇒ rc=2 且 E_NO_REGISTRY", rc3 == 2 and "E_NO_REGISTRY" in raw3, (rc3, raw3[:120]))

    print("\nTSK-DEC-0682 判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
