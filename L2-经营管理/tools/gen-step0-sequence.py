#!/usr/bin/env python3
"""gen-step0-sequence.py — 生成 STEP0 AG 接口契约的时序图（PNG）

背景：2026-11-27 总裁批注 seq 84「缺少接口协议使用时序图」。
用 matplotlib 画 UML 风格时序图：生命线 + 带序号消息箭头 + 底部口径注。

运行：python3 tools/gen-step0-sequence.py
输出：reports/evidence/step0-plugin/diagrams/seq-{main,ask,cancel,sweep,side}.png
"""
import os
import textwrap

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyArrowPatch, Rectangle

OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "reports", "evidence", "step0-plugin", "diagrams")
plt.rcParams["font.sans-serif"] = ["Noto Sans CJK SC", "WenQuanYi Zen Hei", "DejaVu Sans"]
plt.rcParams["axes.unicode_minus"] = False

STEP = 1.0          # 每条消息占的数据单位
SELF_GAP = 0.55     # 自消息后额外留白（避免文字压下一行箭头）
UNIT_IN = 0.32      # 1 数据单位 ≈ 0.32 英寸


def draw(name, title, actors, msgs, notes=""):
    n = len(actors)
    rows, y = [], -STEP
    for f, t, _l, _s in msgs:
        rows.append(y)
        y -= STEP + (SELF_GAP if f == t else 0.0)
    note_lines = textwrap.wrap(notes, 62) if notes else []
    bottom = rows[-1] - 1.15 - 0.62 * len(note_lines)
    top = 2.15
    figw = 2.2 + 1.55 * (n - 1)
    figh = (top - bottom) * UNIT_IN
    fig, ax = plt.subplots(figsize=(figw, figh))
    ax.set_xlim(-0.75, n - 0.25)
    ax.set_ylim(bottom, top)
    ax.axis("off")
    ax.set_title(title, fontsize=12.5, fontweight="bold", pad=10)

    xs = list(range(n))
    for x, a in zip(xs, actors):
        ax.add_patch(Rectangle((x - 0.47, 0.72), 0.94, 0.98, facecolor="#eaf1fb",
                               edgecolor="#36609e", lw=1.2, zorder=3))
        ax.text(x, 1.21, a, ha="center", va="center", fontsize=8.6, zorder=4, linespacing=1.25)
        ax.plot([x, x], [0.72, bottom + 0.25], ls=(0, (4, 3)), color="#a9b6cc", lw=0.9, zorder=1)

    for i, ((f, t, label, style), y) in enumerate(zip(msgs, rows), 1):
        lab = f"{i}. {label}"
        if f == t:
            ax.add_patch(FancyArrowPatch((xs[f] + 0.04, y), (xs[f] + 0.04, y - 0.42),
                                         connectionstyle="arc3,rad=-1.9", arrowstyle="-|>",
                                         mutation_scale=11, color="#1f4e79", lw=1.3, zorder=5))
            ax.text(xs[f] + 0.16, y - 0.22, lab, fontsize=8.4, ha="left", va="center", zorder=6,
                    bbox=dict(boxstyle="round,pad=0.18", fc="white", ec="none", alpha=0.9))
            continue
        ax.add_patch(FancyArrowPatch((xs[f], y), (xs[t], y), arrowstyle="-|>", mutation_scale=11,
                                     color="#1f4e79", lw=1.3, zorder=5, shrinkA=3, shrinkB=3,
                                     linestyle="--" if style == "dashed" else "-"))
        ax.text((xs[f] + xs[t]) / 2, y + 0.11, lab, fontsize=8.4, ha="center", va="bottom",
                zorder=6, bbox=dict(boxstyle="round,pad=0.16", fc="white", ec="none", alpha=0.92))

    y = rows[-1] - 1.05
    for line in note_lines:
        ax.text(-0.6, y, line, fontsize=8.2, ha="left", va="center", color="#7a3b00", zorder=6)
        y -= 0.62

    os.makedirs(OUT, exist_ok=True)
    p = os.path.join(OUT, f"seq-{name}.png")
    fig.savefig(p, dpi=170, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(f"{p}  {os.path.getsize(p)} B")


draw("main", "S1 主链：dispatch → 执行 → L1 回执 → L3 验收（一卡一回执）",
     ["调用方\nGUI/调度/cron", "接口面\n§1 六动作", "内核\nagent.followup", "执行 AG\n单 turn",
      "回执台账\nreceipts.jsonl", "任务台账\ntask-registry", "核验席\n第二席"],
     [(0, 1, "dispatch(task_card)，幂等键 dedup_key", "solid"),
      (1, 5, "建单 + 落 spec_hash（受理即写）", "solid"),
      (1, 2, "投递一次；L0 载体 rpcId=dispatch:<task>:<attempt>", "solid"),
      (2, 3, "claimed → 同一 turn 只跑这一张卡", "solid"),
      (1, 6, "写 §3.1 侧表 session↔task", "solid"),
      (3, 4, "出 L1 回执（23 字段，AG 内必须填满）", "solid"),
      (3, 5, "自报 declared_delivered（≠ delivered）", "solid"),
      (0, 1, "status(task_id) / result(task_id)", "solid"),
      (1, 4, "按 task_id 取 L1（唯一键，不猜 run_id）", "dashed"),
      (5, 6, "→closed 前必须第二席核验（L3）", "solid"),
      (6, 5, "核验通过：verified_by_ag ≠ executed_by", "dashed"),
      (3, 3, "interrupted/超时 → 写 seq-0 意图行（见 S4）", "self")],
     notes="实线=契约规定必发生；虚线=按需触发。关键口径：受理与执行分离——dispatch 返回的是「已受理」，不是「已完成」；"
           "终态只由 L1 回执或补偿扫描确定，不由调用方猜。")

draw("ask", "S2 中间态回路：ask（补 G1 缺口，长任务不许静默等超时）",
     ["调用方", "接口面\nask", "执行 AG", "澄清对象\n人/席位", "回执台账"],
     [(0, 1, "dispatch(task_card{ack_deadline_s})", "solid"),
      (1, 2, "投递执行", "solid"),
      (2, 3, "ask(question, blocking=true|false)", "solid"),
      (3, 2, "答复；超时按 fallback_policy 走默认或失败", "dashed"),
      (2, 4, "L1 回执 reason_code=NEED_INPUT 留痕（不死等）", "solid"),
      (2, 4, "续跑完成后再出终态回执（同 task_id，attempt+1）", "solid")],
     notes="约束：ask 不改 task_id，只增 attempt；blocking=false 时 AG 继续干可并行部分。"
           "C5 裁决：受理后不许返回拒绝——要拒就在 dispatch 当场拒。")

draw("cancel", "S3 取消与竞态：cancel 是「请求」不是「保证」",
     ["调用方", "接口面\ncancel", "内核", "执行 AG", "任务台账", "回执台账"],
     [(0, 1, "cancel(task_id, reason)", "solid"),
      (1, 4, "写取消边（G2：缺这条边幽灵单会被 autopick 再派）", "solid"),
      (1, 2, "投递中断信号（尽力，内核无抢占）", "solid"),
      (2, 3, "turn 结束于 interrupted", "dashed"),
      (3, 5, "L1 回执 state=cancelled + reason_code", "solid"),
      (1, 0, "返受理态：cancelling（不是 cancelled）", "solid"),
      (5, 4, "回执到了才把台账推到 cancelled", "dashed")],
     notes="要点：cancel 只返 cancelling，收到回执（或 seq-0 补偿扫描）才转 cancelled；"
           "取消后到达的迟到回执按 late_result=true 记，不许覆盖已取消状态。")

draw("sweep", "S4 崩溃补偿：seq-0 先写意图，扫尾时补终态",
     ["执行 AG", "回执台账", "补偿扫描\n启动/定时", "任务台账", "调用方"],
     [(0, 1, "turn 开始即写 seq-0 意图行（state=running）", "solid"),
      (0, 0, "进程崩/turn 被杀：终态回执永远发不出来", "self"),
      (2, 1, "扫「有 seq-0 无终态」且超 timeout_s 的 task", "dashed"),
      (2, 3, "判 failed(timeout)，补回执 source=compensation", "solid"),
      (3, 4, "status 可见 failed/timeout，无需人工问", "dashed")],
     notes="实证依据：turn/end{interrupted} 是种子事件、从不发布 ⇒ 只能靠自己写的意图行兜底。"
           "补偿回执必须标 source=compensation，与 AG 自出回执区分，便于审计。")

draw("side", "S5 会话↔任务侧表：什么时候写、谁读",
     ["接口面\ndispatch", "内核\nagent/pre-step", "侧表\nsession↔task", "插件\nagent/request", "回执"],
     [(0, 2, "dispatch 当场写（task_id 已知，session_id 待定）", "solid"),
      (1, 2, "claimed 时补 session_id + turn（此键此刻才存在）", "solid"),
      (3, 2, "agent/request 挂点读侧表 → 拿到 task_id", "dashed"),
      (3, 4, "按 allowed_tiers + cost_scope 选后端，写 backend_binding", "solid")],
     notes="为什么必须落侧表：agent/request 与 pre-step 都读不到 task_card 原文，"
           "不落表就只能靠正文首行 TASK: 文本约定（L2 载体，可被用户输入伪造）。")
