#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：发信前自检「信里给的入口必须存在」。

三阶：
  ① 坏消息（--task 不存在 / 假文件名）必被点名，rc=3
  ② 好消息（--card / 真判据件）必须全绿 rc=0 —— **判据自己不许恒红**
  ③ 变异：把「参数不存在」那条分支关掉 ⇒ ①-1 必红（证明红是这条规则判的）
"""
import importlib.util
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "check-quoted-cmds.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✅ %s" % name)
    else:
        FAIL += 1; print("  ❌ %s  %s" % (name, str(detail)[:300]))


def load(path, name="cq"):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    sys.modules[name] = m
    spec.loader.exec_module(m)
    return m


def main():
    cq = load(TOOL)
    print("[① VP 实跑失利的那两条，必须被逐条点名]")
    bad = "python3 tools/lint-evidence-anchor.py --task TSK-DEL-0680\npython3 tools/_test-credential-anchor-0680.py\n"
    rows = cq.check(bad)
    ck("①-1 抽出两条命令（不是『整段字』当一条）", len(rows) == 2, len(rows))
    p1 = rows[0][1]
    ck("①-2 --task 被点名（参数不存在，且指出该件参数见 usage）",
       any("--task" in x and "参数不存在" in x for x in p1), p1)
    p2 = rows[1][1]
    ck("①-3 假文件名被点名（文件不存在）", any("文件不存在" in x for x in p2), p2)

    print("\n[② 正确的两条必须全绿（判据自己不许恒红）]")
    good = "python3 tools/lint-evidence-anchor.py --card TSK-DEL-0680\npython3 tools/_test-lint-evidence-anchor-0680.py\n"
    rows2 = cq.check(good)
    ck("②-1 两条都判可跑", all(not p for _c, p in rows2), rows2)
    ck("②-2 不误报真参数 --card", not any("--card" in x for _c, p in rows2 for x in p), rows2)

    print("\n[③ 变异：关掉参数检查 ⇒ ①-2 必红]")
    src = open(TOOL, encoding="utf-8").read()
    mut = src.replace('                    if f not in usage:\n', '                    if False:  # MUTANT\n', 1)
    ck("③-1 变异打在参数比对那一行", mut != src)
    td = tempfile.mkdtemp(prefix="mutcq-")
    mp = os.path.join(td, "cq.py"); open(mp, "w", encoding="utf-8").write(mut)
    cqm = load(mp, "cqm")
    ck("③-2 变异体能真跑（不是 import 崩了冒充红）", hasattr(cqm, "check"))
    ck("③-3 变异后 --task 不再被点名 ⇒ 证明 ①-2 的红来自参数比对",
       not any("参数不存在" in x for x in cqm.check(bad)[0][1]), cqm.check(bad)[0][1])

    print("\n[④ 端到端 rc（退出码也是判据，不只是打印）]")
    import subprocess
    f = os.path.join(td, "bad.txt"); open(f, "w").write(bad)
    r = subprocess.run([sys.executable, TOOL, "--file", f], capture_output=True, text=True)
    ck("④-1 坏消息 rc=3", r.returncode == 3, r.returncode)
    ck("④-2 输出含 E_QUOTED_CMD_UNRUNNABLE（人读与机器读同一件事）",
       "E_QUOTED_CMD_UNRUNNABLE" in r.stdout, r.stdout[-160:])
    f2 = os.path.join(td, "good.txt"); open(f2, "w").write(good)
    r2 = subprocess.run([sys.executable, TOOL, "--file", f2], capture_output=True, text=True)
    ck("④-3 好消息 rc=0", r2.returncode == 0, r2.returncode)

    print("\n[⑤ 占位符：跳过但点名（不许静默）]")
    ph = "模板：python3 tools/xxx.py --flag\n"
    rows5 = cq.check(ph)
    ck("⑤-1 占位符被识别（不计入可跑，也不算不可跑）",
       len(rows5) == 1 and rows5[0][1] == ["PLACEHOLDER"], rows5)
    f3 = os.path.join(td, "ph.txt"); open(f3, "w").write(ph)
    r3 = subprocess.run([sys.executable, TOOL, "--file", f3], capture_output=True, text=True)
    ck("⑤-2 占位符不让 rc 变红（它跑不起来是设计）", r3.returncode == 0, (r3.returncode, r3.stdout[-120:]))
    ck("⑤-3 但必须在输出里点名『占位符』与条数（跳过必须点名）",
       "占位符" in r3.stdout and "1" in r3.stdout, r3.stdout[-160:])

    print("\n判据：PASS=%d FAIL=%d" % (OK, FAIL))
    import shutil; shutil.rmtree(td, ignore_errors=True)
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
