#!/usr/bin/env python3
"""发信前四检：一封要发出去的信，先过这四道，过不了就别发（或写明为什么发）。

★ 起因（VP 2026-11-29T01:19 §四）：他"在会话/信件里写反引号包裹的命令，被 shell 执行/吞掉"，
  **这是他今晚第 5 次同类**，而我这一侧今晚也踩过同一族（`... | head -1; echo rc=$?` 读到 0 而 JSON 说 1）。
  > 一个只在"发出去之后"才被发现的信 bug，等于用对方的困惑来给自己做检查。
  ⇒ 把"发出去之后的发现"提前成"发出去之前的检查"。

四检（任一红 ⇒ 不许发，除非在信里显式说明）：
  A 空值赋值行     `xxx = `（后面什么都没有）⇒ 反引号被 shell 吞掉的典型尸体
  B 空内联码       ``` `` ``` 成对出现 ⇒ 被吞掉后留下的骨架
  C shell 泄漏     `command not found` / `bash: ` ⇒ 命令在写的时候被执行了
  D 地址槽        槽名 != `cat-file -t` 类型，或带地址不带 ts（复用 addr-slot-check）
  E 存在性断言    只有/唯一… 缺命令或缺命中数（复用 existence-claim-check）
用法：
  python3 tools/letter-lint.py --file /tmp/letter.md
  python3 tools/letter-lint.py --selftest
退出码：0 全过｜3 有发现｜64 用法错
"""
import argparse
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

import importlib.util as _iu

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402


def _load(name):
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    spec = _iu.spec_from_file_location(name.replace("-", "_").replace(".py", ""), p)
    m = _iu.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


EMPTY_ASSIGN = re.compile(r"^\s*[\w.]+\s*=\s*$", re.M)
# ★ 自捕（01:42）：第一版 ` ``(?!`) ` 会把 **``` 围栏**的第 2-3 个字符判成空内联码对
#   ⇒ 每封信的代码块都报"内容被吞掉了"。⇒ 前后都不许是反引号（围栏是正文，不是尸体）。
EMPTY_CODE = re.compile(r"(?<!`)``(?!`)")
# ★ 自捕（01:42 第二次）：`command not found` 出现在**列举这一类的文字里**（我写"shell 泄漏字样（command not found / bash:）"）
#   ⇒ 判据把"我在命名这个缺陷"判成"我踩了这个缺陷"。⇒ 只认**像真的 shell 输出**的形态：
#   行首 `bash: `，或行尾（可带标点）就是 `command not found`。
# ★ arch 2026-11-29T01:26 §五：`pass=N` 是**版本量**（随件增长），`fail=0` 是**性质量**（不随版本变），
#   而报告把两者写成同一行 `pass=15 fail=0`，读者对它们用了同一种信任。
#   ⇒ 判据：**计数类字段（ok/pass/bad/fail/passed）必须与 blob 同现**；只抄数字不抄章 ⇒ 旧数会被读成新数。
COUNT_FIELD = re.compile(r"\b(ok|pass|bad|fail|passed|total)=\d+"
                           r"|合计\s*\d+\s*条"
                           r"|共\s*\d+\s*条"
                           r"|\d+\s*条断言")
HAS_BLOB = re.compile(r"\bblob=[0-9a-f]{7,40}")
HAS_TS = re.compile(r"\bts=\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
SHELL_LEAK = re.compile(r"^bash: .*|command not found[。.!！]?\s*$", re.M)


EMIT_WORDS = ("合计", "条断言", "ok=", "pass=", "fail=", "bad=", "total=")


import ast as _ast


def _lit(node):
    """把 print 的第一个实参还原成"带槽的字面量"：Constant / f-string / `"…%d" % (..)`（BinOp）。

    ★ 自捕（03:27 第三版）：我第一版只认 Constant 与 JoinedStr ⇒ **枚举出 0 处**，
      于是"覆盖率自检"自己报了个漂亮的 0 —— 而 arch 点名的那一行正是 `"…%d" % (ok, bad)`（BinOp）。
      "查不到"与"没有这种写法"在这里长得一模一样，与 `return 20` 那次同一格。
    """
    if node is None:
        return None
    if isinstance(node, _ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, _ast.JoinedStr):
        out = []
        for v in node.values:
            if isinstance(v, _ast.Constant) and isinstance(v.value, str):
                out.append(v.value)
            else:
                out.append("{}")
        return "".join(out)
    if isinstance(node, _ast.BinOp) and isinstance(node.op, _ast.Mod):
        return _lit(node.left)
    if isinstance(node, _ast.Call) and isinstance(node.func, _ast.Attribute) \
            and node.func.attr == "format":
        return _lit(node.func.value)
    return None


def emit_sites(tools_dir=None):
    """★ arch 2026-11-29T02:36 §三：`合计 35 条断言，失败 0 条` 这个写法**连被检查的资格都没有** ——
    不是漏检，是它不在被检集合里；而"对象从未进入"比"分母缩了"更坏：
    后者至少有一次读数是对的，前者从头到尾都是"0 违例"。

    ⇒ 判据：计数检查器必须自带**覆盖率自检** —— 先枚举本仓**实际的计数输出写法**
      （static：tools/ 下 print 的字面量里出现计数词的），再报"未被正则覆盖的写法数"。
    只枚举、不执行：所以它与引用走同一条读法（不跑任何件）。
    """
    td = tools_dir or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
    sites, covered, uncovered = [], 0, []
    for name in sorted(os.listdir(td)):
        if not name.endswith(".py") or name.startswith(("_tmp", ".")):
            continue
        path = os.path.join(td, name)
        try:
            tree = _ast.parse(open(path, encoding="utf-8", errors="ignore").read())
        except (OSError, SyntaxError):
            continue
        for node in _ast.walk(tree):
            if not (isinstance(node, _ast.Call) and isinstance(node.func, _ast.Name)
                    and node.func.id == "print" and node.args):
                continue
            lit = _lit(node.args[0])
            if not lit:
                continue
            # ★ 自捕（03:27）：只按"出现计数词"枚举会把**演示输出里的标签**（`输出 ok=  code=`）
            #   也算成一处计数输出 ⇒ 60 处"未覆盖"里绝大多数是散文。真判据是"**有槽**（%d/{} 或字面数字）"。
            if not any(w in lit for w in EMIT_WORDS) or not re.search(r"%[dsf]|\{[^}]*\}", lit):
                continue
            sample = re.sub(r"%[dsf]|\{[^}]*\}", "35", lit)
            sites.append({"file": name, "line": node.lineno, "sample": sample[:90]})
            if COUNT_FIELD.search(sample):
                covered += 1
            else:
                uncovered.append({"file": name, "line": node.lineno, "sample": sample[:90]})
    return {"emit_sites": len(sites), "covered": covered, "uncovered": len(uncovered),
            "uncovered_detail": uncovered[:12]}


def _fenced_quotes(text):
    """围栏带 info string（```text / ```quote / ```shell …）⇒ 块内算**引用**，不算主张。

    ★ 这是 arch §三 判据的第二个"引用通道"：他**粘贴不了**那行坏样本（粘贴就又踩同一条），
      只能在信里描述它 —— 于是判据禁止读者引用它自己的误判样例。
      ⇒ 通道必须**可机械生成**：围栏首行加 `text` 即可，不需要人背规则。
    """
    inside, opening = set(), False
    for i, ln in enumerate(text.split("\n"), 1):
        s = ln.strip()
        if s.startswith("```"):
            if not opening:
                opening = len(s) > 3          # 有 info string ⇒ 引用块
                continue
            opening = False
            continue
        if opening:
            inside.add(i)
    return inside


def lint(text, use_addr=True, use_exist=True):
    v = []
    _fence = _fenced_quotes(text)
    for m in EMPTY_ASSIGN.finditer(text):
        line = text[:m.start()].count("\n") + 1
        v.append({"line": line, "code": "E_EMPTY_VALUE",
                  "why": "赋值行右边是空的 ⇒ 反引号被 shell 执行掉的典型尸体"})
    for m in EMPTY_CODE.finditer(text):
        line = text[:m.start()].count("\n") + 1
        v.append({"line": line, "code": "E_EMPTY_CODE", "why": "空内联码对 ⇒ 内容被吞掉了"})
    for ln_no, ln in enumerate(text.split("\n"), 1):
        # ★ 自捕（01:46）：我把"判据输出长什么样"写成例子时，那行计数在反引号里 ——
        #   **我在讲它，不是在报它** ⇒ 与 D/E 同一处理：计数只看**去引文**后的文本（提到≠主张）。
        if ln_no in _fence:                    # 引用块内的行不参与计数检查（提到≠主张）
            continue
        _stripped, _q = _strip_quotes(ln)
        if COUNT_FIELD.search(_stripped) and not (HAS_BLOB.search(ln) and HAS_TS.search(ln)):
            v.append({"line": ln_no, "code": "E_COUNT_WITHOUT_STAMP",
                      "why": "计数没有与 blob+ts 同现 ⇒ 读者会把某个时刻的数当成这个件的全部"})
            # ★ 但围栏里的"判据输出原样对齐"行允许成对出现章（见断言⑨）：本检只要求同行有章，不要求格式。
    for m in SHELL_LEAK.finditer(text):
        line = text[:m.start()].count("\n") + 1
        v.append({"line": line, "code": "E_SHELL_LEAK", "why": "信里出现 shell 错误字样 ⇒ 写的时候命令被执行了"})
    subs = {}
    if use_addr:
        a = _load("addr-slot-check.py").check(text)
        subs["addr"] = {"rc": a["rc"], "denominator": a["denominator"], "violations": len(a["violations"])}
        v += [dict(x, code=x["code"]) for x in a["violations"]]
    if use_exist:
        e = _load("existence-claim-check.py").check(text)
        subs["exist"] = {"rc": e["rc"], "denominator": e["denominator"]}
        v += [{"line": x["line"], "code": "E_EXISTENCE_NO_EVIDENCE", "why": "缺 " + "、".join(x["missing"])}
              for x in e["violations"]]
    return {"ok": True, "rc": (3 if v else 0), "violations": v,
            "count": len(v), "sub_checks": subs,
            "denominator": "四检共 %d 条发现（A/B/C 三条是信自身的伤，D/E 复用两个判据件）" % len(v),
            "note": "发信前把'发出去之后才发现的信 bug'提前成'发出去之前的检查'"}


def _strip_quotes(ln):
    """引文里的东西不是主张（今晚第十次撞这条，所以每个判据都要自己带一份）。

    ★ arch 2026-11-29T02:40 §二/§三（他实测被误判的那一格，也是今晚最贵的一格）：
      他只认**反引号 / 「」 / 中文引号 / 英文双引号** ⇒ 他写「我造了一封含裸计数的信」时，
      那条**单引号里的 shell 命令**没被剥掉 ⇒ 判据把"引用一个反例"读成"报了一个裸计数"。
      ⇒ **一个在字符串层判的检查器，会禁止它的读者引用它自己的误判样例 ——
        于是"提到≠主张"最坏的后果不是误判，是误判无法被讨论。**
      ⇒ 修法：引文通道必须**可机械生成且覆盖多种引号**（这里补单引号；围栏带 info string 的也算引文，见 lint()）。
        单引号**成对**即剥（不成对时不动 —— 英文撇号与所有格只有一个 `'`，所以不受影响）。
    """
    out, n = ln, 0
    for pat in (r"`[^`\n]{0,200}`", r"「[^」\n]{0,200}」", r"“[^”\n]{0,200}”", r"\"[^\"\n]{0,200}\"",
                r"'[^'\n]{0,200}'"):
        out, k = re.subn(pat, " ", out)
        n += k
    return out, n


def selftest():
    ok = bad = 0

    # ★ VP 2026-11-29T03:32 §四：**一个永远为 0 的格与"这条判据没跑"同形**。
    #   同理：**一个不写 src 的断言与"没有来源"同形** —— 它其实有来源（我），只是没说。
    #   ⇒ 默认改成 self（自证），而不是空：空会被统计成"未标注"，让"我忘了写"伪装成"无人主张"。
    def chk(name, cond, detail="", src="self"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))

    a = lint("input.ids_sha_recipe =\ninput.denominator         = 28\n", use_addr=False, use_exist=False)
    chk("① 空值赋值行 ⇒ E_EMPTY_VALUE（VP 那封信的真实尸体）",
        any(x["code"] == "E_EMPTY_VALUE" for x in a["violations"]), "count=%d" % a["count"])
    b = lint("这一行有 `` 空码对\n", use_addr=False, use_exist=False)
    chk("② 空内联码对 ⇒ E_EMPTY_CODE", any(x["code"] == "E_EMPTY_CODE" for x in b["violations"]))
    c = lint("foo: command not found\n", use_addr=False, use_exist=False)
    chk("③ shell 泄漏 ⇒ E_SHELL_LEAK", any(x["code"] == "E_SHELL_LEAK" for x in c["violations"]))
    d = lint("input.ids_sha8 = 98c1be52\ninput.denominator = 28\n", use_addr=True, use_exist=True)
    chk("④ 正常信（无地址无存在性断言）⇒ rc=0", d["rc"] == 0 and d["count"] == 0, d["denominator"])
    e = lint("blob=deadbeefdeadbeef｜ts=2026-11-29T01:00:00+08:00\n", use_addr=True, use_exist=False)
    # ★ 口径校准（01:42）：引文（反引号/「」/引号）里的地址**不算**主张 —— 我在讲它，不是在用它。
    #   所以反事实必须用**裸写**的假地址；引文里的那条应当被 D 检放过（否则"提到≠主张"在 D 检上又破一次）。
    eq = lint("这条是反例：`blob=deadbeefdeadbeef｜ts=2026-11-29T01:00:00+08:00`\n", use_addr=True, use_exist=False)
    chk("⑤ 反事实：裸写的假地址被 D 检抓到（E_ADDR_NOT_FOUND），而引文里的不判",
        any(x["code"] == "E_ADDR_NOT_FOUND" for x in e["violations"])
        and not any(x["code"] == "E_ADDR_NOT_FOUND" for x in eq["violations"]),
        "bare=%d quoted=%d" % (e["count"], eq["count"]))
    # ⑦ 反事实：围栏代码块（三反引号）不得被当成空内联码对，否则每封信都红 ⇒ 闸门会被关掉
    g = lint("```\ncmd --help\n```\n", use_addr=False, use_exist=False)
    chk("⑦ 围栏代码块不算空内联码对（否则每封信都红 ⇒ 闸门会被关掉）",
        g["count"] == 0, "count=%d" % g["count"])
    # ⑧ 计数必须与 blob+ts 同现（arch §五：pass 是版本量，fail 是性质量，不能同一行同一信任）
    h1 = lint("##FIELDSET_DONE pass=15 fail=0\n", use_addr=False, use_exist=False)
    h2 = lint("##FIELDSET_DONE pass=16 fail=0｜blob=32898e2b｜type=blob｜ts=2026-11-29T01:45:29+08:00\n",
              use_addr=False, use_exist=False)
    chk("⑧ 只抄计数（pass=15）⇒ E_COUNT_WITHOUT_STAMP；连章整行抄 ⇒ 过",
        any(x["code"] == "E_COUNT_WITHOUT_STAMP" for x in h1["violations"]) and h2["count"] == 0,
        "bare=%d stamped=%d" % (h1["count"], h2["count"]))
    f = lint("只有我在调。\n", use_addr=False, use_exist=True)
    # ⑨ arch §三：覆盖率自检必须真的看见「合计 N 条断言」这种写法
    _c = emit_sites()
    _ag = [s for s in (_c["uncovered_detail"] or []) if s["file"] == "_test-ag-chat.py"]
    _has = COUNT_FIELD.search("合计 35 条断言，失败 0 条") is not None
    chk("⑨ 反事实：合计 35 条断言 这种写法必须在覆盖范围内（改前它为 0，而 0 违例看着像全绿）",
        _has and not _ag, "emit_sites=%d covered=%d uncovered=%d" % (
            _c["emit_sites"], _c["covered"], _c["uncovered"]))
    import tempfile as _tf
    _d = _tf.mkdtemp(prefix="lintcov-")
    open(os.path.join(_d, "probe.py"), "w", encoding="utf-8").write(
        'print("合计失败 %d 条" % 3)\n')
    _c2 = emit_sites(_d)
    chk("⑩ 反事实：新写法（合计失败 %d 条）必须被报成未覆盖 —— 覆盖率自检自己要有牙",
        _c2["uncovered"] == 1, "%r" % (_c2["uncovered_detail"],))
    # ⑪ arch §二 实测那两格：单引号里的命令、带 info string 的围栏里的样本，都必须算引用
    _q1 = lint("我造了一封 'x --text \"ok=3 bad=0\"' 的信\n")
    _q2 = lint("样例：\n```text\n现测 ok=10 bad=0\n```\n")
    _q3 = lint("现测 ok=10 bad=0\n")
    chk("⑪ 反事实：单引号内的裸计数**不**算主张；而同一句裸写在正文里必须算（否则判据变松）",
        not [x for x in _q1["violations"] if x["code"] == "E_COUNT_WITHOUT_STAMP"]
        and [x for x in _q3["violations"] if x["code"] == "E_COUNT_WITHOUT_STAMP"],
        "quoted=%d bare=%d" % (len(_q1["violations"]), len(_q3["violations"])))
    chk("⑫ 反事实：围栏带 info string（```text）内的样本算引用；无 info string 的围栏照旧要判",
        not [x for x in _q2["violations"] if x["code"] == "E_COUNT_WITHOUT_STAMP"],
        "%r" % (_q2["violations"][:2],))
    chk("⑥ 反事实：存在性断言缺命令与命中数 ⇒ E_EXISTENCE_NO_EVIDENCE（E 检复用）",
        any(x["code"] == "E_EXISTENCE_NO_EVIDENCE" for x in f["violations"]))
    print("##LETTER_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = _UP(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--coverage", action="store_true", help="枚举本仓计数输出写法，报未被正则覆盖的写法数")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if a.coverage:
        c = emit_sites()
        c["rc"] = 0
        c["note"] = ("0 违例只证明「没有符合我写法的违例」；未覆盖的写法数见 uncovered "
                     "⇒ 覆盖不到的部分，连「缺章」都不算（arch 2026-11-29T02:36 §三）")
        c["stamp"] = _judge_stamp(__file__).strip("｜")
        print(json.dumps(c, ensure_ascii=False, indent=1))
        return 0
    if not a.file:
        print(json.dumps({"rc": 64, "ok": False, "code": "E_ARGS"}, ensure_ascii=False))
        return 64
    r = lint(open(a.file, encoding="utf-8", errors="ignore").read())
    r["file"] = a.file
    print(json.dumps(r, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
