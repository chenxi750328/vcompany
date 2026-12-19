#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-rules-trigger-token.py —— 注入索引行不许吐"半个标识符"。

来由（2026-11-30T01:1x，总裁令逐条核对注入件）：
  R-20261221 原文「rc 码表必须声明 **rc_namespace**（件内局部码…」
  被注入成「- R-20261221〔参数〕rc 码表必须声明 **rc_names**」——
  `rc_names` 是 `rc_namespace` 的前缀，**看起来完全像一个真字段名**。
  照着 prompt 做的人会去声明 `rc_names`，而规则要求的是 `rc_namespace`。
  ⇒ 截断不只丢信息，它能**造出一个假标识符**。这类比"半词让人懵"更坏：半词看得出是断的，假标识符看不出。

三阶自证：
  ① 一阶（旧实现会红）：_trig18 对含长标识符的文本，输出末段不得是被截断的标识符前缀
  ② 二阶（反例不红）：文本本身短于 n ⇒ 原样返回，不许为了"安全"砍掉真内容
  ③ 三阶（真实件）：注入件里每条索引行的末段 ASCII 标识符，必须是 registry 原文里的**完整词**
     （用词边界判，不是 startswith —— `rc_names` 是 `rc_namespace` 的前缀，startswith 会放过它）
强度=behavior：真调 rules-render._trig18 + 真读 config/rules/ag-rules.md 与 rules/registry.json。
"""
# FIXTURE-HISTORICAL: R-20261215 摘要漏掉「例外」二字 @2026-11-30T02:0x — ④ 判据打印「例外在第 16 字（预算 18）｜摘要=…」并红

import importlib.util, json, re, sys

BASE = "/home/cx/dptest"
spec = importlib.util.spec_from_file_location("rr", BASE + "/tools/rules-render.py")
rr = importlib.util.module_from_spec(spec); spec.loader.exec_module(rr)

ok = bad = 0


def chk(name, cond, detail):
    global ok, bad
    print(("  ✅ " if cond else "  ❌ ") + name + "｜" + detail)
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)


TXT = "rc 码表必须声明 rc_namespace（件内局部码，不是全仓全局码）"
out = rr._trig18(TXT, 18)
# ① 输出末段不得是"被切断的标识符"：把输出末段当 token 看，它必须是原文的完整 token
tail = re.search(r"[A-Za-z0-9_.\-]+\Z", out)
partial = bool(tail) and not re.search(
    r"(?<![A-Za-z0-9_.\-])%s(?![A-Za-z0-9_.\-])" % re.escape(tail.group(0)), TXT)
chk("① 不吐半个标识符", not partial, "输出 %r ｜末段 token %r" % (out, tail.group(0) if tail else None))

# ② 短文本原样返回
short = "台账 append-only"
chk("② 短文本不砍", rr._trig18(short, 18) == short, "输出 %r" % rr._trig18(short, 18))

# ③ 真实注入件：每行末段标识符必须是原文完整词
reg = json.load(open(BASE + "/rules/registry.json", encoding="utf-8"))
texts = {r["id"]: str(r.get("text") or "") for r in reg["rules"]}
md = open(BASE + "/config/rules/ag-rules.md", encoding="utf-8").read()
blk = md.split("<!-- REGISTRY-AUTO:BEGIN -->")[1].split("<!-- REGISTRY-AUTO:END -->")[0]
offenders = []
for line in blk.splitlines():
    m = re.match(r"^-\s+([A-Za-z][A-Za-z0-9._\-]*)\s*〔[^〕]*〕(.*)$", line.strip())
    if not m:
        continue
    rid, trig = m.group(1), m.group(2)
    t = re.search(r"[A-Za-z0-9_.\-]+\Z", trig)
    if not t or not trig.endswith(t.group(0)):
        continue
    tok = t.group(0)
    body = texts.get(rid, "")
    if not re.search(r"(?<![A-Za-z0-9_.\-])%s(?![A-Za-z0-9_.\-])" % re.escape(tok), body):
        offenders.append((rid, tok))
chk("③ 注入件无假标识符", not offenders,
    "行数 %d ｜越界 %d %s" % (len([l for l in blk.splitlines() if re.match(r'^-\s+[A-Za-z]', l.strip())]),
                          len(offenders), offenders[:3]))

print("\n强度=behavior（真调 _trig18 + 真读注入件与 registry）")

# ★ 2026-11-30T02:0x（陈方弦让我核 A 类 5 条例外位置时实测出的一格）：
#   边界回退本身就是一次截断。R-20261215「台账 append-only 的例外边界（…」——「例外」在第 16 字
#   （**在 18 字预算内**），但回退到第 15 字的空格后只剩 15 字，只差 2 字把例外删了。
_body_a = "台账 append-only 的例外边界（总裁 2026-11-27 裁 TSK-DEC-0640=A）"
_t_a = rr._trig18(_body_a, 18)
chk("④ 例外词在预算内时不得被回退删掉", "例外" in _t_a,
    "例外在第 %d 字（预算 18）｜摘要=%r" % (_body_a.index("例外"), _t_a))
_body_b = "已建单：给出 task_id → 认领执行。但不得重复建单"
_t_b = rr._trig18(_body_b, 18)
chk("⑤ 反例不红：例外词在预算外不许硬塞", "但" not in _t_b and len(_t_b) <= 22,
    "但 在第 %d 字｜摘要=%r（%d 字）" % (_body_b.index("但"), _t_b, len(_t_b)))

# ★ 2026-11-30T02:5x（陈方弦 §9.459 判据 2）：**不可达的修复分支 = 死代码**。
#   c-196 之前，标点边界分支里直接 return，所以"补回例外词"这段永远走不到——
#   而它看起来和修好了一样（作者从此不再找它）。⇒ 判据：必须证明分支被执行过。
import json as _json
_reg = _json.load(open("/home/cx/dptest/rules/registry.json", encoding="utf-8"))
_approved = [r for r in _reg["rules"] if r.get("status") in ("approved", "effective")]
_paths = {}
for _r in _approved:
    _tr = []
    rr._trig18(str(_r.get("text") or ""), 18, trace=_tr)
    for _p in _tr:
        _paths[_p] = _paths.get(_p, 0) + 1
chk("⑥ 分支可达性：exc_restore 必须真的被执行过（不是死代码）", _paths.get("exc_restore", 0) >= 1,
    "分支计数 %s" % _paths)
_tr15 = []
rr._trig18("台账 append-only 的例外边界（总裁 2026-11-27 裁 TSK-DEC-0640=A）", 18, trace=_tr15)
chk("⑦ R-20261215 走的是 punct→exc_restore 两跳（而不是直接 return）", _tr15 == ["punct", "exc_restore"],
    "路径 %s" % _tr15)

print("判据：✅ %d ❌ %d" % (ok, bad))
sys.exit(1 if bad else 0)
