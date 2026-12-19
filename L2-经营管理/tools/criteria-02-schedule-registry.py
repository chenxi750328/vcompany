#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""criteria-02-schedule-registry.py —— STEP0 验收判据② 判据件
「定时/周期调度有持久登记表 · 换会话可重建 · timer 停了必须报红」

真源（登记表）：config/dispatch/periodic-schedules.json
  · 每个周期 systemd unit 一条，字段至少
      {id, unit, cadence, kind, owner_seat, enabled_at, last_rebuilt_from}
    另带 timer_unit / service_unit 两份**完整指令集**（section→key→[values]），
    这是「换会话可重建」的唯一依据：给任意新会话这份 JSON，就能吐回同样的 unit 文件。
  · 已有的事件流登记表 data/dispatch/schedule.jsonl（TASK 级、append-only）**不是**本判据的对象，
    本判据管的是 **unit 级**周期调度（systemd timer 全集）；两者在输出里分别报，不混。

用法：
  python3 tools/criteria-02-schedule-registry.py --check
      三件事一起判：
        ① 登记表存在且可机读（存在/可解析/schema 完备/覆盖磁盘上全部 dptest-*.timer/owner_seat 在编制表内）
        ② 换会话可重建（登记表 → 重新渲染 unit，与磁盘现役 unit 的指令集逐条比对 = rebuild parity）
        ③ timer 停了必须报红（systemctl --user is-enabled / is-active / NextElapse（Realtime+Monotonic））
      输出：先一行 JSON（criterion/verdict/units[]/registry/negctl[]），再人读表。
      退出码：0 绿；1 红；2 工具自身无法判定；64 用法错。

  python3 tools/criteria-02-schedule-registry.py --rebuild                 # dry-run：只打印要写什么
  python3 tools/criteria-02-schedule-registry.py --rebuild --apply --root /tmp/c02-units
      --apply 必带 --root，且 root 只允许 /tmp、/var/tmp 下的模拟目录；
      写 ~/.config/systemd/user、写仓库、写 HOME 一律硬拒（rc=2）。**不执行 daemon-reload**。

  python3 tools/criteria-02-schedule-registry.py --negctl
      三条负控（+ 一条绿基线，证明判据不是恒红）：
        NC-1 登记表删掉一个必填字段              ⇒ 必须 RED
        NC-2 登记表里放一个不存在的 unit 名      ⇒ 必须 RED（走真 systemctl，LoadState=not-found）
        NC-3 某 unit 的 next 置空（临时登记表+状态覆盖，不动真 systemd）⇒ 必须 RED
        NC-0 夹具原样（全绿底座）                ⇒ 必须 GREEN（否则 NC-1/2/3 的红不算区分力）

  python3 tools/criteria-02-schedule-registry.py --import [--force]
      从磁盘现役 unit 首次/重新登记（唯一会写 config/dispatch/periodic-schedules.json 的入口）。
      改写 unit 后必须重跑 --import，否则 --check 的 rebuild parity 会判红（这就是漂移探测器）。

  --state-override FILE   测试钩子：用 JSON 覆盖若干 unit 的 systemctl 观测值。
      带此参数时输出强制自标 "simulated": true，且与 --apply 互斥 —— 不允许用它假装生产绿。

红线（本件遵守）：
  · 绝不调用 systemctl enable/disable/start/stop/restart 任何 unit（只读 is-enabled/is-active/show）。
  · 不写 ~/.config/systemd/user（--apply 硬拦）；不写 /home/cx/vcompany；不动 tools/sched-health.py、tools/dispatch-poll.py。
  · 只读台账，不 commit。

复算（任何新会话）：
  1) python3 tools/criteria-02-schedule-registry.py --check          # 当前应为 RED（timer 全停）
  2) python3 tools/criteria-02-schedule-registry.py --negctl         # 三段红 + 一段绿
  3) python3 tools/criteria-02-schedule-registry.py --rebuild --apply --root /tmp/c02-units \\
       && diff -r /tmp/c02-units ~/.config/systemd/user   # 只差注释；指令集由 parity 逐条比对
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402  （用法错 → rc=64，不与「崩溃=2」撞码）

BASE = pathlib.Path(__file__).resolve().parent.parent
REGISTRY = BASE / "config/dispatch/periodic-schedules.json"
ROSTER = BASE / "config/dispatch/roster.json"
TASK_SCHEDULE = BASE / "data/dispatch/schedule.jsonl"      # TASK 级事件流登记（只报不改）
SUSPENSION_DOC = BASE / "reports/automation-stopped-20261201.md"
HOME = pathlib.Path(os.path.expanduser("~"))
DEFAULT_UNIT_ROOT = HOME / ".config/systemd/user"
TZ8 = timezone(timedelta(hours=8))

CRITERION = "STEP0-2"
REQUIRED_FIELDS = ["id", "unit", "cadence", "kind", "owner_seat", "enabled_at", "last_rebuilt_from"]
CADENCE_KEYS = ["OnCalendar", "OnUnitActiveSec", "OnBootSec", "OnStartupSec", "OnActiveSec",
                "AccuracySec", "RandomizedDelaySec"]
UNIT_RE = re.compile(r"^[A-Za-z0-9_.@:\-]+\.(timer|service|path)$")
ALLOWED_UNIT_PREFIXES = ("dptest-",)

# owner_seat 的登记依据：按「功能归属」落到编制表 ag_id（不新造身份）。
# 本批 13 个周期任务的产出全部服务于编排/派单/STEP0 验收 ⇒ 归 VP 席（陈小九，STEP0 PM）。
OWNER_BASIS = {
    "dptest-dispatch-poll": "派单/唤醒/关单主链，属编排席（roster capabilities=dispatch）",
    "dptest-cerebellum": "小脑 1min 反射环（换会话兜底），属编排席",
    "dptest-task-render": "事务看板渲染，编排席产物",
    "dptest-ledger-sync": "台账→物化视图追平，编排席",
    "dptest-dispatch-shadow": "影子调度（只记判定零投递），编排席",
    "dptest-vp-triage": "VP 卡住清单（hourly）",
    "dptest-vp-triage-0900": "VP 卡住清单（每日 09:00）",
    "dptest-fake-busy": "假忙巡检，服务于派单判定",
    "dptest-cost-opt-hourly": "成本优化监控（小时）",
    "dptest-cost-opt-3h": "成本优化动作（3h）",
    "dptest-ag-interface-metrics": "AG 接口指标（快面 30min）",
    "dptest-ag-interface-slow": "AG 接口指标（慢面 6h）",
    "dptest-s0-5b-watchdog": "STEP0 S0-5b 监控停摆看门狗（PM=陈小九）",
}
DEFAULT_OWNER = "chenxiaojiu"


# ───────────────────────── 基础工具 ─────────────────────────
def now_iso() -> str:
    return datetime.now(TZ8).replace(microsecond=0).isoformat()


def run(cmd, timeout=15):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "").strip(), (p.stderr or "").strip()
    except FileNotFoundError as e:
        return 127, "", "not found: %s" % e
    except subprocess.TimeoutExpired:
        return 124, "", "timeout after %ss" % timeout


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def parse_unit(text: str):
    """systemd unit 文件 → ({section: {key: [values]}}, [section_order])；丢注释、拼续行。"""
    sections: dict[str, dict[str, list[str]]] = {}
    order: list[str] = []
    cur = None
    pending = ""
    for raw in text.splitlines():
        line = raw.rstrip()
        if pending:
            line = pending + line.strip()
            pending = ""
        if line.endswith("\\"):
            pending = line[:-1] + " "
            continue
        s = line.strip()
        if not s or s[0] in "#;":
            continue
        m = re.match(r"^\[(.+)\]$", s)
        if m:
            cur = m.group(1)
            if cur not in sections:
                sections[cur] = {}
                order.append(cur)
            continue
        if cur is None or "=" not in s:
            continue
        k, v = s.split("=", 1)
        sections[cur].setdefault(k.strip(), []).append(v.strip())
    if pending:                     # 文件以续行结尾：不要吞掉
        pass
    return sections, order


def render_unit(sections: dict, order=None) -> str:
    keys = [s for s in (order or []) if s in sections] + [s for s in sections if s not in (order or [])]
    out = []
    for sec in keys:
        out.append("[%s]" % sec)
        for k, vals in sections[sec].items():
            for v in vals:
                out.append("%s=%s" % (k, v))
        out.append("")
    return "\n".join(out).rstrip("\n") + "\n"


def norm_directives(sections: dict) -> dict:
    """parity 用的规范形：section → key → 值列表（顺序敏感，值原样）。"""
    return {sec: {k: list(v) for k, v in kv.items()} for sec, kv in sections.items()}


def diff_directives(a: dict, b: dict):
    """返回人类可读的指令级差异（空列表 = 一致）。"""
    diffs = []
    for sec in sorted(set(a) | set(b)):
        ka, kb = a.get(sec, {}), b.get(sec, {})
        for key in sorted(set(ka) | set(kb)):
            va, vb = ka.get(key), kb.get(key)
            if va != vb:
                diffs.append("[%s] %s: 盘=%r 渲染=%r" % (sec, key, va, vb))
    return diffs


def cadence_of(timer_dirs: dict) -> str:
    out = []
    for sec in ("Timer",):
        for k in CADENCE_KEYS:
            for v in timer_dirs.get(sec, {}).get(k, []):
                out.append("%s=%s" % (k, v))
    return "; ".join(out)


def cadence_seconds(timer_dirs: dict) -> int:
    """把 OnUnitActiveSec/OnCalendar=hourly 等折算成秒（仅用于人读排序/粗判，不参与判红）。"""
    t = timer_dirs.get("Timer", {})
    for k in ("OnUnitActiveSec", "OnActiveSec", "OnBootSec"):
        for v in t.get(k, []):
            sec = parse_duration(v)
            if sec:
                return sec
    for v in t.get("OnCalendar", []):
        v = v.strip().lower()
        if v in ("hourly", "*-*-* *:00:00"):
            return 3600
        if v in ("daily", "*-*-* 00:00:00"):
            return 86400
        if v in ("weekly", "monthly"):
            return 604800 if v == "weekly" else 2592000
        m = re.match(r"^\*-\*-\* (\d+):(\d+):(\d+)$", v)
        if m:
            return 86400
    return 0


def parse_duration(s: str) -> int:
    s = str(s).strip().lower()
    if not s:
        return 0
    if s.isdigit():
        return int(s)
    units = {"us": 1e-6, "ms": 1e-3, "s": 1, "sec": 1, "second": 1, "seconds": 1,
             "m": 60, "min": 60, "minute": 60, "minutes": 60,
             "h": 3600, "hr": 3600, "hour": 3600, "hours": 3600,
             "d": 86400, "day": 86400, "days": 86400}
    total, ok = 0.0, False
    for num, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([a-z]+)", s):
        if unit in units:
            total += float(num) * units[unit]
            ok = True
    return int(total) if ok else 0


def human_cadence(sec: int, cadence: str) -> str:
    if "OnCalendar=hourly" in cadence:
        return "每小时（OnCalendar=hourly）"
    for v in re.findall(r"OnCalendar=([^;]+)", cadence):
        return "固定时刻（OnCalendar=%s）" % v.strip()
    if sec:
        if sec % 3600 == 0:
            return "每 %d 小时" % (sec // 3600)
        if sec % 60 == 0:
            return "每 %d 分钟" % (sec // 60)
        return "每 %d 秒" % sec
    return "未识别"


# ───────────────────────── 登记表读写 ─────────────────────────
def load_json(path: pathlib.Path):
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def load_registry(path: pathlib.Path):
    """返回 (data, error_code, error_detail)。"""
    if not path.exists():
        return None, "REGISTRY_MISSING", "%s 不存在" % path
    try:
        data = load_json(path)
    except Exception as e:
        return None, "REGISTRY_UNREADABLE", "%s 解析失败: %s" % (path, e)
    if not isinstance(data, dict):
        return None, "REGISTRY_UNREADABLE", "顶层不是 object"
    return data, None, None


def registry_unit_root(reg: dict, override=None) -> pathlib.Path:
    if override:
        return pathlib.Path(override).expanduser()
    raw = (reg or {}).get("unit_root") or str(DEFAULT_UNIT_ROOT)
    return pathlib.Path(raw).expanduser()


def build_registry(unit_root: pathlib.Path) -> dict:
    """从磁盘现役 unit 生成登记表（--import 用）。只读磁盘，不调 systemctl。"""
    entries = []
    for tf in sorted(unit_root.glob("*.timer")):
        stem = tf.name[: -len(".timer")]
        if not stem.startswith(ALLOWED_UNIT_PREFIXES):
            continue
        t_text = tf.read_text(encoding="utf-8")
        t_sec, t_ord = parse_unit(t_text)
        svc_name = (t_sec.get("Timer", {}).get("Unit") or ["%s.service" % stem])[0]
        svc_path = unit_root / svc_name
        s_sec, s_ord = ({}, [])
        if svc_path.exists():
            s_sec, s_ord = parse_unit(svc_path.read_text(encoding="utf-8"))
        cadence = cadence_of(t_sec)
        secs = cadence_seconds(t_sec)
        kind = "calendar" if "OnCalendar" in t_sec.get("Timer", {}) else "monotonic"
        mtime = datetime.fromtimestamp(tf.stat().st_mtime, TZ8).replace(microsecond=0).isoformat()
        entries.append({
            "id": "SCH-" + stem[len("dptest-"):].upper().replace("_", "-") if stem.startswith("dptest-")
                  else "SCH-" + stem.upper(),
            "unit": tf.name,
            "service_unit": svc_name,
            "kind": kind,
            "cadence": cadence,
            "cadence_sec": secs,
            "cadence_human": human_cadence(secs, cadence),
            "owner_seat": DEFAULT_OWNER,
            "owner_basis": OWNER_BASIS.get(stem, "功能归属待补（默认 VP 席）"),
            "enabled_at": mtime,
            "enabled_at_meaning": "该 unit 文件在磁盘上最后一次落盘的时间（= 最近一次登记为“应启用”的时刻），不是 systemctl 实测的 enable 时刻",
            "enabled_expected": True,
            "last_rebuilt_from": "import:disk(%s)@%s" % (tf, mtime),
            "description": (t_sec.get("Unit", {}).get("Description") or [""])[0],
            "timer_unit": {s: t_sec[s] for s in t_ord},
            "service_unit_body": {s: s_sec[s] for s in s_ord},
            "timer_sections_order": t_ord,
            "service_sections_order": s_ord,
        })
    return entries


REGISTRY_DOC = {
    "_comment": (
        "STEP0 判据② 的**持久登记表**（unit 级）：每个周期 systemd timer 一条。"
        "换会话可重建 = 只凭本文件就能重新渲染出同样的 .timer/.service；"
        "timer 停了必须报红 = tools/criteria-02-schedule-registry.py --check 逐 unit 读 systemctl。"
        "**本文件是登记真源，不是 systemctl 状态的镜像**：状态永远现查，不写进本文件（否则会腐烂成假绿）。"
    ),
    "schema_version": 1,
    "criterion": CRITERION,
    "unit_root": str(DEFAULT_UNIT_ROOT),
    "required_fields": REQUIRED_FIELDS,
    "field_semantics": {
        "id": "稳定登记号（SCH-xxx），引用/告警用；不随 unit 改名而变",
        "unit": "systemd timer unit 名",
        "cadence": "节拍声明（OnCalendar/OnUnitActiveSec/OnBootSec/AccuracySec 的原文串）",
        "kind": "calendar（固定时刻）| monotonic（间隔/开机后）",
        "owner_seat": "归属席位 ag_id，必须存在于 config/dispatch/roster.json.ags[].id",
        "enabled_at": "最近一次登记为“应启用”的时刻（unit 文件落盘时间），非实测 enable 时间",
        "last_rebuilt_from": "本条登记数据的来源（import:disk(...) / rebuild:...），供追溯",
        "timer_unit / service_unit_body": "完整指令集（section→key→[values]）——重建的唯一依据",
        "enabled_expected": "true=该周期任务属于“应在跑”的生产任务；没在跑即为红（停摆必须可见，恢复要总裁令）",
    },
    "related_registries": {
        "data/dispatch/schedule.jsonl": "TASK 级周期登记（append-only 事件流，dispatch-poll.py --schedule/--open 用）。与本表不同层：本表管 unit，本表不管 TASK。",
        "~/.config/systemd/user/dptest-*.timer": "实际生效的 unit 文件集合（本表必须全覆盖）",
    },
    "schedules": [],
}


# ───────────────────────── systemctl 观测（只读） ─────────────────────────
def observe_unit(unit: str, override: dict | None):
    """返回 (state, evidence)。绝不 enable/disable/start/stop。"""
    ov = (override or {}).get("units", {}).get(unit)
    ev = {}
    rce, oute, _ = run(["systemctl", "--user", "is-enabled", unit])
    rca, outa, _ = run(["systemctl", "--user", "is-active", unit])
    ev["is-enabled"] = {"cmd": "systemctl --user is-enabled %s" % unit, "rc": rce, "out": oute}
    ev["is-active"] = {"cmd": "systemctl --user is-active %s" % unit, "rc": rca, "out": outa}
    rcs, outs, errs = run(["systemctl", "--user", "show", "-p", "LoadState", "-p", "UnitFileState",
                           "-p", "ActiveState", "-p", "NextElapseUSecRealtime",
                           "-p", "NextElapseUSecMonotonic", unit])
    props = {}
    for line in outs.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    ev["show"] = {"cmd": "systemctl --user show -p LoadState -p UnitFileState -p ActiveState "
                         "-p NextElapseUSecRealtime -p NextElapseUSecMonotonic %s" % unit,
                  "rc": rcs, "out": props, "err": errs}
    state = {
        "load": props.get("LoadState") or "",
        "unit_file_state": props.get("UnitFileState") or "",
        "active": props.get("ActiveState") or "",
        "next_realtime": props.get("NextElapseUSecRealtime") or "",
        "next_monotonic": props.get("NextElapseUSecMonotonic") or "",
        "source": "systemctl",
    }
    if ov is not None:
        state.update({
            "load": ov.get("load_state", "loaded"),
            "unit_file_state": ov.get("unit_file_state", "enabled"),
            "active": ov.get("active_state", "active"),
            "next_realtime": ov.get("next_realtime", ""),
            "next_monotonic": ov.get("next_monotonic", ""),
            "source": "override:%s" % (override.get("_file") or "<inline>"),
        })
        ev["override"] = ov
    return state, ev


def next_is_set(state: dict) -> bool:
    """NextElapse 是否有效。

    ⚠ 关键口径（2026-12-01 实测）：`OnUnitActiveSec` 这类**单调** timer 活着时
    NextElapseUSecRealtime 是**空**的，值在 NextElapseUSecMonotonic（形如 "3h 41min 58s"）。
    只看 Realtime 会把所有活着的单调 timer 误判成红 ⇒ 两个字段任何一个非空即算在跑。
    """
    def ok(v: str) -> bool:
        v = (v or "").strip().lower()
        return bool(v) and v not in ("0", "0s", "n/a", "infinity", "-")

    return ok(state["next_realtime"]) or ok(state["next_monotonic"])


def next_display(state: dict) -> str:
    dead = ("", "0", "0s", "n/a", "infinity", "-")

    rt = (state["next_realtime"] or "").strip()
    mo = (state["next_monotonic"] or "").strip()
    if rt.lower() not in dead:
        return rt
    if mo.lower() not in dead:
        return "mono+%s" % mo
    if rt.lower() == "infinity" or mo.lower() == "infinity":
        return "infinity(不会触发)"
    return "(空)"


# ───────────────────────── 判定核心 ─────────────────────────
def roster_ids() -> set:
    try:
        d = load_json(ROSTER)
        return {a.get("id") for a in d.get("ags", []) if a.get("id")}
    except Exception:
        return set()


def task_schedule_summary() -> dict:
    """既有 TASK 级登记表（append-only 事件流）折叠摘要——只读、只报。"""
    info = {"path": str(TASK_SCHEDULE.relative_to(BASE)), "exists": TASK_SCHEDULE.exists(),
            "lines": 0, "tasks": 0, "enabled": 0, "events": {}}
    if not TASK_SCHEDULE.exists():
        return info
    cur, ev = {}, {}
    for line in TASK_SCHEDULE.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        info["lines"] += 1
        try:
            e = json.loads(line)
        except Exception:
            info.setdefault("unparsable", 0)
            info["unparsable"] += 1
            continue
        ev[e.get("ev")] = ev.get(e.get("ev"), 0) + 1
        tid = e.get("task_id")
        if e.get("ev") == "schedule" and tid:
            cur[tid] = e
        elif e.get("ev") == "unschedule" and tid:
            cur.pop(tid, None)
    info["events"] = ev
    info["tasks"] = len(cur)
    info["enabled"] = sum(1 for v in cur.values() if v.get("enabled") is not False)
    return info


def evaluate(registry_path: pathlib.Path, unit_root=None, state_override=None,
             want_units=True, want_parity=True) -> dict:
    """判据主体。返回 result dict（verdict/checks/units/registry/...）。"""
    checks = []
    units = []
    reg, err_code, err_detail = load_registry(registry_path)

    def add(cid, ok, detail, severity="red", evidence=None):
        checks.append({"id": cid, "ok": bool(ok), "severity": severity,
                       "detail": detail, "evidence": evidence})

    if reg is None:
        add("C1_REGISTRY_READABLE", False, "%s: %s" % (err_code, err_detail))
        return {"criterion": CRITERION, "verdict": "RED", "checks": checks, "units": [],
                "registry": {"path": str(registry_path), "ok": False, "error": err_code},
                "rc": 1, "simulated": bool(state_override)}
    add("C1_REGISTRY_READABLE", True, "%s 可机读（schema_version=%s）"
        % (registry_path, reg.get("schema_version")), evidence={"bytes": registry_path.stat().st_size})

    # ---- ① schema ----
    sched = reg.get("schedules")
    schema_issues = []
    if not isinstance(sched, list):
        schema_issues.append({"code": "SCHEMA_NO_SCHEDULES", "detail": "schedules 不是数组"})
        sched = []
    seen_ids, seen_units = {}, {}
    ids = roster_ids()
    for i, e in enumerate(sched):
        if not isinstance(e, dict):
            schema_issues.append({"code": "SCHEMA_ENTRY_NOT_OBJECT", "entry": i})
            continue
        for f in REQUIRED_FIELDS:
            v = e.get(f)
            if v is None or (isinstance(v, str) and not v.strip()) or (isinstance(v, (list, dict)) and not v):
                schema_issues.append({"code": "SCHEMA_MISSING_FIELD", "entry": e.get("id") or i,
                                      "field": f, "detail": "必填字段缺失或为空"})
        u = str(e.get("unit") or "")
        if not UNIT_RE.match(u) or not u.endswith(".timer"):
            schema_issues.append({"code": "SCHEMA_BAD_UNIT", "entry": e.get("id") or i, "unit": u})
        if u in seen_units:
            schema_issues.append({"code": "SCHEMA_DUP_UNIT", "entry": e.get("id") or i, "unit": u})
        seen_units[u] = i
        eid = e.get("id")
        if eid in seen_ids:
            schema_issues.append({"code": "SCHEMA_DUP_ID", "entry": eid})
        seen_ids[eid] = i
        if e.get("kind") not in ("calendar", "monotonic"):
            schema_issues.append({"code": "SCHEMA_BAD_KIND", "entry": eid, "kind": e.get("kind")})
        if e.get("enabled_at"):
            try:
                datetime.fromisoformat(str(e["enabled_at"]))
            except ValueError:
                schema_issues.append({"code": "SCHEMA_BAD_ENABLED_AT", "entry": eid,
                                      "value": e["enabled_at"]})
        if ids and e.get("owner_seat") not in ids:
            schema_issues.append({"code": "SCHEMA_UNKNOWN_OWNER", "entry": eid,
                                  "owner_seat": e.get("owner_seat"),
                                  "detail": "不在 config/dispatch/roster.json.ags[].id 内"})
        for need in ("timer_unit", "service_unit_body"):
            if not isinstance(e.get(need), dict) or not e.get(need):
                schema_issues.append({"code": "SCHEMA_NO_UNIT_BODY", "entry": eid, "field": need,
                                      "detail": "缺完整指令集 ⇒ 无法重建"})
    add("C2_REGISTRY_SCHEMA", not schema_issues,
        "字段/取值合规（%d 条登记，必填 %s）" % (len(sched), ",".join(REQUIRED_FIELDS))
        if not schema_issues else "schema 问题 %d 处（首个：%s）"
        % (len(schema_issues), schema_issues[0].get("code")),
        evidence={"issues": schema_issues[:20], "n_issues": len(schema_issues)})

    # ---- ② 覆盖：磁盘 dptest-*.timer 集合 == 登记集合 ----
    uroot = registry_unit_root(reg, unit_root)
    reg_units = [e.get("unit") for e in sched if isinstance(e, dict)]
    disk = {p.name for p in uroot.glob("*.timer") if p.name.startswith(ALLOWED_UNIT_PREFIXES)} if uroot.exists() else set()
    missing_in_reg = sorted(disk - set(reg_units))
    missing_on_disk = sorted(set(reg_units) - disk)
    cov_ok = not missing_in_reg and not missing_on_disk and uroot.exists()
    add("C3_COVERAGE", cov_ok,
        "登记 %d / 磁盘 %d，双向全覆盖" % (len(reg_units), len(disk)) if cov_ok else
        "覆盖缺口：未登记=%s 无文件=%s" % (missing_in_reg or "-", missing_on_disk or "-"),
        evidence={"unit_root": str(uroot), "registry": len(reg_units), "disk": sorted(disk),
                  "unregistered": missing_in_reg, "unit_file_missing": missing_on_disk})

    # ---- ③ 逐 unit 存活（timer 停了必须报红） ----
    if want_units:
        for e in sched:
            if not isinstance(e, dict):
                continue
            u = e.get("unit")
            st, ev = observe_unit(u, state_override)
            reasons = []
            if st["load"] == "not-found":
                reasons.append({"code": "UNIT_NOT_FOUND",
                                "detail": "systemctl 不认识该 unit（LoadState=not-found）"})
            if st["unit_file_state"] != "enabled":
                reasons.append({"code": "NOT_ENABLED",
                                "detail": "UnitFileState=%r（criterion: 必须 enabled）" % st["unit_file_state"]})
            if st["active"] != "active":
                reasons.append({"code": "NOT_ACTIVE",
                                "detail": "ActiveState=%r（criterion: 必须 active）" % st["active"]})
            if not next_is_set(st):
                reasons.append({"code": "NEXT_EMPTY",
                                "detail": "NextElapseUSecRealtime 与 NextElapseUSecMonotonic 都为空 ⇒ 不会自动触发"})
            units.append({
                "id": e.get("id"), "unit": u, "kind": e.get("kind"), "cadence": e.get("cadence"),
                "cadence_human": e.get("cadence_human"),
                "owner_seat": e.get("owner_seat"),
                "unit_file_state": st["unit_file_state"], "active_state": st["active"],
                "load_state": st["load"],
                "next": next_display(st),
                "next_realtime": st["next_realtime"], "next_monotonic": st["next_monotonic"],
                "state_source": st["source"],
                "verdict": "GREEN" if not reasons else "RED",
                "reasons": reasons,
                "evidence": ev,
            })
        bad = [u for u in units if u["verdict"] == "RED"]
        add("C4_UNIT_LIVENESS", not bad,
            "%d/%d 个 timer 在跑（enabled+active+NextElapse 非空）" % (len(units) - len(bad), len(units))
            if not bad else "%d/%d 个 timer 报红" % (len(bad), len(units)),
            evidence={"red_units": [u["unit"] for u in bad],
                      "red_reason_codes": sorted({r["code"] for u in bad for r in u["reasons"]})})

    # ---- ④ 换会话可重建：登记表 → 渲染 → 与磁盘现役指令集逐条比对 ----
    if want_parity:
        parity, drift_units = [], []
        for e in sched:
            if not isinstance(e, dict):
                continue
            u = e.get("unit")
            tpath = uroot / u
            spath = uroot / (e.get("service_unit") or "")
            rendered_t = render_unit(e.get("timer_unit") or {}, e.get("timer_sections_order"))
            rendered_s = render_unit(e.get("service_unit_body") or {}, e.get("service_sections_order"))
            item = {"unit": u, "service_unit": e.get("service_unit"),
                    "timer_rendered_sha256_16": sha256_text(rendered_t),
                    "service_rendered_sha256_16": sha256_text(rendered_s)}
            dwell = []
            if not tpath.exists():
                dwell.append("timer 文件缺失: %s" % tpath)
            else:
                disk_t, _ = parse_unit(tpath.read_text(encoding="utf-8"))
                d2 = diff_directives(norm_directives(disk_t), norm_directives(e.get("timer_unit") or {}))
                if d2:
                    dwell.extend(["timer " + x for x in d2])
                item["timer_parity"] = "OK" if not d2 else "DRIFT"
            if e.get("service_unit") and spath.exists():
                disk_s, _ = parse_unit(spath.read_text(encoding="utf-8"))
                d3 = diff_directives(norm_directives(disk_s), norm_directives(e.get("service_unit_body") or {}))
                if d3:
                    dwell.extend(["service " + x for x in d3])
                item["service_parity"] = "OK" if not d3 else "DRIFT"
            elif e.get("service_unit"):
                dwell.append("service 文件缺失: %s" % spath)
                item["service_parity"] = "MISSING"
            item["diffs"] = dwell[:6]
            if dwell:
                drift_units.append(item)
            parity.append(item)
        add("C5_REBUILD_PARITY", not drift_units,
            "%d/%d 个 unit 的指令集与磁盘现役完全一致（注释/顺序不计）" % (len(parity) - len(drift_units), len(parity))
            if not drift_units else "%d 个 unit 登记表与磁盘漂移（重建会产错 unit）" % len(drift_units),
            evidence={"drifting": drift_units[:10]})

    verdict = "GREEN" if all(c["ok"] for c in checks) else "RED"
    return {
        "criterion": CRITERION,
        "verdict": verdict,
        "rc": 0 if verdict == "GREEN" else 1,
        "ts": now_iso(),
        "generated_by": "tools/criteria-02-schedule-registry.py",
        "simulated": bool(state_override),
        "checks": checks,
        "units": units,
        "registry": {
            "path": str(registry_path),
            "ok": True,
            "schema_version": reg.get("schema_version"),
            "entries": len(sched),
            "unit_root": str(uroot),
            "required_fields": reg.get("required_fields") or REQUIRED_FIELDS,
            "red_entry_count": len({i.get("entry") for i in schema_issues if i.get("entry") is not None}),
            "schema_issues": schema_issues[:20],
            "related_task_level": task_schedule_summary(),
            "suspension_doc": str(SUSPENSION_DOC.relative_to(BASE)) if SUSPENSION_DOC.exists() else None,
        },
        "negctl": [],
    }


# ───────────────────────── 重建（换会话可重建） ─────────────────────────
def build_rebuild_plan(reg: dict):
    """返回 [(abs_path, content, kind)]；纯计算，不写盘。"""
    uroot = registry_unit_root(reg)
    plan = []
    for e in reg.get("schedules") or []:
        if not isinstance(e, dict):
            continue
        plan.append((uroot / e["unit"],
                     render_unit(e.get("timer_unit") or {}, e.get("timer_sections_order")),
                     "timer"))
        su = e.get("service_unit")
        if su:
            plan.append((uroot / su,
                         render_unit(e.get("service_unit_body") or {}, e.get("service_sections_order")),
                         "service"))
    return plan


def assert_apply_root(root: pathlib.Path, reg: dict) -> str | None:
    """--apply 的写界硬拦。返回拒绝原因（None = 允许）。

    三道：
      ① 根目录 / HOME / ~/.config / 仓库 / 真 unit 目录（及其子目录）一律拒；
      ② 登记表 unit_root 若落在 HOME 下，同样拒（不许借 --root 绕回真目录）；
      ③ 只允许 /tmp、/var/tmp 下的模拟目录。
    """
    r = pathlib.Path(root).expanduser().resolve()
    reg_root = pathlib.Path(reg.get("unit_root") or DEFAULT_UNIT_ROOT).expanduser().resolve()
    if r == pathlib.Path("/").resolve():
        return "拒绝写入 %s：根目录" % r
    forbid = [DEFAULT_UNIT_ROOT.resolve(), (HOME / ".config").resolve(), HOME.resolve(), BASE.resolve()]
    if reg_root != DEFAULT_UNIT_ROOT.resolve() and HOME.resolve() in reg_root.parents:
        forbid.append(reg_root)
    for f in forbid:
        if r == f or f in r.parents:
            return "拒绝写入 %s：%s 是受保护路径（真 systemd unit 目录/仓库/HOME）" % (r, f)
    allowed = ("/tmp/", "/var/tmp/")
    if not any(str(r) + "/" == a or str(r).startswith(a) for a in allowed):
        return "拒绝写入 %s：--apply 只允许 /tmp 或 /var/tmp 下的模拟目录" % r
    return None


def do_rebuild(reg, apply: bool, root: pathlib.Path | None):
    plan = build_rebuild_plan(reg)
    if root is not None:
        # 用 --root 覆盖输出目录
        r = pathlib.Path(root).expanduser()
        plan = [(r / p.name, content, kind) for (p, content, kind) in plan]
    actions = []
    refusal = None
    if apply:
        if root is None:
            refusal = "--apply 必须同时给 --root <模拟目录>（只允许 /tmp、/var/tmp）"
        else:
            refusal = assert_apply_root(root, reg)
    if apply and not refusal:
        for path, content, kind in plan:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text(content, encoding="utf-8")
            tmp.replace(path)
            actions.append({"path": str(path), "kind": kind, "bytes": len(content.encode()),
                            "sha256_16": sha256_text(content), "written": True,
                            "readback_ok": path.read_text(encoding="utf-8") == content})
    else:
        for path, content, kind in plan:
            actions.append({"path": str(path), "kind": kind, "bytes": len(content.encode()),
                            "sha256_16": sha256_text(content), "written": False,
                            "readback_ok": None, "preview_first_lines": content.splitlines()[:6]})
    return {"mode": "apply" if (apply and not refusal) else "dry-run",
            "apply_requested": apply, "refused": refusal, "root": str(root) if root else None,
            "n_actions": len(actions), "actions": actions,
            "note": "不执行 daemon-reload；不 enable/start 任何 unit"}


# ───────────────────────── 负控 ─────────────────────────
def _mk_fixture(tmp: pathlib.Path, reg_path: pathlib.Path):
    """把现役 unit 复制到临时 root，登记表 unit_root 指过去，并把状态覆盖成全绿底座。"""
    reg, err, det = load_registry(reg_path)
    if reg is None:
        raise RuntimeError("负控夹具需要可读登记表: %s" % det)
    real_root = registry_unit_root(reg)
    uroot = tmp / "units"
    uroot.mkdir(parents=True, exist_ok=True)
    for e in reg["schedules"]:
        for name in (e["unit"], e.get("service_unit")):
            if name and (real_root / name).exists():
                shutil.copy2(real_root / name, uroot / name)
    fx = json.loads(json.dumps(reg))                     # 深拷贝
    fx["unit_root"] = str(uroot)
    ov = {"_file": "negctl-fixture", "units": {}}
    for e in fx["schedules"]:
        ov["units"][e["unit"]] = {"load_state": "loaded", "unit_file_state": "enabled",
                                  "active_state": "active",
                                  "next_realtime": "Tue 2026-12-01 21:00:00 CST",
                                  "next_monotonic": ""}
    return fx, ov, uroot


def _write_fixture(tmp: pathlib.Path, name: str, fx: dict) -> pathlib.Path:
    p = tmp / ("%s.json" % name)
    p.write_text(json.dumps(fx, ensure_ascii=False, indent=1), encoding="utf-8")
    return p


def do_negctl(reg_path: pathlib.Path) -> list:
    out = []
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="c02-negctl-"))
    fx, ov, uroot = _mk_fixture(tmp, reg_path)

    def case(cid, name, injection, expect, reg_dict, override, expect_codes=None):
        rp = _write_fixture(tmp, cid, reg_dict)
        res = evaluate(rp, state_override=override)
        codes = sorted({r["code"] for u in res.get("units", []) for r in u.get("reasons", [])}
                       | {i["code"] for c in res["checks"] for i in (c.get("evidence") or {}).get("issues", []) or []}
                       | {c["id"] for c in res["checks"] if not c["ok"]})
        pass_ = res["verdict"] == expect
        if expect_codes:
            pass_ = pass_ and any(c in codes for c in expect_codes)
        out.append({"id": cid, "name": name, "injection": injection, "expect_verdict": expect,
                    "actual_verdict": res["verdict"], "actual_rc": res["rc"],
                    "reason_codes": codes, "expect_codes": expect_codes or [],
                    "failed_checks": [c["id"] for c in res["checks"] if not c["ok"]],
                    "pass": bool(pass_), "fixture": str(rp)})
        return out[-1]

    # NC-0 绿基线：证明判据不是恒红
    case("NC-0", "绿基线（夹具原样，13 个 unit 全 enabled+active+有 NextElapse）",
         "无注入：只有 unit 状态被覆盖成绿（真实 systemd 不动）", "GREEN", fx, ov)
    if out[-1]["actual_verdict"] != "GREEN":
        out[-1]["pass"] = False
        out[-1]["note"] = "绿基线都不绿 ⇒ 后续 3 条红不能证明区分力，先修判据/夹具"

    # NC-1 删一个必填字段
    fx1 = json.loads(json.dumps(fx))
    target = fx1["schedules"][0]
    removed = target.pop("owner_seat", None)
    fx1["schedules"][0] = target
    c1 = case("NC-1", "登记表删掉必填字段 owner_seat", "移除 entry.id=%s 的 owner_seat（原值 %r）"
              % (target.get("id"), removed), "RED", fx1, ov, ["SCHEMA_MISSING_FIELD"])
    c1["registry_snippet"] = {k: target.get(k) for k in REQUIRED_FIELDS}

    # NC-2 不存在的 unit 名（走真 systemctl，不覆盖该 unit）
    fx2 = json.loads(json.dumps(fx))
    ghost = json.loads(json.dumps(fx2["schedules"][0]))
    ghost_id = ghost.get("id")
    ghost["id"] = "SCH-NONEXIST"
    ghost["unit"] = "dptest-nonexist.timer"
    ghost["service_unit"] = "dptest-nonexist.service"
    fx2["schedules"].append(ghost)
    ov2 = {"_file": ov["_file"], "units": {k: v for k, v in ov["units"].items()}}
    ov2["units"].pop("dptest-nonexist.timer", None)
    case("NC-2", "登记一个不存在的 unit：dptest-nonexist.timer",
         "追加 entry.unit=dptest-nonexist.timer 且不覆盖其状态 ⇒ 真 systemctl show 判 LoadState=not-found",
         "RED", fx2, ov2, ["UNIT_NOT_FOUND"])

    # NC-3 某 unit 的 next 置空（不动真 systemd）
    ov3 = json.loads(json.dumps(ov))
    victim = fx["schedules"][0]["unit"]
    ov3["units"][victim].update({"next_realtime": "", "next_monotonic": ""})
    case("NC-3", "某 unit 的 NextElapse 置空（%s）" % victim,
         "临时状态覆盖：该 unit 仍 enabled+active，但 NextElapseUSecRealtime/Monotonic 都置空",
         "RED", fx, ov3, ["NEXT_EMPTY"])
    return out


# ───────────────────────── 输出 ─────────────────────────
def print_table(res: dict):
    print()
    print("═" * 118)
    print("STEP0 判据② · 登记表 %s" % res["registry"].get("path"))
    if res.get("simulated"):
        print("⚠ SIMULATED：state_source=override（测试钩子），本表不是生产证据")
    print("═" * 118)
    print("%-31s %-10s %-24s %-9s %-9s %-21s %s"
          % ("unit", "kind", "cadence", "enabled", "active", "NextElapse", "判定"))
    print("─" * 118)
    for u in res.get("units", []):
        flag = "✅ GREEN" if u["verdict"] == "GREEN" else "❌ RED  " + ",".join(r["code"] for r in u["reasons"])
        print("%-31s %-10s %-24s %-9s %-9s %-21s %s"
              % (u["unit"], u["kind"], (u["cadence_human"] or u["cadence"] or "")[:24],
                 u["unit_file_state"] or "-", u["active_state"] or "-",
                 (u["next"] or "(空)")[:21], flag))
    print("─" * 118)
    print("%-34s %-7s %s" % ("检查项", "结果", "说明"))
    for c in res["checks"]:
        print("%-34s %-7s %s" % (c["id"], "✅" if c["ok"] else "❌", c["detail"]))
    rel = res["registry"].get("related_task_level") or {}
    print("─" * 118)
    print("关联（不同层，只报不判）：TASK 级登记 %s 存在=%s 行=%s 折叠任务=%s 事件=%s"
          % (rel.get("path"), rel.get("exists"), rel.get("lines"), rel.get("tasks"), rel.get("events")))
    if res["registry"].get("suspension_doc"):
        print("停摆记录（当前 RED 的背景，不是工具故障）：%s" % res["registry"]["suspension_doc"])
    if res.get("negctl"):
        print("─" * 118)
        print("%-6s %-58s %-7s %-7s %s" % ("负控", "注入", "期望", "实际", "通过"))
        for n in res["negctl"]:
            print("%-6s %-58s %-7s %-7s %s"
                  % (n["id"], n["name"][:58], n["expect_verdict"], n["actual_verdict"],
                     "✅" if n["pass"] else "❌ 失败"))
            print("       注入: %s" % n["injection"])
            print("       命中: %s" % (",".join(n["reason_codes"]) or "-"))
    print("═" * 118)


def main():
    ap = _UP(description="STEP0 判据②：定时/周期调度持久登记表 · 换会话可重建 · timer 停必红",
             allow_abbrev=False)
    ap.add_argument("--check", action="store_true", help="判定（默认动作）")
    ap.add_argument("--rebuild", action="store_true", help="从登记表重建 unit（默认 dry-run）")
    ap.add_argument("--apply", action="store_true", help="配合 --rebuild：真写（只允许 /tmp、/var/tmp 模拟目录）")
    ap.add_argument("--root", help="重建输出目录 / 覆盖登记表 unit_root（apply 时必填）")
    ap.add_argument("--negctl", action="store_true", help="三条负控 + 绿基线")
    ap.add_argument("--import", dest="do_import", action="store_true", help="从磁盘现役 unit 生成/刷新登记表")
    ap.add_argument("--force", action="store_true", help="--import 时允许覆盖已有登记表")
    ap.add_argument("--registry", help="登记表路径（默认 config/dispatch/periodic-schedules.json）")
    ap.add_argument("--state-override", help="测试钩子：JSON 覆盖 systemctl 观测值（输出标 simulated）")
    ap.add_argument("--json-only", action="store_true", help="只打一行 JSON")
    ap.add_argument("--no-table", action="store_true", help="不打人读表")
    args = ap.parse_args()

    reg_path = pathlib.Path(args.registry).expanduser() if args.registry else REGISTRY

    # ---- import ----
    if args.do_import:
        if reg_path.exists() and not args.force:
            print("E_REGISTRY_EXISTS: %s 已存在；重登记请加 --force（会覆盖，但不丢 unit 指令集）" % reg_path,
                  file=sys.stderr)
            return 2
        uroot = pathlib.Path(args.root).expanduser() if args.root else DEFAULT_UNIT_ROOT
        entries = build_registry(uroot)
        doc = json.loads(json.dumps(REGISTRY_DOC))
        doc["generated_at"] = now_iso()
        doc["unit_root"] = str(uroot)
        doc["schedules"] = entries
        if reg_path.exists():
            try:
                old = load_json(reg_path)
                if old.get("suspension"):
                    doc["suspension"] = old["suspension"]
            except Exception:
                pass
        if "suspension" not in doc:
            doc["suspension"] = {
                "since": "2026-12-01T14:27:20+08:00",
                "order": "总裁令：先停小脑与自动化，集中解决任务调度（reports/automation-stopped-20261201.md）",
                "effect": "本批 13 个 dptest-*.timer 全部 disabled/inactive、NextElapse 为空",
                "verdict_rule": "停摆不是把登记表改成“应停用”，而是让 --check 显红；恢复须总裁令（enable+start 由总裁批后执行）",
            }
        reg_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = reg_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        tmp.replace(reg_path)
        print("[import] %s ← %s：登记 %d 条（%s）"
              % (reg_path.relative_to(BASE) if str(reg_path).startswith(str(BASE)) else reg_path,
                 uroot, len(entries), ", ".join(e["unit"] for e in entries)))
        return 0

    # ---- rebuild ----
    if args.rebuild:
        reg, err, det = load_registry(reg_path)
        if reg is None:
            print("E_%s: %s" % (err, det), file=sys.stderr)
            return 2
        out = do_rebuild(reg, args.apply, pathlib.Path(args.root) if args.root else None)
        payload = {"criterion": CRITERION, "verdict": "GREEN", "mode": "rebuild",
                   "ts": now_iso(), "generated_by": "tools/criteria-02-schedule-registry.py --rebuild",
                   "registry": {"path": str(reg_path), "entries": len(reg.get("schedules") or [])},
                   "rebuild": out, "units": [], "negctl": []}
        if out["refused"]:
            payload["verdict"] = "REFUSED"
            print("E_APPLY_REFUSED: %s" % out["refused"], file=sys.stderr)
        print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
        if not args.no_table:
            print()
            print("重建模式：%s%s" % (out["mode"], ("（拒绝：%s）" % out["refused"]) if out["refused"] else ""))
            print("%-6s %-74s %-9s %s" % ("kind", "path", "bytes", "状态"))
            for a in out["actions"]:
                print("%-6s %-74s %-9s %s" % (a["kind"], a["path"][-74:], a["bytes"],
                                              "写+回读一致" if a["written"] and a["readback_ok"]
                                              else ("dry-run 预览" if not a["written"] else "写失败")))
            print("（不执行 daemon-reload；不 enable/start 任何 unit）")
        return 2 if out["refused"] else 0

    # ---- check（默认） ----
    override = None
    if args.state_override:
        p = pathlib.Path(args.state_override).expanduser()
        override = load_json(p)
        override["_file"] = str(p)
        if args.apply:
            print("E_USAGE: --state-override 与 --apply 互斥（不允许用模拟状态去驱动真写）", file=sys.stderr)
            return 64
    res = evaluate(reg_path, unit_root=args.root, state_override=override)
    if args.negctl:
        try:
            res["negctl"] = do_negctl(reg_path)
        except Exception as e:                      # 负控自己崩了 = 判据不可用
            res["negctl"] = [{"id": "NC-ERR", "pass": False,
                              "name": "负控夹具构造失败", "injection": repr(e),
                              "expect_verdict": "-", "actual_verdict": "-", "reason_codes": []}]
        failed = [n for n in res["negctl"] if not n["pass"]]
        res["negctl_summary"] = {"n": len(res["negctl"]), "failed": len(failed),
                                 "all_pass": not failed}
        if failed:
            res["rc"] = 1
            res["verdict"] = "RED"
    print(json.dumps(res, ensure_ascii=False, separators=(",", ":")))
    if not (args.json_only or args.no_table):
        print_table(res)
    return res["rc"]


if __name__ == "__main__":
    sys.exit(main())
