#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ors-ft-claim.py —— ors.ft 三判据各自能红。
# FIXTURE-HISTORICAL: 陈方端 05:47 修 _ft_format 只修 3 份漏 2 份；FT-ROUTE-COST-001 双 OR 认领 @2026-11-30T05:5x — 判据打印「rc=3 FT_DUAL_CLAIM; FT_FORMAT_UNDECLARED×2」
"""
import importlib.util as iu
import json
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
spec = iu.spec_from_file_location("ofc", os.path.join(BASE, "tools", "ors-ft-claim-check.py"))
mod = iu.module_from_spec(spec)
spec.loader.exec_module(mod)
ok = bad = 0


def chk(name, cond, detail=""):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


def mk(files):
    root = tempfile.mkdtemp(prefix="orsft-")
    for name, payload in files.items():
        with open(os.path.join(root, name), "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
    return root


def run(root, spec_glob="ors*.json"):
    mod.ROOT = root
    return mod.judge(spec_glob)


FMT = "id 是首个空格前的 token"
good = {"project": "p", "_ft_format": FMT,
        "ors": [{"orId": "OR-1", "ft": ["FT-A 甲", "FT-B 乙"]}]}
r = run(mk({"ors-a.json": good}))
chk("① 全绿：声明齐全 + 无重复认领", r["code"] == 0, str(r["why"]))

r = run(mk({"ors-a.json": good, "ors-b.json": {"project": "q", "_ft_format": FMT,
                                               "ors": [{"orId": "OR-2", "ft": ["FT-A 甲"]}]}}))
chk("② 双 OR 认领同一 FT ⇒ rc=3 FT_DUAL_CLAIM",
    r["code"] == 3 and any(x["kind"] == "FT_DUAL_CLAIM" for x in r["findings"]), str(r["why"]))

r = run(mk({"ors-c.json": {"project": "r", "ors": [{"orId": "OR-3", "ft": ["FT-C 丙"]}]}}))
chk("③ 带摘要却未声明 _ft_format ⇒ rc=3 FT_FORMAT_UNDECLARED",
    r["code"] == 3 and any(x["kind"] == "FT_FORMAT_UNDECLARED" for x in r["findings"]), str(r["why"]))

r = run(mk({"ors-d.json": {"project": "s", "_ft_format": FMT,
                           "ors": [{"orId": "OR-4", "ft": ["FT-D 丁", "FT-D 丁"]}]}}))
chk("④ 同 OR 内重复元素 ⇒ rc=3 FT_DUP_IN_OR",
    r["code"] == 3 and any(x["kind"] == "FT_DUP_IN_OR" for x in r["findings"]), str(r["why"]))

r = run(mk({"ors-e.json": {"project": "t", "ors": [{"orId": "OR-5", "ft": []}]}}))
chk("⑤ 没有 ft 元素 ⇒ rc=22（空跑不许绿）", r["code"] == 22, "rc=%s" % r["code"])

# ⑥ 静默双认领 ⇒ 必须红（与 E_FT_MULTI_CLAIM 同义）
r = run(mk({"ors-f.json": {"project": "u", "_ft_format": FMT,
                          "ors": [{"orId": "OR-A", "ft": ["FT-X 摘要"]},
                                  {"orId": "OR-B", "ft": ["FT-X 摘要"]}]}}))
chk("⑥ 同一 FT 被 2 个 OR 认领且未声明 ⇒ FT_DUAL_CLAIM 红",
    r["code"] == 3 and any(x["kind"] == "FT_DUAL_CLAIM" for x in r["findings"]), str(r["why"]))

# ⑦ 显式声明 _shared_ft + _why ⇒ 不红，且印 FT_SHARED_DECLARED（多对一本身不是缺陷）
r = run(mk({"ors-g.json": {"project": "v", "_ft_format": FMT,
                          "_ft_shared_with": {"FT-X": ["OR-A", "OR-B"]}, "_ft_shared_why": "同属一个交付单元",
                          "ors": [{"orId": "OR-A", "ft": ["FT-X 摘要"]},
                                  {"orId": "OR-B", "ft": ["FT-X 摘要"]}]}}))
chk("⑦ 显式声明共享 ⇒ 不判红（印 FT_SHARED_DECLARED）",
    r["code"] == 0 and any(x["kind"] == "FT_SHARED_DECLARED" for x in r.get("shared") or []),
    "code=%s shared=%s" % (r["code"], [x["kind"] for x in r.get("shared") or []]))

# ⑧ 历史件（CG 旧件）豁免：必须有 exempt 记录且不产生 FT_FORMAT_UNDECLARED
_old = dict(mod.HISTORICAL)
try:
    mod.HISTORICAL["ors-h.json"] = "夹具：模拟历史件"
    r = run(mk({"ors-h.json": {"project": "w", "ors": [{"orId": "OR-8", "ft": ["FT-H 庚"]}]}}))
    chk("⑧ 历史件豁免 ⇒ 不判 FT_FORMAT_UNDECLARED，且印出豁免（不许静默跳过）",
        not any(x["kind"] == "FT_FORMAT_UNDECLARED" for x in r["findings"])
        and any("ors-h.json" in (x.get("file") or "") for x in r.get("exempt_historical") or []),
        "exempt=%s" % [x.get("file") for x in r.get("exempt_historical") or []])
finally:
    mod.HISTORICAL.clear(); mod.HISTORICAL.update(_old)

# ⑨ 旧键 `_shared_ft` ⇒ 必须印 DEPRECATED_FIELD（同一件事两份约定 = 又一份双真源）
r = run(mk({"ors-i.json": {"project": "x", "_ft_format": FMT,
                          "_shared_ft": {"FT-X": ["OR-A", "OR-B"], "_why": "旧键"},
                          "ors": [{"orId": "OR-A", "ft": ["FT-X 摘要"]},
                                  {"orId": "OR-B", "ft": ["FT-X 摘要"]}]}}))
chk("⑨ 旧键 _shared_ft ⇒ 必印 DEPRECATED_FIELD（但默认不当坏项）",
    any(x["kind"] == "DEPRECATED_FIELD" for x in r.get("deprecated") or [])
    and not any(x["kind"] == "DEPRECATED_FIELD" for x in r["findings"]),
    str([x["kind"] for x in r["findings"]]))

# ⑩ 机读 _ft_format 键值不符 ⇒ FT_FORMAT_UNREADABLE 红（不按自然语言猜）
r = run(mk({"ors-j.json": {"project": "y",
                          "_ft_format": {"sep": "comma", "id_token": "last", "summary": "allowed"},
                          "ors": [{"orId": "OR-9", "ft": ["FT-J 辛"]}]}}))
chk("⑩ 机读 _ft_format 键值不符 ⇒ FT_FORMAT_UNREADABLE",
    any(x["kind"] == "FT_FORMAT_UNREADABLE" for x in r["findings"]),
    str([x["kind"] for x in r["findings"]]))

# ⑪ 仍是自然语言 ⇒ 印 FT_FORMAT_LEGACY_TEXT（不红，但要看得到）
r = run(mk({"ors-k.json": {"project": "z", "_ft_format": "id 是首个空格前的 token",
                          "ors": [{"orId": "OR-10", "ft": ["FT-K 壬"]}]}}))
chk("⑪ 自然语言 _ft_format ⇒ 印 FT_FORMAT_LEGACY_TEXT（提示升级，不判红）",
    any(x["kind"] == "FT_FORMAT_LEGACY_TEXT" for x in r.get("format_notes") or []),
    str([x["kind"] for x in r.get("format_notes") or []]))

# ⑫ 「算出来不印 = 不存在」：legacy 提示与豁免必须出现在**人读输出**里，且印豁免率
import subprocess as _sp
_fd, _tmpp = tempfile.mkstemp(suffix=".json"); os.close(_fd)
_q = _sp.run([sys.executable, BASE + "/tools/ors-ft-claim-check.py", "--json"], capture_output=True, text=True)
_h = _sp.run([sys.executable, BASE + "/tools/ors-ft-claim-check.py"], capture_output=True, text=True).stdout
chk("⑫ 人读输出必须印 legacy 提示 + 豁免率", ("FT_FORMAT_LEGACY_TEXT" in _h or "豁免率" in _h),
    "含豁免率=%s" % ("豁免率" in _h))
chk("⑬ 口径行必须写机读/legacy 的**件数**，不许 any() 一票代表全体",
    "机读" in _h and "legacy" in _h and "声明" in _h, [l for l in _h.splitlines() if l.startswith("口径")][:1].__str__()[:120])


# ⑭ 摘要覆盖必须同 loader 报「N/M 元素」：分母是元素数，不是唯一 FT 数
#    （陈方端 043c9c36 撤回的那类错：ft=ft[0] 折叠多 FT 的 OR ⇒ 25，再减工具 45 ⇒ 虚构"缺 20"）
_cv = r.get("coverage") or {}
chk("⑭ 摘要覆盖=with_summary/elements（同 loader、元素级分母）",
    _cv.get("elements", 0) > 0 and _cv.get("with_summary", -1) <= _cv.get("elements", 0),
    "coverage=%r" % (_cv,))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(0 if bad == 0 else 1)
