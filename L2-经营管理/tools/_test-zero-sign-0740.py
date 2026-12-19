#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0740 —— 「零签 >30d」这个桶名必须能被桶里每个成员验证。

病：桶 `rest_zero_open` 里混着 pending/pending_president/proposed/blocked/ruled 五种状态，
其中 ruled 是"已裁未签"、**根本不是"在途未签"**；于是同一句话两个人算出互斥结论
（我「17 张」／VP「在途最老 28 天、>=30d = 0」），**两个都对**，数的是两个状态域。

本判据为 0740 的 AC1–AC5 提供机械读数（夹具台账，不碰生产）：
  AC1 >30d 且 inflight 的零签 == 0，且 inflight_n 与 >30d 总数**同屏**
  AC2 非在途按状态点名且闭合（和值 == noninflight_n）
  AC3 可加性 inflight + noninflight == 总数，正控（造 1 张 open 且 >30d）后仍闭合
  AC4 桶名自证：正控=恢复旧断言（over_30d==0）必须红；负控=现状必须绿
  AC5 ruled 单列（已裁未签 ≠ 在途超期），给 id 与处置路径
"""
import datetime
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "sign-invariants.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def _old(days):
    return (datetime.datetime.now().astimezone() - datetime.timedelta(days=days)).isoformat(timespec="seconds")


def card(tid, status, age_days, **kw):
    d = {"id": tid, "status": status, "created_ts": _old(age_days), "updated_ts": _old(age_days),
         "owner_seat": "chenzhengfei", "category": "DEL", "title": tid,
         "acceptance_criteria": "AC", "test_cases": [{"id": "TC1"}], "agreements": []}
    d.update(kw)
    return d


def run(rows):
    td = tempfile.mkdtemp(prefix="zs740-")
    reg = os.path.join(td, "r.jsonl")
    with open(reg, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    r = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True,
                       env=dict(os.environ, TASK_REGISTRY=reg), timeout=300)
    # ★ 输出是 indent 多行 ⇒ 必须整段解析。逐行解析会得到 str/int（"0"、"pending" 这种行），
    #   然后 d.get(...) 直接 AttributeError —— 又一次"夹具把被测件读错"。
    try:
        d = json.loads((r.stdout or "").strip() or "{}")
    except Exception:                                              # noqa: BLE001
        d = {}
    return r.returncode, d, (r.stdout or "") + (r.stderr or "")


def main():
    rows = [
        card("TSK-Z1", "pending", 40),
        card("TSK-Z2", "pending_president", 40),
        card("TSK-Z3", "proposed", 40),
        card("TSK-Z4", "blocked", 40),
        card("TSK-Z5", "ruled", 40),
        card("TSK-Z6", "open", 10),                 # 在途但未超龄
        card("TSK-Z7", "closed", 40),               # 不在分母（非零签形态）
    ]
    rc, d, out = run(rows)
    sp = d.get("zero_sign_over_30d_split") or {}

    print("[AC1 inflight 与 >30d 总数必须同屏，且 inflight 零签 == 0]")
    ck("AC1-1 同屏出现 over_30d 总数与 inflight_n（缺一不可）",
       d.get("zero_sign_over_30d_total_n") is not None and sp.get("inflight_n") is not None, (d.get("zero_sign_over_30d_total_n"), sp.get("inflight_n")))
    ck("AC1-2 >30d 且 inflight 的零签 == 0（夹具里 open 只有 10 天）",
       sp.get("inflight_n") == 0, sp.get("inflight_n"))
    ck("AC1-3 >30d 总数 == 5（pending/pending_president/proposed/blocked/ruled）",
       d.get("zero_sign_over_30d_total_n") == 5, d.get("zero_sign_over_30d_total_n"))

    print("\n[AC2 非在途按状态点名且和值闭合]")
    bs = sp.get("by_status") or {}
    ck("AC2-1 五种状态各 1 张（点名，不是笼统一桶）",
       bs == {"blocked": 1, "pending": 1, "pending_president": 1, "proposed": 1, "ruled": 1}, bs)
    ck("AC2-2 和值 == noninflight_n == 5（差=0）",
       sum(bs.values()) == sp.get("noninflight_n") == 5, (sum(bs.values()), sp.get("noninflight_n")))
    ck("AC2-3 rc=0（闭合本身就是绿，不是「有 >30d 就红」）", rc == 0, rc)

    print("\n[AC3 可加性 + 正控（造 1 张 open 且 >30d 零签 ⇒ inflight_n=1 且等式仍成立）]")
    ck("AC3-1 inflight_n + noninflight_n == zero_sign_over_30d_total_n",
       sp.get("inflight_n", -1) + sp.get("noninflight_n", -1) == d.get("zero_sign_over_30d_total_n"),
       (sp.get("inflight_n"), sp.get("noninflight_n"), d.get("zero_sign_over_30d_total_n")))
    rc2, d2, _ = run(rows + [card("TSK-Z8", "open", 35)])
    sp2 = d2.get("zero_sign_over_30d_split") or {}
    ck("AC3-2 正控：加一张 open 且 35 天 ⇒ inflight_n=1，总数 6，等式仍成立",
       sp2.get("inflight_n") == 1 and d2.get("zero_sign_over_30d_total_n") == 6
       and sp2.get("inflight_n", 0) + sp2.get("noninflight_n", 0) == 6,
       (sp2.get("inflight_n"), d2.get("zero_sign_over_30d_total_n")))

    print("\n[AC4 桶名自证：正控恢复旧断言必须红，负控现状必须绿]")
    _src = open(TOOL, encoding="utf-8").read()
    _anc = '    INFLIGHT = {"open", "in_progress"}'
    ck("AC4-0 变异锚点存在（在途状态族定义）", _anc in _src, "锚点未命中")
    if _anc in _src:
        _mp = os.path.join(BASE, "tools", "_mut_zero_sign_740.py")
        try:
            # 变异体 = 回到"整个 >30d 桶都算在途"的旧口径（= 我 01:32 报 17 张的读法）
            open(_mp, "w", encoding="utf-8").write(
                _src.replace(_anc, '    INFLIGHT = {"open", "in_progress", "pending", "pending_president", "proposed", "blocked", "ruled"}', 1))
            td = tempfile.mkdtemp(prefix="zs740m-")
            reg = os.path.join(td, "r.jsonl")
            with open(reg, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
            r2 = subprocess.run([sys.executable, _mp, "--json"], capture_output=True, text=True,
                                env=dict(os.environ, TASK_REGISTRY=reg), timeout=300)
            try:
                dm = json.loads((r2.stdout or "").strip() or "{}")
            except Exception:                                      # noqa: BLE001
                dm = {}
            ck("AC4-1 正控（旧口径：所有状态都算在途）⇒ inflight_n 从 0 变 5 ⇒ AC1-2 必红",
               (dm.get("zero_sign_over_30d_split") or {}).get("inflight_n") == 5,
               (dm.get("zero_sign_over_30d_split") or {}).get("inflight_n"))
            ck("AC4-2 负控：现状 inflight_n=0 ⇒ AC1-2 绿（同一个断言，两种输入给出相反结果）",
               sp.get("inflight_n") == 0, sp.get("inflight_n"))
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n[AC5 ruled 单列：已裁未签 ≠ 在途超期]")
    ck("AC5-1 ruled 3→此处 1 张，出现在 noninflight_ids 里且被单独点名",
       "TSK-Z5" in (sp.get("noninflight_ids") or []) and bs.get("ruled") == 1, sp.get("noninflight_ids"))

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/sign-invariants.py@zero_sign_over_30d_split",
                      "measured_domain": P + F, "target_domain": P + F, "pass": P, "fail": F,
                      "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
