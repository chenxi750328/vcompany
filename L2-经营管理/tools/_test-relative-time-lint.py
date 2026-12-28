#!/usr/bin/env python3
"""判据件：相对时间词禁用（陈方弦 2026-11-29T01:33）。三阶：正例 / 引用不算 / 变异放行即翻红。"""
import json, os, subprocess, sys, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "relative-time-lint.py")
OK, NG = [], []


def ck(n, c, d=""):
    (OK if c else NG).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← %s" % d) if d != "" else ""))


def run(path, *extra, tool=TOOL):
    r = subprocess.run([sys.executable, tool, "--json"] + list(extra) + [path], capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"_raw": (r.stdout + r.stderr)[-200:]}


def mk(txt):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "x.md")
    open(p, "w", encoding="utf-8").write(txt)
    return p


def main():
    print("一阶 干净文本")
    p = mk("2026-11-28 那张表 38 行。\n2026-11-29T01:33:17+08:00 复跑。\n")
    rc, j = run(p)
    ck("rc=0 无命中", rc == 0 and j.get("hits") == 0, j.get("hits"))

    print("\n二阶 反例：写了相对时间词")
    p = mk("今日 38 行；最近涨得快。\n")
    rc, j = run(p)
    ck("rc=20 且命中 ≥2 个词", rc == 20 and j.get("hits", 0) >= 2, j.get("hits"))

    print("\n二阶 反例：引号内引用他人原话不算本件在用")
    p = mk("他说的原话是：「今日 38 行」。\n")
    rc, j = run(p)
    ck("引用不计（allow-quoted）", rc == 0 and j.get("hits") == 0, j.get("hits"))
    rc, j = run(p, "--no-allow-quoted")
    ck("关掉 allow-quoted 则计（证明该例外真的在起作用）", rc == 20, j.get("hits"))

    print("\n三阶 变异：把词表清空 ⇒ 反例翻绿")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-rt-%d.py" % os.getpid())
    open(mut, "w", encoding="utf-8").write(src.replace('WORDS = ["今日", "今天", "昨天", "昨日", "最近", "本周", "上周", "本月", "目前"]',
                                                       'WORDS = ["绝不出现的词"]', 1))
    try:
        p2 = mk("今日 38 行。\n")
        rc, _ = run(p2, tool=mut)
        ck("变异体 rc=0 ⇒ 反例断言会失败（证明词表是它保住的那一处）", rc == 0, rc)
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OK), len(NG)))
    return 0 if not NG else 1


if __name__ == "__main__":
    sys.exit(main())
