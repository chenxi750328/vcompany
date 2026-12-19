#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据自证 · 第四形态：运行时自指（判据的定义由它自己会执行的动作生成）

2026-12-04 陈正齐 提出该形态（概念成立）：静态看每一格都合规，但"跑一次"就改了"下次跑什么"，
第一次跑永远是对的 ⇒ 比前三形态（写代码时就自指）更难发现。

本判据的机械核法（**不用 git status**）：
  D1 写目标：从用例登记的 cmd 里机械抽取所有写目标（--out/--output/--write/-o/>/>>/tee）
  D2 定义输入：从"定义用例表的工具"源码里机械抽取**读**上下文的路径字面量
  D3 若某用例的写目标 == 某定义输入 ⇒ 红（跑的副作用会改下次的域）
  D4 若某用例写目标落在仓库内（非 /tmp、非 /dev/null）⇒ 红（脏工作区，另案；与 D3 独立）

为什么不用 `git status --porcelain` 非空作判据：本机是共享活工作区，多席每分钟提交，
工作区**恒脏** ⇒ 恒红 ⇒ 没有判据（同一类病：红的状态由世界保证，不由缺陷保证）。

退出：0 = 无运行时自指；1 = 有；2 = 未检（读不到用例表 / 抽不到任何写目标 / 抽不到定义输入）
"""
import argparse
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(ROOT, "data/qa/regression-cases.json")
BUILDERS = ["tools/regression-cases.py"]

WRITE_PAT = re.compile(
    r"(?:--out|--output|--write|--to|-o)\s+([^\s;|&]+)"
    r"|(?<![\d&])>>?\s*([^\s;|&]+)"
    r"|\btee\s+(?:-a\s+)?([^\s;|&]+)")
# 定义输入：源码里所有"像路径的字面量"。**故意取宽**——
# 工具常写成 `X = os.path.join(ROOT, "...")` 再 `json.load(open(X))`，只认 open("字面量") 会漏。
# 取宽的代价是把"输出路径"也当输入：这是正确的保守，因为 --build 会读回自己的产物做合并。
READ_LIT = re.compile(r"[\"']([^\"'\n]*(?:/[^\"'\n]*)+)[\"']")


def norm(p):
    p = (p or "").strip().strip("'\"")
    if not p or p in ("&1", "/dev/null", "&2"):
        return None
    if p.startswith("/tmp") or p.startswith("/dev/"):
        return None
    if p.startswith("$") or p.startswith("<") or p.startswith("-"):
        return None
    if not os.path.splitext(p)[1] and "/" not in p:
        return None            # 像数字/裸词，不是路径
    return os.path.normpath(p if os.path.isabs(p) else os.path.join(ROOT, p))


def write_targets(cmd):
    """返回 (仓库内写目标, 全部写目标原文)。

    ★ 区分"没有写目标"与"写目标全在 /tmp"：后者是**合规**（绿），不是未检。
      2026-12-04 第一版把两者混成 rc=2，等于把"已经修好了"报成"判不出来"。
    """
    inside, raw_all = [], []
    for m in WRITE_PAT.finditer(cmd or ""):
        t = next((g for g in m.groups() if g), None)
        if not t:
            continue
        raw_all.append(t)
        n = norm(t)
        if n:
            inside.append((n, t))
    return inside, raw_all


def read_inputs(src_path):
    try:
        src = open(src_path, encoding="utf-8").read()
    except OSError:
        return []
    seen = []
    for m in READ_LIT.finditer(src):
        lit = m.group(1)
        if "/" not in lit or lit.startswith("http"):
            continue
        n = norm(lit)
        if n and n not in seen:
            seen.append(n)
    return seen


def judge(cases_path=CASES, builders=BUILDERS):
    """返回 (problems, notes, rc)"""
    try:
        d = json.load(open(cases_path, encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        return [], [f"读不到用例表：{e}"], 2
    cases = d.get("cases") or []
    if not cases:
        return [], ["用例表里 0 条用例"], 2

    all_w, n_raw = [], 0
    for c in cases:
        cid = c.get("id") or c.get("sr") or "?"
        inside, raw = write_targets(c.get("cmd") or "")
        n_raw += len(raw)
        for n, r in inside:
            all_w.append((cid, n, r))
    if n_raw == 0:
        return [], ["所有用例的 cmd 里抽不到任何写目标 ⇒ 未检（不是绿）"], 2

    ins = {}
    for b in builders:
        for n in read_inputs(os.path.join(ROOT, b)):
            ins.setdefault(n, []).append(b)
    if not ins:
        return [], [f"从 {builders} 抽不到定义输入 ⇒ 未检（不是绿）"], 2

    problems = []
    for cid, n, raw in all_w:
        if n in ins:
            problems.append(f"D3 运行时自指：用例 {cid} 写 {raw}，而该文件是 {ins[n]} 定义用例表的输入"
                            f" ⇒ 跑一次就改了下次的域")
    for cid, n, raw in all_w:
        if os.path.commonpath([n, ROOT]) == ROOT:
            problems.append(f"D4 用例 {cid} 写仓库内文件 {raw} ⇒ 脏工作区（产出请写 /tmp）")
    notes = [f"D1 写目标 {n_raw} 处，其中落在仓库内 {len(all_w)} 处（其余 /tmp 合规）",
             f"D2 定义输入 {len(ins)} 条",
             f"D3 交叉命中 {len([p for p in problems if p.startswith('D3')])} ｜D4 仓库内写 {len([p for p in problems if p.startswith('D4')])}"]
    return problems, notes, (1 if problems else 0)


def selftest():
    import copy
    import tempfile
    ok = True
    base = json.load(open(CASES, encoding="utf-8"))
    t = tempfile.mkdtemp()

    def run(mut, builders=BUILDERS):
        d = copy.deepcopy(base)
        mut(d)
        p = os.path.join(t, "c.json")
        json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        return judge(p, builders)

    def chk(label, res, want_rc, want_tag=None):
        nonlocal ok
        pr, nt, rc = res
        good = (rc == want_rc) and (want_tag is None or any(want_tag in x for x in pr))
        ok &= good
        print(f"  {'✅' if good else '❌'} {label}｜rc={rc}（期望 {want_rc}）"
              f"{'' if want_tag is None else '｜需含 ' + want_tag}")

    chk("① 现状 ⇒ 无运行时自指（D3 不命中）",
        run(lambda d: None), 0)
    chk("② 注入：用例写目标 = 定义输入 ⇒ 必须红（D3）",
        run(lambda d: d["cases"].append(
            {"id": "REG-FAKE-001", "cmd": "python3 tools/x.py --out docs/ipd/TR2/or-ft-sr-index.json"})),
        1, "D3")
    chk("③ 注入：用例写进仓库内别的文件 ⇒ 必须红（D4）",
        run(lambda d: d["cases"].append(
            {"id": "REG-FAKE-002", "cmd": "python3 tools/x.py --out reports/foo.json"})),
        1, "D4")
    chk("④ 阶2 反证：定义输入抽不到（把 builder 换成不存在的件）⇒ 必须 rc=2 未检，不许绿",
        run(lambda d: None, builders=["tools/__no_such_builder__.py"]), 2)
    print(f"\n结果：{'四向全过' if ok else '有失败项'}")
    return 0 if ok else 3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    pr, nt, rc = judge()
    for n in nt:
        print("  ·", n)
    for p in pr:
        print("  ✗", p)
    print(f"【三格】域 = 用例 {len(json.load(open(CASES, encoding='utf-8')).get('cases') or [])} 条"
          f"｜坏项 = {len(pr)}｜{'未检' if rc == 2 else '已判'}")
    print(f"结论：{'有运行时自指/脏写 ' + str(len(pr)) + ' 处 ⇒ rc=1' if rc == 1 else ('未检 ⇒ rc=2（不许记绿）' if rc == 2 else '无 ⇒ rc=0')}")
    return rc


if __name__ == "__main__":
    sys.exit(main())
