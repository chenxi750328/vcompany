#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ledger-nul-repair-0659.py —— TSK-DEL-0659 判据：台账 NUL 损伤「修前必红 / 修后必绿 / 不靠删行」

红样本真身（不是造出来的）：reports/evidence/TSK-DEL-0659/nul-*/L3137.orig.bin
  = data/dispatch/chats.jsonl 第 3137 行原始字节：7502 字节 / 2402 个 0x00 / **行首即 NUL** / 去 NUL 后是合法 JSON。
★ 为什么必须留原始字节：不靠它，T1（修前必红）在修完之后就再也跑不出来 —— 这正是今天反复出现的
  「负例腐化」：判据只能在"还没修"的那一刻成立，就不算判据。

判据（对应 AC 的 A1–A7）：
  T1 修前必红：对原始字节 json.loads ⇒ JSONDecodeError（Expecting value: line 1 column 1 (char 0)）
  T2 修后必绿：同一段字节交给修复器 ⇒ 解析成功并取到 chat_id
  T3 字节层：修前 7502 / 2402 NUL；修后 NUL=0
  T4 行数守恒：修复前后行数相等（A4：append-only 不得靠删行修好）
  T5 正控：NUL 前缀 + 合法 JSON 的行，`str.strip()` **修不了** ⇒ 证明"容忍空行"的写法容忍不了 NUL
  T6 负控：把该行换成正常 JSON ⇒ T1 的判据变绿 ⇒ 证明红确实由这一行引起，不是读错行号
  T7 拒修不吞：去 NUL 后仍不是 JSON 的行 ⇒ 修复器必须 rc=1 并报出行号（不许 try/except continue 静默跳过）

用法：python3 tools/_test-ledger-nul-repair-0659.py   （全绿 rc=0）
"""
from __future__ import annotations

import glob
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "repair-ledger-nul.py")
OKS, FAILS = [], []


def check(name, ok, detail=""):
    (OKS if ok else FAILS).append(name)
    print(("✅ " if ok else "❌ ") + name + ("" if ok else "　" + str(detail)))


def read_lines(p):
    return io.open(p, "rb").readlines()


def run(args):
    r = subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True, timeout=120)
    return r.returncode, r.stdout + r.stderr


def main():
    samples = sorted(glob.glob(os.path.join(ROOT, "reports", "evidence", "TSK-DEL-0659",
                                            "nul-*-L3137.orig.bin")))
    if not samples:
        print("❌ 找不到红样本 reports/evidence/TSK-DEL-0659/nul-*-L3137.orig.bin —— 没有红样本就没有 T1")
        return 1
    raw = io.open(samples[-1], "rb").read()

    # ---------- T1 / T3：红样本的真身 ----------
    try:
        json.loads(raw.decode("utf-8"))
        t1_ok, t1_detail = False, "竟然解析成功了（红样本已不具红性）"
    except json.JSONDecodeError as e:
        t1_ok = "Expecting value: line 1 column 1 (char 0)" in str(e)
        t1_detail = str(e)
    check("T1 修前必红：原始字节 json.loads 失败且报 (char 0)", t1_ok, t1_detail)
    check("T3 字节层：修前 = 7502 字节 / 2402 个 NUL / 行首即 NUL",
          len(raw) == 7502 and raw.count(b"\x00") == 2402 and raw[:1] == b"\x00",
          "bytes=%d nul=%d head=%r" % (len(raw), raw.count(b"\x00"), raw[:1]))

    tmpd = tempfile.mkdtemp(prefix="t0659-")
    try:
        # ---------- T2 / T4：修复器让同一段字节变绿，且行数守恒 ----------
        clean = b'{"chat_id":"chat-clean-1","from":"x","to":"y"}\n'
        fixture = os.path.join(tmpd, "chats.jsonl")
        with open(fixture, "wb") as f:
            f.write(clean + raw + clean)
        n_before = len(read_lines(fixture))
        rc, out = run(["--file", fixture, "--apply", "--evidence-out", os.path.join(tmpd, "ev")])
        lines_after = read_lines(fixture)
        d = json.loads(lines_after[1].decode("utf-8"))
        check("T2 修后必绿：同一段字节经修复器后解析成功并取到 chat_id",
              rc == 0 and d.get("chat_id") == "chat-20261126-010156-c87366",
              "rc=%d chat_id=%r" % (rc, d.get("chat_id")))
        check("T3b 修后该行 NUL = 0", lines_after[1].count(b"\x00") == 0,
              "nul=%d" % lines_after[1].count(b"\x00"))
        check("T4 行数守恒（append-only：不得靠删行修好）",
              len(lines_after) == n_before, "%d→%d" % (n_before, len(lines_after)))
        check("T4b 其余行一字未动（行 1 与行 3 原样）",
              lines_after[0] == clean and lines_after[2] == clean, "")

        # ---------- T5 正控：str.strip() 修不了 NUL ----------
        fx5 = os.path.join(tmpd, "f5.jsonl")
        with open(fx5, "wb") as f:
            f.write(b"\x00\x00\x00" + clean)
        line5 = read_lines(fx5)[0]
        try:
            json.loads(line5.decode("utf-8").strip())
            t5 = False
        except json.JSONDecodeError:
            t5 = True
        check("T5 正控：NUL 前缀行 str.strip() 后仍解析失败（容忍空行的写法容忍不了 NUL）", t5,
              repr(line5[:12]))

        # ---------- T6 负控：换成正常 JSON ⇒ 判据变绿 ----------
        fx6 = os.path.join(tmpd, "f6.jsonl")
        with open(fx6, "wb") as f:
            f.write(clean + clean.replace(b"chat-clean-1", b"chat-clean-2") + clean)
        try:
            json.loads(read_lines(fx6)[1].decode("utf-8"))
            t6 = True
        except Exception:
            t6 = False
        check("T6 负控：该行换成正常 JSON ⇒ 同一判据变绿（红确实由该行引起，不是读错行号）", t6, "")

        # ---------- T7 拒修不吞 ----------
        fx7 = os.path.join(tmpd, "f7.jsonl")
        broken = b"\x00\x00\x00" + b"this-is-not-json\n"
        with open(fx7, "wb") as f:
            f.write(clean + broken + clean)
        rc7, out7 = run(["--file", fx7, "--apply", "--evidence-out", os.path.join(tmpd, "ev7")])
        check("T7 去 NUL 后仍不是 JSON ⇒ 修复器 rc=1 并报出行号（不许静默跳过）",
              rc7 == 1 and '"line": 2' in out7.replace("\n", " "), "rc=%d out=%s" % (rc7, out7[-200:]))
        check("T7b 拒修时原文件一字未动（拒修不许半截落地）",
              read_lines(fx7)[1] == broken, "")
    finally:
        shutil.rmtree(tmpd, ignore_errors=True)

    print()
    print("判定：✅%d ❌%d" % (len(OKS), len(FAILS)))
    if FAILS:
        print("红项：" + " / ".join(FAILS))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
