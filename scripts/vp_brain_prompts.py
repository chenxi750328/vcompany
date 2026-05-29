#!/usr/bin/env python3
"""VP 大脑/小脑共享提示片段（零依赖，供 wake hook 与小脑引用）。"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

VC_ROOT = Path("/home/cx/vcompany")
DEBATE_QUEUE = VC_ROOT / "data" / "vp-debate-queue.jsonl"
PRESIDENT_STATUS = VC_ROOT / "docs/04-ops/总裁看进展_入口.md"

# 可执行发散义务（取代空泛「思维规则」— 总裁反馈：光提示不停转）
DIVERGE_DUTIES = """【发散义务 - 可执行 · 不满足不得 consumed】
1. 互搏正文须含完整「联想链路」小节（点→线→面，不可省略）。
2. 结论落地后，必须用工具再执行 ≥2 条：
   python3 scripts/vp-debate-queue.py add "衍生议题…" --challenge "质疑…"
   （由本次联想产生，不得复读原 topic）
3. 若发现 TR1 检查单缺项/文档漏洞，顺手改 md 或记入 docs/04-ops/日计划/2026-05-27.md「待办」。
4. 禁止：只写支持/反对/结论 → done → 收工；那是封闭题，不是发散。"""

# 保留备查，不再注入每次 wake（避免占 TOKEN 却无行为变化）
THINKING_RULES_LEGACY = """【思维规则 - 强制发散&自我驱动】（legacy · 不注入 wake）"""


def thinking_rules_block() -> str:
    return DIVERGE_DUTIES


def format_wake_time(wake: dict) -> str:
    """唤醒时间（总裁/大脑可见，Asia/Shanghai）。"""
    raw = wake.get("ts") or ""
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.astimezone()
    except ValueError:
        dt = datetime.now().astimezone()
    return dt.strftime("%Y-%m-%d %H:%M:%S %z")


def project_status_line(stem: dict | None = None) -> str:
    """一行项目进展（真源路径见 总裁看进展_入口.md）。"""
    pending = done = 0
    if DEBATE_QUEUE.is_file():
        for line in DEBATE_QUEUE.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                e = json.loads(line)
            except json.JSONDecodeError:
                continue
            if e.get("status") == "pending":
                pending += 1
            elif e.get("status") == "done":
                done += 1
    plan = (stem or {}).get("plan_status", "?")
    gw = (stem or {}).get("gateway", "?")
  # IPD 门禁（静态，与日计划同步）
    ipd = "CDCP Go → TR1(2026-05-27) → PDCP → 团建(禁至TR1+PDCP Go)"
    return (
        f"【项目快照】日计划={plan} gateway={gw} | 互搏 done={done} pending={pending} | "
        f"IPD: {ipd} | 总裁总览: {PRESIDENT_STATUS}"
    )


def format_wake_followup(wake: dict) -> str:
    """stop / 自动续作：短句先可见，全文由 Agent read .vp-brain-wake。"""
    reason = wake.get("reason", "?")
    debate = wake.get("debate") or {}
    pres = wake.get("president") or {}
    if pres and reason == "president_order":
        return (
            f"【小脑唤醒】总裁令 orderId={pres.get('orderId')} · {pres.get('title', '')}\n"
            "请先一行回复「已收到令，开始执行。」再 read /home/cx/vcompany/.vp-brain-wake 按正文办事。"
        )
    if debate.get("id"):
        tid = debate.get("id")
        topic = str(debate.get("topic") or "")[:100]
        return (
            f"【小脑唤醒】左右互搏 id={tid}\n"
            f"议题: {topic}\n"
            "请先一行回复「已收到议题，开始互搏。」再 read /home/cx/vcompany/.vp-brain-wake 按 instruction 执行。"
        )
    return (
        f"【小脑唤醒】reason={reason}\n"
        "请先一行确认收到，再 read /home/cx/vcompany/.vp-brain-wake 执行任务。"
    )


def debate_task_only(debate_id: str, vc_scripts: str, *, min_followups: int = 2) -> str:
    return (
        "【左右互搏·大脑回合】\n"
        "⓪ 首条可见回复须一行确认（议题 id + 开始处理），再进入工具/长文\n"
        "① 联想链路（完整）→ ② 支持≤5 → ③ 反对≤5 → ④ TR1/PDCP 结论或 defer\n"
        f"⑤ 执行 `vp-debate-queue.py add` 至少 {min_followups} 条**新**衍生议题（写清 topic+challenge）\n"
        f"⑥ 再 `vp-debate-queue.py done {debate_id} --note …`（**自动** vp-wake-consume）\n"
        f"⑦ 若 wake 仍在：python3 scripts/vp-wake-consume.py --debate-id {debate_id} --note …\n"
        "收工前自检：队列里 pending≥1 或日计划待办已写入，否则视为未发散。"
    )


def format_wake_message(
    wake: dict,
    stem: dict | None = None,
    *,
    plan_path: str | Path = "/home/cx/vcompany/DAILY-PLAN-TODAY.md",
    scripts_dir: str | Path = "/home/cx/vcompany/scripts",
    min_followups: int = 2,
) -> str:
    """小脑唤醒全文 = 原任务/议题 + 可执行发散义务。"""
    reason = wake.get("reason", "?")
    wake_ts = format_wake_time(wake)
    lines = [
        "【VP·脑干/小脑唤醒】你是陈小五-VP（Cursor 大脑）。",
        f"唤醒时间: {wake_ts}",
        f"reason={reason} action={wake.get('action', 'vp_execute')}",
        project_status_line(stem),
    ]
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

    president = wake.get("president") or {}
    if president and wake.get("reason") == "president_order":
        lines.extend(
            [
                "",
                "---",
                "【总裁令·大脑回合】",
                f"orderId={president.get('orderId')}",
                f"标题: {president.get('title')}",
                f"正文:\n{president.get('body')}",
                "",
                "① 读令并执行（vcompany 真源，勿恢复 workflow-engine）",
                "② 更新令状态: python3 scripts/president-console.py order-status <id> in_progress|done --note …",
                "③ 回复总裁看板: python3 scripts/president-console.py vp-reply <id> \"进展摘要\"",
                "④ cursor.consumed=true",
            ]
        )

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
                debate.get("instruction")
                or debate_task_only(did, str(scripts_dir), min_followups=min_followups),
            ]
        )

    lines.extend(["", "---", DIVERGE_DUTIES])

    lines.extend(
        [
            "",
            "按已批日计划自闭环推进；不催总裁；12:00–14:00 不对总裁发催办。",
            "收工：`vp-debate-queue.py done <id>` 会自动消费 wake；勿只改 JSON。",
        ]
    )
    return "\n".join(lines)


# 各 escalate 理由的「原先该发的任务」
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
    "president_order": "【总裁令】见下方 orderId/正文；处理完更新看板令状态并 vp-reply。",
    "debate_tick": "",
}
