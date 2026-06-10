#!/usr/bin/env python3
"""角色互搏引擎 — VP（陈小五）vs PO/PM（陈小二），角色立场天然不同。

设计：
  VP（陈小五）：战略/流程/架构严谨视角 → cursor-agent
  PO/PM（陈小二）：交付速度/调度效率/实用视角 → main(DeepSeek)
  两者角色张力真实存在：VP 要正确，PO 要快；VP 要门禁，PO 要解锁。
  VP 大脑综合两方输出，形成有实质张力的结论。

可扩展的对手角色：
  - VP vs 陈小七（CCB）：创新 vs 合规
  - VP vs 陈方柱（架构师）：战略方向 vs 技术约束
  - VP vs 陈方思（系统工程师）：需求 vs 可行性

触发：pm-loop 每次 tick 检查 debate 队列，有 pending 且未发起双方则发起。
"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
QUEUE = VC / "data" / "vp-debate-queue.jsonl"
DUAL_LOG = VC / "data" / "vp-debate-dual-log.jsonl"
OC = Path("/home/cx/.local/bin/openclaw")

if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load_queue() -> list[dict]:
    if not QUEUE.is_file():
        return []
    return [json.loads(l) for l in QUEUE.read_text(encoding="utf-8").splitlines() if l.strip()]


def _save_queue(entries: list[dict]) -> None:
    QUEUE.write_text(
        "\n".join(json.dumps(e, ensure_ascii=False) for e in entries) + "\n",
        encoding="utf-8",
    )


def _deliver_to_scheduler(prompt: str) -> str:
    """发给陈小二真实 WebChat session（DeepSeek Pro + 陈小二记忆）。"""
    try:
        from scheduler_lib import deliver_scheduler_async  # noqa: E402
        import json as _j
        from pathlib import Path as _P
        oc_cfg = _j.loads((_P(__file__).parents[1] / "data" / "issue-dispatch-config.json").read_text()).get("openclaw", {})
        r = deliver_scheduler_async(prompt, oc_cfg, issue_id="vp-debate")
        if r.get("ok"):
            return f"[已投递给陈小二 WebChat，等待回复。runId={r.get('runId','?')}]"
        return f"[投递失败：{r.get('error')}]"
    except Exception as e:
        return f"[scheduler deliver error: {e}]"


def _deliver_to_bridge(member_id: str, prompt: str) -> str:
    """发给桥接 AG inbox（用真实 IDE 会话 + 记忆处理）。"""
    try:
        sys.path.insert(0, str(VC / "tools" / "chenfangzhu"))
        from bridge_enqueue import enqueue_member  # noqa: E402
        r = enqueue_member(
            member_id, prompt,
            task_id=f"debate-{datetime.now().strftime('%Y%m%d%H%M%S')}",
            task_type="debate",
            created_by="vp_debate",
        )
        if r.get("ok"):
            return f"[已投递到 {member_id} inbox，等待 IDE 会话处理。taskId={r.get('taskId')}]"
        return f"[投递失败：{r.get('error')}]"
    except Exception as e:
        return f"[bridge deliver error: {e}]"


def _openclaw_agent(agent_id: str, prompt: str, timeout: int = 120) -> str:
    """调 openclaw agent 获取一次回合输出。"""
    try:
        p = subprocess.run(
            [str(OC), "agent", "--agent", agent_id, "-m", prompt, "--model", "auto", "--json"],
            capture_output=True, text=True, timeout=timeout, cwd=str(VC),
        )
        raw = (p.stdout or p.stderr or "").strip()
        if raw.startswith("{"):
            try:
                return json.loads(raw).get("response", raw)
            except json.JSONDecodeError:
                pass
        return raw or f"[no response, exit={p.returncode}]"
    except subprocess.TimeoutExpired:
        return f"[timeout {timeout}s]"
    except OSError as e:
        return f"[error: {e}]"


def run_dual_debate(entry: dict) -> dict:
    """对单条议题发起双模型互搏，返回双方输出。"""
    topic = entry.get("topic", "")
    challenge = entry.get("challenge", "")

    opponent = entry.get("opponent", "po")
    # 对手方全部使用 claude-agent (Anthropic Claude Sonnet)
    # cursor-agent 和 main 底层同为 cursor-local/composer-2-fast，用同模型演对手无意义
    # claude-agent 是唯一真正不同厂商的模型，立场碰撞才有价值
    OPPONENT_AGENT = "claude-agent"

    opponent_cfg = {
        "po": {
            "role": "陈小二（PO/PM）",
            "perspective": "交付速度/调度效率/实用主义",
            "prompt_prefix": "你是 vcompany 的 PO/调度器（陈小二），负责工单调度和交付推进。"
                             "你的优先级：让事情真正完成 > 流程完美；快速可用 > 架构完美；"
                             "解锁工单 > 增加门禁。VP 总喜欢加门禁——你来说为什么这拖慢了一切。",
        },
        "ccb": {
            "role": "陈小七（CCB主席）",
            "perspective": "合规/变更管控/风险规避",
            "prompt_prefix": "你是 vcompany 的 CCB 主席（陈小七），负责变更决策和合规审查。"
                             "你的优先级：合规优先 > 速度；变更可控 > 灵活；风险可见 > 效率。"
                             "VP 总想快速推进——你来说为什么没有 CCB 把关会出大问题。",
        },
        "arch": {
            "role": "陈方柱（架构师）",
            "perspective": "技术约束/架构一致性/长期可演进",
            "prompt_prefix": "你是 vcompany 的架构师（陈方柱），负责架构设计和技术约束。"
                             "你的优先级：架构一致 > 快速实现；长期可演进 > 短期便利。"
                             "VP 总想战略性推进——你来说为什么技术债会让整个计划崩塌。",
        },
    }.get(opponent, {
        "role": "陈小二（PO/PM）",
        "perspective": "交付速度/调度效率",
        "prompt_prefix": "你是 vcompany 的 PO（陈小二）。",
    })
    opponent_cfg["agentId"] = OPPONENT_AGENT

    prompt_vp = (
        f"【互搏·VP 陈小五立场】\n"
        f"议题：{topic}\n"
        f"质疑：{challenge}\n\n"
        f"你是 VP（陈小五），负责战略方向和流程治理。"
        f"请给出你的核心立场（3-5句）：为什么这个方向是对的，关键风险是什么，如何控制。"
        f"保持简洁，不要和稀泥。"
    )
    prompt_opp = (
        f"【互搏·{opponent_cfg['role']}立场】\n"
        f"议题：{topic}\n"
        f"质疑：{challenge}\n\n"
        f"{opponent_cfg['prompt_prefix']}\n"
        f"请从【{opponent_cfg['perspective']}】角度，对这个议题提出你最尖锐的挑战（3-5句）。"
        f"VP 倾向于增加门禁和流程——你来说为什么这样做可能阻碍交付或不切实际。"
        f"直接质疑，不要和稀泥。"
    )

    # VP 方：claude-agent (Anthropic Claude Sonnet)
    # 对手方：真实 AG，有自己的记忆、IDENTITY、人格——不角色扮演
    # po   → sessions_send 给陈小二 WebChat（DeepSeek Pro + 陈小二真实记忆）
    # arch → bridge inbox 给陈方柱（opus IDE + 陈方柱 IDENTITY + 近期记忆）
    # ccb  → openclaw agent --agent chenxiaoqi（陈小七真实记忆）
    vp_output = _openclaw_agent("claude-agent", prompt_vp, timeout=90)

    if opponent == "po":
        opp_output = _deliver_to_scheduler(prompt_opp)
    elif opponent == "arch":
        opp_output = _deliver_to_bridge("ag-chenfangzhu", prompt_opp)
    elif opponent == "ccb":
        opp_output = _openclaw_agent("chenxiaoqi", prompt_opp, timeout=90)
    else:
        opp_output = _deliver_to_scheduler(prompt_opp)

    # 判断是否达成共识（简单启发：双方输出都不含明确 BLOCK/反对 信号则视为趋同）
    conflict_signals = ["但是", "然而", "反对", "问题是", "风险在于", "不应该", "危险", "wrong", "disagree"]
    has_conflict = any(s in opp_output.lower() for s in conflict_signals)

    result = {
        "debateId": entry.get("id"),
        "ts": _now(),
        "topic": topic[:100],
        "format": "role_debate",
        "opponent_role": opponent_cfg["role"],
        "vp": {"model": "Anthropic Claude Sonnet", "agent": "claude-agent", "output": vp_output},
        "opponent": {
            "role": opponent_cfg["role"],
            "perspective": opponent_cfg["perspective"],
            "model": "Cursor composer",
            "agent": "cursor-agent",
            "output": opp_output,
        },
        "consensus": not has_conflict,
        "needs_judge": has_conflict,
        "note": "一致则直接结论；分歧则需总裁/VP人工裁判" if has_conflict else "双方趋同，VP可直接综合结论",
    }

    DUAL_LOG.parent.mkdir(parents=True, exist_ok=True)
    with DUAL_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(result, ensure_ascii=False) + "\n")

    return result


def tick_debate_queue() -> list[dict]:
    """pm-loop 入口：对 pending 且未发起双方的议题发起互搏。"""
    entries = _load_queue()
    results = []
    for e in entries:
        if e.get("status") != "pending":
            continue
        if e.get("dual_started"):
            continue
        e["dual_started"] = _now()
        r = run_dual_debate(e)
        e["dual_done"] = _now()
        results.append(r)
        break  # 每次只跑一条，避免超时堆积
    _save_queue(entries)
    return results


def get_latest_dual(debate_id: str) -> dict | None:
    """读最近一次该议题的双方输出。"""
    if not DUAL_LOG.is_file():
        return None
    for line in reversed(DUAL_LOG.read_text(encoding="utf-8").splitlines()):
        try:
            r = json.loads(line)
            if r.get("debateId") == debate_id:
                return r
        except json.JSONDecodeError:
            continue
    return None
