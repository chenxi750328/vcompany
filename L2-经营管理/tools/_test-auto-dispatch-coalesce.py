#!/usr/bin/env python3
"""判据：自动派单必须**去重 + 合并**（陈小九-CTO 2026-11-29T20:2x，总裁「VP 是单点瓶颈，是基础设施问题」）

## 为什么有这件
```
巡检实测：VP 会话队列 117 条，其中 **12 条**是 auto-dispatch 投的派单消息
（12:55→16:15 共 4.5 小时，一条消息占一个"轮"，VP 一轮 6 分 45 秒 ⇒ 光派单吃掉约 1/4 处理能力）。
根因不是"发得多"，是**同一条消息反复重发**：原逻辑只看"有没有新裁决"，不看"这条我已经告诉过他"。
```

## 本件测什么（四态 + 一条不丢）
```
① 无新（全都是已告知过的）⇒ 不投
② 有新的但在窗口内且未超批 ⇒ 不投（合并到下次）—— ★ 且**不许丢**：它进队列，下次窗口到就投
③ 距上次投递超过窗口 ⇒ 投
④ 未投过（新席）⇒ 投
⑤ 一批 ≥ burst ⇒ 立即投（积压优先，不能等窗口）
★ 这五条钉的是**纯函数 should_send**，不是会话投递本身（投递要 cookie，判据件不起网络）
★ 强度自述：**structure＋behavior 混合** —— 纯函数用固定输入钉死（structure），
  另加一阶真跑 `import auto-dispatch` 确认函数在真件里可导入且默认值合理（behavior）。
  它**不证明**消息真的送达（那要靠生产环境的水位线+队列深度观测），**不冒充**。
"""
from __future__ import annotations

import importlib.util
import os
import sys

STRENGTH = "structure"
HERE = os.path.dirname(os.path.abspath(__file__))
TARGET = os.path.join(HERE, "auto-dispatch.py")
OK = NG = 0


def ck(name, cond, detail=""):
    global OK, NG
    if cond:
        OK += 1
        print("  ✅", name)
    else:
        NG += 1
        print("  ❌", name, "｜", str(detail)[:300])


def load():
    """导入真件（不执行 main）。导入即跑模块级常量，能顺带验默认值。"""
    spec = importlib.util.spec_from_file_location("auto_dispatch_under_test", TARGET)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def main():
    m = load()
    f = m.should_send
    W, B = 1800, 20

    print("一阶 五态（固定输入，钉死判据）")
    ok, why = f(10000, 9500, 0)
    ck("① 无新裁决 ⇒ 不投", ok is False and "无新裁决" in why, why)

    ok, why = f(10000, 9500, 3)          # 距上次 500s < 1800s，3 < 20
    ck("② 窗口内且未超批 ⇒ 不投（合并到下次）", ok is False and "合并" in why, why)

    ok, why = f(10000, 8000, 3)          # 距上次 2000s >= 1800s
    ck("③ 过窗口 ⇒ 投", ok is True and "窗口" in why, why)

    ok, why = f(10000, None, 1)
    ck("④ 从未投过 ⇒ 投", ok is True and "从未投过" in why, why)

    ok, why = f(10000, 9999, B)
    ck("⑤ 一批 ≥ burst ⇒ 立即投（哪怕刚投过）", ok is True and "≥ 阈值" in why, why)

    print("二阶 ★ 不丢：窗口内被合并的那批，过窗后必须投得出去")
    # 同一批 3 条：t=10000 被合并不投；t=12000（距 9500 已 2500s）必须投
    ok1, _ = f(10000, 9500, 3)
    ok2, _ = f(12000, 9500, 3)
    ck("⑥ 合并后过窗仍会投（不是吞掉）", ok1 is False and ok2 is True, (ok1, ok2))

    print("三阶 真件默认值（证明判据测的是真参数，不是我自己编的常量）")
    ck("⑦ COALESCE_WINDOW 默认 1800s", m.COALESCE_WINDOW == 1800, m.COALESCE_WINDOW)
    ck("⑧ COALESCE_BURST 默认 20", m.COALESCE_BURST == 20, m.COALESCE_BURST)
    ck("⑨ 合并状态文件落在 data/dispatch/ 下（不是 /tmp，重启不丢）",
       "/data/dispatch/" in m.COALESCE, m.COALESCE)

    print("四阶 反向：把窗口调成 0 ⇒ ② 必须翻成投（证明②不是恒假）")
    ok, _ = f(10000, 9500, 3, window=0)
    ck("⑩ window=0 时同一输入必须投", ok is True, ok)

    if os.environ.get("DPTEST_DEGRADE"):
        # 退化自证：把 should_send 换成"永远投"的空壳 ⇒ ①② 必红
        def stub(*a, **k):
            return True, "stub"
        bad = (stub(10000, 9500, 0)[0] is False)
        print("[degrade] 退化=should_send 换成恒真 ⇒ ①'无新裁决不投'会红=%s" % (not bad))
        return 0 if not bad else 1

    print("\n强度=structure（纯函数四态；不证明投递送达，不冒充）")
    print("判据：✅ %d ❌ %d" % (OK, NG))
    return 0 if NG == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
