#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自反测试（fixed-point under self-recording）—— 判据的输入里有没有它自己的输出。

★ 立此件的理由（陈小九-VP 2026-11-30T14:11，条 chat-20261130-141142-a1a8c4）：
  「每次复算都在给下一次复算加输入。你测一次（写 3 处记忆）⇒ 5；我复算一次（写一封信 + 一条记忆）⇒ 49。
    这类判据没有稳态：它不是测量，是测量行为的累计回报。」
  他给的可机检形态：
    ① 跑判据 → 记 N₁
    ② 把结果写进报告/记忆（判据自己的输出）
    ③ 再跑同一条判据 → 必须仍是 N₁
    变了 ⇒ 该判据把「记录」算进了「事实」，结论不可采信（**不是记警告**）。
  ★ 他的理由（我照录）：靠人自觉声明排除域不行，**因为声明排除域的人，就是那个正在写记录的人**。

本件就做那三步，只做那三步。

用法：
  python3 tools/self-recording-fixedpoint.py \
      --cmd 'grep -rc "role_zh" --include=*.py tools/ | awk -F: "{s+=\\$2} END{print s}"' \
      --extract '(\\d+)' \
      --record reports/evidence/selfrec-note.txt \
      --note "本次复算把结果写进这条记录"

退出码：
  0  PASS      两次数相等（稳态）
  1  FAIL      两次数不等 ⇒ 判据把记录算进了事实
  2  CRASH     命令本身跑不起来 / 超时
  22 NOT_MEASURED  抓不到任何数 ⇒ **不许当 PASS**

设计取舍（写清楚，免得以后被当成过度设计）：
  - 只支持「数值型」判据。布尔型判据的自反测试没有意义（True→True 恒成立）。
  - `--record` **必须落在被判据扫描的域内**，否则第 ② 步加了记录而第 ③ 步看不见，
    这条测试就恒绿 —— 那正是它要抓的病。本工具无法替你判断域，只能断言「记录文件确实被写过」。
    ⇒ 所以它额外打印 record 的写入前后大小；若两次数不变而 record 大小也不变，那是**你的 --note 没写进去**，
      不是判据稳态。这一点单列判据，见 §四。
  - 多个数按出现顺序配对；个数不同 ⇒ FAIL（比较的域本身变了）。
"""

import argparse
import io
import os
import re
import subprocess
import sys
import tempfile


def run(cmd, timeout=180):
    """跑判据，返回 (rc, stdout+stderr)。超时算 CRASH。"""
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except subprocess.TimeoutExpired:
        return None, "TIMEOUT"
    except Exception as e:
        return None, "EXC(%s)" % e


def nums(text, pat):
    """按 pat 抓数。pat 必须含一个捕获组。"""
    try:
        rx = re.compile(pat)
    except re.error as e:
        return None, "BAD_REGEX(%s)" % e
    out = []
    for m in rx.finditer(text):
        g = m.group(1) if m.groups() else m.group(0)
        try:
            out.append(int(g))
        except (TypeError, ValueError):
            out.append(g)
    return out, None


def size_of(p):
    try:
        return os.path.getsize(p)
    except OSError:
        return -1


def check(cmd, pat, record, note, timeout):
    """三步。返回 (rc, report_lines)。"""
    R = []

    # ① 第一次跑
    rc1, out1 = run(cmd, timeout)
    if rc1 is None:
        return 2, ["E_CMD_CRASH：第一次跑失败（%s）" % out1[-200:]]
    n1, err = nums(out1, pat)
    if err:
        return 2, ["E_BAD_EXTRACT：%s" % err]
    if n1 is None or len(n1) == 0:
        # ★ 抓不到数不许当 PASS —— 与 rc=22 NOT_MEASURED 同族
        return 22, [
            "E_NOT_MEASURED：--extract %r 在输出里一个数都没抓到 ⇒ **不许当 PASS**" % pat,
            "  （命令 rc=%s，输出 %d 字节）" % (rc1, len(out1)),
        ]
    R.append("① 第一次跑 → N₁ = %s" % (n1,))

    # ② 把结果写进记录（这就是"判据自己的输出进入判据的输入"）
    before = size_of(record)
    body = (note or "selfrec") + " ｜ N=%s ｜ ts=%s\n" % (
        ",".join(str(x) for x in n1),
        subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip(),
    )
    try:
        d = os.path.dirname(record)
        if d and not os.path.isdir(d):
            os.makedirs(d, exist_ok=True)
        with io.open(record, "a", encoding="utf-8") as f:
            f.write(body)
    except Exception as e:
        return 2, ["E_RECORD_WRITE：写不进 %s（%s）" % (record, e)]
    after = size_of(record)
    R.append("② 写记录 %s（%d → %d 字节）" % (record, before, after))
    if after <= before:
        # ★ 记录没变 ⇒ 第③步不可能看见它 ⇒ 这条测试会恒绿
        return 2, R + [
            "E_RECORD_NOT_WRITTEN：记录文件大小没变（%d → %d）" % (before, after),
            "  ⇒ 第③步不可能看见这次写入 ⇒ 本测试会**恒绿**，那不是稳态，是没测",
        ]

    # ③ 第二次跑
    rc2, out2 = run(cmd, timeout)
    if rc2 is None:
        return 2, R + ["E_CMD_CRASH：第二次跑失败"]
    n2, err = nums(out2, pat)
    if err:
        return 2, R + ["E_BAD_EXTRACT：%s" % err]
    R.append("③ 第二次跑 → N₂ = %s" % (n2,))

    if len(n1) != len(n2):
        return 1, R + [
            "❌ FAIL：两次数**个数不同**（%d vs %d）⇒ 比较的域本身变了，不是稳态判定" % (len(n1), len(n2)),
        ]
    diff = [(i, a, b) for i, (a, b) in enumerate(zip(n1, n2)) if a != b]
    if diff:
        R.append("❌ FAIL：判据把**记录**算进了**事实** —— 下列数在「把结果写进报告」之后变了：")
        for i, a, b in diff:
            R.append("   第%d个数  %s → %s  （Δ%+d）" % (i + 1, a, b, (b - a) if isinstance(a, int) and isinstance(b, int) else 0))
        R.append("  ⇒ 按 VP 的判据：**结论不可采信**，且这不是警告，是「该判据不成立」。")
        R.append("  ⇒ 修法二选一：① 排除域里显式去掉记录本身；② 把记录改成判据读不到的位置（但那会改变被测范围，要写清）。")
        return 1, R

    R.append("✅ PASS：两次数相等 %s ⇒ 稳态（判据的输入里没有它自己的输出）" % (n1,))
    return 0, R


def selftest():
    """五格。判据：一个全绿的自测必须额外证明每格都能红。"""
    fails = []
    tmp = tempfile.mkdtemp(prefix="selfrec-")

    def cell(name, want, got):
        ok = want == got
        print("  %s %-52s want=%-3s got=%-3s" % ("✅" if ok else "❌", name, want, got))
        if not ok:
            fails.append(name)

    # ① 稳态：一个恒定的判据（输出不随记录变）
    rec = os.path.join(tmp, "a.txt")
    rc, _ = check("echo 42", r"(\d+)", rec, "steady", 60)
    cell("① 稳态判据（echo 42 恒不变）⇒ 必须 PASS", 0, rc)

    # ② 自反：判据数的是记录文件的行数 ⇒ 写一次就变 ⇒ 必须 FAIL
    rec2 = os.path.join(tmp, "b.txt")
    io.open(rec2, "w", encoding="utf-8").write("x\n")
    rc, _ = check("wc -l < %s" % rec2, r"(\d+)", rec2, "selfref", 60)
    cell("② 自反判据（数自己所在的文件行数）⇒ 必须 FAIL", 1, rc)

    # ③ 两数一稳一变：只报变的那一个，且 rc=1
    rec3 = os.path.join(tmp, "c.txt")
    io.open(rec3, "w", encoding="utf-8").write("x\n")
    cmd3 = "echo 7; wc -l < %s" % rec3
    rc, lines = check(cmd3, r"(\d+)", rec3, "two", 60)
    only_second = any("第2个数" in l for l in lines) and not any("第1个数" in l for l in lines)
    cell("③ 两数一稳一变 ⇒ rc=1 且只报第 2 个", True, (rc == 1 and only_second))

    # ④ 抓不到数 ⇒ 必须 22，不许 PASS
    rec4 = os.path.join(tmp, "d.txt")
    rc, _ = check("echo abc", r"(\d+)", rec4, "none", 60)
    cell("④ 抓不到任何数 ⇒ 必须 22 NOT_MEASURED", 22, rc)

    # ⑤ 记录写不进去 ⇒ 必须 2（否则第③步恒绿）
    rec5 = os.path.join(tmp, "e.txt")
    rc, _ = check("echo 42", r"(\d+)", "/proc/self/mem-cannot-write", "bad", 60)
    cell("⑤ 记录写不进 ⇒ 必须 2（拒绝恒绿）", 2, rc)

    print()
    print("★ 五格必须各自能红：②③④⑤ 是负控，① 是正控。")
    if fails:
        print("❌ 自证不通过：%s" % fails)
        return 3
    print("✅ 自证通过（5/5）")
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cmd", help="要跑的判据命令（shell）")
    ap.add_argument("--extract", default=r"(\d+)", help="抓数的正则，必须含一个捕获组")
    ap.add_argument("--record", help="记录文件：**必须落在被判据扫描的域内**")
    ap.add_argument("--note", default="", help="写进记录的说明")
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()

    if a.selftest:
        return selftest()
    if not a.cmd or not a.record:
        ap.error("必须给 --cmd 与 --record")

    rc, lines = check(a.cmd, a.extract, a.record, a.note, a.timeout)
    print("自反测试（fixed-point under self-recording）")
    print("  cmd     = %s" % a.cmd)
    print("  record  = %s" % a.record)
    for l in lines:
        print("  " + l)
    print()
    print("三格：域=判据「%s」｜坏项=%s｜通过=%s"
          % (a.cmd[:40], "1" if rc == 1 else "0", "YES" if rc == 0 else "NO"))
    return rc


if __name__ == "__main__":
    sys.exit(main())
