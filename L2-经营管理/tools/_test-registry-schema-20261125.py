#!/usr/bin/env python3
"""登记表 schema 校验 · **三阶自证**（R-20261211 口径，2026-11-25 DP）

背景：`_test-ft-acceptance.py` 的 ② 反例断言内联白名单只有 ("schedule","unschedule")，
而实现会合法写出 `schedule-fired` / `schedule-skipped` ⇒ **第一次真触发之后永久红**。
schema 已抽到 `tools/lib-registry-schema.py`（单一出处）。

本文件按 R-20261211（总裁 TSK-DEC-0511=A）要求的三阶自证：
  一阶『坏实现会红』：每条断言配一个能使其变红的变异；
  二阶『评分不被等价改动骗』：喂文本变、语义不变的等价改动，必须报「无区分力」而不是蒙过；
  三阶『打断评分后二阶必红』：把 ✓/✗ 判定出口强制成恒真，二阶自证必须随之失败。

★ 二阶为什么要"锚点"：只验"等价改动 ⇒ 结论不变"是可以说谎的 ——
  一个恒真的判定出口也能满足它。所以二阶断言里必须**同时**要求
  「至少有一个非等价变异被判据区分出来」作为锚点；恒真出口下锚点必然失败 ⇒ 三阶即达成。
"""
import importlib.util
import json
import pathlib
import sys

ROOT = pathlib.Path("/home/cx/dptest")
spec = importlib.util.spec_from_file_location("_regschema", str(ROOT / "tools/lib-registry-schema.py"))
rs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rs)

fails = []


def chk(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  " + str(detail)) if detail != "" else ""))
    if not ok:
        fails.append(name)


# ── 被测判据：validator(lines) -> (rows, broken) ───────────────────────────
def verdict(text):
    """判据的可观测结论：坏行清单（空 = 认为合法）。"""
    return rs.validate_lines(text.splitlines())[1]


BASE = '{"ev":"schedule-fired","task_id":"T","ts":"2026-11-25T00:00:00+08:00"}'
BASE_V = verdict(BASE)

# 非等价变异（真坏）：判据必须区分
BAD = {
    "未知 ev": '{"ev":"whatever","task_id":"T"}',
    "schedule 缺 every_sec": '{"ev":"schedule","task_id":"T","session_id":"S"}',
    "fired 缺 ts": '{"ev":"schedule-fired","task_id":"T"}',
    "skipped 缺 task_id": '{"ev":"schedule-skipped","ts":"2026-11-25T00:00:00+08:00"}',
    "非法 JSON": "{not json",
}
# 等价变异（文本变、语义不变）：判据必须给同一结论
EQUIV = {
    "字段顺序调换": '{"ts":"2026-11-25T00:00:00+08:00","task_id":"T","ev":"schedule-fired"}',
    "多余空白": '  {"ev":"schedule-fired", "task_id":"T",  "ts":"2026-11-25T00:00:00+08:00"}  ',
    "多带无关字段 note": '{"ev":"schedule-fired","task_id":"T","ts":"2026-11-25T00:00:00+08:00","note":"x"}',
}

print("【一阶】坏实现会红：每个非等价变异都必须被区分出来")
killed = []
for name, txt in BAD.items():
    v = verdict(txt)
    got = v != BASE_V
    if got:
        killed.append(name)
    chk(f"一阶 {name} ⇒ 判据报红", got, v)
chk("一阶 至少 5 个非等价变异全部被区分（锚点）", len(killed) == len(BAD), f"{len(killed)}/{len(BAD)}")

print("\n【二阶】评分不被等价改动骗：等价改动必须给同一结论 + 报「无区分力」")
same_verdict, no_disc = 0, 0
for name, txt in EQUIV.items():
    v = verdict(txt)
    same = v == BASE_V
    if same:
        same_verdict += 1
    # "无区分力" = 该改动没有让判据产生任何差异，判据在它上面分辨不出好坏（这是**正确**行为，必须显式报出）
    indistinguishable = v == BASE_V
    if indistinguishable:
        no_disc += 1
    chk(f"二阶 {name} ⇒ 结论不变且报『无区分力』", same and indistinguishable, v)
chk("二阶 等价改动全部被判为无区分力（没有被蒙成「红」）", no_disc == len(EQUIV), f"{no_disc}/{len(EQUIV)}")
# ★ 锚点：二阶若只有上面这条，恒真出口也能通过；必须同时要求判据对非等价变异有区分力
chk("二阶 锚点：判据对非等价变异确有区分力（否则二阶是空话）", len(killed) > 0, len(killed))


def second_order_proof(validator):
    """把二阶自证写成可被"被打断"的函数：返回 (等价改动是否都被识别为无区分力, 锚点是否成立)。"""
    base = validator(BASE)
    equiv_ok = all(validator(t) == base for t in EQUIV.values())
    anchor = any(validator(t) != base for t in BAD.values())
    return equiv_ok, anchor


print("\n【三阶】打断评分 ⇒ 二阶自证必须失败")
ok, anchor = second_order_proof(verdict)
chk("三阶 正常出口下 二阶自证成立（等价OK + 锚点在）", ok and anchor, f"equiv_ok={ok} anchor={anchor}")

for forced_name, forced in (("恒真", lambda t: []), ("恒假", lambda t: ["forced-red"])):
    ok_f, anchor_f = second_order_proof(forced)
    # 恒真/恒假出口下，等价与坏变异结论完全相同 ⇒ 锚点必然崩 ⇒ 二阶自证必须失败
    chk(f"三阶 判定出口强制{forced_name} ⇒ 二阶自证失败", not (ok_f and anchor_f),
        f"equiv_ok={ok_f} anchor={anchor_f}")

print("\n【补充·生产数据】真实登记表在现行判据下零坏行（旧白名单对同数据必红）")
lines = (ROOT / "data/dispatch/schedule.jsonl").read_text(encoding="utf-8").splitlines()
rows, broken = rs.validate_lines(lines)
chk("生产登记表零坏行", broken == [], broken[:3])
evs = {json.loads(l).get("ev") for l in lines if l.strip()}
chk("生产里同时存在 schedule 与 schedule-fired（这条红的前提）",
    {"schedule", "schedule-fired"} <= evs, sorted(evs))
OLD = ("schedule", "unschedule")
old_bad = [l for l in lines if l.strip() and json.loads(l).get("ev") not in OLD]
chk("负向对照：旧白名单对同数据必红", len(old_bad) > 0, len(old_bad))

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败: " + ", ".join(fails), len(fails)))
sys.exit(0 if not fails else 1)
