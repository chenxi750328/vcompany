#!/usr/bin/env python3
"""陈方柱 0-token 路由/监听器。

轮询 inbox（纯 python，不调 LLM => 空闲 0 token）：
  - taskType=routine  -> 直接调 headless 执行器（grok 等，0 opus token），归档到 done
  - taskType in DEEP  -> emit 哨兵 AGENT_LOOP_WAKE_chenfangzhu，唤醒常驻 opus IDE 会话处理

opus 仅在 deep 任务到达时被唤醒一次 => opus 成本 = O(deep 任务数)，非 O(时间)。
restart 去重：outbox 已有结果 / processing 已认领 / emitted 持久化则跳过。
"""
from __future__ import annotations

import glob
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path("/home/cx/vcompany/data/chenfangzhu")
INBOX = ROOT / "inbox"
DONE = ROOT / "done"
OUTBOX = ROOT / "outbox"
PROCESSING = ROOT / "processing"
STATE_FILE = ROOT / ".router-emitted.json"
TOOLS = Path("/home/cx/vcompany/tools/chenfangzhu")
EXEC = TOOLS / "chenfangzhu-exec.py"
DEEP_TYPES = {"deep_review", "debate", "互搏"}
POLL = int(os.environ.get("CFZ_POLL_SEC", "15"))
OPUS_UNAVAILABLE = os.environ.get("CFZ_OPUS_UNAVAILABLE", "").lower() in ("1", "true", "yes")
LINGYA_FALLBACK_DIR = ROOT / "lingya-fallback"


def log(msg: str) -> None:
    ts = datetime.now().astimezone().strftime("%H:%M:%S")
    print(f"[{ts}] [router] {msg}", flush=True)


def load_emitted() -> set[str]:
    if not STATE_FILE.is_file():
        return set()
    try:
        data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return set(data.get("emitted", []))
    except json.JSONDecodeError:
        return set()


def save_emitted(emitted: set[str]) -> None:
    STATE_FILE.write_text(
        json.dumps({"emitted": sorted(emitted), "ts": datetime.now().astimezone().isoformat()},
                   ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def already_done(tid: str) -> bool:
    return (OUTBOX / f"{tid}.json").is_file()


def emit_wake(task: dict, task_file: str) -> None:
    payload = {
        "id": task.get("id"),
        "taskType": task.get("taskType"),
        "prompt": (task.get("prompt") or "")[:200],
        "taskfile": task_file,
    }
    print("AGENT_LOOP_WAKE_chenfangzhu " + json.dumps(payload, ensure_ascii=False), flush=True)


def claim_deep(task_file: Path, emitted: set[str]) -> Path | None:
    """inbox -> processing 原子认领，防重启重发哨兵。"""
    PROCESSING.mkdir(parents=True, exist_ok=True)
    dest = PROCESSING / task_file.name
    key = str(task_file.resolve())
    if key in emitted or dest.is_file():
        return dest if dest.is_file() else None
    try:
        os.replace(task_file, dest)
        emitted.add(key)
        save_emitted(emitted)
        return dest
    except OSError as e:
        log(f"claim failed {task_file.name}: {e}")
        return None


def route(task_file: str, emitted: set[str]) -> None:
    tf = Path(task_file)
    try:
        task = json.loads(tf.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        log(f"bad task {tf.name}: {e}")
        return
    tid = task.get("id") or tf.stem
    if already_done(tid):
        log(f"{tid} already has result, skip")
        if tf.is_file():
            DONE.mkdir(parents=True, exist_ok=True)
            try:
                os.replace(tf, DONE / tf.name)
            except OSError:
                pass
        return
    ttype = task.get("taskType", "routine")
    if ttype in DEEP_TYPES:
        if OPUS_UNAVAILABLE:
            if task.get("fallback_to_lingya"):
                LINGYA_FALLBACK_DIR.mkdir(parents=True, exist_ok=True)
                lingya_dest = LINGYA_FALLBACK_DIR / tf.name
                os.replace(tf, lingya_dest)
                log(f"opus unavailable + fallback_to_lingya -> {tid} queued to lingya-fallback/ (manual dispatch via OpenClaw chenfangxian)")
                return
            model = "grok-4.3"
            log(f"opus unavailable -> deep {tid} downgraded to headless:{model}")
            try:
                subprocess.run([sys.executable, str(EXEC), str(tf)],
                               env={**os.environ, "CFZ_EXEC_MODEL": model},
                               timeout=POLL + 320, check=False)
                DONE.mkdir(parents=True, exist_ok=True)
                os.replace(tf, DONE / tf.name)
                log(f"deep {tid} (downgraded headless:{model}) done")
            except Exception as e:  # noqa: BLE001
                log(f"deep {tid} downgrade failed: {e}")
            return
        claimed = claim_deep(tf, emitted) if tf.parent == INBOX else tf
        if not claimed or not claimed.is_file():
            return
        emit_wake(task, str(claimed))
        log(f"deep task {tid} ({ttype}) -> opus wake emitted")
    else:
        log(f"routine task {tid} -> headless")
        try:
            subprocess.run([sys.executable, str(EXEC), str(tf)], timeout=POLL + 320, check=False)
            DONE.mkdir(parents=True, exist_ok=True)
            os.replace(tf, DONE / tf.name)
            log(f"routine task {tid} done -> outbox; archived")
        except Exception as e:  # noqa: BLE001
            log(f"routine task {tid} failed: {e}")


def scan_dirs() -> list[Path]:
    files: list[Path] = []
    for d in (INBOX, PROCESSING):
        if d.is_dir():
            files.extend(sorted(d.glob("*.json")))
    return files


def main() -> None:
    for d in (INBOX, DONE, OUTBOX, PROCESSING):
        d.mkdir(parents=True, exist_ok=True)
    emitted = load_emitted()
    log(f"陈方柱 router up; poll={POLL}s; inbox={INBOX}")
    while True:
        for tf in scan_dirs():
            route(str(tf), emitted)
        time.sleep(POLL)


if __name__ == "__main__":
    if "--once" in sys.argv:
        emitted = load_emitted()
        for tf in scan_dirs():
            route(str(tf), emitted)
    else:
        main()
