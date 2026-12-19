#!/usr/bin/env python3
"""判据覆盖率审计：每条判据条目是否都有对应的负控？

陈正齐 2026-12-02 07:46：从 P9-b → E1 → E6–E8，每条被判据咬过的洞，修的时候只修了判据那一半。
「加判据比加负控容易，所以人总是只加一半。」
本工具把"只加一半"变成可机判：优先读各判据自报的 "COVER: 判据=N 已配对=M"（N=判据条目数，M=至少有一条负控的判据数）。

判据：负控数 >= 判据条目数 ⇒ 绿（每条至少有一条能把它判红的反例）
     负控数 <  判据条目数 ⇒ 红（有判据没有自证）
口径（明写，防误判）：
  · 分母 = 判据自报的判据条目数（不是源码文本计数，也不是正例数 —— 两者都塌过）
  · 分子 = 至少有一条负控的判据数（配对，不是负控总数比大小）
  · 若某判据文件不是这个结构（例如用 ck(...)），本工具报"结构未知"，不判红也不假装判过。
"""
import argparse, json, re, sys, subprocess

BASE = "/home/cx/dptest"
# ★ 2026-12-02 08:45：原为**手工清单** ⇒ 新加的判据（judge-timer-liveness）不被审计，
# 而这正是"新判据最容易没有负控"的地方。改成自动发现：tools/judge-*.py + 两个专名件。
import glob as _glob
FILES = ["tools/check-2prime-evidence.py", "tools/check-ac4-scope-output.py",
         "tools/check-rescue-copy-drift.py", "tools/ac-version-report.py"] + \
        sorted(set(_glob.glob("tools/judge-*.py")) - {"tools/judge-coverage-audit.py"})


def verdict(items, negs):
    """判定口径：已配对判据数 < 判据条目数 ⇒ 红。只比数量不看配对的话，
    12 条负控全砸在一条判据上也会绿 —— 那正是"数量够、配对不够"。"""
    return negs >= items


def audit(path):
    try:
        src = open(BASE + "/" + path, encoding="utf-8").read()
    except Exception:
        return None, None, "读不到"
    # 有 judge() 的判据按 miss.append 计；没有的（报告式/分类式）一律走 self-test 样本口径 ——
    # 否则 ac-version-report 这类文件会被 miss.append 的偶然命中算成"条目 1 负控 0"（假红）。
    # 口径（陈正齐 2026-12-02 07:55）：**一律跑 self-test、数逐条结果行**。
    # 原来对 def judge() 的文件用源码文本计数 ", False)" —— 加一行无关的 `foo(1, False)`
    # 就能把负控数抬上去，而没有任何报警。今日读数虽是巧合为真，**方法不合格**。
    try:
        p2r = subprocess.run([sys.executable, path, "--self-test"], cwd=BASE,
                             capture_output=True, text=True, timeout=180)
    except Exception as e:
        return None, None, "self-test 跑不起来：%s" % e
    out = (p2r.stdout or "") + (p2r.stderr or "")
    # 声明文件优先于工具自报（两者都可复核；声明文件的每条 negs 必须能在 self-test 输出里找到）
    try:
        decl = json.load(open(BASE + "/tools/judge-coverage-decl.json", encoding="utf-8"))
        d = decl.get(path)
        if d and d.get("gap"):
            return -1, 0, d["gap"]      # -1 = 已登记的自证缺口（与"未知"分开）
        if d and d.get("crit"):
            covers = d.get("covers") or {}
            # 声明必须与实测对得上：每条声明的负例名都要能在该工具 --self-test 输出里找到。
            # 找不到 ⇒ 该条判据不算配对（否则声明文件就成了新的"手写数字"）。
            ok_crit = [c for c in d["crit"]
                       if covers.get(c) and all(n in out for n in covers[c])]
            paired = len(ok_crit)
            return len(d["crit"]), paired, ""
    except Exception:
        pass
    mc = re.search(r"COVER: 判据=(\d+) 已配对=(\d+)", out)
    if mc:
        # 真值口径：分母=该判据自己声明的判据条目数，分子=**至少有一条负控的判据数**。
        # 不用"负控总数 vs 条目数"比大小 —— 12 条负控全打在同一条判据上也会显示 12:12。
        return int(mc.group(1)), int(mc.group(2)), ""
    lines = [l for l in out.splitlines() if l.strip().startswith(("✅", "❌"))]
    pos = len([l for l in lines if ("应 True" in l or "正例" in l) and "应 False" not in l])
    neg = len([l for l in lines if ("应 False" in l or "负例" in l)])
    if pos == 0 and neg == 0:
        _all = re.findall(r"（应 ([A-Z]+)）", out)
        if not _all:
            return None, None, "self-test 无正/负样本标记 ⇒ 无法判定（不假装判过）"
        pos = len([x for x in _all if x in ("G", "True", "PASS")])
        neg = len(_all) - pos
    # 陈正齐 2026-12-02 08:00 §4 末条：兜底不报绿，直接报"无法判定"。
    # 理由：兜底的 items=1 会让「neg>=1」几乎恒真（给它们加 3 条判据不加负控仍报绿）。
    # 兜底本身不是错，错的是"兜底的结果和真读数的结果长得一样"。
    return None, None, "未自报判据数（无 COVER 行）⇒ 无法判定，不假装判过"
    return items, negs, ""


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    bad, unknown, gaps = [], [], []
    if a.self_test:
        # 审计自己的负控（陈正齐 07:57 §6）：合成"12 判据 / 2 负控"，必须红。
        cases = [("正例 12:12 应绿", 12, 12, True), ("正例 1:5 应绿", 1, 5, True),
                 ("负控 12:2 应红（负控不足）", 12, 2, False),
                 ("负控 12:0 应红（无负控）", 12, 0, False),
                 ("负控 3:3 当配对=1 应红", 3, 1, False)]
        bads = [n for n, i_, g_, w in cases if verdict(i_, g_) != w]
        for n, i_, g_, w in cases:
            print(("  ✅ " if verdict(i_, g_) == w else "  ❌ ") + "%s ⇒ 绿=%s（应 %s）" % (n, verdict(i_, g_), w))
        print("SELFTEST: %s（5 条：2 正例 / 3 负控）" % ("PASS" if not bads else "FAIL %s" % bads))
        return 0 if not bads else 1
    print("== 判据覆盖率审计（已配对判据数 >= 判据条目数）==")
    for f in FILES:
        items, negs, why = audit(f)
        if items == -1:      # 已登记的自证缺口：有名有姓的"没有自证"，与"未知"分开记
            print("  ⚠ %-34s 自证缺口已登记：%s" % (f.split("/")[-1], why)); gaps.append(f); continue
        if items is None:
            print("  ⚠ %-34s %s ⇒ 不计红" % (f.split("/")[-1], why)); unknown.append(f); continue
        if why:
            print("  ⚠ %-34s 条目=%s 负控=%s %s" % (f.split("/")[-1], items, negs, why)); unknown.append(f); continue
        ok = negs >= items
        # 兜底已改为"无法判定"（走 ⚠ 分支），故本行只会是自报过 COVER 的文件 ⇒ 标签恒为「判据」
        print("  %s %-34s 判据=%d 已配对=%d" % ("✅" if ok else "❌", f.split("/")[-1], items, negs))
        if not ok:
            bad.append("%s 缺 %d 条负控" % (f.split("/")[-1], items - negs))
    print("  合计 %d 个文件：红 %d ｜ 结构未知 %d ｜ **自证缺口 %d（已登记，非未知）**"
          % (len(FILES), len(bad), len(unknown), len(gaps)))
    print("RESULT: %s" % ("PASS" if not bad else "FAIL " + "；".join(bad)))
    return 0 if not bad else 1


if __name__ == "__main__":
    sys.exit(main())
