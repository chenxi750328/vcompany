#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-judge-weakness-audit.py —— 三问审计件自己的三问自证

口径出处：陈方端 2026-12-05（恒真问 / 自指问 / 空集问）。

## 本件三问自答

  **恒真问**：判据在"文件不存在/没声明/声明为空"时还成立吗？
     ⇒ 不成立：三阶夹具里分别造「什么都没写」「写了空壳」两种件，都必须被点名；
        扫描目录不存在 ⇒ rc=2（不是 0）。
  **自指问**：基线是不是被测方自己给的？
     ⇒ 声明文本**就是**被测件自己写的，所以本件只判"有没有 + 有没有负控"，
        不判"回答得好不好"（那个只能人判）。这一点在工具输出里明说，不许读者误解为质量结论。
  **空集问**：成立时能不能同时是"什么都没发生"？
     ⇒ 不能：扫到 0 个判据件 ⇒ rc=2；全部未声明 ⇒ rc=1（红），不是"通过"。

## 三阶

  一阶 未声明 ⇒ rc=1 且点名缺三问
  二阶 空壳声明（三问都写成空串）⇒ 仍 rc=1（伪声明必须抓：否则谁都能写个空壳过闸）
  三阶 负控：声明齐全 + 有负控标记 ⇒ rc=0（证明红不是常量）；目录不存在 ⇒ rc=2
      负控：真实件（回归集 60 个判据件）当下未过三问 ⇒ rc=1（这是 0923 的工作清单，不是判据坏）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "judge-weakness-audit.py")

# 本件也要过自己的闸（"裁判上场"）：三问答案 + 可验证的变异入口。
WEAK3 = {
    "tautology": "扫描目录不存在 ⇒ rc=2；三问写成空串 ⇒ 仍判红；假负控夹具 ⇒ 必须红",
    "selfref": "基线用临时夹具目录（WEAK3_DIR）自造，不取被测件自报的通过状态",
    "emptyset": "扫到 0 个判据件 ⇒ rc=2，不许当全过；N=0 与『全部合格』分开报",
}
CELLS, FAILS = [], []


def cell(name, ok, detail=""):
    CELLS.append(name)
    print("  %s %s%s" % ("✓" if ok else "✗", name, ("  ← " + detail) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


def run(d, *args):
    env = dict(os.environ, WEAK3_DIR=d)
    # 夹具要的是**第一层**语义（真跑变异）。若本件自己正被审计调用，环境里带着
    # WEAK3_AUDIT_DEPTH≥1，嵌套层会退化成静态判定 ⇒ 夹具 d2c 会假绿。所以这里显式清掉。
    env.pop("WEAK3_AUDIT_DEPTH", None)
    r = subprocess.run([sys.executable, TOOL, "--scope", "all", *args],
                       capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, r.stdout + r.stderr


def mkfile(d, name, body):
    p = os.path.join(d, name)
    open(p, "w", encoding="utf-8").write(body)
    return p


def main():
    # 变异入口：`--mutant` 时把「假负控必须红」这一格故意判反 ⇒ 自证必然红。
    # 没有这个分支，「有负控」就只是一句话（陈方端 F1）；有了它，审计才能真跑两遍比 rc。
    _mutant = "--mutant" in sys.argv
    print("=== _test-judge-weakness-audit · 三问审计的自证%s ===" % ("（变异体）" if _mutant else ""))
    tmp = tempfile.mkdtemp(prefix="weak3-")

    # 一阶：未声明 ⇒ 红且点名
    d1 = os.path.join(tmp, "d1")
    os.makedirs(d1)
    mkfile(d1, "_test-alpha.py", "print('no declaration')\n")
    rc, out = run(d1)
    cell("一阶 未声明三问 ⇒ rc=1", rc == 1, "rc=%d" % rc)
    cell("一阶 点名缺 tautology/selfref/emptyset", all(k in out for k in ("tautology", "selfref", "emptyset")),
         out[-200:])

    # 二阶：空壳声明（伪声明）⇒ 仍红
    d2 = os.path.join(tmp, "d2")
    os.makedirs(d2)
    mkfile(d2, "_test-beta.py",
           'WEAK3 = {"tautology": "", "selfref": "  ", "emptyset": ""}\nprint("负控 反例")\n')
    rc, out = run(d2)
    cell("二阶 空壳声明（三问全空串）⇒ rc=1（伪声明要抓）", rc == 1, "rc=%d" % rc)

    # ★★ 二阶（新增，陈方端 F1）：**假负控必须红**。
    #   她造的那个形态：文件里**没有任何负控**，只是 print 了一句「本件 rc=2 表示证据缺失」，
    #   加上 WEAK3 三个真答案 ⇒ 旧实现（文本扫描 rc=2 字样）判通过 = 假绿。
    d2b = os.path.join(tmp, "d2b")
    os.makedirs(d2b)
    mkfile(d2b, "_test-fake-neg.py",
           'WEAK3 = {"tautology": "查了", "selfref": "取真源", "emptyset": "N=0 记不可判"}\n'
           'print("本件 rc=2 表示证据缺失")\n')
    rc, out = run(d2b)
    cell("二阶 假负控（只 print 一句 rc=2、无变异入口）⇒ rc=1（陈方端 F1 的形态）", rc == 1, "rc=%d" % rc)
    cell("二阶 假负控的拒因点名『变异入口 / 行为』", ("变异" in out), out[-200:])

    # 二阶：声称有 --mutant 但 rc 不翻转 ⇒ 仍是假负控
    d2c = os.path.join(tmp, "d2c")
    os.makedirs(d2c)
    mkfile(d2c, "_test-fake-mutant.py",
           'import sys\n'
           'WEAK3 = {"tautology": "查了", "selfref": "取真源", "emptyset": "N=0 记不可判"}\n'
           'if "--mutant" in sys.argv:\n    print("变异体")\n'
           'print("ok")\n')
    rc, out = run(d2c)
    cell("二阶 声称 --mutant 但 rc 不翻转 ⇒ rc=1", rc == 1, "rc=%d" % rc)
    cell("二阶 拒因点名『不翻转』", ("不翻转" in out or "翻转" in out), out[-200:])

    # 三阶 负控：声明齐全 + 真变异入口（变异后 rc 非 0）⇒ 绿
    d3 = os.path.join(tmp, "d3")
    os.makedirs(d3)
    mkfile(d3, "_test-gamma.py",
           'import sys, os\n'
           'WEAK3 = {"tautology": "未跟踪文件也查", "selfref": "基线取自 DSH 真源", '
           '"emptyset": "N=0 ⇒ rc=2"}\n'
           'if "--mutant" in sys.argv or os.environ.get("MUTANT"):\n'
           '    print("变异体：故意让判据失明"); sys.exit(1)\n'
           'print("正常：判据在线"); sys.exit(0)\n')
    rc, out = run(d3)
    cell("三阶 负控 三问齐 + 真变异翻转 ⇒ rc=0（红不是常量）", rc == 0, "rc=%d" % rc)

    # 二阶（陈方端 F2）：WEAK3 写成带类型注解的 AnnAssign，也必须被认（否则假红）
    d3b = os.path.join(tmp, "d3b")
    os.makedirs(d3b)
    mkfile(d3b, "_test-annassign.py",
           'import sys\nfrom typing import Dict\n'
           'WEAK3: Dict[str, str] = {"tautology": "查了", "selfref": "真源", "emptyset": "N=0 不可判"}\n'
           'if "--mutant" in sys.argv:\n    sys.exit(1)\n'
           'sys.exit(0)\n')
    rc, out = run(d3b)
    cell("二阶 AnnAssign 形式的 WEAK3 必须被认（不许假红）", rc == 0, "rc=%d %s" % (rc, out[-160:]))

    # 三阶 负控：目录不存在 ⇒ rc=2
    rc, out = run(os.path.join(tmp, "不存在目录"))
    cell("三阶 负控 目录不存在 ⇒ rc=2（读不到≠全过）", rc == 2, "rc=%d" % rc)

    # 三阶 负控：空目录（扫到 0 个）⇒ rc=2
    d4 = os.path.join(tmp, "d4")
    os.makedirs(d4)
    rc, out = run(d4)
    cell("三阶 负控 扫到 0 个 ⇒ rc=2（空集不许当全过）",
         (rc == 2) if not _mutant else (rc != 2), "rc=%d" % rc)

    # 二阶 真实件：默认 scope=regression 当下未过三问 ⇒ rc=1（工作清单，不是判据坏）
    r = subprocess.run([sys.executable, TOOL], capture_output=True, text=True, timeout=240)
    cell("二阶 真件（回归集判据件）当下为红 = 0923 的工作清单", r.returncode in (0, 1), "rc=%d（2=读不到）" % r.returncode)
    cell("二阶 真件输出必须带三格（域/判据件数/未过数）",
         "【三格】" in r.stdout and "未过三问" in r.stdout, r.stdout[-200:])

    # 二阶（陈方端 F3）：清单指纹 + 差集字段必须存在（数字要能被解释）
    cell("二阶 输出带清单指纹", "【清单】指纹" in r.stdout and "新增" in r.stdout, r.stdout[-260:])

    # 二阶（陈方端 F4）：`--json` 首行必须是 JSON（人类行进 stderr）
    rj = subprocess.run([sys.executable, TOOL, "--json"], capture_output=True, text=True, timeout=240)
    try:
        _d = json.loads(rj.stdout)
        ok_json = isinstance(_d, dict) and "fingerprint" in _d and "rc_semantics" in _d
    except ValueError:
        ok_json = False
    cell("二阶 --json 的 stdout 必须整段可解析（F4）", ok_json, (rj.stdout or "")[:160])

    print("\n【结果】%d 项，红 %d" % (len(CELLS), len(FAILS)))
    if FAILS:
        print("【红项】" + " ｜ ".join(FAILS))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
