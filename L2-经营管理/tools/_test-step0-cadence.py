#!/usr/bin/env python3
"""S0-5b 反例自证：节拍停了必须报红；跑得勤必须不红；关掉判据必须回到不红。

判据三条（每条都能单独红）：
  A. 真实留痕文件（刚写过）⇒ rc=0，且输出含"节拍间隔="
  B. 旧的留痕文件（3h 前）⇒ rc=1，输出含"节拍断了"
  C. 没有任何留痕 ⇒ rc=1，输出含"无节拍记录"
  D. 对照组：同一旧文件 + --no-cadence ⇒ rc=0（证明 B 的红来自节拍判据，不是别的）
退出码：全绿 0；有断言失败 1
"""
import datetime
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

BASE = pathlib.Path("/home/cx/dptest")
TOOL = BASE / "tools/run-monitor-line.py"
fails = []


def chk(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + detail))
    if not cond:
        fails.append(name)


FIXTURE = pathlib.Path(tempfile.mkdtemp(prefix="step0-cad-"))
(FIXTURE / "runs.jsonl").write_text("", encoding="utf-8")   # 空台账：节拍判据不该依赖生产 run 状态


def run(monitor_dir, *extra):
    # 2026-11-24 17:18：原来只隔离 STEP0_MONITOR_DIR，runs 仍读生产 data/dispatch/runs.jsonl
    # ⇒ 生产里只要有一条窗口内的 cannot_start，A/B2/D 就假红。判据必须可独立复算。
    env = dict(os.environ, STEP0_MONITOR_DIR=str(monitor_dir), DISPATCH_RUNS=str(FIXTURE / "runs.jsonl"))
    r = subprocess.run([sys.executable, str(TOOL), *extra], capture_output=True, text=True, env=env)
    return r.returncode, r.stdout + r.stderr


now = datetime.datetime.now().astimezone()
today = now.strftime("%Y-%m-%d")

# A：真实留痕（本轮刚写）
rc, out = run(BASE / "reports/evidence/step0-run-monitor", "--max-gap", "45")
chk("A 新留痕 ⇒ rc=0", rc == 0, "rc=%d out=%s" % (rc, out[-160:]))
chk("A 输出带节拍间隔", "节拍间隔=" in out, out[-120:])

# B：旧留痕（3 小时前）⇒ 必须红
d = pathlib.Path(tempfile.mkdtemp(prefix="s0stale-"))
old = (now - datetime.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M")
(d / ("%s.md" % today)).write_text("# 留痕\n\n- %s｜runs=1｜live=0 僵尸=0\n" % old, encoding="utf-8")
rc, out = run(d, "--max-gap", "45")
chk("B 旧留痕（180min）⇒ rc=1", rc == 1, "rc=%d" % rc)
chk("B 输出点名节拍断了", "节拍断了" in out, out[-160:])

# B2：同一旧文件，把上限抬到 600min ⇒ 不红（证明阈值真的在起作用）
rc, out = run(d, "--max-gap", "600")
chk("B2 上限抬到 600min ⇒ rc=0", rc == 0, "rc=%d" % rc)

# C：无留痕 ⇒ 必须红
e = pathlib.Path(tempfile.mkdtemp(prefix="s0empty-"))
rc, out = run(e)
chk("C 无留痕 ⇒ rc=1", rc == 1, "rc=%d" % rc)
chk("C 输出说无节拍记录", "无节拍记录" in out, out[-160:])

# D：对照组（关掉判据，同一旧文件不红）
rc, out = run(d, "--no-cadence")
chk("D --no-cadence ⇒ rc=0（红确由节拍判据产生）", rc == 0, "rc=%d" % rc)

shutil.rmtree(d, ignore_errors=True)
shutil.rmtree(e, ignore_errors=True)
print("\n%s（失败 %d 条）" % ("全绿" if not fails else "有失败", len(fails)))
sys.exit(1 if fails else 0)
