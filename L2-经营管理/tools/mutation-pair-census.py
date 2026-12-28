#!/usr/bin/env python3
"""变异成对取证：每支变异的**失败断言号**（不只 rc）—— 给复核人签"红是因为那个变异"用。

★ 起因（arch 2026-11-29T02:16 §五）：
  「我要的输入只有一样：每支变异的**失败断言号**（现在只带 rc）。
   拿到后我跑两次：① 全原串 ⇒ 断言应全绿 ② 全套变异（13）⇒ 每支红的断言号应恰等于你登记的那个集合。
   签的形状：`13 对 (before 全绿, after 恰红那几条) + 逐支断言号`，n=13；漏一对照样报"未签"。」
  ★ 他同时纠正成本口径：**成对证据的成本不是"对数 × 2"，而是"两种状态各跑一次"** ——
    把成对理解成"逐对跑两次"，会让一件两次就能完成的事变成二十六次。

本件只做一件事：把"哪几条断言红了"变成**可复核的名单**，而不是一段人类摘要。
退出码：0 全部可读｜3 有变异"读了但读不出断言号"（名单不完整 ⇒ 复核人无法签）｜64 用法错
"""
import argparse
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TARGET = os.path.join(ROOT, "tools", "commit-proof.py")


def mutation_names():
    """从目标件的 MUTATIONS 表里取名单（**生成，不回忆**）。"""
    src = open(TARGET, encoding="utf-8").read()
    a = src.index("MUTATIONS = {")
    b = src.index("\n}\n", a)
    import ast
    tree = ast.parse(src[a:b + 3])
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            return [k.value for k in node.keys if isinstance(k, ast.Constant)]
    return []


def failed_labels(out):
    """从子进程输出里取失败断言号：`  ❌ §二-a …` ⇒ `§二-a`（**行首锚定**，防"引用哨兵"式假命中）。"""
    labels = []
    for line in out.splitlines():
        s = line.strip()
        if not s.startswith("❌"):
            continue
        body = s[1:].strip()
        if not body:
            continue
        labels.append(body.split("：")[0].split()[0])
    return labels


def failed_codes(out):
    """有些红是以 **code** 表达的（`E_COUNT_DIVERGENCE` / `E_WITNESS_MISMATCH`），不落在断言行上。

    ★ 自捕（02:44）：只抓 `❌` 行 ⇒ 13 支里有 3 支"读不到断言号"。
      不是它们没红，是**同一个判据的失败有两种表达**（断言行 / 机器码）。
      ⇒ 名单必须两栏：`failed`（断言号）+ `codes`（机器码）；缺一栏就等于"这一支没有证据"。
    """
    import re
    return sorted(set(re.findall(r"code=(E_[A-Z_]+)", out)))


def expect_green():
    """目标件里声明"本来就该绿"的变异（改措辞不动语义）—— 取自源码，不回忆。"""
    src = open(TARGET, encoding="utf-8").read()
    a = src.index("EXPECT_GREEN = {")
    b = src.index("\n}\n", a)
    import ast
    for node in ast.walk(ast.parse(src[a:b + 3])):
        if isinstance(node, ast.Dict):
            return {k.value for k in node.keys if isinstance(k, ast.Constant)}
    return set()


def classify_row(r, green):
    """一支变异的"红的形状"：断言号 / 机器码 / 外壳 rc / 正交（该修钉）。

    ★ 自捕（02:46，今晚第三次"两个 rc 混用"）：这里有**三个**退出码 ——
      ① 子进程（变异副本自己）的 `变异后 rc=N` ② `--mutate` 外壳（本工具看到的 parent_rc）
      ③ 判据内部某些 `⇒ rc=1` 的补充说明。
      权威的"这一支红没红"是 **parent_rc**（外壳按三态判定后给出的结论）；
      `变异后 rc` 只说明"被变异副本自己怎么退的"（它可能全绿，红由外壳的证人校验给出）。
    """
    if not r["applied"]:
        return "applied=false（锚点过期或语法拒收）：这一轮读不出红"
    red = (r.get("parent_rc") or 0) != 0 or bool(r["failed"]) or bool(r["codes"])
    if not red:
        if r["mutation"] in green:
            return "expected_green（改措辞不动语义，符合预期）"
        return "ORTHOGONAL（钉与被变异对象正交）—— 该修钉，不是修刀"
    if r["failed"] or r["codes"]:
        return "red_anchored（有断言号或机器码可归因）"
    if (r.get("parent_rc") or 0) == 2:
        return "red_by_rc_exit（外壳 rc=2 崩溃/无法断言本身就是判据的表达）"
    return "UNREADABLE（红了但读不出归因）"


def run_one(name, timeout=180):
    """★ 自捕（02:45）：**这里有两个 rc** —— 父进程（本工具调的 `--mutate`）的退出码，
    与输出里「变异后 rc=N」那句（被变异副本自己的 rc）。

    我第一次取的是父进程 rc ⇒ 5 支"有 ❌ 却是 rc=0"，被我误判成 `ORTHOGONAL（该修钉）`。
    真相是：**`--mutate` 这个入口的父 rc 只表示"我跑完了"，判据的结论在它打印的那句里。**
    ⇒ 两栏都报：`rc`（判据结论，取自「变异后 rc=」）/`parent_rc`（外壳）。取不到就置 None，不猜。
    """
    import re
    p = subprocess.run([sys.executable, TARGET, "--mutate", name],
                       capture_output=True, text=True, timeout=timeout)
    out = (p.stdout or "") + (p.stderr or "")
    applied = "applied=true" in out
    m = re.findall(r"变异后 rc=(\d+)", out)
    return {"mutation": name,
            "rc": (int(m[-1]) if m else None),
            "parent_rc": p.returncode,
            "applied": applied,
            "failed": failed_labels(out), "codes": failed_codes(out)}


def baseline(timeout=300):
    p = subprocess.run([sys.executable, TARGET, "--selftest"],
                       capture_output=True, text=True, timeout=timeout)
    out = (p.stdout or "") + (p.stderr or "")
    return {"rc": p.returncode, "failed": failed_labels(out)}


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

    names = mutation_names()
    chk("① 变异名单是**生成**的（从 MUTATIONS 表取），不是回忆", len(names) >= 10, "n=%d" % len(names))
    chk("② 反事实：断言号解析必须行首锚定 —— 缩进的引用行不算（提到≠主张）",
        failed_labels("  说明里提到 ❌ §二-a 这行\n  ❌ §四-b 真的红了") == ["§四-b"],
        "%r" % (failed_labels("  ❌ §四-b 真的红了"),))
    chk("③ 反事实：全绿输出 ⇒ 失败名单为空（不许在没红的时候报红）",
        failed_labels("✅ ① 通过\n##SELFTEST_DONE ok=16 bad=0") == [], src="self")
    _gr = expect_green()
    chk("④ --tally 便宜口径的输入必须自洽：MUTATIONS 表行数 ≥ 10 且 设计该绿 ⊆ 名单（不跑变异也能数分母）",
        len(names) >= 10 and _gr <= set(names),
        "n=%d green=%d" % (len(names), len(_gr)))
    print("##CENSUS_DONE ok=%d bad=%d｜mutations=%d%s" % (ok, bad, len(names), _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="变异成对取证（逐支失败断言号）", allow_abbrev=False)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--run", action="store_true", help="真跑全部变异并输出逐支失败断言号")
    ap.add_argument("--only", default="", help="只跑这一支（调试用）")
    ap.add_argument("--tally", action="store_true", help="便宜口径：不跑变异，只数 MUTATIONS 表行数 + 设计该绿名单（分母）")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.tally:
        _names = mutation_names()
        _green = expect_green()
        print(json.dumps({
            "rc": 0,
            "tally": {
                "n_mutations": len(_names),
                "n_design_green": len(_green),
                "note": ("便宜口径：只数 MUTATIONS 表行数 + 设计该绿名单，不跑变异"
                         "（run_one 的 subprocess 是贵的）。要分 expected_red/not_applied 三档必须 --run；"
                         "本口径与 --run 的 n 对齐过一次即可信。")
            },
            "stamp": _judge_stamp(__file__).strip("｜")
        }, ensure_ascii=False, indent=1))
        sys.exit(0)
    if not a.run:
        print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "--run 或 --selftest"}, ensure_ascii=False))
        sys.exit(64)
    base = baseline()
    green = expect_green()
    rows = [run_one(n) for n in ([a.only] if a.only else mutation_names())]
    for r in rows:
        r["class"] = classify_row(r, green)
    # 盲 = 红了（rc≠0）却既没有断言号也没有机器码 ⇒ 复核人无法把红归到这一支
    # ★ 与 classify_row 对齐（2026-11-29T05:09）：`red_by_rc_exit`（外壳 rc=2）是**可归因的一类**，
    #   把它算进 blind 会让 rc 常年为 3 —— 一个恒红的判据等于没有判据。
    blind = [r["mutation"] for r in rows
             if r["applied"] and r["mutation"] not in green
             and (r.get("parent_rc") or 0) not in (0, 2)
             and not (r["failed"] or r["codes"])]
    # ★ arch 2026-11-29T04:22 §四：**变异实验的分母必须三档分开**
    #   （真红 / 按设计该绿 / 未施加）—— 三档合并的「13 支全过」会把"未施加"读成"通过"。
    tiers = {"expected_red": [], "design_green": [], "not_applied": []}
    for r in rows:
        if not r["applied"]:
            tiers["not_applied"].append(r["mutation"])
        elif r["mutation"] in green:
            tiers["design_green"].append(r["mutation"])
        else:
            tiers["expected_red"].append(r["mutation"])
    judged_n = len(tiers["expected_red"]) + len(tiers["design_green"])
    red_ok = [r["mutation"] for r in rows
              if r["mutation"] in tiers["expected_red"]
              and ((r.get("parent_rc") or 0) != 0 or r["failed"] or r["codes"])]
    green_ok = [r["mutation"] for r in rows
                if r["mutation"] in tiers["design_green"]
                and not ((r.get("parent_rc") or 0) != 0 or r["failed"] or r["codes"])]
    denom = {"judged_n": judged_n,
             "expected_red_n": len(tiers["expected_red"]),
             "expected_red_actually_red_n": len(red_ok),
             "design_green_n": len(tiers["design_green"]),
             "design_green_actually_green_n": len(green_ok),
             "not_applied_n": len(tiers["not_applied"]),
             "statement": ("可判 %d 支（未施加 %d 支不计）；其中期望红 %d 支、实测红 %d 支；"
                           "按设计该绿 %d 支、实测绿 %d 支"
                           % (judged_n, len(tiers["not_applied"]), len(tiers["expected_red"]),
                              len(red_ok), len(tiers["design_green"]), len(green_ok)))}
    out = {"rc": 3 if (base["failed"] or blind or len(red_ok) != len(tiers["expected_red"])) else 0,
           "baseline": base,
           "n": len(rows),
           "rows": rows,
           "blind": blind,
           "denominator": denom,
           # ★ arch §三：一次变异实验有三个 rc，"红不红"取决于问的是哪个进程 ⇒ 显式给权威
           "rc_authority": {"outer_rc": "本工具调 --mutate 得到的 parent_rc（外壳）",
                            "mutant_rc": "输出里「变异后 rc=N」（被变异副本自己）",
                            "judge_internal_rc": "判据内部 ⇒ rc=N 的补充说明（不作为归因依据）",
                            "authoritative": "outer_rc（外壳三态判定）+ failed/codes（归因证据）",
                            "why": "副本可能全绿而红由外壳的证人校验给出；只取一个 rc 会把红判成绿"},
           "sign_shape": "每支 (before 全绿, after 恰红那几条) + 逐支断言号",
           "cost_note": "两种状态各跑一次（基线 1 次 + 全套变异 1 轮），不是 对数×2",
           "stamp": _judge_stamp(__file__).strip("｜")}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    sys.exit(out["rc"])
