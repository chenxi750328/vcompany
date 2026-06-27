#!/usr/bin/env python3
"""桥接后台守护 — 由 sessionStart hook 自动拉起，无需人工敲命令。"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

VC = Path("/home/cx/vcompany")
SCRIPTS = VC / "scripts"
HOOK_DIR = Path("/home/cx/.cursor/hooks")
HOOK_SRC = VC / ".cursor" / "hooks.json"


def _pid_path(name: str) -> Path:
    return VC / "data" / f".{name}.pid"


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _read_pid(path: Path) -> int | None:
    if not path.is_file():
        return None
    try:
        return int(path.read_text(encoding="utf-8").strip())
    except ValueError:
        return None


def ensure_loop_running(channel: str) -> dict:
    """检测 bridge loop；须在 IDE 后台 shell 启动（notify_on_output 绑定），禁止日志重定向后台起。"""
    pidf = _pid_path(f"bridge-loop-{channel}")
    old = _read_pid(pidf)
    if old and _pid_alive(old):
        return {"started": False, "pid": old, "channel": channel}

    try:
        r = subprocess.run(
            ["pgrep", "-f", f"python3.*bridge-loop-bridge.py.*{channel}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.stdout.strip():
            pid = int(r.stdout.strip().split()[0])
            pidf.parent.mkdir(parents=True, exist_ok=True)
            pidf.write_text(str(pid), encoding="utf-8")
            return {"started": False, "pid": pid, "note": "pgrep", "channel": channel}
    except (subprocess.TimeoutExpired, ValueError, IndexError):
        pass

    return {
        "started": False,
        "pid": None,
        "channel": channel,
        "hint": (
            f"在 Cursor 后台 shell 跑 python3 scripts/bridge-loop-bridge.py {channel}"
            "（stdout 须在 IDE 终端，勿重定向到 /tmp 日志；配合 notify_on_output）"
        ),
    }


def ensure_router_running() -> dict:
    """若 vp-bridge-router 未跑，后台拉起（0-token 轮询 + loop tick）。"""
    pidf = _pid_path("bridge-router")
    old = _read_pid(pidf)
    if old and _pid_alive(old):
        return {"started": False, "pid": old}

    # 也认正在跑的 router（可能无 pidfile）
    try:
        r = subprocess.run(
            ["pgrep", "-f", "python3.*vp-bridge-router.py"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.stdout.strip():
            pid = int(r.stdout.strip().split()[0])
            pidf.write_text(str(pid), encoding="utf-8")
            return {"started": False, "pid": pid, "note": "pgrep"}
    except (subprocess.TimeoutExpired, ValueError, IndexError):
        pass

    log_path = Path("/tmp/bridge-router.log")
    router = VC / "tools" / "chenfangzhu" / "vp-bridge-router.py"
    with log_path.open("a", encoding="utf-8") as logf:
        proc = subprocess.Popen(
            [sys.executable, str(router)],
            cwd=str(VC),
            stdout=logf,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    pidf.parent.mkdir(parents=True, exist_ok=True)
    pidf.write_text(str(proc.pid), encoding="utf-8")
    return {"started": True, "pid": proc.pid, "log": str(log_path)}


def ensure_hooks_synced() -> dict:
    """每次 sessionStart / router 启动自动同步 hook，无需人装、无需重启说明。"""
    install = SCRIPTS / "install-vp-cursor-hooks.sh"
    if install.is_file():
        try:
            subprocess.run(["bash", str(install)], capture_output=True, text=True, timeout=30, check=False)
            return {"synced": True, "via": "install-script"}
        except subprocess.TimeoutExpired:
            pass
    HOOK_DIR.mkdir(parents=True, exist_ok=True)
    for name in ("vp-cursor-wake.py", "bridge-cursor-wake.py", "pm-cursor-wake.py", "vp_brain_prompts.py"):
        src = SCRIPTS / name
        if src.is_file():
            dst = HOOK_DIR / name
            if not dst.exists() or src.stat().st_mtime > dst.stat().st_mtime:
                dst.write_bytes(src.read_bytes())
                dst.chmod(0o755)
    if HOOK_SRC.is_file():
        import shutil

        shutil.copy2(HOOK_SRC, Path("/home/cx/.cursor/hooks.json"))
    return {"synced": True, "via": "copy"}


def _detect_loop_pid(script_name: str, pid_name: str) -> dict:
    """只检测 loop 进程；禁止后台起日志版（IDE notify 收不到哨兵）。"""
    pidf = _pid_path(pid_name)
    old = _read_pid(pidf)
    if old and _pid_alive(old):
        return {"started": False, "pid": old, "channel": pid_name}

    try:
        r = subprocess.run(
            ["pgrep", "-f", f"python3.*{script_name}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if r.stdout.strip():
            pid = int(r.stdout.strip().split()[0])
            pidf.parent.mkdir(parents=True, exist_ok=True)
            pidf.write_text(str(pid), encoding="utf-8")
            return {"started": False, "pid": pid, "note": "pgrep", "channel": pid_name}
    except (subprocess.TimeoutExpired, ValueError, IndexError):
        pass

    return {
        "started": False,
        "pid": None,
        "channel": pid_name,
        "hint": f"在 Cursor 后台 shell 跑 python3 scripts/{script_name}（勿重定向到 /tmp 日志）",
    }


def ensure_vp_loop_running() -> dict:
    return _detect_loop_pid("vp-loop-bridge.py", "vp-loop-bridge")


def ensure_pm_loop_running() -> dict:
    return _detect_loop_pid("pm-loop-bridge.py", "pm-loop-bridge")


def ensure_boot_stack() -> dict:
    """机器级自启：router + bridge loop；VP/PM loop 仅检测（须在 IDE 后台 shell 绑定 notify）。"""
    from bridge_wake_store import BRIDGE_CHANNELS  # noqa: E402

    hooks = ensure_hooks_synced()
    router = ensure_router_running()
    loops = {ch: ensure_loop_running(ch) for ch in BRIDGE_CHANNELS}
    pm_loop = ensure_pm_loop_running()
    vp_loop = ensure_vp_loop_running()
    _try_systemd_autostart()
    return {"hooks": hooks, "router": router, "loops": loops, "pm_loop": pm_loop, "vp_loop": vp_loop}


def _try_systemd_autostart() -> None:
    """WSL 有 systemd 时启用 user service（幂等）。"""
    unit = VC / "scripts" / "vcompany-bridge.service"
    user_dir = Path.home() / ".config" / "systemd" / "user"
    if not unit.is_file():
        return
    try:
        user_dir.mkdir(parents=True, exist_ok=True)
        dest = user_dir / "vcompany-bridge.service"
        if not dest.exists() or unit.read_text() != dest.read_text():
            dest.write_text(unit.read_text(encoding="utf-8"), encoding="utf-8")
        subprocess.run(
            ["systemctl", "--user", "daemon-reload"],
            capture_output=True,
            timeout=10,
            check=False,
        )
        subprocess.run(
            ["systemctl", "--user", "enable", "--now", "vcompany-bridge.service"],
            capture_output=True,
            timeout=15,
            check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        pass


def ensure_bridge_stack(channel: str) -> dict:
    """sessionStart 调用：焦点 + router + loop 全自动。"""
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    from bridge_wake_store import save_json_atomic  # noqa: E402
    from datetime import datetime

    focus = VC / "data" / ".bridge-ide-focus.json"
    save_json_atomic(
        focus,
        {
            "channel": channel,
            "ts": datetime.now().astimezone().isoformat(),
            "source": "hook_sessionStart",
        },
    )
    boot = ensure_boot_stack()
    return {
        "channel": channel,
        **boot,
        "loop": boot.get("loops", {}).get(channel) or ensure_loop_running(channel),
    }
