#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""run-gate.py —— 门禁执行唯一入口（L1 预防层：角色校验）

WO: reports/wo-followup-l1-board.md 件 1
设计要点：
  1. 统一入口：门禁经本脚本执行，结果 append 到 reports/gate-run.jsonl（可复算、留痕）。
  2. 角色校验硬规则：run_by_ag 为编排器/VP（registry capability=orchestration）时，
     凡属其他席位的 gate（QA / 测试 / 验收类）一律拒绝 →
         REJECT role=orchestrator gate=<id>      exit 2
     防「编排器跑 QA」（治理规则 G-002 / G-006 / G-007；IPD 角色分工：编排器不代执行）。
  3. 判据不复制：gate 定义（id/title/command/owner）取自 data/baselines/<ver>.json 的 checks[]
     —— 该文件由 tools/baseline-build.py 生成；基线版本经 reports/baseline.json 指针解析。
     执行前调用 tools/baseline-build.py --verify 复核基线 sha256，基线被改过 → 拒绝执行。
  4. 台账 append-only（flock 串行），不改历史行；不写 verified_by（闭环不自核，红线）。

用法:
  python3 tools/run-gate.py --gate CI-11 --run-by chenxiaojiu      # → REJECT role=orchestrator exit 2
  python3 tools/run-gate.py --gate CI-11 --run-by chenzhengqiu     # → 正常执行
  python3 tools/run-gate.py CI-11 --by chenzhengqiu                # 位置式兼容
  python3 tools/run-gate.py --list                                  # 列出全部 gate（id/class/owner）
  python3 tools/run-gate.py --gate CI-01 --run-by chenfangzhu --dry-run   # 只判角色，不执行
  python3 tools/run-gate.py --gate CI-01 --run-by chenfangzhu --skip-verify  # 跳过基线完整性复核
  python3 tools/run-gate.py --gate CI-01 --run-by chenfangzhu --json       # 机器可读输出

退出码: 0=PASS, 1=FAIL(判据不过), 2=REJECT(角色/用法/基线篡改)
"""
from __future__ import annotations

import argparse
import datetime
import fcntl
import json
import os
import subprocess
import sys
import time

BASE = "/home/cx/dptest"
POINTER = os.path.join(BASE, "reports/baseline.json")
BASELINE_DIR = os.path.join(BASE, "data/baselines")
LEDGER = (os.environ.get("GATE_LEDGER") or os.path.join(BASE, "reports/gate-run.jsonl"))
# ↑ 2026-11-25 DP 判据体检 A-2：自测可经 GATE_LEDGER 指向临时账本。
#   不设置时 = 原路径，行为完全不变（向后兼容）。同 GUARD_SYS_EVENTS / TASK_REGISTRY / CEREBELLUM_* 一套姿势。
#   没有这个口子，测试件只能往生产台账写假记录；有了它，测试才能既真跑又不污染。
DRY_RUN = False  # --dry-run 的提前拒绝行仍留痕，但必须可与真执行区分（计门禁运行次数时要滤掉）
WO_ID = "UNBOUND"  # WO-AUDIT-14（C12-L4）：gate 结果行绑定 WO；新行起生效，历史行不补（台账只追加）
REGISTRY = os.path.join(BASE, "reviews-site/data/ag-capability-registry.json")
# L1 编制真源（AGENTS.md「席位→AG 映射」+ config/dispatch/roster.json）：
#   优先 roster.seat，注册表只作兜底（注册表 chenfangzhu=qa 与编制 dev 冲突，已知待总裁裁 #10）。
ROSTER = os.path.join(BASE, "config/dispatch/roster.json")
BUILD = os.path.join(BASE, "tools/baseline-build.py")

# ─── 角色策略（L1 预防层）────────────────────────────────────────────────────
# 编排器/VP 的能力标签。命中 = 不得执行其他席位的 gate。
ORCHESTRATOR_CAPS = {"orchestration"}
# 编排器拒绝的 gate 类 = QA / 测试 / 验收（WO 件1「凡属其他席位的 gate（QA/测试/验收类）」）
ORCHESTRATOR_DENY_CLASSES = {"qa", "test", "acceptance", "audit"}
# 全权限身份：总裁本人 / 独立审计席（审计需要能复跑任何门禁做独立复核）
FULL_ACCESS_AGS = {"chenputi", "president", "总裁", "陈菩提", "chenkelao", "ipd-verifier", "audit"}

QA_PREFIXES = ("G-REQ-", "G-ARCH-", "G-RR-", "G-DEC-", "G-TP-", "G-TC-")
DEV_PREFIXES = ("G-CODE-",)
TEST_WORDS = ("测试", "用例")

# roster.seat → 角色标签（编制真源；vp 即编排器/VP 席）
SEAT_ROLE = {
    "vp": "orchestrator", "dev": "dev", "test": "test", "qa": "qa", "audit": "audit",
    "arch": "arch", "syseng": "syseng", "req": "req", "ccb": "ccb", "probe": "probe",
    "president": "president", "mkt": "mkt",
}

ROLE_LABEL = {
    "orchestration": "orchestrator",
    "qa": "qa",
    "dev": "dev",
    "req": "req",
    "arch": "arch",
    "probe": "probe",
    "test": "test",
    "general": "general",
    "mkt": "mkt",
    "president": "president",
    "audit": "audit",
}


# ─── 基线（gate 定义真源）────────────────────────────────────────────────────
def load_baseline():
    """读 reports/baseline.json 指针 → data/baselines/<ver>.json。返回 (version, path, data)。"""
    if not os.path.isfile(POINTER):
        raise SystemExit(f"❌ 缺少基线指针 {POINTER}")
    ptr = json.load(open(POINTER, encoding="utf-8"))
    ver = ptr.get("baseline_version")
    if not ver:
        raise SystemExit(f"❌ 基线指针无 baseline_version: {POINTER}")
    path = os.path.join(BASELINE_DIR, f"{ver}.json")
    if not os.path.isfile(path):
        raise SystemExit(f"❌ 基线文件不存在: {path}（先跑 tools/baseline-build.py --build）")
    data = json.load(open(path, encoding="utf-8"))
    if not isinstance(data.get("checks"), list):
        raise SystemExit(f"❌ 基线无 checks[]: {path}")
    return ver, path, data


def verify_baseline(path):
    """调用 tools/baseline-build.py --verify（不复制 sha256 逻辑）。返回 (ok, 输出摘要)。"""
    if not os.path.isfile(BUILD):
        return False, f"缺少 {BUILD}"
    try:
        p = subprocess.run([sys.executable, BUILD, "--verify", path],
                           capture_output=True, timeout=120, cwd=BASE)
    except Exception as e:  # noqa: BLE001
        return False, f"verify 执行异常: {e}"
    out = (p.stdout + p.stderr).decode("utf-8", "replace").strip()
    return p.returncode == 0, out[-400:]


# ─── 角色 ────────────────────────────────────────────────────────────────────
def load_registry():
    if not os.path.isfile(REGISTRY):
        return {}
    try:
        d = json.load(open(REGISTRY, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    entries = d.get("entries", d if isinstance(d, list) else d.get("seats", []))
    cap = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        ag = e.get("ag") or e.get("id")
        if ag and ag not in cap:            # 先出现者优先（与 serve.py 同口径：去重取首条）
            cap[ag] = e.get("capability", "unknown")
    return cap


def load_roster_seats():
    """config/dispatch/roster.json → ag → (seat, capabilities)。编排真源（编制表）。"""
    if not os.path.isfile(ROSTER):
        return {}
    try:
        d = json.load(open(ROSTER, encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}
    out = {}
    for a in d.get("ags", []):
        if isinstance(a, dict) and a.get("id"):
            out[str(a["id"])] = (a.get("seat"), a.get("capabilities") or [])
    return out


def resolve_role(ag):
    """ag → (role_label, capability)。不在编制 → ('unknown', None)。

    判定优先级（L1 编制真源优先）：
      1. 总裁/独立审计席（全权限身份）；
      2. roster.seat（config/dispatch/roster.json，编制表真源）→ vp=orchestrator / dev / test / audit …
      3. 注册表 capability（ag-capability-registry.json）兜底（roster 缺该席时）。
    注意：注册表存在已知偏离（如 chenfangzhu=qa 而编制=dev），故不得覆盖 roster。
    """
    row = str(ag or "").strip()
    if row.lower() in FULL_ACCESS_AGS:
        return "president" if "puti" in row.lower() or row in ("president", "总裁") else "audit", "full"
    seat, caps = load_roster_seats().get(row, (None, []))
    if seat:
        return SEAT_ROLE.get(str(seat), str(seat)), f"seat:{seat}"
    cap = load_registry().get(row)
    if not cap:
        return "unknown", None
    return ROLE_LABEL.get(cap, cap), cap


# ─── gate 分类 ───────────────────────────────────────────────────────────────
def classify(check):
    """由基线 check 的既有字段推导 gate 类。优先级：验收 tier > 清单前缀 > 标题词 > 构建默认。"""
    cid = str(check.get("id", ""))
    title = str(check.get("title", ""))
    if str(check.get("tier", "")) == "acceptance":
        return "acceptance"
    if str(check.get("tier", "")) == "audit" or "审计" in title:
        return "audit"
    if cid.startswith(QA_PREFIXES):
        return "qa"
    if cid.startswith(DEV_PREFIXES):
        return "dev"
    if any(w in title for w in TEST_WORDS):
        return "test"
    return "build"


def check_authorization(role, gate_class):
    """返回 (allowed, reason)。只有编排器被硬拦（WO 件1），其余席位放行并记录角色。"""
    if role in ("president", "audit"):
        return True, ""
    if role == "unknown":
        return False, "run_by_ag 不在编制注册表（L1 编制校验失败）"
    if role in ("orchestrator",) and gate_class in ORCHESTRATOR_DENY_CLASSES:
        return False, (f"编排器不得执行属其他席位的 gate 类 [{gate_class}]："
                       f"QA/测试/验收类必须由对应席位执行（IPD 角色分工；G-002/G-006/G-007）")
    return True, ""


# ─── 台账（append-only + flock）──────────────────────────────────────────────
def append_ledger(entry):
    entry["woId"] = WO_ID
    if DRY_RUN:
        entry["dry_run"] = True
    os.makedirs(os.path.dirname(LEDGER), exist_ok=True)
    line = json.dumps(entry, ensure_ascii=False)
    lock_path = LEDGER + ".lock"
    with open(lock_path, "a", encoding="utf-8") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        try:
            with open(LEDGER, "a", encoding="utf-8") as fh:
                fh.write(line + "\n")
                fh.flush()
                os.fsync(fh.fileno())
        finally:
            fcntl.flock(lk, fcntl.LOCK_UN)


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


# ─── 主流程 ──────────────────────────────────────────────────────────────────
def main(argv=None):
    ap = argparse.ArgumentParser(add_help=True, description="门禁执行唯一入口（L1 角色校验）")
    ap.add_argument("gate_pos", nargs="?", help="gate id（位置式，兼容 run-gate.py CI-11 --by X）")
    ap.add_argument("--gate", dest="gate", help="gate id（如 CI-11 / G-REQ-02）")
    ap.add_argument("--run-by", dest="run_by", help="执行者 ag id（必填）")
    ap.add_argument("--by", dest="run_by_alias", help="同 --run-by")
    ap.add_argument("--list", action="store_true", help="列出全部 gate（id / class / owner_ag）")
    ap.add_argument("--dry-run", action="store_true", help="只做角色校验，不执行判据")
    ap.add_argument("--skip-verify", action="store_true", help="跳过基线 sha256 复核")
    ap.add_argument("--timeout", type=int, default=300, help="判据执行超时秒（默认 300）")
    ap.add_argument("--json", action="store_true", help="JSON 输出（脚本消费）")
    ap.add_argument("--wo", dest="wo", default=None,
                    help="工单 id（WO-AUDIT-14：gate 结果绑定 WO；缺省取 env WO_ID 或 UNBOUND）")
    args = ap.parse_args(argv)

    global WO_ID, DRY_RUN
    WO_ID = (args.wo or os.environ.get("WO_ID") or "UNBOUND").strip() or "UNBOUND"
    DRY_RUN = bool(args.dry_run)

    ver, path, data = load_baseline()
    checks = {c.get("id"): c for c in data.get("checks", []) if isinstance(c, dict)}

    if args.list:
        rows = [{"gate": cid, "class": classify(c), "tier": c.get("tier"),
                 "owner_ag": c.get("owner_ag"), "title": c.get("title")}
                for cid, c in checks.items()]
        if args.json:
            print(json.dumps({"baseline": ver, "gates": rows}, ensure_ascii=False, indent=1))
        else:
            print(f"baseline {ver} · {len(rows)} gates (class: build/dev/qa/test/acceptance)")
            for r in rows:
                print(f"  {r['gate']:<10} {r['class']:<10} {str(r['tier']):<10} {r['title']}")
        return 0

    gate = args.gate or args.gate_pos
    run_by = args.run_by or args.run_by_alias

    if not gate or not run_by:
        print("用法: python3 tools/run-gate.py --gate <gate-id> --run-by <ag-id> [--dry-run] [--json]")
        print("      必须显式指定 --run-by（不允许默认身份执行）")
        return 2

    if gate not in checks:
        print(f"REJECT role=? gate={gate}")
        print(f"  原因: 基线 {ver} 无此 gate（{len(checks)} 条可用，--list 查看）")
        append_ledger({"ts": now_iso(), "gate": gate, "run_by_ag": run_by, "role": "?",
                       "gate_class": None, "verdict": "REJECT", "exit_code": 2,
                       "reject_reason": "unknown_gate", "baseline_version": ver,
                       "tool": "run-gate.py v1"})
        return 2

    check = checks[gate]
    gate_class = classify(check)
    role, cap = resolve_role(run_by)
    allowed, reason = check_authorization(role, gate_class)

    if not allowed:
        print(f"REJECT role={role} gate={gate}")
        if role == "orchestrator" and gate_class in ORCHESTRATOR_DENY_CLASSES:
            # 规格要求的标准文案（编排器跑 QA/审计/测试类门禁）
            print("  角色不匹配：编排器不得执行 QA/审计/测试")
        print(f"  原因: {reason}")
        print(f"  gate 类: {gate_class} | 基线失败归因 owner_ag: {check.get('owner_ag')} | 判据: {check.get('title')}")
        if role == "orchestrator":
            print("  正确席位: 见 docs/02-org-seat-map.md（QA/测试/验收类 ≠ 编排器）")
        print(f"  确需豁免: python3 tools/stage-president-item.py --category GATE_SIGNOFF_GAP "
              f"--doc reports/gate-run.jsonl --note '编排器申请执行 {gate}' --by {run_by}")
        print(f"  已留痕: {LEDGER}（verdict=REJECT，不产生 PASS）")
        append_ledger({"ts": now_iso(), "gate": gate, "gate_title": check.get("title"),
                       "gate_class": gate_class, "run_by_ag": run_by, "role": role,
                       "capability": cap, "verdict": "REJECT", "exit_code": 2,
                       "reject_reason": reason, "baseline_version": ver,
                       "baseline_owner_ag": check.get("owner_ag"),
                       "tool": "run-gate.py v1"})
        return 2

    # 基线完整性（判据不复制：复核由 baseline-build.py 做）
    verify_ok, verify_msg = (None, "(skipped)")
    if not args.skip_verify:
        verify_ok, verify_msg = verify_baseline(path)
        if not verify_ok:
            print(f"REJECT role={role} gate={gate}")
            print(f"  原因: 基线文件 sha256 与内容不一致（被绕过 baseline-build.py 改动）: {verify_msg}")
            append_ledger({"ts": now_iso(), "gate": gate, "gate_title": check.get("title"),
                           "gate_class": gate_class, "run_by_ag": run_by, "role": role,
                           "capability": cap, "verdict": "REJECT", "exit_code": 2,
                           "reject_reason": "baseline_tampered", "baseline_version": ver,
                           "verify": verify_msg, "tool": "run-gate.py v1"})
            return 2

    command = str(check.get("command") or "")
    if not command:
        print(f"REJECT role={role} gate={gate}")
        print("  原因: 基线该项无 command（无法执行）")
        append_ledger({"ts": now_iso(), "gate": gate, "run_by_ag": run_by, "role": role,
                       "gate_class": gate_class, "verdict": "REJECT", "exit_code": 2,
                       "reject_reason": "no_command", "baseline_version": ver,
                       "tool": "run-gate.py v1"})
        return 2

    if args.dry_run:
        out = {"gate": gate, "gate_class": gate_class, "role": role, "run_by_ag": run_by,
               "verdict": "DRY-RUN", "would_run": command, "baseline_version": ver,
               "verify_ok": verify_ok}
        print(json.dumps(out, ensure_ascii=False, indent=1) if args.json else
              f"DRY-RUN gate={gate} class={gate_class} role={role} run_by={run_by}\n  command: {command}")
        return 0

    print(f"EXEC gate={gate} class={gate_class} role={role} run_by={run_by} baseline={ver}")
    t0 = time.time()
    try:
        p = subprocess.run(["bash", "-c", command], capture_output=True,
                           timeout=args.timeout, cwd=BASE)
        rc = p.returncode
        out = (p.stdout + p.stderr).decode("utf-8", "replace")
    except subprocess.TimeoutExpired:
        rc = 124
        out = f"[timeout] 判据执行超过 {args.timeout}s"
    dur = int((time.time() - t0) * 1000)
    verdict = "PASS" if rc == 0 else "FAIL"

    entry = {"ts": now_iso(), "gate": gate, "gate_title": check.get("title"),
             "gate_class": gate_class, "run_by_ag": run_by, "role": role,
             "capability": cap, "verdict": verdict, "exit_code": rc,
             "baseline_version": ver, "baseline_owner_ag": check.get("owner_ag"),
             "command": command, "duration_ms": dur,
             "output_excerpt": out[-1200:], "tool": "run-gate.py v1"}
    append_ledger(entry)

    if args.json:
        print(json.dumps({k: v for k, v in entry.items() if k != "output_excerpt"},
                         ensure_ascii=False, indent=1))
    else:
        print("--- 判据输出（尾部 1200 字）---")
        print(out[-1200:].strip() or "(无输出)")
        print(f"--- {verdict} gate={gate} exit={rc} {dur}ms run_by={run_by} role={role} ---")
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
