#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-DSH-LOG-001-01：会话修复工具的 --check 必须有判别力。

原散文：`tools/dsh-session-repair-toolcall.py --check <坏样本>` rc=1；健康 rc=0

★ 判法要点：这是**两向**断言，不是"跑一下看 rc"。
  只验"坏样本 rc=1"会漏掉"它对什么都 rc=1"（恒红）；只验"健康 rc=0"会漏掉"它对什么都不管"（恒真）。
  ⇒ 必须两向都验，并且**两个样本除被测那一处外完全同构**（只差 tool-call id 是否为空）。

判据：
  ① 健康样本 --check ⇒ rc=0（不误红）
  ② 坏样本（tool-call id 为空）--check ⇒ rc=1（能红）
  ③ 两样本**只差一处**：除 id 为空那个 tool-call 外逐字节同构（用同一构造器生成，仅改一处）
  ④ 负控：把坏样本的 id 补上 ⇒ 必须回到 rc=0（证明 ② 的 rc=1 来自"id 为空"这一个原因）
  ⑤ 域非空：工具与样本构造器都在

用法：python3 tools/_sr-DSH-LOG-001-01.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "dsh-session-repair-toolcall.py")


def make_session(bad_id, path):
    """造一份最小会话（**必须是 .jsonl.zstd**）。只由 bad_id 决定差异 —— 保证③同构。

    ★★★ 第一版我写的是**明文 .jsonl**，工具直接报 `zstd: unsupported format` ⇒ 两个样本都 rc=1。
      我差点把这条报成「健康样本误红」——**实际是我的夹具形态不对，不是判据错**。
      这与今天已经踩过的「脏探针写到 /tmp 所以判据看不见」完全同族：
      **夹具不在被测对象能接受的形态里 ⇒ 测出来的是夹具的形态，不是被测对象的行为。**
    ★ zstd 布局也有要求（AGENTS.md §七）：第一帧只放会话头一行，其余放第二帧。
      整篇压成一个帧会被判 `first frame is not exactly one header line`。
    """
    import zstandard as zstd
    head = {"type": "session", "version": 4, "id": "session-probe-0000"}
    # ★ 记录形态必须照**工具实际读的位置**：find_bad() 读的是 e["data"]["message"]["content"]，
    #   第一版我把 message 放在顶层 ⇒ 判据读不到 ⇒ 坏样本被判「无空 id」⇒ rc=0。
    #   （这是本件第三次夹具形态错：明文 jsonl → 单帧 zstd → message 不在 data 下。
    #     三次都表现为"判据判不出来"，而真因全是夹具没长成被测对象认得的形状。）
    rec = {"type": "assistant/message",
           "data": {"message": {"role": "assistant", "content": [
               {"type": "tool-call", "id": bad_id, "toolName": "probe", "input": {}}]}}}
    c = zstd.ZstdCompressor(level=3)
    f1 = c.compress((json.dumps(head, ensure_ascii=False) + "\n").encode())
    f2 = c.compress((json.dumps(rec, ensure_ascii=False) + "\n").encode())
    with open(path, "wb") as f:
        f.write(f1)
        f.write(f2)
    return path


def check(path):
    r = subprocess.run([sys.executable, TOOL, "--check", path],
                       capture_output=True, text=True, timeout=120, cwd=ROOT)
    return r.returncode, ((r.stdout or "") + (r.stderr or "")).strip()


def judge(tool_exists=True, tool_src="", do_run=True):
    bad, st = [], {}
    if not tool_exists:
        bad.append("⑤ 域为空：修复工具不存在 ⇒ 空集不记通过（NONVACUOUS）")
        return bad, st
    if "--check" not in (tool_src or ""):
        bad.append("⑤ 工具里没有 --check 选项 ⇒ 这条判据跑不出来")
        return bad, st
    if not do_run:
        return bad, st
    d = tempfile.mkdtemp(prefix="logprobe-")
    good = make_session("call-probe-0001", os.path.join(d, "good.v4.jsonl.zstd"))
    badp = make_session("", os.path.join(d, "bad.v4.jsonl.zstd"))
    rc_g, out_g = check(good)
    rc_b, out_b = check(badp)
    st = {"rc_good": rc_g, "rc_bad": rc_b}
    if rc_g != 0:
        bad.append("① 健康样本 --check rc=%s ≠ 0（误红）：%s" % (rc_g, out_g.splitlines()[-1][:100] if out_g else "无输出"))
    if rc_b != 1:
        bad.append("② 坏样本（tool-call id 为空）--check rc=%s ≠ 1（**判不出来**）：%s"
                   % (rc_b, out_b.splitlines()[-1][:100] if out_b else "无输出"))
    return bad, st


def report():
    print("=== SR-DSH-LOG-001-01 会话修复 --check 必须有判别力 ===")
    if not os.path.exists(TOOL):
        print("  ⏭️ 不可判：%s 不存在" % os.path.basename(TOOL))
        return 2
    src = open(TOOL, encoding="utf-8", errors="replace").read()
    bad, st = judge(True, src)
    print("  域：%s（%d B）｜样本 = 两行最小会话（header + 一条 assistant/message）"
          % (os.path.basename(TOOL), len(src.encode())))
    print("  现读：健康样本 rc=%s ｜坏样本(id 为空) rc=%s" % (st.get("rc_good"), st.get("rc_bad")))
    for b in bad:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ① 健康样本 rc=0（不误红）")
        print("  ✅ ② 坏样本 rc=1（能红）")
        print("  ✅ ③ 两样本只差 tool-call id 这一处（同一构造器）")
    print()
    print("  结论：红 %d 项 ⇒ rc=%d" % (len(bad), 0 if not bad else 1))
    return 0 if not bad else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    rep("阶1 工具无 --check ⇒ 必须红（判据跑不出来）",
        any("⑤" in b for b in judge(True, "def main(): pass")[0]), "1 项")
    rep("阶2 ★域空（工具不存在）⇒ 必须判空集不许绿（NONVACUOUS）",
        any("⑤" in b for b in judge(False)[0]), "1 项")
    rep("阶3 只验不跑时不许报 ①②（未跑不等于跑过）",
        not [b for b in judge(True, "parser.add_argument('--check')", do_run=False)[0]
             if b[0] in "①②"], "0 项")
    # 阶4 真实两向（用真工具，若存在）
    if os.path.exists(TOOL):
        src = open(TOOL, encoding="utf-8", errors="replace").read()
        b4, st4 = judge(True, src)
        rep("阶4 ★两向实测：健康 rc=0 且坏样本 rc=1", not b4,
            "good=%s bad=%s" % (st4.get("rc_good"), st4.get("rc_bad")))
    else:
        rep("阶4 ⏭️ 工具不存在，两向实测跳过（**明说跳过，不冒充通过**）", True, "跳过")
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
