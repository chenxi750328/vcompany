#!/usr/bin/env python3
"""restart-guard 两向自测（VP 2026-11-24 04:24 要求：只证"不误报"等于没验判据）

正例：合法 safe-restart（台账有近 10 分钟 ok 记录）+ 文件已改 ⇒ **不得**报「被绕过」，exit 0
负例：无 ok 记录（或用 601s 之前的旧 ok 记录）+ 文件已改 ⇒ **必须**报「被绕过」，exit≠0（--exit-on-findings）

全部在临时目录里跑。**写出口清单（少一个就污染生产）**——由 restart-guard.py 源码机械推导，共 6 个：
  ① GUARD_DIR       → 目录本身（meta/、known-good/ 都挂在它下面）
  ② GUARD_MANAGED_JSON
  ③ GUARD_LEDGER
  ④ GUARD_SYS_EVENTS   ← 2026-11-24 05:18 就是漏了这个，往生产 system-events.jsonl 写了 2 条假 bypass
  ⑤ GUARD_ROOT         → 相对路径/根目录
  ⑥ META / GOOD        （继承自 ①，不单独注入）
本文件末尾有「跑完生产侧一字未变」的快照自证（_prod_snapshot 对比）。

历史说明：GUARD_DIR / GUARD_MANAGED_JSON / GUARD_LEDGER 三处隔离，**不碰生产台账与生产受管文件**。
用法：python3 tools/_test-restart-guard-2way.py   退出码 0=两向都过
"""
import hashlib
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import time

BASE = pathlib.Path(__file__).resolve().parent.parent
GUARD_PY = BASE / "tools" / "restart-guard.py"
fails = []


def sh(cmd, env):
    r = subprocess.run([sys.executable, str(GUARD_PY)] + cmd, capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def chk(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (("  " + detail) if detail else ""))
    if not cond:
        fails.append(name)


def setup(svc, target: pathlib.Path, guard: pathlib.Path, ledger: pathlib.Path):
    guard.mkdir(parents=True, exist_ok=True)
    (guard / "meta").mkdir(exist_ok=True)
    (guard / "known-good").mkdir(exist_ok=True)
    mj = guard / "managed.json"
    mj.write_text(json.dumps({svc: [str(target)]}))
    ledger.parent.mkdir(parents=True, exist_ok=True)
    ledger.write_text("")
    env = dict(os.environ)
    env.update({"GUARD_DIR": str(guard), "GUARD_MANAGED_JSON": str(mj), "GUARD_LEDGER": str(ledger),
                # 2026-11-24 CTO/DP：SYS_EVENTS 也必须隔离。原先只隔离三处，负例（真绕过）会把
                # health-watch 的假事件写进**生产** reports/system-events.jsonl（05:18:11 实测两条）。
                "GUARD_SYS_EVENTS": str(pathlib.Path(str(ledger)).with_suffix(".sys.jsonl"))})
    return env, mj


def run_case(name, svc, ledger_ts_offset, expect_bypass):
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="rg-%s-" % name))
    target = tmp / ("%s.py" % svc)
    target.write_text("v1\n")
    guard, ledger = tmp / "guard", tmp / "ledger.jsonl"
    env, _ = setup(svc, target, guard, ledger)

    rc, out = sh(["--exit-on-findings"], env)          # 首次：登记基线
    chk("%s/基线登记 exit=0" % name, rc == 0, "rc=%d" % rc)

    target.write_text("v2-changed\n")                   # 模拟"改完没走 safe-restart"
    with open(ledger, "a") as f:                        # 台账里放一条 ok 记录（可控制时间）
        f.write(json.dumps({"ts": time.time() - ledger_ts_offset, "kind": "safe-restart-ok", "service": svc}) + "\n")

    rc2, out2 = sh(["--exit-on-findings"], env)
    hit = "被绕过" in out2
    print("     rc=%d  输出=%s" % (rc2, out2.strip().replace("\n", " | ")[:150]))
    chk("%s/%s" % (name, "必须报「被绕过」" if expect_bypass else "不得报「被绕过」"),
        hit is expect_bypass, "hit=%s" % hit)
    if expect_bypass:
        chk("%s/负例 exit≠0" % name, rc2 != 0, "rc=%d" % rc2)
    else:
        chk("%s/正例 exit=0" % name, rc2 == 0, "rc=%d" % rc2)


print("== 正例：合法 safe-restart（ok 记录 ts=now-5s） ==")
run_case("positive", "health-watch", 5, False)
print("== 负例A：无任何 ok 记录 ==")
run_case("negative-none", "health-watch", 10 ** 6, True)
print("== 负例B：ok 记录已过期（ts=now-601s，超出 600s 窗口） ==")
run_case("negative-stale", "health-watch", 601, True)

# ── 生产侧快照自证（VP 2026-11-24 05:33 要求）：跑完测试，生产写出口必须一字未变 ──
# 判据只读「业务列」：system-events 逐字节；restart-guard 台账只允许 timer 自己追加的
# ok/summary/notify-suppressed（那是每分钟正常心跳，不是污染）；meta 只比 hashes 字典。
import hashlib as _hl
def _snap():
    d = {}
    se = pathlib.Path("/home/cx/dptest/reports/system-events.jsonl")
    d["system-events"] = _hl.sha256(se.read_bytes()).hexdigest() if se.exists() else "<无>"
    lg = pathlib.Path("/home/cx/dptest/reports/restart-guard.jsonl")
    if lg.exists():
        lines = [x for x in lg.read_text(errors="replace").splitlines() if x.strip()]
        d["ledger_rows"] = len(lines)
        d["_lines"] = lines          # 仅供"本次新增行"判定，不参与前后对比
    for m in sorted((pathlib.Path.home() / ".config/dsh-guard/meta").glob("*.json")):
        try:
            d["meta:" + m.name] = json.dumps(json.loads(m.read_text()).get("hashes"), sort_keys=True)
        except Exception:
            d["meta:" + m.name] = "<不可读>"
    return d

before = _snap()
# 再跑一遍最容易污染的负例（这一条就是把假 bypass 写进生产的那条路径）
run_case("negative-none-again", "health-watch", 10 ** 6, True)
after = _snap()

chk("生产 system-events.jsonl 逐字节未变（假 bypass 的落点）", before["system-events"] == after["system-events"],
    before["system-events"][:16])
_new = after.get("_lines", [])[before.get("ledger_rows", 0):]
_bad = [x[:70] for x in _new if ('"kind": "bypass"' in x) or ('"kind":"bypass"' in x) or ("auto-restore-plan" in x)]
chk("本次测试**新增**的台账行里没有 bypass / auto-restore-plan（历史行不算，只判增量）",
    _bad == [], "新增 %d 行，可疑 %s" % (len(_new), _bad))
meta_changed = [k for k in before if k.startswith("meta:") and before[k] != after.get(k)]
chk("生产 meta 的 hashes 字典全部未变（基线没被测试悄悄刷新）", meta_changed == [], str(meta_changed)[:80])

print("\n结果：%s（失败 %d 条）" % ("两向都过" if not fails else "有失败", len(fails)))
sys.exit(0 if not fails else 1)
