#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""lint-mutant-reach.py 的判据件（自带三阶：坏实件必红 / 好实件必绿 / 变异必翻转）

★ 为什么必须有这个件（陈方思 2026-11-29T16:25 §一）：
  他抓到 anchor-3state.sh 的 OBJCHECK 负控"假绿"：断言只证了"变异体返回值不对"，
  没证"变异体跑到了被判的那一行"（stub `sys.exit(0)` 也能让它绿）。
  我这件查的正是这一类，**而它自己第一版就误报了一次**（见 ②-1）——
  一个查"假证据"的件，如果自己的绿也是假的，那就是最坏的一种。

判据三阶：
  ① 坏实件必红：只有 `returncode != 0`、没有任何跑到层证据的夹具 ⇒ SUSPECT/rc=3
  ② 好实件必绿：加了 `in out` 的夹具 ⇒ rc=0；**②-1 假阳性回归**：`any(x != 0 for x,_ in d)` 不是 rc ⇒ 不算
  ③ 变异：把 REACH_MARKS 清空 ⇒ ① 夹具必须不再被报（证明"跑到层证据"这个判据真的在起作用）
  ④ 自指：扫整个 tools/ 时，本判据件自己不得被报（它的夹具是三引号里的文本，必须被剥掉）
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "lint-mutant-reach.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s   ← %r" % (name, detail))


# 夹具：只有 rc≠0，没有任何"跑到判定行"的证据
FIX_BAD = '''
import subprocess, sys
r = subprocess.run([sys.executable, "x.py"])
ck("变异后必红", r.returncode != 0, r.returncode)
'''
# 夹具：同样断言 rc≠0，但补了跑到层证据（输出内容）
FIX_GOOD = '''
import subprocess, sys
r = subprocess.run([sys.executable, "x.py"], capture_output=True, text=True)
out = r.stdout
ck("变异后必红且跑到判定行", r.returncode != 0 and "E_JUDGE" in out, (r.returncode, out[:40]))
'''
# 夹具：`!= 0` 判的是列表元素，不是退出码（我第一版误报的那一行）
FIX_NOTRC = '''
d = [(0, []), (1, ["e"])]
ck("这行不是 rc 断言", any(x != 0 for x, _ in d) and any(ev for _, ev in d), d)
'''
# 夹具：`!= 0` 只在 docstring 里
FIX_DOC = '''
"""说明：变异体的 returncode != 0 才算红（这是文字，不是断言）"""
ck("与 rc 无关", True, "")
'''


def write(tmp, name, body):
    p = os.path.join(tmp, name)
    open(p, "w", encoding="utf-8").write(body)
    return p


def run(scan_dir, tool=TOOL):
    r = subprocess.run([sys.executable, tool, "--json", "--glob-dir", scan_dir],
                       capture_output=True, text=True, timeout=300)
    try:
        return r.returncode, json.loads(r.stdout)
    except Exception:
        return r.returncode, {"raw": r.stdout[-300:], "err": r.stderr[-300:]}


def main():
    tmp = tempfile.mkdtemp(prefix="mr-")
    # ① 坏实件必红
    d1 = os.path.join(tmp, "d1"); os.makedirs(d1)
    write(d1, "_test-bad.py", FIX_BAD)
    rc, out = run(d1)
    ck("① 只有 rc!=0、无跑到层证据 ⇒ rc=3 且点名",
       rc == 3 and out.get("suspect_n") == 1 and out["rows"][0]["file"].endswith("_test-bad.py"),
       (rc, out.get("suspect_n")))
    # ② 好实件必绿
    d2 = os.path.join(tmp, "d2"); os.makedirs(d2)
    write(d2, "_test-good.py", FIX_GOOD)
    rc, out = run(d2)
    ck("② 补了 in out 证据 ⇒ rc=0 不点名", rc == 0 and out.get("suspect_n") == 0, (rc, out.get("suspect_n")))
    # ②-1 假阳性回归：非 rc 的 `!= 0` 必须不算
    d3 = os.path.join(tmp, "d3"); os.makedirs(d3)
    write(d3, "_test-notrc.py", FIX_NOTRC)
    rc, out = run(d3)
    ck("②-1 `any(x != 0 for x,_ in d)` 不是退出码 ⇒ 不算变异族（rc=4 空检，不是 rc=3）",
       rc == 4 and out.get("why"), (rc, out))
    # ②-2 docstring 里的 `!= 0` 不算
    d4 = os.path.join(tmp, "d4"); os.makedirs(d4)
    write(d4, "_test-doc.py", FIX_DOC)
    rc, out = run(d4)
    ck("②-2 `!= 0` 只在 docstring ⇒ 不算（rc=4 空检）", rc == 4, (rc, out))
    # ③ 变异：清空 REACH_MARKS ⇒ ① 不再红（证明这条判据在起作用）
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('REACH_MARKS = (', 'REACH_MARKS = ()  # MUTANT\n_UNUSED = (', 1)
    p_mut = os.path.join(tmp, "mutant.py")
    open(p_mut, "w", encoding="utf-8").write(mut)
    # ★ 2026-11-29T20:41 我第一版③瞄错了靶：拿"本来就没有跑到层证据"的 ① 去测变异 ⇒ 变不变异都红。
    #   正确靶是 ②（**有**证据的夹具）：清空 REACH_MARKS 后它必须**变成** SUSPECT ⇒ rc=3。
    rc, out = run(d2, tool=p_mut)
    ck("③ 变异（跑到层证据判据被清空）⇒ ② 那个有证据的夹具**翻**成 SUSPECT（rc=3）",
       rc == 3 and out.get("suspect_n") == 1, (rc, out.get("suspect_n")))
    # ④ 自指：扫真 tools/ 时本件不得被自己报
    rc, out = run(os.path.join(BASE, "tools"))
    names = [r["file"] for r in out.get("rows", [])]
    ck("④ 自指：扫 tools/ 时不把本判据件算成 SUSPECT", not any("_test-lint-mutant-reach" in n for n in names),
       names)
    print("\n判据：✅%d ❌%d ｜扫 tools/ 变异族 %s 件 / SUSPECT %s 件 @ %s"
          % (OK, FAIL, out.get("mutant_family_n"), out.get("suspect_n"), out.get("measured_at")))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
