#!/usr/bin/env python3
"""双模型互搏引擎 — 同一议题分别发给两个不同模型，各自独立输出立场。

设计：
  正方（Claude/Cursor）：cursor-agent，偏工程务实视角
  质疑方（DeepSeek）：main，偏治理/流程/系统性视角
  VP 综合两方输出，形成有真实张力的结论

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

    prompt_pro = (
        f"【互搏·正方·务实工程视角】\n"
        f"议题：{topic}\n"
        f"质疑：{challenge}\n\n"
        f"请从工程落地和系统设计角度，给出你的核心立场（3-5句），"
        f"指出最关键的1-2个风险点，并说明如何缓解。"
        f"保持简洁，不要面面俱到。"
    )
    prompt_con = (
        f"【互搏·质疑方·治理系统视角】\n"
        f"议题：{topic}\n"
        f"质疑：{challenge}\n\n"
        f"请从流程治理和长期可维护性角度，对上述方案提出最尖锐的挑战（3-5句），"
        f"指出最容易被忽视的陷阱，并提出你认为更好的替代方案或约束。"
        f"不要和稀泥，直接质疑。"
    )

    pro_output = _openclaw_agent("cursor-agent", prompt_pro, timeout=90)
    con_output = _openclaw_agent("main", prompt_con, timeout=90)

    result = {
        "debateId": entry.get("id"),
        "ts": _now(),
        "topic": topic[:100],
        "pro": {"agent": "cursor-agent", "model": "auto(Cursor)", "output": pro_output},
        "con": {"agent": "main", "model": "auto(DeepSeek)", "output": con_output},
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
