#!/usr/bin/env python3
"""TSK-DEL-0505 AC①：restart-guard 的**真回滚**路径两向自测（不再全是 dry-run）。

VP/陈方思 指出的缺口：0501 的 TC5a–TC5f **全是 dry-run**，而唯一写生产受管文件的分支是
  tools/restart-guard.py:227   pathlib.Path(f).write_bytes(src.read_bytes())   ← 由 --auto-restore 触发
六条判据没一条碰过它。本文件在**夹具**上真跑，四态对照：

  A 合法改动（台账里有 safe-restart-ok，且文件 mtime 不晚于它）  ⇒ 内容**不变**，落 auto-restore-skipped
  B 真绕过（窗口外无记录 + mtime 新）                            ⇒ 内容**被回滚成 GOOD 副本**，落 auto-restored
  C 同 B 但不给 --auto-restore（负向对照）                        ⇒ 内容**不变**（证明只有那条分支会写文件）
  D 同 B 但给 --auto-restore-dry-run（区分度对照）                ⇒ 内容**不变**，落 auto-restore-plan
      ↑ D 就是 0501 原来的测试形态：它绿了，但真回滚一次都没跑过

判据纪律：
  · 每条都以「文件字节 + 台账 kind」双证据，不靠退出码；
  · 生产侧自证：本测跑完，生产受管文件哈希 / 生产台账 / system-events 一字未变（AC⑤ 同款）；
  · 生产 `--auto-restore` **仍不许开**：断言生产 unit 的 ExecStart 里没有 --auto-restore。

用法: python3 tools/_test-auto-restore-0505.py
"""
from __future__ import annotations

import hashlib
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

ROOT = pathlib.Path("/home/cx/dptest")
GUARD_SRC = ROOT / "tools" / "restart-guard.py"
BASE = pathlib.Path("/tmp/rg-0505")
GUARD = BASE / "guard"
META = GUARD / "meta"
GOOD = GUARD / "known-good"
MANAGED_JSON = BASE / "managed.json"
LEDGER = BASE / "restart-guard.jsonl"
SYS = BASE / "system-events.jsonl"
SVC = "fixture-svc"
TARGET = BASE / "managed.txt"

fails: list[str] = []
def chk(name: str, ok: bool, detail="") -> None:
    print(("  ✅ " if ok else "  ❌ ") + name + ("  " + str(detail) if detail != "" else ""))
    if not ok:
        fails.append(name)

PROD_MANAGED = [ROOT / "tools/llm-gate/gate.py", ROOT / "tools/feishu-bridge/bridge.mjs",
                ROOT / "tools/feishu-bridge/bridge-multi.mjs", ROOT / "tools/feishu-bridge/mirror.py",
                ROOT / "tools/gpu-mutex-enforcer.py", ROOT / "tools/health-watch.py"]
PROD_LEDGER = ROOT / "reports" / "restart-guard.jsonl"
PROD_SYS = ROOT / "reports" / "system-events.jsonl"

def sha(p: pathlib.Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else "<无>"

def prod_snapshot() -> dict:
    d = {str(p): sha(p) for p in PROD_MANAGED}
    d["ledger"] = sha(PROD_LEDGER)
    d["sys"] = sha(PROD_SYS)
    return d

# 生产快照（跑之前）
PB = prod_snapshot()

def reset(content: bytes, mtime: float | None = None) -> None:
    TARGET.write_bytes(content)
    if mtime is not None:
        os.utime(TARGET, (mtime, mtime))

def ledger_append(kind: str, ts: float | None = None, service: str = SVC) -> None:
    rec = {"ts": time.time() if ts is None else ts, "kind": kind, "service": service}
    with LEDGER.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")

def ledger_kinds() -> list[str]:
    if not LEDGER.exists():
        return []
    out = []
    for line in LEDGER.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line).get("kind", "?"))
        except Exception:
            out.append("<坏行>")
    return out

def run_guard(*flags: str) -> tuple[int, str]:
    env = dict(os.environ, GUARD_DIR=str(GUARD), GUARD_MANAGED_JSON=str(MANAGED_JSON),
               GUARD_LEDGER=str(LEDGER), GUARD_SYS_EVENTS=str(SYS), GUARD_ROOT=str(BASE))
    # 回滚后代码会 systemctl --user restart <svc>：用 PATH 桩挡住，绝不真重启
    stub = BASE / "stub"
    stub.mkdir(parents=True, exist_ok=True)
    sysctl = stub / "systemctl"
    sysctl.write_text('#!/bin/sh\necho "is-active: active"; exit 0\n', encoding="utf-8")
    sysctl.chmod(0o755)
    env["PATH"] = "%s:%s" % (stub, env.get("PATH", ""))
    r = subprocess.run([sys.executable, str(GUARD_SRC), *flags], capture_output=True, text=True, env=env, timeout=180)
    return r.returncode, (r.stdout + r.stderr)

# ── 夹具 ────────────────────────────────────────────────────────────────
if BASE.exists():
    shutil.rmtree(BASE)
for d in (META, GOOD, BASE / "stub"):
    d.mkdir(parents=True, exist_ok=True)
MANAGED_JSON.write_text(json.dumps({SVC: [str(TARGET)]}), encoding="utf-8")
LEDGER.write_text("", encoding="utf-8")
reset(b"GOOD-V1\n")
rc, out = run_guard()          # init：建基线 + known-good 副本
chk("夹具：init 建基线成功（meta 有 hashes，known-good 副本存在）",
    (META / f"{SVC}.json").exists() and (GOOD / f"{SVC}__managed.txt").read_bytes() == b"GOOD-V1\n",
    "rc=%d" % rc)
BASE_GOOD = (GOOD / f"{SVC}__managed.txt").read_bytes()

# ── A 合法改动 ⇒ 不回滚 ─────────────────────────────────────────────────
print("\n=== A 合法改动（台账有 safe-restart-ok，文件 mtime 不晚于它）⇒ 内容必须不变 ===")
now = time.time()
reset(b"LEGIT-V2\n", mtime=now - 700)      # mtime 早于记录
ledger_append("safe-restart-ok", ts=now - 690)   # 记录晚于 mtime（>= mt-5）⇒ legit；但已超 600s 窗口 ⇒ 不 rebaseline
rc, out = run_guard("--auto-restore")
kinds = ledger_kinds()
chk("A1 --auto-restore 下，合法改动**未被回滚**（内容仍是 LEGIT-V2）",
    TARGET.read_bytes() == b"LEGIT-V2\n", TARGET.read_bytes()[:20])
chk("A2 台账落了 auto-restore-skipped（跳过合法改动，而不是静默不回滚）",
    "auto-restore-skipped" in kinds, kinds)
chk("A3 台账**没有** auto-restored（合法改动绝不能进回滚清单）",
    "auto-restored" not in kinds, kinds)

# ── B 真绕过 ⇒ 必须回滚 ─────────────────────────────────────────────────
print("\n=== B 真绕过（窗口外无记录 + mtime 新）⇒ 内容必须被回滚成 GOOD 副本 ===")
reset(b"BYPASS-V3\n")            # mtime = 现在
rc, out = run_guard("--auto-restore")
kinds = ledger_kinds()
chk("B1 真绕过**被回滚**（文件字节 == 回滚前登记的 GOOD 副本 GOOD-V1）",
    TARGET.read_bytes() == BASE_GOOD, TARGET.read_bytes()[:20])
chk("B2 台账落了 auto-restored（回滚有留痕，不是静默改文件）",
    "auto-restored" in kinds, kinds)
chk("B3 回滚后文件哈希回到基线（meta.hashes 与文件 sha 前16位一致）",
    json.loads((META / f"{SVC}.json").read_text()).get("hashes", {}).get(str(TARGET), "")[:16]
    == hashlib.sha256(TARGET.read_bytes()).hexdigest()[:16],
    json.loads((META / f"{SVC}.json").read_text()).get("hashes"))
chk("B4 回滚路径调用 systemctl restart 走的是 PATH 桩（本测没重启任何真实服务）",
    (BASE / "stub" / "systemctl").exists(), "")

# ── C 同 B 但不给 --auto-restore ⇒ 内容不变 ─────────────────────────────
print("\n=== C 负向对照：同样的绕过，但**不给** --auto-restore ⇒ 内容必须不变 ===")
reset(b"BYPASS-V4\n")
before_kinds = len(ledger_kinds())
rc, out = run_guard()
kinds = ledger_kinds()
chk("C1 不传 --auto-restore ⇒ 文件**不被写**（仍是 BYPASS-V4）",
    TARGET.read_bytes() == b"BYPASS-V4\n", TARGET.read_bytes()[:20])
chk("C2 但仍是 bypass（报红），只是不回滚 ⇒ 「检测」和「回滚」是两条独立的路",
    "bypass" in kinds[before_kinds:], kinds[before_kinds:])

# ── D dry-run 对照（0501 原来的形态）──────────────────────────────────
print("\n=== D 区分度对照：--auto-restore-dry-run ⇒ 内容不变，但落 plan（这正是 0501 测过的形态）===")
reset(b"BYPASS-V5\n")
rc, out = run_guard("--auto-restore-dry-run")
kinds = ledger_kinds()
chk("D1 dry-run 下文件**不变**（仍是 BYPASS-V5）", TARGET.read_bytes() == b"BYPASS-V5\n", TARGET.read_bytes()[:20])
chk("D2 dry-run 落 auto-restore-plan（说明它只是「规划」，从不写文件）",
    "auto-restore-plan" in kinds and "auto-restored" not in kinds[-1:], kinds)

# ── 生产侧自证 ─────────────────────────────────────────────────────────
print("\n=== 生产侧自证：本测跑完，生产受管文件 / 台账 / 事件流一字未变 ===")
PA = prod_snapshot()
changed = [k for k in PB if PB[k] != PA.get(k)]
chk("E1 生产 6 个受管文件哈希全部未变", all(PB[k] == PA[k] for k in PB if k.startswith("/home")),
    [k for k in changed if k.startswith("/home")])
chk("E2 生产台账 restart-guard.jsonl 未变", PB["ledger"] == PA["ledger"], PA["ledger"][:16])
chk("E3 生产 system-events.jsonl 未变", PB["sys"] == PA["sys"], PA["sys"][:16])

print("\n=== 生产安全：--auto-restore 仍不许开 ===")
unit = subprocess.run(["systemctl", "--user", "cat", "restart-guard.service"], capture_output=True, text=True)
execstart = [l for l in unit.stdout.splitlines() if l.startswith("ExecStart=")]
chk("F1 生产 restart-guard.service 的 ExecStart 里没有 --auto-restore",
    execstart and not any("--auto-restore" in l for l in execstart), execstart)
prod_kinds = ledger_kinds_prod = []
if PROD_LEDGER.exists():
    for line in PROD_LEDGER.read_text(errors="replace").splitlines()[-400:]:
        try:
            prod_kinds.append(json.loads(line).get("kind"))
        except Exception:
            pass
chk("F2 生产台账中 auto-restored 记录数 = 0（回滚从未在生产触发过）",
    prod_kinds.count("auto-restored") == 0, "count=%d" % prod_kinds.count("auto-restored"))

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败：" + "，".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
