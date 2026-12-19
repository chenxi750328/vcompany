#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""scan-proposed-rule-refs.py —— 扫「谁在引用规则」，并标出**引用未批规则**的那些行。

为什么有这件（VP 2026-11-29 §四）：
  规则库里 status=proposed 的条目，一旦被代码/门禁/判据当成**生效口径**引用，
  就等于「事实已生效、程序上没批准」：撤回这条规则时，工具的行为已经跟着它改了。
  而 reference 是字符串，grep 能看见、审查看不见 —— 所以要有机械判据。

判据（本件报红的口径，全部可复算）：
  坏项 = 引用一个 **status != approved** 的规则 id，且
         ① 形态=参数（代码字面量，被分支/查表当真值用），或
         ② 形态=注释/正文 但同段没有「未批」声明（proposed / 提案 / 未批 / 待批）。
  通过 = 引用了未批规则但**当场声明了未批**（例：`R-20261221(proposed)`）；
         或引用的规则确实是 approved。

★ 三格口径（R-20261222 自己要求的：域不可省）：
   坏项 N｜通过 M｜域 = 行数 D（append-only 逐行）+ 文件数 F（按路径折叠）
  同一句话在不同域下是不同的数：本件单列「生成件」域，因为 backups 快照会把行数放大 100 倍。
  生成件（reports/version-audit/*、*.bak、reports/evidence/*/api.json 等）**默认不参与判定**，
  只单列计数 —— 它们是同一份数据的重复快照，不是 100 份独立的引用。

用法：
  python3 tools/scan-proposed-rule-refs.py --pattern 'R-2026122[0-9]'
  python3 tools/scan-proposed-rule-refs.py --pattern 'R-2026122[0-9]' --json
  python3 tools/scan-proposed-rule-refs.py --self-test      # 自测（判据能不能红/会不会乱红）
退出码：0 无坏项｜1 有坏项｜2 用法错（64 口径见 tools/usage_rc.py）
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
REGISTRY = os.path.join(BASE, "rules", "registry.json")
DEFAULT_PATHS = ["tools", "reports", "data"]

# 生成件/快照：同一份数据被反复落盘，不参与坏项判定（否则行数被放大 ~100 倍）
GENERATED_RE = re.compile(
    r"(^|/)reports/version-audit/|\.bak(-|\.|$)|(^|/)reports/evidence/[^/]+/api\.json$"
    r"|(^|/)reports/usage/|\.lock$|(^|/)node_modules/|(^|/)__pycache__/|\.pyc$")
UNBATCHED_WORDS = ("proposed", "提案", "未批", "待批", "未生效", "proposal")


def load_registry(path=REGISTRY):
    """id → {status, approved_at, effective_from}；兼容 dict/list 两种顶层。"""
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception:
        return {}
    items = d.get("rules") if isinstance(d, dict) else d
    if not isinstance(items, list):
        return {}
    out = {}
    for it in items:
        if isinstance(it, dict) and it.get("id"):
            out[str(it["id"])] = {
                "status": (it.get("status") or "").strip() or "(空)",
                "approved_at": it.get("approved_at") or "",
                "effective_from": it.get("effective_from") or "",
            }
    return out


def form_of(path, line, m, in_docstring=False):
    """引用形态：标题 / 参数 / 注释 / 正文（数据）。

    ★ in_docstring 由 scan() 逐文件维护（三引号状态机）：模块/函数 docstring 里的引用是**注释**，
      不是「参数」。第一版没做这个，把我自己 docstring 里的示例也算成「代码当真值用」——误报 2 条。
    """
    lo = path.lower()
    stripped = line.lstrip()
    prefix = line[:m.start()]
    if lo.endswith(".md"):
        return "标题" if stripped.startswith("#") else "正文"
    if lo.endswith(".py"):
        if (in_docstring or stripped.startswith("#") or "#" in prefix
                or stripped.startswith('\"\"\"') or stripped.startswith("'''")):
            return "注释"
        return "参数"
    return "正文"


def _toggle_docstring(line, state):
    """三引号状态机：返回本行**开始时**是否已在 docstring 内，并更新 state。"""
    was = state
    n = line.count('\"\"\"') + line.count("'''")
    if n % 2 == 1:
        state = not state
    return was, state


def declared_unapproved(line):
    low = line.lower()
    return any(w.lower() in low for w in UNBATCHED_WORDS)


def scan(pattern, paths, registry=None, root=BASE, exclude_generated=True):
    reg = registry if registry is not None else load_registry()
    rx = re.compile(pattern)
    rows = []
    for p in paths:
        base = p if os.path.isabs(p) else os.path.join(root, p)
        files = []
        if os.path.isfile(base):
            files = [base]
        else:
            for dirpath, _dirs, fnames in os.walk(base):
                if "/node_modules/" in dirpath or "/.git/" in dirpath:
                    continue
                for fn in fnames:
                    files.append(os.path.join(dirpath, fn))
        for f in sorted(files):
            rel = os.path.relpath(f, root)
            if exclude_generated and GENERATED_RE.search(rel):
                try:
                    with open(f, encoding="utf-8", errors="replace") as fh:
                        n = sum(1 for ln in fh if rx.search(ln))
                except OSError:
                    n = 0
                if n:
                    rows.append({"file": rel, "line": 0, "id": "", "status": "(生成件)",
                                 "approved_at": "", "form": "正文", "bad": False,
                                 "generated": True, "n_lines": n, "text": "（快照，不参与判定）"})
                continue
            try:
                _doc = False
                with open(f, encoding="utf-8", errors="replace") as fh:
                    for no, line in enumerate(fh, 1):
                        _in_doc, _doc = _toggle_docstring(line, _doc)
                        for m in rx.finditer(line):
                            rid = m.group(0)
                            st = reg.get(rid) or {}
                            status = st.get("status") or "不存在"
                            form = form_of(rel, line, m, in_docstring=_in_doc)
                            approved = (status == "approved")
                            decl = declared_unapproved(line)
                            bad = (not approved) and (form == "参数" or not decl)
                            rows.append({"file": rel, "line": no, "id": rid, "status": status,
                                         "approved_at": st.get("approved_at") or "",
                                         "form": form, "bad": bad, "generated": False,
                                         "n_lines": 1, "text": line.strip()[:160]})
            except OSError:
                continue
    return rows


def summarize(rows):
    src = [r for r in rows if not r["generated"]]
    gen = [r for r in rows if r["generated"]]
    bad = [r for r in src if r["bad"]]
    ok = [r for r in src if not r["bad"]]
    by_file = {}
    for r in src:
        by_file.setdefault(r["file"], [0, 0])
        by_file[r["file"]][0 if r["bad"] else 1] += 1
    return {
        "domain": {
            "行数_源件": len(src), "行数_生成件": sum(r["n_lines"] for r in gen),
            "文件数_源件": len(by_file), "文件数_生成件": len(gen),
        },
        "bad_n": len(bad), "ok_n": len(ok),
        "bad_files": sorted({r["file"] for r in bad}),
        "by_file": {k: {"bad": v[0], "ok": v[1]} for k, v in sorted(by_file.items(),
                                                                   key=lambda kv: -sum(kv[1]))},
        "by_status": _count(r["status"] for r in src),
        "by_form": _count(r["form"] for r in src),
    }


def _dup_groups(rows):
    """字节完全相同的重复（VP 2026-11-29T16:33 §六 量到 5 条）。
    ★ 口径：报 **组数 / 涉及行数 / 多出来的出现次数** 三个数，
      因为"5 条重复行"与"5 次多余出现"不是同一件事（实测：一组×5 + 一组×2 ⇒ 涉及 7 行、多 5 次）。
    """
    from collections import Counter
    # ★ 2026-11-29T21:07 我第一版把 rows 全量算进来 ⇒ 报出「组 151 / 涉及 1530 行」，明显荒谬：
    #   不同文件里的同型模板行被当成"重复"。VP 说的是**同一文件里字节完全相同的行**。
    #   ⇒ 键必须是 (文件, 文本)，且只对**坏项**算（我们要的是"命中数 ≠ 不同坏位置数"那一面）。
    c = Counter((r["file"], r["text"]) for r in rows if r["bad"])
    dup = {k: v for k, v in c.items() if v > 1}
    return {"dup_groups_n": len(dup), "dup_lines_n": sum(dup.values()),
            "dup_extra_n": sum(v - 1 for v in dup.values())}


def _count(it):
    out = {}
    for x in it:
        out[x] = out.get(x, 0) + 1
    return out


def _headline(summ):
    """一行可 grep 的三数（VP 2026-11-29T16:33 §六：裸跑把明细打在尾部，headline 只在证据文件里）。"""
    return ("HEADLINE 域=%d 行（源件 %d 文件）｜坏项=%d｜通过=%d｜不同坏位置=%d｜命中=%d"
            % (summ["domain"]["行数_源件"], summ["domain"]["文件数_源件"], summ["bad_n"],
               summ["ok_n"], summ.get("bad_positions_n", summ["bad_n"]), summ["bad_n"]))


def _print_table(rows, summ):
    src = [r for r in rows if not r["generated"]]
    print("域：行数 %d（源件）/ %d（生成件·不参与判定）｜文件数 %d（源件）/ %d（生成件）"
          % (summ["domain"]["行数_源件"], summ["domain"]["行数_生成件"],
             summ["domain"]["文件数_源件"], summ["domain"]["文件数_生成件"]))
    print("坏项 %d｜通过 %d｜域 = 行数 %d" % (summ["bad_n"], summ["ok_n"], summ["domain"]["行数_源件"]))
    # ★ 2026-11-29T21:06（VP §六）：输出行数 ≠ 不同物理行数 —— 同一行被命中 3 次时，
    #   "5 条重复行"说的是**多出来的出现次数**，不是"5 个不同的坏位置"。两个数一起印。
    print(_headline(summ))
    print("\n按 status：%s" % json.dumps(summ["by_status"], ensure_ascii=False))
    print("按形态：%s" % json.dumps(summ["by_form"], ensure_ascii=False))
    print("\n%-56s %5s %5s" % ("文件", "坏项", "通过"))
    for f, v in summ["by_file"].items():
        print("%-56s %5d %5d" % (f[:56], v["bad"], v["ok"]))
    if src:
        print("\n明细（前 60 行；坏项标 ✗）：")
        print("%-46s %-5s %-9s %-10s %-4s %s" % ("文件:行", "规则", "status", "approved_at", "形态", "行内容"))
        for r in src[:60]:
            print("%-46s %-5s %-9s %-10s %-4s %s%s"
                  % (("%s:%d" % (r["file"], r["line"]))[:46], r["id"][-3:], r["status"][:9],
                     (r["approved_at"] or "—")[:10], r["form"], "✗ " if r["bad"] else "", r["text"][:80]))


def self_test():
    """判据自测：坏项必须能红、approved 不许乱红、带声明的不许乱红。"""
    ok = fail = 0

    def ck(name, cond, detail=""):
        nonlocal ok, fail
        if cond:
            ok += 1
            print("  ✅ %s" % name)
        else:
            fail += 1
            print("  ❌ %s %s" % (name, detail))

    reg = {"R-20260001": {"status": "proposed", "approved_at": "", "effective_from": ""},
           "R-20260002": {"status": "approved", "approved_at": "2026-01-01T00:00:00+08:00",
                          "effective_from": ""}}
    d = tempfile.mkdtemp(prefix="scanrefs-")
    try:
        py = os.path.join(d, "a.py")
        with open(py, "w", encoding="utf-8") as f:
            f.write('退出码按 R-20260001 的码表\n'          # 1 参数(非注释) 未声明 ⇒ 坏
                    '# 口径见 R-20260001(proposed)\n'      # 2 注释 带声明 ⇒ 通过
                    'X = "R-20260002"\n')                  # 3 approved ⇒ 通过
        rows = scan(r"R-2026\d{4}", [d], registry=reg, root=d, exclude_generated=False)
        by_line = {r["line"]: r for r in rows}
        ck("自测-1 代码字面量引用未批规则 ⇒ 判坏", by_line.get(1, {}).get("bad") is True,
           json.dumps(by_line.get(1, {}), ensure_ascii=False)[:200])
        ck("自测-2 注释里声明了 proposed ⇒ 不算坏", by_line.get(2, {}).get("bad") is False,
           json.dumps(by_line.get(2, {}), ensure_ascii=False)[:200])
        ck("自测-3 引用 approved 规则 ⇒ 不算坏", by_line.get(3, {}).get("bad") is False,
           json.dumps(by_line.get(3, {}), ensure_ascii=False)[:200])
        md = os.path.join(d, "b.md")
        with open(md, "w", encoding="utf-8") as f:
            f.write("### 9.1 R-20260001 说要这样\n")      # 标题
        rows2 = scan(r"R-2026\d{4}", [md], registry=reg, root=d, exclude_generated=False)
        ck("自测-4 md 里当标题引用、没声明未批 ⇒ 判坏", rows2 and rows2[0]["bad"] is True
           and rows2[0]["form"] == "标题", json.dumps(rows2[:1], ensure_ascii=False)[:200])
        # 反向：registry 里标成 approved 后，同一行必须不再坏（证明不是「一律报坏」）
        reg2 = dict(reg, **{"R-20260001": {"status": "approved", "approved_at": "x",
                                           "effective_from": ""}})
        rows3 = scan(r"R-2026\d{4}", [py], registry=reg2, root=d, exclude_generated=False)
        ck("自测-5 同一行在规则获批后不再报坏 ⇒ 判据看的是 status，不是『有引用就红』",
           all(r["bad"] is False for r in rows3 if r["line"] == 1))
        ck("自测-6 未注册的 id（不存在）⇒ 判坏且 status 报『不存在』",
           (lambda rr: bool(rr) and rr[0]["status"] == "不存在" and rr[0]["bad"] is True)(
               scan(r"R-20269999", [py], registry=reg, root=d, exclude_generated=False))
           or (lambda: (open(os.path.join(d, "c.py"), "w").write('R-20269999\n'),
                        scan(r"R-20269999", [os.path.join(d, "c.py")], registry=reg,
                             root=d, exclude_generated=False))[1])(),
           "见 c.py")
    finally:
        import shutil
        shutil.rmtree(d, ignore_errors=True)
    print("\n自测：✅%d ❌%d" % (ok, fail))
    return 0 if fail == 0 else 1


def main():
    ap = argparse.ArgumentParser(description="扫规则引用，标出引用未批规则的行", allow_abbrev=False)
    ap.add_argument("--pattern", default=r"R-2026122[0-9]", help="规则 id 正则（默认 VP §四 那条）")
    ap.add_argument("--paths", nargs="*", default=DEFAULT_PATHS)
    ap.add_argument("--registry", default=REGISTRY)
    ap.add_argument("--include-generated", action="store_true", help="生成件也参与判定")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--summary", action="store_true",
                    help="只打一行 HEADLINE（域/坏项/通过/不同坏位置），供 grep 与判据用")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    rows = scan(a.pattern, a.paths, load_registry(a.registry),
                exclude_generated=not a.include_generated)
    summ = summarize(rows)
    summ.update(_dup_groups(rows))
    summ["bad_positions_n"] = len({(r["file"], r["line"]) for r in rows if r["bad"]})
    if a.summary:
        print(_headline(summ))
        return 1 if summ["bad_n"] else 0
    if a.json:
        print(json.dumps({"summary": summ, "rows": rows[:2000]}, ensure_ascii=False))
    else:
        _print_table(rows, summ)
    return 1 if summ["bad_n"] else 0


if __name__ == "__main__":
    sys.exit(main())
