#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0700 判据：证据探针门（git show 空输出 ≠ 内容没变）。

★ 它守的缺陷（VP 2026-11-29T00:18 派单）：
  `git show 22bea355`（对象缺失）输出为空；`git show 6e052e58` 有内容 ——
  而调用方**无法从"输出为空"本身区分「对象丢了」与「内容没变」**。
  今晚我自己就踩过：`git log --diff-filter=R` 撞到读不到的旧对象（rc=128）⇒ 我写 `return []`
  ⇒ 静默变成"0 组重命名"，看起来像"这仓没有重命名"。
"""
import json
import os
import re
import subprocess
import sys

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "git-show-probe.py")
OK = FAIL = 0
ALIVE = "6e052e58"
MISSING = "22bea355"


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


def sh(args, tool=TOOL):
    r = subprocess.run([sys.executable, tool] + args, capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def git_show_raw(obj):
    r = subprocess.run(["git", "-C", BASE, "show", obj], capture_output=True, text=True)
    return r.returncode, r.stdout, r.stderr


def main():
    print("[AC① 期望红：改前基线的缺陷必须真的复现]")
    rc_raw, out_raw, err_raw = git_show_raw(MISSING)
    ck("①-1 `git show 22bea355`（缺失对象）拿不到内容", out_raw.strip() == "", repr(out_raw[:80]))
    ck("①-2 且输出里**没有任何 PROBE 行** ⇒ 调用方无从区分『对象丢了』与『内容没变』",
       "PROBE" not in out_raw, repr(out_raw[:80]))
    rc_ok, out_ok, _ = git_show_raw(ALIVE)
    ck("①-3 对照：`git show 6e052e58`（在库对象）有内容 ⇒ 空与非空是唯一可见差异，而它与原因无关",
       rc_ok == 0 and out_ok.strip() != "", (rc_ok, len(out_ok)))

    print("\n[AC② 期望绿：探针行必现，缺失 ⇒ 判『无法举证』]")
    rc_m, out_m, _ = sh(["--rev", MISSING])
    ck("②-1 rc=**3**（结论级：无法举证，不是 0）", rc_m == 3, rc_m)
    ck("②-2 输出含 `PROBE=missing`", "PROBE=missing" in out_m, out_m[:120])
    ck("②-3 明写『无法举证』且与『通过/无差异』分开",
       "无法举证" in out_m and "不是" in out_m, out_m[:200])

    print("\n[AC③ 期望绿：正样本 alive，且两者可区分]")
    rc_a, out_a, _ = sh(["--rev", ALIVE, "--no-content"])
    ck("③-1 rc=0 且 `PROBE=alive`", rc_a == 0 and "PROBE=alive" in out_a, (rc_a, out_a[:80]))
    ck("③-2 缺失与存在两种输出**逐字可区分**（不是靠调用方猜）",
       ("PROBE=missing" in out_m) and ("PROBE=alive" in out_a) and out_m != out_a, "")

    print("\n[AC④ 负控 · 探针不得自己恒活：把存在性判断短路 ⇒ 本判据必须红]")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('    return "alive" if r.returncode == 0 else "missing"',
                      '    return "alive"', 1)
    ck("④-0 变异确实改到了存在性判断", mut != src, "")
    mp = "/tmp/_mut-probe.py"
    open(mp, "w", encoding="utf-8").write(mut)
    rc_mut, out_mut, err_mut = sh(["--rev", MISSING], tool=mp)
    ck("④-1 变异体对缺失对象也喊 alive（缺陷回归真的发生）",
       "PROBE=alive" in out_mut, out_mut[:120])
    ck("④-2 于是 AC② 的两条断言在变异体上必红（rc≠3 且无 missing 行）",
       rc_mut != 3 and "PROBE=missing" not in out_mut, (rc_mut, out_mut[:80]))
    ck("④-3 变异体无 Traceback（崩溃也是一种结果，也要被断言）",
       "Traceback" not in err_mut, err_mut[:300])

    print("\n[AC⑤ 负控 · 缺 PROBE 行必须拒：没有探针行就等于没有证据]")
    no_probe = "/tmp/_noprobe.out"
    open(no_probe, "w", encoding="utf-8").write("some content\n")
    rc_np, out_np, _ = sh(["--check-output", no_probe])
    ck("⑤-1 无 PROBE 行 ⇒ rc=**5** 且 `E_NO_PROBE`", rc_np == 5 and "E_NO_PROBE" in out_np, (rc_np, out_np[:120]))
    with_probe = "/tmp/_withprobe.out"
    open(with_probe, "w", encoding="utf-8").write("PROBE=missing\nwhatever\n")
    rc_wp, out_wp, _ = sh(["--check-output", with_probe])
    ck("⑤-2 有 PROBE 行 ⇒ rc=0（证明 5 不是恒真）", rc_wp == 0 and '"ok": true' in out_wp, (rc_wp, out_wp[:120]))

    print("\n[AC⑥ 期望绿：全库清点（只改一处而未给清单 ⇒ 红）]")
    rc_c, out_c, _ = sh(["--census", "--json"])
    try:
        cen = json.loads(out_c)
    except Exception:
        cen = {}
    ck("⑥-1 清点件能跑出数（checked > 0）", rc_c == 0 and (cen.get("checked") or 0) > 0, rc_c)
    ck("⑥-2 每条都带 `文件:行` 且带三态之一（wrapped/unwrapped）",
       all(i.get("file") and i.get("line") and i.get("status") in ("wrapped", "unwrapped")
           for i in (cen.get("items") or [])), (cen.get("items") or [])[:1])
    ck("⑥-3 未包探针数**如实单列**（不许把『还没改』并进 0）",
       isinstance(cen.get("unwrapped"), int) and cen["unwrapped"] == \
       len([i for i in (cen.get("items") or []) if i.get("status") == "unwrapped"]),
       (cen.get("unwrapped"), cen.get("checked")))

    print("\n[AC⑦ 期望绿：三例常驻断言（6e052e58 alive / ee22ca15 alive / 22bea355 missing）]")
    got = {}
    for o in ("6e052e58", "ee22ca15", "22bea355"):
        rc_i, out_i, _ = sh(["--rev", o, "--no-content"])
        got[o] = "missing" if "PROBE=missing" in out_i else ("alive" if "PROBE=alive" in out_i else "?")
    ck("⑦-1 三例分别得 alive/alive/missing",
       got == {"6e052e58": "alive", "ee22ca15": "alive", "22bea355": "missing"}, got)

    print("\n[AC⑧ 三阶自证：末行 pass/fail；把 PROBE 行去掉 ⇒ 至少 1 条红]")
    mut2 = src.replace('        print("PROBE=%s" % p)', '        pass', 1)
    ck("⑧-0 变异（去掉 PROBE 行）确实改到了输出", mut2 != src, "")
    mp2 = "/tmp/_mut-probe-noprobe.py"
    open(mp2, "w", encoding="utf-8").write(mut2)
    rc_m2, out_m2, err_m2 = sh(["--rev", MISSING], tool=mp2)
    ck("⑧-1 变异体不再输出 PROBE=missing ⇒ AC②-2 该红（本判据的断言不是恒真）",
       "PROBE=missing" not in out_m2, out_m2[:120])
    ck("⑧-2 变异体无 Traceback", "Traceback" not in err_m2, err_m2[:300])

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/git-show-probe.py", "measured_domain": OK + FAIL,
                      "target_domain": 18, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
