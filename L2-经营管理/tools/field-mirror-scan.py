#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`E_FIELD_MIRROR`：同一个 dict 字面量里，两个 key 赋**同一个 Name** ⇒ 这两个字段只记了一件事。

立法（陈方瑟 2026-11-29T05:12 §四 第②条，我把它做成件）：**镜像字段看起来像"我记了两件事"，
实际只记了一件；而读者拿它当交叉验证时，永远验通过。**

现场样本（她给的，我复核过）：`tools/task-sign.py` 的签名 dict
    sig = {..., "intent_hash": h, "signed_live_hash": h, ...}
⇒ 两条字段逐字相等，`signed_live_hash` 无法表达"声明时"与"落笔时"的差别。

★ 本件只报**形**，不判**罪**：`{"a": x, "b": x}` 有时是对的（比如同一值确实要写进两处约定字段）。
  所以分为两档：
    mirror   两个 key 名不同、值同一个 Name ⇒ 可疑（默认报，rc=3）
    declared 同一处带 `# MIRROR-OK: <理由>`（同行或紧邻上一行）⇒ **已说明**，计数但不报
             ★ 这是本件的核心纪律：**报形不判罪，但"不判罪"必须留下理由** ——
             没有理由的"我知道但我不管"，与没人看过是同一件事。
    benign   值不是裸 Name（常量 / 调用 / 属性访问）⇒ 不报（`{"a": 1, "b": 1}` 不是镜像）
★ 判据件：`tools/_test-field-mirror-scan.py`
用法：`python3 tools/field-mirror-scan.py [路径...] [--json]`
退出码：0 无发现｜3 有镜像（按 rc 阶梯：FINDINGS）｜2 用法
"""
import argparse
import ast
import io
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP_DIR = {".git", "node_modules", "__pycache__", ".venv", "venv", "archive"}


def _declared(lines, lineno, used):
    """从该 dict 起始行**往上找最近的** `MIRROR-OK: 理由`（≤12 行），且一条声明只能认领一处。

    ★ 为什么是"往上找"而不是"必须同行"：镜像通常由一条多行注释解释（说明"为什么这两格同源"），
      要求同行会逼着人把理由写成一行 —— 而一行写不下的理由，最后会写成"见上"。
    ★ 为什么"一条声明只能认领一处"：否则一段 `MIRROR-OK` 会把文件里后面所有镜像都静音掉，
      那是**用一处说明掩盖一片未说明**。
    """
    for i in range(lineno - 2, max(-1, lineno - 14), -1):
        if i in used:
            continue
        if 0 <= i < len(lines) and "MIRROR-OK" in lines[i]:
            used.add(i)
            tail = lines[i].split("MIRROR-OK", 1)[1].lstrip(":：").strip()
            return tail or ""
    return None


def scan_source(src, path):
    try:
        tree = ast.parse(src)
    except SyntaxError as e:
        return [{"path": path, "line": e.lineno or 0, "kind": "parse_error", "detail": str(e)}]
    out = []
    used = set()
    for node in sorted((n for n in ast.walk(tree) if isinstance(n, ast.Dict)),
                       key=lambda n: getattr(n, "lineno", 0)):
        if not isinstance(node, ast.Dict):
            continue
        byname = {}
        for k, v in zip(node.keys, node.values):
            if not isinstance(k, ast.Constant) or not isinstance(k.value, str):
                continue
            if not isinstance(v, ast.Name):          # 只看裸 Name：常量/调用/属性都一样才需要人判
                continue
            byname.setdefault(v.id, []).append((k.value, k.lineno if hasattr(k, "lineno") else node.lineno))
        for name, pairs in byname.items():
            if len(pairs) < 2:
                continue
            keys = [p[0] for p in pairs]
            if len(set(keys)) < 2:
                continue
            _why = _declared(src.splitlines(), node.lineno, used)
            out.append({"path": path, "line": node.lineno,
                        "kind": ("declared" if _why else "mirror"), "name": name,
                        "keys": keys, "code": "E_FIELD_MIRROR",
                        "reason": _why or "",
                        "detail": ("已声明：%s" % _why) if _why else
                                  ("同一 dict 里 %s 都赋 `%s` ⇒ 这两格只记了一件事" % (" / ".join(keys), name))})
    return out


def iter_files(paths):
    for p in paths:
        p = p.lstrip("@")                      # `@tools` 是引用写法，不是路径
        ap = p if os.path.isabs(p) else os.path.join(ROOT, p)
        if os.path.isfile(ap):
            yield ap
            continue
        for dirpath, dirnames, files in os.walk(ap):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIR]
            for f in files:
                if f.endswith(".py"):
                    yield os.path.join(dirpath, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*", default=["tools"])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    paths = a.paths or ["tools"]
    findings = []
    nfiles = 0
    for f in iter_files(paths):
        nfiles += 1
        try:
            src = io.open(f, encoding="utf-8").read()
        except (OSError, UnicodeDecodeError):
            continue
        rel = os.path.relpath(f, ROOT)
        findings += scan_source(src, rel)
    mirrors = [x for x in findings if x["kind"] == "mirror"]
    declared = [x for x in findings if x["kind"] == "declared"]
    if a.json:
        print(json.dumps({"files": nfiles, "findings": findings, "n": len(mirrors)}, ensure_ascii=False))
    else:
        print("扫 %d 个 .py｜**未说明的镜像 %d 处**｜已声明 MIRROR-OK %d 处"
              % (nfiles, len(mirrors), len(declared)))
        for x in mirrors:
            print("  %s:%d  %s ⇒ %s" % (x["path"], x["line"], " / ".join(x["keys"]), x["name"]))
        if mirrors:
            print("\n★ 报的是形不是罪：`{'a': x, 'b': x}` 有时是对的（同一值确要写两处约定字段），")
            print("  但**必须有人说明为什么**；不说明时，读者会把它当两件独立事实做交叉验证 —— 而它永远验通过。")
    return 0 if not mirrors else 3


if __name__ == "__main__":
    sys.exit(main())
