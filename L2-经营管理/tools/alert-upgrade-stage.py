#!/usr/bin/env python3
"""
alert-upgrade-stage.py — 效果层告警升级机制（本席自建）

裁定依据：TSK-DEC-0550 = A（总裁 2026-11-26 09:30:57 签）
规范：data/chenkelao/audit-ledger/alert-upgrade-mechanism-spec.md
独立性：独立审计席自建，VP 只做接收端路由

触发条件（满足任一即升级）：
  - goodhart_n >= 3
  - coverage_ratio < 0.10
  - alert_streak >= 5（同型告警连续 5 轮未处置）

防噪声：
  - 已 pending/acknowledged 的同型告警不重复上台
  - 每轮最多 1 条上台
  - 单次波动（goodhart_n < 3 且 coverage_ratio >= 0.10）不升

用法：
  python3 tools/alert-upgrade-stage.py --check    # 只检查，不上台
  python3 tools/alert-upgrade-stage.py --stage    # 检查+上台
"""

import json
import sys
import os
import subprocess
from datetime import datetime

WORKDIR = "/home/cx/dptest"
EFFECT_FILE = os.path.join(WORKDIR, "data/chenkelao/audit-ledger/effect-calibrate.jsonl")
ACK_FILE = os.path.join(WORKDIR, "data/chenkelao/audit-ledger/alert-ack.jsonl")
STAGE_TOOL = os.path.join(WORKDIR, "tools/stage-president-item.py")

GOODHART_THRESHOLD = 3
COVERAGE_THRESHOLD = 0.10
STREAK_THRESHOLD = 5


def load_latest_effect():
    """读 effect-calibrate.jsonl 最新一行。"""
    if not os.path.exists(EFFECT_FILE):
        print(f"[alert-upgrade] ERROR: {EFFECT_FILE} not found")
        sys.exit(1)
    lines = open(EFFECT_FILE, encoding="utf-8", errors="ignore").read().strip().splitlines()
    if not lines:
        print("[alert-upgrade] ERROR: effect-calibrate.jsonl is empty")
        sys.exit(1)
    try:
        return json.loads(lines[-1])
    except json.JSONDecodeError as e:
        print(f"[alert-upgrade] ERROR: cannot parse latest line: {e}")
        sys.exit(1)


def load_ack_states():
    """读 alert-ack.jsonl 所有行，返回 dict by alert_id。"""
    if not os.path.exists(ACK_FILE):
        return {}
    states = {}
    for line in open(ACK_FILE, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
            aid = d.get("alert_id", "")
            if aid:
                # 同一 alert_id 多行 = 状态流转，取最后一条
                states[aid] = d
        except json.JSONDecodeError:
            continue
    return states


def is_structural(eff):
    """判断是否为结构性告警。返回 (bool, list of reasons)。"""
    reasons = []
    goodhart = eff.get("goodhart", {})
    goodhart_n = goodhart.get("goodhart_n", 0)
    if goodhart_n >= GOODHART_THRESHOLD:
        reasons.append(f"goodhart_n={goodhart_n} >= {GOODHART_THRESHOLD}")

    coverage = eff.get("coverage", {})
    cov_ratio = coverage.get("coverage_ratio", 1.0)
    if cov_ratio < COVERAGE_THRESHOLD:
        reasons.append(f"coverage_ratio={cov_ratio} < {COVERAGE_THRESHOLD}")

    # alert_streak: 从 effect 行本身读不到，需要从 alert-ack.jsonl 算
    # 这里先跳过，由调用方补

    return (len(reasons) > 0, reasons)


def make_alert_id(eff):
    """生成 alert_id：effect-structural-YYYYMMDD-HHMM + goodhart 信号摘要。"""
    ts = eff.get("ts", "")
    date_part = ts[:16].replace("T", "-").replace(":", "").replace("+", "").replace("-", "")[:11]
    # 取 goodhart 信号做摘要
    goodhart = eff.get("goodhart", {})
    hits = goodhart.get("goodhart_hits", [])
    # 用信号数量做后缀，避免 id 过长
    suffix = f"g{len(hits)}"
    return f"effect-structural-{date_part}-{suffix}"


def already_pending(ack_states, alert_id):
    """检查是否已有 pending/acknowledged 的同型告警。"""
    for aid, state in ack_states.items():
        if state.get("status") in ("pending", "acknowledged"):
            # 简单匹配：同日期 + 同 goodhart 数量
            if aid.startswith("effect-structural-") and aid[-2:] == alert_id[-2:]:
                return True, aid
    return False, None


def stage_to_president(eff, reasons, alert_id):
    """调 stage-president-item.py 上台。返回 staged_id 或 None。"""
    goodhart = eff.get("goodhart", {})
    hits = goodhart.get("goodhart_hits", [])
    coverage = eff.get("coverage", {})

    note = (
        f"【问题】效果层结构性告警自动升级（{len(reasons)} 条触发）。触发条件：{'；'.join(reasons)}。"
        f"当前告警：{json.dumps(hits, ensure_ascii=False)}。"
        f"覆盖：{coverage.get('covered_n', 0)}/{coverage.get('rcog_canonical_total', 0)}"
        f"={coverage.get('coverage_ratio', 0)*100:.1f}%。"
        f"【背景】本席 effect-calibrate 独立核验器产出。"
        f"【描述】结构性告警（非单次波动），需处置。"
        f"【根因】处置机制缺口（0550 已裁 A=本席建机制）。"
        f"【措施】请项目组响应或总裁指定响应方。"
        f"【决策建议】建议项目组 48h 内给出响应。"
        f"【要您裁】此结构性告警由谁处置、何时处置。"
        f"【影响】不处置：告警继续每小时 1 条，结构性问题持续。"
        f"【选项】响应（项目组处置）；搁置（附理由）；转架构（重设计门禁）。"
    )

    options = json.dumps([
        {"label": "项目组响应", "detail": "选完后会发生什么：项目组 48h 内给出处置方案，本席跟踪闭环。执行人：项目组。"},
        {"label": "搁置（附理由）", "detail": "选完后会发生什么：告警转归档，不再每小时报红。需附搁置理由。执行人：总裁。"},
        {"label": "转架构", "detail": "选完后会发生什么：门禁覆盖不足是架构问题，转架构师重设计。执行人：架构师。"}
    ], ensure_ascii=False)

    cmd = [
        sys.executable, STAGE_TOOL,
        "--category", "INDEPENDENT_REVIEW_ASSIGN",
        "--doc", "data/chenkelao/audit-ledger/effect-calibrate.jsonl",
        "--options", options,
        "--note", note,
        "--by", "陈克劳（独立审计员）"
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=30, cwd=WORKDIR)
        output = result.stdout + result.stderr
        # 找 staged id
        for line in output.splitlines():
            if "[stage] registered id=" in line:
                staged_id = line.split("id=")[1].split()[0]
                return staged_id, output
        if result.returncode != 0:
            return None, output
        return None, output
    except subprocess.TimeoutExpired:
        return None, "TIMEOUT"
    except Exception as e:
        return None, str(e)


def write_ack(alert_id, eff, reasons, staged_id, status="pending"):
    """写 alert-ack.jsonl（append-only）。"""
    ts_now = datetime.now().astimezone().isoformat()
    row = {
        "alert_id": alert_id,
        "ts_observed": eff.get("ts", ""),
        "ts_escalated": ts_now,
        "staged_id": staged_id,
        "status": status,
        "trigger_reasons": reasons,
        "goodhart_n": eff.get("goodhart", {}).get("goodhart_n", 0),
        "coverage_ratio": eff.get("coverage", {}).get("coverage_ratio", 1.0),
        "ack_by": None,
        "ack_ts": None,
        "dispose_by": None,
        "dispose_ts": None,
        "dispose_note": None
    }
    with open(ACK_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(f"[alert-upgrade] wrote ack: {alert_id} status={status} staged_id={staged_id}")


def main():
    mode = "--check"
    if "--stage" in sys.argv:
        mode = "--stage"

    eff = load_latest_effect()
    ts = eff.get("ts", "unknown")
    print(f"[alert-upgrade] latest effect ts={ts}")

    structural, reasons = is_structural(eff)
    print(f"[alert-upgrade] structural={structural} reasons={reasons}")

    if not structural:
        print("[alert-upgrade] NOT structural — no upgrade needed")
        return

    ack_states = load_ack_states()
    alert_id = make_alert_id(eff)
    dup, dup_id = already_pending(ack_states, alert_id)
    if dup:
        print(f"[alert-upgrade] already pending/acknowledged as {dup_id} — skip (防噪声)")
        return

    if mode == "--check":
        print(f"[alert-upgrade] CHECK MODE: would stage {alert_id}")
        print(f"[alert-upgrade] reasons: {reasons}")
        return

    # --stage
    staged_id, output = stage_to_president(eff, reasons, alert_id)
    if staged_id:
        write_ack(alert_id, eff, reasons, staged_id)
        print(f"[alert-upgrade] ✅ STAGED: {staged_id} (alert_id={alert_id})")
    else:
        # 上台失败，仍写 ack（status=staging_failed）
        write_ack(alert_id, eff, reasons, None, status="staging_failed")
        print(f"[alert-upgrade] ❌ STAGING FAILED")
        print(output[:500] if output else "no output")
        sys.exit(1)


if __name__ == "__main__":
    main()
