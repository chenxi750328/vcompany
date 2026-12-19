#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""release-publish.py — 每小时发布一个版本，并把摘要通知 VP 验收。

为什么要有它：仓库原来没有「发布件 / 版本号 / 通知」这三件事的任何工具。
"发布"只能靠人在聊天里说一句"这版做完了"，没有版本号、没有可复算证据、没有通知对象，
事后无法判断"哪一版、凭哪几条判据、通知到了谁"。

三条硬口径（本工具的全部设计都挂在这三条上）：
  1) 版本号 `STEP0-R<YYYYMMDD-HH>`（例：STEP0-R20261201-21），按小时递增。
     **同一小时内重复发布 ⇒ 号不变，文件名追加 `+rev2`/`+rev3`…**
     （号是"第几小时"，不是"第几次"；同小时第二次发布不能造出新号，否则一小时内两个号无法对账。）
  2) 发布内容必须**全部机判可复算**：每条判据给「命令 + 期望 rc + 本次实测 rc」。
     **判据必须显式模式，禁止裸调用**：
       ①–⑥ 固定 `python3 tools/criteria-0X.py --check`（按该工具 JSON 逐条取该 criterion 的结论）；
       ⑦    固定各判据件的 `--negctl`（注入故障 ⇒ 判据必须报红）。
     发布件**不得把聚合验收 runner 当第 7 条判据**：那等于发布件里跑发布件（自递归），
     而且递归分支会被短路成 rc=0 ⇒ 恒绿（TSK-GRV-0353 的根因）。
     工具不给结构化结论时按**显式 --check 的进程 rc** 记（rc=0 ⇒ 绿，rc≠0 ⇒ 红）；
     判据工具不存在 / 跑不起来 ⇒ 判红并写清 rc，**不得记绿**（没跑过的绿灯是伪造证据）。
     ⑦ 例外：必须有「注入故障 ⇒ 判据红」的证据，no-op 的 rc=0 不算负控通过。
  2.1) **rc ↔ 结论机械一致**（内部断言）：任何一行「结论=绿」必须「实测 rc==0」，
       「结论=红」必须「实测 rc!=0」；每行必须有「命令 + 实测 rc」。
       任一行不满足 ⇒ **不写发布件**，进程 rc=1（不许写出自相矛盾的件）。
  3) 通知走 `tools/ag-chat.py send --to 陈小九-VP --delivery defer`。
     `--delivery` 必填（缺了 ag-chat 直接 rc=14 E_DELIVERY_REQUIRED，不猜意图）。

子命令：
  --prepare   采集本次发布内容 → reports/releases/<版本>.md（或 <版本>+revN.md）
              ① 本小时 git 提交（git log --since/--until，只取本工作区）+ 本周累计
              ② 7 条 STEP0 判据实测：①–⑥ `--check` + ⑦ 四件判据工具的 `--negctl`
                 全部显式模式；逐条带命令与实测 rc（rc↔结论不一致则整件不生成）
              ③ 台账变化（新增/关闭 TSK 数，data/task-registry.jsonl 折取，**只读**）
  --notify    把发布件摘要（≤3000 字）经 ag-chat 发给 VP（--delivery defer）。
              `--dry-run` 只打印 argv 与文本，不真发。
  --json      单行 JSON：{version, file, criteria:{green,red,skip}, notified, chat_id}

用法：
  python3 tools/release-publish.py --prepare
  python3 tools/release-publish.py --prepare --json
  python3 tools/release-publish.py --notify --dry-run
  python3 tools/release-publish.py --notify --version STEP0-R20261201-21 --dry-run

退出码：0 正常 / 1 发布件写入失败、判据行自相矛盾（拒绝生成）或通知失败 / 2 参数或数据源故障

测试注入（全部走环境变量，不改变真源）：
  RELEASE_ROOT          工作区根（reports/releases、data/task-registry.jsonl、tools/ 都从它算）
  RELEASE_REPO          git 仓库根（默认 `git -C ROOT rev-parse --show-toplevel`）
  RELEASE_CRITERIA_TIMEOUT 单个判据件的超时秒数（默认 900）
  RELEASE_AGCHAT        ag-chat.py 路径（默认 <ROOT>/tools/ag-chat.py）
  RELEASE_NOW           固定"现在"（ISO8601，测试用；不给取真实时钟）
  RELEASE_TEST_INCONSISTENT=1  自测钩子：把一条绿行的 rc 改成 1，验证一致性断言会拒绝生成
  RELEASE_TEST_NO_CMD=1        自测钩子：清空一行的命令，验证「缺命令 ⇒ 拒绝生成」
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

TZ = timezone(timedelta(hours=8))
ROOT = Path(os.environ.get("RELEASE_ROOT") or Path(__file__).resolve().parent.parent)
REL_DIR = ROOT / "reports" / "releases"
LEDGER = ROOT / "data" / "task-registry.jsonl"
AGCHAT = Path(os.environ.get("RELEASE_AGCHAT") or (ROOT / "tools" / "ag-chat.py"))
NOTIFY_TO = os.environ.get("RELEASE_NOTIFY_TO") or "陈小九-VP"
MAX_SUMMARY = 3000          # 摘要硬上限（字）
SKIP_TAG = "SKIP(not_built)"
META_RE = re.compile(r"<!--\s*RELEASE-META:\s*(\{.*?\})\s*-->")
CRITERIA_TIMEOUT = int(os.environ.get("RELEASE_CRITERIA_TIMEOUT") or "900")
# 只影响输出形状（便于机械解析），不改变判据语义；模式仍固定 --check / --negctl。
CRITERIA_EXTRA = {
    "criteria-01-resolve-dispatch.py": {"--check": ["--json"], "--negctl": ["--json"]},
    "criteria-02-schedule-registry.py": {"--check": ["--json-only"], "--negctl": ["--json-only"]},
}

# ①–⑥ 的判据真源：工具 + 该工具 JSON 里的 criterion 号。
# ③④ 共用一个工具、⑤⑥ 共用一个工具 ⇒ 同一进程的聚合 rc 不等于单条 rc，
# 所以每条 rc 取「该 criterion 在 JSON 里的结论」折算（PASS⇒0 / 其它⇒1）；
# 有自报 rc 的（①②）优先用自报 rc，并与结论做机械一致性校验。
CRITERIA_SPECS = [
    {"id": "S0-1", "name": "① 名称解析与派单",
     "tool": "criteria-01-resolve-dispatch.py", "criterion": "STEP0-1"},
    {"id": "S0-2", "name": "② 调度持久登记表",
     "tool": "criteria-02-schedule-registry.py", "criterion": "STEP0-2"},
    {"id": "S0-3", "name": "③ 接单判定",
     "tool": "criteria-03-04-ack-dedupe.py", "criterion": "STEP0-3"},
    {"id": "S0-4", "name": "④ 入队去重",
     "tool": "criteria-03-04-ack-dedupe.py", "criterion": "STEP0-4"},
    {"id": "S0-5", "name": "⑤ 闭环 rc 契约",
     "tool": "criteria-05-06-closure-zombie.py", "criterion": "STEP0-5"},
    {"id": "S0-6", "name": "⑥ 僵尸可见性",
     "tool": "criteria-05-06-closure-zombie.py", "criterion": "STEP0-6"},
]
# 去重保序：四个判据工具各跑一次 --check / 一次 --negctl。
CRITERIA_TOOLS = []
for _s in CRITERIA_SPECS:
    if _s["tool"] not in CRITERIA_TOOLS:
        CRITERIA_TOOLS.append(_s["tool"])
NEGCTL_ID = "S0-7"
NEGCTL_NAME = "⑦ 负控自证：①–⑥ 注入故障 ⇒ 判据必须报红"
PASS_WORDS = ("PASS", "PASSED", "GREEN", "OK", "TRUE")


# ---------------------------------------------------------------- 基础工具

def now_dt() -> datetime:
    raw = (os.environ.get("RELEASE_NOW") or "").strip()
    if raw:
        dt = datetime.fromisoformat(raw)
        return dt if dt.tzinfo else dt.replace(tzinfo=TZ)
    return datetime.now(TZ)


def relpath(p) -> str:
    """仓库内路径打印成相对路径（argv 可复制粘贴），仓库外保留绝对路径。"""
    p = Path(p)
    try:
        return str(p.resolve().relative_to(ROOT.resolve()))
    except Exception:
        return str(p)


def hour_window(dt: datetime):
    start = dt.replace(minute=0, second=0, microsecond=0)
    return start, start + timedelta(hours=1)


def week_window(dt: datetime):
    start = (dt - timedelta(days=dt.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return start, dt


def base_version(dt: datetime) -> str:
    return "STEP0-R" + dt.strftime("%Y%m%d-%H")


def repo_root() -> Path | None:
    env = (os.environ.get("RELEASE_REPO") or "").strip()
    if env:
        return Path(env)
    try:
        r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--show-toplevel"],
                           capture_output=True, text=True, timeout=30)
        if r.returncode == 0 and r.stdout.strip():
            return Path(r.stdout.strip())
    except Exception:
        pass
    return None


def git_commits(repo: Path | None, since: datetime, until: datetime):
    """返回 (commits, note)。note 非空表示 git 侧不可用/非 0 退出 —— 必须如实写进发布件。"""
    if repo is None:
        return [], "git 不可用：RELEASE_REPO 未给且 `git rev-parse --show-toplevel` 失败（rc≠0）"
    cmd = ["git", "-C", str(repo), "log",
           "--since=%s" % since.isoformat(), "--until=%s" % until.isoformat(),
           "--pretty=format:%H%x1f%cI%x1f%s", "--", "."]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    except Exception as e:                                    # noqa: BLE001
        return [], "git log 执行异常：%s" % e
    if r.returncode != 0:
        return [], "git log rc=%d：%s" % (r.returncode, (r.stderr or "").strip()[:200])
    out = []
    for line in r.stdout.splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f")
        if len(parts) < 3:
            continue
        out.append({"sha": parts[0][:12], "ts": parts[1], "subject": parts[2]})
    return out, ""


# ---------------------------------------------------------------- 判据（显式模式）

def _run_criteria_tool(tool_name: str, mode: str):
    """跑一个判据件，只接受 --check / --negctl（禁止裸调用）。

    返回 {tool, mode, cmd, rc, out, err, state}；state ∈ ok/missing/timeout/error。
    """
    if mode not in ("--check", "--negctl"):
        raise ValueError("判据模式只允许 --check / --negctl，收到 %r" % mode)
    path = ROOT / "tools" / tool_name
    extra = (CRITERIA_EXTRA.get(tool_name) or {}).get(mode, [])
    shown = "python3 %s %s%s" % (relpath(path), mode, (" " + " ".join(extra)) if extra else "")
    rec = {"tool": tool_name, "mode": mode, "cmd": shown,
           "rc": 127, "out": "", "err": "", "state": "ok"}
    if not path.exists():
        rec.update({"state": "missing", "rc": 127, "err": "判据工具不存在：%s" % relpath(path)})
        return rec
    cmd = [sys.executable, str(path), mode] + list(extra)
    try:
        r = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           timeout=CRITERIA_TIMEOUT)
        rec.update({"rc": r.returncode, "out": r.stdout or "", "err": r.stderr or ""})
    except subprocess.TimeoutExpired:
        rec.update({"state": "timeout", "rc": 124,
                    "err": "超时（>%d 秒）：%s" % (CRITERIA_TIMEOUT, shown)})
    except Exception as e:                                     # noqa: BLE001
        rec.update({"state": "error", "rc": 127, "err": "执行异常：%s" % e})
    return rec


def _json_objects(text: str):
    """把工具 stdout 里所有 JSON 对象取出来（单对象/数组/一行一个都认）。"""
    text = (text or "").strip()
    if not text:
        return []
    try:
        whole = json.loads(text)
        if isinstance(whole, dict):
            return [whole]
        if isinstance(whole, list):
            return [x for x in whole if isinstance(x, dict)]
    except Exception:                                          # noqa: BLE001
        pass
    objs = []
    for line in text.splitlines():
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            d = json.loads(s)
        except Exception:                                      # noqa: BLE001
            continue
        if isinstance(d, dict):
            objs.append(d)
    return objs


def _criterion_view(objs, criterion: str):
    """在工具 JSON 里定位某条判据：返回 (本条对象, 其父对象或 None)。

    兼容三种现形形状：
      · 单条对象（criterion=STEP0-1）
      · 一行一个 JSON（STEP0-5 / STEP0-6 各一行）
      · 聚合对象 {criteria:[{criterion:..., verdict:..., checks/negctl:[...]}]}
    """
    cid = criterion.upper()
    for o in objs:
        if str(o.get("criterion", "")).upper() == cid:
            return o, None
        for key in ("criteria", "items", "results", "checks"):
            for e in o.get(key) or []:
                if isinstance(e, dict) and str(e.get("criterion", "")).upper() == cid:
                    return e, o
    return None, None


def _upper_verdict(obj) -> str:
    if not isinstance(obj, dict):
        return ""
    v = obj.get("verdict", obj.get("result", obj.get("state", "")))
    return str(v).strip().upper() if v is not None else ""


def _verdict_rc(word: str):
    """结论折算 rc：PASS⇒0 / 其它⇒1 / 认不出来⇒None。"""
    w = (word or "").strip().upper()
    if w in PASS_WORDS:
        return 0
    if w:
        return 1
    return None


def _state_reason(run) -> str:
    return {"missing": "判据工具不存在（未跑，不得记绿）",
            "timeout": "判据工具超时（未给出结论，不得记绿）",
            "error": "判据工具执行异常（未给出结论，不得记绿）"}.get(
                run.get("state"), "判据工具未给出可解析结论")


def _short(text, n=240) -> str:
    s = " ".join(str(text or "").split())
    return s[:n] + ("…" if len(s) > n else "")


def _item_note(entry, parent=None) -> str:
    """红行的证据摘要：先取失败的 checks（② 的 C4_UNIT_LIVENESS 13/13 就在这里），
    再补该工具特有的失败码。只写机器可读字段，不臆造。"""
    parts = []
    checks = entry.get("checks") if isinstance(entry.get("checks"), list) else []
    for c in checks:
        if not isinstance(c, dict) or c.get("ok") is not False:
            continue
        cid = str(c.get("id") or c.get("criterion") or "check")
        detail = str(c.get("detail") or c.get("title") or "")
        m = re.search(r"\d+/\d+", detail)
        if m:
            parts.append("%s %s 未通过（%s）" % (cid, m.group(0), detail))
        else:
            parts.append("%s 未通过（%s）" % (cid, detail))
    codes = entry.get("codes") if isinstance(entry.get("codes"), dict) else {}
    for k in ("a_failed", "b_failed"):
        v = codes.get(k)
        if v:
            parts.append("%s=%s" % (k, ",".join(map(str, v)) if isinstance(v, list) else v))
    for k in ("c_e2e_closed_ok", "c_pred_closed_written", "c_pred_rc"):
        v = codes.get(k)
        if (k.endswith("_ok") and v == 0) or (k == "c_pred_rc" and isinstance(v, int) and v != 0):
            parts.append("%s=%s" % (k, v))
    for k in ("zombies", "status_zombies"):
        v = codes.get(k)
        if isinstance(v, int) and v > 0:
            parts.append("%s=%d" % (k, v))
    for inc in entry.get("incidents") or []:
        if isinstance(inc, dict) and inc.get("code"):
            parts.append("incident=%s" % inc["code"])
    return "；".join(parts)


def _make_item(spec, cmd, rc, verdict, note=""):
    return {"id": spec["id"], "name": spec["name"], "cmd": cmd,
            "expect_rc": 0, "rc": rc, "verdict": verdict, "note": note}


def collect_checks():
    """①–⑥：每个判据件跑一次 `--check`，按该 criterion 的 JSON 结论取 rc。"""
    items, problems, runs = [], [], []
    for tool_name in CRITERIA_TOOLS:
        run = _run_criteria_tool(tool_name, "--check")
        runs.append({k: run[k] for k in ("tool", "mode", "cmd", "rc", "state")})
        objs = _json_objects(run["out"])
        specs = [s for s in CRITERIA_SPECS if s["tool"] == tool_name]
        for spec in specs:
            entry, _parent = _criterion_view(objs, spec["criterion"])
            if entry is None:
                # 工具没给结构化结论时，**只认显式 --check 的进程 rc**（命令 + rc 就是证据）：
                # rc==0 ⇒ 绿（AC5：rc=0 的假判据必须显示绿）；rc≠0 ⇒ 红。
                # 注意这与旧 bug 的区别：旧代码裸调用、拿默认模式的 0 当证据；这里模式是显式的。
                # ⑦ 不适用此兜底：负控必须拿出「注入故障 ⇒ 判据红」的证据，no-op 的 rc=0 不算。
                if run["state"] != "ok":
                    note = "%s：%s" % (_state_reason(run), _short(run["err"]))
                    items.append(_make_item(spec, run["cmd"], run["rc"], "red", note))
                    continue
                if run["rc"] == 0:
                    note = ("工具未输出结构化结论；按显式 --check 的进程 rc=0 记绿"
                            "（命令 + rc 即本行证据）")
                    items.append(_make_item(spec, run["cmd"], 0, "green", note))
                else:
                    note = "判据工具 rc=%d 且未输出 %s 的结构化结论" % (
                        run["rc"], spec["criterion"])
                    items.append(_make_item(spec, run["cmd"], run["rc"], "red", note))
                continue
            word = _upper_verdict(entry)
            src_rc = entry.get("rc")
            if isinstance(src_rc, bool) or not isinstance(src_rc, int):
                src_rc = None
            derived = _verdict_rc(word)
            if derived is None:
                note = "结论字段不可识别（verdict=%r），不得记绿" % word
                rc = src_rc if src_rc is not None else run["rc"]
                items.append(_make_item(spec, run["cmd"], rc, "red", note))
                problems.append("%s：%s" % (spec["id"], note))
                continue
            if src_rc is not None and (src_rc == 0) != (derived == 0):
                # 工具自己就自相矛盾（结论 PASS 却 rc=1，或反之）⇒ 拒绝生成。
                problems.append("%s：工具自报 verdict=%s 但 rc=%d（rc↔结论不一致）" % (
                    spec["id"], word, src_rc))
            rc = src_rc if src_rc is not None else derived
            verdict = "green" if rc == 0 else "red"
            note = "" if verdict == "green" else _item_note(entry, _parent)
            items.append(_make_item(spec, run["cmd"], rc, verdict, note))
    return items, runs, problems


def _negctl_detected(tool_name, entry, criterion, run):
    """判断某条判据的 --negctl 是否证明「注入故障 ⇒ 判据报红」。

    不同判据件的负控形状不同（本函数按工具逐个复算，不猜）：
      · 01  : negctl_ok=true，且每条注入 case 自报 RED
      · 02  : negctl[] 中 expected=RED 的 case 全部 pass 且 actual=RED
      · 03/04: block.negctl[] 每条 ok=true，且 block verdict=PASS
      · 05  : verdict=PASS 且 codes.negctl_open_rc≠0 / code=E_CLOSED_NEEDS_DONE（该拒的拒了）
      · 06  : negctl_ok=true 且 negctl[].ok=true（负控下判据本身就该 RED）
    """
    if entry is None:
        if run["state"] != "ok":
            return False, _state_reason(run)
        return False, "负控输出里找不到 %s 的结论（不得当通过）" % criterion
    if tool_name == "criteria-01-resolve-dispatch.py":
        cases = [c for c in entry.get("negctl") or [] if isinstance(c, dict)]
        red = [c for c in cases if str(c.get("verdict", "")).upper() == "RED"]
        ok = entry.get("negctl_ok")
        detected = bool(cases) and len(red) == len(cases) and ok is not False
        return detected, "%d 条注入均报红；negctl_ok=%s" % (len(red), ok)
    if tool_name == "criteria-02-schedule-registry.py":
        cases = [c for c in entry.get("negctl") or [] if isinstance(c, dict)]
        red = [c for c in cases if str(c.get("expect_verdict", "")).upper() == "RED"]
        detected = (bool(red) and all(bool(c.get("pass")) and
                                      str(c.get("actual_verdict", "")).upper() == "RED"
                                      for c in red))
        summary = entry.get("negctl_summary") or {}
        return detected, ("%d 条注入故障均判红；绿基线通过=%s；负控汇总 failed=%s"
                          % (len(red), any(str(c.get("actual_verdict", "")).upper() == "GREEN"
                                            for c in cases), summary.get("failed")))
    if tool_name == "criteria-03-04-ack-dedupe.py":
        cases = [c for c in entry.get("negctl") or [] if isinstance(c, dict)]
        detected = (bool(cases) and all(c.get("ok") is True for c in cases)
                    and _verdict_rc(_upper_verdict(entry)) == 0)
        return detected, "%d 条注入均 ok=true；block verdict=%s" % (
            len(cases), _upper_verdict(entry) or "-")
    if tool_name == "criteria-05-06-closure-zombie.py":
        if criterion.upper() == "STEP0-6":
            cases = [c for c in entry.get("negctl") or [] if isinstance(c, dict)]
            detected = bool(entry.get("negctl_ok")) and bool(cases) and all(
                c.get("ok") is True for c in cases)
            return detected, "伪造未回收 run 被看见；negctl_ok=%s" % entry.get("negctl_ok")
        codes = entry.get("codes") or {}
        reject_rc = codes.get("negctl_open_rc")
        reject_code = str(codes.get("negctl_open_code") or "").upper()
        detected = (_upper_verdict(entry) == "PASS" and reject_rc not in (0, None)
                    and reject_code == "E_CLOSED_NEEDS_DONE")
        return detected, "open→closed 直跳：rc=%s code=%s verdict=%s" % (
            reject_rc, reject_code or "-", _upper_verdict(entry) or "-")
    return False, "未知判据工具：%s" % tool_name


def collect_negctl():
    """⑦：每个判据件跑一次 `--negctl`，①–⑥ 全部「注入故障报红」才绿。"""
    detail, runs = [], []
    for tool_name in CRITERIA_TOOLS:
        run = _run_criteria_tool(tool_name, "--negctl")
        runs.append({k: run[k] for k in ("tool", "mode", "cmd", "rc", "state")})
        objs = _json_objects(run["out"])
        for spec in (s for s in CRITERIA_SPECS if s["tool"] == tool_name):
            entry, _parent = _criterion_view(objs, spec["criterion"])
            detected, why = _negctl_detected(tool_name, entry, spec["criterion"], run)
            detail.append({"criterion": spec["criterion"], "tool": tool_name,
                           "detected": bool(detected), "why": why,
                           "tool_rc": run["rc"], "tool_state": run["state"]})
    detected_all = bool(detail) and all(d["detected"] for d in detail)
    rc = 0 if detected_all else 1
    cmd = "；".join("python3 tools/%s --negctl" % t for t in CRITERIA_TOOLS)
    note = "；".join("%s=%s" % (d["criterion"].replace("STEP0-", ""),
                               "RED_OK" if d["detected"] else "FAIL") for d in detail)
    item = {"id": NEGCTL_ID, "name": NEGCTL_NAME, "cmd": cmd, "expect_rc": 0,
            "rc": rc, "verdict": "green" if rc == 0 else "red", "note": note}
    return item, {"detail": detail, "runs": runs}


def collect_criteria():
    """返回 (items, meta, problems)：items 6 条 --check + 1 条 --negctl 共 7 条。"""
    check_items, check_runs, problems = collect_checks()
    neg_item, neg_meta = collect_negctl()
    items = check_items + [neg_item]
    meta = {"check_runs": check_runs, "negctl_runs": neg_meta["runs"],
            "negctl_detail": neg_meta["detail"]}
    return items, meta, problems


def validate_items(items):
    """rc ↔ 结论的机械一致性断言（发布件生成前的硬闸门）。

    任一行不满足 ⇒ 返回问题列表，调用方必须拒绝生成发布件（rc≠0）。
    """
    problems = []
    for it in items:
        iid = it.get("id")
        if not str(it.get("cmd") or "").strip():
            problems.append("%s：缺「命令」（每行必须带命令 + 实测 rc）" % iid)
        rc, verdict = it.get("rc"), it.get("verdict")
        if verdict == "skip":
            if rc != SKIP_TAG:
                problems.append("%s：结论=跳过 但 rc=%r" % (iid, rc))
            continue
        if isinstance(rc, bool) or not isinstance(rc, int):
            problems.append("%s：实测 rc 不是整数（%r）" % (iid, rc))
            continue
        if verdict == "green":
            if rc != 0:
                problems.append("%s：结论=绿 但实测 rc=%d" % (iid, rc))
        elif verdict == "red":
            if rc == 0:
                problems.append("%s：结论=红 但实测 rc=%d" % (iid, rc))
        else:
            problems.append("%s：结论取值非法（%r）" % (iid, verdict))
    return problems


# ---------------------------------------------------------------- 台账（只读）

def ledger_delta(since: datetime, until: datetime):
    """折取台账：新增（created_ts 落在窗口）/ 关闭（终态 closed 且 updated_ts 落在窗口）。只读。"""
    if not LEDGER.exists():
        return {"available": False, "new": [], "closed": [], "bad_lines": 0,
                "why": "台账不存在：%s" % relpath(LEDGER)}
    sys.path.insert(0, str(ROOT / "tools"))
    try:
        from _ledger_io import read_rows, fold_rows            # 台账折叠口径的唯一实现
    except Exception as e:                                     # noqa: BLE001
        return {"available": False, "new": [], "closed": [], "bad_lines": 0,
                "why": "台账读侧口径模块不可用：%s" % e}
    rows, bad = read_rows(str(LEDGER))
    folded, _info = fold_rows(rows)

    def in_win(ts):
        if not ts:
            return False
        try:
            d = datetime.fromisoformat(str(ts))
        except Exception:                                      # noqa: BLE001
            return False
        if d.tzinfo is None:
            d = d.replace(tzinfo=TZ)
        return since <= d < until

    new, closed = [], []
    for tid, row in folded.items():
        title = str(row.get("title") or "")
        if in_win(row.get("created_ts")):
            new.append({"id": tid, "title": title})
        if str(row.get("status") or "").lower() == "closed" and in_win(row.get("updated_ts")):
            closed.append({"id": tid, "title": title})
    new.sort(key=lambda x: x["id"])
    closed.sort(key=lambda x: x["id"])
    return {"available": True, "new": new, "closed": closed, "bad_lines": len(bad),
            "folded": len(folded), "why": ""}


# ---------------------------------------------------------------- 版本 / rev

def scan_revs(base: str):
    """返回 {rev: Path}：<base>.md 即 rev1，<base>+revN.md 即 revN。"""
    out = {}
    if not REL_DIR.exists():
        return out
    pat = re.compile(r"^" + re.escape(base) + r"(?:\+rev(\d+))?\.md$")
    for p in REL_DIR.iterdir():
        m = pat.match(p.name)
        if m:
            out[int(m.group(1) or 1)] = p
    return out


def read_meta(path: Path):
    try:
        txt = path.read_text(encoding="utf-8")
    except Exception:                                          # noqa: BLE001
        return None
    m = None
    for m2 in META_RE.finditer(txt):
        m = m2
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except Exception:                                          # noqa: BLE001
        return None


# ---------------------------------------------------------------- 渲染

def _cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def render(meta, git_hour, git_week, git_note, crit_items, crit_meta, ledger, prev_file, prev_meta):
    L = []
    A = L.append
    A("# STEP0 发布件 · %s" % meta["version"])
    A("")
    A("| 项 | 值 |")
    A("|---|---|")
    A("| 版本号 | `%s` |" % meta["version"])
    A("| 修订 | rev%d%s |" % (meta["rev"], "" if meta["rev"] == 1 else "（同小时重复发布：号不变，文件名 +rev%d）" % meta["rev"]))
    A("| 生成时间 | %s |" % meta["generated_at"])
    A("| 发布窗口（小时） | %s ~ %s |" % (meta["window"]["hour_start"], meta["window"]["hour_end"]))
    A("| 发布件路径 | `%s` |" % meta["file"])
    A("| 判据汇总 | 绿 %d ／ 红 %d ／ 跳过 %d（共 %d 条） |" % (
        meta["criteria"]["green"], meta["criteria"]["red"], meta["criteria"]["skip"],
        meta["criteria"]["total"]))
    A("| 台账 | 新增 TSK %d ／ 关闭 TSK %d |" % (len(ledger["new"]), len(ledger["closed"])))
    A("| git | 本小时 %d 提交 ／ 本周累计 %d 提交 |" % (len(git_hour), len(git_week)))
    A("")
    A("> 复算口径：本件每条判据都带「命令 + 期望 rc + 实测 rc」，且 rc 与结论机械一致")
    A("> （结论=绿 ⇒ rc==0；结论=红 ⇒ rc!=0）。①–⑥ 显式 `--check`，⑦ 显式 `--negctl`（注入故障必须报红）；")
    A("> 聚合验收 runner 不是本件的判据（自递归禁止），判据工具缺失/跑不起来一律判红，不记绿。")
    A("")

    if prev_file is not None:
        A("## 0. 本 rev 追加（相对上一版）")
        A("")
        A("上一版：`%s`（生成于 %s，rev%d）" % (
            prev_meta.get("file", relpath(prev_file)) if prev_meta else relpath(prev_file),
            prev_meta.get("generated_at", "?") if prev_meta else "?",
            prev_meta.get("rev", "?") if prev_meta else "?"))
        A("")
        since = None
        if prev_meta and prev_meta.get("generated_at"):
            try:
                since = datetime.fromisoformat(prev_meta["generated_at"])
            except Exception:                                  # noqa: BLE001
                since = None
        if since is not None:
            A("- 上一版之后新增提交：%d 条" % meta["delta"]["commits_after_prev"])
            A("- 上一版之后台账新增 TSK：%d ／ 关闭 TSK：%d" % (
                meta["delta"]["new_after_prev"], meta["delta"]["closed_after_prev"]))
        else:
            A("- 上一版缺 RELEASE-META ⇒ 无法算增量（如实标注，不猜）")
        A("- 判据已按本次发布重新实测（见 §2），不复用上一版结果")
        A("")

    A("## 1. 本次版本内容（git 提交）")
    A("")
    A("命令：`git -C <repo> log --since=%s --until=%s --pretty=format:%%h%%x09%%cI%%x09%%s -- .`" % (
        meta["window"]["hour_start"], meta["window"]["hour_end"]))
    A("")
    if git_note:
        A("> ⚠ %s" % git_note)
        A("")
    if not git_hour:
        A("本小时窗口内 0 条提交（命令运行正常时即为「本小时无提交」这一事实本身）。")
    else:
        A("| # | 提交 | 时间 | 标题 |")
        A("|---|---|---|---|")
        for i, c in enumerate(git_hour, 1):
            A("| %d | `%s` | %s | %s |" % (i, c["sha"], c["ts"], _cell(c["subject"])))
    A("")
    A("本周累计 %d 条（窗口 %s ~ %s，最近 5 条）：" % (
        len(git_week), meta["window"]["week_start"], meta["window"]["week_end"]))
    A("")
    if not git_week:
        A("（本周窗口内 0 条）")
    for c in git_week[:5]:
        A("- `%s` %s %s" % (c["sha"], c["ts"], c["subject"]))
    A("")

    A("## 2. STEP0 判据实测（%d 条：①–⑥ `--check` + ⑦ `--negctl`）" % meta["criteria"]["total"])
    A("")
    A("| # | 判据 | 命令 | 期望 rc | 实测 rc | 结论 |")
    A("|---|---|---|---|---|---|")
    sym = {"green": "绿", "red": "红", "skip": "跳过"}
    for i, it in enumerate(crit_items, 1):
        A("| %d | %s | `%s` | %s | %s | **%s** |" % (
            i, _cell(it["name"]), _cell(it["cmd"]), it["expect_rc"], it["rc"],
            sym.get(it["verdict"], it["verdict"])))
    A("")
    A("> ③④ 共用一次 `criteria-03-04-ack-dedupe.py --check`、⑤⑥ 共用一次 "
      "`criteria-05-06-closure-zombie.py --check`；")
    A("> 多判据工具的「本条 rc」取该 criterion 的 JSON 结论折算（PASS⇒0 / 其它⇒1），"
      "工具聚合进程 rc 见 §2.1，两者分开记。")
    A("")
    A("### 2.1 判据工具的进程 rc（复算入口）")
    A("")
    A("| 工具 | 模式 | 命令 | 进程 rc |")
    A("|---|---|---|---|")
    for r in (crit_meta.get("check_runs") or []) + (crit_meta.get("negctl_runs") or []):
        A("| `tools/%s` | `%s` | `%s` | %s |" % (
            _cell(r.get("tool")), _cell(r.get("mode")), _cell(r.get("cmd")), r.get("rc")))
    A("")
    A("> ② 的 `--negctl` 在 timer 全停的现场仍回进程 rc=1（真实态红）；负控是否有效看 §2.2 的"
      "「负控结论」，不看该进程 rc。")
    A("")
    A("### 2.2 ⑦ 负控明细（注入故障 ⇒ 判据必须报红）")
    A("")
    A("| 判据 | 工具 | 命令 | 进程 rc | 负控结论 |")
    A("|---|---|---|---|---|")
    _run_by_tool = {r.get("tool"): r for r in (crit_meta.get("negctl_runs") or [])}
    for d in crit_meta.get("negctl_detail") or []:
        _r = _run_by_tool.get(d.get("tool")) or {}
        A("| %s | `tools/%s` | `%s` | %s | %s（%s） |" % (
            d.get("criterion"), _cell(d.get("tool")), _cell(_r.get("cmd")), d.get("tool_rc"),
            "RED_OK" if d.get("detected") else "**FAIL**", _cell(d.get("why"))))
    A("")
    A("判据行一致性自检：通过（每行含「命令 + 实测 rc」；绿行 rc==0，红行 rc!=0）。")
    notes = [it for it in crit_items if it.get("note")]
    if notes:
        A("")
        for it in notes:
            A("- `%s`：%s" % (it["id"], it["note"]))
    A("")

    A("## 3. 台账变化（只读折取）")
    A("")
    A("命令：读 `%s`，按 `tools/_ledger_io.fold_rows` 折叠（后行覆盖同键、缺席键继承），"
      "新增=created_ts 落窗口，关闭=status=closed 且 updated_ts 落窗口。" % relpath(LEDGER))
    A("")
    if not ledger["available"]:
        A("> ⚠ %s" % ledger["why"])
    else:
        A("- 新增 TSK：%d 条" % len(ledger["new"]))
        for r in ledger["new"][:20]:
            A("  - `%s` %s" % (r["id"], r["title"]))
        if len(ledger["new"]) > 20:
            A("  - …另 %d 条（见台账）" % (len(ledger["new"]) - 20))
        A("- 关闭 TSK：%d 条" % len(ledger["closed"]))
        for r in ledger["closed"][:20]:
            A("  - `%s` %s" % (r["id"], r["title"]))
        if len(ledger["closed"]) > 20:
            A("  - …另 %d 条（见台账）" % (len(ledger["closed"]) - 20))
        A("- 折叠卡片数：%d；坏行：%d" % (ledger.get("folded", 0), ledger.get("bad_lines", 0)))
    A("")
    A("## 4. 复算入口")
    A("")
    A("```bash")
    A("python3 tools/release-publish.py --prepare            # 重跑本小时发布件")
    A("python3 tools/release-publish.py --notify --dry-run   # 只打印通知 argv，不发")
    A("```")
    A("")
    A("<!-- RELEASE-META: %s -->" % json.dumps(meta, ensure_ascii=False, sort_keys=True))
    A("")
    return "\n".join(L)


# ---------------------------------------------------------------- prepare

def do_prepare(dt: datetime):
    base = base_version(dt)
    REL_DIR.mkdir(parents=True, exist_ok=True)
    revs = scan_revs(base)
    rev = (max(revs) + 1) if revs else 1
    prev_file = revs.get(rev - 1) if rev > 1 else None
    prev_meta = read_meta(prev_file) if prev_file else None
    fname = base + (".md" if rev == 1 else "+rev%d.md" % rev)
    target = REL_DIR / fname

    hs, he = hour_window(dt)
    ws, we = week_window(dt)
    repo = repo_root()
    git_hour, note_hour = git_commits(repo, hs, he)
    git_week, note_week = git_commits(repo, ws, we)
    git_note = "；".join(x for x in (note_hour, note_week) if x)

    crit_items, crit_meta, problems = collect_criteria()

    # 自测钩子：证明「rc↔结论不一致 / 缺命令 ⇒ 拒绝生成」这条断言真的会拦。
    if os.environ.get("RELEASE_TEST_INCONSISTENT") == "1":
        for it in crit_items:
            if it["verdict"] == "green":
                it["rc"] = 1
                break
    if os.environ.get("RELEASE_TEST_NO_CMD") == "1":
        crit_items[0]["cmd"] = ""

    problems = list(problems) + validate_items(crit_items)
    green = sum(1 for x in crit_items if x["verdict"] == "green")
    red = sum(1 for x in crit_items if x["verdict"] == "red")
    skip = sum(1 for x in crit_items if x["verdict"] == "skip")

    if problems:
        # 机制硬闸门：自相矛盾的判据行不许落盘（宁可不出件，也不写「绿但 rc=1」）。
        print("[release-publish] 判据行未通过 rc↔结论一致性断言，拒绝生成发布件：", file=sys.stderr)
        for x in problems:
            print("  - " + x, file=sys.stderr)
        return 1, {"version": base, "file": None,
                   "criteria": {"green": green, "red": red, "skip": skip},
                   "notified": False, "chat_id": None,
                   "error": "INCONSISTENT_CRITERIA", "violations": problems}

    ledger = ledger_delta(hs, he)

    delta = {"commits_after_prev": 0, "new_after_prev": 0, "closed_after_prev": 0}
    if prev_meta and prev_meta.get("generated_at"):
        try:
            since = datetime.fromisoformat(prev_meta["generated_at"])
            if since.tzinfo is None:
                since = since.replace(tzinfo=TZ)
            c_after, _n = git_commits(repo, since, dt)
            l_after = ledger_delta(since, dt)
            delta = {"commits_after_prev": len(c_after),
                     "new_after_prev": len(l_after["new"]),
                     "closed_after_prev": len(l_after["closed"])}
        except Exception:                                      # noqa: BLE001
            pass

    meta = {
        "version": base, "rev": rev, "file": relpath(target),
        "generated_at": dt.isoformat(),
        "window": {"hour_start": hs.isoformat(), "hour_end": he.isoformat(),
                   "week_start": ws.isoformat(), "week_end": we.isoformat()},
        "criteria": {"total": len(crit_items), "green": green, "red": red, "skip": skip,
                     "items": [{k: x[k] for k in
                                ("id", "name", "cmd", "expect_rc", "rc", "verdict", "note")}
                               for x in crit_items],
                     "consistency": "ok"},
        "criteria_runs": {"check": crit_meta.get("check_runs") or [],
                          "negctl": crit_meta.get("negctl_runs") or []},
        "negctl_detail": crit_meta.get("negctl_detail") or [],
        "ledger": {"new": len(ledger["new"]), "closed": len(ledger["closed"]),
                   "available": ledger["available"]},
        "git": {"hour": len(git_hour), "week": len(git_week)},
        "delta": delta,
        "prev": relpath(prev_file) if prev_file else None,
    }

    text = render(meta, git_hour, git_week, git_note, crit_items, crit_meta, ledger,
                  prev_file, prev_meta)
    if target.exists():                                        # 同一 rev 并发重跑：不覆盖已完成件
        print("[release-publish] 目标已存在，拒绝覆盖：%s" % relpath(target), file=sys.stderr)
        return 1, {"version": base, "file": relpath(target),
                   "criteria": {"green": green, "red": red, "skip": skip},
                   "notified": False, "chat_id": None,
                   "error": "TARGET_EXISTS"}
    target.write_text(text, encoding="utf-8")
    return 0, {"version": base, "file": relpath(target),
               "criteria": {"green": green, "red": red, "skip": skip},
               "notified": False, "chat_id": None, "consistency": "ok"}


# ---------------------------------------------------------------- notify

def latest_release(version: str | None) -> Path | None:
    if version:
        revs = scan_revs(version)
        if not revs:
            return None
        return revs[max(revs)]
    if not REL_DIR.exists():
        return None
    files = [p for p in REL_DIR.glob("*.md") if META_RE.search(p.read_text(encoding="utf-8", errors="ignore"))]
    if not files:
        return None
    return max(files, key=lambda p: p.stat().st_mtime)


def truncate(text: str, limit: int):
    if len(text) <= limit:
        return text, False
    mark = "\n…[已截断：原文 %d 字 → 上限 %d 字]" % (len(text), limit)
    keep = max(0, limit - len(mark))
    return text[:keep] + mark, True


def build_summary(meta: dict, file_rel: str, limit: int):
    c = meta.get("criteria", {})
    items = c.get("items") or []
    L = ["【发布】%s（rev%s）" % (meta.get("version"), meta.get("rev", 1)),
         "发布件：%s" % file_rel,
         "判据：绿 %s ／ 红 %s ／ 跳过 %s（共 %s 条）" % (
             c.get("green"), c.get("red"), c.get("skip"), c.get("total", len(items))),
         "逐条结论："]
    for it in items:
        L.append("- %s %s｜cmd: %s｜期望 rc=%s｜实测 rc=%s" % (
            it.get("id"), str(it.get("verdict", "")).upper(), it.get("cmd"),
            it.get("expect_rc"), it.get("rc")))
    led = meta.get("ledger", {})
    git = meta.get("git", {})
    L.append("台账：新增 TSK %s ／ 关闭 TSK %s｜git：本小时 %s ／ 本周 %s" % (
        led.get("new"), led.get("closed"), git.get("hour"), git.get("week")))
    L.append("复算口径：每条给「命令 + 期望 rc + 实测 rc」；未跑的判据写 SKIP(not_built)，不记绿。")
    L.append("请验收：核对发布件后回执（本件由 release-publish.py 生成，可重跑复算）。")
    text = "\n".join(L)
    return truncate(text, limit)


def build_argv(text: str):
    agchat = "tools/ag-chat.py" if AGCHAT.resolve() == (ROOT / "tools" / "ag-chat.py").resolve() else str(AGCHAT)
    return ["python3", agchat, "send", "--to", NOTIFY_TO, "--delivery", "defer",
            "--text", text]


def do_notify(version, file_arg, dry_run, limit, json_mode):
    target = Path(file_arg) if file_arg else latest_release(version)
    if target is None or not target.exists():
        print("[release-publish] 找不到发布件（先 --prepare，或给 --file/--version）", file=sys.stderr)
        return 2, None, None
    meta = read_meta(target)
    if meta is None:
        print("[release-publish] 发布件缺 RELEASE-META：%s" % target, file=sys.stderr)
        return 2, None, None
    file_rel = relpath(target)
    text, truncated = build_summary(meta, file_rel, limit)
    argv = build_argv(text)

    out = {"version": meta.get("version"), "file": file_rel,
           "criteria": {"green": meta["criteria"]["green"], "red": meta["criteria"]["red"],
                        "skip": meta["criteria"]["skip"]},
           "notified": False, "chat_id": None}

    if dry_run:
        if not json_mode:
            print("[dry-run] 未发送（--dry-run：只打印 argv 与文本）")
            print("[argv] " + shlex.join(argv))
            print("[text]%s" % ("" if not truncated else "（已截断至 %d 字）" % limit))
            print(text)
            print("[chars] %d / 上限 %d" % (len(text), limit))
        return 0, out, {"argv": argv, "text": text, "truncated": truncated, "dry_run": True}

    if not AGCHAT.exists():
        print("[release-publish] 通知通道不存在：%s（dry-run 不需要它，真发需要）" % AGCHAT,
              file=sys.stderr)
        return 2, out, None
    try:
        r = subprocess.run(argv, cwd=str(ROOT), capture_output=True, text=True, timeout=180)
    except Exception as e:                                     # noqa: BLE001
        print("[release-publish] 通知失败（异常）：%s" % e, file=sys.stderr)
        return 1, out, None
    res = {}
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                res = json.loads(line)
                break
            except Exception:                                  # noqa: BLE001
                continue
    chat_id = res.get("chat_id")
    notified = bool(chat_id) and r.returncode not in (1, 4, 14, 20, 65)
    out.update({"notified": notified, "chat_id": chat_id})
    if not json_mode:
        print("[notify] rc=%d chat_id=%s notified=%s to=%s" % (
            r.returncode, chat_id, notified, NOTIFY_TO))
        if r.returncode != 0:
            print((r.stdout or "")[:800], file=sys.stderr)
    if not notified:
        print("[release-publish] 通知未成立（rc=%d，见上）" % r.returncode, file=sys.stderr)
        return 1, out, None
    return 0, out, None


# ---------------------------------------------------------------- main

def main(argv=None):
    p = argparse.ArgumentParser(description="每小时发布一个版本并通知 VP 验收")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--prepare", action="store_true", help="采集发布内容并生成发布件")
    g.add_argument("--notify", action="store_true", help="把发布件摘要通知 VP")
    p.add_argument("--version", help="指定版本号（默认：notify 取最新发布件；prepare 由当前小时推出）")
    p.add_argument("--file", help="指定发布件路径（notify 用）")
    p.add_argument("--dry-run", action="store_true", help="notify 只打印 argv 与文本，不真发")
    p.add_argument("--max-chars", type=int, default=MAX_SUMMARY,
                   help="摘要上限（默认 %d，最大 %d）" % (MAX_SUMMARY, MAX_SUMMARY))
    p.add_argument("--json", action="store_true", help="单行 JSON 输出")
    a = p.parse_args(argv)

    limit = max(200, min(int(a.max_chars), MAX_SUMMARY))
    if a.prepare:
        rc, out = do_prepare(now_dt())
    else:
        rc, out, extra = do_notify(a.version, a.file, a.dry_run, limit, a.json)
        if out is None:
            return rc
        if not a.json and a.dry_run and extra:
            pass                      # dry-run 已自行打印 argv 与文本
    if out is None:
        return rc
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    elif a.prepare:
        c = out["criteria"]
        if rc != 0:
            print("[prepare] 未生成发布件（rc=%d，%s）" % (rc, out.get("error") or "未知原因"))
            for v in out.get("violations") or []:
                print("  - " + v)
        else:
            print("[prepare] %s → %s" % (out["version"], out["file"]))
            print("[prepare] 判据：绿 %d ／ 红 %d ／ 跳过 %d" % (c["green"], c["red"], c["skip"]))
            print("[prepare] 下一步（真发时机由父会话决定）：python3 tools/release-publish.py --notify --dry-run")
    return rc


if __name__ == "__main__":
    sys.exit(main())
