#!/usr/bin/env python3
"""TSK-DEL-0499 TC6 判据自证：『判据是否被验』必须按 index 覆盖集 + 时间新鲜度判，
不得数 test_cases 长度（那是另一种"结论对、理由假"）。"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location("ti", "tools/task-intent.py")
ti = importlib.util.module_from_spec(spec); spec.loader.exec_module(ti)
fails = []
def chk(n, ok, d=""):
    print(("  ✅ " if ok else "  ❌ ") + n + ("  " + str(d)[:110] if d else ""))
    if not ok: fails.append(n)

T = ["2026-11-24T05:00:00+08:00", "2026-11-24T05:05:00+08:00", "2026-11-24T05:06:00+08:00"]
def cc(idx_at):
    return [{"index": i, "ok": True, "evidence_ref": "commit:x", "at": at} for i, at in idx_at.items()]
base = {"test_cases": ["a" * 10, "b" * 10, "c" * 10], "test_cases_ts": T,
        "cases_checked": cc({0: "2026-11-24T05:01:00+08:00", 1: "2026-11-24T05:06:30+08:00", 2: "2026-11-24T05:06:40+08:00"})}
chk("TC6a 三条全验且时间新 ⇒ 绿", ti.check_cases(dict(base))["problems"] == [], ti.check_cases(dict(base))["problems"])
r = dict(base); r["test_cases_ts"] = ["2026-11-24T05:00:00+08:00", "2026-11-24T05:07:00+08:00", "2026-11-24T05:06:00+08:00"]
chk("TC6b 判据后来才追加（核验时间早于判据时间）⇒ 红 E_CASES_STALE",
    any("E_CASES_STALE" in p for p in ti.check_cases(r)["problems"]), ti.check_cases(r)["problems"])
r = dict(base); r["cases_checked"] = base["cases_checked"][:2]
chk("TC6c 漏验一条 ⇒ 红（覆盖集按 index 判）",
    any("E_CASES_UNVERIFIED" in p for p in ti.check_cases(r)["problems"]), ti.check_cases(r)["problems"])
r = dict(base); r["cases_checked"] = [base["cases_checked"][0], base["cases_checked"][2]]
chk("TC6d-1 跳号（0,2）⇒ 红（洞由未核验索引抓到）",
    any("E_CASES_UNVERIFIED" in p for p in ti.check_cases(r)["problems"]), ti.check_cases(r)["problems"])
# 中途删过用例：核验记录 index 3 在，但 test_cases 只剩 3 条 ⇒ max+1=4 != 3
r = dict(base); r["cases_checked"] = base["cases_checked"] + [
    {"index": 3, "ok": True, "evidence_ref": "commit:x", "at": "2026-11-24T05:06:50+08:00"}]
chk("TC6d-2 核验集比判据集多（中途删过用例）⇒ 红 E_CASES_COVERAGE_GAP",
    any("E_CASES_COVERAGE_GAP" in p for p in ti.check_cases(r)["problems"]), ti.check_cases(r)["problems"])
r = dict(base); r.pop("test_cases_ts")
chk("TC6e 老数据无 test_cases_ts ⇒ 不做陈旧判定（向后兼容，不误红）",
    ti.check_cases(r)["problems"] == [], ti.check_cases(r)["problems"])
print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败", len(fails)))
sys.exit(0 if not fails else 1)
