#!/usr/bin/env python3
"""CL-01 关单字段一致性门禁 · 三阶自证 + 反例（R-20261211 / R11）

任务：TSK-DEL-0954/T3 ｜ 真源：CCB-20261210 会议纪要 §1.2.5/§1.2.6（commit=d1c41ee0）
判据（原文）：closed ⇒ closed_ts 非空且等于 change_history 末条 to=closed 的 ts；不一致即红。
SINCE=2026-12-10（生效日=写入侧修复合并日）：关单时刻（末条边 ts→closed_ts→updated_ts 回退）
早于生效日 ⇒ 豁免（生效日前存量由处置清单覆盖，§1.2.6）。
处置覆盖：处置清单中 disposition ∈ {忽略, 标注} 的违规卡 ⇒ 已覆盖不红；重写/未收录 ⇒ 红。
fail-closed：关单时刻不可解析 ⇒ 红（UNDATED）；change_history 畸形 ⇒ NO_EDGE；台账缺失 ⇒ 异常红。

三阶自证：
  一阶 好实现通过（健康卡绿）
  二阶 反例必红（MISSING/MISMATCH/NO_EDGE/UNDATED + R11 串相等反例）
  三阶 负控（SINCE 边界 / 处置覆盖 / 确定性 / fail-closed / 三格输出 R-20261222）

运行：python3 /home/cx/dptest/scripts/checklist/_test-cl01-gate.py
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

GATES_PATH = Path("/home/cx/dptest/scripts/checklist/gates.py")
_spec = importlib.util.spec_from_file_location("gates_under_test", GATES_PATH)
gates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gates)

SINCE = "2026-12-10"
NO_DISP = Path(tempfile.gettempdir()) / "_cl01-no-such-disposition.jsonl"

_passed = 0
_failed: list[str] = []


def ck(name: str, cond: bool, detail: str = "") -> None:
    global _passed
    if cond:
        _passed += 1
    else:
        _failed.append(f"{name} :: {detail}")


def run(rows, since=None, disp=None):
    return gates.check_CL_01(rows=rows, since=since, disposition_path=disp or NO_DISP)


def card(tid, status="closed", closed_ts=None, updated_ts=None, hist=None, **extra):
    row = {"id": tid, "status": status}
    if closed_ts is not None:
        row["closed_ts"] = closed_ts
    if updated_ts is not None:
        row["updated_ts"] = updated_ts
    if hist is not None:
        row["change_history"] = hist
    row.update(extra)
    return row


def e_closed(ts, frm="verified", **kw):
    e = {"action": "status_change", "from": frm, "to": "closed", "ts": ts}
    e.update(kw)
    return e


def disp_line(tid, disposition, **kw):
    rec = {"task_id": tid, "disposition": disposition}
    rec.update(kw)
    return json.dumps(rec, ensure_ascii=False)


T1 = "2026-12-10T02:00:00+08:00"   # post-SINCE 健康时刻
T0 = "2026-12-09T23:59:59+08:00"   # pre-SINCE 边界时刻

# ── 一阶：好实现通过 ────────────────────────────────────────────────
rc, out = run([card("TSK-T-0001", closed_ts=T1, updated_ts=T1, hist=[e_closed(T1)])])
ck("S1.1 健康 post-SINCE 卡通过", rc == 0 and out.startswith("PASS"), f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0002", closed_ts=T1, hist=[
    e_closed("2026-12-10T01:00:00+08:00"),   # 先一条 to=closed（历史）
    e_closed(T1, frm="open"),                 # 末条 to=closed 边
])])
ck("S1.2 多条 to=closed 边取末条", rc == 0, f"rc={rc} out={out}")

rc, out = run([
    card("TSK-T-0003", closed_ts="", updated_ts=T1, hist=[]),                # row1 坏
    card("TSK-T-0003", closed_ts=T1, updated_ts=T1, hist=[e_closed(T1)]),    # row2 好（末行胜）
])
ck("S1.3 卡级末行胜", rc == 0, f"rc={rc} out={out}")

rc, out = run([
    card("TSK-T-0004", closed_ts=T1, hist=[e_closed(T1)]),
    card("TSK-T-0005", status="open", hist=[]),   # 非 closed 不入域
])
ck("S1.4 非 closed 卡不判定", rc == 0 and "closed=1" in out, f"rc={rc} out={out}")

# ── 二阶：反例必红 ──────────────────────────────────────────────────
rc, out = run([card("TSK-T-0010", updated_ts=T1, hist=[e_closed(T1)])])
ck("S2.1 closed 缺 closed_ts ⇒ MISSING 红", rc == 1 and "MISSING" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0011", closed_ts="2026-12-10T01:07:11+08:00",
                    hist=[e_closed("2026-12-10T01:07:22+08:00")])])   # 0899 实证形：11s 偏差
ck("S2.2 秒级偏差 ⇒ MISMATCH 红", rc == 1 and "MISMATCH" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0012", closed_ts=T1, updated_ts=T1, hist=[
    {"action": "note", "to": None, "ts": T1},   # 有历史但无 to=closed 边
])])
ck("S2.3 无 to=closed 边 ⇒ NO_EDGE 红", rc == 1 and "NO_EDGE" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0013", hist=[])])   # 无 closed_ts/无边/无 updated_ts
ck("S2.4 关单时刻不可解析 ⇒ UNDATED 红（fail-closed）", rc == 1 and "UNDATED" in out, f"rc={rc} out={out}")

# R11 反例：判据不得靠巧合成立 —— 串相等，不是日期相等/时刻近似
rc, out = run([card("TSK-T-0014", closed_ts="2026-12-10T02:00:00+08:00",
                    hist=[e_closed("2026-12-10T02:00:00+0800")])])
ck("S2.5 R11 时区格式差（+08:00 vs +0800）仍红", rc == 1 and "MISMATCH" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0015", closed_ts="2026-12-10T01:00:00+08:00", hist=[
    e_closed("2026-12-10T01:00:00+08:00"),   # 首条 == closed_ts（只比首条的坏实现会放过）
    e_closed(T1),                             # 末条 != closed_ts
])])
ck("S2.6 R11 多 to=closed 边只比末条", rc == 1 and "MISMATCH" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0016", closed_ts="2026-12-10T02:00:00+08:00",
                    hist=[e_closed("2026-12-10T02:00:00.500+08:00")])])
ck("S2.7 R11 亚秒差（.500）仍红", rc == 1 and "MISMATCH" in out, f"rc={rc} out={out}")

# ── 三阶：负控 ──────────────────────────────────────────────────────
rc, out = run([card("TSK-T-0020", closed_ts=T0, hist=[e_closed(T0)])])
ck("S3.1 SINCE 前一日关单 ⇒ 豁免", rc == 0 and "豁免=1" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0021", closed_ts="2026-12-09T23:59:59+08:00",
                    hist=[e_closed("2026-12-10T00:00:00+08:00")])])
# 回退链取末条边 ts=12-10 ⇒ 判红（边比 closed_ts 晚跨日，不豁免）
ck("S3.2 回退链取末条边 ts 定 SINCE 侧", rc == 1, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0022", closed_ts=T0, updated_ts=T0, hist=[])])
ck("S3.3 无边时回退 closed_ts 定侧 ⇒ 豁免", rc == 0 and "豁免=1" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0023", closed_ts=T0, hist=[])], since="2026-11-01")
ck("S3.4 since 参数可注入（11-01 起判）⇒ 红", rc == 1, f"rc={rc} out={out}")

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
    f.write(disp_line("TSK-T-0030", "标注") + "\n")
    disp_ok = Path(f.name)
rc, out = run([card("TSK-T-0030", closed_ts=T1, hist=[e_closed("2026-12-10T03:00:00+08:00")])],
              disp=disp_ok)
ck("S3.5 处置=标注 ⇒ 覆盖不红", rc == 0 and "处置覆盖 1" in out, f"rc={rc} out={out}")
disp_ok.unlink(missing_ok=True)

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
    f.write(disp_line("TSK-T-0031", "重写", requiresPresident=True) + "\n")
    disp_rw = Path(f.name)
rc, out = run([card("TSK-T-0031", closed_ts=T1, hist=[e_closed("2026-12-10T03:00:00+08:00")])],
              disp=disp_rw)
ck("S3.6 处置=重写 ⇒ 不覆盖仍红（须总裁另上台）", rc == 1, f"rc={rc} out={out}")
disp_rw.unlink(missing_ok=True)

with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
    f.write(disp_line("TSK-T-0032", "标注") + "\n" + disp_line("TSK-T-0032", "重写") + "\n")
    disp_last = Path(f.name)
rc, out = run([card("TSK-T-0032", closed_ts=T1, hist=[e_closed("2026-12-10T03:00:00+08:00")])],
              disp=disp_last)
ck("S3.7 处置清单末行胜（标注→重写 ⇒ 不覆盖）", rc == 1, f"rc={rc} out={out}")
disp_last.unlink(missing_ok=True)

r1 = run([card("TSK-T-0040", closed_ts=T1, hist=[e_closed("2026-12-10T03:00:00+08:00")])])
r2 = run([card("TSK-T-0040", closed_ts=T1, hist=[e_closed("2026-12-10T03:00:00+08:00")])])
ck("S3.8 确定性（同输入同结论，去 @时刻）", r1[0] == r2[0] and r1[1].split(" @")[0] == r2[1].split(" @")[0],
   f"{r1} vs {r2}")

rc, out = run([card("TSK-T-0041", closed_ts=T1, updated_ts=T1, hist="不是列表")])
ck("S3.9 change_history 畸形 ⇒ NO_EDGE 红不崩", rc == 1 and "NO_EDGE" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0042", closed_ts=12345, hist=[e_closed(T1)])])
ck("S3.10 closed_ts 非字符串 ⇒ str 化后比对，不崩", rc == 1 and "MISMATCH" in out, f"rc={rc} out={out}")

rc, out = run([])
ck("S3.11 空台账 ⇒ 绿，域=0", rc == 0 and "closed=0" in out, f"rc={rc} out={out}")

rc, out = run([card("TSK-T-0043", closed_ts=T1, updated_ts=T1, hist=[e_closed(T1)])])
ck("S3.12 三格输出（R-20261222：坏项/通过/域）",
   all(k in out for k in ("坏项", "通过", "域=")), f"out={out}")

_old_reg = gates.REGISTRY
try:
    gates.REGISTRY = Path("/nonexistent-task-registry.jsonl")
    try:
        gates.check_CL_01()   # rows=None ⇒ 读默认台账 ⇒ 缺失 ⇒ 必须抛（fail-closed）
        ck("S3.13 台账缺失 ⇒ 异常（fail-closed）", False, "未抛异常")
    except FileNotFoundError:
        ck("S3.13 台账缺失 ⇒ FileNotFoundError（fail-closed）", True)
finally:
    gates.REGISTRY = _old_reg

ck("S3.14 CL-01 已注册进 CHECKS",
   "CL-01" in gates.CHECKS and gates.CHECKS["CL-01"][1] is gates.check_CL_01,
   f"CHECKS keys={list(gates.CHECKS)[-3:]}")

ck("S3.15 域恒等式 closed=判定+豁免（真跑形状）",
   "closed=" in out, f"out={out}")

# ── 汇总 ────────────────────────────────────────────────────────────
total = _passed + len(_failed)
print(f"CL-01 门禁自证：{_passed}/{total} 断言通过")
for f_ in _failed:
    print("  FAIL", f_)
sys.exit(0 if not _failed else 1)