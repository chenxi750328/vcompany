#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自证：心跳「节拍间隔」的三态语义（第 52 笔：阈值与信道不匹配 ⇒ 一直报红而心跳没漏跑）。

背景（实测，不是推断）
--------------------
心跳事件走 ag-chat **defer**：目标会话忙 ⇒ 进 digest 队列，由 digest-flush **每 30 分钟**合并投递。
⇒ 结构上最坏是「跳过一轮(30min) + 批处理(30min) ≈ 60min」。而旧阈值 45min（=30×1.5）
隐含假设「事件直达」⇒ 实测 13 条留痕：中位 34min、p90 66min、>45min 占 42% ⇒ 一直在报"断了"，
可心跳其实每次都跑了，只是晚到。**这种假红会让人不再看这一行。**

修法与判据
----------
三态必须分开（缺一即不可判）：
  ① gap > max-gap(75) ⇒ "节拍断了"（真断）
  ② 45 < gap ≤ 75      ⇒ "节拍偏慢" + **点名瓶颈**（defer 批处理），不许说成"断了"
  ③ gap ≤ 45           ⇒ 不报警
且阈值必须**由信道推出**并写进 help（75 = 30 节拍 + 30 批处理 + 余量），不是拍脑袋。

四阶：③ / ② / ① / 阈值文案
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import datetime

ROOT = "/home/cx/dptest"
TOOL = os.path.join(ROOT, "tools/run-monitor-line.py")
OK = FAIL = 0


def chk(name, ok, detail=""):
    global OK, FAIL
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail else ""))
    if ok:
        OK += 1
    else:
        FAIL += 1


d = tempfile.mkdtemp(prefix="step0gap-")
today = datetime.date.today()
now = datetime.datetime.now()


def seed(gap_min):
    """在夹具目录里写一行留痕，时间 = now - gap_min。"""
    for f in pathlib.Path(d).glob("*.md"):
        f.unlink()
    t = now - datetime.timedelta(minutes=gap_min)
    p = pathlib.Path(d) / ("%s.md" % today.isoformat())
    p.write_text("# STEP0 run 层监控留痕 · %s\n\n" % today.isoformat()
                 + "- %s｜runs=1（全表 completed 0）今日=0｜live=0 僵尸=0｜节拍间隔=0min｜✅ 无僵尸\n"
                 % t.strftime("%Y-%m-%dT%H:%M"), encoding="utf-8")


def run():
    env = dict(os.environ)
    env["STEP0_MONITOR_DIR"] = d
    r = subprocess.run([sys.executable, TOOL], capture_output=True, text=True, env=env, timeout=180)
    return r.stdout + r.stderr


try:
    seed(20)
    t_low = run()
    chk("阶1 间隔 20min（≤45）⇒ 不报节拍问题",
        "节拍断了" not in t_low and "节拍偏慢" not in t_low, "ok")

    seed(55)
    t_mid = run()
    chk("阶2 间隔 55min（45<gap≤75）⇒ 报**偏慢**且点名 digest 批处理（不许说成『断了』）",
        ("节拍偏慢" in t_mid) and ("批处理" in t_mid or "digest" in t_mid) and ("节拍断了" not in t_mid),
        [l for l in t_mid.splitlines() if "节拍" in l][:1])

    seed(120)
    t_hi = run()
    chk("阶3 间隔 120min（>75）⇒ 必须报『节拍断了』（真断不许被降级成『偏慢』）",
        "节拍断了" in t_hi, [l for l in t_hi.splitlines() if "节拍" in l][:1])

    help_txt = subprocess.run([sys.executable, TOOL, "--help"], capture_output=True, text=True).stdout
    chk("阶4 阈值必须**由信道推出**并写进 help（75 = 30 节拍 + 30 批处理 + 余量）",
        "75" in help_txt and "digest" in help_txt, [l.strip() for l in help_txt.splitlines() if "75" in l][:1])
finally:
    shutil.rmtree(d, ignore_errors=True)

print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
