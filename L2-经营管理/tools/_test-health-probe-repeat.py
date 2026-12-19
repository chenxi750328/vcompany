#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：健康探针的「重复消息」指纹（陈小九-VP 940，2026-11-28 18:2x）。

缺陷：指纹取 `x.split("\\n")[0][:60]`，而 ag-chat 投递的消息第一行是**自动抬头**：
      【发件人：陈正飞（dev）…｜ag=chenzhengfei｜ch…（被截断在同一前缀）
⇒ 同一发件人的 N 条不同消息，第一行全同 ⇒ 被数成「同一条消息重复 N 次」。
   VP 实测：f610f467 里不同正文 36 条被报「重复 6 次」；90069e51/4ba92647/cb095707 各 4 条 ——
   **每一只活跃通信的会话都在「重复」，只有最忙的越过阈值 5。**

判据（VP 940 原话）：指纹必须取「抬头之后的内容」。
反例形状与 885 反向：885 是一个物多个名，940 是多个物共用一个名。

判据：✅N ❌M
"""
import os; os.environ.setdefault("AG_CHAT_DELIVERY", "direct")
import importlib.util
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %r" % (name, detail))


def load_probe():
    spec = importlib.util.spec_from_file_location("hp", os.path.join(BASE, "tools", "health-probe.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


HDR = "【发件人：陈正飞（dev）（chenzhengfei·开发席）｜ag=chenzhengfei｜chat=chat-20261128-164304-c688a4｜回执请用 tools/ag-chat.py（本行由 ag-chat 自动加，勿当正文）】"


def agmsg(body, chat="chat-20261128-164304-c688a4"):
    h = HDR.replace("chat-20261128-164304-c688a4", chat)
    return h + "\n\n" + body


def main():
    print("健康探针「重复消息」指纹判据")
    m = load_probe()
    fp = m.msg_fingerprint

    print("\n[① 特征：同抬头、不同正文 ⇒ 必须是不同指纹（系统的错就在这里）]")
    a = agmsg("【汇报】0675 rest 改枚举，177 张")
    b = agmsg("【汇报】0572 方向 B 落地，commits[] 1/1376")
    c = agmsg("【汇报】0680 三处缺陷已修")
    fps = [fp(a), fp(b), fp(c)]
    ck("①-1 三条不同正文的指纹互不相同", len(set(f for f in fps if f)) == 3, fps)
    ck("①-2 指纹里不含自动抬头（【发件人：）", all("【发件人：" not in f for f in fps), fps)
    ck("①-3 指纹取自抬头之后的正文", fps[0].startswith("【汇报】0675"), fps[0])

    print("\n[② 真重复仍必须被抓到（别把洞修成瞎）]")
    same = agmsg("同一段正文")
    ck("②-1 同一段正文两次 ⇒ 同一指纹（真重复不许被放过）", fp(same) == fp(same + "\n"), (fp(same), fp(same)))
    nohdr1, nohdr2 = "系统重启了", "系统重启了"
    ck("②-2 无抬头的重复正文 ⇒ 同一指纹", fp(nohdr1) == fp(nohdr2), (fp(nohdr1), fp(nohdr2)))

    print("\n[③ 空内容不许造指纹（否则空串会自己聚成一堆「重复」）]")
    ck("③-1 只有抬头 ⇒ 空指纹", fp(HDR) == "", fp(HDR))
    ck("③-2 只有空白 ⇒ 空指纹", fp("   \n\t\n") == "", repr(fp("   \n\t\n")))

    print("\n[④ 反例自证：把指纹改回「第一行前 60 字」 ⇒ ①-1 必须红]")
    def bad_fp(x):
        return x.split("\n")[0][:60]
    bad = [bad_fp(a), bad_fp(b), bad_fp(c)]
    ck("④-1 旧实现下三条不同正文的指纹**全同**（这就是 VP 看到的「重复 6 次」）",
       len(set(bad)) == 1, bad)
    ck("④-2 所以 ①-1 判的是行为，不是「图个绿」", len(set(fps)) != len(set(bad)), (fps, bad))

    print("\n[⑤ 源码接线：scan_session 必须真的调用它（函数写对了但没接上等于没改）]")
    src = open(os.path.join(BASE, "tools", "health-probe.py"), encoding="utf-8").read()
    ck("⑤-1 scan_session 里用 msg_fingerprint(x) 取指纹", "head = msg_fingerprint(x)" in src, "")
    ck("⑤-2 旧写法 `x.split(\"\\n\")[0][:60]` 已不在 scan_session 里",
       'head = x.split("\\n")[0][:60]' not in src, "")

    print("\n健康探针重复指纹判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
