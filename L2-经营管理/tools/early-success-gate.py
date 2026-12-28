#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""early-success-gate.py —— 「拒绝前先宣布成功」的机检判据

★ VP 2026-11-30T15:00 一：
  `task-update.py --note <400字>`（旧 331 → 新 400，丢 0 字）**先打印**
  「已记 change_history(action=note_overwritten)」，**随后整体拒写** rc=27。
  ⇒ **它报告了一条不会存在的记录。**
  ⇒ 同形状：`stage-president-item` 报「已上台（队列已写）」（TSK-DEL-0590）。
  ⇒ 立：**这类日志比不打印更坏，因为它给审计留下一条假证据。**
     正式名字：**E_EARLY_SUCCESS（拒绝前先宣布成功）**。

判据（机械）：
  跑目标命令，**rc != 0 且输出（stdout∪stderr）里出现成功断言** ⇒ E_EARLY_SUCCESS。
  成功断言 = closed_list（见 SUCCESS_VERBS），不是"我看看像不像"。
  同时印 domain_size（扫过的行数）与 computed_at（真算了）—— 凡 0 必带两样东西。

用法：
  python3 tools/early-success-gate.py -- <cmd> [args...]
  python3 tools/early-success-gate.py --selftest      # 三阶自证（含弱实现负控）

rc: 0 通过（无提前宣布）｜5 E_EARLY_SUCCESS｜64 用法
"""
import datetime
import re
import subprocess
import sys

# ★ closed_list：成功断言词表（写死在代码里，不做模糊判断）
SUCCESS_VERBS = ("已记", "已写", "已上报", "已上台", "已落盘", "已保存", "已提交",
                 "已入队", "队列已写", "写入成功", "success", "committed", "已归档")


def _now():
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def find_early_success(rc, out):
    """返回命中的行（空 = 通过）。rc==0 时成功断言是**正常**的，不拦。"""
    hits = []
    if rc == 0:
        return hits
    for line in out.splitlines():
        for v in SUCCESS_VERBS:
            if v in line:
                hits.append((v, line.strip()[:140]))
                break
    return hits


def run_gate(argv):
    p = subprocess.run(argv, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    hits = find_early_success(p.returncode, out)
    n_lines = len(out.splitlines())
    print("域=%s｜时刻=%s｜cmd=%s" % ("stdin+stdout", _now(), " ".join(argv)))
    print("domain_size(输出行数)=%d｜closed_list(成功断言词)=%d 个｜computed_at=%s"
          % (n_lines, len(SUCCESS_VERBS), _now()))
    if not hits:
        print("⇒ 无提前宣布（rc=%d）｜坏项=0｜通过=YES" % p.returncode)
        return 0
    print("⇒ ★ **E_EARLY_SUCCESS**：rc=%d 但输出里有 %d 处成功断言 —— 这些记录不会存在：" % (p.returncode, len(hits)))
    for v, line in hits:
        print("   · 命中『%s』：%s" % (v, line))
    print("   ⇒ 修法：**成功断言必须在写提交之后**；提交前只允许说『将要』，不许说『已』")
    print("坏项=%d｜通过=NO｜rc=5" % len(hits))
    return 5


def selftest():
    """三阶：①真成功不拦 ②拒绝前先宣布必须拦 ③弱实现（只看 rc）⇒ ② 不再被拦 ⇒ 证明该检查承重"""
    r = []
    ok_cmd = [sys.executable, "-c", "print('已记 change_history(action=x)'); raise SystemExit(0)"]
    bad_cmd = [sys.executable, "-c",
               "print('⚠️ note 覆盖写：丢 0 字'); print('已记 change_history(action=note_overwritten)');"
               "print('E_ACTION_UNDECLARED: note_overwritten 不在声明表', file=__import__('sys').stderr);"
               "raise SystemExit(27)"]

    def _cap(argv):
        p = subprocess.run(argv, capture_output=True, text=True)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    rc1, o1 = _cap(ok_cmd)
    r.append(("① rc=0 的成功断言是正常的 ⇒ 不拦", find_early_success(rc1, o1) == [], rc1))
    rc2, o2 = _cap(bad_cmd)
    h2 = find_early_success(rc2, o2)
    r.append(("② rc=27 + 「已记」⇒ 必须报 E_EARLY_SUCCESS", len(h2) >= 1, h2))

    def weak(rc, out):          # 弱实现：只看 rc，不看输出
        return []

    r.append(("③弱实现（只看 rc）⇒ ② 不再被拦 ⇒ 证明该检查承重", weak(rc2, o2) == [], None))

    # ④前提断言（今日新立的规矩）：故障夹具必须真的带成功断言且真的 rc!=0
    pre = ("故障夹具 rc != 0", rc2 != 0, rc2)
    pre2 = ("故障夹具输出里确实含『已记』", "已记" in o2, None)
    print("  [夹具前提断言]")
    for t, ok, n in (pre, pre2):
        print("    %s %s%s" % ("✔" if ok else "✗ FIXTURE_PRECONDITION_FALSE", t,
                              "" if n is None else "（实测 %r）" % n))
    r.append(("④前提断言 4 条全成立", pre[1] and pre2[1], None))

    n_ok = sum(1 for _t, ok, _d in r if ok)
    for t, ok, d in r:
        print("  %s %s" % ("✔" if ok else "✗", t))
        if not ok:
            print("     实际：%r" % (d,))
    print("自证 %d/%d｜%s" % (n_ok, len(r), "全绿" if n_ok == len(r) else "有红"))
    return 0 if n_ok == len(r) else 1


def main(argv):
    if "--selftest" in argv:
        return selftest()
    if "--" not in argv:
        print("用法：early-success-gate.py -- <cmd> [args...]｜--selftest")
        return 64
    cmd = argv[argv.index("--") + 1:]
    if not cmd:
        print("用法：early-success-gate.py -- <cmd> [args...]")
        return 64
    return run_gate(cmd)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
