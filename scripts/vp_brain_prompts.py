#!/usr/bin/env python3
"""VP 大脑/小脑共享提示片段（零依赖，供 wake hook 与小脑引用）。"""
from __future__ import annotations

from pathlib import Path

# 总裁定稿 · 2026-05-26 — 必须出现在每次小脑唤醒正文里
THINKING_RULES = """【思维规则 - 强制发散&自我驱动】
1. 以用户输入为起点，启动自由联想，主动向外延伸思路，禁止局限在字面内容；
2. 采用「由点→线→面」的思考逻辑：单点解读 → 关联延伸 → 场景拓展 → 创新变体；
3. 自主设问、自我推演：思考「还有什么？还能怎么做？有哪些关联场景？存在哪些衍生问题？」；
4. 多视角切换：常规思路、另类思路、跨界结合、风险角度、优化角度；
5. 全程保持思维连贯性，上一个联想结果作为下一个思考的起点，持续自我驱动；
6. 输出完整思考链路，清晰展示联想过程，不要截断思路。"""

# 各 escalate 理由的「原先该发的任务」（思维规则之外，必须保留）
REASON_TASKS: dict[str, str] = {
    "gateway_down_escalate": (
        "【升级任务】openclaw-gateway 非 active：探针、恢复服务，摘录证据到 data/vp-brainstem.log。"
    ),
    "plan_newly_approved": (
        "【升级任务】日计划刚批：读 DAILY-PLAN-TODAY.md，按任务表推进；未批项不执行。"
    ),
    "daily_plan_approved": (
        "【升级任务】日计划刚批：读 DAILY-PLAN-TODAY.md，按任务表推进；未批项不执行。"
    ),
    "charter_inbox_synced": (
        "【升级任务】Charter 已进 inbox：核对 TB-001-charter，准备 TR1 Go 后同步流程。"
    ),
    "tier0_p0": "【升级任务】P0：按 wake 附注或 quality 报告处理，处理完写 .pm-response 证据路径。",
    "debate_tick": "",  # 正文在 debate 块
}


def thinking_rules_block() -> str:
    return THINKING_RULES


def debate_task_only(debate_id: str, vc_scripts: str) -> str:
    return (
        "【左右互搏·大脑回合】在上述发散基础上："
        "先写支持（≤5 点），再写反对（≤5 点），"
        "最后给 TR1 可写入结论或「defer+待总裁」；"
        f"完成后执行：python3 {vc_scripts}/vp-debate-queue.py done {debate_id} --note <一句结论>"
    )


def format_wake_message(
    wake: dict,
    stem: dict | None = None,
    *,
    plan_path: str | Path = "/home/cx/vcompany/DAILY-PLAN-TODAY.md",
    scripts_dir: str | Path = "/home/cx/vcompany/scripts",
) -> str:
    """小脑唤醒全文 = 原任务/议题/ stem + 总裁思维规则（追加，不替换）。"""
    reason = wake.get("reason", "?")
    lines = [
        "【VP·脑干/小脑唤醒】你是陈小五-VP（Cursor 大脑）。",
        f"reason={reason} action={wake.get('action', 'vp_execute')}",
    ]
    # —— 以下为原先就该发的内容 ——
    if stem:
        lines.append(
            f"stem: plan={stem.get('plan_status')} gateway={stem.get('gateway')} "
            f"charter_inbox={stem.get('charter_inbox')}"
        )
    else:
        embedded = wake.get("stem")
        if isinstance(embedded, dict):
            lines.append(
                f"stem: plan={embedded.get('plan_status')} gateway={embedded.get('gateway')} "
                f"charter_inbox={embedded.get('charter_inbox')}"
            )
    lines.append(f"日计划: {plan_path}")

    task = REASON_TASKS.get(reason) or wake.get("task_hint") or ""
    if task:
        lines.extend(["", task])

    debate = wake.get("debate") or {}
    if debate:
        did = debate.get("id") or "?"
        lines.extend(
            [
                "",
                "---",
                "【左右互搏·小脑→大脑】",
                f"议题 id={did} topic={debate.get('topic')}",
                f"左脑质疑: {debate.get('left_challenge')}",
                debate.get("instruction") or debate_task_only(did, str(scripts_dir)),
            ]
        )

    # —— 追加：总裁定稿联想提示（不顶替上面任务）——
    lines.extend(["", "---", THINKING_RULES])

    lines.extend(
        [
            "",
            "按已批日计划自闭环推进；不催总裁；12:00–14:00 不对总裁发催办。",
            "处理完本 wake 后：将 .vp-brain-wake 内 cursor.consumed 设为 true。",
        ]
    )
    return "\n".join(lines)
