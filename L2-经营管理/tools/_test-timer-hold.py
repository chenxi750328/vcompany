#!/usr/bin/env python3
"""「按令停 / 故障停」可区分性的三阶自证（夹具明账，不碰生产）。

P1 登记后：--query rc=0 且给出 by/reason；dispatch-poll --open 必须**仍 rc=1**（红是判据，不许因登记而变绿）
N1 未登记：--query rc=1；--open 输出必须写「视为故障」（不许默认为按令停）
B1 缺 by 或 reason：--hold 必须 rc=2 拒绝（谁停的/为什么，缺一格就不许停）
"""
import json, os, subprocess, sys, tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TH = os.path.join(BASE, "tools", "timer-hold.py")
OK = FAIL = 0


def ck(n, c, d=""):
    global OK, FAIL
    print(("  ✅ " if c else "  ❌ ") + n + " " + str(d))
    OK, FAIL = OK + (1 if c else 0), FAIL + (0 if c else 1)


def run(args, holds):
    env = dict(os.environ, TIMER_HOLDS=holds)
    p = subprocess.run([sys.executable, TH] + args, capture_output=True, text=True, env=env)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


def main():
    d = tempfile.mkdtemp(prefix="th-")
    holds = os.path.join(d, "timer-holds.json")
    print("[P1] 登记 → 可区分")
    rc, out = run(["--hold", "x.timer", "--by", "夹具席", "--reason", "夹具理由"], holds)
    ck("P1-a --hold rc=0", rc == 0, out.strip()[:60])
    rc, out = run(["--query", "x.timer", "--json"], holds)
    j = json.loads(out.strip().splitlines()[-1]) if out.strip() else {}
    ck("P1-b --query 报按令停且带 by/reason", rc == 0 and j.get("hold", {}).get("by") == "夹具席",
       "%s/%s" % (rc, (j.get("hold") or {}).get("by")))

    print("[N1] 未登记 → 必须当故障")
    rc, out = run(["--query", "y.timer"], holds)
    ck("N1-a --query rc=1", rc == 1, out.strip()[:60])
    r = subprocess.run([sys.executable, os.path.join(BASE, "tools", "dispatch-poll.py"), "--open"],
                       capture_output=True, text=True, env=dict(os.environ, TIMER_HOLDS=holds))
    txt = (r.stdout or "") + (r.stderr or "")
    ck("N1-b --open 仍 rc=1（登记不许把判据改绿）", r.returncode == 1, "rc=%d" % r.returncode)
    ck("N1-c 未登记时明说「视为故障」", "视为故障" in txt, txt.strip().splitlines()[-1][:60] if txt.strip() else "")

    print("[B1] 缺格拒收")
    rc, out = run(["--hold", "z.timer", "--by", "夹具席"], holds)
    ck("B1-a 缺 --reason ⇒ rc=2", rc == 2, "rc=%d" % rc)
    rc, out = run(["--hold", "z.timer", "--reason", "理由"], holds)
    ck("B1-b 缺 --by ⇒ rc=2", rc == 2, "rc=%d" % rc)

    print("\n结果：%d 通过 / %d 失败" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
