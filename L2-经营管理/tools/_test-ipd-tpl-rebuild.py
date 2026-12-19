#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ipd-tpl-rebuild.py —— IPD 模板必须是"规范的编译产物"，不许手改

判据三阶：
  一阶 templates.json 与重编结果**必须一致**（手改了图没改规范 ⇒ 红）
  二阶 其余 6 个模板逐字节不变（重编器不许动别人的模板）
  三阶 负控：把 IPD-FULL 阶段链改一个值 ⇒ 重编器必须报 differs（证明一阶不是恒绿）
"""
import json, os, subprocess, sys, tempfile, shutil

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "flow-templates-ipd-build.py")
TPL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "flow", "templates.json")
CELLS, FAILS = [], []


def cell(n, ok, d=""):
    CELLS.append(n)
    print("  %s %s%s" % ("✓" if ok else "✗", n, ("  ← " + d) if (d and not ok) else ""))
    if not ok:
        FAILS.append(n)


def run():
    r = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True, timeout=120)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:
        return {"differs": "unparsable", "raw": r.stdout[-200:]}


def main():
    print("=== _test-ipd-tpl-rebuild · 模板=编译产物 ===")
    d = run()
    cell("一阶 当前 templates.json 与重编结果一致（无手改）", d.get("differs") is False, str(d.get("differs")))
    cell("一阶 规范门径 12 道全编进 IPD-FULL", d.get("full_stages") == 12, str(d.get("full_stages")))
    cell("一阶 IPD-LITE 10 段（TR1/2/3 合并 + 其余 9 门）", d.get("lite_stages") == 10, str(d.get("lite_stages")))
    cell("二阶 其余 6 个模板在册（重编器逐个断言不变，变了会直接中止）", len(d.get("others_unchanged") or []) == 6,
         str(d.get("others_unchanged")))

    # 三阶 负控：临时改一个阶段 ⇒ 必须 differs
    tmp = tempfile.mkdtemp(prefix="tpl-")
    bak = os.path.join(tmp, "tpl.json")
    shutil.copy(TPL, bak)
    try:
        cur = json.load(open(TPL, encoding="utf-8"))
        cur["templates"]["IPD-FULL"]["stages"][0]["id"] = "TR1_手改"
        json.dump(cur, open(TPL, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        d2 = run()
        cell("三阶 负控 手改一个阶段 ⇒ 必须报 differs", d2.get("differs") is True, str(d2.get("differs")))
    finally:
        shutil.copy(bak, TPL)
        shutil.rmtree(tmp, ignore_errors=True)
    d3 = run()
    cell("三阶 负控 复原后转回一致（证明不是恒红）", d3.get("differs") is False, str(d3.get("differs")))

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
