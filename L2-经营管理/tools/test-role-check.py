#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""test-role-check.py —— run-gate.py L1 预防层（角色校验）回归测试

判据（总裁 2026-10-26 指派 / goal 主线1）：
  1. 编排器/VP 席（roster.seat=vp）跑 QA / 审计 / 测试类 gate ⇒ 拒绝，exit 2，
     输出含标准文案「角色不匹配：编排器不得执行 QA/审计/测试」；
  2. 开发席跑 dev 类 gate ⇒ 通过角色层（不 REJECT）；
  3. 不误伤：编排器跑 build 类不拦；总裁/独立审计席全权限；未编制 AG 仍被 L1 编制校验拦下；
  4. 角色判定以编制真源 roster.json 为准（注册表兜底）。
     偏离用例原为 chenfangzhu（注册表=qa / 编制=dev）；该席 2026-11-20 已退役
     （落 roster._retired，load_roster_seats 只读 ags ⇒ 回落注册表 qa），用例失效。
     现改用在职开发席 chenzhengfei（编制=dev）验「编制真源判 dev」原则（0523 判据体检，陈正齐 2026-11-28）。

用法: python3 tools/test-role-check.py        # exit 0=全过
"""
import json
import subprocess
import sys
from pathlib import Path

BASE = Path("/home/cx/dptest")
RUN_GATE = [sys.executable, str(BASE / "tools/run-gate.py")]
REQUIRED_MSG = "角色不匹配：编排器不得执行 QA/审计/测试"

# ── 台账隔离（DP 判据体检 A-2，陈正齐 2026-11-25 修）─────────────────────────
# 旧版两个缺陷叠在一起：
#   ① run-gate.py 的角色拒绝分支在 --dry-run 判断**之前**就 append_ledger ⇒ 第 1 步的
#      4 个 dry=True 调用也往**生产** gate-run.jsonl 写 4 条 REJECT；第 5 步 dry=False 再写 1 条。
#      每跑一次测试，生产台账 +5 行，且与真实门禁记录同构、无任何 test 标记 ⇒ 无法区分。
#   ② 第 6 步去读生产台账**末 20 行**找 REJECT —— 那里早有历史行 ⇒ 即使 append_ledger 全坏也绿（恒绿）。
# 修法：run-gate.py:42 已支持 GATE_LEDGER 注入（同 GUARD_SYS_EVENTS 一套姿势），本测试一律写临时账本。
import os as _os
import tempfile as _tf

LEDGER_TMP = Path(_tf.mkdtemp(prefix="rc-gate-ledger-")) / "gate-run.jsonl"
LEDGER_TMP.write_text("", encoding="utf-8")
PROD_LEDGER = BASE / "reports/gate-run.jsonl"
MUT = _os.environ.get("RC_MUT", "").strip()
# ★ AC8（陈小九-VP 2026-11-29T16:44）：变异名拼错必须当场红，不许怂成基线。
#   「回显必须写在判据之前」—— 本件原先把回显写在 :120 的 if MUT == "truncate_ledger" 体**内**，
#   于是拼错时连"我收到一个不认识的变异名"都不说，直接 PASS。
#   现在：先印原值（下面这一行），再判认不认识（下一段），顺序不许反。
if MUT:
    print(f"!! 变异模式 RC_MUT={MUT}（预期出现红灯，红灯=判据有效）!!")
_KNOWN_MUTANTS = ("truncate_ledger",)
if MUT and MUT not in _KNOWN_MUTANTS:
    # rc=2 而非 rc=1：rc=1 在本判据里意为「REJECT 断言被杀死」（判据有效）；
    #   「不认识这个变异名」是**实验没做**，三者不能同码。
    print(json.dumps({"fail_kind": "E_UNKNOWN_MUTANT", "env": "RC_MUT",
                      "got": MUT, "known": list(_KNOWN_MUTANTS),
                      "why": "变异名不在已知集合 —— 本次未执行任何变异，不得按「基线通过」计"},
                     ensure_ascii=False))
    sys.exit(2)
_ENV = dict(_os.environ, GATE_LEDGER=str(LEDGER_TMP))


def _sha(p):
    import hashlib
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "<无>"


_PROD_BEFORE = _sha(PROD_LEDGER)

CHECKS = []


def check(name, cond, detail=""):
    ok = bool(cond)
    print(("PASS " if ok else "FAIL ") + name + ((" | " + str(detail)) if detail and not ok else ""))
    if not ok:
        CHECKS.append(name)


def run(gate, by, dry=True):
    cmd = RUN_GATE + ["--gate", gate, "--run-by", by]
    if dry:
        cmd += ["--dry-run", "--skip-verify"]
    p = subprocess.run(cmd, capture_output=True, text=True, cwd=str(BASE), timeout=180, env=_ENV)
    return p.returncode, p.stdout + p.stderr


def main():
    import _cli
    _cli.parse_args(prog="tools/test-role-check.py", allowed=('--dry-run', '--gate', '--run-by', '--skip-verify'),
                    description="test-role-check.py —— run-gate.py L1 预防层（角色校验）回归测试")
    # ── 1. 编排器跑 QA / 测诗 / 验收 / 审计类 ⇒ 拒绝 exit 2 + 标准文案 ──────────
    for gate, cls in (("G-REQ-02", "qa"), ("G-RR-05", "qa"), ("CI-11", "test"),
                      ("CI-15", "acceptance")):
        rc, out = run(gate, "chenxiaojiu")
        check(f"编排器 x {gate}（{cls}）⇒ exit 2", rc == 2, f"rc={rc} {out[:200]}")
        check(f"编排器 x {gate} 输出标准文案", REQUIRED_MSG in out, out[:200])
        check(f"编排器 x {gate} 不产生 PASS/EXEC", ("EXEC gate=" not in out) and ("PASS gate=" not in out), out[:200])

    # 审计类：基线暂无 tier=audit 门；用标题含「审计」的推导口径直接测 classify
    sys.path.insert(0, str(BASE / "tools"))
    import importlib.util
    spec = importlib.util.spec_from_file_location("run_gate", str(BASE / "tools/run-gate.py"))
    rg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rg)
    check("audit 类推导：tier=audit", rg.classify({"id": "X", "tier": "audit", "title": "任意"}) == "audit")
    check("audit 类推导：标题含审计", rg.classify({"id": "X", "title": "独立审计复核"}) == "audit")
    check("audit 在编排器拒单集合内", "audit" in rg.ORCHESTRATOR_DENY_CLASSES)

    # ── 2. 开发席跑 dev gate ⇒ 通过角色层 ─────────────────────────────────────
    # 开发席改用在职 chenzhengfei（chenfangzhu 已退役，见 docstring §4）
    rc, out = run("G-CODE-01", "chenzhengfei")
    check("开发席 x G-CODE-01（dev）⇒ DRY-RUN 通过", rc == 0 and "class=dev role=dev" in out, f"rc={rc} {out[:200]}")

    # 编制真源 chenzhengfei=dev ⇒ 必须按编制判 dev（注册表兜底不覆盖 roster）
    rc, out = run("G-REQ-02", "chenzhengfei")
    check("编制真源优先：chenzhengfei 判 dev", "role=dev" in out, out[:200])
    check("非编排器跑 QA gate 不拦（仅编排器硬拦）", rc == 0, f"rc={rc} {out[:200]}")

    # ── 3. 不误伤：编排器跑 build / 总裁 / 独立审计席 ──────────────────────────
    rc, out = run("CI-01", "chenxiaojiu")
    check("编排器 x CI-01（build）不拦", rc == 0 and "REJECT" not in out, f"rc={rc} {out[:200]}")

    rc, out = run("G-REQ-02", "chenkelao")
    check("独立审计席 x QA gate 放行（复跑需要）", rc == 0 and "REJECT" not in out, f"rc={rc} {out[:200]}")

    rc, out = run("G-REQ-02", "陈菩提")
    check("总裁 x QA gate 放行", rc == 0 and "REJECT" not in out, f"rc={rc} {out[:200]}")

    # ── 4. 未编制 AG 仍被 L1 编制校验拦下 ─────────────────────────────────────
    rc, out = run("CI-01", "ghost-seat")
    check("未编制 AG ⇒ exit 2（L1 编制校验）", rc == 2 and "不在编制注册表" in out, f"rc={rc} {out[:200]}")

    # ── 5. 真跑一遍（非 dry-run）：开发席跑 build 门，验证不被角色层拦 ─────────
    rc, out = run("CI-01", "chenzhengfei", dry=False)
    check("真实执行 CI-01 未被角色层拦（rc∈{0,1}）", rc in (0, 1) and "REJECT" not in out, f"rc={rc} {out[:300]}")

    # ── 6. 台账留痕：REJECT 行落**临时**账本（不是生产）──────────────────────
    if MUT == "truncate_ledger":
        print("!! 变异 RC_MUT=truncate_ledger：清空临时账本，第6步必须红（证明不再恒绿）!!")
        LEDGER_TMP.write_text("", encoding="utf-8")
    last = []
    if LEDGER_TMP.is_file():
        lines = LEDGER_TMP.read_text(encoding="utf-8").splitlines()[-20:]
        for ln in lines:
            try:
                last.append(json.loads(ln))
            except Exception:
                pass
    rejects = [r for r in last if r.get("verdict") == "REJECT" and r.get("role") == "orchestrator"]
    check("REJECT 已留痕（临时账本，role=orchestrator）", bool(rejects),
          f"最近 20 行 REJECT={len(rejects)}")
    check("生产 gate-run.jsonl 逐字节未变（本测试不写生产）", _sha(PROD_LEDGER) == _PROD_BEFORE,
          _PROD_BEFORE[:16])

    print("结果:", "PASS" if not CHECKS else f"FAIL {CHECKS}")
    return 0 if not CHECKS else 1


if __name__ == "__main__":
    raise SystemExit(main())
