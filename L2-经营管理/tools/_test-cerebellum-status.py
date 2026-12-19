#!/usr/bin/env python3
"""TSK-DEL-0483 单测：小脑状态判据 = 台账**最后一行** status；台账重建不灌历史。

覆盖 4 条 AC：
  TC1 基线状态一致：给定 open→in_progress→closed 三行，判据取 closed
  TC2 台账不变时二次运行零新增：同 size/mtime ⇒ 命中缓存且 map 相同
  TC3 新单必须报且状态正确：新任务的最后一行 open ⇒ 报 open
  TC4 open→closed 报一次不重复：closed 行播一次；重复追加同状态行不改变判据
  TC5 台账变小/重建 ⇒ read_new_lines 返回全量行 + 标 rebuilt，并登记 RESETS（含行数）
  TC6（AC10 负例）重建 + 紧接一条新单 ⇒ 新单必须播报，不许静默吞掉
  TC7（AC10 边界）重建后只有历史行 ⇒ 一行都不播，但必须登记"全量 N 行 / 播 0 / 跳 N"
用法：python3 tools/_test-cerebellum-status.py  （退出码 0=全过）
"""
import datetime
import importlib.util
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("cere", os.path.join(HERE, "cerebellum.py"))
cere = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cere)

fails = []


def chk(name, cond, detail=""):
    print(("  ✅ " if cond else "  ❌ ") + name + (("  " + detail) if detail else ""))
    if not cond:
        fails.append(name)


tmp = tempfile.mkdtemp(prefix="cere-status-")
reg = os.path.join(tmp, "task-registry.jsonl")
cere.REGISTRY = reg
cere._LATEST_CACHE["key"] = None
cere._LATEST_CACHE["map"] = {}


def w(rows, mode="w"):
    with open(reg, mode, encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# TC1 基线状态一致（最后一行胜）
w([{"id": "TSK-T-1", "status": "open"},
   {"id": "TSK-T-1", "status": "in_progress"},
   {"id": "TSK-T-1", "status": "closed"}])
m = cere._latest_status_map()
chk("TC1 判据取台账最后一行（closed 而非 open）", (m.get("TSK-T-1") or {}).get("status") == "closed",
    str((m.get("TSK-T-1") or {}).get("status")))

# TC2 台账不变时二次运行零新增（缓存命中 + 结果一致）
m2 = cere._latest_status_map()
chk("TC2 台账不变时二次读取结果一致（零新增）", m2 == m and len(m2) == 1, "n=%d" % len(m2))

# TC3 新单报且状态正确
w([{"id": "TSK-T-2", "status": "open"}], mode="a")
m3 = cere._latest_status_map()
chk("TC3 新单状态正确（open）", (m3.get("TSK-T-2") or {}).get("status") == "open")

# TC4 历史行不得播旧状态（关键：open 行在 closed 之后出现 ⇒ summarize 返回 None）
row_old = {"id": "TSK-T-1", "status": "open", "sev": "P2", "title": "x"}
summary = cere.summarize_jsonl_line("task-registry.jsonl", json.dumps(row_old), set())
chk("TC4a 历史行（旧状态）被抑制，不播成新事件", summary is None, repr(summary))
row_new = {"id": "TSK-T-1", "status": "closed", "severity": "P2", "title": "y"}
s2 = cere.summarize_jsonl_line("task-registry.jsonl", json.dumps(row_new), set())
chk("TC4b 最后一行（当前状态）正常播报且状态正确", s2 is not None and "closed" in (s2 or ""), repr(s2))

# TC5 台账变小/重建：返回全量行 + rebuilt 标记，登记 RESETS
cere.RESETS.clear()
size = os.path.getsize(reg)
lines, newoff, rebuilt = cere.read_new_lines(reg, size + 500)      # 模拟 offset > size
chk("TC5a 重建时返回全量行（由调用方按 known_ids 过滤，不再盲目跳 EOF）",
    len(lines) >= 1 and rebuilt is True, "lines=%d rebuilt=%s" % (len(lines), rebuilt))
chk("TC5b 重建事件被登记（供告警，不静默）", len(cere.RESETS) == 1, str(cere.RESETS[:1])[:80])
chk("TC5c 登记里带全量行内容（供统计跳过数）",
    isinstance(cere.RESETS[0], dict) and len(cere.RESETS[0].get("lines") or []) == len(lines),
    "keys=%s" % (list(cere.RESETS[0]) if isinstance(cere.RESETS[0], dict) else type(cere.RESETS[0])))

# TC6 / TC7（AC10）：直接验"重建过滤"的核心判据 —— 已知 id 不播、未知 id 必播
cere.RESETS.clear()
known = {"TSK-OLD-1", "TSK-OLD-2"}
rows = [{"id": "TSK-OLD-1", "status": "open"}, {"id": "TSK-OLD-2", "status": "closed"},
        {"id": "TSK-NEW-9", "status": "open", "title": "重建后新建的单"}]
f = os.path.join(tmp, "rebuilt.jsonl")
with open(f, "w", encoding="utf-8") as fh:
    for r in rows:
        fh.write(json.dumps(r, ensure_ascii=False) + "\n")
kept = [ln for ln in rows if cere._task_id_of(json.dumps(ln, ensure_ascii=False)) not in known]
chk("TC6a 重建后新单被识别（不在已知集合）", len(kept) == 1 and cere._task_id_of(json.dumps(kept[0])) == "TSK-NEW-9",
    "kept=%d" % len(kept))
chk("TC6b 历史行（已知 id）全部被过滤，不播旧状态", len(rows) - len(kept) == 2)
chk("TC6c 取不到 id 的行按未知处理（宁可多播，不静默丢）", cere._task_id_of("not-json") is None)

cere.RESETS.clear()
kept_all_old = [ln for ln in rows[:2] if cere._task_id_of(json.dumps(ln, ensure_ascii=False)) not in known]
chk("TC7a 只有历史行的重建 ⇒ 一行都不播", kept_all_old == [], str(kept_all_old))
chk("TC7b 行数统计可得（全量 2 / 播 0 / 跳 2）", len(rows[:2]) - len(kept_all_old) == 2)

# TC8（AC10 端到端）：重建 + 紧接一条新单，真跑 --once，要求新单播报、历史不播、行数登记
import io as _io
import contextlib as _ctx

_tmp2 = tempfile.mkdtemp(prefix="cere-ac10-")
_reg2 = os.path.join(_tmp2, "task-registry.jsonl")
with open(_reg2, "w", encoding="utf-8") as _fh:
    for _r in ({"id": "TSK-A-1", "status": "closed", "title": "旧单A"},
               {"id": "TSK-A-2", "status": "closed", "title": "旧单B"}):
        _fh.write(json.dumps(_r, ensure_ascii=False) + "\n")
_size2 = os.path.getsize(_reg2)
# 重建：整份重写 + 紧接写入一条全新单
with open(_reg2, "w", encoding="utf-8") as _fh:
    for _r in ({"id": "TSK-A-1", "status": "closed", "title": "旧单A"},
               {"id": "TSK-A-2", "status": "closed", "title": "旧单B"}):
        _fh.write(json.dumps(_r, ensure_ascii=False) + "\n")
    _fh.write(json.dumps({"id": "TSK-NEW-77", "status": "open", "severity": "P2",
                          "title": "重建瞬间之后写入的新单"}, ensure_ascii=False) + "\n")

_st2 = os.path.join(_tmp2, "state.json")
with open(_st2, "w", encoding="utf-8") as _fh:
    json.dump({"cookie": None, "seeded_at": "x",
               "sources": {"task-registry.jsonl": {"offset": _size2 + 999,
                                                   "known_ids": ["TSK-A-1", "TSK-A-2"]}},
               "last_fingerprint": None, "last_notify_at_epoch": 0,
               "pp_state": None, "source_last_notify": {}}, _fh)

_old_jsonl, _old_state, _old_registry, _old_argv = cere.JSONL_SOURCES, cere.STATE, cere.REGISTRY, sys.argv
cere.JSONL_SOURCES = {"task-registry.jsonl": _reg2}
cere.STATE = _st2
cere.REGISTRY = _reg2
cere._LATEST_CACHE["key"] = None
cere._LATEST_CACHE["map"] = {}
cere.RESETS.clear()
sys.argv = ["cerebellum.py", "--once"]
_buf = _io.StringIO()
try:
    with _ctx.redirect_stdout(_buf):
        cere.main()
finally:
    sys.argv = _old_argv
    cere.JSONL_SOURCES, cere.STATE, cere.REGISTRY = _old_jsonl, _old_state, _old_registry
_out = _buf.getvalue()
chk("TC8a 重建后写入的新单被播报（不静默吞）", "TSK-NEW-77" in _out, (_out.strip().replace("\n", " | ")[:120]))
chk("TC8b 历史单（已知 id）不被播报", ("TSK-A-1" not in _out) and ("TSK-A-2" not in _out))
chk("TC8c 重建事件登记了「全量 N 行 / 播 M 条」（允许有损、不许无声）",
    "台账被重建" in _out and "全量" in _out, _out.strip().replace("\n", " | ")[:140])


# TC9（AC10 洞，VP 2026-11-24 04:4x 选的 (b)）：known_ids 截断后，
# 历史行的 id 虽然"未知"，但 ts 早于 state.last_ts ⇒ 不许被当成新单播出去
_tmp3 = tempfile.mkdtemp(prefix="cere-ac10b-")
_reg3 = os.path.join(_tmp3, "task-registry.jsonl")
_rows3 = [{"id": "TSK-HIST-1", "status": "closed", "title": "被截断掉的历史单1",
           "ts": "2026-11-20T10:00:00+0800"},
          {"id": "TSK-HIST-2", "status": "closed", "title": "被截断掉的历史单2",
           "ts": "2026-11-20T11:00:00+0800"}]
with open(_reg3, "w", encoding="utf-8") as _fh:
    for _r in _rows3:
        _fh.write(json.dumps(_r, ensure_ascii=False) + "\n")
_size3 = os.path.getsize(_reg3)
# 重建：全量重写（历史 2 行 + 1 条重建后新单）
with open(_reg3, "w", encoding="utf-8") as _fh:
    for _r in _rows3:
        _fh.write(json.dumps(_r, ensure_ascii=False) + "\n")
    _fh.write(json.dumps({"id": "TSK-NEW-99", "status": "open", "severity": "P2",
                          "title": "重建之后的新单", "ts": "2026-11-24T04:50:00+0800"},
                         ensure_ascii=False) + "\n")

_st3 = os.path.join(_tmp3, "state.json")
with open(_st3, "w", encoding="utf-8") as _fh:
    json.dump({"cookie": None, "seeded_at": "x",
               "sources": {"task-registry.jsonl": {
                   "offset": _size3 + 999,
                   # 模拟"唯一 id 数超 5000 被截断"：这两条历史单的 id 已经不在 known_ids 里
                   "known_ids": ["TSK-OTHER-1"],
                   "last_ts": datetime.datetime.strptime("2026-11-23T00:00:00",
                                                         "%Y-%m-%dT%H:%M:%S").timestamp()}},
               "last_fingerprint": None, "last_notify_at_epoch": 0,
               "pp_state": None, "source_last_notify": {}}, _fh)

_old_jsonl, _old_state, _old_registry, _old_argv = cere.JSONL_SOURCES, cere.STATE, cere.REGISTRY, sys.argv
cere.JSONL_SOURCES = {"task-registry.jsonl": _reg3}
cere.STATE = _st3
cere.REGISTRY = _reg3
cere._LATEST_CACHE["key"] = None
cere._LATEST_CACHE["map"] = {}
cere.RESETS.clear()
cere.trunc_warn.clear()
sys.argv = ["cerebellum.py", "--once"]
_buf3 = _io.StringIO()
try:
    with _ctx.redirect_stdout(_buf3):
        cere.main()
finally:
    sys.argv = _old_argv
    cere.JSONL_SOURCES, cere.STATE, cere.REGISTRY = _old_jsonl, _old_state, _old_registry
_out3 = _buf3.getvalue()

chk("TC9a 截断场景下，重建后新单仍被播报（不因加严判据而漏播）", "TSK-NEW-99" in _out3,
    _out3.strip().replace("\n", " ")[:160])
chk("TC9b 截断场景下，id 未知但 ts 更早的历史单不被播（洞已堵）",
    ("TSK-HIST-1" not in _out3) and ("TSK-HIST-2" not in _out3))
chk("TC9c 判据是时间而非 id 数量：state 里 last_ts 存在即生效",
    json.load(open(_st3, encoding="utf-8"))["sources"]["task-registry.jsonl"].get("last_ts", 0) > 0)

# TC10（截断后 ts-less 行）：本源发生过 known_ids 截断 ⇒ "未知 id" 不再能证明"新"，
# 无时间戳的未知 id 行不得播（否则正是 AC10 要防的"历史被当新单播"）
_tmp4 = tempfile.mkdtemp(prefix="cere-ac10c-")
_reg4 = os.path.join(_tmp4, "task-registry.jsonl")
with open(_reg4, "w", encoding="utf-8") as _fh:
    _fh.write(json.dumps({"id": "TSK-OLD-9", "status": "closed", "title": "无 ts 的历史单"},
                         ensure_ascii=False) + "\n")
_size4 = os.path.getsize(_reg4)
with open(_reg4, "w", encoding="utf-8") as _fh:
    _fh.write(json.dumps({"id": "TSK-OLD-9", "status": "closed", "title": "无 ts 的历史单"},
                         ensure_ascii=False) + "\n")
    _fh.write(json.dumps({"id": "TSK-NO-TS-NEW", "status": "open", "title": "无 ts 的新单"},
                         ensure_ascii=False) + "\n")
_st4 = os.path.join(_tmp4, "state.json")
with open(_st4, "w", encoding="utf-8") as _fh:
    json.dump({"cookie": None, "seeded_at": "x",
               "sources": {"task-registry.jsonl": {
                   "offset": _size4 + 999, "known_ids": ["TSK-OTHER"],
                   "truncations": [{"ts": "2026-11-24T04:00:00", "ids": 6001, "kept": 5000}]}},
               "last_fingerprint": None, "last_notify_at_epoch": 0,
               "pp_state": None, "source_last_notify": {}}, _fh)
_old_jsonl, _old_state, _old_registry, _old_argv = cere.JSONL_SOURCES, cere.STATE, cere.REGISTRY, sys.argv
cere.JSONL_SOURCES = {"task-registry.jsonl": _reg4}
cere.STATE = _st4
cere.REGISTRY = _reg4
cere._LATEST_CACHE["key"] = None
cere._LATEST_CACHE["map"] = {}
cere.RESETS.clear()
cere.trunc_warn.clear()
sys.argv = ["cerebellum.py", "--once"]
_buf4 = _io.StringIO()
try:
    with _ctx.redirect_stdout(_buf4):
        cere.main()
finally:
    sys.argv = _old_argv
    cere.JSONL_SOURCES, cere.STATE, cere.REGISTRY = _old_jsonl, _old_state, _old_registry
_out4 = _buf4.getvalue()
chk("TC10a 截断后无 ts 的未知 id 行不被播（不让截断变成误播通道）",
    "TSK-NO-TS-NEW" not in _out4, _out4.strip().replace("\n", " ")[:150])
chk("TC10b 截断后跳过的行被计数（不许静默）",
    "人工核对" in _out4 or "未识别" in _out4 or "跳过" in _out4, _out4.strip().replace("\n", " ")[:150])

# TC11（TSK-DEL-0498 AC3 三向 + 字段优先级）：任务事件里的优先级读 priority，不再恒 [?]
_old_argv = sys.argv
def _summ(row):
    return cere.summarize_jsonl_line("task-registry.jsonl", json.dumps(row, ensure_ascii=False), None)
cere._LATEST_CACHE["key"] = None
cere._LATEST_CACHE["map"] = {}
_r_p1 = {"id": "TSK-PR-1", "status": "open", "title": "夹具P1", "priority": "P1"}
_r_p0 = {"id": "TSK-PR-0", "status": "open", "title": "夹具P0", "priority": "P0"}
_r_p2 = {"id": "TSK-PR-2", "status": "open", "title": "夹具P2", "priority": "P2"}
_r_none = {"id": "TSK-PR-N", "status": "open", "title": "夹具无优先级"}
_r_both = {"id": "TSK-PR-B", "status": "open", "title": "夹具双字段", "severity": "P0", "priority": "P1"}
_s_p1, _s_p0, _s_p2 = _summ(_r_p1), _summ(_r_p0), _summ(_r_p2)
_s_none, _s_both = _summ(_r_none), _summ(_r_both)
chk("TC11a 台账 priority=P1 ⇒ 显示 [P1]（不再恒 [?]）", "[P1]" in (_s_p1 or ""), str(_s_p1)[:90])
chk("TC11b priority=P0 ⇒ 显示 [P0]", "[P0]" in (_s_p0 or ""), str(_s_p0)[:90])
chk("TC11c priority=P2 ⇒ 显示 [P2]", "[P2]" in (_s_p2 or ""), str(_s_p2)[:90])
chk("TC11d 两字段都缺 ⇒ 才显示 [?]（缺数据仍在，不许被前面几条掩盖）",
    "[?]" in (_s_none or ""), str(_s_none)[:90])
chk("TC11e 两字段同时存在时 severity 优先（语义不变，防以后有人反过来改）",
    "[P0]" in (_s_both or ""), str(_s_both)[:90])
# TC11f：反向保证——severity 存在但为空串时仍要回落到 priority（or 链的语义）
_r_empty = {"id": "TSK-PR-E", "status": "open", "title": "夹具空severity", "severity": "", "priority": "P2"}
chk("TC11f severity 为空串时回落 priority=P2（or 链而非 get 默认值）",
    "[P2]" in (_summ(_r_empty) or ""), str(_summ(_r_empty))[:90])

# TC11g/h（TSK-DEL-0498 TC6）：降级显示必须有区分度——"真缺" vs "键名漂移"
_r_typo = {"id": "TSK-PR-T", "status": "open", "title": "夹具键名拼错", "prioirty": "P1"}
_r_lvl = {"id": "TSK-PR-L", "status": "open", "title": "夹具level键", "level": "P3"}
_s_typo, _s_lvl = _summ(_r_typo), _summ(_r_lvl)
chk("TC11g 键名漂移（prioirty）⇒ 显示 未知字段 而不是 [?]（区分「读错键」与「没填」）",
    "未知字段" in (_s_typo or "") and "[?]" not in (_s_typo or ""), str(_s_typo)[:100])
chk("TC11h 其他候选键（level）也识别为未知字段，并点名是哪个键",
    "未知字段:level" in (_s_lvl or "") or ("未知字段" in (_s_lvl or "") and "level" in (_s_lvl or "")),
    str(_s_lvl)[:100])
chk("TC11i 两字段真缺时仍必须是 [?]（区分度不许把真缺失也说成未知字段）",
    "[?]" in (_s_none or "") and "未知字段" not in (_s_none or ""), str(_s_none)[:100])

# TC11j/k/l（TSK-DEL-0498 TC7，VP 2026-11-24 加，来源陈方思）：三种降级形态必须互不相同
_r_miss = {"id": "TSK-PR-M", "status": "open", "title": "夹具缺键"}                      # 两个键都没有
_r_null = {"id": "TSK-PR-Z", "status": "open", "title": "夹具键在null", "priority": None}  # 键在、值 null
_r_null2 = {"id": "TSK-PR-Z2", "status": "open", "title": "夹具双键null", "severity": None, "priority": None}
_s_miss, _s_null, _s_null2 = _summ(_r_miss), _summ(_r_null), _summ(_r_null2)
chk("TC11j 缺键 ⇒ 标『（缺键）』且保留 [?]（TC4 兼容）",
    "（缺键）" in (_s_miss or "") and "[?]" in (_s_miss or ""), str(_s_miss)[:110])
chk("TC11k 键在但值为 null ⇒ 标『（键在但值为 null）』且点名键名",
    "键在但值为 null" in (_s_null or "") and "priority" in (_s_null or ""), str(_s_null)[:110])
chk("TC11k2 两个键都在且都为 null ⇒ 也走 null 分支，不许退化成『缺键』",
    "键在但值为 null" in (_s_null2 or "") and "（缺键）" not in (_s_null2 or ""), str(_s_null2)[:110])
chk("TC11l 三种病因（缺键 / 键在null / 键名漂移）在输出上两两不同 —— 不许共用同一符号",
    len({_s_miss, _s_null, _s_typo}) == 3, "%s | %s | %s" % (str(_s_miss)[:40], str(_s_null)[:40], str(_s_typo)[:40]))

print("\n结果：%s（失败 %d 条）" % ("全部通过" if not fails else "有失败", len(fails)))
sys.exit(0 if not fails else 1)
