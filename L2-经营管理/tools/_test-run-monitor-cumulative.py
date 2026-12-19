#!/usr/bin/env python3
"""自证：心跳的「送达」两格必须是**当前量**，累计量要单独标注时间跨度（第 67 笔）。

病：原实现把 `data/dispatch/queue.jsonl` 里 STEP0 的**全部历史行**按 ack 累加，
    于是 `deferred_busy 231` 被当成「现在有 231 件在等」报了一整天（我还在给总裁的口头汇报里这么说了）。
    实测证伪：队列 pending 一直是 0–2 件；而该数 231→231→231 只增不减 ⇒ 它是**自 11-25 起的累计行数**。

阶1 现网复算：窗口内(35min) 计数 ≪ 累计计数（判据要能分开两个量）
阶2 累计数化成字符串必须带「历史累计」字样（不许裸数冒充当前）
阶3 一阶负控：把窗口设成"全部历史"⇒ 窗口内计数 == 累计计数（证明阶1 的差不是我编的）
阶4 append 幂等：同一分钟重复跑不产生第二行（否则 节拍间隔=0min 会被读成心跳跑飞）
"""
import datetime
import json
import os
import subprocess
import sys

ROOT = "/home/cx/dptest"
OK = FAIL = 0


def chk(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ " + name + (("  " + str(detail)) if detail != "" else ""))
    else:
        FAIL += 1
        print("  ❌ " + name + (("  " + str(detail)) if detail != "" else ""))


def counts(win_sec):
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).timestamp()
    cur = {"deferred_busy": 0, "acked_running": 0}
    tot = {"deferred_busy": 0, "acked_running": 0}
    for ln in open(os.path.join(ROOT, "data/dispatch/queue.jsonl"), encoding="utf-8"):
        if "STEP0-HEARTBEAT" not in ln:
            continue
        r = json.loads(ln)
        if r.get("task_id") != "STEP0-HEARTBEAT":
            continue
        a = str(r.get("ack") or "")
        if a not in tot:
            continue
        tot[a] += 1
        try:
            t = datetime.datetime.fromisoformat(str(r.get("ts") or "")).timestamp()
        except (ValueError, TypeError):
            continue
        if now - t <= win_sec:
            cur[a] += 1
    return cur, tot


cur, tot = counts(35 * 60)
chk("阶1 现网：35min 窗口内计数 ≪ 历史累计（两个量必须能分开）",
    sum(cur.values()) < sum(tot.values()), "窗口=%s 累计=%s" % (cur, tot))
out = subprocess.run([sys.executable, os.path.join(ROOT, "tools/run-monitor-line.py")],
                     capture_output=True, text=True, timeout=300).stdout
chk("阶2 输出里累计数必须带「历史累计」字样（不许裸数冒充当前）", "历史累计" in out,
    [x for x in out.split("｜") if "历史累计" in x][:1])
cur_all, tot_all = counts(10 ** 9)
chk("阶3 负控：窗口放宽到全部历史 ⇒ 窗口计数 == 累计计数（阶1 的差确实来自窗口，不是我编的）",
    cur_all == tot_all, "全窗口=%s 累计=%s" % (cur_all, tot_all))
# 阶4 append 幂等（只读验证：同一分钟最多一行）
today = datetime.date.today().isoformat()
f = os.path.join(ROOT, "reports/evidence/step0-run-monitor/%s.md" % today)
mins = [ln[2:18] for ln in open(f, encoding="utf-8") if ln.startswith("- ")]
chk("阶4 留痕按分钟唯一（同分钟重跑不许产生第二行，否则 0min 假节拍）",
    len(mins) == len(set(mins)), "行数=%d 唯一分钟=%d" % (len(mins), len(set(mins))))

print("\n自证：%d/%d 通过" % (OK, OK + FAIL))
sys.exit(0 if FAIL == 0 else 1)
