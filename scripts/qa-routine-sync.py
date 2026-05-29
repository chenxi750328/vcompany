#!/usr/bin/env python3
"""同步 QA 例行工作状态 → data/qa-routine-status.json（看板 / API 真源）。"""
from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "qa-routine-status.json"
BASELINE = ROOT / "data" / "qa-gate-baseline.json"
TZ = timezone(timedelta(hours=8))


def now_iso() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%dT%H:%M:%S%z")


def run_cmd(cmd: list[str], timeout: int = 120) -> tuple[int, str]:
    try:
        r = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True, text=True, timeout=timeout
        )
        out = ((r.stdout or "") + (r.stderr or "")).strip()
        line = out.splitlines()[-1] if out else f"exit={r.returncode}"
        return r.returncode, line[:240]
    except subprocess.TimeoutExpired:
        return 124, "timeout"
    except Exception as e:
        return 1, str(e)[:200]


def status_from_rc(rc: int) -> str:
    if rc == 0:
        return "pass"
    if rc == 2:
        return "warn"
    return "fail"


def run_baseline_tier(tier: str) -> dict:
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts/qa-baseline-run.py"), "--tier", tier, "--json"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=300,
    )
    try:
        data = json.loads(r.stdout or "{}")
        failed = data.get("failed", 0)
        return {
            "status": "pass" if failed == 0 else "fail",
            "detail": f"failed={failed} warned={data.get('warned', 0)} skipped={data.get('skipped', 0)}",
            "results": data.get("results", []),
        }
    except json.JSONDecodeError:
        return {"status": status_from_rc(r.returncode), "detail": (r.stderr or r.stdout or "")[:200], "results": []}


def run_gate_script(script: str, args: list[str] | None = None) -> dict:
    sp = ROOT / script
    if not sp.is_file():
        return {"status": "fail", "detail": f"missing {script}"}
    if script.endswith(".sh"):
        cmd = ["bash", str(sp)]
    else:
        cmd = [sys.executable, str(sp)]
    cmd.extend(args or [])
    rc, detail = run_cmd(cmd)
    return {"status": status_from_rc(rc), "detail": detail}


def gh_last_ci() -> dict | None:
    rc, out = run_cmd(["gh", "run", "list", "--workflow=vcompany-ci", "--limit", "1", "--json", "conclusion,status,createdAt,url"], timeout=30)
    if rc != 0:
        return None
    try:
        runs = json.loads(out)
        if not runs:
            return None
        r = runs[0]
        st = r.get("conclusion") or r.get("status") or "unknown"
        return {
            "status": "pass" if st == "success" else ("fail" if st in ("failure", "cancelled") else "pending"),
            "detail": f"GitHub Actions vcompany-ci · {st}",
            "url": r.get("url"),
            "at": r.get("createdAt"),
        }
    except json.JSONDecodeError:
        return None


def gateway_smoke() -> dict:
    rc, detail = run_cmd(
        ["curl", "-sf", "--max-time", "5", "http://127.0.0.1:18793/api/health"],
        timeout=8,
    )
    if rc == 0:
        return {"status": "pass", "detail": "gateway :18793 /api/health OK"}
    return {"status": "skip", "detail": "gateway 未起或不可达（runtime 手工/运维）"}


def build_routines() -> dict:
    synced_at = now_iso()
    ci = run_baseline_tier("ci")
    gh = gh_last_ci()

    daily_build = {
        "id": "R-DAILY-BUILD",
        "category": "daily_build",
        "label": "每日构建",
        "mode": "auto",
        "owner": "ci",
        "schedule": "PR/push → GitHub Actions vcompany-ci",
        "docRef": ".github/workflows/ci.yml",
        "status": gh["status"] if gh else ci["status"],
        "detail": gh["detail"] if gh else ci["detail"],
        "lastRunAt": gh.get("at") if gh else synced_at,
        "url": gh.get("url") if gh else None,
        "note": "远端以 Actions 为准；本地 proxy=qa-baseline-run --tier ci",
    }

    auto_test = {
        "id": "R-AUTO-TEST",
        "category": "auto_test",
        "label": "自动测试（QA 地基 CI 层）",
        "mode": "auto",
        "owner": "vp",
        "schedule": "每次 PR/push BLOCK merge",
        "docRef": "scripts/qa-baseline-run.py --tier ci",
        **ci,
        "lastRunAt": synced_at,
    }

    smoke_items = []
    dfx = run_gate_script("scripts/vp-cursor-cli-dfx.sh")
    dfx["id"] = "R-SMOKE-VP-DFX"
    dfx["label"] = "VP 通道 CLI 冒烟"
    dfx["mode"] = "manual"
    dfx["owner"] = "ops"
    dfx["schedule"] = "runtime cron / 运维手跑"
    dfx["lastRunAt"] = synced_at
    smoke_items.append(dfx)

    gw = gateway_smoke()
    gw_item = {
        "id": "R-SMOKE-GATEWAY",
        "label": "OpenClaw Gateway 健康",
        "mode": "auto",
        "owner": "ops",
        "schedule": "runtime 探测",
        **gw,
        "lastRunAt": synced_at,
    }
    smoke_items.append(gw_item)

    gates = []
    if BASELINE.is_file():
        bl = json.loads(BASELINE.read_text(encoding="utf-8"))
        for g in bl.get("gates", []):
            item = {
                "id": g["id"],
                "label": g.get("summary", g["id"]),
                "tier": g.get("tier"),
                "mode": "auto" if g.get("tier") == "ci" else "manual",
                "owner": g.get("owner", "vp"),
                "script": g.get("script"),
                "requiresLocal": g.get("requiresLocal"),
            }
            if g.get("tier") == "ci":
                match = next((r for r in ci.get("results", []) if r.get("id") == g["id"]), None)
                if match:
                    item["status"] = match.get("status", "unknown")
                    item["detail"] = match.get("detail", "")
                else:
                    r = run_gate_script(g["script"], g.get("args"))
                    item.update(r)
            else:
                item["status"] = "pending"
                item["detail"] = f"{g.get('tier')} · 非 CI 自动层（手跑/hook 目标）"
            item["lastRunAt"] = synced_at
            gates.append(item)

    arch_levels = [
        {
            "id": "ARCH-L0",
            "level": "L0",
            "label": "L0 · 制品存在与 parse",
            "view": "开发（artifact）",
            "guarantees": "schema/json/registry 文件存在且 JSON 合法",
            "notGuaranteed": "字段语义、代码实现、部署拓扑",
            "scripts": ["scripts/qa-specdocs-exist.py", "scripts/qa-run-spec-items.py (verify-schema)"],
        },
        {
            "id": "ARCH-L1",
            "level": "L1",
            "label": "L1 · 逻辑视图文档结构",
            "view": "逻辑（文档）",
            "guarantees": "TR1 架构 md 含 L1–L4 分层、Adapter、invoke 契约节",
            "notGuaranteed": "代码是否遵守文档分工",
            "scripts": ["scripts/qa-arch-doc-l1.py"],
        },
        {
            "id": "ARCH-L2",
            "level": "L2",
            "label": "L2 · 接口契约级",
            "view": "逻辑（接口）+ 开发（schema）",
            "guarantees": "runtime-invoke schema 必含字段 ↔ arch-contract-baseline 冻结一致",
            "notGuaranteed": "组件分工在代码中的 import 边界；分包发布与物理部署",
            "scripts": ["scripts/qa-arch-contract-l2.py"],
        },
        {
            "id": "ARCH-L3",
            "level": "L3",
            "label": "L3 · 实现与部署级",
            "view": "进程 + 物理 + 开发（代码/分包）",
            "guarantees": "Adapter 实现存在、deploy unit 路径、subpackage 目录登记",
            "notGuaranteed": "完整 CD 流水线、运行时拓扑与生产分包（需 TR2/TR3 + hook）",
            "scripts": ["scripts/qa-arch-impl-l3.py"],
        },
    ]

    arch_checks = []
    for spec in arch_levels:
        item = {k: v for k, v in spec.items() if k != "scripts"}
        item["category"] = "arch_consistency"
        item["mode"] = "auto"
        item["owner"] = "vp"
        item["lastRunAt"] = synced_at
        statuses = []
        details = []
        for scr in spec["scripts"]:
            scr_path = scr.split()[0]
            r = run_gate_script(scr_path)
            statuses.append(r["status"])
            details.append(f"{scr_path}: {r['detail']}")
        if "fail" in statuses:
            item["status"] = "fail"
        elif "warn" in statuses:
            item["status"] = "warn"
        elif all(s == "pass" for s in statuses):
            item["status"] = "pass"
        else:
            item["status"] = "unknown"
        item["detail"] = "; ".join(details)
        arch_checks.append(item)

    # summary counts
    all_items = [daily_build, auto_test, *smoke_items, *gates, *arch_checks]
    counts = {"pass": 0, "fail": 0, "warn": 0, "skip": 0, "pending": 0}
    for it in all_items:
        st = it.get("status", "unknown")
        if st in counts:
            counts[st] += 1

    return {
        "version": "1.0",
        "syncedAt": synced_at,
        "docRef": "docs/03-ipd/QA与工程门禁基线_V1.md",
        "dashboardUrl": "/dashboard/qa-routines.html",
        "summary": counts,
        "categories": {
            "daily_build": {"label": "每日构建", "items": [daily_build]},
            "auto_test": {"label": "自动测试", "items": [auto_test]},
            "smoke": {"label": "冒烟", "items": smoke_items},
            "gates": {"label": "门禁", "items": gates},
            "arch_consistency": {"label": "架构一致性 L0–L3", "items": arch_checks},
        },
        "fourPlusOne": {
            "logic": "L1 文档 + L2 schema 契约",
            "development": "L0 artifact + L3 构建/分包路径 + CI gate 脚本",
            "process": "spawn/runtime gate（pre_spawn · G-SPAWN-ACCESS）",
            "physical": "L3 deployUnits（dashboard/gateway）· BOM 等级",
            "honestNote": "当前 L2 不能保证代码 import 边界与生产分包；L3 Adapter 实现待 TR2/TR3。",
        },
    }


def main() -> int:
    payload = build_routines()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    s = payload["summary"]
    print(f"synced {OUT.name} pass={s['pass']} fail={s['fail']} warn={s['warn']} pending={s['pending']}")
    return 1 if s["fail"] > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
