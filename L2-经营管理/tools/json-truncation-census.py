#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""普查：**声称输出 JSON，实际输出的是被切片的 JSON**（陈方弦 §9.336 §二 的同族，我 13:4x 自己撞上的）。

现场（`rc-codebook-check.py --json`，已修 `c-125`）：
    print(json.dumps({...}, ensure_ascii=False, indent=1)[:3000])
  ⇒ 一个字符串被剪断在中间；`json.loads` 报 `Unterminated string at char 2999`，
    而**进程退出码 0、终端上看不出任何异常** ⇒ "输出了 JSON"与"它能被读"同形。
  ★ 更坏一格：读者引用这段输出时，会把截断处当成原文结尾（引一段被剪断的 JSON 与引原文无法区分）。

判据（本件只认这一种形态，宁可少报）：
  `print(<expr>[:N])` 或 `sys.stdout.write(<expr>[:N])`，其中 `<expr>` 是 `json.dumps(...)` 的 **直接**调用，
  且 `<expr>` **就是**要打印的全部内容（不是在 f-string/格式化里当片段）⇒ 判 RED：
      "这是把 JSON 文档按字节剪断"。
  片段用法（`"... %s" % json.dumps(x)[:120]`、`print("prefix", json.dumps(x)[:200])` 多参数）**不报**：
  那是人读摘要，剪断是设计意图（分母见 `fragments_n`，与 RED 分开数）。

用法：
  python3 tools/json-truncation-census.py          # 人读
  python3 tools/json-truncation-census.py --json   # 机读（本件自己的输出必须可 strict 解析，见自证）
rc：0 = 无 RED；3 = 有 RED（发现，处置人=各自作者）；2 不用（2 已被码表占为"判据失效·不可判"）。
"""
import argparse
import ast
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")


def _is_dumps(node):
    """node 是否为 json.dumps(...) 直接调用"""
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "dumps"
            and isinstance(node.func.value, ast.Name) and node.func.value.id == "json")


def _sliced_dumps(node):
    """若 node 是 json.dumps(...)[:N] 形态，返回 N；否则 None"""
    if isinstance(node, ast.Subscript) and _is_dumps(node.value):
        sl = node.slice
        if isinstance(sl, ast.Slice) and sl.upper is not None and sl.lower is None:
            try:
                return int(ast.literal_eval(sl.upper))
            except Exception:
                return -1        # 非常量上限：同样危险，但 N 未知
    return None


def _flatten_concat(node):
    """a + b + c 摊平（用于认 'json.dumps(x) + "\n"' 这种整份输出）"""
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        return _flatten_concat(node.left) + _flatten_concat(node.right)
    return [node]


def scan_file(path):
    """返回 (whole_slice_hits, fragment_hits, parse_error)"""
    try:
        src = io.open(path, encoding="utf-8").read()
        tree = ast.parse(src)
    except Exception as e:
        return [], [], "%s: %s" % (os.path.basename(path), e)
    whole, frag = [], []
    has_json_flag = "--json" in src
    for node in ast.walk(tree):
        # ① print(...) / sys.stdout.write(...)
        if not (isinstance(node, ast.Call)):
            continue
        fn = node.func
        is_print = isinstance(fn, ast.Name) and fn.id == "print"
        is_write = (isinstance(fn, ast.Attribute) and fn.attr == "write"
                    and isinstance(fn.value, ast.Attribute) and fn.value.attr == "stdout")
        if not (is_print or is_write):
            continue
        # ★ 2026-11-29T14:0x（自证②先红后修的）：第一版只沿 `+` 摊平看第一层，
        #   `f"...{json.dumps(x)[:500]}"` / `'%s' % json.dumps(x)[:120]` 里的切片**根本看不见**
        #   ⇒ 那些片段连"片段计数"都没进，于是"去掉整份判据 ⇒ 假阳性翻红"这条自证证明不了任何事。
        #   ⇒ 改为在整条语句里 ast.walk 找所有 `json.dumps(...)[:N]`，再分「整份」与「片段」。
        for arg in node.args:
            all_slices = []
            for sub in ast.walk(arg):
                n = _sliced_dumps(sub)
                if n is not None:
                    all_slices.append((n, sub))
            if not all_slices:
                continue
            whole_out = (len(node.args) == 1 and len(all_slices) == 1
                         and isinstance(arg, ast.Subscript) and _sliced_dumps(arg) is not None)
            slices = [n for n, _s in all_slices]
            rec = {"file": os.path.basename(path), "line": node.lineno, "n_bytes": slices[0],
                   "has_json_flag": has_json_flag,
                   "snippet": " ".join(ast.unparse(arg).split())[:120]}
            (whole if whole_out else frag).append(rec)
    return whole, frag, None


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    files = sorted(os.path.join(TOOLS, f) for f in os.listdir(TOOLS)
                   if f.endswith(".py") and not f.startswith("_test") and not f.startswith("_mut"))
    red, frag_n, errs = [], 0, []
    for p in files:
        w, f, err = scan_file(p)
        if err:
            errs.append(err)
        red.extend(w)
        frag_n += len(f)
    # 高优先：整份输出被切片 **且** 该件有 --json 开关（声称机读）
    red.sort(key=lambda r: (not r["has_json_flag"], r["file"], r["line"]))
    payload = {"rc": 3 if red else 0,
               "files_scanned_n": len(files),
               "whole_output_truncated_n": len(red),
               "whole_output_truncated_with_json_flag_n": sum(1 for r in red if r["has_json_flag"]),
               "fragments_n": frag_n,
               "parse_error_n": len(errs),
               "findings": red,
               "fragment_note": "片段用法（f-string/多参数里当摘要）不计：剪断是设计意图；这里只数『整份输出 = 切片』",
               "denominator_note": "分母=仍是 `json.dumps` 字面形态的 print；用变量间接传的（s = json.dumps(...); print(s[:N])）"
                                   "本件**看不见**，故 real ≤ 报出的数（宁少报不多报）"}
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("扫描 %d 个 tools/*.py（分母=有 json.dumps 字面 print 的件；间接形态不在本件视野内）" % len(files))
        for r in red:
            print("RED  %s:%d  [: %d]%s" % (r["file"], r["line"], r["n_bytes"],
                                            "  ← 有 --json 开关" if r["has_json_flag"] else ""))
            print("       %s" % r["snippet"])
        print("—— 整份输出被切片 %d 处（其中带 --json 开关 %d）｜片段用法 %d 处（不计）｜解析失败 %d"
              % (len(red), sum(1 for r in red if r["has_json_flag"]), frag_n, len(errs)))
        for e in errs[:5]:
            print("  parse_error %s" % e)
    return 3 if red else 0


if __name__ == "__main__":
    sys.exit(main())
