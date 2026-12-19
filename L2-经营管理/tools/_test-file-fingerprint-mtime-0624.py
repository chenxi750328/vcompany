#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0624④ —— 指纹必须能区分两种**同形**的「不一样」：
「内容旧了（已停）」与「有人正在改（还在动）」。

陈正齐 chat-20261129-115437 §四 的现场：
```
他 11:50 看到 worktree≠HEAD，11:52 复跑仍不等，11:54 再查已经相等
⇒ 中间 2 分钟里另一个会话把改动提交了
⇒ 「会过期」的单位不是天，是**分钟**；连 in_sync 这个状态本身也是瞬时的
```
★ 本判据要防的假绿：
  · 只加了 `worktree_mtime` 却没人断言它**真的能分辨两态** ⇒ 加了等于没加（同形的绿）；
  · `activity` 恒等于某个值（比如恒 settled）⇒ ① 必须翻红。

判据：
  ① 改完立刻读 ⇒ in_sync=false 且 activity=fresh
  ② 把 mtime 推到 1 小时前（内容不变）⇒ in_sync 仍 false，但 activity=settled
     ⇒ **同一个 in_sync，两种处置**，这就是要区分的两态
  ③ 提交后 ⇒ in_sync=true，activity 仍**只由 mtime 定**（不因"刚提交"变成别值）
  ⑥ ★ 第四格 in_sync=true + fresh 必须存在：`git commit` 不改 mtime ⇒「改完立刻提交」就是这一格
     （陈正齐 2026-11-29 12:16 实测；我 15:41 独立复算 tools/*.py 867 件：true/recent 6 件、false/recent 1 件）
     ⇒ 文档必须按**四格**写，且「=/fresh 与 ≠/fresh 在 activity 上同形，只能靠 in_sync 分」
  ④ age_secs 与真实 mtime 差一致（±10s）
  ⑤ 变异：activity 判定恒 settled ⇒ ① 必红
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

BASE = "/home/cx/dptest"
PY = sys.executable
MOD = os.path.join(BASE, "tools", "file-fingerprint.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:400]))


def run(root, *paths, script=MOD):
    env = dict(os.environ, FINGERPRINT_ROOT=root)
    r = subprocess.run([PY, script, "--json"] + list(paths), capture_output=True, text=True,
                       env=env, timeout=300)
    try:
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:
        d = {}
    one = (d.get("files") or [{}])[0]
    return r.returncode, one, (r.stdout or "") + (r.stderr or "")


def mkrepo(tmp):
    root = os.path.join(tmp, "repo")
    os.makedirs(root)
    g = lambda *a: subprocess.run(["git", "-C", root] + list(a), capture_output=True, text=True)
    g("init", "-q")
    g("config", "user.email", "t@t"); g("config", "user.name", "t")
    p = os.path.join(root, "a.py")
    open(p, "w", encoding="utf-8").write("x = 1\n")
    g("add", "a.py"); g("commit", "-qm", "init")
    return root, p, g


def main():
    tmp = tempfile.mkdtemp(prefix="ffp-")

    print("\n[① 刚改完：in_sync=false 且 activity=fresh（有人在动）]")
    root, p, g = mkrepo(tmp)
    open(p, "w", encoding="utf-8").write("x = 2\n")          # 未提交的改动，mtime=现在
    rc, one, out = run(root, "a.py")
    ck("①-1 未提交改动 ⇒ in_sync=false", one.get("in_sync") is False, one)
    ck("①-2 activity=fresh（≤60s 说明正在被改，别拿这个值去核）",
       one.get("activity") == "fresh", one.get("activity"))
    ck("①-3 worktree_mtime 存在且是 ISO 时刻", bool(one.get("worktree_mtime")), one)

    print("\n[② 内容一样、mtime 推到 1 小时前 ⇒ 同一个 in_sync，activity 必须变 settled]")
    old = time.time() - 3600
    os.utime(p, (old, old))
    rc, one2, out2 = run(root, "a.py")
    ck("②-1 in_sync 仍是 false（内容确实还没提交）", one2.get("in_sync") is False, one2)
    ck("②-2 activity 从 fresh 变 settled ⇒ **两态被区分开了**（这就是本单要的）",
       one2.get("activity") == "settled", {"fresh": one.get("activity"),
                                           "settled": one2.get("activity")})
    ck("②-3 age_secs ≈ 3600（±10s，且与 mtime 对得上）",
       one2.get("age_secs") is not None and abs(one2["age_secs"] - 3600) <= 10,
       one2.get("age_secs"))

    print("\n[③ 提交后 ⇒ in_sync=true，且 activity 不许伪装成 fresh]")
    g("add", "a.py"); g("commit", "-qm", "change")
    rc, one3, out3 = run(root, "a.py")
    ck("③-1 提交后 in_sync=true", one3.get("in_sync") is True, one3)
    # ★★ 陈正齐 chat-…121552 §三（2026-11-29 12:16）实测纠正了这一条的口径：
    #   我原来写「提交后 activity 仍是 settled，不因『刚提交』而 fresh」——**只在我的夹具里成立**
    #   （②里先把 mtime 推到 1 小时前）。真实最常见场景是「改完就提交」，而 `git commit` 不改 mtime
    #   ⇒ 那时是 in_sync=true + **fresh**。原断言名把夹具产物说成了代码保证，属于**判据自己过度声称**。
    ck("③-2 提交后 activity 仍只由 mtime 决定（本夹具里 mtime 被推到 1h 前 ⇒ settled；"
       "代码并未『因为它刚提交』改成别的值）",
       one3.get("activity") == "settled", one3.get("activity"))

    print("\n[⑥ ★ 第四格：in_sync=true + fresh（陈正齐实测存在、且是最常见态）]")
    # 「编辑完立刻提交」：git commit 不改 mtime ⇒ sha 相等但 mtime 是新的
    now = time.time()
    os.utime(p, (now, now))
    rc, one6, _ = run(root, "a.py")
    ck("⑥-1 提交后又 touch（内容不变）⇒ in_sync 仍 true 而 activity=fresh（**第四格**）",
       one6.get("in_sync") is True and one6.get("activity") == "fresh",
       {"in_sync": one6.get("in_sync"), "activity": one6.get("activity")})
    ck("⑥-2 区分力在 in_sync 上：⑥-1(=,fresh) 与 ①(≠,fresh) 的 activity 同形，只有 in_sync 不同",
       (one6.get("activity") == one.get("activity")) and (one6.get("in_sync") != one.get("in_sync")),
       {"six": (one6.get("in_sync"), one6.get("activity")), "one": (one.get("in_sync"), one.get("activity"))})
    # ★ 这里原本写了 ⑥-3「把 mtime 推回去会退化」并直接 ck(…, True) —— **恒真的断言比没有更坏**
    #   （它给出一个绿，谁都看不出来它什么也没验）。退化的那一侧已由 ③-2 真验，删掉这条。
    print("      ⇒ 四格：≠fresh「正在改」/ ≠settled「改完忘了提交」/ =fresh「刚改完就提交」/ =settled「稳定」")

    print("\n[④ 三种 activity 都在（fresh/recent/settled 是可判的三档，不是形容词）]")
    recent = time.time() - 300
    open(p, "w", encoding="utf-8").write("x = 3\n")
    os.utime(p, (recent, recent))
    rc, one4, _ = run(root, "a.py")
    ck("④-1 300s 前改过 ⇒ activity=recent", one4.get("activity") == "recent", one4.get("activity"))
    ck("④-2 三档互不相同（fresh/recent/settled 各出现过）",
       {one.get("activity"), one2.get("activity"), one4.get("activity")} == {"fresh", "recent", "settled"},
       {one.get("activity"), one2.get("activity"), one4.get("activity")})

    print("\n[⑤ 变异：activity 恒 settled ⇒ ①-2 必红（证明这一列不是摆设）]")
    src = open(MOD, encoding="utf-8").read()
    needle = '''        out["activity"] = "fresh" if _age <= 60 else ("recent" if _age <= 600 else "settled")'''
    assert needle in src, "变异锚点不在（判据要修，不是跳过）"
    mp = os.path.join(BASE, "tools", "_mut_ffp_activity.py")
    try:
        open(mp, "w", encoding="utf-8").write(src.replace(needle, '        out["activity"] = "settled"', 1))
        open(p, "w", encoding="utf-8").write("x = 4\n")     # 弄成刚改
        rc, onem, _ = run(root, "a.py", script=mp)
        ck("⑤-1 变异体把它叫 settled ⇒ ①-2 的绿由那行产生",
           onem.get("activity") != "fresh", onem.get("activity"))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/file-fingerprint.py@activity",
                      "by": {"tool": os.path.basename(__file__)}}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
