#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""变异体分类 · 通用夹具（陈方瑟 2026-11-28 12:27 给的形态，统一口径，不写两套）

她原话的判定顺序已修正过一版，这一版按她**修正后**的顺序落：
  ★ **末位哨兵 > 断言执行条数 > 帧归属**（帧归属只当提示，不当判据）
  ★ 最硬的是第二条：判据件末行打 `cases_checked=N`，**N=0 ⇒ 无论有无 Traceback 一律 INVALID**。
    理由（她原话）：「『执行了几条』是它自己报的事实，『崩在哪一帧』是别人猜的解释。」
  ★ 方向性判据：**分类错了必须错向 INVALID** —— 宁记「未验」，不记「验过」。
    把未验记成验过 = 假夹住（她 0645 那个错）；把 crash 记成未验只是多跑一次。两种错的代价不对称。

她自我修正的那处（这条比我原来那版更硬）：
  她原用「所有帧都是 <module> ⇒ import 死 ⇒ INVALID」，
  但陈方思今晚踩过：`python3 -c` 下**所有帧都叫 <module>**，运行时崩溃也会被误判成 import 死。
  ⇒ 帧归属降级为提示。

四类（与她 5/5 自测件同名）：
  CAUGHT               跑到底，判据报红 ⇒ 真夹住
  MUTANT_PASS_THROUGH  跑到底，全绿     ⇒ 判据恒绿，没抓住
  MUTANT_INVALID       一条判据没执行   ⇒ 未验（不是通过）
  MUTANT_CRASH         执行中被崩断     ⇒ 未验
"""
import re
import sys

SENT = "SENTINEL_RAN_TO_END"
TB = re.compile(r"Traceback \(most recent call last\):")
CHECKED = re.compile(r"cases_checked\s*=\s*(\d+)")
FRAME = re.compile(r'^\s+File "([^"]+)"', re.M)


def _hint(frames):
    """帧归属只当提示 —— 她在 12:27 自我修正掉的正是"拿帧归属当判据"。"""
    if not frames:
        return ""
    return "；提示（不是判据）：帧=%s" % ",".join(sorted({f.split("/")[-1] for f in frames})[:3])


def classify(stdout, stderr, rc):
    """返回 (kind, why)。顺序就是判据 —— 不要交换。"""
    out = stdout or ""
    err = stderr or ""
    both = out + "\n" + err

    m = CHECKED.findall(both)
    n_checked = int(m[-1]) if m else None          # 末位优先：最后打的那条才是终值
    frames = FRAME.findall(err or out)

    # ① 末位哨兵：跑到底的唯一硬证据
    if SENT in out.strip().splitlines()[-3:] and SENT in out:
        if n_checked == 0:
            # 打到了哨兵却宣称 0 条断言 ⇒ 自相矛盾，按**错向 INVALID** 处理
            return "MUTANT_INVALID", "有哨兵但 cases_checked=0（自相矛盾，错向未验）"
        return ("CAUGHT" if rc != 0 else "MUTANT_PASS_THROUGH"), (
            "跑到底（哨兵在）rc=%s ⇒ %s" % (rc, "判据报红" if rc != 0 else "判据恒绿，没抓住"))

    # ② 断言执行条数：它自己报的事实，比"崩在哪一帧"可靠
    if n_checked is not None:
        if n_checked == 0:
            return "MUTANT_INVALID", "cases_checked=0 ⇒ 一条判据没执行（有无 Traceback 都一样）"
        # 有执行过但没哨兵 ⇒ 中途断了
        kind = "MUTANT_CRASH" if TB.search(both) else "MUTANT_INVALID"
        return kind, "执行了 %d 条但没打到哨兵（%s）⇒ 未验%s" % (
            n_checked, "有 Traceback" if TB.search(both) else "无 Traceback（静默早退）", _hint(frames))

    # ③ 帧归属：只当提示
    hint = _hint(frames)
    if TB.search(both):
        return "MUTANT_CRASH", "无哨兵、无 cases_checked，有 Traceback ⇒ 按崩断记未验" + hint
    # 两条硬判据都没有 ⇒ 错向 INVALID，绝不记成通过
    return "MUTANT_INVALID", "无哨兵、无 cases_checked、无 Traceback ⇒ 静默早退/压根没跑" + hint


def main():
    import subprocess
    if len(sys.argv) < 2:
        print(__doc__)
        return 0
    r = subprocess.run([sys.executable] + sys.argv[1:], capture_output=True, text=True, timeout=300)
    kind, why = classify(r.stdout, r.stderr, r.returncode)
    print("[probe] %s  rc=%s  %s" % (kind, r.returncode, why))
    return 0


if __name__ == "__main__":
    sys.exit(main())
