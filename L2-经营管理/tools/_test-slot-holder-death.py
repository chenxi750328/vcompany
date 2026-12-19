#!/usr/bin/env python3
"""qwen27b-slot holder-death 判據夹具（VP 2026-11-26：三条齐才可强拆）。

三阶自证：
 一阶 坏实例能被检出（chenzhengqiu 已实证：无 run + 静默 3.5h + 最后一轮 403）
 二阶 好实例不被误拆（最后一轮 completed 的席 ⇒ 必须 False）
 三阶 未知不可强拆（读不到最后一轮 / 有活跃 run ⇒ 必须 False，保守优先）
"""
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("slot", "/home/cx/dptest/tools/qwen27b-slot.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

bad = 0
def check(name, cond, extra=""):
    global bad
    if not cond: bad += 1
    print(("  PASS " if cond else "  FAIL ") + name + (("  " + str(extra)) if extra else ""))

# 一阶：坏实例（陈正秋，已被人工 release，用假 held 时长复算判據）
dead, ev = m._holder_dead("chenzhengqiu", 13345, min_idle_sec=7200)
check("一阶 坏实例被判死亡", dead is True, ev.get("why"))
check("一阶 证据含最后一轮错误", "403" in str(ev.get("last_turn_err")), str(ev.get("last_turn_err"))[:60])
check("一阶 证据含活跃run=0", ev.get("active_runs") == 0, ev.get("active_runs"))

# 二阶：好实例（陈方锦最后一轮 completed ⇒ 不许判死）
dead2, ev2 = m._holder_dead("chenfangjin", 13345, min_idle_sec=7200)
check("二阶 最后一轮正常 ⇒ 不强拆", dead2 is False, ev2.get("why"))

# 三阶：未知不可强拆
dead3, ev3 = m._holder_dead("no-such-ag-xyz", 99999, min_idle_sec=7200)
check("三阶 读不到会话 ⇒ 不强拆", dead3 is False, ev3.get("why"))

# 三阶：静默时长未达阈值（用极大阈值反证：真实静默只有 ~3.6h）
dead4, ev4 = m._holder_dead("chenzhengqiu", 13345, min_idle_sec=100000)
check("三阶 静默不足阈 ⇒ 不强拆", dead4 is False, ev4.get("why"))

# ── 六阶（VP 2026-11-26 裁定：负例必须是「真的没拆」，不是「判據说别拆」）──────────
# 判據说 False ≠ sweep 真的没动槽位。这一条把 sweep() 整个跑一遍（槽位目录/告警/台账
# 全部重定向到临时目录，不碰生产），断言：读不到最后一轮的持有者，被强拆数为 0。
import json as _json, os as _os, pathlib as _pl, tempfile as _tf
_tmp = _tf.mkdtemp(prefix="slotfix-")
_os.makedirs(_os.path.join(_tmp, "reports"), exist_ok=True)
_SLOTS = _pl.Path(_tmp) / "slots"
_SLOTS.mkdir()
_ALERT = _pl.Path(_tmp) / "monitor" / "slot-alert.json"
_GHOST = _SLOTS / "ghost.slot"
_GHOST.write_text(_json.dumps({"ag": "no-such-ag-xyz", "ts": time.time() - 5 * 3600}))
_keep = (m.ROOT, m.SLOT_DIR, m.ALERT)
m.ROOT, m.SLOT_DIR, m.ALERT = _tmp, _SLOTS, _ALERT
try:
    m.sweep()
finally:
    m.ROOT, m.SLOT_DIR, m.ALERT = _keep
_alert = _json.loads(_ALERT.read_text(encoding="utf-8"))
_freed = _alert.get("freed") or []
_warn = _alert.get("warn") or []
check("六阶 负例 读不到最后一轮 ⇒ 强拆数 0", len(_freed) == 0, "freed=%r" % (_freed,))
check("六阶 槽位文件仍在（没被静默删掉）", _GHOST.exists() is True)
check("六阶 进 WARN 而非 FREED（有痕迹可查）",
      len(_warn) == 1 and _warn[0].get("ag") == "no-such-ag-xyz", "warn=%r" % (_warn,))
_ledger = _os.path.join(_tmp, "reports", "qwen27b-slots-leaked.jsonl")
check("六阶 泄漏台账无新增行",
      (not _os.path.exists(_ledger)) or _os.path.getsize(_ledger) == 0)

print("\n合计失败 %d 条" % bad)
sys.exit(1 if bad else 0)
