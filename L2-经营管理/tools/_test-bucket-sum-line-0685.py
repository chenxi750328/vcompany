#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0685 AC⑨ 判据：分档输出必须带「Σ 分档 = 总数」，零档不许省略，接入分母必须每轮可报。

★ 缺陷形状：分档只印非零档 ⇒ 0 那档不出现 ⇒ 读者以为「没这一类」，
  而真相是「有这一类，数是 0」。两者在输出上同形（省略与忘记写，读者眼里一样）。
★ VP 2026-11-29T01:24 §三：允许分两次交，但**第二次的判据里必须含「未接入的件清单」**，
  否则「逐步接入」= 永远没接完也没人知道。⇒ 本件断言 coverage 行带分母与清单。
"""
import importlib.util
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
G = os.path.join(BASE, "tools", "_judge_guard.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:400],))


def load(path=G):
    spec = importlib.util.spec_from_file_location("jg0685_%d" % OK, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    m = load()
    print("[AC⑨-1 零档必须打印（不许省略）]")
    line = m.bucket_sum_line([("consistent", 3), ("stale", 0)], 10, ["unknown", "absent"])
    ck("①-1 行里出现 unknown=0 与 absent=0", "unknown=0" in line and "absent=0" in line, line)
    ck("①-2 行里出现总和与总数两个数", "= 3" in line and "总数 10" in line, line)
    ck("①-3 不可加时明写「不成立」（3 ≠ 10）", "不成立" in line, line)

    print("\n[AC⑨-2 可加性成立 / 不成立两向都要能说]")
    good = m.bucket_sum_line([("a", 2), ("b", 1)], 3, ["c"])
    ck("②-1 2+1+0 = 3 ⇒ 成立", "成立" in good and "不成立" not in good, good)
    bad = m.bucket_sum_line([("a", 2), ("b", 1)], 4, ["c"])
    ck("②-2 2+1+0 ≠ 4 ⇒ 不成立", "不成立" in bad, bad)

    print("\n[AC⑨-3 判据侧：没有这条行的输出必须能被判红]")
    ok1, ln1 = m.bucket_sum_check(good)
    ck("③-1 有合计行 ⇒ True 且取回该行", ok1 is True and ln1 == good, (ok1, ln1))
    ok2, ln2 = m.bucket_sum_check("分档：a=2 b=1（只印非零档）")
    ck("③-2 只印非零档 ⇒ False（这就是缺陷形状）", ok2 is False and ln2 is None, (ok2, ln2))
    ok3, _ = m.bucket_sum_check("前置说明一行\n分档合计：a=1 = 1，总数 1 ⇒ 成立")
    ck("③-3 合计行不在行首（前面有别的字）也不许误判红", ok3 is True, ok3)
    # ★ 2026-11-29T11:32：带 label 的行（bucket_sum_line(..., label=...)）原来**认不出** ——
    #   正则要求「成立」在行尾，而 label 追加在其后。旧判据只测了不带 label 的路径 ⇒ 绿在没有输入。
    lab = m.bucket_sum_line([("a", 2), ("b", 1)], 3, [], "某件.某档")
    ok4, ln4 = m.bucket_sum_check(lab)
    ck("③-4 带 label 的合计行也必须认得出（生成侧与判定侧对同一格式一种理解）",
       ok4 is True and ln4 == lab, (ok4, lab))
    ok5, _ = m.bucket_sum_check("分档合计：a=1 = 1，总数 1 ⇒ 不成立｜某件")
    ck("③-5 带 label 的「不成立」也要认（否则不成立的行会静默漏过）", ok5 is True, ok5)

    print("\n[AC⑨-4 接入分母：几件接入了 / 共几件 + 未接入清单]")
    cov, todo = m.bucket_sum_coverage({"A": True, "B": False, "C": False})
    ck("④-1 行含 1/3 与两个未接入件名", "1/3" in cov and "B" in cov and "C" in cov, cov)
    ck("④-2 清单与行内容一致（不是两处各算一次）", todo == ["B", "C"], todo)
    cov2, todo2 = m.bucket_sum_coverage({"A": True})
    ck("④-3 全部接入时明写「未接入：无」（别让空清单消失）", "未接入：无" in cov2 and todo2 == [], cov2)

    print("\n[变异必翻转：两条方向相反的变异]")
    src = open(G, encoding="utf-8").read()
    # 变异 A：零档不打印（回到缺陷形状）
    mutA = src.replace('pairs = [(str(n), int(c)) for n, c in buckets] + [(str(n), 0) for n in zero_buckets]',
                       'pairs = [(str(n), int(c)) for n, c in buckets]', 1)
    ck("⑤-0 变异 A 改到了零档拼接", mutA != src, "")
    pA = os.path.join(BASE, "tools", "_mutant-bs-%d.py" % os.getpid())
    open(pA, "w", encoding="utf-8").write(mutA)
    try:
        mA = load(pA)
        lineA = mA.bucket_sum_line([("consistent", 3), ("stale", 0)], 10, ["unknown", "absent"])
        ck("⑤-1 变异 A ⇒ ①-1 在变异体上必红（unknown=0 消失）",
           "unknown=0" not in lineA, lineA)
    finally:
        os.unlink(pA)
    # 变异 B：结论恒「成立」（只印数不作判）
    mutB = src.replace('ok = (ssum == int(total))', 'ok = True', 1)
    ck("⑤-2 变异 B 改到了可加性判定", mutB != src, "")
    pB = os.path.join(BASE, "tools", "_mutant-bs2-%d.py" % os.getpid())
    open(pB, "w", encoding="utf-8").write(mutB)
    try:
        mB = load(pB)
        lineB = mB.bucket_sum_line([("a", 2)], 9, ["c"])
        ck("⑤-3 变异 B ⇒ ②-2 在变异体上必红（2≠9 却说成立）", "不成立" not in lineB, lineB)
    finally:
        os.unlink(pB)

    print("\n[AC⑨-5 ★ VP 12:37 §四 硬 AC：3/3 必须与『疑似未登记』同屏，且两者性质不同]")
    #   3/3 ≠ 全覆盖：分母是**人工登记**的 3 件，另有 N 件疑似在印分档却没登记（不进分母）。
    #   只报 3/3 会被读成"全都接上了" ⇒ 计数必须写进**同一条行**；
    #   但"疑似未登记 >0"**不判红**（它不是欠账，是尺子可能缺一格），与"未接入非空 ⇒ 报红"分开。
    _audit = os.path.join(BASE, "tools", "bucket-sum-audit.py")
    _r = subprocess.run([sys.executable, _audit], capture_output=True, text=True, timeout=300)
    _out = _r.stdout or ""
    _j = {}
    for _ln in _out.splitlines():
        if _ln.startswith("{"):
            try:
                _j = json.loads(_ln)
            except Exception:
                _j = {}
    _line = _j.get("integration_line") or ""
    ck("⑤-0 行里同时出现「N/M 件」与「疑似未登记」两件事（同一行，不是同屏不同行）",
       bool(_line) and "件" in _line and "疑似未登记" in _line, _line[:120])
    ck("⑤-1 疑似未登记的数与 json 里的 suspects_not_counted 一致（不许两处各算一次）",
       ("疑似未登记 %d 个" % (_j.get("suspects_not_counted") or 0)) in _line,
       (_line[:80], _j.get("suspects_not_counted")))
    ck("⑤-2 明写「不计入分母 ⇒ N/M 不代表全覆盖」（否则读者把 3/3 读成全都接上了）",
       "不计入分母" in _line and "不代表全覆盖" in _line, _line[:120])
    ck("⑤-3 性质分开：疑似未登记 >0 **不判红**（rc 仍由未接入/登记失效决定）",
       not (_j.get("suspects_not_counted", 0) > 0 and _r.returncode != 0)
       or bool(_j.get("not_integrated")) or bool(_j.get("stale_manifest")),
       (_j.get("suspects_not_counted"), _r.returncode))
    _src_a = open(_audit, encoding="utf-8").read()
    _mutline = _src_a.replace(
        '    line += "｜★疑似未登记 %d 个（不计入分母 ⇒ 3/3 不代表全覆盖）" % len(suspects)', "", 1)
    ck("⑤-4 变异锚点存在（把同屏拼进去那行删掉）", _mutline != _src_a, "锚点未命中")
    if _mutline != _src_a:
        _mp = os.path.join(BASE, "tools", "_mut_bsa_line.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_mutline)
            _rm = subprocess.run([sys.executable, _mp], capture_output=True, text=True, timeout=300)
            _lm = ""
            for _ln in (_rm.stdout or "").splitlines():
                if _ln.startswith("{"):
                    try:
                        _lm = (json.loads(_ln).get("integration_line") or "")
                    except Exception:
                        _lm = ""
            ck("⑤-5 变异后行里不再有『疑似未登记』⇒ ⑤-0 的绿由那行拼接产生（不是恒真）",
               "疑似未登记" not in _lm, _lm[:80])
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)
    ck("⑤-6 ★ 产物带本次运行的不可复用标识 run_id（pid@时刻）—— VP 12:37 §六 采纳为判据",
       bool(_j.get("run_id")) and "@" in (_j.get("run_id") or ""), _j.get("run_id"))
    _r2 = subprocess.run([sys.executable, _audit], capture_output=True, text=True, timeout=300)
    _j2 = {}
    for _ln in (_r2.stdout or "").splitlines():
        if _ln.startswith("{"):
            try:
                _j2 = json.loads(_ln)
            except Exception:
                _j2 = {}
    ck("⑤-7 两次运行的 run_id 不同（若相同 ⇒ 读的是上次留下的产物，判据会绿在没有输入上）",
       _j.get("run_id") != _j2.get("run_id"), (_j.get("run_id"), _j2.get("run_id")))

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print('{"measured_at": "%s", "subject": "tools/_judge_guard.py@bucket_sum", '
          '"measured_domain": %d, "target_domain": 25, "pass": %d, "fail": %d, "rc": %d}'
          % (__import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
             OK + FAIL, OK, FAIL, 0 if FAIL == 0 else 1))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
