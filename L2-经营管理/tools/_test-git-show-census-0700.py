#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0700 AC⑥ —— 「git show 当证据」的全库清点必须**分母可验**且**未接入非空就红**。

AC⑥ 原文：「列出仓库内**所有**把 `git show` 输出当证据的判据/工具，给出清单与逐条改造状态。
            只改一处而未给清单 ⇒ 红。★ 探针门必须一次覆盖全库，否则下一处仍是老形态。」

这件判据要防的不是「清点件写错了」，而是下面三种**看起来绿**的情形：
  ① 用 grep 数 ⇒ 把 `systemctl --user show` 也算进来（本仓有 5 处），分母虚高，读的人以为"全库 40 处"；
  ② docstring 里写着 `git show HEAD:` 的说明性文字被当成调用点；
  ③ 报一个「共 N 处」但不说 N 是哪个域 —— VP 说 28，我数 50，两个都对，报的是不同的域。
     （这正是 R-20261222「分母必须带域」那条）
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
PY = sys.executable
TOOL = os.path.join(BASE, "tools", "git-show-census.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:400]))


def run(root=BASE):
    env = dict(os.environ, GIT_SHOW_CENSUS_ROOT=root)
    r = subprocess.run([PY, TOOL, "--json"], capture_output=True, text=True, env=env, timeout=300)
    try:
        d = json.loads(r.stdout[r.stdout.find("{"):])
    except Exception:
        d = {}
    return r.returncode, d, (r.stdout or "") + (r.stderr or "")


def main():
    tmp = tempfile.mkdtemp(prefix="gsc-")

    # ---------- ① 真仓：三域闭合，且工具域必须与 VP 的分母对得上 ----------
    print("\n[① 真仓口径：三域各自闭合，工具域 = VP 的 28 处]")
    rc, c, out = run()
    ck("①-0 扫到了东西（total>0；扫到 0 处时清点件自己必须 rc=4）", c.get("total", 0) > 0, out[:200])
    dom = c.get("domains") or {}
    for d in ("tool", "script", "judge"):
        v = dom.get(d) or {}
        ck("①-%s 域「%s」闭合：已接入 %s + 未接入 %s = 总数 %s"
           % ({"tool": 1, "script": 2, "judge": 3}[d], (v.get("label") or "")[:12],
              v.get("integrated"), v.get("not_integrated"), v.get("total")),
           v.get("closed") is True, v)
    ck("①-4 工具域总数 = 28（VP 口径的分母；变了必须有人解释，不许默默漂移）",
       (dom.get("tool") or {}).get("total") == 28, (dom.get("tool") or {}).get("total"))
    ck("①-5 报数必须带域（denominator_by_domain 三域齐全）",
       all(x in (c.get("denominator_by_domain") or "") for x in ("tool:", "script:", "judge:")),
       c.get("denominator_by_domain"))
    ck("①-6 有未接入 ⇒ rc=1（不是 0）", rc == 1, "rc=%d" % rc)

    # ---------- ② 三形态都能认出（自造夹具） ----------
    print("\n[② 三形态：subprocess 列表 / _git 包装 / shell 行，各认一次]")
    root2 = os.path.join(tmp, "r2")
    os.makedirs(os.path.join(root2, "tools"), exist_ok=True)
    open(os.path.join(root2, "tools", "a_subprocess.py"), "w", encoding="utf-8").write(
        "import subprocess\n"
        "def f(rev, p):\n"
        "    return subprocess.run(['git', '-C', '/r', 'show', '%s:%s' % (rev, p)],\n"
        "                          capture_output=True, text=True)\n")
    open(os.path.join(root2, "tools", "b_wrapper.py"), "w", encoding="utf-8").write(
        "def _git(*a, **k):\n    pass\n"
        "def f(ref, p):\n"
        "    r = _git('show', '%s:%s' % (ref, p))\n"
        "    return r\n")
    open(os.path.join(root2, "tools", "c_ok.py"), "w", encoding="utf-8").write(
        "from git_show_probe import probe\n"
        "import subprocess\n"
        "def f(rev):\n"
        "    print('PROBE=%s' % probe(rev))\n"
        "    return subprocess.run(['git', 'show', rev], capture_output=True)\n")
    os.makedirs(os.path.join(root2, "scripts"), exist_ok=True)
    open(os.path.join(root2, "scripts", "d.sh"), "w", encoding="utf-8").write(
        "#!/bin/sh\n# 说明里提到 git show 但这是注释\nif git show HEAD:foo.txt > /dev/null 2>&1; then echo y; fi\n")
    rc2, c2, out2 = run(root2)
    files = {s["file"] for s in c2.get("sites", [])}
    ck("②-1 subprocess 列表形态被认到", "tools/a_subprocess.py" in files, sorted(files))
    ck("②-2 `_git('show', …)` 包装形态被认到", "tools/b_wrapper.py" in files, sorted(files))
    ck("②-3 shell 里的 `git show` 被认到（去掉注释行）", "scripts/d.sh" in files, sorted(files))
    ck("②-4 已 import 探针的文件被判 integrated=true",
       any(s["file"] == "tools/c_ok.py" and s["integrated"] for s in c2.get("sites", [])),
       [s for s in c2.get("sites", []) if s["file"] == "tools/c_ok.py"])
    ck("②-5 有未接入 ⇒ 这份夹具 rc=1", rc2 == 1, "rc=%d" % rc2)

    # ---------- ③ 负对照：不许把 systemctl show / docstring 数进来 ----------
    print("\n[③ 负对照：`systemctl show` 是 systemd 的 show；docstring 里的字不是调用]")
    root3 = os.path.join(tmp, "r3")
    os.makedirs(os.path.join(root3, "tools"), exist_ok=True)
    open(os.path.join(root3, "tools", "sysonly.py"), "w", encoding="utf-8").write(
        "import subprocess\n"
        "def f(u):\n"
        "    return subprocess.run(['systemctl', '--user', 'show', '-p', 'MainPID', '--value', u],\n"
        "                          capture_output=True, text=True)\n")
    open(os.path.join(root3, "tools", "doconly.py"), "w", encoding="utf-8").write(
        '"""这件东西以前用 `git show HEAD:tools/x.py` 取基线。\n\n'
        '     判据：凡 `git show <ref>:` 的 ref 必须是 sha。\n"""\n'
        "def f():\n    return 1\n")
    rc3, c3, out3 = run(root3)
    ck("③-1 systemctl show 不计入（grep 会数错，AST 不会）", c3.get("total") == 0,
       c3.get("sites"))
    ck("③-2 docstring 里的 `git show` 字样不计入", c3.get("total") == 0, c3.get("sites"))
    ck("③-3 扫到 0 处 ⇒ rc=4（「没事」与「没看」必须分开）", rc3 == 4, "rc=%d" % rc3)

    # ---------- ④ 变异：把 systemctl 排除去掉 ⇒ ③-1 必红 ----------
    print("\n[④ 变异：删掉 systemctl 排除 ⇒ ③-1 翻红（证明排除逻辑真的在起作用）]")
    src = open(TOOL, encoding="utf-8").read()
    # ★ 我第一版变异打的是 `if "systemctl" in lits: return False` —— 那是**死代码**
    #   （has_git 那关早就挡了），变异后 total 仍是 0 ⇒ ④-1 自己红。
    #   红得对：它证明 ③-1 的绿**不是**那行给的。改打真正的机制：has_git 那一关。
    needle = '''    has_git = ("git" in lits) or name in ("_git", "git", "_g", "_run_git")'''
    assert needle in src, "变异锚点不在（判据要修，不是跳过）"
    mp = os.path.join(BASE, "tools", "_mut_gsc_0700.py")
    try:
        open(mp, "w", encoding="utf-8").write(src.replace(needle, "    has_git = True", 1))
        env = dict(os.environ, GIT_SHOW_CENSUS_ROOT=root3)
        r = subprocess.run([PY, mp, "--json"], capture_output=True, text=True, env=env, timeout=300)
        dm = json.loads(r.stdout[r.stdout.find("{"):]) if "{" in r.stdout else {}
        ck("④-1 变异体（has_git 恒真）把 systemctl show 数进来 ⇒ ③-1 的绿不是空的",
           dm.get("total", 0) >= 1, "total=%s" % dm.get("total"))
    finally:
        if os.path.exists(mp):
            os.unlink(mp)

    # ---------- ⑤ 未接入清单必须真的列出来（不许只报个数） ----------
    print("\n[⑤ 报表纪律：未接入必须逐条列出，且条数与计数一致]")
    ck("⑤-1 not_integrated_list 长度 == not_integrated 计数",
       len(c.get("not_integrated_list") or []) == c.get("not_integrated"),
       {"list": len(c.get("not_integrated_list") or []), "n": c.get("not_integrated")})
    ck("⑤-2 清单里每一条都是 file:line 形态（可点、可核）",
       all(":" in x and x.rsplit(":", 1)[-1].isdigit()
           for x in (c.get("not_integrated_list") or [])),
       (c.get("not_integrated_list") or [])[:3])

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL,
                      "subject": "tools/git-show-census.py",
                      "measured": {"tool_domain": (dom.get("tool") or {}).get("total"),
                                   "total": c.get("total"),
                                   "not_integrated": c.get("not_integrated")},
                      "by": {"tool": os.path.basename(__file__)}}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
