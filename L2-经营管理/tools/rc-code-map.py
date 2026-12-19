#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把「rc → code」这张表**从源码里算出来**，而不是靠就近推定手抄。

为什么要有（2026-11-26 陈方弦 §三）：我和架构席各自给过一张 rc→code 表，
计数对得上、**成员集合不对**（rc=20 我写 2 个、他复算 4 个；rc=1 我写 CLOSURE_PREDICATE_FAILED 其实不在里面）。
一张靠"就近 return/exit 推定"的表属**自证型**：引用时必须写方法，要当判据必须落成脚本 + 附运行输出。

口径（本脚本）：
  exit 点 = `sys.exit(<int>)` ｜ `raise SystemExit(<int>)` ｜ 函数内 `return <int>`
  归属函数 propagated = 该 return 值是否可能成为进程 rc：只有 main() 直接 return 或
            被 `sys.exit(f())` / `return f()` 链传出去才算；本脚本保守标记 `direct`（main 顶层）与
            `via`（同文件内某处 `sys.exit(f())`/`return f()` 调用到它）
  code   = 该 exit 点**之前**、同一函数内最近的 `"code": "<X>"` 字面量（找不到则 None）
  用法：python3 tools/rc-code-map.py tools/task-update.py
"""
import ast
import os
import re
import collections
import hashlib
import json
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _int(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, int):
        return node.value
    return None


def _consts(tree, src_path):
    """模块级常量：NAME = "lit"，以及 NAME = mod.ATTR（到 tools/*.py 里找唯一的 ATTR = "lit"）。"""
    import glob as _glob
    import os as _os
    out = {}
    for node in (tree.body if isinstance(tree, ast.Module) else []):
        if not (isinstance(node, ast.Assign) and len(node.targets) == 1
                and isinstance(node.targets[0], ast.Name)):
            continue
        name, v = node.targets[0].id, node.value
        if isinstance(v, ast.Constant) and isinstance(v.value, str):
            out[name] = v.value
        elif isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name):
            pat = re.compile(r'^%s\s*=\s*["\']([^"\']+)["\']' % re.escape(v.attr), re.M)
            here = _os.path.dirname(_os.path.abspath(src_path))
            hits = []
            for f in _glob.glob(_os.path.join(here, "*.py")):
                try:
                    m = pat.search(open(f, encoding="utf-8").read())
                except Exception:
                    continue
                if m:
                    hits.append((f, m.group(1)))
            if len({h[1] for h in hits}) == 1:
                out[name] = hits[0][1]
                out["<%s.%s>" % (v.value.id, v.attr)] = hits[0][1]
    return out


def _code_in(node, consts):
    for n in ast.walk(node):
        if not isinstance(n, ast.Dict):
            continue
        for k, v in zip(n.keys, n.values):
            if isinstance(k, ast.Constant) and k.value == "code":
                if isinstance(v, ast.Constant) and isinstance(v.value, str):
                    return v.value
                if isinstance(v, ast.Name):
                    return consts.get(v.id, "<%s>" % v.id)
                if isinstance(v, ast.Attribute) and isinstance(v.value, ast.Name):
                    return consts.get("<%s.%s>" % (v.value.id, v.attr), "<%s.%s>" % (v.value.id, v.attr))
    return None


def _code_of_envelope(tree, node, src_path):
    """code 归属：①exit 自身的表达式（raise SystemExit(_j.dumps({...}))）②最近的前一个错误信封 print(json.dumps({...}))。

    比"同函数内最近的 \"code\" 字面量"精确得多：
      - 旧口径把上一个 block 的 code 顺延给"没有 code 的 exit"（实测 :824/:832 被误标）
      - `"code": SIX_ERR_CODE` 是 Name 不是 Constant，旧口径漏掉（实测 :858 被误标）
    """
    consts = _consts(tree, src_path)
    own = _code_in(node, consts)
    if own:
        return own
    best = None
    for c in ast.walk(tree):
        if not (isinstance(c, ast.Call) and isinstance(c.func, ast.Name)
                and c.func.id == "print" and c.args):
            continue
        ln = getattr(c, "lineno", 0)
        if not ln or ln > node.lineno or (best is not None and ln < best[0]):
            continue
        best = (ln, c)
    return _code_in(best[1], consts) if best else None


def _read_src(path, rev=None):
    """读源码：默认读工作区；给 rev 则读该 commit 的 blob（`git show <rev>:<path>`）。

    2026-11-26 陈方弦 §一：静态表必须带「所属 commit」——行号不带 rev
    就是一个会在别人提交后变成谎言的数字（他 0586 一次提交让本表漂 64 行）。
    """
    if not rev:
        return open(path, encoding="utf-8").read()
    import subprocess as _sp
    out = _sp.run(["git", "-C", ROOT, "show", "%s:%s" % (rev, path)],
                  capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise SystemExit("git show 失败（rev=%s path=%s）：%s" % (rev, path, out.stderr.strip()[:200]))
    return out.stdout



_CONST_RE = None


def _cond_norm(tree, lineno):
    """取"该 exit 之前、包含它的最内层判定表达式"的归一化文本的 sha1[:8]。

    为什么需要第 5 维（陈方弦 2026-11-26 13:36 §二/§四）：
      只用 (kind|func|rc|code) 时，实测**46 个出口只压出 37 个唯一锚**，
      最大一组 6 个（task-update.py rc=1 的 :695/:891/:899/:973/:981/:1078 全同锚）
      ⇒ 锚退化成 (func,rc)，跨版本对账"对得上"但成员集合不同 —— 只是把问题从行号搬到锚。
    归一化：ast.unparse(test) → 常量替换为 <C> → 去空白 → sha1[:8]
      只改常量/排版不变锚；改判定条件则变锚（重写本来就是语义变更，应当红）。
    """
    cands = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.If, ast.While, ast.IfExp, ast.Assert)):
            test = getattr(node, "test", None)
            if test is None:
                continue
            lo, hi = node.lineno, (getattr(node, "end_lineno", node.lineno) or node.lineno)
            if lo <= lineno <= hi:
                cands.append((lo, test))
    if not cands:
        return "<none>"
    cands.sort(key=lambda x: x[0])
    # 最内层 = 起始行最靠后且仍包含该行；同起始行取更"窄"的（end_lineno 更小）
    best = None
    for lo, test in cands:
        best = test          # 按 lo 升序遍历，最后一个 = 最内层
    text = ast.unparse(best)
    text = re.sub(r"\b\d+(\.\d+)?\b", "<C>", text)
    text = re.sub(r"'[^']*'|\"[^\"]*\"", "<C>", text)
    text = re.sub(r"\s+", "", text)
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]


def scan(path, rev=None):
    src = _read_src(path, rev)
    tree = ast.parse(src)
    funcs = {}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            funcs[node.name] = node

    # 谁被 sys.exit(f()) / return f() 调用（用于判定 return 能否成为进程 rc）
    propagated = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "exit" and node.args:
            a = node.args[0]
            if isinstance(a, ast.Call) and isinstance(a.func, ast.Name):
                propagated.add(a.func.id)
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Call) \
                and isinstance(node.value.func, ast.Name):
            propagated.add(node.value.func.id)

    sites = []
    for node in ast.walk(tree):
        # sys.exit(N) / raise SystemExit(N)
        rc = None
        kind = None
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) \
                and node.func.attr == "exit" and node.args:
            rc, kind = _int(node.args[0]), "sys.exit"
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call) \
                and getattr(node.exc.func, "id", "") == "SystemExit":
            rc, kind = (_int(node.exc.args[0]) if node.exc.args else 0), "raise SystemExit"
        elif isinstance(node, ast.Return) and node.value is not None:
            rc, kind = _int(node.value), "return"

        if kind is None:
            continue
        enclosing = None
        for f in funcs.values():
            if f.lineno <= node.lineno <= (f.end_lineno or f.lineno):
                if enclosing is None or f.lineno > enclosing.lineno:
                    enclosing = f
        name = enclosing.name if enclosing else "<module>"
        if kind == "return":
            if name != "main" and name not in propagated:
                continue          # 只是普通返回值，不是进程 rc
        if rc is None and kind in ("raise SystemExit", "sys.exit"):
            rc, kind = 1, kind + "(非整数→1)"
        code = _code_of_envelope(tree, node, path)
        sites.append({
            "line": node.lineno,
            "kind": kind,
            "rc": rc,
            "func": name,
            "code": code,
            # 2026-11-26 陈方弦 §二①：行号会漂（他的 0586 在 task-update.py 里加了 ~64 行 ⇒
            # 本表 FIELD_RESERVED :540 变 :604，同一出口漂 64 行）⇒ 行号不可当锚，给稳定锚：
            # anchor = sha1(kind|func|rc|code|cond_norm)[:8] —— 五维。
            # 第 5 维 cond_norm（2026-11-26 13:36 陈方弦 §二）解决"锚不唯一"：
            # 原来 46 出口只压出 37 个唯一锚、最大一组 6 个 ⇒ 单改其中一个出口的判定条件，
            # 用锚对账完全不可见。加 cond_norm 后同 (kind,func,rc,code) 但条件不同的出口**分锚**。
            # 组内序号 n 仍保留：条件文本完全相同的多个出口（如两处写同一判断）靠 n 区分，
            # 对账判据 = **anchor 变 或 n 变** 才算换出口（只用 n：插入同组出口会整体平移）。
            "anchor": hashlib.sha1(
                ("%s|%s|%s|%s|%s" % (kind, name, rc, code, _cond_norm(tree, node.lineno))
                 ).encode("utf-8")).hexdigest()[:8],
            "cond": _cond_norm(tree, node.lineno),
            "line_hint": node.lineno,
        })
    sites.sort(key=lambda s: (str(s["rc"]), s["func"], s["anchor"], s["line"]))
    _seen = collections.Counter()
    for s_ in sites:
        _seen[s_["anchor"]] += 1
        s_["n"] = _seen[s_["anchor"]]          # 同锚组内序号（1 起，按行号顺序）
    return sites


def main():
    ap = _UP()
    ap.add_argument("path", nargs="?", default="tools/task-update.py")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--rev", help="按指定 commit 的 blob 计算（表必须带 rev，行号才不是谎言）")
    ap.add_argument("--assert-unique", action="store_true",
                    help="锚唯一性自检：同锚多出口 ⇒ 打印冲突组并 rc=3")
    ap.add_argument("--expect", help="断言某个 rc 的成员集合，如 '20:CLOSURE_PREDICATE_FAILED,FIELD_RESERVED,SIX_ERR_CODE,TASK_GATE_BLOCKED'")
    a = ap.parse_args()
    sites = scan(a.path, a.rev)

    if a.json:
        # ★★ 陈方弦 2026-11-29T02:43 §二：`--json` 顶层必须有 `rc`，且与退出码同源。
        #   ★ 这个件特别容易误判：`sites[]` 里每条出口**都有** `"rc"` 键（那是"这条出口的码"），
        #     于是"文件里出现过 rc"为真，而"本次结果的 rc"根本不存在 —— 打开 --json 的人读不到结论。
        #   ⇒ 顶层 rc 与 return 用同一个变量。
        _rc = 0
        print(json.dumps({"rc": _rc, "path": a.path, "rev": a.rev, "sites": sites},
                         ensure_ascii=False, indent=1))
        return _rc

    import subprocess as _sp
    _rev_short = a.rev
    if not _rev_short:
        _r = _sp.run(["git", "-C", ROOT, "rev-parse", "--short", "HEAD"],
                     capture_output=True, text=True, timeout=15)
        _rev_short = (_r.stdout or "").strip() + "（工作区）"
    print(" rc → code 表（源 %s @ %s；*= 非整数/None 时为 rc=1）" % (a.path, _rev_short))
    print(" 四件套：函数名 + code 名 + exit 行* + 所属 commit —— 行号必须连 rev 一起引用，否则是谎言")
    print(" 锚 = sha1(kind|func|rc|code|cond_norm)[:8]（五维），只由语义决定；行号列仅供人看，**不得当判据**（会漂）")
    print(" n = 同锚组内序号（条件文本完全相同的多个出口靠它区分）；对账判据 = anchor 变 **或** n 变")
    print(" %-6s %-9s %-3s %-9s %-20s %-22s %-6s %s" % ("rc", "anchor", "n", "cond", "kind", "func", "行*", "code"))
    by_rc = collections.defaultdict(list)
    anchors = collections.defaultdict(list)
    for s in sites:
        print(" %-6s %-9s %-3d %-9s %-20s %-22s %-6d %s" % (
            ("*" if s["rc"] is None else s["rc"]), s["anchor"], s["n"], s["cond"],
            s["kind"], s["func"], s["line"], s["code"]))
        by_rc[s["rc"]].append(s["code"])
        anchors[s["rc"]].append("%s::%s" % (s["func"], s["code"]))

    # ---- 唯一性自检（陈方弦 13:36 §二：46 出口只压出 37 唯一锚、最大一组 6 个）----
    _grp = collections.defaultdict(list)
    for s_ in sites:
        _grp[s_["anchor"]].append(s_)
    _dups = {k: v for k, v in _grp.items() if len(v) > 1}
    print("\n 锚唯一性：%d 出口 / %d 唯一锚 / %d 个冲突组（组内 ≥2 出口）"
          % (len(sites), len(_grp), len(_dups)))
    for k in sorted(_dups, key=lambda x: -len(_dups[x]))[:6]:
        v = _dups[k]
        print("   冲突 %s ×%d：%s" % (k, len(v), [(x["func"], x["line"], x["code"], "n=%d" % x["n"]) for x in v]))
    if a.assert_unique and _dups:
        print("\n ❌ --assert-unique：存在 %d 个冲突组（同锚多出口 ⇒ 单改其一用锚对账不可见）" % len(_dups))
        return 3

    print("\n 汇总（按 rc，code 去重后按出现顺序）：")
    for rc in sorted(by_rc, key=lambda x: (x is None, x)):
        codes = [c for c in dict.fromkeys(by_rc[rc])]
        print("  rc=%-4s n=%-2d 成员=%d  %s" % (
            ("None(→1)" if rc is None else rc), len(by_rc[rc]), len(codes), codes))
        print("         稳定锚（func::code，可跨行号漂移比对）：%s" % [a for a in dict.fromkeys(anchors[rc])])

    if a.expect:
        if ":" not in a.expect:
            # 陈方弦 13:36 §三实测：`--expect 99` ⇒ 未捕获 ValueError，且 **rc=1 与"断言不一致"同码**
            # ⇒ 照抄漏冒号的人会以为"断言过、只是不一致"。用法错必须与判据不一致分开（同 AC⑦ 一族）。
            print('\n ❌ --expect 用法错：缺冒号，应为 "<rc>:<CODE,CODE>"，实得 %r' % a.expect)
            print("    （rc=2 = 输入不完整；rc=1 = 断言不一致 —— 两者不可共用退出码）")
            return 2
        rc_s, want_s = a.expect.split(":", 1)
        want = [x for x in want_s.split(",") if x]
        rc = None if rc_s.lower() in ("none", "*") else int(rc_s)
        got = [c for c in dict.fromkeys(by_rc[rc]) if c]
        missing = [c for c in want if c not in got]
        extra = [c for c in got if c not in want]
        ok = not missing and not extra
        print("\n --expect rc=%s：%s" % (rc_s, "✅ 一致" if ok else "❌ 不一致"))
        if missing:
            print("   缺: %s" % missing)
        if extra:
            print("   多: %s" % extra)
        return 0 if ok else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
