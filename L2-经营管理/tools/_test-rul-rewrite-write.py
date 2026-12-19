#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-rul-rewrite-write.py —— rul-rewrite-write.py 判据自带三阶自证（R-20261211）

① 坏实现被拦：不合格条目 → rc=64 + 目标文件指纹不变
② 好实现放行：合格条目 → rc=0 + 条目确实落盘
③ 修复后再验：写后 check_rewrite_file 中本条合格；再投坏条目仍 rc=64（gate 还活着）
另：④ --strict-file 对含存量坏条目的文件拒绝；⑤ dry-run 不写盘（指纹不变）
全部用 /tmp 副本，**不碰真实 reports/president-rulings-rewrite.json**。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "rul-rewrite-write.py")

GOOD = {"T-CTRL-GOOD": {
    "title": "带 gate 写入工具三阶自证合格样例卡",
    "background": "本条用于验证写入工具放行路径。",
    "impact": "不裁则改写层写入无 gate，不合格内容可上台。",
    "recommendation": "建议选 A。",
    "options": [
        {"label": "A 认可", "detail": "由开发席执行，选完后果是写入受统一判据约束", "recommended": True},
        {"label": "B 反对", "detail": "由VP席拍板，选完后果是维持现状"},
    ],
}}
BAD = {"T-CTRL-BAD": {
    "title": "坏条目样例（缺三件套）",
    "background": "x",
    "impact": "x",
    "recommendation": "建议 A",
    "options": [{"label": "A", "detail": "短"}, {"label": "B", "detail": "更短"}],
}}


def fp(path):
    h = os.stat(path)
    return (h.st_size, h.st_mtime_ns)


def run(entries, target, extra=()):
    epath = tempfile.mktemp(suffix=".json")
    with open(epath, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False)
    r = subprocess.run([sys.executable, TOOL, "--target", target, "--entries", epath] + list(extra),
                       capture_output=True, text=True)
    os.unlink(epath)
    return r


def main() -> int:
    d = tempfile.mkdtemp(prefix="rrw-test-")
    target = os.path.join(d, "rewrite.json")
    base = {"schema": "president-ruling-rewrite/v1", "updated_at": "2026-12-03T00:00:00+0800",
            "note": "test", "items": {"T-PRE-BAD": {
                "title": "存量坏条目（用于 strict 模式验证）", "background": "x", "impact": "x",
                "recommendation": "建议 A", "options": [{"label": "A", "detail": "此选项无进一步说明"}]}}}
    with open(target, "w", encoding="utf-8") as f:
        json.dump(base, f, ensure_ascii=False)
    fails = []

    def assert_(cond, name):
        print(("PASS " if cond else "FAIL ") + name)
        if not cond:
            fails.append(name)

    # ① 坏实现被拦
    f0 = fp(target)
    r1 = run(BAD, target)
    f1 = fp(target)
    assert_(r1.returncode == 64, "① 坏条目 rc=64")
    assert_(f0 == f1, "① 坏条目拒写后目标指纹不变")
    assert_("缺执行人" in r1.stdout or "缺「选完" in r1.stdout, "① 输出含具体判据问题")

    # ② 好实现放行
    r2 = run(GOOD, target)
    d2 = json.load(open(target, encoding="utf-8"))
    assert_(r2.returncode == 0, "② 合格条目 rc=0")
    assert_("T-CTRL-GOOD" in d2["items"], "② 条目已落盘")
    assert_(os.path.exists(os.path.dirname(target)) and
            any(p.startswith("rewrite.json.bak-") for p in os.listdir(d)), "② 写前备份已生成")

    # ③ 修复后再验
    import importlib.util
    _s = importlib.util.spec_from_file_location("rul_item_gate", os.path.join(ROOT, "tools", "rul_item_gate.py"))
    g = importlib.util.module_from_spec(_s)
    _s.loader.exec_module(g)
    post = g.check_rewrite_file(target)
    assert_("T-CTRL-GOOD" not in post["problems"], "③ 写后审计中本条合格")
    r3 = run(BAD, target)
    assert_(r3.returncode == 64, "③ 再投坏条目仍 rc=64（gate 活着）")

    # ④ strict-file：含存量坏条目 → 拒绝
    r4 = run(GOOD, target, extra=["--strict-file"])
    d4 = json.load(open(target, encoding="utf-8"))
    assert_(r4.returncode == 64, "④ strict 模式对存量坏条目拒写")
    assert_("T-PRE-BAD" in r4.stdout, "④ 输出点名存量坏条目")
    # ④b 整文件全绿后 strict 放行
    d4["items"].pop("T-PRE-BAD")
    with open(target, "w", encoding="utf-8") as f:
        json.dump(d4, f, ensure_ascii=False)
    r4b = run({"T-CTRL-OK2": GOOD["T-CTRL-GOOD"]}, target, extra=["--strict-file"])
    assert_(r4b.returncode == 0, "④b 整文件全绿后 strict 放行")

    # ⑤ dry-run 不写盘
    f5a = fp(target)
    r5 = run({"T-CTRL-DRY": GOOD["T-CTRL-GOOD"]}, target, extra=["--dry-run"])
    f5b = fp(target)
    assert_(r5.returncode == 0, "⑤ dry-run rc=0")
    assert_(f5a == f5b, "⑤ dry-run 后目标指纹不变")
    d5 = json.load(open(target, encoding="utf-8"))
    assert_("T-CTRL-DRY" not in d5["items"], "⑤ dry-run 未落盘")

    shutil.rmtree(d, ignore_errors=True)
    print("---")
    if fails:
        print("FAIL %d 条：%s" % (len(fails), fails))
        return 1
    print("ALL PASS（①②③三阶自证 + ④strict 双态 + ⑤dry-run 无副作用）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
