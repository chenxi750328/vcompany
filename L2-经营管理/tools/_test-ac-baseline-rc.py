#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：ac-baseline 的 rc 语义（陈方思 2026-11-28 12:24 实测的「沉默与通过同形」）。

她的判据：rc=0 只允许「全部段都解析 且 全部绿」；UNPARSED>0 ⇒ rc=5；有红 ⇒ rc=3。
★ 2026-11-28 14:01 她加的一条：rc=5 同时表示"AC 是散文"与"我的解析器读不出"⇒ 两个事实一个信号。
  已拆：rc=5 = **我读不出**（工具侧）｜rc=6 = **全部散文/缺期望值**（写侧）。本件对拆后的两码各配断言与变异。
本件三阶：
  一阶 生产：直接跑真工具读四张卡，四条 rc 必须都是 5（修前是 0）
  二阶 判据：rc_for 在 5 组输入上给对码
  三阶 变异：把 rc_for 换回旧规则（red==0 ⇒ 0）⇒ 二阶那几条必须翻红（证明断言有牙）
"""
import importlib.util
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OKS, FAILS = [], []


def check(name, cond, detail=""):
    (OKS if cond else FAILS).append(name)
    print(("  ✅ " if cond else "  ❌ ") + name + ("" if cond else "  ← " + str(detail)[:240]))


def load():
    spec = importlib.util.spec_from_file_location("acb", os.path.join(ROOT, "tools", "ac-baseline.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


CASES = [
    # (green, red, un, unreadable, 期望 rc, 说明)
    (2, 0, 2, 0, 6, "全是散文型 ⇒ 写侧问题（rc=6），不是工具缺口"),
    # ★ 2026-11-29T16:1x 陈方弦 §六 裁定后这条**语义变了**：原来 (0,0,5,2) 期望 5，
    #   因为旧实现"只要有一条我读不出就报 5"；现在按处置人优先级，散文(3 段)先修 ⇒ 6。
    #   不是把判据改松，是**优先级第一次被声明**；纯工具缺口的情形另立一行。
    (0, 0, 5, 2, 6, "散文 3 段 + 白名单外 2 段并存 ⇒ 按处置人优先级取 6（AC 作者先修）"),
    (0, 0, 5, 5, 5, "全部是'我读不出'（无散文）⇒ 纯工具缺口 ⇒ 5"),
    (0, 0, 5, 0, 6, "一段都没判出来但全是散文 ⇒ 6"),
    (0, 1, 0, 0, 3, "有红 ⇒ 3"),
    (1, 1, 2, 2, 3, "既有红又有读不出 ⇒ 红优先（3），但两者都要单列"),
    (3, 0, 0, 0, 0, "全解析且全绿 ⇒ 唯一允许 0 的情形"),
]
# ★ 2026-11-29 00:3x 把解析器的"反引号/列表前缀"去掉之后，0632 的两段能读了 ⇒ rc 从 5 变 3（有真红）。
#   这不是"我改松了"，而是**红终于露出来**：`grep -c '命令+内容锚' 清单 ⇒ 实测 0 / 期望 ≥1`。
# 0649：5 → 6（2026-11-29T16:1x 按 §六 处置人优先级；它也是 散文 2 + 白名单外 1 并存）
EXPECT_CARD = {"TSK-DEL-0558": 6, "TSK-DEL-0589": 6, "TSK-DEL-0632": 3, "TSK-DEL-0649": 6}


def main():
    m = load()
    print("一阶 生产（域=tools/ac-baseline.py｜对象=真台账四张卡）")
    for tid, want in EXPECT_CARD.items():
        r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "ac-baseline.py"), "--task", tid],
                           cwd=ROOT, capture_output=True, text=True, timeout=120)
        last = [l for l in (r.stdout or "").strip().splitlines() if l.startswith("{")]
        ok_json = bool(last) and '"unparsed"' in last[-1] and '"parsed"' in last[-1]
        check(f"一阶 {tid} rc=={want} 且末行机读含 parsed/unparsed/unparsed_kind",
              r.returncode == want and ok_json and '"unparsed_kind"' in (last[-1] if last else ""),
              "rc=%s last=%s" % (r.returncode, (last[-1:] or "(无 JSON 行)")))

    print("\n二阶 判据（rc_for 纯函数，5 组输入）")
    for g, rd, u, unread, want, why in CASES:
        got = m.rc_for(g, rd, u, unread, max(0, u - unread))
        check(f"二阶 绿{g}/红{rd}/无法机判{u} ⇒ rc={want}（{why}）", got == want, "实得 %s" % got)

    print("\n三阶 变异：把 rc_for 换回旧规则（red==0 ⇒ 0，即沉默=通过）")
    old = lambda g, rd, u, ur=0: (0 if rd == 0 else 1)  # noqa: E731
    flipped = [c for c in CASES if old(c[0], c[1], c[2], c[3]) != c[4]]
    check("三阶 变异体(旧规则 沉默=通过)下至少 3 组断言翻红",
          len(flipped) >= 3, "翻红 %d 组：%s" % (len(flipped), [c[4] for c in flipped]))
    # M2/M3：把"散文"与"我读不出"合并回一个码 ⇒ 各自必须能被抓住
    m2 = lambda g, rd, u, ur=0: (3 if rd else (5 if u else 0))   # 全给 5（退回合并态）
    bad2 = [c for c in CASES if m2(c[0], c[1], c[2], c[3]) != c[4]]
    check("三阶 变异 M2『unparsed 一律 5』⇒ 散文型那几条翻红（0632/0558 不再同码）",
          len(bad2) >= 2, "翻红 %d 组" % len(bad2))
    m3 = lambda g, rd, u, ur=0: (3 if rd else (6 if u else 0))   # 全给 6
    bad3 = [c for c in CASES if m3(c[0], c[1], c[2], c[3]) != c[4]]
    check("三阶 变异 M3『unparsed 一律 6』⇒ 有'读不出'段那条翻红（工具缺口不再被判成写侧）",
          len(bad3) >= 1, "翻红 %d 组" % len(bad3))
    check("三阶 变异体会把 0558 的形状判成 rc=0（正是她实测到的旧行为）",
          old(2, 0, 2, 0) == 0, old(2, 0, 2, 0))

    print("\n判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    print("合计", "三阶全过" if not FAILS else "有断言失败")
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
