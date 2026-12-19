#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""`--json` 输出里有没有 `rc` 键 —— 陈小九-CTO 2026-11-29T04:4x。

★ 起因（陈方弦 2026-11-29T02:43 §二）：
  他跑 `tools/verification-voided-check.py --json`，顶层 11 个键里**没有 `rc`**（不是 null，是没有），
  只有 `code: "OK"`。他的铁句：

    一个 --json 若无 rc 键而只有 code: OK，
    那么"通过"这句话就只剩一个**自述字段** —— 而自述与测量，今晚已经分过很多次了。

★ 为什么不能只修那一个件：他检的是**一个**件，我要的是**分母**。
  "有一个件缺 rc"与"有一批件缺 rc、只查了其中一个"在报表上同形。

★ 本普查分两层，且**不假装第二层做到了第一层**：
  ① 静态：源码里 json.dumps(...) 的字典字面量里有没有 `"rc"` 键
     —— 只证明"字面里有这个键"，**不证明它的值等于退出码**（那是运行期事实）。
  ② 运行期：对**只给 --json 就能跑**的件，真跑一次，比对 `payload["rc"]` 与 `$?`
     —— 这一层才是他说的"与进程退出码一致"。跑不动的件单列 `unrunnable`，**不判它合规**。

★ 三格恒打印（缺一档，"没有"与"没查"就同形）：
     has_rc（字面有）｜no_rc（字面没有）｜unparsed（解析不出，通常是拼接字符串）
  运行期同样三格：match（一致）｜mismatch（不一致）｜unrunnable（跑不动）
"""
import argparse
import ast
import glob
import json
import os
import subprocess
import sys

BASE = "/home/cx/dptest"
TOOLS = os.path.join(BASE, "tools")
PY = sys.executable


def json_dump_dicts(tree):
    """找出所有 json.dumps(<dict literal>, ...) 的字典节点。"""
    out = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        fn = node.func
        name = ""
        if isinstance(fn, ast.Attribute):
            name = fn.attr
        elif isinstance(fn, ast.Name):
            name = fn.id
        if name != "dumps" or not node.args:
            continue
        d = node.args[0]
        out.append(d if isinstance(d, ast.Dict) else None)
    return out


def keys_of(d):
    ks = set()
    for k in d.keys:
        if isinstance(k, ast.Constant) and isinstance(k.value, str):
            ks.add(k.value)
    return ks


def has_json_flag(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            src = ast.dump(node)
            if "add_argument" in src and "'--json'" in src:
                return True
    return False


def static_scan():
    has_rc, no_rc, unparsed = [], [], []
    for path in sorted(glob.glob(os.path.join(TOOLS, "*.py"))):
        nm = os.path.basename(path)
        if nm.startswith("_baseline-"):
            continue
        try:
            tree = ast.parse(open(path, encoding="utf-8").read())
        except SyntaxError:
            continue
        if not has_json_flag(tree):
            continue
        # ★ 第一版我只查 `json.dumps(<字面量>)` 的字典 —— 于是 85 个件落进 "解析不出"，
        #   而其中绝大多数只是 `json.dumps(payload)`（payload 是变量）。
        #   **"解析不出"与"没有 rc"在报表上并排，读者会以为它们是两类事实，其实一类是我看不见。**
        #   ⇒ 改成整文件级：任意字典字面量里有键 `rc`，或任意 `x["rc"] = ...` 赋值 ⇒ 算"有"。
        #   代价明说：这只证明**这个文件里出现过 rc 键**，不证明它进了 --json 的那份 payload；
        #   所以运行期那一层才是判据，静态层只是缩小探测范围。
        ks = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                ks |= keys_of(node)
            elif isinstance(node, ast.Assign):
                for tg in node.targets:
                    if isinstance(tg, ast.Subscript):
                        sl = tg.slice
                        if isinstance(sl, ast.Constant) and sl.value == "rc":
                            ks.add("rc")
        (has_rc if "rc" in ks else no_rc).append(nm)
    return has_rc, no_rc, unparsed


def run_probe(names, timeout=90):
    match, mismatch, unrunnable = [], [], []
    for nm in names:
        path = os.path.join(TOOLS, nm)
        try:
            r = subprocess.run([PY, path, "--json"], capture_output=True, text=True,
                               timeout=timeout, cwd=BASE)
        except Exception as e:
            unrunnable.append({"tool": nm, "why": type(e).__name__})
            continue
        out = (r.stdout or "").strip()
        # 取最后一个顶层 JSON 对象（有的件先打人读行）
        payload = None
        for ln in reversed(out.splitlines()):
            ln = ln.strip()
            if ln.startswith("{"):
                try:
                    payload = json.loads(ln)
                    break
                except Exception:
                    continue
        if not isinstance(payload, dict):
            try:
                payload = json.loads(out)
            except Exception:
                payload = None
        if not isinstance(payload, dict):
            unrunnable.append({"tool": nm, "why": "no-json-in-stdout", "exit": r.returncode})
            continue
        if "rc" not in payload:
            mismatch.append({"tool": nm, "payload_rc": "(absent)", "exit": r.returncode})
            continue
        if payload.get("rc") == r.returncode:
            match.append(nm)
        else:
            mismatch.append({"tool": nm, "payload_rc": payload.get("rc"), "exit": r.returncode})
    return match, mismatch, unrunnable


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-probe", action="store_true", help="只做静态扫描，不真跑")
    ap.add_argument("--probe-timeout", type=int, default=25, help="单件探测超时秒（默认 25）")
    a = ap.parse_args()

    has_rc, no_rc, unparsed = static_scan()
    probe = {"match": [], "mismatch": [], "unrunnable": []}
    if not a.no_probe:
        m, mm, un = run_probe(has_rc, timeout=a.probe_timeout)
        probe = {"match": m, "mismatch": mm, "unrunnable": un}

    payload = {
        "rc": 20 if (no_rc or probe["mismatch"]) else 0,
        "code": "E_JSON_RC_KEY" if (no_rc or probe["mismatch"]) else "OK",
        "domain": "tools/*.py",
        "measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
        "static": {"with_json_flag": len(has_rc) + len(no_rc) + len(unparsed),
                   "has_rc_literal": len(has_rc), "no_rc_literal": len(no_rc),
                   "unparsed": len(unparsed),
                   "no_rc_tools": no_rc, "unparsed_tools": unparsed},
        "runtime": {"probed": len(probe["match"]) + len(probe["mismatch"]) + len(probe["unrunnable"]),
                    "match": len(probe["match"]),
                    "mismatch": len(probe["mismatch"]),
                    "unrunnable": len(probe["unrunnable"]),
                    "mismatch_detail": probe["mismatch"][:20],
                    "unrunnable_detail": probe["unrunnable"][:20],
                    "note": "unrunnable **不算合规**（没测到 ≠ 合规）；本普查只判『rc 键在且与退出码相等』"},
        "limitation": "静态层只证明字面里有 rc 键，不证明取值；两者一致只有运行期那一层能证明。",
    }
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        st = payload["static"]
        print("[json-rc] 带 --json 的件 %d 个｜字面有 rc 键 %d｜**字面没有 %d**｜解析不出 %d"
              % (st["with_json_flag"], st["has_rc_literal"], st["no_rc_literal"], st["unparsed"]))
        if no_rc:
            print("  字面没有 rc：%s" % ", ".join(no_rc))
        if unparsed:
            print("  解析不出（拼接字符串，静态看不见）：%s" % ", ".join(unparsed))
        rt = payload["runtime"]
        print("  运行期：探测 %d｜**一致 %d**｜不一致 %d｜跑不动 %d（跑不动不算合规）"
              % (rt["probed"], rt["match"], rt["mismatch"], rt["unrunnable"]))
        for x in rt["mismatch_detail"]:
            print("    🔴 %s payload.rc=%s $?=%s" % (x["tool"], x["payload_rc"], x["exit"]))
        print("[json-rc] rc=%d code=%s" % (payload["rc"], payload["code"]))
    return payload["rc"]


if __name__ == "__main__":
    sys.exit(main())
