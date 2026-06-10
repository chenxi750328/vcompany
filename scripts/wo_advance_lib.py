#!/usr/bin/env python3
"""工单 DAG 推进引擎 — WO 节点完成后自动触发下一步。

pm-loop 每周期调用 tick_all_active_wos()。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

VC = Path("/home/cx/vcompany")
WO_DIR = VC / "data" / "work-orders"

import sys
if str(VC / "scripts") not in sys.path:
    sys.path.insert(0, str(VC / "scripts"))


def _now() -> str:
    return datetime.now().astimezone().isoformat()


def _load(p: Path) -> dict:
    return json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}


def _save(p: Path, d: dict) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _outbox_verdict(path_str: str | None) -> str | None:
    if not path_str:
        return None
    p = VC / path_str if not Path(path_str).is_absolute() else Path(path_str)
    if not p.is_file():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        out = (d.get("output") or "").upper()
        if "PASS" in out:
            return "PASS"
        if "FAIL" in out:
            return "FAIL"
        return "DONE" if d.get("status") == "done" else None
    except Exception:
        return None


def _find_outbox_for_review(review_id: str, member_id: str) -> str | None:
    """扫描对应 AG 的 outbox 目录，找含 reviewId 的文件。"""
    ch_map = {
        "ag-chenfangzhu": "chenfangzhu",
        "ag-chenfangsi":  "chenfangsi",
    }
    channel = ch_map.get(member_id)
    dirs = [VC / "data" / channel / "outbox"] if channel else []
    # OpenClaw AG 的结果在 ag-heartbeat-state 或调度日志，简单扫描 outbox
    for name in ["chenfangjin", "chenfangse", "cursor"]:
        dirs.append(VC / "data" / f"ag-{name}" / "outbox")
    for d in dirs:
        if not d.is_dir():
            continue
        for f in d.glob(f"*{review_id}*"):
            return str(f.relative_to(VC))
    return None


def _check_design_wo(wo: dict, contract: dict) -> dict:
    """检查设计工单的评审状态，自动推进。"""
    reviews = (contract.get("reviews") or {}).get("design_phase") or []
    all_pass = True
    any_fail = False
    updated = []
    for rev in reviews:
        outbox = rev.get("outbox")
        verdict = _outbox_verdict(outbox) if outbox else None
        if verdict is None:
            found = _find_outbox_for_review(rev["id"], rev.get("reviewer", ""))
            if found:
                rev = {**rev, "outbox": found}
                verdict = _outbox_verdict(found)
        if verdict == "PASS":
            rev = {**rev, "outbox": rev.get("outbox"), "verdict": "PASS"}
        elif verdict == "FAIL":
            any_fail = True
            all_pass = False
        elif verdict is None:
            all_pass = False
        updated.append(rev)

    return {"reviews": updated, "all_pass": all_pass, "any_fail": any_fail}


def advance_design_wo(wo_id: str = "WO-DESIGN-HEARTBEAT-V1") -> dict:
    """检查设计工单评审进度，全部 PASS 则关闭工单、解锁 dev 工单。"""
    wo_path = WO_DIR / f"{wo_id}.json"
    wo = _load(wo_path)
    if not wo or wo.get("status") in ("done", "closed"):
        return {"skipped": True, "reason": wo.get("status")}

    contract_ref = (wo.get("links") or {}).get("contractRef")
    contract_path = VC / "data" / "contracts" / "active" / f"{contract_ref}.yaml"
    if not contract_path.is_file():
        return {"skipped": True, "reason": "no_contract"}

    import yaml as _yaml  # noqa: F401
    try:
        import yaml
        contract = yaml.safe_load(contract_path.read_text(encoding="utf-8"))
    except Exception:
        # fallback: parse minimal reviews section
        contract = {}

    # 检查 feature spec 是否完成
    spec_path = VC / "docs" / "03-ipd" / "heartbeat-wo-特性设计_V1.md"
    spec_done = spec_path.is_file()

    # 检查各评审 outbox
    outboxes = {
        "sr": (wo.get("links") or {}).get("srOutbox"),
        "ar": (wo.get("links") or {}).get("arOutbox"),
        "arch": "data/chenfangzhu/outbox/rev-arch-heartbeat-v1.json",
        "feature_spec": "data/chenfangsi/outbox/feature-spec-heartbeat-v1.json",
    }
    verdicts = {k: _outbox_verdict(v) for k, v in outboxes.items()}

    # 扫描 OpenClaw 评审结果（dispatch 结果在 scheduler-dispatch-log）
    dispatch_log = VC / "data" / "scheduler-dispatch-log.jsonl"
    oc_reviews = {}
    if dispatch_log.is_file():
        for line in dispatch_log.read_text(encoding="utf-8").splitlines()[-100:]:
            try:
                row = json.loads(line)
                tid = row.get("taskId") or ""
                if "rev-sr-dev" in tid or "rev-sr-test" in tid:
                    if row.get("ok"):
                        oc_reviews[tid] = "dispatched"
            except Exception:
                pass

    actions = []

    # 特性设计说明书完成 + AR 自评 PASS
    ar_done = verdicts.get("ar") == "PASS" or verdicts.get("feature_spec") in ("PASS", "DONE")
    arch_done = verdicts.get("arch") in ("PASS", "DONE")
    oc_dispatched = bool(oc_reviews)

    if ar_done and arch_done and oc_dispatched and spec_done:
        # 所有前置满足，陈方思做最终确认
        if not (wo.get("links") or {}).get("arOutbox"):
            # 派发最终 AR 确认
            from ag_dispatch import dispatch_task  # noqa: E402
            r = dispatch_task(
                member_id="ag-chenfangsi",
                prompt=(
                    "【AR最终确认·WO-DESIGN-HEARTBEAT-V1】\n"
                    "架构评审已完成（arch_impact=yes，刷新TR1视图）；"
                    "开发+测试评审已派发。\n"
                    "请确认 AR 组件边界（AR-COMP-*）与 SR 接口（SR-IF-*）一致，"
                    "contract_gate 零违规，输出 verdict: PASS。"
                ),
                task_id="rev-ar-final-heartbeat",
                source="wo_advance",
                task_type="deep_review",
                extra={"woId": wo_id, "reviewId": "rev-ar-syseng"},
            )
            actions.append({"action": "dispatch_ar_final", "ok": r.get("ok")})

    if verdicts.get("ar") == "PASS" and verdicts.get("arch") in ("PASS", "DONE"):
        wo["status"] = "done"
        wo["updatedAt"] = _now()
        _save(wo_path, wo)
        # 解锁 dev 工单
        dev_path = WO_DIR / "WO-DEV-HEARTBEAT-WO-V1.json"
        dev = _load(dev_path)
        if dev.get("status") == "blocked":
            dev["status"] = "open"
            dev["updatedAt"] = _now()
            _save(dev_path, dev)
            actions.append({"action": "unblock_dev_wo"})

    return {
        "woId": wo_id,
        "status": wo.get("status"),
        "verdicts": verdicts,
        "spec_done": spec_done,
        "oc_dispatched": oc_dispatched,
        "actions": actions,
    }


def tick_all_active_wos() -> list[dict]:
    """pm-loop 周期入口：扫描活跃工单，自动推进。"""
    results = []
    # 设计工单推进
    r = advance_design_wo("WO-DESIGN-HEARTBEAT-V1")
    if not r.get("skipped"):
        results.append(r)
    return results
