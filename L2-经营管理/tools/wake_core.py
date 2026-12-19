#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wake_core.py — 小脑唤醒执行闭环 · 共享判定逻辑（机械判据，零 LLM）

设计真源：docs/02-org/小脑唤醒执行闭环设计_V1.md（V1.5，§3.3 回执信封 / §3.3.2 wake_expect /
§3.3.3 verdict / §3.4 时间戳收口 / §3.5 升级链 / §3.6 去重修正 / §3.7 wake-status / §3.9 全量上线）。

职责（供 tools/cerebellum.py 与 tools/task-update.py 共用，避免判定逻辑分叉）：
  - load_config()          读 config/wake.json（可用 WAKE_CONFIG 指向沙箱，供自测）
  - phase(cfg, now)        off | soft | hard（时间切分 + 软硬拦）
  - is_exempt(row, cfg)    免回执白名单
  - load_expect(row)       wake_expect 或默认期望
  - gen_wake_id(task_id)   W-<ts>-<short>（幂等键）
  - sha256_file(path)      产物指纹（小脑重算比对）
  - find_receipt(wake_id)  按 wake_id 取最新回执（唤醒幂等键）
  - verify_receipt(...)    机械算 verdict：executed / partial / fake / overdue
  - load/save_status()     wake-status.json（每事务一行，原子写）
  - record_wake/close_wake/bump_streak  唤醒生命周期
  - append_violation()     软拦阶段缺回执 → wake-violations.jsonl
  - check_close(...)       task-update 关闭门禁：OK / EXEMPT / OFF / SOFT_LOGGED / RECEIPT_REQUIRED

红线：
  - 判定权在小脑：verdict 由本模块机械算，AG 自报 status 仅作线索，冲突以 verdict 为准。
  - last_executed_epoch 唯一写者是小脑（verdict==executed 后），经 close_wake() 写入 wake-status.json。
  - 只追加回执/违规日志，不改历史行。
  - 不写 /home/cx/vcompany。
"""

import json
import os
import time
import hashlib
from datetime import datetime, timezone, timedelta

ROOT = "/home/cx/dptest"
CST = timezone(timedelta(hours=8))

# 生产=原路径；自测可经 WAKE_CONFIG 指向沙箱配置（不设置时行为完全不变，向后兼容）
CONFIG_PATH = os.environ.get("WAKE_CONFIG") or os.path.join(ROOT, "config", "wake.json")

# 默认期望（任务未声明 wake_expect 也校验，设计 §3.3.2）
DEFAULT_EXPECT = {
    "must_actions": ["read"],
    "must_touch": [],          # [{path, min_lines_added}]
    "must_not": ["skipped"],
    "timeout_min": 120,
}

DEFAULT_CONFIG = {
    "enabled": False,
    "effective_from": None,      # T0（ISO）
    "soft_period_hours": 24,
    "exempt": ["canceled"],
    "receipt_path": "reports/wake-receipts.jsonl",
    "status_path": "reports/wake-status.json",
    "violations_path": "reports/wake-violations.jsonl",
    "artifacts_dir": "reports/wake-artifacts",
    "escalate_min_streak": 2,
}


# ---------------- 基础工具 ----------------

def now_iso():
    return datetime.now(CST).strftime("%Y-%m-%dT%H:%M:%S+08:00")


def _resolve(path):
    return path if os.path.isabs(path) else os.path.join(ROOT, path)


def _parse_iso(s):
    if not s:
        return None
    try:
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------- 配置 / 阶段 ----------------

def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return cfg


def is_enabled(cfg):
    return bool(cfg.get("enabled", False))


def phase(cfg, now=None):
    """时间切分 + 软硬拦（设计 §3.9(2)）。
    off  = enabled=false（一开关回滚，停校验，观察模式）
    soft = now < T0+24h（含 T0 前；缺回执只记录+告警，动作照常）
    hard = now >= T0+24h（缺回执 → 拒绝，RECEIPT_REQUIRED）
    """
    if not is_enabled(cfg):
        return "off"
    now = now if now is not None else time.time()
    t0 = _parse_iso(cfg.get("effective_from"))
    if t0 is None:
        return "hard"  # enabled 但无 T0 → 保守判硬
    soft_until = t0 + float(cfg.get("soft_period_hours", 24)) * 3600
    return "soft" if now < soft_until else "hard"


def is_exempt(task_row, cfg):
    """免回执白名单：status 或 sub_type/channel 命中 exempt 即免（设计 §3.9 exempt）。"""
    if not task_row:
        return False
    exempt = cfg.get("exempt") or []
    if not exempt:
        return False
    status = (task_row.get("status") or "")
    sub = (task_row.get("sub_type") or "")
    channel = (task_row.get("channel") or "")
    for e in exempt:
        if e in (status, sub, channel):
            return True
    return False


def load_expect(task_row):
    """任务侧 wake_expect，未声明用默认（设计 §3.3.2）。"""
    we = (task_row or {}).get("wake_expect")
    out = dict(DEFAULT_EXPECT)
    if isinstance(we, dict):
        out.update(we)
    # 兜底：must_actions 至少一项
    if not out.get("must_actions"):
        out["must_actions"] = ["read"]
    return out


def gen_wake_id(task_id, now=None):
    """wake_id = 唤醒幂等键（设计 §3.6）：W-<ts>-<task短码>。同 wake_id 只发一次。"""
    now = now if now is not None else time.time()
    ts = datetime.fromtimestamp(now, CST).strftime("%Y%m%dT%H%M%S")
    short = task_id.split("-")[-1] if "-" in task_id else task_id
    return "W-%s-%s" % (ts, short)


# ---------------- 回执 ----------------

def receipt_path(cfg):
    return _resolve(cfg.get("receipt_path") or DEFAULT_CONFIG["receipt_path"])


def find_receipt(wake_id, cfg):
    """按 wake_id 取最新一条回执（唤醒幂等键，append-only，末条生效）。"""
    path = receipt_path(cfg)
    if not os.path.exists(path):
        return None
    best = None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                if d.get("wake_id") == wake_id:
                    best = d
    except Exception:
        return best
    return best


def verify_receipt(receipt, expect):
    """机械算 verdict（设计 §3.3.3 + W2 细化）。AG 自报 status 仅作线索，冲突以 verdict 为准。
    返回 (verdict, problems)，判据优先级：
      overdue   窗口内无回执 ∨ actions 为空（只更新 ts/没干活 = 没执行，W2）
      fake      status 命中 must_not/skipped ∨ must_touch 文件缺失 ∨ sha256 不符 ∨ lines_added=0（有动作但证据假）
      partial   部分成立（缺 must_action / lines_added 低于阈值 / must_touch 未列 artifacts）
      executed  全部成立（status≠skipped ∧ |actions|≥1 ∧ must_actions 全出现 ∧ must_touch sha 一致 ∧ lines_added≥阈值）
    """
    if receipt is None:
        return "overdue", ["no receipt"]

    actions = receipt.get("actions") or []
    status = (receipt.get("status") or "").strip()
    must_not = expect.get("must_not") or []

    # W2：actions 为空 = 没有执行（只更新 ts 不算执行）→ overdue，epoch 不动
    if len(actions) == 0:
        return "overdue", ["actions 为空（无执行）"]
    # status 命中 must_not/skipped = 想规避执行 → fake
    if status in must_not or status == "skipped":
        return "fake", ["status=%s 命中 must_not/skipped" % status]

    critical = []
    problems = []
    # must_actions 全出现
    action_types = set()
    for a in actions:
        if isinstance(a, dict) and a.get("t"):
            action_types.add(a["t"])
    for ma in (expect.get("must_actions") or []):
        if ma not in action_types:
            problems.append("缺 must_action: %s" % ma)

    # must_touch：sha256 与磁盘一致 + lines_added
    artifacts = receipt.get("artifacts") or []
    deltas = receipt.get("deltas") or []
    for mt in (expect.get("must_touch") or []):
        if not isinstance(mt, dict):
            continue
        path = mt.get("path")
        if not path:
            continue
        full = _resolve(path)
        if not os.path.exists(full):
            critical.append("must_touch 文件不存在: %s" % path)
            continue
        disk_sha = sha256_file(full)
        art = next((a for a in artifacts if isinstance(a, dict) and a.get("path") == path), None)
        if art is None:
            problems.append("must_touch 未出现在 artifacts: %s" % path)
        elif art.get("sha256") and art["sha256"] != disk_sha:
            critical.append("sha256 不符: %s" % path)
        min_added = mt.get("min_lines_added") or 0
        if min_added:
            delta = next((d for d in deltas if isinstance(d, dict) and d.get("path") == path), None)
            lines_added = (delta or {}).get("lines_added") or 0
            if lines_added == 0:
                critical.append("lines_added=0: %s" % path)
            elif lines_added < min_added:
                problems.append("lines_added<%d: %s" % (min_added, path))

    if critical:
        return "fake", problems + critical
    if problems:
        return "partial", problems
    return "executed", []


def validate_envelope(receipt):
    """回执信封 wake-receipt/v1 结构校验（12 固定字段，设计 §3.3.1）。
    返回 problems 列表（空=合规）。禁单任务私增顶层字段（加字段=升 v）。"""
    problems = []
    if not isinstance(receipt, dict):
        return ["not a dict"]
    if receipt.get("v") != 1:
        problems.append("v 必须为 1")
    for field in ["wake_id", "task_id", "task_type", "by", "ts", "duration_ms",
                  "status", "actions", "artifacts", "deltas", "notes"]:
        if field not in receipt:
            problems.append("缺字段: %s" % field)
    if receipt.get("status") not in ("executed", "partial", "failed", "skipped"):
        problems.append("status 非法: %s" % receipt.get("status"))
    notes = receipt.get("notes")
    if notes is not None and not isinstance(notes, str) and len(str(notes)) > 200:
        problems.append("notes 超 200 字")
    return problems


# ---------------- wake-status（每事务一行） ----------------

def status_path(cfg):
    return _resolve(cfg.get("status_path") or DEFAULT_CONFIG["status_path"])


def load_status(cfg):
    path = status_path(cfg)
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_status(status, cfg):
    path = status_path(cfg)
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except Exception:
        pass


def _mutate_status(task_id, updates, cfg):
    status = load_status(cfg)
    entry = status.get(task_id, {})
    entry["task_id"] = task_id
    entry.update(updates)
    entry["last_update"] = now_iso()
    status[task_id] = entry
    save_status(status, cfg)
    return entry


def record_wake(task_id, trigger, cfg, now=None):
    """登记一次唤醒（设计 §3.7）。返回 (wake_id, was_new)。
    同 task 已有未收口的唤醒则复用其 wake_id（幂等，不重发、不刷 streak）；否则新开 wake_id。"""
    status = load_status(cfg)
    entry = status.get(task_id, {})
    state = entry.get("state")
    if state in ("awakened", "overdue", "partial", "fake") and entry.get("wake_id"):
        # 未收口 → 复用（幂等）
        return entry["wake_id"], False
    wake_id = gen_wake_id(task_id, now)
    _mutate_status(task_id, {
        "wake_id": wake_id,
        "wake_at": now_iso(),
        "wake_epoch": now if now is not None else time.time(),
        "trigger": trigger,
        "streak": 0,
        "state": "awakened",
        "escalated": False,
        "last_receipt": None,
        "last_verdict": None,
    }, cfg)
    return wake_id, True


def close_wake(task_id, receipt, verdict, cfg, now=None):
    """收口：verdict==executed → 推进 last_executed_epoch（小脑唯一写者）+ streak 归零。
    否则 streak+1（未收口，等待重发/升级）。返回更新后的 entry。
    now 可注入（自测确定性）；缺省取 time.time()。"""
    updates = {"last_receipt": receipt, "last_verdict": verdict}
    if verdict == "executed":
        updates.update({
            "state": "executed",
            "streak": 0,
            "last_executed_epoch": int(now if now is not None else time.time()),
            "closed_at": now_iso(),
            # TSK-DEL-0409：回执闭环后升级标记必须复位。
            # 否则 escalated 永为 True ⇒ should_escalate 恒 False、commit_delivered_wakes 直接 continue
            # ⇒ 这张单此后再也不会被唤醒（实测 TSK-GRV-181839 就是这个形态）。
            "escalated": False,
            "escalation_skipped": None,
        })
    else:
        entry = load_status(cfg).get(task_id, {})
        streak = int(entry.get("streak") or 0) + 1
        updates.update({
            "state": verdict if verdict in ("partial", "fake", "overdue") else "awakened",
            "streak": streak,
        })
    return _mutate_status(task_id, updates, cfg)


def bump_streak(task_id, cfg, now=None):
    """重发计数 +1，并记下本次重发时刻。退避用这个时刻，不用 wake_epoch。now 可注入。"""
    entry = load_status(cfg).get(task_id, {})
    streak = int(entry.get("streak") or 0) + 1
    return _mutate_status(task_id, {
        "streak": streak,
        "state": entry.get("state", "awakened"),
        "last_resend_epoch": now if now is not None else time.time(),
    }, cfg)


def note_verification(task_id, receipt, verdict, cfg):
    """记录最近一次回执校验结果（审计用，设计 §3.7 last_receipt/last_verdict）。
    不推进 streak、不改 epoch —— 仅落最近回执 + verdict；state 同步为非收口 verdict。"""
    updates = {"last_receipt": receipt, "last_verdict": verdict}
    if verdict in ("partial", "fake", "overdue"):
        updates["state"] = verdict
    if verdict in ("executed", "ok", "verified", "closed"):
        updates["state"] = "executed" if verdict == "executed" else updates.get("state", "executed")
        updates["escalated"] = False      # TSK-DEL-0409：闭环即复位升级标记
    return _mutate_status(task_id, updates, cfg)


def should_escalate(task_id, cfg):
    """升级链（设计 §3.5）：streak >= escalate_min_streak 且未上台 → 需上台 1 条（同 task 去重）。"""
    entry = load_status(cfg).get(task_id, {})
    if entry.get("escalated"):
        return False
    return int(entry.get("streak") or 0) >= int(cfg.get("escalate_min_streak") or 2)


def mark_escalated(task_id, cfg):
    return _mutate_status(task_id, {"escalated": True, "escalation_skipped": None}, cfg)


def mark_escalation_skipped(task_id, gate, cfg):
    """TSK-DEL-0451：不升级（terminal / bug 分流）也要停止重发，但必须与“已上台”分开记账。

    escalated=True 只表示“本任务不再重发/重试”；escalation_skipped 记录原因，
    审计以 escalation_skipped 判定“没有产生台面卡”。close_wake 会一并复位。
    """
    return _mutate_status(task_id, {
        "escalated": True,
        "escalation_skipped": {
            "at": now_iso(),
            "action": (gate or {}).get("action"),
            "reason": (gate or {}).get("reason"),
            "detail": (gate or {}).get("detail") or (gate or {}).get("bug_reason") or "",
            "kind": (gate or {}).get("kind") or "ruling",
        },
    }, cfg)


# ---------------- 软拦违规记录 ----------------

def violations_path(cfg):
    return _resolve(cfg.get("violations_path") or DEFAULT_CONFIG["violations_path"])


def append_violation(task_id, reason, phase, cfg):
    path = violations_path(cfg)
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({
            "ts": now_iso(),
            "task_id": task_id,
            "reason": reason,
            "phase": phase,
        }, ensure_ascii=False) + "\n")


# ---------------- 关闭门禁（task-update 用） ----------------

def check_close(task_row, receipt_id, cfg):
    """关闭门禁（设计 §3.4/§3.9）。返回 (ok, code, detail)。
      ok=True  : code ∈ {OFF, EXEMPT, SOFT_LOGGED, OK}（放行；SOFT_LOGGED 已记录违规）
      ok=False : code=RECEIPT_REQUIRED（硬拦，拒绝）
    receipt_id = 证明本次执行的回执 wake_id。
    """
    ph = phase(cfg)
    if ph == "off":
        return True, "OFF", "enabled=false（观察模式），放行"
    if is_exempt(task_row, cfg):
        return True, "EXEMPT", "命中免回执白名单"

    receipt = find_receipt(receipt_id, cfg) if receipt_id else None
    if receipt is None:
        if ph == "soft":
            append_violation((task_row or {}).get("id", "?"), "close 无回执(receipt_id=%s)" % receipt_id, ph, cfg)
            return True, "SOFT_LOGGED", "软拦：缺回执已记录+告警，动作照常（%s 后转硬拦）" % "T0+24h"
        return False, "RECEIPT_REQUIRED", "硬拦：closed/verified 必须携带有效回执 wake_id"

    expect = load_expect(task_row)
    verdict, problems = verify_receipt(receipt, expect)
    if verdict != "executed":
        if ph == "soft":
            append_violation((task_row or {}).get("id", "?"), "close 回执 verdict=%s (%s)" % (verdict, "; ".join(problems) or "ok"), ph, cfg)
            return True, "SOFT_LOGGED", "软拦：回执 verdict=%s 已记录，动作照常" % verdict
        return False, "RECEIPT_REQUIRED", "硬拦：回执 verdict=%s（需 executed）。%s" % (verdict, "; ".join(problems) or "")
    return True, "OK", "回执有效（verdict=executed）"


def get_last_exec_epoch(task_id, task_row, cfg):
    """last_executed_epoch 权威值：wake-status（小脑写）优先，回退 registry。"""
    entry = load_status(cfg).get(task_id, {})
    if entry.get("last_executed_epoch"):
        return entry["last_executed_epoch"]
    return (task_row or {}).get("last_executed_epoch")


def selftest():
    """最小自检：phase 切分 + verdict 四类 + close 门禁软硬。供 `python3 tools/wake_core.py --selftest`。"""
    import tempfile, shutil
    tmp = tempfile.mkdtemp(prefix="wake-selftest-")
    try:
        # 沙箱配置（硬拦）
        hard_cfg = dict(DEFAULT_CONFIG)
        hard_cfg.update({
            "enabled": True, "effective_from": "2026-01-01T00:00:00+08:00",
            "soft_period_hours": 24, "exempt": ["canceled"],
            "receipt_path": "reports/wake-receipts.jsonl", "status_path": "reports/wake-status.json",
            "violations_path": "reports/wake-violations.jsonl",
        })
        # 用临时目录承载文件
        for p in ["reports/wake-receipts.jsonl", "reports/wake-status.json", "reports/wake-violations.jsonl"]:
            full = os.path.join(tmp, p)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            open(full, "a").close()
        hard_cfg["receipt_path"] = os.path.join(tmp, "reports/wake-receipts.jsonl")
        hard_cfg["status_path"] = os.path.join(tmp, "reports/wake-status.json")
        hard_cfg["violations_path"] = os.path.join(tmp, "reports/wake-violations.jsonl")

        # 1) phase：T0 远早于现在 → hard
        assert phase(hard_cfg, now=time.time()) == "hard", "phase should be hard"
        # enabled=false → off
        off_cfg = dict(hard_cfg); off_cfg["enabled"] = False
        assert phase(off_cfg) == "off", "phase should be off"

        # 2) verdict：overdue（无回执）
        exp = dict(DEFAULT_EXPECT)
        v, _ = verify_receipt(None, exp)
        assert v == "overdue", v
        # W2：actions 空（只更新 ts 不算执行）→ overdue
        v, _ = verify_receipt({"status": "executed", "actions": []}, exp)
        assert v == "overdue", v
        # fake（status skipped 且有 actions = 想规避执行）
        v, _ = verify_receipt({"status": "skipped", "actions": [{"t": "read"}]}, exp)
        assert v == "fake", v
        # executed（status≠skipped + actions≥1 + must_action read 出现）
        v, _ = verify_receipt({"status": "executed", "actions": [{"t": "read"}], "artifacts": [], "deltas": []}, exp)
        assert v == "executed", v
        # partial（缺 must_action read）
        v, _ = verify_receipt({"status": "executed", "actions": [{"t": "write"}], "artifacts": [], "deltas": []}, exp)
        assert v == "partial", v

        # 3) must_touch sha256：造一个文件
        fpath = os.path.join(tmp, "target.md")
        with open(fpath, "w") as f:
            f.write("line1\nline2\nline3\n")
        sha = sha256_file(fpath)
        exp2 = dict(DEFAULT_EXPECT)
        exp2["must_touch"] = [{"path": fpath, "min_lines_added": 2}]
        # executed：artifacts sha256 一致 + deltas lines_added>=2
        good = {"status": "executed", "actions": [{"t": "read"}, {"t": "write"}],
                "artifacts": [{"path": fpath, "sha256": sha}], "deltas": [{"path": fpath, "lines_added": 3}]}
        v, _ = verify_receipt(good, exp2)
        assert v == "executed", (v, "should be executed")
        # fake：sha256 不符
        bad = dict(good); bad["artifacts"] = [{"path": fpath, "sha256": "0"*64}]
        v, _ = verify_receipt(bad, exp2)
        assert v == "fake", v
        # fake：lines_added=0
        bad2 = dict(good); bad2["deltas"] = [{"path": fpath, "lines_added": 0}]
        v, _ = verify_receipt(bad2, exp2)
        assert v == "fake", v

        # 4) close 门禁：硬拦 + 无回执 → RECEIPT_REQUIRED
        row = {"id": "TSK-X", "status": "in_progress"}
        ok, code, _ = check_close(row, None, hard_cfg)
        assert (not ok) and code == "RECEIPT_REQUIRED", (ok, code)
        # 硬拦 + 有效回执 → OK
        wake_id = gen_wake_id("TSK-X")
        with open(hard_cfg["receipt_path"], "a") as f:
            f.write(json.dumps({"v": 1, "wake_id": wake_id, "task_id": "TSK-X", "task_type": "GRV",
                                "by": "chenzhengfei", "ts": now_iso(), "duration_ms": 100,
                                "status": "executed", "actions": [{"t": "read"}], "artifacts": [],
                                "deltas": [], "notes": ""}, ensure_ascii=False) + "\n")
        ok, code, _ = check_close(row, wake_id, hard_cfg)
        assert ok and code == "OK", (ok, code)
        # 软拦 + 无回执 → SOFT_LOGGED（放行）
        soft_cfg = dict(hard_cfg); soft_cfg["effective_from"] = "2999-01-01T00:00:00+08:00"
        ok, code, _ = check_close(row, None, soft_cfg)
        assert ok and code == "SOFT_LOGGED", (ok, code)
        # exempt → EXEMPT
        row_ex = {"id": "TSK-X", "status": "canceled"}
        ok, code, _ = check_close(row_ex, None, hard_cfg)
        assert ok and code == "EXEMPT", (ok, code)

        print("[wake_core --selftest] PASS (phase/verdict/close-gate/must_touch)")
        return True
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    import sys
    import _cli
    _cli.parse_args(prog="tools/wake_core.py",
                    description="小脑唤醒闭环·共享决策逻辑（库；--selftest 直跑自检）",
                    allowed=("--selftest",))
    if "--selftest" in sys.argv:
        ok = selftest()
        sys.exit(0 if ok else 1)
    print(__doc__)
