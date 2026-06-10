#!/usr/bin/env python3
"""VP 小脑 — 零 TOKEN；轮询 stem，按 config 过滤后才写 wake（唤醒大脑）。"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))

from vp_brain_prompts import debate_task_only, format_wake_message  # noqa: E402

VC = Path("/home/cx/vcompany")
CONFIG = VC / "data" / "vp-cerebellum-config.json"
STEM = VC / "data" / ".vp-stem-state"
WAKE = VC / ".vp-brain-wake"
LAST = VC / "data" / ".vp-cerebellum-last.json"
BRAIN_LAST = VC / "data" / ".vp-brain-last-wake.json"
DEBATE_QUEUE = VC / "data" / "vp-debate-queue.jsonl"
DEBATE_LAST = VC / "data" / ".vp-debate-last-wake.json"

DEFAULT_CONFIG = {
    "poll_interval_sec": 600,
    "min_brain_wake_sec": 1800,
    "president_rest_hours": [12, 13],
    "escalate_filters": {
        "gateway_down_escalate": True,
        "plan_newly_approved": True,
        "charter_inbox_synced": True,
        "tier0_p0": True,
        "stem_docs_mtime_changed": False,
    },
    "brain_wake_reasons": [
        "gateway_down_escalate",
        "plan_newly_approved",
        "charter_inbox_synced",
        "tier0_p0",
        "debate_tick",
    ],
    "debate": {
        "enabled": True,
        "min_interval_sec": 3600,
        "ollama_enabled": False,
        "ollama_model": "qwen2.5:7b",
        "ollama_url": "http://127.0.0.1:11434/api/generate",
    },
}


def load_config() -> dict:
    if CONFIG.is_file():
        try:
            data = json.loads(CONFIG.read_text(encoding="utf-8"))
            merged = {**DEFAULT_CONFIG, **data}
            merged["escalate_filters"] = {
                **DEFAULT_CONFIG["escalate_filters"],
                **data.get("escalate_filters", {}),
            }
            return merged
        except json.JSONDecodeError:
            pass
    return dict(DEFAULT_CONFIG)


def president_rest_window(cfg: dict) -> bool:
    return datetime.now().hour in cfg.get("president_rest_hours", [12, 13])


def fingerprint(stem: dict) -> dict:
    dq = stem.get("debate_queue") or {}
    return {
        "plan_status": stem.get("plan_status"),
        "gateway": stem.get("gateway"),
        "charter_inbox": stem.get("charter_inbox"),
        "charter_vcompany": stem.get("charter_vcompany"),
        "ollama_ok": stem.get("ollama_ok"),
        "vcompany_docs_mtime": stem.get("vcompany_docs_mtime"),
        "debate_pending": dq.get("pending"),
    }


def load_json(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def save_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def seconds_since_brain_wake() -> float:
    rec = load_json(BRAIN_LAST)
    ts = rec.get("ts")
    if not ts:
        return 1e9
    try:
        last = datetime.fromisoformat(ts)
        return (datetime.now().astimezone() - last).total_seconds()
    except ValueError:
        return 1e9


def load_debate_entries() -> list[dict]:
    if not DEBATE_QUEUE.is_file():
        return []
    out: list[dict] = []
    for line in DEBATE_QUEUE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def count_pending_debates() -> int:
    return sum(1 for e in load_debate_entries() if e.get("status") == "pending")


def pick_pending_debate(*, skip_id: str | None = None) -> dict | None:
    """取第一条 pending；可跳过当前卡住且未 consumed 的 id，推进队列。"""
    pending = [e for e in load_debate_entries() if e.get("status") == "pending"]
    if not pending:
        return None
    for e in pending:
        eid = e.get("id")
        if skip_id and eid == skip_id:
            continue
        return e
    return pending[0]


def wake_age_minutes(wake: dict) -> float | None:
    ts = wake.get("ts")
    if not ts:
        return None
    try:
        return (datetime.now().astimezone() - datetime.fromisoformat(ts)).total_seconds() / 60
    except ValueError:
        return None


def reclaim_stale_unconsumed_wake(cfg: dict) -> None:
    """未 consumed 过久 → 归档并清文件，避免整夜卡死一条 wake。"""
    if not WAKE.is_file():
        return
    wake = load_json(WAKE)
    if not wake:
        return
    cur = wake.get("cursor") or {}
    if cur.get("consumed"):
        return
    debate_cfg = cfg.get("debate") or {}
    stale_min = int(debate_cfg.get("stale_unconsumed_min", 20))
    followup_stale = int(debate_cfg.get("stale_after_followup_min", 10))
    consume_by = cur.get("consume_by")
    if consume_by:
        try:
            if datetime.now().astimezone() >= datetime.fromisoformat(consume_by):
                reason = f"consume_by exceeded ({consume_by})"
                wake.setdefault("cursor", {})
                wake["cursor"]["auto_stale"] = True
                wake["cursor"]["note"] = f"{reason}; cerebellum reclaimed"
                done = VC / "data" / ".vp-brain-wake.done.jsonl"
                with done.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(wake, ensure_ascii=False) + "\n")
                did = (wake.get("debate") or {}).get("id", "?")
                WAKE.unlink(missing_ok=True)
                log_cerebellum(f"reclaim consume_by wake debate={did}")
                return
        except ValueError:
            pass
    age_min = wake_age_minutes(wake)
    if age_min is None:
        return
    if wake.get("reason") == "president_order":
        return
    if cur.get("followup_sent") and age_min >= followup_stale:
        reason = f"followup_sent {age_min:.0f}min without consumed"
    elif age_min >= stale_min:
        reason = f"stale {age_min:.0f}min unconsumed"
    else:
        return
    wake.setdefault("cursor", {})
    wake["cursor"]["auto_stale"] = True
    wake["cursor"]["note"] = f"{reason}; cerebellum reclaimed"
    done = VC / "data" / ".vp-brain-wake.done.jsonl"
    with done.open("a", encoding="utf-8") as f:
        f.write(json.dumps(wake, ensure_ascii=False) + "\n")
    did = (wake.get("debate") or {}).get("id", "?")
    WAKE.unlink(missing_ok=True)
    log_cerebellum(f"reclaim stale wake debate={did} {reason}")


def debate_status(debate_id: str) -> str | None:
    for e in load_debate_entries():
        if e.get("id") == debate_id:
            return e.get("status")
    return None


CEREBELLUM_LOG = VC / "data" / "vp-cerebellum.log"
ALLOWED_REASONS = frozenset(
    {
        "gateway_down_escalate",
        "plan_newly_approved",
        "charter_inbox_synced",
        "tier0_p0",
        "debate_tick",
        "daily_plan_approved",
    }
)


def log_cerebellum(msg: str) -> None:
    CEREBELLUM_LOG.parent.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    with CEREBELLUM_LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{ts}] {msg}\n")


def purge_invalid_wake() -> None:
    """删除无 escalate/无 cursor 的脏 wake（会挡住 hook 且非小脑所写）。"""
    if not WAKE.is_file():
        return
    wake = load_json(WAKE)
    if not wake:
        WAKE.unlink(missing_ok=True)
        log_cerebellum("purge invalid wake (parse fail)")
        return
    reason = wake.get("reason") or ""
    if not wake.get("escalate") and reason not in ("debate_tick",):
        WAKE.unlink(missing_ok=True)
        log_cerebellum(f"purge junk wake reason={reason}")
        return
    if reason == "daily_plan_approved" and not wake.get("wake_message"):
        WAKE.unlink(missing_ok=True)
        log_cerebellum("purge stub daily_plan_approved")


def reconcile_stale_wake(cfg: dict | None = None) -> None:
    """已完成议题的 wake 标 consumed；过久未消费则归档，避免 stop hook 空转。"""
    if not WAKE.is_file():
        return
    wake = load_json(WAKE)
    if not wake:
        return
    cur = wake.get("cursor") or {}
    if cur.get("consumed"):
        return
    debate = wake.get("debate") or {}
    did = debate.get("id")
    if did:
        st = debate_status(did)
        if st == "done":
            wake.setdefault("cursor", {})
            wake["cursor"]["consumed"] = True
            wake["cursor"]["auto_consumed"] = True
            wake["cursor"]["note"] = f"debate {did} already done in queue"
            done = VC / "data" / ".vp-brain-wake.done.jsonl"
            with done.open("a", encoding="utf-8") as f:
                f.write(json.dumps(wake, ensure_ascii=False) + "\n")
            WAKE.unlink(missing_ok=True)
            log_cerebellum(f"reconcile done debate wake {did}")
            return
    if cfg:
        reclaim_stale_unconsumed_wake(cfg)


def seconds_since_debate_wake() -> float:
    rec = load_json(DEBATE_LAST)
    ts = rec.get("ts")
    if not ts:
        return 1e9
    try:
        last = datetime.fromisoformat(ts)
        return (datetime.now().astimezone() - last).total_seconds()
    except ValueError:
        return 1e9


def ollama_left_challenge(topic: str, cfg: dict, stem: dict) -> str | None:
    debate = cfg.get("debate") or {}
    if not debate.get("ollama_enabled"):
        return None
    if not stem.get("ollama_ok"):
        return None
    import urllib.error
    import urllib.request

    prompt = (
        "你是质疑方（左脑）。用 2–4 句中文提出最强反对或遗漏风险，不要给最终结论。\n"
        f"议题：{topic}"
    )
    body = json.dumps(
        {
            "model": debate.get("ollama_model", "qwen2.5:7b"),
            "prompt": prompt,
            "stream": False,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        debate.get("ollama_url", "http://127.0.0.1:11434/api/generate"),
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        text = (data.get("response") or "").strip()
        return text[:800] if text else None
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        return None


def maybe_debate_wake(cfg: dict, stem: dict) -> dict | None:
    debate_cfg = cfg.get("debate") or {}
    if not debate_cfg.get("enabled"):
        return None
    if president_rest_window(cfg):
        return None
    if stem.get("plan_status") not in ("已批", "总裁裁定"):
        return None
    pending_n = count_pending_debates()
    if pending_n == 0:
        return None

    reclaim_stale_unconsumed_wake(cfg)

    existing = load_json(WAKE) if WAKE.is_file() else {}
    if existing and not (existing.get("cursor") or {}).get("consumed"):
        if existing.get("reason") == "president_order":
            return None
        if debate_cfg.get("skip_if_unconsumed_wake", True):
            return None
    stuck_id = None
    if existing and not (existing.get("cursor") or {}).get("consumed"):
        stuck_id = (existing.get("debate") or {}).get("id")

    item = pick_pending_debate(skip_id=stuck_id) if stuck_id else pick_pending_debate()
    if not item and stuck_id:
        item = pick_pending_debate()
    if not item:
        return None
    item_id = item.get("id")
    if item_id and debate_status(item_id) == "done":
        return None

    min_sec = int(debate_cfg.get("min_interval_sec", 600))
    brain_gap = int(cfg.get("min_brain_wake_sec", 1200))
    if pending_n >= 1:
        brain_gap = int(debate_cfg.get("min_brain_wake_sec_when_pending", 300))

    last = load_json(DEBATE_LAST)
    last_id = last.get("debate_id")
    if last_id == item_id and seconds_since_debate_wake() < min_sec:
        return None
    if seconds_since_brain_wake() < brain_gap:
        return None

    topic = item.get("topic") or ""
    challenge = (item.get("challenge") or "").strip()
    if not challenge:
        challenge = ollama_left_challenge(topic, cfg, stem) or (
            "若按最保守门禁，本议题会在 TR1/PDCP 被 No-Go 的理由是什么？"
        )

    payload = {
        "ts": datetime.now().astimezone().isoformat(),
        "reason": "debate_tick",
        "action": "vp_execute",
        "escalate": True,
        "stem": stem,
        "debate": {
            "id": item.get("id"),
            "topic": topic,
            "left_challenge": challenge,
            "instruction": debate_task_only(item.get("id") or "?", str(_SCRIPTS)),
        },
        "cursor": {"consumed": False, "source": "cerebellum"},
    }
    return payload


WAKE_PRIORITY = {
    "gateway_down_escalate": 100,
    "president_order": 98,
    "tier0_p0": 95,
    "debate_tick": 80,
    "charter_inbox_synced": 70,
    "plan_newly_approved": 50,
    "daily_plan_approved": 50,
    "stem_docs_mtime_changed": 40,
}


def wake_priority(wake: dict | None) -> int:
    if not wake:
        return 0
    return WAKE_PRIORITY.get(wake.get("reason") or "", 10)


def should_replace_wake(existing: dict | None, new_payload: dict) -> bool:
    """未消费的更高优先级 wake 不被低优先级覆盖。"""
    if not existing:
        return True
    cur = existing.get("cursor") or {}
    if cur.get("consumed"):
        return True
    return wake_priority(new_payload) >= wake_priority(existing)


def write_wake(payload: dict) -> None:
    from vp_wake_store import write_wake as _store_write_wake

    _store_write_wake(payload, feishu=True)


def _maybe_feishu_on_wake(payload: dict) -> None:
    """debate 唤醒时可选飞书摘要（默认关，见 data/vp-feishu-config.json）。"""
    cfg_path = VC / "data" / "vp-feishu-config.json"
    if not cfg_path.is_file():
        return
    try:
        fc = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    if not fc.get("on_debate_wake"):
        return
    if payload.get("reason") != "debate_tick":
        return
    subprocess.run(
        [sys.executable, str(VC / "scripts" / "vp-feishu-push.py"), "wake"],
        cwd=VC,
        timeout=60,
        capture_output=True,
    )


def probe_wo_and_scheduler() -> dict:
    """VP 小脑巡检：工单进度 + 调度器异常。每次 tick 都跑，有异常唤醒 VP。"""
    issues: list[str] = []
    actions_taken: list[str] = []

    try:
        from wo_advance_lib import tick_all_active_wos  # noqa: E402
        results = tick_all_active_wos()
        for r in results:
            if r.get("actions"):
                actions_taken.append(f"wo_advance:{r['woId']}:{r['actions']}")
    except Exception as e:
        issues.append(f"wo_advance_error:{e}")

    # 调度器日志：最近 20 条是否有 spawn_fail
    dispatch_log = VC / "data" / "scheduler-dispatch-log.jsonl"
    if dispatch_log.is_file():
        try:
            lines = dispatch_log.read_text(encoding="utf-8").splitlines()[-20:]
            fails = [l for l in lines if '"spawn_fail"' in l or '"ok": false' in l]
            if fails:
                issues.append(f"scheduler_fail:{len(fails)}条最近失败")
        except Exception:
            pass

    # 活跃工单超期检测（设计/开发工单超过 dueAt 还未 done）
    wo_dir = VC / "data" / "work-orders"
    today = datetime.now().astimezone().strftime("%Y-%m-%d")
    for wf in wo_dir.glob("WO-*.json"):
        try:
            wo = json.loads(wf.read_text(encoding="utf-8"))
            if wo.get("status") in ("done", "closed", "blocked"):
                continue
            due = (wo.get("plan") or {}).get("dueAt") or ""
            if due and due < today:
                issues.append(f"overdue:{wo['id']}:due={due}")
        except Exception:
            pass

    return {"issues": issues, "actions_taken": actions_taken, "needs_vp": bool(issues)}


def detect_escalation(prev: dict, stem: dict, filters: dict) -> str | None:
    if filters.get("gateway_down_escalate") and stem.get("gateway") != "active":
        return "gateway_down_escalate"
    if filters.get("plan_newly_approved"):
        if prev.get("plan_status") != "已批" and stem.get("plan_status") == "已批":
            return "plan_newly_approved"
    if filters.get("charter_inbox_synced"):
        if not prev.get("charter_inbox") and stem.get("charter_inbox"):
            return "charter_inbox_synced"
    if filters.get("stem_docs_mtime_changed"):
        if prev.get("vcompany_docs_mtime") != stem.get("vcompany_docs_mtime"):
            return "stem_docs_mtime_changed"
    return None


def main() -> None:
    cfg_pre = load_config()
    purge_invalid_wake()
    reclaim_stale_unconsumed_wake(cfg_pre)
    reconcile_stale_wake(cfg_pre)
    cfg = load_config()
    if not STEM.is_file():
        return
    stem = json.loads(STEM.read_text(encoding="utf-8"))
    subprocess.run(
        [sys.executable, str(VC / "scripts" / "vp-milestone-sync.py")],
        cwd=VC,
        timeout=30,
        capture_output=True,
    )
    fp = fingerprint(stem)
    prev_rec = load_json(LAST)
    prev_fp = prev_rec.get("fingerprint") or {}

    # VP 例行工作：团队健康 + 规范执行 + 项目进展 + 调度器状态
    try:
        from vp_routine_lib import tick as routine_tick  # noqa: E402
        routine = routine_tick()
        if routine.get("results"):
            log_cerebellum(f"routine tick: {list(routine['results'].keys())} needs_vp={routine['needs_vp']}")
    except Exception as e:
        routine = {"needs_vp": False}
        log_cerebellum(f"routine error: {e}")

    # 工单推进 + 调度器快速探针
    wo_probe = probe_wo_and_scheduler()
    if wo_probe.get("actions_taken"):
        log_cerebellum(f"wo_advance actions: {wo_probe['actions_taken']}")

    needs_vp = routine.get("needs_vp") or wo_probe.get("needs_vp")
    wo_escalate = "wo_scheduler_anomaly" if needs_vp else None
    if wo_escalate:
        log_cerebellum(f"wo_escalate: {wo_probe.get('issues')} routine_issues={routine.get('results')}")

    reason = detect_escalation(prev_fp, stem, cfg.get("escalate_filters", {})) or wo_escalate
    save_json(LAST, {
        "fingerprint": fp,
        "last_check_reason": reason,
        "wo_probe": wo_probe,
        "ts": datetime.now().astimezone().isoformat(),
    })

    payload = maybe_debate_wake(cfg, stem)
    if payload:
        write_wake(payload)
        did = (payload.get("debate") or {}).get("id", "?")
        log_cerebellum(f"debate_tick wake -> {did}")
        save_json(BRAIN_LAST, {"ts": payload["ts"], "reason": "debate_tick"})
        save_json(
            DEBATE_LAST,
            {"ts": payload["ts"], "debate_id": did},
        )
        return

    if not reason:
        log_cerebellum("tick ok (no escalate)")
        return
    allowed = set(cfg.get("brain_wake_reasons", []))
    if reason not in allowed:
        return
    if president_rest_window(cfg) and reason != "gateway_down_escalate":
        return
    if seconds_since_brain_wake() < int(cfg.get("min_brain_wake_sec", 1200)):
        return

    existing = load_json(WAKE) if WAKE.is_file() else None
    if existing and existing.get("reason") == reason:
        if (existing.get("cursor") or {}).get("consumed"):
            return

    payload = {
        "ts": datetime.now().astimezone().isoformat(),
        "reason": reason,
        "action": "vp_execute",
        "escalate": True,
        "stem": stem,
        "cursor": {"consumed": False, "source": "cerebellum"},
        "wo_issues": wo_probe.get("issues") if reason == "wo_scheduler_anomaly" else [],
        "routine_summary": (routine.get("results") or {}),
        "instruction": (
            f"【VP 例行巡检·需要处理】{wo_probe.get('issues', [])} "
            f"routine={list((routine.get('results') or {}).keys())}。"
            "请检查工单进度/团队健康/规范执行，解决异常后推进。"
            if reason == "wo_scheduler_anomaly" else None
        ),
    }
    write_wake(payload)
    save_json(BRAIN_LAST, {"ts": payload["ts"], "reason": reason})

    if stem.get("plan_status") != "已批" and WAKE.is_file():
        WAKE.unlink(missing_ok=True)


if __name__ == "__main__":
    import sys

    cfg = load_config()
    interval = int(cfg.get("poll_interval_sec", 600))
    if "--once" in sys.argv:
        main()
    else:
        while True:
            main()
            time.sleep(interval)
