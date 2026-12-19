#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""弱判据候选扫描器（TSK-DEL-0923 · 陈正齐 2026-12-05）。

**只产候选，不下判决。** 四形态是本单的可机检口径，但「正则命中」≠「弱判据」：
本单已验证过的两个反例（同源相等被同文件另一条钉在外部事实上的断言兜住 / 属被测件
显式对外承诺的闭合契约）都是「命中但不判弱」。所以本工具的输出必须逐条人工处置，
处置律见 reports/evidence/TSK-DEL-0923-测试方案.md §2。

四形态（判定行粒度，只在判定行上找，不做全文关键词匹配）：
  W1 同源相等        两个操作数来自同一个对象（X.get(a) == X.get(b)）
  W2 None 容错相等   一侧带 `or None` 默认值 / 真值守卫后再相等
  W3 存在性冒充值    「键在字典里」当作「键的值满足 X」
  W4 与上次/实参一致  拿上次跑的值、或直接拿函数实参当期望值

rc：0 = 扫描完成（命中 0 条也是 0）｜2 = 无法扫描（路径不存在/读不了）｜64 = 用法错。
本工具**只读**，不写任何业务文件（除 --out 指定的输出件）。

自证（三阶）：python3 tools/weak-criteria-scan.py --selftest
  一阶过滤：四形态各一条 fixture 必须各命中 1 条（证明不是常量 0）
  二阶空域：干净 fixture 必须命中 0 条（证明不是常量 >0）
  三阶负控：把 fixture 路径给错必须 rc=2（证明 rc=0 不是「什么都返回 0」）
"""
import argparse
import ast
import json
import os
import re
import sys
import tempfile

CALL_NAMES = {"ck", "check", "report", "judge_ok", "assert_ok"}
W4_NAMES = {"prev", "previous", "last", "before", "pinned", "old", "old_value", "old_state",
            "before_value", "last_value"}


def _strip(e):
    while isinstance(e, ast.Expr):
        e = e.value
    return e


def _base_name(node):
    """把 m / m.get / m["a"] 归一成同一个根名字，用于判同源。"""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _base_name(node.value)
    if isinstance(node, ast.Subscript):
        return _base_name(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return _base_name(node.func.value)
    return None


def _is_get(node):
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get")


def _key(node):
    if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant):
        return node.slice.value
    if _is_get(node) and node.args and isinstance(node.args[0], ast.Constant):
        return node.args[0].value
    return None


def _walrus_none_default(node):
    return (_is_get(node) and len(node.args) >= 2 and isinstance(node.args[1], ast.Constant)
            and node.args[1].value is None)


def _arith_parts(node):
    """把 a + b + c 摊平成叶子列表；只接受纯加法（含括号）。"""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _arith_parts(node.left) + _arith_parts(node.right)
    return [node]


def _is_same_source_all(nodes):
    """所有叶子都取自同一个对象、且键互不相同（缺一即 False）。"""
    if len(nodes) < 2:
        return False
    bases = {_base_name(n) for n in nodes}
    keys = [_key(n) for n in nodes]
    if len(bases) != 1 or None in bases:
        return False
    if any(k is None for k in keys):
        return False
    return len(set(keys)) == len(keys)



VAL_CLAIM = re.compile(r"(合格|正确|一致|等于|相等|有效|可用|完整|齐全|不缺|匹配|"
                       r"都对|都能|非空|已填|已写|有值|值\s*对|ok|OK|通过)")


def classify(cond, msg=""):
    """对一个断言表达式返回命中的形态集合。"""
    cond = _strip(cond)
    forms = set()
    for node in ast.walk(cond):
        if isinstance(node, ast.Compare) and len(node.ops) > 1:
            # W1 变体（链式）：X.get(a) == X.get(b) == X.get(c)
            # 每个操作数都来自同一对象的**不同**字段 ⇒ 一个都不会被外部事实钉住。
            operands = [node.left] + list(node.comparators)
            if all(isinstance(o, (ast.Eq, ast.NotEq)) for o in node.ops):
                if _is_same_source_all(operands):
                    forms.add("W1")
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            op, left, right = node.ops[0], node.left, node.comparators[0]
            if isinstance(op, (ast.Eq, ast.NotEq)):
                bl, br = _base_name(left), _base_name(right)
                kl, kr = _key(left), _key(right)
                if bl and bl == br and kl is not None and kr is not None and kl != kr:
                    forms.add("W1")
                # W1 变体（算术）：X.get(a)+X.get(b)+X.get(c) == X.get(total)
                # 两侧全部来自同一对象 ⇒ 若被测件用减法/赋值互相定义，这条**恒真**。
                for _l, _r in ((left, right), (right, left)):
                    if isinstance(_l, ast.BinOp) and isinstance(_l.op, ast.Add):
                        _parts = _arith_parts(_l)
                        if _is_same_source_all(_parts + [_r]):
                            forms.add("W1")
                if isinstance(left, ast.Constant) and left.value is None:
                    forms.add("W2")
                if isinstance(right, ast.Constant) and right.value is None:
                    forms.add("W2")
                # 两侧都可能是「缺省值」⇒ 键缺失时两侧同为 None，等式恒成立
                _lm = _walrus_none_default(left) or _is_get(left) or isinstance(left, ast.Subscript)
                _rm = _walrus_none_default(right) or _is_get(right) or isinstance(right, ast.Subscript)
                if _lm and _rm and isinstance(op_left := node.ops[0], (ast.Eq, ast.NotEq)):
                    if _walrus_none_default(left) or _walrus_none_default(right):
                        forms.add("W2")
                for side in (left, right):
                    if isinstance(side, ast.Name) and side.id in W4_NAMES:
                        forms.add("W4")
            if isinstance(op, ast.In) and isinstance(left, ast.Constant) and isinstance(left.value, str):
                if isinstance(right, (ast.Name, ast.Attribute, ast.Subscript)):
                    # 形态③只在「判据话术在宣称值/质量，而谓词只查存在」时成立
                    if msg and VAL_CLAIM.search(msg):
                        forms.add("W3")
    return forms


def _assertions(tree):
    """产出 (lineno, cond_node)：assert 与 ck/check/report/judge_ok 的判定表达式。"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Assert):
            yield node.lineno, node.test, ""
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in CALL_NAMES:
            msg = ""
            for a in node.args:
                if isinstance(a, ast.Constant) and isinstance(a.value, str):
                    msg = a.value
                    break
            for a in node.args:
                if isinstance(a, (ast.Compare, ast.BoolOp, ast.Name)):
                    yield node.lineno, a, msg
                    break


def scan_text(text, lines=None):
    """返回候选 [(form, line_no, snippet)]；判定行由 AST 定位，不做关键词匹配。"""
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        return [("PARSE", e.lineno or 0, "语法错，整件不可判：%s" % e.msg)]
    src = (lines if lines is not None else text.splitlines())
    # 「判据值先算进变量再断言」是最常见的写法（本单 Fix A 的 T7 就是）：
    # 只扫断言实参会整条漏掉，所以把 `sum_ok = <Compare>` 这种单名赋值解一层。
    assigns = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            v = node.value
            if isinstance(v, (ast.Compare, ast.BoolOp)):
                assigns[node.targets[0].id] = (node.lineno, v)
    hits = []
    for lineno, cond, msg in _assertions(tree):
        variants = [(lineno, cond)]
        if isinstance(cond, ast.Name) and cond.id in assigns:
            variants = [assigns[cond.id]]
        elif isinstance(cond, ast.BoolOp):
            # keys_ok and sum_ok —— 布尔组合里被算进变量的那条也要解一层
            for v in cond.values:
                if isinstance(v, ast.Name) and v.id in assigns and v.id not in ("rc",):
                    variants.append(assigns[v.id])
        for lineno2, cond2 in variants:
            snip = src[lineno2 - 1].strip()[:200] if 0 < lineno2 <= len(src) else ""
            for form in sorted(classify(cond2, msg)):
                if (form, lineno2, snip) not in hits:
                    hits.append((form, lineno2, snip))
    return hits


FORMS = (("W1", "同源相等"), ("W2", "None 容错相等"),
         ("W3", "存在性冒充值"), ("W4", "与上次/实参一致"))
LITERAL = re.compile(r"(?:==|!=)\s*-?\d+")


def literal_assert_count(text):
    """同文件里「拿字面量/常量当期望值」的断言条数 —— 判别律提示，不是豁免。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return 0
    n = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.Compare) and len(node.ops) == 1 and isinstance(node.ops[0], (ast.Eq, ast.NotEq)):
            for side in (node.left, node.comparators[0]):
                if isinstance(side, ast.Constant) and side.value is not None:
                    n += 1
                    break
    return n


def walk(root, pattern=re.compile(r"^(_sr-|_test-).+\.py$")):
    out = []
    for dirpath, _dirs, files in os.walk(root):
        for f in files:
            if pattern.match(f):
                out.append(os.path.join(dirpath, f))
    return sorted(out)


def selftest():
    tmp = tempfile.mkdtemp(prefix="wcs-")
    fx = os.path.join(tmp, "bad.py")
    with open(fx, "w", encoding="utf-8") as f:
        f.write("def main():\n"
                "    ck('w1', m.get('a') == m.get('b'))\n"
                "    ck('w2', d.get('k') == e.get('k', None))\n"
                "    ck('字段齐全', 'field' in d)\n"
                "    ck('w4', cur == prev)\n"
                "    ck('w1链', c.get('a') == c.get('b') == c.get('c'))\n"
                "    ck('w1算术', c.get('p') + c.get('e') + c.get('f') == c.get('total'))\n")
    cleanp = os.path.join(tmp, "clean.py")
    with open(cleanp, "w", encoding="utf-8") as f:
        f.write("def main():\n"
                "    ck('ok', c.get('domain') == 4)\n"
                "    assert rc == 0\n")
    got = scan_text(open(fx, encoding="utf-8").read())
    forms = sorted({h[0] for h in got})
    ok1 = forms == ["W1", "W2", "W3", "W4"]
    ok2 = scan_text(open(cleanp, encoding="utf-8").read()) == []
    w1n = len([h for h in got if h[0] == "W1"])
    ok1b = w1n >= 3  # W1 三变体（裸相等 / 链式 a==b==c / 算术 p+e+f==total）各命中
    missing = os.path.join(tmp, "nope")
    ok3 = os.path.isdir(missing) is False  # 负控由 CLI 层 rc=2 承担，这里只声明
    rc3 = main_scan([missing], quiet=True)
    print("一阶 四形态各命中：%s → %s" % (ok1, forms))
    print("一阶b W1 三变体（裸/链式/算术）各命中：%s → W1=%d 条" % (ok1b, w1n))
    print("二阶 干净 fixture 命中 0：%s → %s" % (ok2, scan_text(open(cleanp, encoding="utf-8").read())))
    print("三阶 负控（不存在的路径）rc=%s（期望 2）：%s" % (rc3, "PASS" if rc3 == 2 else "FAIL"))
    bad = not (ok1 and ok1b and ok2 and rc3 == 2)
    print("判据：%s" % ("✅ 4/4" if not bad else "❌ 有红"))
    return 1 if bad else 0


def main_scan(paths, quiet=False, out=None, pattern=None):
    files = []
    for p in paths:
        if os.path.isdir(p):
            files.extend(walk(p, pattern) if pattern else walk(p))
        elif os.path.isfile(p):
            files.append(p)
        else:
            if not quiet:
                print("无法扫描：%s 不存在" % p, file=sys.stderr)
            return 2
    rows, per_form, per_file = [], {f[0]: 0 for f in FORMS}, {}
    for fp in files:
        try:
            text = open(fp, encoding="utf-8").read()
        except Exception as e:
            if not quiet:
                print("读不了 %s：%s" % (fp, e), file=sys.stderr)
            return 2
        anchor = literal_assert_count(text)
        for form, ln, snip in scan_text(text):
            rows.append({"file": os.path.relpath(fp), "line": ln, "form": form,
                         "snippet": snip, "literal_asserts_in_file": anchor})
            per_form[form] += 1
            per_file[os.path.relpath(fp)] = per_file.get(os.path.relpath(fp), 0) + 1
    if out:
        with open(out, "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r, ensure_ascii=False) + "\n")
    if not quiet:
        print("扫描分母：%d 个文件（%s）" % (len(files), ", ".join(paths)))
        print("候选：%d 条 ｜ %s" % (len(rows), " ".join("%s=%d" % (k, v) for k, v in per_form.items())))
        print("候选所在文件中「钉字面量」的断言条数中位数提示：%d 条候选落在有字面量锚的文件里（判别律提示，不是豁免）"
              % sum(1 for r in rows if r["literal_asserts_in_file"] > 0))
        top = sorted(per_file.items(), key=lambda kv: -kv[1])[:10]
        print("命中文件 TOP10：%s" % ", ".join("%s:%d" % kv for kv in top))
        if out:
            print("明细已写：%s" % out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="弱判据候选扫描（只产候选，不下判决）")
    ap.add_argument("paths", nargs="*", help="要扫的目录或文件（默认 tools/ 下 _sr-*/_test-*）")
    ap.add_argument("--out", help="候选明细 JSONL 输出路径")
    ap.add_argument("--selftest", action="store_true", help="三阶自证")
    a = ap.parse_args(argv)
    if a.selftest:
        return selftest()
    paths = a.paths or [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")]
    if not paths:
        print(__doc__)
        return 64
    return main_scan(paths, out=a.out)


if __name__ == "__main__":
    sys.exit(main())
