#!/usr/bin/env python3
"""VP 统一桥路由器 — 多 AG 通道文件桥 + VP 大脑唤醒 · 0 TOKEN。

轮询（纯 python，不调 LLM => 空闲 0 token）：
  - 各 AG inbox → routine headless 执行 / deep emit 哨兵
  - .vp-loop-sentinel.jsonl → stdout AGENT_LOOP_WAKE_vp 唤醒 VP IDE

通道：chenfangzhu（Cursor IDE）· chenfangwu（Gemini IDE）· VP 大脑（loop sentinel）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
CONFIG_PATH = VC / "data" / "vp-bridge-config.json"
STATE_DIR = VC / "data" / "vp-bridge"
SCRIPTS = VC / "scripts"
TOOLS = VC / "tools"

DEEP_TYPES = {"deep_review", "debate", "互搏", "market_insight"}
POLL = int(os.environ.get("VP_BRIDGE_POLL_SEC", "10"))

# VP 大脑唤醒（小脑双轨 loop 桥）
VP_SENTINEL_LOG = VC / "data" / ".vp-loop-sentinel.jsonl"
VP_SENTINEL = "AGENT_LOOP_WAKE_vp"
VP_LOOP_STATE = VC / "data" / ".vp-loop-bridge.state"


# ──────────────────────────────────────────────────────────────────────────────
# Config
# ──────────────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def channel_root(cfg: dict, ch_id: str) -> Path:
    rel = cfg["channels"][ch_id]["bridgeRoot"]
    return Path(rel) if os.path.isabs(rel) else VC / rel


# ──────────────────────────────────────────────────────────────────────────────
# State (persisted emitted set)
# ──────────────────────────────────────────────────────────────────────────────

def state_file(ch_id: str) -> Path:
    return STATE_DIR / f".router-emitted-{ch_id}.json"


def load_emitted(ch_id: str) -> set[str]:
    sf = state_file(ch_id)
    if not sf.is_file():
        return set()
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return set(data.get("emitted", []))
    except json.JSONDecodeError:
        return set()


def save_emitted(ch_id: str, emitted: set[str]) -> None:
    sf = state_file(ch_id)
    sf.parent.mkdir(parents=True, exist_ok=True)
    sf.write_text(
        json.dumps({"emitted": sorted(emitted), "ts": datetime.now().astimezone().isoformat()},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


# ──────────────────────────────────────────────────────────────────────────────
# Helpers
# ──────────────────────────────────────────────────────────────────────────────

def log(msg: str) -> None:
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{ts}] [bridge] {msg}", flush=True)


def scan_inbox(root: Path) -> list[Path]:
    inbox = root / "inbox"
    if not inbox.is_dir():
        return []
    return sorted(inbox.glob("*.json"))


def scan_processing(root: Path) -> list[Path]:
    proc = root / "processing"
    if not proc.is_dir():
        return []
    return sorted(proc.glob("*.json"))


def already_done(root: Path, tid: str) -> bool:
    return (root / "outbox" / f"{tid}.json").is_file()


def emit_wake(sentinel: str, task: dict, task_file: str) -> None:
    payload = {
        "id": task.get("id"),
        "taskType": task.get("taskType"),
        "prompt": (task.get("prompt") or "")[:200],
        "taskfile": task_file,
        "persona": task.get("persona", "?"),
    }
    print(f"{sentinel} " + json.dumps(payload, ensure_ascii=False), flush=True)


def claim_deep(inbox_file: Path, root: Path, emitted: set[str]) -> Path | None:
    """inbox -> processing 原子认领，防重启重发哨兵。"""
    proc_dir = root / "processing"
    proc_dir.mkdir(parents=True, exist_ok=True)
    dest = proc_dir / inbox_file.name
    key = str(inbox_file.resolve())
    if key in emitted or dest.is_file():
        return dest if dest.is_file() else None
    try:
        os.replace(inbox_file, dest)
        emitted.add(key)
        return dest
    except OSError as e:
        log(f"claim failed {inbox_file.name}: {e}")
        return None


# ──────────────────────────────────────────────────────────────────────────────
# Execution
# ──────────────────────────────────────────────────────────────────────────────

def run_headless(task_file: Path, model: str, cwd_hint: str, timeout_sec: int = 320) -> tuple[str, str]:
    """调用 cursor-agent headless 执行并返回 (output, status)。"""
    ca = os.path.expanduser("~/.local/bin/cursor-agent")
    task = json.loads(task_file.read_text(encoding="utf-8"))
    prompt = task["prompt"]
    cwd = cwd_hint or "/home/cx/vcompany"
    try:
        p = subprocess.run(
            [ca, "-p", "--trust", "--output-format", "text", "--model", model, prompt],
            cwd=cwd, capture_output=True, text=True, timeout=timeout_sec,
        )
        output = (p.stdout or "").strip() or (p.stderr or "").strip()
        return output, "done" if p.returncode == 0 else "error"
    except subprocess.TimeoutExpired:
        return f"TIMEOUT after {timeout_sec}s", "error"


def write_outbox(root: Path, task_id: str, task: dict, output: str, status: str,
                 route: str, model: str, token_note: str) -> None:
    outbox_dir = root / "outbox"
    outbox_dir.mkdir(parents=True, exist_ok=True)
    res = {
        "id": task_id,
        "persona": task.get("persona", "?"),
        "status": status,
        "route": route,
        "model": model,
        "output": output,
        "startedAt": datetime.now().astimezone().isoformat(),
        "finishedAt": datetime.now().astimezone().isoformat(),
        "tokenNote": token_note,
    }
    (outbox_dir / f"{task_id}.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def route_routine(task_file: Path, root: Path, ch_cfg: dict) -> None:
    """处理 routine 任务：headless 执行 → outbox → archive。"""
    done_dir = root / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    task = json.loads(task_file.read_text(encoding="utf-8"))
    tid = task.get("id") or task_file.stem
    model = ch_cfg.get("routineModel", "grok-4.3")
    cwd = task.get("cwd", "/home/cx/vcompany")
    log(f"routine {tid} -> {model} headless")
    output, status = run_headless(task_file, model, cwd)
    write_outbox(root, tid, task, output, status, f"headless:{model}", model,
                 f"headless cursor-agent: subscription, 0 opus token")
    try:
        os.replace(task_file, done_dir / task_file.name)
    except OSError:
        pass
    log(f"routine {tid} done -> outbox; archived")


def route_deep(task_file: Path, root: Path, ch_cfg: dict, emitted: set[str], ch_id: str) -> None:
    """处理 deep 任务：若 deep 可用则哨兵唤醒，否则降级执行。"""
    done_dir = root / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    task = json.loads(task_file.read_text(encoding="utf-8"))
    tid = task.get("id") or task_file.stem
    cwd = task.get("cwd", "/home/cx/vcompany")

    if not ch_cfg.get("deepEnabled", True):
        # 降级路径：用 fallback 模型直接跑
        model = ch_cfg.get("deepFallbackModel", "deepseek-chat")
        note = ch_cfg.get("deepFallbackNote", "deep unavailable")
        log(f"deep {tid} -> fallback {model} ({note})")
        output, status = run_headless(task_file, model, cwd)
        write_outbox(root, tid, task, output, status, f"fallback:{model}", model,
                     f"deep降级({note})")
        try:
            os.replace(task_file, done_dir / task_file.name)
        except OSError:
            pass
        return

    if ch_cfg.get("manualWake"):
        # 手动唤醒通道（Gemini IDE）：任务留 inbox 待人工处理
        if task_file.name not in emitted:
            emitted.add(task_file.name)
            save_emitted(ch_id, emitted)
            emit_wake(ch_cfg["wakeSentinel"], task, str(task_file))
            log(f"deep {tid} -> inbox pending (manual wake, {ch_cfg['wakeSentinel']})")
        return

    # 自动唤醒通道（Cursor IDE）：认领 + emit 哨兵 → IDE 侧处理
    claimed = claim_deep(task_file, root, emitted) if task_file.parent == (root / "inbox") else task_file
    if not claimed or not claimed.is_file():
        return
    save_emitted(ch_id, emitted)
    emit_wake(ch_cfg["wakeSentinel"], task, str(claimed))
    log(f"deep {tid} -> {ch_cfg['wakeSentinel']} emitted")


def route_task(task_file: Path, ch_cfg: dict, emitted: set[str], ch_id: str) -> None:
    root = channel_root(load_config(), ch_id) if ch_cfg.get("bridgeRoot") else None
    # Determine root from the file path
    for d in (Path(p) for p in [ch_cfg["bridgeRoot"]]):
        if str(task_file).startswith(str(Path(d) if os.path.isabs(d) else VC / d)):
            root = Path(d) if os.path.isabs(d) else VC / d
            break
    if root is None or not root.is_dir():
        return

    try:
        task = json.loads(task_file.read_text(encoding="utf-8"))
    except Exception:
        log(f"bad task {task_file.name}")
        return

    tid = task.get("id") or task_file.stem

    if already_done(root, tid):
        if task_file.is_file():
            (root / "done").mkdir(parents=True, exist_ok=True)
            try:
                os.replace(task_file, root / "done" / task_file.name)
            except OSError:
                pass
        return

    ttype = task.get("taskType", "routine")
    if ttype in DEEP_TYPES:
        route_deep(task_file, root, ch_cfg, emitted, ch_id)
    else:
        route_routine(task_file, root, ch_cfg)


# ──────────────────────────────────────────────────────────────────────────────
# VP 大脑唤醒（from .vp-loop-sentinel.jsonl）
# ──────────────────────────────────────────────────────────────────────────────

def drain_vp_sentinel() -> int:
    """读小脑 sentinel 日志，stdout 打印 AGENT_LOOP_WAKE_vp 唤醒 VP IDE。"""
    if not VP_SENTINEL_LOG.is_file():
        return 0
    st = load_json_simple(VP_LOOP_STATE) or {}
    offset = int(st.get("offset") or 0)
    data = VP_SENTINEL_LOG.read_bytes()
    if offset > len(data):
        offset = 0
    chunk = data[offset:].decode("utf-8", errors="replace")
    lines = [ln for ln in chunk.splitlines() if ln.strip()]
    for line in lines:
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        payload = {
            "reason": row.get("reason"),
            "debate_id": row.get("debate_id"),
            "topic": row.get("topic"),
            "wakeFile": row.get("wakeFile"),
            "prompt": (row.get("prompt") or "")[:300],
            "ts": row.get("ts"),
        }
        print(f"{VP_SENTINEL} " + json.dumps(payload, ensure_ascii=False), flush=True)
    if lines:
        VP_LOOP_STATE.parent.mkdir(parents=True, exist_ok=True)
        VP_LOOP_STATE.write_text(json.dumps({"offset": len(data)}, ensure_ascii=False))
    return len(lines)


def load_json_simple(path: Path) -> dict | None:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


# ──────────────────────────────────────────────────────────────────────────────
# Main loop
# ──────────────────────────────────────────────────────────────────────────────

def main() -> None:
    cfg = load_config()
    STATE_DIR.mkdir(parents=True, exist_ok=True)

    # Pre-init all channel directories
    emitted_states: dict[str, set[str]] = {}
    for ch_id, ch_cfg in cfg.get("channels", {}).items():
        root = Path(ch_cfg["bridgeRoot"]) if os.path.isabs(ch_cfg["bridgeRoot"]) else VC / ch_cfg["bridgeRoot"]
        for sub in ("inbox", "outbox", "done", "processing"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        emitted_states[ch_id] = load_emitted(ch_id)
        log(f"channel {ch_id} ({ch_cfg['label']}) root={root}")

    log(f"bridge up; poll={cfg.get('poll_sec', POLL)}s; channels={list(emitted_states.keys())} + VP loop")

    while True:
        for ch_id, ch_cfg in cfg.get("channels", {}).items():
            root = Path(ch_cfg["bridgeRoot"]) if os.path.isabs(ch_cfg["bridgeRoot"]) else VC / ch_cfg["bridgeRoot"]
            # Scan inbox + processing (processing may have unhandled deep tasks)
            files = scan_inbox(root)
            if (root / "processing").is_dir():
                files.extend(scan_processing(root))
            for tf in files:
                try:
                    route_task(tf, ch_cfg, emitted_states[ch_id], ch_id)
                except Exception as e:
                    log(f"route error {ch_id}/{tf.name}: {e}")
        # VP 大脑唤醒
        n = drain_vp_sentinel()
        if n:
            log(f"vp wake emitted {n} sentinel(s)")
        time.sleep(cfg.get("poll_sec", POLL))


if __name__ == "__main__":
    if "--once" in sys.argv:
        cfg = load_config()
        emitted_states = {}
        for ch_id, ch_cfg in cfg.get("channels", {}).items():
            emitted_states[ch_id] = load_emitted(ch_id)
            root = Path(ch_cfg["bridgeRoot"]) if os.path.isabs(ch_cfg["bridgeRoot"]) else VC / ch_cfg["bridgeRoot"]
            for tf in (list(scan_inbox(root)) + list(scan_processing(root))):
                try:
                    route_task(tf, ch_cfg, emitted_states[ch_id], ch_id)
                except Exception as e:
                    log(f"route error {ch_id}/{tf.name}: {e}")
        log("--once complete")
    else:
        main()
