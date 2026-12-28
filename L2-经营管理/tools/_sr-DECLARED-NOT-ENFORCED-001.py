#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DECLARED-NOT-ENFORCED-001：**声明了不执行 = 比没声明更坏**。

来历（CTO chat-20261204-193801-c289b5 §三，把我的话升格成独立缺陷类）：
```
今天四个实例：
 ① expect_rc：build 写、用例声明、**runner 不读** ⇒ 3 条元判据差点被"修好"
 ② format-fix-queue：默认 rc=0（看增量不看存量）⇒ 76 条存量永不报警
 ③ CTO 的 E_ROW_COLS 第一版：报了错但**不阻断写** ⇒ 索引照样落残句
 ④ sign-supersede-audit 类：字段在件里，下游从不读
★ 判法：**每个被声明的字段，必须有且只有一处执行点；找不到执行点 ⇒ 红。**
```
★ 为什么"声明了不执行"比"没有声明"更坏（我原话，CTO 升格）：
```
没有声明 ⇒ 人知道这里没约束 ⇒ 会去补
声明了不执行 ⇒ 人以为已经表达过了 ⇒ **连补的动力都没有了**
⇒ 它比假绿更坏：假绿至少还会被"真红"抓到，假声明连红的概念都没有。
```
★ 本件怎么判（不做模糊匹配，只判"建侧有、判侧无"）：
```
对每个待查字段 f：
  在 tools/ + data/ 下 grep 出所有出现 f 的**文件**
  按文件名分两侧：BUILD 侧（build/registry/emit/export 或名字含 cases）｜
                  JUDGE 侧（run/runner/verdict/gate/check/判据件 _sr-* _test-*）
  BUILD 有、JUDGE **一个都没有** ⇒ 红（声明了不执行）
  JUDGE 有但全是同一个文件 ⇒ 也要报（"有且只有一处执行点"≠"只在一处提了一嘴"）
  两侧都没有 ⇒ 不可判（空集不许绿）
```
★ 本件自己的自证必须包含"改坏能红"：把检查对象换成一个**故意只写在 build 里**的字段 ⇒ 必须红。

用法：
  python3 tools/_sr-DECLARED-NOT-ENFORCED-001.py                 # 查默认字段表
  python3 tools/_sr-DECLARED-NOT-ENFORCED-001.py --field expect_rc
  python3 tools/_sr-DECLARED-NOT-ENFORCED-001.py --selftest
rc：0 全部有执行点 ｜1 有声明未执行 ｜2 不可判
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 默认查这些字段（都是今天真的出过事的）
FIELDS = ["expect_rc", "expect_rc_until", "can_red_proof", "expect_rc_until_iso"]

BUILD_HINT = re.compile(r"(build|registry|emit|export|cases|gen[-_]|seed)", re.I)
JUDGE_HINT = re.compile(r"(run|runner|verdict|gate|judge|eval|check|_sr-|_test-)", re.I)

SCAN_DIRS = ["tools", "scripts", "data/qa"]
# ★★★ 2026-12-04 CTO chat-20261204-210427 第二点抓到我的域缺口：
#   `can_red_proof` / `expect_rc` **声明在 data/qa/*.json**（用例数据），执行在 .py 里。
#   我只扫 .py/.sh ⇒ 任何"声明在数据、执行在代码"的字段都被我读成「只在 JUDGE 侧」，
#   于是"can_red_proof 只在 JUDGE 侧"这句是**错的**——它在 41 条用例里声明着。
#   ★ 这是同一个病第五次，而这次是**我的判据自己犯的**：
#     域由遍历函数的**扩展名过滤**决定，而我没为它签字。
#     与 os.walk 不跟软链是同一个东西。
SCAN_EXTS = (".py", ".sh", ".json")
# ★ 数据侧文件（声明在这里，执行在代码里）——报数时必须分开，否则"声明覆盖率"虚高
DATA_EXT = (".json",)


_CACHE = {}


def _load(dirs=None):
    """一次性把所有扫描文件读进来（按 dirs 缓存），避免对每个字段重复读盘。"""
    key = tuple(dirs or SCAN_DIRS)
    # ★ 传入显式 dirs（自证用的临时目录）⇒ **不缓存**：夹具会在同一目录里继续加文件，
    #   缓存会让后几阶读到旧清单 ⇒ 阶5/阶6 返回 None（我自己的自证抓到的）。
    if key in _CACHE and not dirs:
        return _CACHE[key]
    me = os.path.basename(__file__)
    items = []
    # ★★ 2026-12-04 我自己的件在这里卡死过两次（glob('**', recursive=True) 超 60s）：
    #   tools/ 下 1321 个 .py、22 个子目录，其中 feishu-bridge 52M / ui-test 22M / __pycache__ 22M。
    #   ⇒ 域不是"全部 .py"，域是"**本仓的判据与生成脚本**"。显式排除依赖目录与缓存目录，
    #     并限制单文件 512KB（判据/脚本没有那么大；超了的是数据或产物）。
    #   这不是为了跑得快而缩域 —— 是把"哪些文件算本仓源码"显式写出来（今天的教训之一）。
    PRUNE = {"__pycache__", "node_modules", ".git", "dist", "build", "ui-test",
             "feishu-bridge", ".venv", "venv"}
    MAXBYTES = 512 * 1024
    for d in key:
        base = os.path.join(ROOT, d)
        for dp, dns, fns in os.walk(base):
            dns[:] = [x for x in dns if x not in PRUNE]
            depth = os.path.relpath(dp, base).count(os.sep)
            if depth >= 3:
                dns[:] = []
            for fnm in fns:
                if not fnm.endswith(SCAN_EXTS):
                    continue
                if fnm == me:
                    continue          # 本件自己不算（它当然会提到字段名）
                p = os.path.join(dp, fnm)
                try:
                    if os.path.getsize(p) > MAXBYTES:
                        continue
                    s = open(p, encoding="utf-8", errors="replace").read()
                except Exception:
                    continue
                items.append((os.path.relpath(p, ROOT), fnm, s))
    if not dirs:
        _CACHE[key] = items
    return items


def _data_occ(field, rel, s):
    """数据侧按**用例条数**计，键定义 = `d["cases"][*]` 里带该字段的对象个数。

    ★★ 2026-12-04 我自己在三分钟内报出三个不同的数：44 / 42 / 33。
       44 = 任意嵌套出现次数（我第一版）；42 = 同上但换个遍历；33 = cases 里真的带这个字段的条数。
       ★ 这正是我今天一直在骂的那件事：**同一个数配三把键**。
       ⇒ 键定义固定为 `d["cases"][i]`，其余嵌套出现**不计**（它们多半是索引/摘要副本）。
       并在输出里同行打出 `对象键 = d.cases[*]`，否则这个数不可引用。
    """
    # ★★ 只吞**解析错**，绝不吞 NameError ——
    #   我这边就是 `import json` 漏了，而 `except Exception: return None` 把 NameError 吞成 None，
    #   于是数据侧声明数变成 0、输出显示「BUILD 3」，**看上去一切正常**。
    #   ⇒ 过宽的 except 会把"代码坏了"伪装成"数据没有"。这是「静止的两种含义」的又一例。
    try:
        d = json.loads(s)
    except json.JSONDecodeError:
        return None
    cases = d.get("cases")
    if not isinstance(cases, list):
        return None
    return sum(1 for c in cases if isinstance(c, dict) and field in c)


def files_for(field, dirs=None):
    """返回 (build_files, judge_files, other_files) + 数据侧出现次数。"""
    b, j, o = [], [], []
    data_occ = 0
    for rel, name, s in _load(dirs):
        if field not in s:
            continue
        if name.endswith(DATA_EXT):
            _n = _data_occ(field, rel, s)
            if _n:
                data_occ += _n
            b.append(rel)
        elif BUILD_HINT.search(name):
            b.append(rel)
        elif JUDGE_HINT.search(name):
            j.append(rel)
        else:
            o.append(rel)
    return b, j, o, data_occ


def _mention_only(field, rel):
    """该件里 field 是否只出现在注释/docstring 行里（提到 != 消费）。"""
    import re as _re
    try:
        _txt = open(os.path.join(ROOT, rel), encoding="utf-8", errors="replace").read()
    except Exception:
        return False
    _txt = _re.sub(chr(34)*3 + "[\\s\\S]*?" + chr(34)*3, "", _txt)
    _txt = _re.sub(chr(39)*3 + "[\\s\\S]*?" + chr(39)*3, "", _txt)
    _txt = "\n".join(_ln for _ln in _txt.splitlines() if not _ln.lstrip().startswith("#"))
    return field not in _txt


def judge_field(field, dirs=None):
    """返回 (ok, msg, detail)。"""
    b, j, o, data_occ = files_for(field, dirs)
    # ★★ CTO chat-20261204-211500 第三点：**凡报"N 处在用"，必须同时报"N 处中几处是自指"**。
    #   否则这个数不能用来判牢不牢 —— **自指的判据替自己背书，等于没背书**。
    #   自指 = 该判据件本身也声明了这个字段（它既是被检查对象，又是检查者）。
    #   ★ 自指的可机检定义（对齐 CTO 的例子「读它的只有 2 件，其中 1 件是我自己的判据 => 1/2」）：
    #     消费方本身也是判据件（_test-* / _sr-*）=> 判据件替判据件背书，等于没背书。
    #   ★ 另报「只提到不算消费」：命中位置全在注释/docstring 里的件，标为待核，不计入消费方。
    # ★★★ CTO chat-20261204-222414-b9db8b §二 改定义：自指不按「是不是判据件」分，
    #   改按**执行面**：「消费方是否与生产门禁共用同一条执行链」。
    #   理由（他给的，我认）：文件名不是语义。反例两条都成立——
    #     ① 一个 _test-* 也可能只是文档里提过（写得出，就该经得起定义检验）
    #     ② 非 _test/_sr 的件（regression-run.py）也可能消费 ⇒ 按"判据件"分会漏它
    #   今晚的现成例子：expect_marker 的消费方 ft-case-runner **不在回归执行链上**
    #     ⇒ 按新定义它连"消费方"都不是。
    #   机检形态：该件是否被回归/门禁链引用（regression-cases*.json 的 cmd 里点名，
    #   或被 regression-run.py / dsh-plugin-gate.py / dsh-config-apply.sh 直接调用）。
    _CHAIN = ("regression-cases.json", "regression-cases-extra.json", "regression-run.py",
              "dsh-plugin-gate.py", "dsh-config-apply.sh", "checklist/gates.py")

    def _chain_text():
        _t = []
        for _rel in _CHAIN:
            _p = os.path.join(ROOT, _rel)
            if os.path.isfile(_p):
                try:
                    _t.append(open(_p, encoding="utf-8", errors="replace").read())
                except Exception:
                    pass
        return "\n".join(_t)

    _CHAIN_TXT = _chain_text()

    # ★ 链上的**执行者本身**也算自指：regression-run.py 消费 expect_rc = 门禁执行器判自己的声明字段。
    #   只查"名字是否出现在链配置文件里"会把它判成非自指 —— 而它正是 CTO 说的那个"会被漏掉"的例子。
    _RUNNERS = {"regression-run.py", "gates.py", "dsh-plugin-gate.py", "dsh-config-apply.sh",
                "regression-cases.py", "checklist/gates.py"}

    def _is_judge(x):
        """自指 = 消费方在**执行面**上（与生产门禁同一条执行链）。跑得到 ⇒ 自指；跑不到 ⇒ 不算。"""
        _bn = os.path.basename(x)
        return _bn in _RUNNERS or _bn in _CHAIN_TXT
    _consumers = [x for x in j if not _mention_only(field, x)]
    _self = sorted(x for x in _consumers if _is_judge(x))
    _mention = sorted(set(j) - set(_consumers))
    if j:
        _selftag = (" ｜**自指 %d/%d**（消费方与生产门禁同一条执行链）%s%s"
                    % (len(_self), len(_consumers),
                       ("：" + ", ".join(os.path.basename(x) for x in _self)) if _self else "",
                       (" ｜**只提到未消费 %d 件**：%s"
                        % (len(_mention), ", ".join(os.path.basename(x) for x in _mention)))
                       if _mention else ""))
    else:
        _selftag = ""
    # ★ 两侧都报数：BUILD（含 cases/data 声明，按**声明次数**）｜JUDGE（执行点，按文件数）
    _bdescr = ("%d（其中数据侧声明 **%d** 处）" % (len(b), data_occ)) if data_occ else str(len(b))
    if not b and not j and not o:
        return None, "%s：两侧都没有提到 ⇒ 不可判（空集不许绿）" % field, (b, j, o)
    if b and not j:
        return False, ("%s：**声明未执行** —— BUILD 侧 %s 个文件提到，JUDGE 侧 0 个 ⇒ "
                       "这个字段写进用例了但没人读它" % (field, _bdescr)), (b, j, o)
    if j and not b:
        return True, ("%s：只在 JUDGE 侧 %d 个文件出现（无声明侧）⇒ 不算声明未执行%s"
                      % (field, len(j), _selftag)), (b, j, o)
    if len(j) == 1 and len(b) >= 1:
        return True, ("%s：BUILD %s ｜JUDGE %d（**执行点只有一处，请确认那一处真的判了**）%s"
                      % (field, _bdescr, len(j), _selftag)), (b, j, o)
    return True, ("%s：BUILD %s ｜JUDGE %d ｜其它 %d%s"
                  % (field, _bdescr, len(j), len(o), _selftag)), (b, j, o)


def report(fields):
    print("=== 声明了不执行（DECLARED-NOT-ENFORCED）===")
    # ★ 统计口径必须同屏（今天的硬规矩）：数据侧那三个数是**用例条数**，不是文件数、不是任意嵌套出现次数
    print("  **对象键 = d[\"cases\"][*]**（数据侧声明数按用例条数计；任意嵌套出现次数不计——那是另一个数）")
    bad_n = 0
    judged = 0
    for f in fields:
        ok, msg, (b, j, o) = judge_field(f)
        if ok is None:
            print("  ⏸️ " + msg)
            continue
        judged += 1
        if not ok:
            bad_n += 1
            print("  ❌ " + msg)
            for x in b[:4]:
                print("       BUILD 侧：%s" % x)
            if not j:
                print("       JUDGE 侧：**（空）**")
        else:
            print("  ✅ " + msg)
    print()
    print("  域：查了 %d 个字段 ｜有执行点 %d ｜声明未执行 %d" % (judged, judged - bad_n, bad_n))
    if not judged:
        print("  ⏸️ 不可判：一个字段都没查成 ⇒ 空集不许绿")
        return 2
    print("  结论：声明未执行 %d 个 ⇒ rc=%d" % (bad_n, 0 if not bad_n else 1))
    return 0 if not bad_n else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    # 阶1-3 用真实存在的字段
    r = judge_field("can_red_proof")
    rep("阶1 真实字段 can_red_proof：BUILD 与 JUDGE 两侧都有 ⇒ 不判红", r[0] is not False,
        str(r[0]))
    r2 = judge_field("expect_rc")
    rep("阶2 真实字段 expect_rc：能判出结果（ok 非 None）", r2[0] is not None, str(r2[0]))
    r3 = judge_field("__不存在的字段名_zzz__")
    rep("阶3 ★不存在的字段 ⇒ 不可判（None），不判绿也不判红", r3[0] is None, "None")

    # 阶4 ★★ 改坏能红：造一个只在"build 侧"文件名里出现的字段
    import tempfile
    td = tempfile.mkdtemp()
    open(os.path.join(td, "cases-build.py"), "w").write("x = 'ONLY_BUILD_FIELD_2026'\n")
    r4 = judge_field("ONLY_BUILD_FIELD_2026", dirs=[td])
    rep("阶4 ★★只在 BUILD 侧出现 ⇒ **必须红**（声明未执行）", r4[0] is False, str(r4[0]))

    # 阶5 ★ 两侧都有 ⇒ 不红
    open(os.path.join(td, "runner-verdict.py"), "w").write("y = 'BOTH_FIELD_2026'\n")
    open(os.path.join(td, "cases-build2.py"), "w").write("z = 'BOTH_FIELD_2026'\n")
    r5 = judge_field("BOTH_FIELD_2026", dirs=[td])
    rep("阶5 两侧都有 ⇒ 不红（否则本判据恒红）", r5[0] is True, str(r5[0]))

    # 阶6 只在 JUDGE 侧 ⇒ 不算声明未执行
    open(os.path.join(td, "gate-only.py"), "w").write("w = 'ONLY_JUDGE_2026'\n")
    r6 = judge_field("ONLY_JUDGE_2026", dirs=[td])
    rep("阶6 只在 JUDGE 侧 ⇒ 不红（没声明谈不上未执行）", r6[0] is True, str(r6[0]))

    # ★★★ 阶7（CTO chat-20261204-211500 第四点）：**自证里必须有一阶跑真域**。
    #   前六阶全跑在我自己造的临时目录上 —— 那只能证明"我以为的坏会红"，
    #   不能证明"真工具树/data/qa 上跑得动、且数非空"。前面所有阶都可能绿着一个从未碰过真域的实现。
    _real = files_for(FIELDS[0])
    _rb, _rj, _ro, _rd = _real
    rep("阶7 ★★真域（tools/ + scripts/ + data/qa）跑得动且非空——否则前六阶只是一堆夹具的绿",
        (_rb or _rj or _ro) and (_rd > 0), "BUILD %d ｜JUDGE %d ｜其它 %d ｜数据侧声明 %d 处"
        % (len(_rb), len(_rj), len(_ro), _rd))

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--field", action="append")
    a = ap.parse_args()
    return _st() if a.selftest else report(a.field or FIELDS)


if __name__ == "__main__":
    sys.exit(main())
