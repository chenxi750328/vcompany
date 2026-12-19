#!/usr/bin/env python3
"""判据陈旧判定（TC6②）覆盖率修复 · 变异自证（2026-11-25 DP）

背景（陈方思实测，DP 复算）：
  · task-register.py 不写 test_cases_ts，只有 task-amend.py 追加用例时写；
  · 全台账 230 单有 test_cases，仅 3 单带 ts ⇒ 陈旧判定实际覆盖率 1.3%；
  · 检查器原写法 `if len(_ts) == len(cases):` 在字段缺失时**整段跳过**，返回值里看不出「没判」
    ⇒ 沉默的通过（比红更危险：它给人"验过了"的错觉）。

本文件证明三件事：
  ① 新登记的单会带等长 test_cases_ts（task-register 修复生效）；
  ② 无 ts 的老单**明示** cases_staleness=skipped_no_ts，不再是静默跳过；
  ③ 该明示是**有区分力**的断言 —— 按旧实现跑，这个断言必须失败（负向对照）。
"""
import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path("/home/cx/dptest")
fails = []


def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        fails.append(name)


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, str(path))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


ti = load(ROOT / "tools/task-intent.py", "ti")

TS = ["2026-11-25T10:00:00+08:00", "2026-11-25T10:01:00+08:00", "2026-11-25T10:02:00+08:00"]


def cc(ats):
    return [{"index": i, "ok": True, "evidence_ref": "commit:x", "at": a} for i, a in enumerate(ats)]


def row(**kw):
    r = {"test_cases": ["case-a-xxxx", "case-b-xxxx", "case-c-xxxx"],
         "cases_checked": cc(["2026-11-25T10:10:00+08:00"] * 3)}
    r.update(kw)
    return {k: v for k, v in r.items() if v is not None}


print("【1】新数据：带 ts 且核验晚于判据 ⇒ 绿，且明示 checked")
r = row(test_cases_ts=TS)
out = ti.check_cases(r)
chk("TC1 判据不陈旧 ⇒ ok", out["ok"], out["problems"])
chk("TC1 cases_staleness=checked（真的判了）", out.get("cases_staleness") == "checked", out.get("cases_staleness"))

print("\n【2】陈旧：判据后来才追加（核验时间早于 ts）⇒ 必须红")
# 判据 ts 晚于核验时间 ⇒ 陈旧（核验的是老判据）。核验时间显式给，不靠 base 默认值。
r = row(test_cases_ts=["2026-11-25T10:05:00+08:00"] * 3,
        cases_checked=cc(["2026-11-25T09:00:00+08:00"] * 3))
out = ti.check_cases(r)
chk("TC2 陈旧 ⇒ E_CASES_STALE", any("E_CASES_STALE" in p for p in out["problems"]), out["problems"])
chk("TC2 且 cases_staleness=checked（判了才发现陈旧，不是跳过）",
    out.get("cases_staleness") == "checked", out.get("cases_staleness"))

print("\n【3】核心：老单无 ts ⇒ 不刷红，但必须**明示跳过**（本次修复点）")
r = row()
out = ti.check_cases(r)
chk("TC3 无 ts ⇒ 不误红（向后兼容保持）", out["ok"], out["problems"])
chk("TC3 cases_staleness=skipped_no_ts（不再静默）",
    out.get("cases_staleness") == "skipped_no_ts", out.get("cases_staleness"))

print("\n【4】有 ts 但与用例不等长 ⇒ 数据不一致，同样明示（不当成判过）")
r = row(test_cases_ts=["2026-11-25T10:00:00+08:00"])
out = ti.check_cases(r)
chk("TC4 cases_staleness=skipped_len_mismatch",
    out.get("cases_staleness") == "skipped_len_mismatch", out.get("cases_staleness"))

print("\n【5】完全没有核验记录 ⇒ skipped_no_checks（旧版同样是静默的另一种）")
r = {"test_cases": ["a" * 10, "b" * 10, "c" * 10]}
out = ti.check_cases(r)
chk("TC5 无核验记录 ⇒ 红 E_CASES_UNVERIFIED", any("E_CASES_UNVERIFIED" in p for p in out["problems"]), out["problems"])
chk("TC5 cases_staleness=skipped_no_checks", out.get("cases_staleness") == "skipped_no_checks", out.get("cases_staleness"))

print("\n【6】负向对照（变异）：按**旧实现**跑同一输入，TC3 那条断言必须失败")
# 旧实现原样复刻：只有 `if len(_ts) == len(cases)` 分支，没有任何外显字段
def old_check_cases(row):
    res = {"ok": False, "code": 20, "problems": []}
    cases = row.get("test_cases") or []
    checked = {int(c["index"]): c for c in (row.get("cases_checked") or [])}
    missing = [i for i in range(len(cases)) if i not in checked]
    if missing:
        res["problems"].append("E_CASES_UNVERIFIED")
    if checked:
        _ts = [str(x) for x in (row.get("test_cases_ts") or [])]
        if len(_ts) == len(cases):
            res["problems"].append("(旧版此处才会判陈旧)")
    res["ok"] = not res["problems"]
    return res


old = old_check_cases(row())
chk("TC6-变异 旧实现对同一输入**没有** cases_staleness 字段（证明新断言能区分新旧）",
    "cases_staleness" not in old, list(old.keys()))

print("\n【7】端到端：task-register 登记带用例的单 ⇒ 自动生成等长 ts（dry-run，不写台账）")
tr = load(ROOT / "tools/task-register.py", "tr")
payload = {
    "category": "DEL", "sub_type": "DEL-WO", "origin": "project", "channel": "session",
    "title": "判据陈旧判定覆盖率修复的自证用单（dry-run，不落库）",
    "owner_seat": "chenzhengfei",
    "dispatcher": "陈小九（chenxiaojiu/DP·ops）",
    "stage": "测试",
    "acceptance_criteria": "dry-run 返回的记录里 test_cases_ts 与 test_cases 等长",
    "dedup_key": "fixture-cases-ts-coverage-20261125-dryrun",
    "test_cases": ["用例一：内容够长", "用例二：内容够长", "用例三：内容够长"],
}
ok, msg, rec = tr.register(dict(payload), dry_run=True)
ts = rec.get("test_cases_ts") or []
chk("TC7 登记成功（dry-run）", ok, msg)
chk("TC7 生成的 ts 与用例等长", len(ts) == len(rec.get("test_cases") or []), f"{len(ts)} vs {len(rec.get('test_cases') or [])}")
chk("TC7 ts 每条都是 ISO 时刻字符串", all(isinstance(x, str) and "T" in x for x in ts), ts[:2])
# 直接交给检查器：新单的陈旧判定应当**真的在判**（checked），而不是跳过
nt = ti.check_cases({"test_cases": rec["test_cases"], "test_cases_ts": ts,
                     "cases_checked": [{"index": i, "ok": True, "evidence_ref": "commit:x",
                                        "at": "2026-11-25T23:59:00+08:00"} for i in range(len(ts))]})
chk("TC7 新单进检查器 ⇒ cases_staleness=checked（覆盖率修复生效）",
    nt.get("cases_staleness") == "checked", nt.get("cases_staleness"))

# ═════════ R-20261211 二阶 / 三阶自证（2026-11-25 DP 补）═════════
# 判据本体：ti.check_cases(row) → (ok, cases_staleness)。二阶要求「语义不变 ⇒ 判定不变」，
# 且必须带锚点（加/去掉 test_cases_ts 必须改判），否则恒真出口也能蒙过二阶。

def grade(r):
    o = ti.check_cases(r)
    return (bool(o.get("ok")), o.get("cases_staleness"))


R_BASE = row()                                   # 无 ts ⇒ 应 skipped_no_ts
R_E1 = dict(reversed(list(row().items())))       # 等价：键顺序反转
R_E2 = dict(row(), note="与判定无关", hostname="node-a")   # 等价：多带无关字段
R_E3 = row(cases_checked=[{**c, "evidence_ref": "commit:y"} for c in cc(["2026-11-25T10:10:00+08:00"] * 3)])
R_ANCHOR = row(test_cases_ts=TS)                  # 非等价：补上 ts ⇒ 必须改判 checked

print("\n【二阶】等价改动必须「无区分力」（判定不许变）")
b = grade(R_BASE)
chk("S2-a 等价变异 E1（键顺序反转）⇒ 判定与基线一致", grade(R_E1) == b, f"{grade(R_E1)} vs {b}")
chk("S2-b 等价变异 E2（多带无关字段）⇒ 判定与基线一致", grade(R_E2) == b, f"{grade(R_E2)} vs {b}")
chk("S2-c 等价变异 E3（证据引用值变化）⇒ 判定与基线一致", grade(R_E3) == b, f"{grade(R_E3)} vs {b}")
chk("S2-anchor 锚点：补上 test_cases_ts 必须改判 ⇒ 判据有区分力",
    grade(R_ANCHOR) != b, f"补ts={grade(R_ANCHOR)} 基线={b}")


def second_order_proof(forced=None):
    g = forced or grade
    no_discrimination = (g(R_BASE) == g(R_E1) == g(R_E2) == g(R_E3))
    anchor = (g(R_ANCHOR) != g(R_BASE))
    return {"无区分力": no_discrimination, "锚点": anchor,
            "结论": "二阶成立" if (no_discrimination and anchor) else "二阶失败"}


print("\n【三阶】强制判定出口恒真 / 恒假 ⇒ 二阶自证必须失败")
real = second_order_proof()
chk("S3-a 正常出口：二阶成立", real["结论"] == "二阶成立", real)
ft = second_order_proof(lambda *a, **k: (True, "checked"))
ff = second_order_proof(lambda *a, **k: (False, "永远红"))
chk("S3-b 出口恒真 ⇒ 二阶必须失败（锚点崩）", ft["结论"] == "二阶失败" and ft["锚点"] is False, ft)
chk("S3-c 出口恒假 ⇒ 二阶必须失败", ff["结论"] == "二阶失败", ff)

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败: " + ", ".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
