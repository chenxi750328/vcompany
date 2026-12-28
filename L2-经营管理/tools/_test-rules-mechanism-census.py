#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-rules-mechanism-census.py —— 「规则点名的机制在仓里有没有」这份判据必须能红。

来由（2026-11-30T01:5x）：这台仪器**头两次都假绿**，原因都是"判据读到了它自己"。
  ① 语料含 rules/ docs/ ⇒ 规则正文命中它自己（报 0 缺口）
  ② 语料含本件自己的 docstring（里面列了那 5 个缺失 token 作例子）⇒ 仍然 0 缺口
判据：
  A 一阶（必须绿）：R-20261215 的 4 个 token（--retract-case / retracted_index /
    E_CASES_RETRACTED / E_TASK_HASH_MISMATCH）必须在仓里 —— 2026-11-30 已实现（tools/ledger-retract.py）
  B 反例不红：R-20261215 的 `--reason` 与 `test_cases` 必须在仓里（不许把"存在"判成"缺"）
  C 自指检查：语料里不许出现本件自身路径，也不许出现 rules/ 与 docs/ 前缀
  D 已实现：rc_namespace 必须在仓里（AST 名/字符串常量，不是注释）
  E 已实现：R-20261221 的 rc_namespace 必须判存在
  F 三分：enforcement=None 必须按「实现缺 / 登记缺 / 判据面缺」分档
  G 三分：解析失败的文件必须让 token 落 ⬜
  H 排除清单必须可印
  I 域新鲜度必须与绿同屏
  J 异常不许变成判决
  K 改坏⇒红（AC③）：把已落实机制名改坏 ⇒ census 回 rc=3 且点名该 token
     方法：构造不含该 token 的临时语料，确认 exists() 判缺、classify() 判 unimplemented
强度=behavior：真跑 census 的 token 抽取 + 语料加载 + 存在性判定。
"""
# FIXTURE-HISTORICAL: R-20261221 的 rc_namespace 在仓里 0 命中、registry enforcement 空 @2026-11-30T01:5x
#   2026-11-30 已实现（tools/rc_namespace.py），本件 A/D/E 从"必须判缺"翻为"必须判存在"

import importlib.util, json, os, sys

BASE = "/home/cx/dptest"
spec = importlib.util.spec_from_file_location("c", BASE + "/tools/rules-mechanism-census.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


reg = json.load(open(BASE + "/rules/registry.json", encoding="utf-8"))
txt = [r for r in reg["rules"] if r["id"] == "R-20261215"][0]["text"]
toks = m.tokens_of(txt)
corp, unjudged_real, excl_real = m._corpus()
missing = [t for t in toks if m.exists(t, corp, unjudged_real) is False]

# A 一阶（必须绿）：R-20261215 的 4 个 token 必须在仓里（2026-11-30 已实现）
must_have_retract = ["--retract-case", "retracted_index", "E_CASES_RETRACTED", "E_TASK_HASH_MISMATCH"]
chk("A 一阶：四个已实现机制必须判存在",
    all(t in toks and t not in missing for t in must_have_retract),
    "存在 %d 个：%s" % (len([t for t in must_have_retract if t not in missing]), ",".join(must_have_retract)))

must_have = ["--reason", "test_cases"]
chk("B 反例不红：已存在的 token 必须判存在",
    all(t in toks and t not in missing for t in must_have),
    "抽到 %d 个 token，其中存在的 %d" % (len(toks), len(toks) - len(missing)))

paths = [p for p, _ in corp]
self_ref = [p for p in paths if os.path.abspath(p) == os.path.abspath(BASE + "/tools/rules-mechanism-census.py")]
bad_prefix = [p for p in paths if p.startswith(BASE + "/rules/") or p.startswith(BASE + "/docs/")]

# D 已实现：rc_namespace 必须在仓里（AST 名/字符串常量，不是注释）
rn = [p for p, t in corp if "rc_namespace" in t]
chk("D 已实现：rc_namespace 必须在仓里（AST 名/字符串常量）",
    len(rn) > 0, "命中 %d 件：%s" % (len(rn), [os.path.basename(x) for x in rn[:3]]))

# E 已实现：R-20261221 的 rc_namespace 必须判存在
t21 = [r for r in reg["rules"] if r["id"] == "R-20261221"][0]["text"]
v21 = m.exists("rc_namespace", corp, unjudged_real)
chk("E 已实现：R-20261221 的 rc_namespace 必须判存在", v21 is True, "存在性=%r" % (v21,))

chk("C 语料不含自身与规则/文档目录",
    not self_ref and not bad_prefix,
    "自身 %d 件｜rules|docs %d 件｜语料 %d 件" % (len(self_ref), len(bad_prefix), len(paths)))

# F 三分：enforcement=None 必须按「实现缺 / 登记缺 / 判据面缺」分档
#   2026-11-30 已实现 4 条机制 ⇒ gap_kind 从 unimplemented 翻为 unregistered（token 点齐但 enforcement 空）
_rows = {x["id"]: x for x in m.classify(reg["rules"], corp)}
exp = {"R-20261215": "unregistered", "R-20261222": "unregistered",
       "R-20261221": "unregistered", "R-20261223": "unregistered",
       "R-20261209": "no_mechanism_named", "R-20261211": "no_mechanism_named",
       "R-20261212": "no_mechanism_named", "R-20261216": "no_mechanism_named"}
got = {k: (_rows.get(k) or {}).get("gap_kind") for k in exp}
chk("F 三分：8 条空载体按病种分档", got == exp, "实测 %s" % got)

# G 第三态：解析失败的文件必须让 token 落 ⬜
bad_src = "def f(:\n  pass\n"          # 语法坏
code = m._code_only(bad_src)
chk("G1 解析失败 ⇒ None（不是原文，也不是空串）", code is None,
    "返回 %r" % (code,))
v = m.exists("rc_namespace", [], unjudged=["/tmp/broken.py"])
chk("G2 有未判件时「找不到」必须是 None 而不是 False", v is None, "返回 %r" % (v,))
v2 = m.exists("rc_namespace", [], unjudged=None)
chk("G3 无未判件时找不到才是 False", v2 is False, "返回 %r" % (v2,))
_rows2 = {x["id"]: x for x in m.classify(
    [{"id": "R-X", "status": "approved", "text": "必须声明 `no_such_field_xyz`", "enforcement": ""}],
    [], unjudged=["/tmp/broken.py"])}
chk("G4 有未判件 ⇒ gap_kind=unjudged（不许判成 unimplemented）",
    _rows2.get("R-X", {}).get("gap_kind") == "unjudged", "实测 %s" % _rows2.get("R-X", {}).get("gap_kind"))

# H 排除清单必须可印
_ex = excl_real["excluded"]
chk("H1 排除清单含自身（file:self ≥1）", _ex.get("file:self", 0) >= 1, "实测 %s" % _ex)
chk("H2 排除清单含判据件（_test-|_mut_ ≥1）", _ex.get("file:_test-|_mut_", 0) >= 1, "实测 %d 件" % _ex.get("file:_test-|_mut_", 0))
chk("H3 排除清单含 sessions（我的对话不得进语料）", _ex.get("dir:sessions", 0) >= 1, "实测 %d 个目录" % _ex.get("dir:sessions", 0))
chk("H4 未进入的根为空（说明 SCAN_SUBDIRS 都存在，不是静默跳过）",
    excl_real["unvisited"] == [], "未进入 %s" % excl_real["unvisited"])

# I 域新鲜度必须与绿同屏
chk("I1 新鲜度字段存在且有值", bool(excl_real.get("newest")) and excl_real.get("newest")[0],
    "最近写入 %s" % (excl_real.get("newest", ("",0))[0].split("/")[-1],))
chk("I2 近 1 小时写入件数可印（int）", isinstance(excl_real.get("recent_1h"), int),
    "近 1h %s 件" % excl_real.get("recent_1h"))

# J ★ 异常不许变成判决：语料为空时必须 rc=22，不是"有缺名 N"
import subprocess
_r = subprocess.run([sys.executable, BASE + "/tools/rules-mechanism-census.py", "--only", "NO_SUCH_RULE"],
                    capture_output=True, text=True, timeout=120)
chk("J1 无匹配规则 ⇒ rc=22 未测到（不是 rc=0 全绿）", _r.returncode == 22,
    "rc=%s 首行=%s" % (_r.returncode, (_r.stdout or _r.stderr).splitlines()[0][:60] if (_r.stdout or _r.stderr) else ""))

# K 改坏⇒红（AC③）：把已落实机制名改坏 ⇒ census 回 rc=3 且点名该 token
# 方法：构造不含 rc_namespace 的临时语料，确认 exists() 判缺（False）、classify() 判 unimplemented
temp_corp = [(p, t) for p, t in corp if "rc_namespace" not in t]
v_k = m.exists("rc_namespace", temp_corp)
chk("K1 改坏 rc_namespace ⇒ exists 判缺（False）", v_k is False, "返回 %r" % (v_k,))
_rows_k = {x["id"]: x for x in m.classify(
    [{"id": "R-X", "status": "approved", "text": "必须声明 `rc_namespace`", "enforcement": ""}],
    temp_corp)}
chk("K2 改坏 rc_namespace ⇒ classify 判 unimplemented",
    _rows_k.get("R-X", {}).get("gap_kind") == "unimplemented", "实测 %s" % _rows_k.get("R-X", {}).get("gap_kind"))

print("\n判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
