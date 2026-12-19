#!/usr/bin/env python3
"""判据件：vp-inbox-digest 的"声明优先"——发件人写标签，读信的人不再猜。

四阶：
 一阶 声明 receipt + 正文含"请总裁裁决" ⇒ info_only（声明优先），why 必须写"声明"
 二阶 无声明 + 正文含"请总裁裁决" ⇒ need_action（负控：不是说声明优先就永不报动作）
 三阶 声明 ask + 正文是回执口气 ⇒ need_action
 四阶 声明与猜测冲突时，输出必须能区分来源（why 里出现"声明"二字）
"""
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sp = importlib.util.spec_from_file_location("vp", os.path.join(ROOT, "tools", "vp-inbox-digest.py"))
m = importlib.util.module_from_spec(sp)
sp.loader.exec_module(m)

OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        NG += 1
        print("  ❌ %s %s" % (name, str(detail)[:160]))


k1, w1 = m.decide("【回执·无需动作】已交付…顺带请总裁裁决一下 X", "session-x")
ck("一阶 声明 receipt ⇒ info_only（哪怕正文出现『请总裁裁决』）", k1 == "info_only", (k1, w1))
ck("一阶 why 标明来源=发件人声明", "声明" in w1, w1)

k2, w2 = m.decide("请总裁裁决 X", "session-x")
ck("二阶 无声明 ⇒ 仍按内容判 need_action（负控）", k2 == "need_action", (k2, w2))
ck("二阶 why 不含『声明』", "声明" not in w2, w2)

k3, _ = m.decide("【请示·需你裁】背景如下…", "session-x")
ck("三阶 声明 ask ⇒ need_action", k3 == "need_action", k3)

k4, _ = m.decide("【告警·可删】探针超时", "dispatch-poll")
ck("四阶 声明 alert ⇒ auto_alert（且与来源一致）", k4 == "auto_alert", k4)

print("\n判据：✅ %d ❌ %d" % (OK, NG))
sys.exit(0 if NG == 0 else 1)
