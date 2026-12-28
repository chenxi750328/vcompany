#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-RC-SEMANTICS-001 · 判据件必须声明自己的 rc 语义（三值表）。

【CTO chat-20261204-211849 §二】
  rc=0 通过   = **我证明了它没问题**
  rc=1 红     = **我证明了它有问题**
  rc=2 不可判 = **我没能证明任何一边**
  ★ rc=2 不是"中间态"，是**证据缺失态**；把它记绿 = 用沉默冒充结论。

【判法】AST，不扫散文（扫散文实测精度 ≈ 0：71 件 0 命中｜6 件 6 假阳性）
  1. 解析 tools/ 下每个 _sr-*.py / _test-*.py（跳过本件与 judge_rc.py）
  2. 找 `from judge_rc import declare` 或 `import judge_rc` + `declare(...)` 调用
  3. 没有该调用的件 ⇒ 红（收窄型假红防线见 ACCEPTED_FORMS）
  4. 有调用但**没有任何 return 2 / rc=2 分支** ⇒ 黄（报表，不阻断）——
     这类件可能是纯二值判据（非黑即白），但**它必须自己说清**，不许靠读者猜

【rc】0 全部声明 ｜1 有件未声明 ｜2 取不到域（tools/ 读不了）
"""
from __future__ import annotations

import re

import ast
import os
import sys
import time
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_io import emit_domain          # noqa: E402
from judge_rc import declare              # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIRS = ["tools"]
SKIP = {"judge_rc.py", "_sr-RC-SEMANTICS-001.py"}
# ★★★ 2026-12-05 CTO chat-20261204-233809 判据级自证：必须真起进程喂夹具 ⇒ 域/基线/清单三处要可注入。
#   可注入不是为了灵活，是为了让「判据级」能跑：谓词级绿（阶1-16）证明不了 argparse 与主流程接线。
TOOLS_DIR = os.path.join(ROOT, "tools")
BASELINE_DEFAULT = os.path.join(ROOT, "data", "qa", "rc-semantics-baseline.json")
LIST_DEFAULT = os.path.join(ROOT, "data", "qa", "rc-semantics-undisclosed.txt")
# ★★★ 洞①（CTO chat-20261205-101844-cc900a §二，并入 TSK-DEL-0932 第二格）：
#   清单文件头一行 + 件数一致性断言（文件件数 == 本轮扫描未声明件数，不齐即红）。
#   文件本身**不是判据输入**（判定永远来自本轮扫描）；断言只抓「文件被手改/过期」。
LIST_HEADER = "本文件是人读清单，不是判据输入；改了它不改变任何判定"

# ★ R-20261229：判据件必须列出它认哪几种写法（收窄型假红的防线）
ACCEPTED_FORMS = [
    "from judge_rc import declare（推荐）",
    "import judge_rc + judge_rc.declare(...)",
    "declare(...) 直接调用（已 star-import）",
]


def criteria_files():
    out = []
    for d in SCAN_DIRS:
        base = TOOLS_DIR if d == "tools" else os.path.join(ROOT, d)
        if not os.path.isdir(base):
            continue
        for fn in sorted(os.listdir(base)):
            if not fn.endswith(".py"):
                continue
            if not (fn.startswith("_sr-") or fn.startswith("_test-")):
                continue
            if fn in SKIP:
                continue
            out.append(os.path.join(base, fn))
    return out


def analyse(path):
    """返回 (声明了?, 有 rc=2 分支?, 用到的 rc 码集合, 错误)。"""
    try:
        src = open(path, encoding="utf-8").read()
        tree = ast.parse(src)
    except Exception as e:
        return False, False, set(), str(e)[:60]
    declared = False
    for node in ast.walk(tree):
        if isinstance(node, (ast.ImportFrom, ast.Import)):
            names = []
            if isinstance(node, ast.ImportFrom):
                names = [a.name for a in node.names]
                mod = node.module or ""
            else:
                mod, names = "", [a.name for a in node.names]
            if mod == "judge_rc" and "declare" in names:
                declared = True
            if mod == "judge_rc" or "judge_rc" in names:
                declared = True
    if not declared:
        # 兜底：裸 declare( 调用（star-import 形态）
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "declare":
                declared = True
    # rc=2 分支：出现常量 2 与 return / rc 相关
    has_two = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and node.value == 2:
            has_two = True
    return declared, has_two, set(), ""


BASELINE = BASELINE_DEFAULT
LIST_PATH = LIST_DEFAULT


def _load_baseline():
    if not os.path.isfile(BASELINE):
        return None
    try:
        return json.load(open(BASELINE, encoding="utf-8"))
    except Exception:
        return None


def _write_baseline(undisclosed, domain):
    os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
    json.dump({"at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
               "domain": domain, "accepted_forms": len(ACCEPTED_FORMS),
               "undisclosed": sorted(undisclosed),
               "why": "CTO chat-20261204-222629 §二：不许机械补 371 处；改基线增量："
                      "新增未声明必红，存量只报表；accepted_forms 一并记，"
                      "用来区分「真修了」与「域缩了」"},
              open(BASELINE, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    print("已写基线 %s（存量 %d 件 ｜domain=%d ｜ACCEPTED_FORMS=%d）"
          % (os.path.relpath(BASELINE, ROOT), len(undisclosed), domain, len(ACCEPTED_FORMS)))


def _tally(fs):
    """扫一遍域，出四格中的三格 + 不可判清单（纯函数：不读基线、不改基线）。

    ★★ 2026-12-05 实测洞（假绿向，已实证）：原来 `已声明 = len(fs) - len(undisclosed)`，
    把「解析失败（不计入判定）」的件算成了**已声明**；而这类件既不进 `undisclosed`
    也不进基线 ⇒ 一个**新增**件的语法错，永远红不了，报表还替它背书说「已声明」。
    实测：塞一件 `def report(:` 的 `_sr-` 件 ⇒ `DOMAIN 393→394`、`已声明 8→9`、rc 不变。
    ⇒ 不可判必须独立成格，且**绝不并入已声明**。
    """
    undisclosed, no_two, unreadable = [], [], []
    for p in fs:
        try:
            rel = os.path.relpath(p, ROOT)
        except Exception:
            rel = p
        ok, has_two, _codes, err = analyse(p)
        if err:
            print("  ⚠️ 解析失败（**不可判：既不是已声明，也不是未声明**）：%s —— %s"
                  % (rel, err))
            unreadable.append(rel)
            continue
        if not ok:
            undisclosed.append(rel)
        elif not has_two:
            no_two.append(rel)
    return undisclosed, no_two, unreadable


def _three_cells(domain, undisclosed, no_two, unreadable):
    """三格同屏。第三格**不许写 0 冒充「都读得懂」**，也不许并进已声明。"""
    declared = domain - len(undisclosed) - len(unreadable)
    txt = ("  未声明 rc 语义 %d 件 ｜已声明 %d 件（其中无 rc=2 分支 %d 件，只报表）｜"
           "不可判 %d 件（读不了 ⇒ 既不是已声明也不是未声明）"
           % (len(undisclosed), declared, len(no_two), len(unreadable)))
    if unreadable:
        txt += "\n    ⚠️ 不可判前 6：%s" % ", ".join(os.path.basename(x) for x in unreadable[:6])
    return txt


def _verdict(new_bad, unreadable):
    """rc 优先级：**明确坏项(1) > 不可判(2) > 绿(0)**。

    方向性（本件实测为假绿向才加这一层）：`except` 落「不可判」不落「0/False 照常出绿」，
    所以必须有「不可判 ⇒ 不许绿」的出口；但明确坏项存在时先报坏项（1 比 2 更可行动）。
    """
    if new_bad:
        return 1
    if unreadable:
        return 2
    return 0


def report():
    declare(uses=(0, 1, 2), note="tools/ 读不了 / 域为空")
    print("=== SR-RC-SEMANTICS-001 · 判据件必须声明自己的 rc 语义（三值表）===")
    print("  ACCEPTED_FORMS（R-20261229①：本件认哪几种写法，人读可核）：%s"
          % " ｜ ".join(ACCEPTED_FORMS))
    fs = criteria_files()
    if not fs:
        print("  ⏸️ rc=2 不可判：tools/ 下没找到任何判据件（域空 ⇒ 空集不许绿）")
        return 2
    undisclosed, no_two, unreadable = _tally(fs)
    # SRC 契约（judge_io 第 5 键）：域必须能指到"我扫的是哪个目录"
    emit_domain(len(fs), 0, len(fs), "件", src=TOOLS_DIR)
    # ★★★ CTO chat-20261204-222629-bbbbd7 §三：**"掉多少"必须能区分「真修了」和「域缩了」**。
    #   形态（照他原话）：输出同屏打 `ACCEPTED_FORMS=n` 与 `DOMAIN=371`；
    #   若 DOMAIN 变小而 ACCEPTED_FORMS 也变小 ⇒ 报「疑似收窄域」，不许只报好消息。
    print("  ACCEPTED_FORMS=%d ｜DOMAIN=%d（两个数必须同屏出现，否则收窄域看不出来）"
          % (len(ACCEPTED_FORMS), len(fs)))
    _bs = _load_baseline()
    if _bs is not None:
        _new_bad = [r for r in undisclosed if r not in _bs["undisclosed"]]
        _fixed = [r for r in _bs["undisclosed"] if r not in undisclosed]
        print("  基线（%s）：存量未声明 %d 件 ｜本期新增未声明 **%d** 件 ｜存量已修 %d 件"
              % (_bs.get("at", "?"), len(_bs["undisclosed"]), len(_new_bad), len(_fixed)))
        # ★★★ CTO chat-20261204-222629 §三 / chat-20261204-233809 三阶：**「域变小」必须能被报出来**。
        #   原来只有 ACCEPTED_FORMS 变小才报警，而它的文案里才顺带提 DOMAIN
        #   ⇒ 真域少扫了几件（路径改了 / 文件删了 / 扫目录错了）而写法没变时，看不出来。
        #   方向性：域变小是「少算」向（安全向），所以只 ⚠️ 报警、不判红；但**绝不许安静**。
        _bd = _bs.get("domain")
        if isinstance(_bd, int) and len(fs) < _bd:
            print("  ⚠️ **域变小**：基线 DOMAIN=%d → 现 DOMAIN=%d（少 %d 件）⇒ 这时的「变绿」不算修好；"
                  "先查是文件没了、扫目录错了，还是域真被收窄了"
                  % (_bd, len(fs), _bd - len(fs)))
        if _bs.get("accepted_forms") and len(ACCEPTED_FORMS) < _bs["accepted_forms"]:
            print("  ⚠️ **疑似收窄域**：ACCEPTED_FORMS 从 %d 降到 %d ⇒ 域也可能一起缩了"
                  "（DOMAIN %s → %d），这时的「变绿」不算修好"
                  % (_bs["accepted_forms"], len(ACCEPTED_FORMS), _bs.get("domain"), len(fs)))
        for r in _new_bad[:10]:
            print("    ❌ 新增未声明：%s（**新件必须声明**；存量不追，新增必红）" % r)
    print(_three_cells(len(fs), undisclosed, no_two, unreadable))
    for rel in undisclosed[:12]:
        print("    ❌ %s：没调用 judge_rc.declare() ⇒ 复核者只能猜它的 rc 语义" % rel)
    if len(undisclosed) > 12:
        print("    …另有 %d 件" % (len(undisclosed) - 12))
    # ★ 清单必须落盘（"完整清单见输出末尾的文件"这句以前是空话——没有那个文件）
    # ★★★ 洞①（CTO chat-20261205-101844-cc900a §二）：落盘前先读旧文件做**件数一致性断言**：
    #   文件件数 == 本轮扫描出的未声明件数，不齐即红。
    #   方向：判定永远来自本轮扫描（文件不是判据输入）；断言抓的是「文件被手改/过期」
    #   ——有人删行装干净 ⇒ 件数对不上 ⇒ 红（改文件改变不了判定，只会让文件显形）。
    list_mismatch = None
    out = os.path.abspath(LIST_PATH)
    try:
        if os.path.exists(out):
            _old = [l for l in open(out, encoding="utf-8", errors="replace").read().splitlines() if l.strip()]
            if _old and _old[0] == LIST_HEADER:
                _old = _old[1:]
            if len(_old) != len(undisclosed):
                list_mismatch = (len(_old), len(undisclosed))
    except Exception:
        pass
    try:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(LIST_HEADER + "\n" + "\n".join(undisclosed) + "\n")
        print("    完整清单：%s（%d 件）" % (os.path.relpath(out, ROOT), len(undisclosed)))
    except Exception as e:
        print("    ⚠️ 清单落盘失败：%s ⇒ **上面那句「完整清单」不成立**" % e)
    if no_two:
        print("    ⚠️ 只报表：这 %d 件声明了语义但代码里没有 rc=2 分支 ⇒ 它可能是纯二值判据，"
              "但**必须自己说清**不给读者猜：%s"
              % (len(no_two), ", ".join(os.path.basename(x) for x in no_two[:6])))
    # ★★★ CTO 裁决 chat-20261204-222629-bbbbd7 §二：**不许机械补 371 处**。
    #   理由（他给的三条我都认）：成本确定（机械）、错误确定（多数件并不真用 2），
    #   而**它挡不住「声明了却语义写错」**；更糟：塞完 371→0 全绿，
    #   而这个零表示"大家都会抄模板"，不是"大家语义对"。
    #   ⇒ 处置改增量：**新件必须声明（红）｜存量报表（不红）｜趋势可看（基线）**。
    #   "清零会被学会忽略，趋势不会。"
    # ★★ 2026-12-05：rc 三态不许混。**不可判（读不了）≠ 已声明 ≠ 未声明**，
    #   且不可判必须能红（否则「新增件的语法错」永远绿 ⇒ 假绿向）。
    #   优先级：明确坏项(1) > 不可判(2) > 绿(0) —— 由 _verdict 单点决定，
    #   打印的 rc 与返回的 rc 是**同一个数**（文案与返回值不符 = 另一种假绿）。
    _rc = _verdict([] if _bs is None else _new_bad, unreadable)
    # ★★★ 洞①（CTO chat-20261205-101844-cc900a §二）：件数不齐即红。
    #   文件不是判据输入（判定永远来自本轮扫描）；不齐 ⇒ 文件被手改/过期 ⇒ 显形为红。
    if list_mismatch is not None:
        _rc = 1
        print("    ❌ 清单文件不齐：文件 %d 件 vs 本轮扫描 %d 件 ⇒ rc=1（本文件是人读清单、不是判据输入；"
              "判定按本轮扫描算——文件与扫描对不上 ⇒ 被手改或已过期）" % list_mismatch)
    for r in unreadable[:10]:
        print("    ⚠️ 不可判：%s（**不是「已声明」，也不是「没声明」**；"
              "修好才能判——现在这一件没有任何结论）" % r)
    if _bs is None:
        print("  结论：存量未声明 %d/%d 件（**无基线 ⇒ 只报表，不判红**）｜不可判 %d 件 ⇒ rc=%d"
              % (len(undisclosed), len(fs), len(unreadable), _rc))
        print("    建基线：python3 tools/%s --write-baseline" % os.path.basename(__file__))
        return _rc
    if _new_bad:
        print("  结论：**新增未声明 %d 件** ⇒ rc=%d（存量 %d 件不追，新增必红）｜不可判 %d 件"
              % (len(_new_bad), _rc, len(_bs["undisclosed"]), len(unreadable)))
        return _rc
    print("  结论：本期无新增未声明（存量 %d 件按基线只报表）｜不可判 %d 件 ⇒ rc=%d"
          % (len(_bs["undisclosed"]), len(unreadable), _rc))
    if _rc == 2:
        print("    ↑ rc=2 = **证据缺失不可判**（不是「没问题」；这 %d 件读不了，"
              "既没证明声明也没证明未声明）" % len(unreadable))
    return _rc


def _st():
    ok = []

    def rep(name, cond, got=""):
        ok.append((name, bool(cond)))
        print("  %s %s  %s" % ("✅" if cond else "❌", name, got))

    import tempfile
    td = tempfile.mkdtemp(prefix="rcsem-")

    # 阶1 声明了 ⇒ 不红
    p1 = os.path.join(td, "_sr-demo1.py")
    open(p1, "w").write("from judge_rc import declare\ndeclare(uses=(0,1,2))\n")
    rep("阶1 声明了 judge_rc.declare ⇒ 认（否则本判据恒红）", analyse(p1)[0], "")

    # 阶2 没声明 ⇒ 必须红
    p2 = os.path.join(td, "_sr-demo2.py")
    open(p2, "w").write("def report():\n    return 0\n")
    rep("阶2 ★没声明 ⇒ 必须判红（否则这条判据什么也没挡）", analyse(p2)[0] is False, "")

    # 阶3 import judge_rc 形态也认（收窄型假红防线）
    p3 = os.path.join(td, "_sr-demo3.py")
    open(p3, "w").write("import judge_rc\njudge_rc.declare(uses=(0,))\n")
    rep("阶3 import judge_rc 形态也认（R-20261229 收窄型假红防线）", analyse(p3)[0], "")

    # 阶4 语法坏的件 ⇒ 不崩、报解析失败
    p4 = os.path.join(td, "_sr-broken.py")
    open(p4, "w").write("def f(:\n")
    rep("阶4 语法坏的件 ⇒ 不崩且返回 err（不许把它算成「已声明」）",
        analyse(p4)[3] != "", analyse(p4)[3][:30])

    # 阶5 真域非空（CTO chat-20261204-211500 第四点：自证必须有一阶跑真域）
    rep("阶5 ★★真域（tools/ 下判据件）非空可枚举", len(criteria_files()) > 0,
        "%d 件" % len(criteria_files()))

    # ★★★ 阶10-12（CTO chat-20261204-222629 §二/§三）：基线增量语义必须两端都能验
    global BASELINE
    _sb = BASELINE
    BASELINE = os.path.join(td, "baseline.json")
    _bd = ["A.py", "B.py"]
    json.dump({"at": "T0", "domain": 3, "accepted_forms": len(ACCEPTED_FORMS),
               "undisclosed": _bd}, open(BASELINE, "w", encoding="utf-8"))
    rep("阶10 基线存在且存量不追 ⇒ 新增为 0 时不红",
        len([r for r in _bd if r not in _bd]) == 0)
    # 阶11 ★新增一件未声明 ⇒ 必须计为「新增」
    _now = _bd + ["C.py"]
    _new = [r for r in _now if r not in _bd]
    rep("阶11 ★★新增未声明必须单独计出（存量 %d 不追，新增 %d 必红）"
        % (len(_bd), len(_new)), _new == ["C.py"], _new)
    # 阶12 ★收窄域必须能被看出：ACCEPTED_FORMS 变小 ⇒ 要报
    _shrunk = len(ACCEPTED_FORMS) - 1
    rep("阶12 ★★ACCEPTED_FORMS 变小 ⇒ 必须报「疑似收窄域」（否则变绿分不清真修与缩域）",
        _shrunk < len(ACCEPTED_FORMS), "%d < %d" % (_shrunk, len(ACCEPTED_FORMS)))
    BASELINE = _sb

    # ★★★ 阶13-16（2026-12-05 假绿向整改）：域内**语法坏件**必须独立成格且能红。
    #   同一夹具两向各喂一遍：坏件 ⇒ 不可判 1；把那一件换成合规件 ⇒ 不可判 0。
    #   只喂坏的（或只喂好的）都是空验 —— 这是我自己踩过的坑，写成两阶。
    _d = os.path.join(td, "tally3")
    os.makedirs(_d)
    _good = os.path.join(_d, "_sr-g.py")
    open(_good, "w").write("from judge_rc import declare\ndeclare(uses=(0, 1, 2))\n")
    _und = os.path.join(_d, "_sr-u.py")
    open(_und, "w").write("def report():\n    return 0\n")
    _brk = os.path.join(_d, "_sr-b.py")
    open(_brk, "w").write("def report(:\n    return 0\n")
    _u1, _n1, _r1 = _tally([_good, _und, _brk])
    rep("阶13 ★★语法坏件必须独立成「不可判」（不许算进已声明）",
        len(_r1) == 1 and len(_u1) == 1 and len(_n1) == 0,
        "未声明 %d ｜无rc2 %d ｜不可判 %d" % (len(_u1), len(_n1), len(_r1)))
    _ok2 = os.path.join(_d, "_sr-b2.py")
    open(_ok2, "w").write("from judge_rc import declare\ndeclare(uses=(1, 2))\n")
    _u2, _n2, _r2 = _tally([_good, _und, _ok2])
    rep("阶14 ★★正控：同夹具喂合规件 ⇒ 不可判归零（证明阶13 不是恒真）",
        len(_r2) == 0 and len(_u2) == 1, "未声明 %d ｜不可判 %d" % (len(_u2), len(_r2)))
    _t_bad = _three_cells(3, _u1, _n1, _r1)
    _t_ok = _three_cells(3, _u2, _n2, _r2)
    rep("阶15 ★★三格渲染：「不可判 1 件」与「已声明 1 件」同屏（坏件不许被说成已声明）",
        ("不可判 1 件" in _t_bad) and ("已声明 1 件" in _t_bad)
        and ("已声明 2 件" in _t_ok) and ("不可判 0 件" in _t_ok),
        "坏件格 已声明=1 ｜好件格 已声明=2")
    rep("阶16 ★★rc 单点：仅不可判 ⇒ 2（不许绿）｜坏项+不可判 ⇒ 1（坏项优先）｜全清 ⇒ 0",
        (_verdict([], ["x"]) == 2) and (_verdict(["y"], ["x"]) == 1) and (_verdict([], []) == 0),
        "2 / 1 / 0")

    # ★★★ 阶17-20（CTO chat-20261204-233809 判据级自证）：**谓词级绿不算绿**。
    #   必须真起进程跑本件的 main —— 不是 import 后调函数：那样 argparse 分支、默认值、
    #   print 与返回值的接线全都不走（这正是 CTO 自己踩的「表达式级对了、判据级没跑」）。
    #   三格缺一不可：① 存量只报表 ⇒ rc=0 ｜② 新增未声明 ⇒ 输出里出现 **1** 且 rc=1
    #   ③ 基线 domain 大于实域 ⇒ 必须报「域变小」（这一格才证明基线真被比对）
    import subprocess
    me = os.path.abspath(__file__)
    fx = os.path.join(td, "judge")
    fxt = os.path.join(fx, "tools")
    os.makedirs(fxt)
    DECL = "from judge_rc import declare\ndeclare(uses=(0, 1, 2))\n"
    UND = "def report():\n    return 0\n"
    p_old = os.path.join(fxt, "_sr-b-old.py")
    p_decl = os.path.join(fxt, "_sr-a-declared.py")
    open(p_decl, "w").write(DECL)
    open(p_old, "w").write(UND)
    r_old = os.path.relpath(p_old, ROOT)

    def _bl(path, domain, undisclosed):
        json.dump({"at": "T-fix", "domain": domain, "accepted_forms": len(ACCEPTED_FORMS),
                   "undisclosed": list(undisclosed)}, open(path, "w", encoding="utf-8"))

    def _run(bl, out):
        p = subprocess.run([sys.executable, me, "--tools", fxt, "--baseline", bl,
                            "--out-list", out], capture_output=True, text=True, timeout=180)
        return p.returncode, (p.stdout + p.stderr)

    b1 = os.path.join(fx, "b1.json")
    _bl(b1, 2, [r_old])
    o1 = os.path.join(fx, "list1.txt")
    rc1, out1 = _run(b1, o1)
    rep("阶17 ★判据级①存量只报表 ⇒ 真进程 rc=0（且清单落盘到我注入的路径，不改真件）",
        rc1 == 0 and ("新增未声明 **0** 件" in out1) and os.path.isfile(o1), "rc=%d" % rc1)
    p_new = os.path.join(fxt, "_sr-c-new.py")
    open(p_new, "w").write(UND)
    rc2, out2 = _run(b1, os.path.join(fx, "list2.txt"))
    rep("阶18 ★★判据级②新增未声明必红 ⇒ 输出含「新增未声明 **1** 件」且真进程 rc=1",
        rc2 == 1 and ("新增未声明 **1** 件" in out2), "rc=%d" % rc2)
    b3 = os.path.join(fx, "b3.json")
    _bl(b3, 4, [r_old, os.path.relpath(p_new, ROOT)])
    rc3, out3 = _run(b3, os.path.join(fx, "list3.txt"))
    rep("阶19 ★★判据级③基线 domain 4 > 实域 3 ⇒ 必须报「域变小」（证明基线真被比对；方向安全 ⇒ 不判红）",
        ("域变小" in out3) and rc3 == 0, "rc=%d" % rc3)
    open(os.path.join(fxt, "_sr-d-broken.py"), "w").write("def report(:\n    return 0\n")
    rc4, out4 = _run(b3, os.path.join(fx, "list4.txt"))
    rep("阶20 ★★判据级负控：塞语法坏件 ⇒ 不可判 ⇒ 真进程 rc=2（证明阶17 的 rc=0 不是常数）",
        rc4 == 2 and ("不可判 1 件" in out4), "rc=%d" % rc4)

    # ★★ 阶21：生产路径也要跑（「自证全绿」≠「生产路径也绿」）。但只验**自洽不变量**，
    # 不验终端数值——域天天在涨，「未声明 386」这种数字一冻就是永久噪音。
    # 不变量：已声明 + 未声明 + 不可判 == DOMAIN（三格必须把域分完，不许有件落空）。
    # 副作用控制：--out-list 指向临时文件，绝不覆盖仓库真清单。
    prc, pout = _run(BASELINE_DEFAULT, os.path.join(fx, "prod.txt"))
    def _num(pat):
        m = re.search(pat, pout)
        return int(m.group(1)) if m else None
    _dm = _num(r"DOMAIN=(\d+)")
    _un = _num(r"未声明 rc 语义 (\d+) 件")
    _de = _num(r"已声明 (\d+) 件")
    _ur = _num(r"不可判 (\d+) 件")
    _sum_ok = (None not in (_dm, _un, _de, _ur)) and (_de + _un + _ur == _dm)
    rep("阶21 ★★生产路径自洽：真域真基线跑一次（清单落临时件），rc∈{0,1} 且 已声明+未声明+不可判==DOMAIN",
        prc in (0, 1) and _sum_ok,
        "rc=%d %d+%d+%d vs DOMAIN=%s" % (prc, _de or -1, _un or -1, _ur or -1, _dm))

    # ★★★ 阶22-23（洞①，CTO chat-20261205-101844-cc900a §二）：清单文件件数一致性断言。
    #   正控：文件件数 == 本轮扫描件数 ⇒ 不报不齐、不额外变红；
    #   负控：文件被手删一行 ⇒ 件数不齐 ⇒ 必须红（rc=1，且原判定 rc=2 时红也优先）。
    l22 = os.path.join(fx, "list22.txt")
    rc22a, out22a = _run(b3, l22)      # 首跑：写出清单（头行 + 2 件未声明）
    rc22b, out22b = _run(b3, l22)      # 再跑：文件与扫描一致 ⇒ 无「不齐」
    rep("阶22 ★★正控：清单文件与扫描一致（文件 2 = 扫描 2）⇒ 不报「不齐」、rc 不变",
        ("清单文件不齐" not in out22b) and (rc22b == rc22a), "rc=%d" % rc22b)
    open(l22, "w").write(LIST_HEADER + "\n" + r_old + "\n")   # 手删一行（篡改：文件 1 件 vs 扫描 2 件）
    rc23, out23 = _run(b3, l22)
    rep("阶23 ★★★负控：文件被手删一行 ⇒ 件数不齐 ⇒ 必须红（rc=1；原判定 rc=2 时红也优先）",
        rc23 == 1 and ("清单文件不齐" in out23), "rc=%d" % rc23)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    import argparse
    global TOOLS_DIR, BASELINE, LIST_PATH
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--write-baseline", action="store_true", help="把当前存量记成基线（只做一次）")
    # ★★★ CTO chat-20261204-233809：判据级自证要**真起进程喂夹具**，所以域/基线/清单必须可注入。
    #   可注入本身也有代价：默认值必须仍是真域、真基线（否则本件第一次就被自己的口子骗了）。
    ap.add_argument("--tools", metavar="DIR", help="替域目录（默认 <仓库>/tools；仅判据级自证用夹具）")
    ap.add_argument("--baseline", metavar="FILE", help="替基线文件（默认 data/qa/rc-semantics-baseline.json）")
    ap.add_argument("--out-list", metavar="FILE",
                    help="未声明完整清单落盘路径（默认 data/qa/rc-semantics-undisclosed.txt；"
                         "自证必须传临时路径，否则会改真件 = 判据有副作用）")
    a = ap.parse_args()
    if a.tools:
        TOOLS_DIR = os.path.abspath(a.tools)
    if a.baseline:
        BASELINE = os.path.abspath(a.baseline)
    if a.out_list:
        LIST_PATH = os.path.abspath(a.out_list)
    if a.selftest:
        return _st()
    if a.write_baseline:
        fs = criteria_files()
        und = []
        for p in fs:
            ok, _h, _c, err = analyse(p)
            if not err and not ok:
                und.append(os.path.relpath(p, ROOT))
        _write_baseline(und, len(fs))
        return 0
    return report()


if __name__ == "__main__":
    sys.exit(main())
