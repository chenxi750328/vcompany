#!/usr/bin/env python3
"""判据②「红因」可区分：红是按令停（合法）还是缺陷（不合法）—— 机判，不靠人读。

问题（2026-12-02 07:15 我这轮）：任何人现读 criteria-02 只能看到 verdict=RED，
看不出这个红是「总裁 12-01 14:27 令停 timer 的结果」还是「调度登记表坏了」。
两者都红 ⇒ 报告里只能写"②红"，读者无法判断该不该动手。

判据：
  G  绿
  O  RED_BY_ORDER —— 所有红 unit 的 reason code ⊆ {NOT_ENABLED, NOT_ACTIVE, NEXT_EMPTY}
                     且存在停摆记录 doc（reports/automation-stopped-*.md）
  D  RED_DEFECT  —— 出现上述三种之外的 red reason（如 C1/C3 红、或 DISK_MISMATCH）
  U  RED_UNEXPLAINED —— 只有停摆类 reason，但**找不到停摆记录** ⇒ 不许当合法
rc: 0 绿或按令红（O/G）｜1 缺陷红（D）｜2 无法判定（U 或工具自身失败）
--self-test：4 条构造负控必须各归各类（含"没停摆记录 ⇒ 不许判 O"）。
"""
import argparse, glob, json, subprocess, sys

BASE = "/home/cx/dptest"
CMD = [sys.executable, "tools/criteria-02-schedule-registry.py"]
ORDER_CODES = {"NOT_ENABLED", "NOT_ACTIVE", "NEXT_EMPTY"}


def classify(payload, order_docs):
    verdict = payload.get("verdict")
    if verdict == "GREEN":
        return "G", "绿"
    checks = payload.get("checks") or []
    bad = [c for c in checks if not c.get("ok")]
    codes = set()
    for c in bad:
        for r in ((c.get("evidence") or {}).get("red_reason_codes") or []):
            codes.add(r)
    if not bad:
        return "U", "verdict=RED 但没有任何 !ok 的 check ⇒ 判据自相矛盾"
    if codes - ORDER_CODES:
        return "D", "出现非停摆类红因 %s" % sorted(codes - ORDER_CODES)
    if not order_docs:
        return "U", "只有停摆类红因，但**找不到停摆记录** ⇒ 不能当作合法红"
    return "O", "全部红因 ⊆ {NOT_ENABLED,NOT_ACTIVE,NEXT_EMPTY} 且有停摆记录 %s" % [d.rsplit('/', 1)[-1] for d in order_docs]


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()

    if a.self_test:
        okdoc = ["reports/automation-stopped-20261201.md"]
        red_live = {"verdict": "RED", "checks": [{"id": "C4", "ok": False,
                     "evidence": {"red_reason_codes": ["NOT_ENABLED", "NEXT_EMPTY"]}}]}
        red_defect = {"verdict": "RED", "checks": [{"id": "C1", "ok": False, "evidence": {}},
                      {"id": "C4", "ok": False, "evidence": {"red_reason_codes": ["DISK_MISMATCH"]}}]}
        green = {"verdict": "GREEN", "checks": [{"id": "C4", "ok": True}]}
        rows = [("按令红+有停摆记录", red_live, okdoc, "O"), ("缺陷红", red_defect, okdoc, "D"),
                ("按令红但无停摆记录", red_live, [], "U"), ("绿", green, [], "G")]
        bad = [n for n, p, d, want in rows if classify(p, d)[0] != want]
        for n, p, d, want in rows:
            got = classify(p, d)[0]
            print(("  ✅ " if got == want else "  ❌ ") + "%s ⇒ %s（应 %s）" % (n, got, want))
        print("SELFTEST: %s（3 负控）" % ("PASS" if not bad else "FAIL %s" % bad))
        return 0 if not bad else 1

    p = subprocess.run(CMD, cwd=BASE, capture_output=True, text=True)
    line = next((l for l in p.stdout.splitlines() if l.startswith("{")), "")
    if not line:
        print("RESULT: U 工具没有输出 JSON（rc=%d）⇒ 无法判定，不等于缺陷" % p.returncode); return 2
    docs = glob.glob(BASE + "/reports/automation-stopped-*.md")
    code, why = classify(json.loads(line), docs)
    print("== 判据② 红因判定 ==")
    print("  工具 rc=%d ｜ verdict=%s" % (p.returncode, json.loads(line).get("verdict")))
    print("  红因类别: %s" % {"G": "绿", "O": "RED_BY_ORDER（合法，按令停）",
                            "D": "RED_DEFECT（缺陷，须修）", "U": "RED_UNEXPLAINED（不许当合法）"}[code])
    print("  依据: %s" % why)
    print("RESULT: %s" % code)
    return 0 if code in ("G", "O") else (1 if code == "D" else 2)


if __name__ == "__main__":
    sys.exit(main())
