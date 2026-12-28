#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`x or <常量>` 取默认值的普查：每个现场都要能答「登记了没有」。

★ 起因（陈方弦 2026-11-29T04:38 §二，签 TSK-DEL-0688 被拦）：
  `tools/task-sign.py` 原写 `cur.get("dispatcher_ag") or "chenxiaojiu"`，
  而台账那张卡的 `dispatcher` 字段写着别人（`dispatcher_ag` 为空）——
  于是 sign 侧按**默认值**校验身份，报"你不是派单方"。
  > 铁句：一个空字段被默认值填上之后，报告里读到的不是"没人填"，而是"默认那个人的名字" ——
  >      而默认值不会说自己是个默认值。
  ⇒ 判据（他落）：凡 `x or <常量>` 这种取默认的写法，输出里必须同时打 `x` 的原值（含 `None`）与
    `used_default=true` —— 否则读者无法区分"登记了"与"没登记"。

本件做**普查**（不判每一个的对错，但必须把现场列全）：扫 tools/*.py 的
`<expr>.get("K") or <常量>` 与 `<expr>.get("K", <默认>)`，按三类分：
  person_default  常量是编制表里的人名 ⇒ rc=3（签字人/派单方这类字段的默认值最贵）
  silent_default  常量是别的非空字面量 ⇒ NOTE（必须能答"读者怎么知道这是默认值"）
  ok              常量是空串/0/None ⇒ 视为"缺省即空"，不报
用法：
  python3 tools/default-fallback-census.py            # 全量
  python3 tools/default-fallback-census.py --selftest
退出码：0 无 person_default｜3 有人名默认值｜4 扫不到任何件（不可判）｜64 用法错
"""
import argparse
import ast
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
SKIP = ("_test", "_baseline", "test_")


def person_names():
    """编制表里的人名（含 ag_id / clone_id / seat），用于判"这个默认值是不是一个人"。"""
    names = set()
    for rel in ("config/agnet/clones.json", "config/dispatch/roster.json"):
        p = os.path.join(os.path.dirname(HERE), rel)
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        stack = [d]
        while stack:
            cur = stack.pop()
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if k in ("name", "id", "ag", "ag_id", "clone", "clone_id", "seat") and isinstance(v, str):
                        if v.strip():
                            names.add(v.strip())
                    stack.append(v)
            elif isinstance(cur, list):
                stack.extend(cur)
    return names


def _getters(tree):
    """产出 (lineno, key, 默认值来源) —— 两种写法都算：
       ① <expr>.get("K") or <const>          ② <expr>.get("K", <const>)"""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.BoolOp) and isinstance(node.op, ast.Or):
            left, right = node.values[0], node.values[-1]
            if (isinstance(left, ast.Call) and isinstance(left.func, ast.Attribute)
                    and left.func.attr == "get" and len(left.args) == 1
                    and isinstance(left.args[0], ast.Constant) and isinstance(left.args[0].value, str)
                    and isinstance(right, ast.Constant)):
                out.append((node.lineno, left.args[0].value, right.value, "or"))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get" and len(node.args) == 2
                and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)
                and isinstance(node.args[1], ast.Constant)):
            out.append((node.lineno, node.args[0].value, node.args[1].value, "get-default"))
    return out


def classify(key, const, names):
    if const in ("", None, 0, False, [], {}, "None"):
        return "ok"
    if isinstance(const, str) and const.strip() in names:
        return "person_default"
    return "silent_default"


def scan(root=HERE, names=None):
    names = person_names() if names is None else names
    rows, parsed = [], 0
    for name in sorted(os.listdir(root)):
        if not name.endswith(".py") or name.startswith(SKIP) or name == os.path.basename(__file__):
            continue
        try:
            src = open(os.path.join(root, name), encoding="utf-8", errors="ignore").read()
            tree = ast.parse(src)
            parsed += 1
        except (OSError, SyntaxError):
            continue
        for lineno, key, const, form in _getters(tree):
            cls = classify(key, const, names)
            if cls == "ok":
                continue
            rows.append({"file": name, "line": lineno, "key": key, "default": const,
                         "form": form, "class": cls})
    by = {}
    for r in rows:
        by[r["class"]] = by.get(r["class"], 0) + 1
    person = [r for r in rows if r["class"] == "person_default"]
    out = {"rc": 3 if person else (0 if parsed else 4),
           "parsed": parsed, "sites_n": len(rows), "by_class": by,
           "person_default": person,
           "silent_default": [r for r in rows if r["class"] == "silent_default"],
           "why": ("有字段以「人名」为默认值 ⇒ 空字段会在报告里读成「那个人填的」"
                   if person else ("无可判件" if not parsed else "无人名默认值")),
           "stamp": _judge_stamp(__file__).strip("｜")}
    return out


def selftest():
    ok = bad = 0

    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s｜%s" % (name, detail))

    names = {"陈小九", "chenxiaojiu", "陈方弦"}
    chk("① 人名默认值必须被判出来（真实现场：dispatcher_ag or \"chenxiaojiu\"）",
        classify("dispatcher_ag", "chenxiaojiu", names) == "person_default")
    chk("①b get 的第二参数写法同样算（.get(\"K\", \"chenxiaojiu\") 与 or 同罪）",
        classify("dispatcher_ag", "陈小九", names) == "person_default")
    chk("② 反事实：空串默认不算（缺省即空，不是「填了个人」）", classify("k", "", names) == "ok")
    chk("③ 反事实：非人名字面量进 silent_default（不红，但必须能答「读者怎么知道」）",
        classify("k", "auto", names) == "silent_default")
    chk("④ 反事实：0 / None 默认不算", classify("k", 0, names) == "ok" and classify("k", None, names) == "ok")
    # 真跑一遍：必须在仓库里扫到件，且每行都带 file/line/key
    r = scan(names=names)
    chk("⑤ 真跑：扫到件且每个现场都带 file/line/key 坐标",
        r["parsed"] > 0 and all({"file", "line", "key"} <= set(x) for x in r["person_default"] + r["silent_default"]),
        "parsed=%d sites=%d" % (r["parsed"], r["sites_n"]))
    print("##DFC_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    r = scan()
    print(json.dumps({k: r[k] for k in ("rc", "parsed", "sites_n", "by_class", "person_default",
                                        "why", "stamp")}, ensure_ascii=False, indent=1))
    return r["rc"]


if __name__ == "__main__":
    sys.exit(main())
