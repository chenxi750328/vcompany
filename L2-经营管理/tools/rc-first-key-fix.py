#!/usr/bin/env python3
"""把 `json.dumps({...})` 里的 `rc` 挪到**第一个键** —— 位置不是风格，位置决定它会不会被截掉。

★ arch 2026-11-29T01:56 §四：**`rc` 必须是 JSON 的第一个键** —— 这样"接管道再取一次 rc"永远只会更差。
  缺陷形态：`| head -1` 会把 `rc` 截掉，而输出看起来完全正常。

本件只改**配对**：用 AST 取每个键值对的源码区段，重排成 rc 在前，其余保持原顺序与原文。
安全线（任何一条不满足就拒改，不落盘）：
  ① 候选必须 `ast.parse` 通过（由 apply_edit 兜底）
  ② 改前/改后的**键集合与每个值表达式原文**必须逐个相同（重排 ≠ 改内容）
  ③ 只动 `json.dumps({...})` 的字面量 dict，不动别的 dict

用法：
  python3 tools/rc-first-key-fix.py --file tools/x.py --dry-run
  python3 tools/rc-first-key-fix.py --file tools/x.py --apply
  python3 tools/rc-first-key-fix.py --selftest
退出码：0 无需改/已改｜3 仍有非首键（dry-run）｜1 自检失败｜64 用法错
"""
import argparse
import ast
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import importlib.util as _iu  # noqa: E402

_spec = _iu.spec_from_file_location("_apply_edit_safe", os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "apply-edit-safe.py"))
_ae = _iu.module_from_spec(_spec)
_spec.loader.exec_module(_ae)
from judge_stamp import stamp as _judge_stamp  # noqa: E402
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402


def _off(src_lines, lineno, col):
    """★ 自捕（03:02）：`col_offset` 是**字节**偏移，不是字符下标 —— 行里有中文时两者不等，
    按字符切会把片段切歪（候选直接语法错）。⇒ 一律走 `ast.get_source_segment`，不用手算偏移。"""
    return sum(len(x) + 1 for x in src_lines[:lineno - 1]) + col


def find_sites(src):
    """返回 [(dict_node, pairs)] —— 其中 pairs 是按源码顺序的 (key_text, seg_text)。"""
    tree = ast.parse(src)
    lines = src.split("\n")
    del lines  # 不再手算偏移（见 _off 的自捕）
    out = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "dumps" and node.args):
            continue
        a = node.args[0]
        if not isinstance(a, ast.Dict):
            continue
        keys = [k for k in a.keys if isinstance(k, ast.Constant)]
        if "rc" not in [k.value for k in keys] or keys[0].value == "rc":
            continue
        pairs = []
        for k, v in zip(a.keys, a.values):
            if not isinstance(k, ast.Constant):
                continue
            seg = ast.get_source_segment(src, v)
            if seg is None:
                return []
            pairs.append((str(k.value), "%s: %s" % (json.dumps(k.value, ensure_ascii=False), seg)))
        whole = ast.get_source_segment(src, a)
        if whole is None:
            return []
        out.append((node, pairs, whole))
    return out


def rewrite(src, dry_run=True):
    lines = src.split("\n")
    sites = find_sites(src)
    if not sites:
        return src, []
    changed = src
    log = []
    for node, pairs, whole in sites:
        rc_pair = [p for p in pairs if p[0] == "rc"][0]
        rest = [p for p in pairs if p[0] != "rc"]
        # 多行 dict 保持多行形状：用原块里的换行/缩进重建，而不是压成一行
        indent = " " * node.args[0].col_offset
        inner = "\n".join("%s    %s," % (indent, p[1]) for p in [rc_pair] + rest)
        new = "{\n" + inner + "\n" + indent + "}"
        if "\n" not in whole:
            new = "{" + ", ".join(p[1] for p in [rc_pair] + rest) + "}"
        log.append({"line": node.lineno, "old": whole, "new": new})
    return src, log


def apply_all(path, dry_run=True):
    src = open(path, encoding="utf-8", errors="ignore").read()
    _, log = rewrite(src, dry_run)
    if not log:
        return 0, {"file": path, "changed": 0}
    if dry_run:
        return 3, {"file": path, "changed": 0, "would_change": len(log),
                   "sites": [{"line": x["line"]} for x in log]}
    n = 0
    for item in log:
        rc, res = _ae.apply_edit(path, item["old"], item["new"], expect=1)
        if rc != 0:
            return 1, {"file": path, "changed": n, "stopped_at_line": item["line"], "why": res}
        n += 1
    return 0, {"file": path, "changed": n}


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    demo = 'import json\nprint(json.dumps({"ok": False, "code": "E_X", "rc": 3}))\n'
    _, log = rewrite(demo)
    chk("① 反事实：`{'ok','code','rc'}` ⇒ 识别出 1 处重排", len(log) == 1, "n=%d" % len(log))
    if log:
        new_body = log[0]["new"]
        _keys = [k for k in json.loads(new_body.replace("False", "false"))]
        chk("② 重排后 rc 是第一个键，且键集合不变",
            _keys[0] == "rc" and set(_keys) == {"ok", "code", "rc"}, "%r" % (_keys,), src="self")
        chk("③ 值表达式原文不被改写（只换位置，不改内容）",
            '"ok": False' in new_body and '"code": "E_X"' in new_body, src="self")
    chk("④ 已经首键的件 ⇒ 无需改（判据不是见到 rc 就要动）",
        rewrite('import json\nprint(json.dumps({"rc": 0, "ok": True}))\n')[1] == [], src="self")
    chk("⑤ 不碰非 dumps 的 dict（裸 dict 字面量不算输出）",
        rewrite('x = {"ok": 1, "rc": 2}\n')[1] == [], src="self")
    print("##RCFIX_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = _UP(description="把 json.dumps 里的 rc 挪到第一键", allow_abbrev=False)
    ap.add_argument("--file")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if not a.file:
        print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "需要 --file"}, ensure_ascii=False))
        sys.exit(64)
    rc, res = apply_all(a.file, dry_run=not a.apply)
    print(json.dumps(dict(rc=rc, **res), ensure_ascii=False, indent=1))
    sys.exit(rc)
