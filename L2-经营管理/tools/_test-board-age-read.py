#!/usr/bin/env python3
"""判据件：年龄是 f(now)，只在读取那一刻算（陈方弦 2026-11-29T01:28 §9.231）。

一阶 正例：快照新鲜 + 每张卡都有 staged_at ⇒ rc=0，年龄按 staged_at 算
二阶 反例 A：快照超窗 ⇒ rc=2 E_STALE_DERIVED（年龄不可算，不许照算）
二阶 反例 B：某卡两个时间键都缺 ⇒ rc=21 覆盖不足，且该卡进 age_unavailable（**不是 0，也不是最老**）
三阶 变异：把"缺时间字段"当成 age=0（写成 0.0 参与排序）⇒ 反例 B 的断言翻红
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import json
import os
import subprocess
import sys
import tempfile
import datetime as dt

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "board-age-read.py")
OKS, FAILS = [], []


def check(n, c, d=""):
    (OKS if c else FAILS).append(n)
    print(("  ✅ " if c else "  ❌ ") + n + (("  ← %s" % d) if d != "" else ""))


def board(tmp, items, generated=None):
    p = os.path.join(tmp, "b.json")
    g = generated or dt.datetime.now(dt.timezone.utc).astimezone().isoformat(timespec="seconds")
    json.dump({"snapshot_at": g, "generated": g, "president_items": items},
              open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def run(path, *extra):
    env = dict(os.environ, BOARD_FILE=path)
    r = subprocess.run([sys.executable, TOOL, "--json"] + list(extra), capture_output=True, text=True, env=env)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"_raw": r.stdout + r.stderr}


def ago(h):
    return (dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=h)).astimezone().isoformat(timespec="seconds")


def main():
    tmp = tempfile.mkdtemp(prefix="age-")

    print("一阶 新鲜快照 + 全有 staged_at")
    p = board(tmp, [{"id": "A", "staged_at": ago(2)}, {"id": "B", "staged_at": ago(10)}])
    rc, j = run(p)
    check("rc=0", rc == 0, j.get("code"))
    check("两张都算得出年龄，最老=B", j.get("age_computed") == 2 and j["oldest"][0][0] == "B", j.get("oldest"))

    print("\n二阶 A：快照超窗 ⇒ E_STALE_DERIVED")
    p = board(tmp, [{"id": "A", "staged_at": ago(2)}], generated=ago(5))
    rc, j = run(p, "--window-min", "30")
    check("rc=2", rc == 2, j.get("code"))
    check("code=E_STALE_DERIVED", j.get("code") == "E_STALE_DERIVED", j.get("code"))

    print("\n二阶 B：有卡两个时间键都缺 ⇒ 覆盖不足且不能当 0")
    p = board(tmp, [{"id": "OLD", "staged_at": ago(100)}, {"id": "NOTIME"},
                    {"id": "NEW", "ts": ago(1)}])
    rc, j = run(p)
    check("rc=21（覆盖不足）", rc == 21, rc)
    check("NOTIME 进 age_unavailable 且不在 oldest 里",
          j.get("age_unavailable_ids") == ["NOTIME"]
          and all(x[0] != "NOTIME" for x in (j.get("oldest") or [])), j.get("oldest"))

    print("\n三阶 变异：把缺时间的卡当成 age=0 参与排序 ⇒ 二阶 B 断言翻红")
    src = open(TOOL, encoding="utf-8").read()
    mut = os.path.join(ROOT, "tools", "_mut-age-%d.py" % os.getpid())
    with open(mut, "w", encoding="utf-8") as f:
        f.write(src.replace("""        if base is None:
            unavailable.append(it.get("id"))
            continue""",
                            """        if base is None:
            unavailable.append(it.get("id"))
            aged.append((it.get("id"), 0.0))
            continue""", 1))
    try:
        env = dict(os.environ, BOARD_FILE=p)
        r = subprocess.run([sys.executable, mut, "--json"], capture_output=True, text=True, env=env)
        jj = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
        check("变异体把 NOTIME 放进 oldest ⇒ 二阶 B 的断言会失败（证明该断言有效）",
              any(x[0] == "NOTIME" for x in (jj.get("oldest") or [])), jj.get("oldest"))
    finally:
        os.remove(mut)

    print("\n判定：PASS=%d FAIL=%d" % (len(OKS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
