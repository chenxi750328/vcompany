#!/usr/bin/env python3
"""判据件：批量遍历恒等式（陈方瑟 2026-11-29T01:56 R-batch ①②③④）。

一阶：scanned+failed+skipped == total ⇒ rc=0（全绿）
二阶 A：有 skip ⇒ rc=20（**跳过不得为绿**）
二阶 B：恒等式不成立（有人从分母里消失）⇒ rc=23（比"有跳过"更坏：分母不可信）
二阶 C：total 必须来自独立来源（wc_l 数原始行，不经解析）
二阶 D：census 端到端 —— 人为塞一行坏 JSON ⇒ skipped>0 ⇒ rc≠0（不允许静默 continue）
三阶：变异 —— 让 rc() 忽略 skipped ⇒ 二阶 A 翻绿（证明这条有牙）
"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from batch_identity import BatchCounter, wc_l
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← " + repr(d)) if d != "" else ""))


def main():
    print("一阶：三数齐全且恒等式成立 ⇒ rc=0")
    c = BatchCounter(2, "t"); c.scanned = 2
    ck("rc=0 且 holds=True", c.rc() == 0 and c.identity()["holds"] is True, c.payload())

    print("\n二阶 A：有跳过 ⇒ rc=20")
    c = BatchCounter(2, "t"); c.scanned = 1; c.skip("E_JSON", 2)
    ck("rc=20（跳过不得为绿）", c.rc() == 20, c.rc())

    print("\n二阶 B：恒等式不成立 ⇒ rc=23")
    c = BatchCounter(3, "t"); c.scanned = 1; c.fail("E_X", 2)
    ck("rc=23 且 holds=False", c.rc() == 23 and c.identity()["holds"] is False, c.payload()["identity"])

    print("\n二阶 C：total 来自独立来源（wc_l 数原始行，不经解析）")
    d = tempfile.mkdtemp(); p = os.path.join(d, "x.jsonl")
    open(p, "w").write('{"id":"a"}\n\n{bad}\n')
    ck("wc_l=3（含空行与坏行）", wc_l(p) == 3, wc_l(p))

    print("\n二阶 D：census 端到端 —— 塞一行坏 JSON ⇒ rc≠0，不允许静默 continue")
    led = os.path.join(d, "reg.jsonl")
    open(led, "w").write('{"id":"A","change_history":[]}\n{broken json}\n')
    env = dict(os.environ, TASK_REGISTRY=led)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "history-absence-census.py"), "--json"],
                       capture_output=True, text=True, env=env)
    j = json.loads(r.stdout or "{}")
    ck("rc≠0 且 batch.skipped_n=1", r.returncode != 0 and j.get("batch", {}).get("skipped_n") == 1,
       (r.returncode, j.get("batch", {}).get("skipped_n")))

    print("\n三阶 变异：rc() 忽略 skipped ⇒ 二阶 A 翻绿")
    src = open(os.path.join(ROOT, "tools", "batch_identity.py"), encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-bi-%d.py" % os.getpid())
    open(mut, "w", encoding="utf-8").write(src.replace(
        "        if self.failed or self.skipped:", "        if self.failed:", 1))
    try:
        import importlib.util as u
        sp = u.spec_from_file_location("bi_mut", mut); m = u.module_from_spec(sp); sp.loader.exec_module(m)
        c = m.BatchCounter(2, "t"); c.scanned = 1; c.skip("E_JSON", 2)
        ck("变异体 rc=0 ⇒ 二阶 A 会失败", c.rc() == 0, c.rc())
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
