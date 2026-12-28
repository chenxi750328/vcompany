#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""变异开关 fail-open 扫描器（TSK-DEL-0523 AC9）

背景
----
2026-11-29 陈正齐实测发现两处判据件：把变异名拼错（`RC_CONTRACT_MUT=bogus` /
`RC_MUT=bogus`）时，判据件 **rc=0 且结论 PASS**，与基线逐字节相同。
在本类判据里 **PASS 意为「变异体存活」** —— 于是「我拼错了名字」被报成「变异体没被杀死」，
方向恰好反了：该红的地方绿了。

陈小九-VP 2026-11-29T16:44 加 AC9 的口径：
    「这类 fail-open 要按筛子交，不按个例交。只修两处，第三处会继续绿着骗人。」
    验收只认「清单可重跑且条数与扫描结果相等」。

本件就是这个筛子。它不是一次性的排查记录，是**每次都能重算出同样条数**的扫描器。

判据（AC9 原文的两种形态）
------------------------
  a) `if MUT != "<唯一合法值>"` 且**无 else 拒绝分支**
     —— 「不是那个值就照默认路径跑」，于是任何拼错都落进默认路径。
  b) `if MUT == "<某值>"` 且**无 else 拒绝分支**
     —— 「等于某值才变异，其余一律照默认」，同样把拼错当默认。

豁免（必须带理由，理由进清单）
-----------------------------
  · 该文件不读环境变量开关（源码 `src.replace(...)` 式变异）：拼错无从发生。
  · 该 if 的 else/elif 分支里有 raise / sys.exit / 拒绝语义。

用法
----
  python3 tools/scan-mutant-failopen.py                  # 人读表
  python3 tools/scan-mutant-failopen.py --tsv            # 机读（清单交付物）
  python3 tools/scan-mutant-failopen.py --json
  python3 tools/scan-mutant-failopen.py --check          # 有未处置项 ⇒ rc=1；全处置 ⇒ rc=0

★ 退出码
  --check 模式：清单里存在「处置=待定」的行 ⇒ rc=1（不是 0）。
  **不许把「没处置」报成 rc=0** —— 那正是本件要治的病。
"""
import argparse
import ast
import io
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")

# 扫描范围：AC9 原文「对 tools/_test-*.py 全量扫」
# 但 0523 涉及的两个判据件是 tools/test-*.py（无下划线），漏掉它们等于漏掉本案本身的两处实例。
# ⇒ 两族都扫，清单里标出族别，避免「扫描范围与 AC 原文不一致」的歧义。
GLOBS = ("_test-*.py", "test-*.py")

# 变异开关的环境变量名形态
ENV_RE = re.compile(r"""os\.environ\.get\(\s*["']([A-Za-z0-9_]*MUT[A-Za-z0-9_]*)["']""")
MUT_VAR_RE = re.compile(r"""^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*os\.environ\.get\(\s*["']([A-Za-z0-9_]*MUT[A-Za-z0-9_]*)["']""")

# 拒绝语义：else/elif 分支里出现这些 ⇒ 视为已拒绝（豁免）
REJECT_CALLS = {"exit", "die", "_die", "fail", "abort"}
REJECT_NAMES = {"SystemExit", "AssertionError"}


def _rejects(node) -> bool:
    """该语句块里是否有「拒绝」语义（raise / sys.exit(非0) / assert False）。"""
    for n in ast.walk(node):
        if isinstance(n, ast.Raise):
            return True
        if isinstance(n, ast.Call):
            f = n.func
            name = getattr(f, "attr", None) or getattr(f, "id", None)
            if name in REJECT_CALLS:
                # sys.exit(1) 拒绝；sys.exit(0) 不是拒绝
                if n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value in (0, None):
                    continue
                return True
        if isinstance(n, ast.Assert):
            if isinstance(n.test, ast.Constant) and n.test.value is False:
                return True
    return False


def _has_else_reject(ifnode) -> bool:
    """if 的 else 分支（orelse）是否拒绝。elif 链走递归。"""
    for stmt in ifnode.orelse:
        if isinstance(stmt, ast.If):
            if _has_else_reject(stmt):
                return True
            continue
        if _rejects(stmt):
            return True
    return False


def _parent_map(tree):
    """★ 陈方瑟 AC9 复核2（2026-11-29）：要判「守卫是否可达」必须先有父子关系。"""
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node
    return parents


def _scope_of(node, parents):
    """node 所在的最内层作用域（Module / FunctionDef / AsyncFunctionDef）。"""
    cur = parents.get(node)
    while cur is not None:
        if isinstance(cur, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)):
            return cur
        cur = parents.get(cur)
    return None


def _mut_idents(node):
    """test 里出现的 MUT 类标识符名（MUT / MUT_A / CB_MUT …）。"""
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and "MUT" in n.id.upper()}


def _whitelist_names_of(node):
    """test 里**直接引用**的白名单元组名（_KNOWN_MUTANTS / _KNOWN_MUTANTS_A …）。

    ★ 只取该守卫自己引用的那个，**不取全文件并集** ——
      否则「一文件两开关、守卫只护 A」会被 B 的开关借光（陈方瑟反例4）。
    """
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name) and "KNOWN_MUTANT" in n.id.upper()}


def _unconditional_exit_before(guard_if, scope, parents):
    """守卫之前（同作用域 body 里）是否有**无条件** sys.exit()/exit() —— 有则守卫不可达。"""
    body = getattr(scope, "body", None)
    if not isinstance(body, list):
        return False
    try:
        idx = body.index(guard_if)
    except ValueError:
        return False
    for stmt in body[:idx]:
        # 只看语句级调用：Expr(Call(...exit...))；If/Try 里的 exit 是有条件的，不算
        if isinstance(stmt, ast.Expr) and isinstance(stmt.value, ast.Call):
            fn = stmt.value.func
            nm = getattr(fn, "attr", None) or getattr(fn, "id", None) or ""
            if str(nm).lower() in ("exit", "_exit"):
                return True
    return False


def _func_is_called(func_def, tree):
    """该函数是否在文件里被调用过（保守判：搜同名 Call）。"""
    nm = getattr(func_def, "name", "")
    if not nm:
        return False
    for n in ast.walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            if (getattr(f, "id", None) == nm) or (getattr(f, "attr", None) == nm):
                return True
    return False


def _guard_reaches(guard_if, switch_if, parents, tree):
    """★ 核心：这个守卫**是否真的护住**这个开关（不是「文件里有没有守卫」）。

    四条同时成立才算护住（陈方瑟 2026-11-29 的最小充分条件）：
      ① 同作用域（同模块级或同函数体）—— 排除「守卫写在永不调用的函数里」
      ② guard.lineno < switch.lineno —— 排除「守卫在开关之后」
      ③ 守卫 test 与开关 test 有共同的 MUT 标识符 —— 解 env 归属（一文件两开关）
      ④ 守卫之前没有无条件 exit —— 排除「守卫在 sys.exit() 之后」
    任一不满足 ⇒ 不护住 ⇒ 该开关算 fail_open。
    """
    _gs = _scope_of(guard_if, parents)
    _ss = _scope_of(switch_if, parents)
    if isinstance(_gs, ast.Module):
        # ★ 模块级守卫保护**所有**函数内的开关（模块级代码先于任何函数调用执行）。
        #   我第一版写成「必须同作用域」，把 _test-cerebellum-retraction-0501.py 这类
        #   「模块级守卫 + 函数内开关」全判成 fail_open（4 条真守卫被误判）。
        #   ⇒ 这正是 VP 反复讲的「放宽判据时负对照比正例重要」的反面：
        #     收紧判据时**正对照**同样必须跑，否则会把真货判红。
        pass
    elif _gs is not _ss:
        # 函数内守卫：只护同函数的开关
        return False
    elif not _func_is_called(_gs, tree):
        # 守卫与开关同在一个**永不调用**的函数里 ⇒ 守卫不可达（陈方瑟反例1）
        return False
    if guard_if.lineno >= switch_if.lineno:
        return False
    if not (_mut_idents(guard_if.test) & _mut_idents(switch_if.test)):
        return False
    sc = _scope_of(guard_if, parents)
    if sc is not None and _unconditional_exit_before(guard_if, sc, parents):
        return False
    return True


def scan_file(path):
    """返回该文件里所有「变异开关」的命中/豁免判定。

    ★ 为什么还要扫 IfExp（三元表达式）：`rows = [EV_C] if MUT == "no_bypass" else [...]`
      是与 `if MUT ==` 同构的开关，拼错照样静默回落 —— 第一版扫描器漏了它，
      而漏掉它正好会让「清单条数 == 扫描结果」这条验收判据失去意义。
    """
    with io.open(path, encoding="utf-8", errors="replace") as f:
        src = f.read()
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [{"file": path, "line": 0, "verdict": "unparsable", "why": "SyntaxError: %s" % e}]

    env_names = sorted({m.group(1) for m in ENV_RE.finditer(src)})
    # ── ★★ 2026-11-29T18:1x（陈方瑟 AC9 复核逼出来的）：先提「已知变异名白名单」 ──
    #   原版只看 ast.If 的 ==/!= 和有没有 else 拒绝分支，**不看上游有没有白名单前置守卫**。
    #   后果：`_KNOWN_MUTANTS = ("x",) + if MUT not in _KNOWN_MUTANTS: sys.exit(2)` 之后的
    #   `if MUT == "x":` 是**正常分支**（未知名根本到不了这里），原版却判 fail_open。
    #   实测 5/5 全是假阳性（3 个文件都有守卫，且白名单正好含被报的值）⇒ 判据牙长在假阳上。
    #   修法：cmp_val 在**白名单内** ⇒ 该分支是正常分支；只有白名单外的值才是真 fail-open。
    _parents = _parent_map(tree)
    # 白名单元组：按「元组名 → 值集合」建表，供守卫按名取用（不取全局并集）
    _wl_by_name = {}
    for _n in ast.walk(tree):
        if isinstance(_n, ast.Assign):
            for _t in _n.targets:
                if isinstance(_t, ast.Name) and "KNOWN_MUTANT" in _t.id.upper():
                    _v = _n.value
                    _elts = _v.elts if isinstance(_v, ast.Tuple) else ([_v] if isinstance(_v, ast.List) else [])
                    vals = set()
                    for _e in _elts:
                        if isinstance(_e, ast.Constant) and isinstance(_e.value, str):
                            vals.add(_e.value)
                    _wl_by_name[_t.id] = vals
    # ★ 陈方瑟 AC9 复核2 D3：env 列原本是**文件级**（一文件两开关时两行都写
    #   "CF_MUT_A,CF_MUT_B"，无法归到具体开关）。这里建「MUT 标识符 → env 变量名」映射，
    #   让每个开关写自己的 env，而不是全文件的 env 并集。
    _mut_to_env = {}
    for _n in ast.walk(tree):
        if isinstance(_n, ast.Assign):
            for _t in _n.targets:
                if isinstance(_t, ast.Name) and "MUT" in _t.id.upper():
                    for _c in ast.walk(_n.value):
                        if isinstance(_c, ast.Call) and _c.args:
                            _a0 = _c.args[0]
                            if isinstance(_a0, ast.Constant) and isinstance(_a0.value, str):
                                _mut_to_env[_t.id] = _a0.value
                                break
    # 所有「含 NotIn+MUT+exit」的候选守卫 If
    _guard_ifs = []
    for _n in ast.walk(tree):
        if isinstance(_n, ast.If):
            _txt = ast.dump(_n.test)
            if "NotIn" in _txt and "MUT" in _txt.upper():
                has_exit = any(isinstance(_b, ast.Call) and
                               str(getattr(getattr(_b.func, "attr", ""), "lower", lambda: "")()) == "exit"
                               for _b in ast.walk(_n))
                if has_exit:
                    _guard_ifs.append(_n)
    out = []
    for node in ast.walk(tree):
        # ── 形态 1/2：if 语句里的 == / != ────────────────────────────────
        if isinstance(node, ast.If):
            t = node.test
            mut_in_test = any(isinstance(n, ast.Name) and "MUT" in n.id.upper() for n in ast.walk(t))
            if not mut_in_test:
                continue
            form = None
            cmp_val = None
            if isinstance(t, ast.Compare) and len(t.ops) == 1:
                op = t.ops[0]
                rhs = t.comparators[0]
                if isinstance(rhs, ast.Constant) and isinstance(rhs.value, str):
                    cmp_val = rhs.value
                    if isinstance(op, ast.NotEq):
                        form = "a:!="
                    elif isinstance(op, ast.Eq):
                        form = "b:=="
            if form is None:
                continue
            _mu = _mut_idents(t)
            rejected = _has_else_reject(node)
            # ★ 白名单内 + 有前置守卫 ⇒ 正常分支，不是 fail-open
            # ★ 2026-11-29 陈方瑟 AC9 复核2：判「守卫是否**真的护住**这个开关」，
            #   而不是「本文件里有没有守卫」。原版 guarded = has_unknown_guard and cmp_val in known_mutants
            #   是文件级布尔 + 全文件并集 ⇒ 4/4 假阴性（守卫不可达/在 exit 后/env 归属错/两开关借光）。
            guarded = False
            _why = ""
            for _g in _guard_ifs:
                if not _guard_reaches(_g, node, _parents, tree):
                    continue
                _wl = set()
                _names = _whitelist_names_of(_g.test)
                for _nm in _names:
                    _wl |= _wl_by_name.get(_nm, set())
                if cmp_val in _wl:
                    guarded = True
                    _why = "守卫@%d 可达且 %s 含该值" % (_g.lineno, ",".join(sorted(_names)) or "(匿名)")
                    break
            out.append({
                "file": os.path.relpath(path, ROOT),
                "line": node.lineno,
                "form": form,
                "cmp_val": cmp_val,
                "env": (",".join(sorted({_mut_to_env[i] for i in _mu if i in _mut_to_env})) or
                        ",".join(env_names) or "?"),
                "has_reject_branch": rejected,
                "known_mutant": bool(_wl_by_name) and any(cmp_val in v for v in _wl_by_name.values()),
                "pre_guard": bool(_guard_ifs),
                "verdict": "ok" if (rejected or guarded) else "fail_open",
                "why": ("else 拒绝分支" if rejected else (_why if guarded else "无可达前置守卫护住本开关")),
            })
        # ── 形态 3：三元表达式 `X if MUT == "v" else Y` ────────────────
        elif isinstance(node, ast.IfExp):
            t = node.test
            mut_in_test = any(isinstance(n, ast.Name) and "MUT" in n.id.upper() for n in ast.walk(t))
            if not mut_in_test:
                continue
            cmp_val = None
            form = None
            if isinstance(t, ast.Compare) and len(t.ops) == 1:
                rhs = t.comparators[0]
                if isinstance(rhs, ast.Constant) and isinstance(rhs.value, str):
                    cmp_val = rhs.value
                    form = "c:三元==" if isinstance(t.ops[0], ast.Eq) else "c:三元!="
            if form is None:
                continue
            # 三元没有"拒绝分支"可言 —— else 永远存在，且是默认路径
            # ⇒ 一律 fail_open，除非 test 里同时有「取值合法性」前置检查（本形态下不存在）
            # ★ 2026-11-29 陈方瑟 AC9 复核2：判「守卫是否**真的护住**这个开关」，
            #   而不是「本文件里有没有守卫」。原版 guarded = has_unknown_guard and cmp_val in known_mutants
            #   是文件级布尔 + 全文件并集 ⇒ 4/4 假阴性（守卫不可达/在 exit 后/env 归属错/两开关借光）。
            _mu = _mut_idents(t)
            guarded = False
            _why = ""
            for _g in _guard_ifs:
                if not _guard_reaches(_g, node, _parents, tree):
                    continue
                _wl = set()
                _names = _whitelist_names_of(_g.test)
                for _nm in _names:
                    _wl |= _wl_by_name.get(_nm, set())
                if cmp_val in _wl:
                    guarded = True
                    _why = "守卫@%d 可达且 %s 含该值" % (_g.lineno, ",".join(sorted(_names)) or "(匿名)")
                    break
            out.append({
                "file": os.path.relpath(path, ROOT),
                "line": node.lineno,
                "form": form,
                "cmp_val": cmp_val,
                "env": (",".join(sorted({_mut_to_env[i] for i in _mu if i in _mut_to_env})) or
                        ",".join(env_names) or "?"),
                "has_reject_branch": False,
                "known_mutant": bool(_wl_by_name) and any(cmp_val in v for v in _wl_by_name.values()),
                "pre_guard": bool(_guard_ifs),
                "verdict": "ok" if guarded else "fail_open",
                "why": _why if guarded else "无可达前置守卫护住本开关（三元形态）",
            })
    return out


def scan_all():
    rows = []
    seen = set()
    for g in GLOBS:
        import glob as _g
        for p in sorted(_g.glob(os.path.join(TOOLS, g))):
            rp = os.path.relpath(p, ROOT)
            if rp in seen:
                continue
            seen.add(rp)
            rows.extend(scan_file(p))
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tsv", action="store_true", help="机读清单（TSV）")
    ap.add_argument("--json", action="store_true", help="机读清单（JSON）")
    ap.add_argument("--check", action="store_true", help="有 fail_open 且未处置 ⇒ rc=1")
    ap.add_argument("--disposition", default="", help="处置表 JSON：{文件:行: {action, reason}}")
    a = ap.parse_args()

    rows = scan_all()
    disp = {}
    if a.disposition and os.path.exists(a.disposition):
        with io.open(a.disposition, encoding="utf-8") as f:
            disp = json.load(f)

    for r in rows:
        key = "%s:%d" % (r.get("file", ""), r.get("line", 0))
        d = disp.get(key) or {}
        r["disposition"] = d.get("action") or ("待定" if r.get("verdict") == "fail_open" else "—")
        r["reason"] = d.get("reason") or ""

    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    elif a.tsv:
        cols = ["file", "line", "form", "cmp_val", "env", "has_reject_branch", "verdict", "disposition", "reason"]
        print("\t".join(cols))
        for r in rows:
            print("\t".join(str(r.get(c, "")) for c in cols))
    else:
        fo = [r for r in rows if r.get("verdict") == "fail_open"]
        ok = [r for r in rows if r.get("verdict") == "ok"]
        other = [r for r in rows if r.get("verdict") not in ("fail_open", "ok")]
        print("扫描范围：tools/_test-*.py + tools/test-*.py（AC9 原文只写 _test-*，本案两处实例在 test-*，故两族都扫）")
        print("变异开关 if 总数：%d ｜ fail_open %d ／ 已拒绝 %d ／ 其他 %d" % (len(rows), len(fo), len(ok), len(other)))
        if fo:
            print("\n★ fail_open（拼错变异名会静默回落基线）：")
            for r in fo:
                print("   %-52s:%-4d  %-5s %-16r env=%-18s 处置=%s"
                      % (r["file"], r["line"], r["form"], r.get("cmp_val"), r.get("env"), r.get("disposition")))
        if ok:
            print("\n已带拒绝分支（豁免）：")
            for r in ok:
                print("   %-52s:%-4d  %-5s %-16r env=%s" % (r["file"], r["line"], r["form"], r.get("cmp_val"), r.get("env")))
        if other:
            print("\n其他：")
            for r in other:
                print("   %-52s:%-4d  %s" % (r.get("file", ""), r.get("line", 0), r.get("verdict")))

    if a.check:
        pending = [r for r in rows if r.get("disposition") == "待定"]
        if pending:
            print("\nE_FAILOPEN_UNDISPOSED：%d 条 fail_open 未处置（修 或 豁免+理由）" % len(pending), file=sys.stderr)
            return 1
        print("\n清单已全处置：fail_open %d 条，条数与扫描结果相等" % sum(1 for r in rows if r.get("verdict") == "fail_open"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
