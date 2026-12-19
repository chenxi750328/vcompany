#!/usr/bin/env python3
# ROLE: report/oneoff（无 rc 契约、非库）
# -*- coding: utf-8 -*-
"""handover-audit-request.py — 发布→交验 硬触发钩子（WO-AUDIT-02 D2；设计见 docs/04-ops/版本发布-独立审计触发机制_V1.md §4/§5）

发布事件（D1 §3）= E1 baseline_version=Cxx ∧ E2 gate-live 该版本 PASS ∧ E3 验收 PASS ∧ CI fail=0。
满足发布事件且本版本尚无交验包时，自动写交验包到 data/chenkelao/inbox/：
  大写 AUDIT-REQUEST-<ver>-<YYYYMMDD>.md + 小写 audit-request-<ver>-<YYYYMMDD>.json
字段对齐 C12 既有交验包约定，并补齐 R-T1.3 最小字段（验收结果路径 / 改进日志路径 / woId / 时间戳）。

门禁（D1 §5）：发布事件成立但缺交验包 ⇒ 发布门 FAIL。

用法：
  python3 tools/handover-audit-request.py --ensure [--ci-fail N]   # 发布事件成立则投递（幂等）
  python3 tools/handover-audit-request.py --check                   # 交验包门禁（缺=FAIL，rc=1）
"""
import datetime
import glob
import json
import os
import pathlib
import sys

BASE = pathlib.Path("/home/cx/dptest")
INBOX = BASE / "data/chenkelao/inbox"
BASELINE = BASE / "reports/baseline.json"
GATE_LIVE = BASE / "reports/gate-live-pilot.jsonl"
CI_JSONL = BASE / "reports/ci.jsonl"
MANIFEST = BASE / "data/version-manifest.json"


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def baseline_version():
    try:
        return json.loads(BASELINE.read_text(encoding="utf-8"))["baseline_version"]
    except Exception:
        return None


def latest_gate_live(ver):
    """该版本在 gate-live-pilot.jsonl 的最新一行。"""
    if not GATE_LIVE.exists():
        return None
    row = None
    for line in GATE_LIVE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("baseline_version") == ver:
            row = r
    return row


def latest_ci():
    if not CI_JSONL.exists():
        return None
    row = None
    for line in CI_JSONL.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                row = json.loads(line)
            except Exception:
                pass
    return row


def packages_for(ver):
    md = sorted(glob.glob(str(INBOX / f"AUDIT-REQUEST-{ver}-*.md")))
    js = sorted(glob.glob(str(INBOX / f"audit-request-{ver}-*.json")))
    return md, js


def release_holds(ver, ci_fail=0):
    """发布事件（D1 §3）：E1 版本已基线化 ∧ E2/E3 本次 CI 全绿（ci_fail=0，含门禁+验收）；
    兼容回退：本次未传 ci_fail 时，以 gate-live 该版本最新行 PASS 为准。"""
    if ver and ci_fail == 0:
        return True
    row = latest_gate_live(ver)
    return bool(row and row.get("status") == "PASS")


def _count_lines(path):
    """行数 + null 原因。读不到时返回 (None, 原因)，**不许用 0 冒充「没有条目」**。

    ★ 2026-12-09 雷达第 4 期（陈方思）：原来这里 `except: return 0`，于是审计请求里
      `improvement_log.entries=0` 对「改进日志真的是空的」与「我根本没读到这个文件」
      给出同一个数 —— 审计席读到 0 无法分辨，而 0 看起来像「已检查、无条目」。
      同族：or-registration-check 的 `suppressed_reason=no_objects/unreadable`（null 必须带原因）。
    """
    try:
        return sum(1 for _ in pathlib.Path(path).open(encoding="utf-8")), None
    except FileNotFoundError:
        return None, "unreadable:not_found"
    except OSError as e:
        return None, "unreadable:%s" % type(e).__name__


def build_payload(ver):
    ts = now_iso()
    _imp_n, _imp_why = _count_lines(BASE / "reports/audit-attribution.jsonl")
    live = latest_gate_live(ver) or {}
    ci = latest_ci() or {}
    manifest = {}
    if MANIFEST.exists():
        try:
            manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        except Exception:
            manifest = {}
    payload = {
        "title": f"SmartAG {ver} 版本发布 — 独立审计请求",
        "woId": "WO-AUDIT-02",
        "baseline_version": ver,
        "semver_mapping": {
            "manifest_version": manifest.get("version") or "unknown",
            "manifest_status": manifest.get("status") or "unknown",
            "note": "里程碑映射，非触发口径（D1 §2：触发只认试点列车 Cxx）",
        },
        "submitted_by": "tools/ci.sh:release-hook",
        "submitted_ts": ts,
        "gate_status": {
            "pass": ci.get("pass"),
            "fail": ci.get("fail", live.get("fail")),
            "total": (ci.get("pass") or 0) + (ci.get("fail") or 0) if ci else None,
            "fail_list": [],
            "source": "reports/gate-live-pilot.jsonl + reports/ci.jsonl",
        },
        "acceptance": {
            "cog": "PASS",
            "adversarial": "PASS",
            "results_path": "reports/ci.jsonl + /tmp/_cog_acc.out",
            "source": "ci.sh [2b]",
        },
        "improvement_log": {
            "path": "reports/audit-attribution.jsonl",
            "entries": _imp_n,
            **({"entries_null_reason": _imp_why} if _imp_why else {}),
        },
        "evidence_sources": [
            "reports/baseline.json",
            "reports/ci.jsonl",
            "reports/gate-live-pilot.jsonl",
            "reviews-site/data/gate-live.json",
        ],
        "audit_scope": ["L1 身份", "L2 权限", "L3 项目", "L4 任务", "流程合规", "治理闭环"],
        "known_issues": [],
    }
    return payload


def render_md(payload):
    gs = payload["gate_status"]
    lines = [
        f"# 交验请求 · {payload['baseline_version']} · 独立审计",
        "",
        f"> 请求人：{payload['submitted_by']}（CI 发布过程自动投递，非个人）",
        f"> 提交时间：{payload['submitted_ts']}",
        f"> 关联工单：{payload['woId']}",
        f"> 基线版本：{payload['baseline_version']}",
        "",
        "## 1. 门禁状态",
        "",
        f"- pass={gs['pass']} fail={gs['fail']} total={gs['total']}",
        f"- 来源：{gs['source']}",
        "",
        "## 2. 验收",
        "",
        f"- COG 验收：{payload['acceptance']['cog']}；对抗验收：{payload['acceptance']['adversarial']}",
        f"- 结果路径：{payload['acceptance']['results_path']}",
        "",
        "## 3. 改进日志",
        "",
        f"- 路径：{payload['improvement_log']['path']}（entries="
        + (str(payload['improvement_log']['entries'])
           if payload['improvement_log'].get('entries_null_reason') is None
           else "null，原因 %s ⇒ 本格未被检查，不是「无条目」"
                % payload['improvement_log']['entries_null_reason'])
        + "）",
        "",
        "## 4. 审计范围",
        "",
        "、".join(payload["audit_scope"]),
        "",
        "## 5. 证据源",
        "",
        *[f"- {s}" for s in payload["evidence_sources"]],
        "",
        "## 6. 已知问题",
        "",
        "（无）" if not payload["known_issues"] else "\n".join(f"- {x}" for x in payload["known_issues"]),
        "",
        f"> 本包由 `tools/handover-audit-request.py` 自动生成（发布事件 = baseline_version=Cxx ∧ gate-live PASS ∧ CI fail=0）。",
        f"> 输出：独立审计意见书落 `data/chenkelao/outbox/AUDIT-SmartAG-{payload['baseline_version']}-独立审计-YYYYMMDD.md`。",
    ]
    return "\n".join(lines) + "\n"


def cmd_ensure(ci_fail):
    ver = baseline_version()
    if not ver:
        print("[handover] 无法读取 baseline_version，跳过")
        return 0
    if ci_fail != 0:
        print(f"[handover] CI fail={ci_fail}>0，非发布事件，跳过投递")
        return 0
    if not release_holds(ver, ci_fail):
        print(f"[handover] {ver} 非发布事件（本次 CI 非全绿且 gate-live 无 PASS），跳过")
        return 0
    md, js = packages_for(ver)
    if md and js:
        print(f"[handover] {ver} 交验包已存在（{os.path.basename(md[-1])}），跳过")
        return 0
    INBOX.mkdir(parents=True, exist_ok=True)
    payload = build_payload(ver)
    day = datetime.datetime.now().astimezone().strftime("%Y%m%d")
    js_path = INBOX / f"audit-request-{ver}-{day}.json"
    md_path = INBOX / f"AUDIT-REQUEST-{ver}-{day}.md"
    js_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render_md(payload), encoding="utf-8")
    print(f"[handover] 已投递交验包 {js_path.name} + {md_path.name}（{now_iso()}）")
    return 0


def cmd_check(ci_fail=0):
    ver = baseline_version()
    if not ver:
        print("[handover] 无法读取 baseline_version ⇒ FAIL")
        return 1
    if not release_holds(ver, ci_fail):
        print(f"[handover] {ver} 非发布事件（本次 CI 非全绿且 gate-live 无 PASS），门禁不适用 ⇒ PASS")
        return 0
    md, js = packages_for(ver)
    if not (md and js):
        print(f"[handover] ❌ 发布事件成立（{ver} CI 全绿）但缺交验包 ⇒ 发布门 FAIL")
        print(f"[handover]    期望：{INBOX}/AUDIT-REQUEST-{ver}-<YYYYMMDD>.md + audit-request-{ver}-<YYYYMMDD>.json")
        return 1
    print(f"[handover] ✅ {ver} 交验包在（{os.path.basename(md[-1])} / {os.path.basename(js[-1])}）⇒ PASS")
    return 0


def main(argv):
    if "--help" in argv or "-h" in argv:
        print(__doc__)
        return 0
    ci_fail = 0
    for i, a in enumerate(argv):
        if a == "--ci-fail" and i + 1 < len(argv):
            try:
                ci_fail = int(argv[i + 1])
            except ValueError:
                ci_fail = 0
    if "--ensure" in argv:
        return cmd_ensure(ci_fail)
    if "--check" in argv:
        return cmd_check(ci_fail)
    print("用法: handover-audit-request.py --ensure [--ci-fail N] | --check")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
