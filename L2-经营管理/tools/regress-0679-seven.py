#!/usr/bin/env python3
"""TSK-DEL-0679 · 回归七件（11 项）执行器 —— 末行必须是单行 JSON。

为什么要有这个件（VP 2026-11-28 19:24 裁定 ① / 我 0679 AC④）：
  AC④ 原文「回归七件必须全绿」在现状下**不可达**（2 条红属另一产线：0681 豁免臂未标记 / 0682 0658 note 漂移）。
  VP 裁定：另立卡收口，AC④ 改写为「11 绿 + 已立卡收口」。
  ⇒ 但"把 2 红拿出去"这个动作本身就是最危险的那一步：**排除一旦静默，就等于消音**（陈方弦 959）。
  ⇒ 所以本件的核心不是"跑 11 个脚本"，是**证明排除是精确的**：
     · 期望排除集 = {T3 → TSK-DEL-0681, T6 → TSK-DEL-0682}
     · 实际红集 ≠ 期望排除集 ⇒ 红（多一条红、或映射不上，都不许被 excluded 吞掉）
     · 被排除的项必须**点名印出来**，不许只印一个"全绿"
用法：
  python3 tools/regress-0679-seven.py            # 人读 + 末行 JSON
  python3 tools/regress-0679-seven.py --json     # 只出单行 JSON
退出码：0 = 11 项全绿或已精确排除；1 = 有未归属的红；2 = 排除集与实测红集不一致（作废）
"""
import datetime
import json
import os
import re
import subprocess
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(BASE, "tools")

# 七件 = 下列 11 项（与 reports/evidence/TSK-DEL-0679/regression-7-*.out 同源）
ITEMS = [
    ("0535/AC", "_test-acceptance-criteria-0535.py"),
    ("0577/note-gate", "_test-dec-note-gate-0577.py"),
    ("0577/reopen", "_test-dec-reopen-0577.py"),
    ("0499/case-coverage", "_test-case-coverage-0499.py"),
    ("0499/closure-gate", "_test-closure-gate-0499.py"),
    ("0583/c4-independence", "_test-c4-independence-0583.py"),
    ("0505/auto-restore", "_test-auto-restore-0505.py"),
    ("0505/closure-predicates", "_test-closure-predicates-0505.py"),
    ("0505/write-outlets", "_test-write-outlets-0505.py"),
    ("0529/deliverables", "_test-deliverables-0529.py"),
    ("receipt/footer", "_test-receipt-footer.py"),
]

# ★ 允许排除的红：必须逐条点名到卡。写死是有意的 ——
#   能从环境变量/参数传进来的"排除集"，等于让调用方自己决定哪条红不算红。
EXPECTED_EXCLUDED = {
    "T3": ("豁免臂：不合格卡未标记（17 张）", "TSK-DEL-0681"),
    "T6": ("禁批量重写：note 漂移 1 张 = TSK-DEC-0658", "TSK-DEL-0682"),
}

RED_TOKEN = re.compile(r"\b(?:FAIL|RED)\s+([A-Z][0-9]{1,2})\b")


def run_item(label, script):
    p = os.path.join(TOOLS, script)
    if not os.path.exists(p):
        return {"label": label, "script": script, "rc": None, "reds": [],
                "absent": True, "tail": "缺件（判据件不存在 ⇒ 红，不是跳过）"}
    r = subprocess.run([sys.executable, p], capture_output=True, text=True, timeout=1800)
    out = (r.stdout or "") + (r.stderr or "")
    reds = sorted(set(RED_TOKEN.findall(out)))
    tail = ""
    for ln in reversed(out.splitlines()):
        if ln.strip():
            tail = ln.strip()[:200]
            break
    return {"label": label, "script": script, "rc": r.returncode, "reds": reds,
            "absent": False, "tail": tail}


def exactness(seen_tokens, expected_keys):
    """实测红标签集合 == 期望排除集？
    ★ 多一条 ⇒ 有未归属的红（不许吞）；少一条 ⇒ **排除集过期**（那条红不该再排除，或已被修掉）
      —— 后者不是灾，但它必须让 runs 变成"作废/待更新"，不许静静变绿。"""
    return sorted(seen_tokens) == sorted(expected_keys)


def verdict(item, expected):
    """item 的裁决：green / excluded / red。"""
    if item["absent"]:
        return "red", "判据件缺失"
    if item["rc"] == 0 and not item["reds"]:
        return "green", ""
    stray = [x for x in item["reds"] if x not in expected]
    if item["rc"] != 0 and not item["reds"]:
        return "red", "rc=%s 但没有可识别的红标签（无法归属 ⇒ 不许当已收口）" % item["rc"]
    if stray:
        return "red", "未归属的红：%s" % ",".join(stray)
    return "excluded", "红项全部落在期望排除集内"


def selftest():
    """三阶自证（R-20261211）：①坏输入必红 ②好输入必绿 ③变异换局面必须翻转。
    ★ 只测"排除的精确性"这个判别器 —— 它是本件唯一的判据，脚本本身绿不绿不归它管。"""
    ok = bad = 0

    def ck(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("  ✅ %s" % name)
        else:
            bad += 1
            print("  ❌ %s %s" % (name, str(detail)[:200]))

    exp = dict(EXPECTED_EXCLUDED)
    good = {"absent": False, "rc": 1, "reds": ["T3", "T6"]}
    ck("① 红恰好等于期望排除集 ⇒ excluded（不是 red）", verdict(good, exp)[0] == "excluded", verdict(good, exp))
    ck("② 多一条未映射的红（T9）⇒ 必须 red", verdict({**good, "reds": ["T3", "T6", "T9"]}, exp)[0] == "red")
    ck("③ 实测只红 T3（T6 已修/消失）⇒ 排除集过期 ⇒ exactness 必须 False（不许静静变绿）",
       exactness(["T3"], exp.keys()) is False, exactness(["T3"], exp.keys()))
    ck("③b 实测红集与期望集完全相同 ⇒ exactness True", exactness(["T3", "T6"], exp.keys()) is True)
    ck("④ rc≠0 但没有可识别红标签 ⇒ 必须 red（归属不了就不许当已收口）",
       verdict({"absent": False, "rc": 1, "reds": []}, exp)[0] == "red")
    ck("⑤ 缺件 ⇒ 必须 red（不是跳过）", verdict({"absent": True, "rc": None, "reds": []}, exp)[0] == "red")
    ck("⑥ 全绿 rc=0 ⇒ green", verdict({"absent": False, "rc": 0, "reds": []}, exp)[0] == "green")
    src = open(os.path.abspath(__file__), encoding="utf-8").read()
    ck("⑦ 排除集不许从环境变量/argv 传入（否则调用方自己决定哪条红不算红）",
       "environ" not in src.split("EXPECTED_EXCLUDED")[1].split("def ")[0]
       and "add_argument(\"--exclude" not in src, "")
    print("\n自证：✅%d ❌%d" % (ok, bad))
    return 0 if bad == 0 else 1


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    items, excluded_seen, reds = [], [], []
    for label, script in ITEMS:
        it = run_item(label, script)
        kind, why = verdict(it, EXPECTED_EXCLUDED)
        it["verdict"], it["why"] = kind, why
        if kind == "excluded":
            for t in it["reds"]:
                excluded_seen.append({"label": label, "token": t,
                                      "reason": EXPECTED_EXCLUDED[t][0],
                                      "card": EXPECTED_EXCLUDED[t][1]})
        if kind == "red":
            reds.append({"label": label, "why": why, "tail": it["tail"]})
        items.append(it)
    n_pass = sum(1 for x in items if x["verdict"] == "green")
    n_excl = sum(1 for x in items if x["verdict"] == "excluded")
    n_red = len(reds)
    # ★ 精确性：实测红标签集合 == 期望排除集（多一个、少一个都不算）
    seen_tokens = sorted({e["token"] for e in excluded_seen})
    exact_all = exactness(seen_tokens, EXPECTED_EXCLUDED.keys())
    exact = exact_all and n_red == 0
    payload = {
        "measured_at": now,
        "items_total": len(ITEMS),
        "pass": n_pass,
        "excluded_items": n_excl,
        "fail": n_red,
        "green_or_excluded": n_pass + n_excl,
        "excluded": excluded_seen,
        "exclusion_exact": exact,
        "exclusion_expected": [{"token": k, "reason": v[0], "card": v[1]}
                               for k, v in sorted(EXPECTED_EXCLUDED.items())],
        "red": reds,
        "note": "pass/excluded/fail 三数必须都能在件里读出来；excluded 非空时不许只印『全绿』",
        "rc": 0 if exact else (2 if not exact and n_red == 0 else 1),
    }
    line = json.dumps(payload, ensure_ascii=False)
    if a.json:
        print(line)
        return payload["rc"]
    print("TSK-DEL-0679 回归七件（%d 项）｜measured_at=%s" % (len(ITEMS), now))
    for it in items:
        mark = {"green": "✅", "excluded": "⚠️", "red": "❌"}[it["verdict"]]
        print("  %s %-26s rc=%-3s %s" % (mark, it["label"], it["rc"], it["tail"]))
    if excluded_seen:
        print("\n  已精确排除（逐条点名到卡，不许只印『全绿』）：")
        for e in excluded_seen:
            print("    ⚠️ %s %s ⇒ %s｜%s" % (e["label"], e["token"], e["card"], e["reason"]))
    for r in reds:
        print("  ❌ %s：%s" % (r["label"], r["why"]))
    print("\n  合：pass=%d ｜excluded_items=%d（红项 %d 条，全部已映射）｜fail=%d ｜exclusion_exact=%s"
          % (n_pass, n_excl, len(excluded_seen), n_red, exact))
    print(line)
    return payload["rc"]


if __name__ == "__main__":
    sys.exit(main())
