#!/usr/bin/env python3
"""L5 ag-bridge-router — file-bridge + trigger-plane + VP 哨兵 drain · 0 TOKEN。

架构元素（非 VP 业务）：
  - file-bridge：各 AG inbox → routine headless / deep wake
  - trigger-plane：emit 哨兵唤醒 IDE
  - turn/meeting：由 L5 runtime-adapter.invoke 拥有，本 router 不处理

规范名：ag-bridge-router · 配置真源：data/ag-bridge-config.json
遗留别名：vp-bridge-router.py / vp-bridge-config.json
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
CONFIG_PATH = VC / "data" / "ag-bridge-config.json"
CONFIG_LEGACY = VC / "data" / "vp-bridge-config.json"
STATE_DIR = VC / "data" / "vp-bridge"
SCRIPTS = VC / "scripts"
TOOLS = VC / "tools"

DEEP_TYPES = {
    "deep_review",
    "debate",
    "互搏",
    "market_insight",
    "syseng_inspection",
    "bridge_health",
    "interview",
    "role_interview",
    "meeting",
    "quad-sync",
}
# 开工打卡：必须走 IDE 真实通道，模型用便宜 Auto；禁止 headless 冒充（见 ag-heartbeat-config.json）
IDE_LIGHT_TYPES = {"auto", "heartbeat"}
POLL = int(os.environ.get("VP_BRIDGE_POLL_SEC", "10"))

# VP 大脑唤醒（小脑双轨 loop 桥）
VP_SENTINEL_LOG = VC / "data" / ".vp-loop-sentinel.jsonl"
VP_SENTINEL = "AGENT_LOOP_WAKE_vp"
VP_LOOP_STATE = VC / "data" / ".vp-loop-bridge.state"


# ──────────────────────────────────────────────────────────────────────────────
# Config
# ──────────────────────────────────────────────────────────────────────────────

def load_config() -> dict:
    path = CONFIG_PATH if CONFIG_PATH.is_file() else CONFIG_LEGACY
    return json.loads(path.read_text(encoding="utf-8"))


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


def already_done(root: Path, tid: str, task: dict | None = None) -> bool:
    """访谈看 interview-*.json deliverable；其它看 outbox/<tid>.json。"""
    if task and _is_interview_task(task):
        try:
            from interview_gate_lib import validate_interview_deliverable  # noqa: E402

            ok, _ = validate_interview_deliverable(root, task, channel=root.name)
            return ok
        except Exception:
            pass
    ob = root / "outbox" / f"{tid}.json"
    if ob.is_file() and task and _is_interview_task(task):
        return False
    return ob.is_file()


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


def _is_l5_owned_task(task: dict) -> bool:
    """turn/meeting/四方会 — 由 L5 invoke 拥有，router 不得 headless 抢跑。"""
    ttype = str(task.get("taskType") or "routine")
    if ttype in ("meeting", "quad-sync", "turn"):
        return True
    if task.get("l5Invoke") or task.get("meetingId"):
        return True
    if task.get("room") == "quad-sync":
        return True
    if str(task.get("createdBy") or "") in ("l5_invoke", "moderator", "quad_sync_room"):
        return True
    return False


def _is_interview_task(task: dict) -> bool:
    try:
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        from interview_gate_lib import is_interview_task  # noqa: E402

        return is_interview_task(task)
    except Exception:
        tid = str(task.get("id") or "")
        return tid.startswith("WO-INTERVIEW")


def route_routine(task_file: Path, root: Path, ch_cfg: dict, *, ch_id: str = "", emitted: set[str] | None = None) -> None:
    """处理 routine 任务：headless 执行 → outbox → archive。
    model_hint 字段可覆盖默认 routineModel，例如 "kimi-k2.5"。
    """
    done_dir = root / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    task = json.loads(task_file.read_text(encoding="utf-8"))
    tid = task.get("id") or task_file.stem
    ttype = task.get("taskType", "routine")
    if _is_interview_task(task):
        log(f"BLOCK {tid} interview must use IDE wake, not headless")
        route_deep(task_file, root, ch_cfg, emitted or set(), ch_id or ch_cfg.get("id", "chenfangzhu"))
        return
    if ttype in IDE_LIGHT_TYPES:
        log(f"BLOCK {tid} taskType={ttype} must use IDE wake, not headless")
        route_deep(task_file, root, ch_cfg, emitted or set(), ch_id or ch_cfg.get("id", "chenfangzhu"))
        return
    # 任务级 model_hint 覆盖通道默认；routine 仅支持 headless 可用模型
    model = task.get("model_hint") or ch_cfg.get("routineModel", "grok-4.3")
    cwd = task.get("cwd", "/home/cx/vcompany")
    log(f"routine {tid} -> {model} headless")
    output, status = run_headless(task_file, model, cwd)
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from bridge_meeting_lib import headless_failed  # noqa: E402

    if headless_failed(output, status):
        log(f"routine {tid} headless failed -> ds-fallback ({output[:80]})")
        fb_script = VC / "tools/chenfangzhu/ds-fallback-exec.py"
        if fb_script.is_file():
            subprocess.run(
                [sys.executable, str(fb_script), str(task_file)],
                cwd=str(VC),
                timeout=180,
                check=False,
            )
        if already_done(root, tid, task):
            try:
                os.replace(task_file, done_dir / task_file.name)
            except OSError:
                pass
            log(f"routine {tid} fallback done -> outbox; archived")
            return
        write_outbox(
            root,
            tid,
            task,
            output or "headless failed; ds-fallback also failed",
            "error",
            f"headless:{model}",
            model,
            "headless failed; ds-fallback also failed",
        )
        try:
            os.replace(task_file, done_dir / task_file.name)
        except OSError:
            pass
        log(f"routine {tid} fallback failed -> outbox error; archived")
        return

    write_outbox(
        root,
        tid,
        task,
        output,
        status,
        f"headless:{model}",
        model,
        "headless cursor-agent: subscription, 0 opus token",
    )
    try:
        os.replace(task_file, done_dir / task_file.name)
    except OSError:
        pass
    log(f"routine {tid} done -> outbox; archived")


def _write_bridge_wake(ch_id: str, task: dict, task_file: str) -> None:
    try:
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        from bridge_wake_store import write_wake  # noqa: E402

        write_wake(ch_id, task, task_file)
    except Exception as e:
        log(f"bridge wake write failed {ch_id}: {e}")


def route_deep(task_file: Path, root: Path, ch_cfg: dict, emitted: set[str], ch_id: str) -> None:
    """处理 deep 任务：若 deep 可用则哨兵唤醒，否则降级执行。"""
    done_dir = root / "done"
    done_dir.mkdir(parents=True, exist_ok=True)
    task = json.loads(task_file.read_text(encoding="utf-8"))
    tid = task.get("id") or task_file.stem
    cwd = task.get("cwd", "/home/cx/vcompany")

    if already_done(root, tid, task):
        if task_file.is_file():
            try:
                os.replace(task_file, done_dir / task_file.name)
            except OSError:
                pass
        log(f"deep {tid} deliverable ok -> archived")
        return

    emit_key = f"deep:{tid}"
    if emit_key in emitted:
        return

    if not ch_cfg.get("deepEnabled", True):
        # 降级路径：调 ds-fallback-exec.py 用 DS API 跑
        model = ch_cfg.get("deepFallbackModel", "deepseek-chat")
        note = ch_cfg.get("deepFallbackNote", "deep unavailable")
        fb_script = VC / "tools/chenfangzhu/ds-fallback-exec.py"
        log(f"deep {tid} -> fallback {model} ({note})")
        subprocess.run(
            [sys.executable, str(fb_script), str(task_file)],
            cwd=str(VC), timeout=180, check=False,
        )
        # ds-fallback-exec 自己写 outbox + 归档到 done，这里不需要再写
        return

    if ch_cfg.get("manualWake"):
        # 手动唤醒通道（Gemini IDE）：任务留 inbox 待人工处理 + 发送通知
        if task_file.resolve().as_posix() not in emitted:
            emitted.add(task_file.resolve().as_posix())
            save_emitted(ch_id, emitted)
            emit_wake(ch_cfg["wakeSentinel"], task, str(task_file))
            # 调 exec 脚本拷 prompt 到剪切板
            script = ch_cfg.get("routineScript", "")
            if script:
                sp = VC / script
                if sp.is_file():
                    subprocess.run([sys.executable, str(sp), str(task_file)], timeout=30, check=False)
            log(f"deep {tid} -> inbox pending (manual wake, {ch_cfg['wakeSentinel']})")
        return

    # 自动唤醒通道（Cursor IDE）：认领 + emit 哨兵 + 写 .bridge-wake → IDE hook 处理
    claimed = claim_deep(task_file, root, emitted) if task_file.parent == (root / "inbox") else task_file
    if not claimed or not claimed.is_file():
        return
    emitted.add(emit_key)
    save_emitted(ch_id, emitted)
    emit_wake(ch_cfg["wakeSentinel"], task, str(claimed))
    _write_bridge_wake(ch_id, task, str(claimed))
    log(f"deep {tid} -> {ch_cfg['wakeSentinel']} + .bridge-wake emitted")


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

    if _is_l5_owned_task(task) and not task.get("l5Invoke"):
        log(f"{tid} L5-owned skipped — use runtime-adapter.invoke (moderator)")
        return

    if already_done(root, tid, task):
        if task_file.is_file():
            (root / "done").mkdir(parents=True, exist_ok=True)
            try:
                os.replace(task_file, root / "done" / task_file.name)
            except OSError:
                pass
        return

    ttype = task.get("taskType", "routine")
    if _is_interview_task(task):
        log(f"{tid} interview -> IDE wake (no headless)")
        route_deep(task_file, root, ch_cfg, emitted, ch_id)
        return
    # 通道级统一执行器（如 Gemini pywinauto）：所有 taskType 走同一脚本（含 auto 打卡）
    exec_script = ch_cfg.get("execScript")
    if exec_script:
        sp = VC / exec_script
        log(f"{tid} -> exec {exec_script}")
        subprocess.run(
            [sys.executable, str(sp), str(task_file)],
            cwd=str(VC), timeout=int(ch_cfg.get("execTimeout", 360)), check=False,
        )
        return
    if ttype in IDE_LIGHT_TYPES:
        if not task.get("model_hint"):
            task["model_hint"] = "auto"
            task_file.write_text(json.dumps(task, ensure_ascii=False, indent=2), encoding="utf-8")
        log(f"{tid} -> IDE light auto wake → IDE 会话跑 ping 点灯")
        route_deep(task_file, root, ch_cfg, emitted, ch_id)
    elif ttype in ("meeting", "quad-sync", "turn"):
        if task.get("l5Invoke"):
            return
        log(f"{tid} turn/meeting skipped — use L5 runtime-adapter.invoke (moderator)")
        return
    elif ttype in DEEP_TYPES:
        route_deep(task_file, root, ch_cfg, emitted, ch_id)
    else:
        routemethod = ch_cfg.get("routineExec", "headless_cursor_agent")
        if routemethod == "exec_script":
            script = VC / ch_cfg.get("routineScript", "")
            log(f"{tid} -> exec {script}")
            subprocess.run([sys.executable, str(script), task_file], cwd=str(VC), timeout=180, check=False)
        else:
            route_routine(task_file, root, ch_cfg, ch_id=ch_id, emitted=emitted)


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
    try:
        if str(SCRIPTS) not in sys.path:
            sys.path.insert(0, str(SCRIPTS))
        from bridge_daemon_lib import ensure_boot_stack  # noqa: E402

        ensure_boot_stack()
        log("boot stack ensured (router+loops+hooks)")
    except Exception as e:
        log(f"boot stack warn: {e}")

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
    tick_n = 0

    while True:
        tick_n += 1
        try:
            if str(SCRIPTS) not in sys.path:
                sys.path.insert(0, str(SCRIPTS))
            from interview_gate_lib import sweep_channel, sweep_openclaw_interviews  # noqa: E402

            for ch_id in emitted_states:
                for act in sweep_channel(ch_id):
                    if act.get("action") in ("requeued", "enqueued"):
                        log(f"interview_gate {ch_id}/{act.get('taskId')}: {act.get('reason')}")
            for act in sweep_openclaw_interviews():
                if act.get("action") in ("redispatched", "enqueued"):
                    log(f"interview_gate openclaw/{act.get('memberId')}: {act.get('reason')}")
        except Exception as e:
            log(f"interview_gate sweep error: {e}")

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
        # 问题单 MVP：0-token outbox 扫描 → 登记 → PO/bridge 分派
        try:
            if str(SCRIPTS) not in sys.path:
                sys.path.insert(0, str(SCRIPTS))
            from issue_flow import tick as issue_tick  # noqa: E402

            issue_tick()
        except Exception as e:
            log(f"issue_flow tick error: {e}")
        # 陈方柱小脑自演进自省臂（0-token Observe→Evaluate→Propose；apply=VP 门禁）
        try:
            if str(TOOLS / "chenfangzhu") not in sys.path:
                sys.path.insert(0, str(TOOLS / "chenfangzhu"))
            import importlib

            cfz_se = importlib.import_module("cfz-self-evolve") if "cfz-self-evolve" not in sys.modules \
                else sys.modules["cfz-self-evolve"]
            res = cfz_se.tick()
            if res.get("new_todos") or res.get("proposals"):
                log(f"cfz-self-evolve: todos={res.get('new_todos')} proposals={res.get('proposals')}")
        except Exception as e:
            log(f"cfz-self-evolve tick error: {e}")
        try:
            if str(SCRIPTS) not in sys.path:
                sys.path.insert(0, str(SCRIPTS))
            from flow_runner import tick_flow, load_json as fr_load, run_path  # noqa: E402

            for fid in ("tb-001-pilot",):
                rp = run_path(fid)
                run = fr_load(rp)
                if run and run.get("status") in ("running", None):
                    res = tick_flow(fid)
                    if res.get("action") in ("dispatched", "completed"):
                        log(f"flow {fid}: {res.get('action')} step={res.get('stepId')}")
        except Exception as e:
            log(f"flow_runner tick error: {e}")
        # 桥接 loop 轨：hook 短链耗尽后周期性 rearm wake（0-token）
        try:
            if str(SCRIPTS) not in sys.path:
                sys.path.insert(0, str(SCRIPTS))
            from bridge_loop_lib import tick_all  # noqa: E402

            for res in tick_all(emit_stdout=False):
                if res.get("action") == "rearmed":
                    log(f"loop rearm {res.get('channel')} task={res.get('taskId')}")
        except Exception as e:
            log(f"bridge_loop tick error: {e}")
        if tick_n % 30 == 0:
            try:
                hc = SCRIPTS / "team-channel-health.py"
                if hc.is_file():
                    subprocess.run(
                        [sys.executable, str(hc)],
                        cwd=str(VC),
                        capture_output=True,
                        timeout=90,
                        check=False,
                    )
            except (subprocess.TimeoutExpired, OSError) as e:
                log(f"team-channel-health error: {e}")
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
