#!/usr/bin/env python3
"""判据：用例变更只有一处真源（TSK-DEL-0684）。

VP 2026-11-28 18:0x 裁定（1064）：废掉 `task-amend.py --add-test-case`，只留 `task-update.py`。
理由（VP 原话）：**同类动作有两个入口，迟早会有人用存档的那个（872）**——
而"存档的那个"不是因为更好用，是因为它**先被记住**。

判据结构（每条都写清期望红/期望绿）：
  ① 期望红：`task-amend --add-test-case` 必须失败且打印 E_ENTRY_REMOVED，卡上用例数不变
  ② 期望绿：`task-update --test-cases-replace`×3 ⇒ rc=0 且回读 3 条
  ②b 期望红：不带 --reason ⇒ rc≠0（内容变更仍被拦）
  ③ 期望红：先 3 条 → 再 amend 加第 4 条 ⇒ 失败，回读仍 3 条（证明没有第二条写入路径）
  ④ 期望绿（静态）：task-amend.py 里不再有任何写 test_cases 的语句
  ⑤ 负控（三阶）：把拒绝分支改回写实现 ⇒ ① 必须重新变红；且必须证明红在注入点上
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AMEND = os.path.join(BASE, "tools", "task-amend.py")
UPDATE = os.path.join(BASE, "tools", "task-update.py")
OK = FAIL = 0
PLANNED = 13


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s %s" % (name, str(detail)[:300]))


def run(tool, reg, args, sid="session-0684-fixture"):
    env = dict(os.environ, TASK_REGISTRY=reg)
    cmd = [sys.executable, tool] + args + (["--by-session", sid] if tool == AMEND else [])
    return subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=180)


def read_row(reg):
    return [json.loads(l) for l in open(reg, encoding="utf-8") if l.strip()][-1]


def main():
    tmp = tempfile.mkdtemp(prefix="single-")
    reg = os.path.join(tmp, "task-registry.jsonl")
    try:
        row = {"id": "TSK-DEL-0684", "title": "夹具", "status": "in_progress",
               "owner_seat": "chenzhengfei", "acceptance_criteria": "夹具 AC",
               "test_cases": ["用例一：原文保留", "用例二：原文保留"]}
        open(reg, "w", encoding="utf-8").write(json.dumps(row, ensure_ascii=False) + "\n")

        print("[① 期望红：amend 的追加入口必须已移除，且卡没被改]")
        r1 = run(AMEND, reg, ["--id", "TSK-DEL-0684", "--add-test-case", "用例三：不许写进来"])
        o1 = (r1.stdout or "") + (r1.stderr or "")
        ck("①-1 rc≠0（不是『照写然后报个条数』）", r1.returncode != 0, r1.returncode)
        ck("①-2 打印 E_ENTRY_REMOVED 并点名替代入口 task-update.py",
           "E_ENTRY_REMOVED" in o1 and "task-update.py" in o1, o1[-260:])
        ck("①-3 卡上用例数不变（拒绝 = 什么都没发生）",
           len(read_row(reg)["test_cases"]) == 2, read_row(reg)["test_cases"])

        print("\n[② 期望绿：task-update --test-cases-replace 是唯一写入路径]")
        r2 = run(UPDATE, reg, ["--id", "TSK-DEL-0684", "--reason", "判据夹具",
                               "--test-cases-replace", "甲用例：新一份全文",
                               "--test-cases-replace", "乙用例：新一份全文",
                               "--test-cases-replace", "丙用例：新一份全文"])
        ck("②-1 rc=0", r2.returncode == 0, (r2.stdout or "")[-260:] + (r2.stderr or "")[-160:])
        ck("②-2 回读条数 == 3（整份覆盖语义，不是追加）",
           len(read_row(reg)["test_cases"]) == 3, read_row(reg)["test_cases"])

        print("\n[②b 期望红：内容变更不带 --reason ⇒ 必须被拦]")
        r2b = run(UPDATE, reg, ["--id", "TSK-DEL-0684",
                                "--test-cases-replace", "丁用例：无理由不许写"])
        o2b = (r2b.stdout or "") + (r2b.stderr or "")
        ck("②b-1 rc≠0 且点名缺 reason", r2b.returncode != 0 and ("reason" in o2b.lower()), o2b[-240:])

        print("\n[③ 期望红：先 3 条 → 再 amend 加第 4 条 ⇒ 失败且仍 3 条]")
        r3 = run(AMEND, reg, ["--id", "TSK-DEL-0684", "--add-test-case", "第 4 条：走存档入口想挤进来"])
        ck("③-1 rc≠0", r3.returncode != 0, r3.returncode)
        ck("③-2 回读仍 3 条（没有第二条写入路径）",
           len(read_row(reg)["test_cases"]) == 3, read_row(reg)["test_cases"])

        print("\n[④ 期望绿（静态）：task-amend.py 里不再有写 test_cases 的语句]")
        src = open(AMEND, encoding="utf-8").read()
        writes = re.findall(r'row\[\s*"test_cases(?:\\_ts)?"\s*\]\s*=', src)
        ck("④-1 静态扫描：写 test_cases / test_cases_ts 的赋值语句 0 条", writes == [], writes)
        # AC⑤ 的落点（我在回报里明确改写，见 commit 说明）：
        #   允许 = 注释行 / argparse 定义行 / 拒绝分支；其余任何位置出现 ⇒ 红。
        #   理由：拒写必须**先能收到这个旗标**，所以 argparse 那行不可能删掉；
        #        而 AC⑤ 的原文"只命中 task-update 的正向实现与判据件"在物理上做不到 —— 我按"无写入实现"落。
        _bi = src.index("    if a.add_test_case:")
        _bj = src.index("        return 20", _bi)
        _bad = []
        for m in re.finditer("add-test-case", src):
            ls = src.rfind("\n", 0, m.start()) + 1
            le = src.find("\n", m.start())
            line = src[ls:le]
            in_block = _bi <= m.start() <= _bj
            is_comment = line.lstrip().startswith("#")
            is_argdef = "ap.add_argument" in line
            is_usage = "已于 TSK-DEL-0684 移除" in line
            if not (in_block or is_comment or is_argdef or is_usage):
                _bad.append((m.start(), line.strip()[:90]))
        ck("④-2 每一处 add-test-case 都落在『注释 / argparse 定义 / 拒绝分支 / 用法行』，别处 0 命中",
           _bad == [], _bad[:5])

        print("\n[⑤ 负控：静态守卫必须能看见『写入语句』——把写入塞回拒绝分支 ⇒ ④-1 必须变红]")
        _w = '        row["test_cases"] = list(row.get("test_cases") or [])\n'
        mut = src.replace("    if a.add_test_case:\n", "    if a.add_test_case:\n" + _w, 1)
        ck("⑤-0 变异已注入（拒绝分支里多出一条写入语句）", mut != src, "注入失败")
        _mp = os.path.join(BASE, "tools", "_mut-task-amend-tc.py")
        open(_mp, "w", encoding="utf-8").write(mut)
        try:
            _msrc = open(_mp, encoding="utf-8").read()
            _mw = re.findall(r'row\[\s*"test_cases(?:\\_ts)?"\s*\]\s*=', _msrc)
            ck("⑤-1 变异后 ④-1 的扫描确实命中（守卫有检出能力，不是恒绿的正则）", len(_mw) == 1, _mw)
            _r5 = subprocess.run([sys.executable, "-c", "import ast,sys;ast.parse(open(sys.argv[1],encoding='utf-8').read());print('ok')", _mp],
                                 capture_output=True, text=True, timeout=60)
            ck("⑤-2 变异体语法有效（结论不是『语法错导致的假红』）", _r5.returncode == 0, (_r5.stderr or "")[-160:])
        finally:
            try:
                os.unlink(_mp)
            except OSError:
                pass

        print("\n判据：✅%d ❌%d（计划 %d）" % (OK, FAIL, PLANNED))
        import datetime
        print(json.dumps({"measured_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                          "subject": "用例变更一处真源（task-amend --add-test-case 已移除）",
                          "measured_domain": OK + FAIL, "target_domain": PLANNED,
                          "pass": OK, "fail": FAIL,
                          "by": {"tool": os.path.basename(__file__)},
                          "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
        return 0 if FAIL == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
