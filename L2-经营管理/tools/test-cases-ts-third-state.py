#!/usr/bin/env python3
"""test_cases_ts 第三态判据（陈方弦 2026-11-26 复核后修，8 向）

病灶：用 "0000-00-00T00:00:00+08:00" 当"不知道"的占位 ⇒ 长度一对齐，task-intent 就从
skipped_len_mismatch 变成 checked ⇒ 那几条从未判过的用例被报告成"判过且没问题" =
把看得见的缺口换成看不见的通过。且该哨兵四家解析器全拒，只骗过字符串比较。
修法：占位改用 JSON null；task-intent 增第三态 checked_partial_unknown + ts_unknown_indices。
"""
import importlib.util,json,sys
spec=importlib.util.spec_from_file_location("ti","/home/cx/dptest/tools/task-intent.py")
ti=importlib.util.module_from_spec(spec); spec.loader.exec_module(ti)
def row(cases,ts,at="2026-11-26T10:00:00+08:00"):
    return {"test_cases":cases,"test_cases_ts":ts,
            "cases_checked":[{"index":i,"ok":True,"evidence_ref":"x","at":at} for i in range(len(cases))]}
T=[]
r=ti.check_cases(row(["a","b"],["2026-11-26T09:00:00+08:00","2026-11-26T09:00:00+08:00"]))
T.append(("T1 全真 ts ⇒ checked", r["cases_staleness"]=="checked" and "ts_unknown_indices" not in r))
r=ti.check_cases(row(["a","b","c","d"],["2026-11-26T09:00:00+08:00",None,None,"2026-11-26T09:05:00+08:00"]))
T.append(("T2 含 null ⇒ checked_partial_unknown", r["cases_staleness"]=="checked_partial_unknown"))
T.append(("T2b 且点名 indices [1,2]", r.get("ts_unknown_indices")==[1,2]))
T.append(("T2c **不得**与纯 checked 同形", r["cases_staleness"]!="checked"))
r=ti.check_cases(row(["a","b"],["0000-00-00T00:00:00+08:00",None]))
T.append(("T3 认历史遗留非法哨兵 ⇒ 仍是第三态", r["cases_staleness"]=="checked_partial_unknown" and r.get("ts_unknown_indices")==[0,1]))
r=ti.check_cases(row(["a","b"],[]))
T.append(("T4 无 ts ⇒ skipped_no_ts（不变）", r["cases_staleness"]=="skipped_no_ts"))
r=ti.check_cases(row(["a","b"],["2026-11-26T09:00:00+08:00"]))
T.append(("T5 长度不等 ⇒ skipped_len_mismatch（不变）", r["cases_staleness"]=="skipped_len_mismatch"))
r=ti.check_cases(row(["a","b"],[None,"2026-11-26T09:00:00+08:00"],at="2026-11-26T08:00:00+08:00"))
T.append(("T6 null 位置不参与陈旧比较（无 TypeError，且不误报 1）",
          r["cases_staleness"]=="checked_partial_unknown" and all("E_CASES_STALE" not in p or "[0]" not in p for p in r["problems"])))
ok=sum(1 for _,v in T if v)
for n,v in T: print(("   ✅ " if v else "   ❌ ")+n)
print("   %d/%d 向已判｜%s" % (ok,len(T),"全绿" if ok==len(T) else "有红"))
sys.exit(0 if ok==len(T) else 1)
