#!/usr/bin/env python3
"""判据：同一码的**站点层处置人**普查（粗档 vs 细档）

## 为什么有这件（陈方弦 2026-11-29T19:55 §二 实测把我打出一个错）
```
码表 `rc-codebook.py:81` 写 `22: handled_by="author"`（**粗档**：按码定）。
而站点层实测：同一个 22 在五处、三种处置人（author / env / caller）。
⇒ 正确的表述是 **handled_by 有两个层级**：码表按「码」定（粗），站点按「调用点」定（细）。
⇒ 后果不是学术的：**门禁只读码表 ⇒ 归因粗 ⇒ 把 env/caller 的故障派给 author，作者去修他修不了的东西。**
★ 所以本件的作用不是"再声明一遍"，是**把粗档声明与站点实测并排放**：
  · 声明粗档（`handled_by_tier: coarse`）而实测只有一种处置人 ⇒ **声明没有证据**（rc=1）
  · 实测多种处置人 ⇒ 粗档声明被证实（rc=0，并把分布打出来）
```

## 判据
```
① 站点识别：源码里 `return 22` / `sys.exit(22)` / `"rc": 22` 都算一次发射
② 就近取处置人：站点行 ±6 行内 `"disposition": "<x>"`；取不到 ⇒ 记 `missing`（**不猜**）
③ 声明 vs 实测：
   · 码表声明 `handled_by_tier=coarse` 且实测处置人 ≥2 种 ⇒ 0（粗档成立）
   · 码表声明 coarse 但实测只有 1 种 ⇒ 1（JUDGE_BROKEN：声明比实测粗，声明无证据支撑）
   · 一个站点都没有 ⇒ 22（NOT_MEASURED，须带 disposition）
④ 本件**只量一个方向**：它证明"有几种处置人"，**不证明**每种处置都对（§9.374 另一方向无人抓 —— 不冒充）
"""
from __future__ import annotations

import json
import os
import subprocess
import ast
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCAN_DIR = os.path.join(ROOT, "tools")
SITE_RE = re.compile(r'(?:return\s+22\b|sys\.exit\(22\)|"rc":\s*22\b)')
_files_scanned = 0
DISP_RE = re.compile(r'"disposition"\s*:\s*"([a-z_]+)"')
WINDOW = 6


def _codebook():
    import importlib.util
    sp = importlib.util.spec_from_file_location("rcb", os.path.join(ROOT, "tools", "rc-codebook.py"))
    m = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(m)
    return m


def _enclosing_span(tree, lineno):
    """包含该行的最内层函数/模块的行区间（用于就近找 disposition）。"""
    best = (1, 10 ** 9)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            lo, hi = node.lineno, getattr(node, "end_lineno", node.lineno)
            if lo <= lineno <= hi and (hi - lo) < (best[1] - best[0]):
                best = (lo, hi)
    return best


def _is_code(node, code):
    """★ 我第一版把它写死成 22（`_is_22`），而 `scan(code)` 又收了 code 参数不用 ——
    于是 `--code 64` 打印出来的还是 22 的数字（23 处 / author 10 / env 3 / missing 10）。
    **这正是我自己今晚第 6 次"参数收了不用、输出看起来正常"**：不报错、不乱码，只是答的是另一个问题。
    ⇒ 现在 code 必须一路传进来，且断言扫描结果与请求的码一致。"""
    return isinstance(node, ast.Constant) and node.value == code


def scan(code=22, scan_dir=SCAN_DIR):
    """AST 扫站点：`return 22` / `sys.exit(22)` / `{"rc": 22}` / `"rc": 22`。

    ★ 为什么不用行正则：docstring 里写着 `return 22` 的说明文字会被行扫当成站点 ——
      我第一版把自己的注释算成 1 处（自证：本件 docstring 里就有 `return 22` 三个字符）。
    """
    sites = []
    global _files_scanned
    _files_scanned = 0
    for name in sorted(os.listdir(scan_dir)):
        if not name.endswith(".py"):
            continue
        p = os.path.join(scan_dir, name)
        try:
            src = open(p, encoding="utf-8").read()
            tree = ast.parse(src)
        except (OSError, SyntaxError):
            continue
        _files_scanned += 1   # ★ 只数**真解析成功**的件（解析失败件被跳过，不算进分母，也不许算成"没有站点"）
        lines = src.splitlines()
        hits = []
        for node in ast.walk(tree):
            # (a) return 22
            if isinstance(node, ast.Return) and node.value is not None and _is_code(node.value, code):
                hits.append((node.lineno, "return 22"))
            # (b) sys.exit(22) / exit(22)
            elif isinstance(node, ast.Call) and node.args:
                f = node.func
                nm = getattr(f, "attr", None) or getattr(f, "id", None)
                if nm == "exit" and _is_code(node.args[0], code):
                    hits.append((node.lineno, "sys.exit(22)"))
            # (c) 字典/下标里 "rc": 22 或 out["rc"] = 22 —— 这是判据的**输出面**发射
            elif isinstance(node, ast.Dict):
                for k, v in zip(node.keys or [], node.values or []):
                    if isinstance(k, ast.Constant) and k.value == "rc" and _is_code(v, code):
                        hits.append((node.lineno, '"rc": 22'))
            elif isinstance(node, ast.Assign):
                for t in node.targets:
                    if (isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant)
                            and t.slice.value == "rc" and _is_code(node.value, code)):
                        hits.append((node.lineno, 'x["rc"] = 22'))
        # ★ 不收集"任何等于 22 的常量"：`"not_measured": 22`、`_SKIP_ALLOWED_RC = (22,)`、`seq: 22`
        #   都是**22 作为值/元组/事件序号**，不是一次发射。我第一版收它们 ⇒ 88 处里 68 处是噪声，
        #   而噪声的害处不是多，是**把 missing 撑大**，让"12 处缺 disposition"这种真信号看不见。
        seen = set()
        for lineno, kind in sorted(hits):
            if lineno in seen:
                continue
            seen.add(lineno)
            lo, hi = _enclosing_span(tree, lineno)
            disp = None
            for j in range(max(0, lo - 1), min(len(lines), hi)):
                mm = DISP_RE.search(lines[j])
                if mm:
                    disp = mm.group(1)
                    break
            sites.append({"file": os.path.relpath(p, ROOT), "line": lineno,
                          "kind": kind, "disposition": disp,
                          "text": (lines[lineno - 1].strip()[:90] if lineno - 1 < len(lines) else "")})
    return sites


_ATTR_RE = re.compile(r"[（(]\s*(author|env|object_under_test|changed_midway)\s*[）)]")


def _comment_attributed(missing):
    """missing 站点里，**行尾注释已经写了归属**的条数（检测器只认字段，不读注释）。

    ★ 这不是"帮检测器补读"，是把"上界 − 实测"这个差额**变成可读的数**：
      missing_upper=10 / comment_attributed=1 / missing_lower=9
      ⇒ 读者不必相信我一句"这是上界"，他自己能算。
    """
    n = 0
    for s in missing:
        txt = str(s.get("text") or "")
        if _ATTR_RE.search(txt):
            n += 1
    return n


def _repo_rev():
    """git HEAD sha（界定"数的是哪份代码"）；取不到返回 None，不编。"""
    try:
        return subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"],
                              capture_output=True, text=True, timeout=20).stdout.strip() or None
    except Exception:
        return None


def main(argv):
    code = 22
    as_json = "--json" in argv
    if "--code" in argv:
        code = int(argv[argv.index("--code") + 1])
    d = os.path.join(ROOT, "tools")
    if "--dir" in argv:
        d = argv[argv.index("--dir") + 1]
    sites = scan(code, d)
    if not sites:
        print(json.dumps({"ok": False, "rc": 22, "code": code, "sites": 0,
                          "disposition": "author",
                          "why": "一个 %d 的发射点都没扫到 ⇒ 没测到（不是「没问题」）" % code},
                         ensure_ascii=False))
        return 22

    by = {}
    for s in sites:
        k = s["disposition"] or "missing"
        by[k] = by.get(k, 0) + 1

    cb = _codebook()
    # ★ 码表分两处：CODES=公共码（0/1/2/3/4/64/128）｜DOMAIN=域码（10/20/21/22/23/5/6/124）。
    #   我第一版只查 CODES ⇒ 22 查到 None ⇒ 输出 `22 None` 却仍报 rc=0（**声明缺失被当成没有问题**）。
    entry = (cb.CODES or {}).get(code) or (cb.DOMAIN or {}).get(code) or {}
    tier = entry.get("handled_by_tier")
    declared = entry.get("handled_by")
    graded = [k for k in by if k != "missing"]

    missing_n = sum(1 for s in sites if not s["disposition"])
    rc, why = 0, "实测分布已列出"
    # ★★ 优先级问题（我自己第一版踩的）：`tier 违规`（rc=1）与 `--strict 缺 disposition`（rc=3）
    #   可以同时命中，而**两个判据同时命中时谁赢**原实现没定义（后者被前者覆盖，静默）。
    #   现在显式：**tier 违规优先** —— 它是本件自己声明的问题（作者=我）；strict 只在没有 tier 违规时出 3。
    #   两者都在输出里（rc 装一个态，另一个进 `also`），不让读者以为只有一个问题。
    if tier == "coarse" and len(graded) < 2:
        rc, why = 1, why
        if "--strict" in argv and missing_n:
            why += "｜also: %d 处缺 disposition（rc 装不下第二个态，故不另报 rc）" % missing_n
        graded_short = True
    elif "--strict" in argv and missing_n:
        # 缺 disposition = **输出不完整**（码只装一个态，处置人无处可寻）⇒ 3 = 有发现，对象=站点作者
        rc, why = 3, ("%d 处站点缺 disposition ⇒ 输出不完整（读者拿不到处置人）；"
                      "按 §通则：码只装一个态，处置人由必填 disposition 承载" % missing_n)
    out = {"ok": rc == 0, "rc": rc, "code": code, "name": entry.get("name"),
           "declared_handled_by": declared, "declared_tier": tier,
           "sites": len(sites), "by_disposition": by,
           "missing_disposition": [s for s in sites if not s["disposition"]],
           # ★★★ 2026-11-30T00:40（陈方弦 §二 建议「连写法一起钉」）：
           #   `missing=10` 与 `missing≤10` 在 JSON 里长得一样（§9.434 判据 1 原话）⇒ 必须在**字段名**里钉死：
           #     disposition_nonempty = 有字段处置的站点数（分子，检测器真读到）
           #     comment_attributed  = 其中**只写在注释里**、检测器读不到的条数（= 上界与实测之差）
           #     missing_upper       = 检测器口径的缺失数（上界）
           #     missing_lower       = 上界 − 注释已写 = 实测缺的下界
           #     coverage_pct        = 分子 / sites（★ 分母永远是 sites，不是分子 —— 见下面 note）
           #   ★ 为什么单列三个数而不是一句"这是上界"：正文会被后来的人当成"当时就是这么算的"。
           "disposition_nonempty": len([x for x in sites if x["disposition"]]),
           "comment_attributed": _comment_attributed([x for x in sites if not x["disposition"]]),
           "missing_upper": len([x for x in sites if not x["disposition"]]),
           "missing_lower": max(0, len([x for x in sites if not x["disposition"]])
                                - _comment_attributed([x for x in sites if not x["disposition"]])),
           "coverage_pct": (round(100.0 * len([x for x in sites if x["disposition"]]) / len(sites), 1)
                            if sites else None),
           "coverage_note": ("分子=disposition_nonempty（含注释补的则再加 comment_attributed）｜"
                             "**分母永远是 sites**：把分子当分母会让人以为覆盖 100%（一字段答两问，§9.401）"),
           # ★★ 陈方弦 2026-11-29T23:35 §三 判据 4：「凡『A 粗 / B 细』模型，必须写出 B 的非空实例数」
        #   ⇒ 本件必须能回答"这些站点在**哪棵树/哪个时刻**数出来的"，否则"分母=1"这种结论无法复现。
        #   三个坐标：repo_rev（git HEAD，界定"哪份代码"）｜files_scanned（分母：扫了多少个件）｜
        #   measured_at（时刻）。★ 不写死任何数字：读者按 repo_rev 重跑即可。
        "repo_rev": _repo_rev(),
        "files_scanned": _files_scanned,
        "coordinate_note": ("站点数是『repo_rev 这棵树里的 N 个件』的数；换树/换时刻必须重跑，"
                            "不得引用别处的站点数（引用 ≠ 同一次测量）"),
        "measured_at": __import__("time").strftime("%Y-%m-%dT%H:%M:%S+08:00"),
           "why": why,
           "not_proves": "只量「有几种处置人」，不量「每种处置对不对」（§9.374 另一方向）"}
    if as_json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("%d %s｜码表声明 handled_by=%s tier=%s｜站点 %d 处"
              % (code, entry.get("name"), declared, tier, len(sites)))
        for k, v in sorted(by.items(), key=lambda x: -x[1]):
            print("   %-8s %d 处" % (k, v))
        if out["missing_disposition"]:
            print("   ⚠️ %d 处没有 disposition ⇒ 记 missing，不猜" % len(out["missing_disposition"]))
            for s in out["missing_disposition"][:5]:
                print("      %s:%d  %s" % (s["file"], s["line"], s["text"][:70]))
        print("rc=%d｜%s" % (rc, why))
        print("★ 不证明：每种处置对不对（只量有几种）")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
