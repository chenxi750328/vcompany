#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""覆盖率被抑制成 null 时**必须带原因**（VP 2026-11-30T13:0x 裁定）的自证。

为什么需要：只说"值被抑制"仍然是让人猜为什么；而"为什么"决定处置 ——
  conservation_unmet ⇒ 先修分类，任何覆盖率都别读
  no_objects         ⇒ 空集，必须输出「无对象」，**不许输出「通过」**
  unreadable         ⇒ 世界没给，不是判据断了
一阶：null 必带原因且原因在枚举内。二阶：三个原因分别真能产生（夹具跑到 CLI 上）。"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def load():
    sp = importlib.util.spec_from_file_location("orc", os.path.join(ROOT, "tools/or-registration-check.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def main():
    m = load()
    fails = []
    cases = [
        ("守恒成立且有对象", (18, 0, True, False), 1.0, None),
        ("守恒不成立", (18, 3, False, False), None, "conservation_unmet"),
        ("分母为 0", (0, 0, True, False), None, "no_objects"),
        ("读不到", (0, 0, False, True), None, "unreadable"),
    ]
    for label, args, want_cov, want_why in cases:
        cov, why = m.coverage_of(*args)
        ok = (cov == want_cov) and (why == want_why)
        print("[%s] %-16s ⇒ coverage=%r reason=%r %s" % ("PASS" if ok else "FAIL", label, cov, why, "" if ok else "✗ 期望 %r/%r" % (want_cov, want_why)))
        if not ok:
            fails.append(label)
        if cov is None and not why:
            fails.append("%s: null 却没给原因（这正是本判据要拦的）" % label)
        if why is not None and why not in m.SUPPRESSED_REASONS:
            fails.append("%s: 原因 %r 不在枚举内" % (label, why))

    # 二阶：真的跑到 CLI 上 —— 空 ors 的夹具必须输出 no_objects，且**不许**出现"通过"
    td = tempfile.mkdtemp()
    p = os.path.join(td, "ors-empty.json")
    open(p, "w", encoding="utf-8").write(json.dumps({"ors": []}, ensure_ascii=False))
    q = subprocess.run([sys.executable, os.path.join(ROOT, "tools/or-registration-check.py"),
                        "--file", p, "--json"], capture_output=True, text=True)
    try:
        d = json.loads(q.stdout)
    except Exception:
        d = {}
    print("[CLI 空集] coverage=%r reason=%r｜rc=%d" % (d.get("coverage"), d.get("coverage_suppressed_reason"), q.returncode))
    if d.get("coverage") is not None:
        fails.append("空集时 coverage 必须是 null")
    if d.get("coverage_suppressed_reason") != "no_objects":
        fails.append("空集时必须给 no_objects，实际 %r" % d.get("coverage_suppressed_reason"))
    if q.returncode != 4:
        fails.append("空集 rc 必须是 4（无对象），实际 %d —— rc=0 会被读成「查过了没问题」" % q.returncode)
    for f in fails:
        print("  ✗ %s" % f)
    print("三格：域=覆盖率 null 必带原因｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
