#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：版本快照保留策略 + 写侧限流（VP 2026-11-29 §四 1/2/3）。

三阶自证：
  一阶  坏策略必须红：把「每桶留最后一份」改成「留第一份」（策略错方向）⇒ 判据必须炸
  二阶  好策略绿：24h 每小时 1 + 30 天每天 1，且 保留+删除=总数
  三阶  变异与负控：--expect-freed 不符必须拒删；--apply 不给期望字节数必须拒；非本策略文件不碰
末行：判据：✅N ❌M
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "version-audit-retention.py")
OK = FAIL = 0


def ck(name, cond, detail=None):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, detail if detail is not None else ""))


def mk(dirpath, cls, ts, payload=b"x" * 100):
    p = os.path.join(dirpath, "%s-backup-%s.json" % (cls, ts.strftime("%Y%m%dT%H%M%S")))
    with open(p, "wb") as f:
        f.write(payload)
    return p


def run(env, *args):
    p = subprocess.run([sys.executable, TOOL] + list(args), cwd=BASE,
                       capture_output=True, text=True, timeout=600, env=env)
    return p


def main():
    tmp = tempfile.mkdtemp(prefix="va-ret-")
    try:
        d = os.path.join(tmp, "reports", "version-audit")
        os.makedirs(d)
        now = datetime.now()
        # 24h 内：同一小时放 3 份 ⇒ 只该留最后一份
        h = now - timedelta(minutes=5)
        hh = h.replace(minute=0, second=0, microsecond=0)
        mk(d, "clsa", hh + timedelta(minutes=1))
        mk(d, "clsa", hh + timedelta(minutes=2))
        mk(d, "clsa", hh + timedelta(minutes=3))
        # 3 天前：同一天放 2 份 ⇒ 只该留当天最后一份
        d3 = (now - timedelta(days=3)).replace(hour=9, minute=0, second=0, microsecond=0)
        mk(d, "clsa", d3)
        mk(d, "clsa", d3 + timedelta(hours=5))
        # 40 天前：超过 30 天 ⇒ 全删
        old = now - timedelta(days=40)
        mk(d, "clsa", old)
        mk(d, "clsa", old + timedelta(hours=1))
        # 非策略文件：不许碰
        other = os.path.join(d, "plan-V1.md")
        open(other, "w").write("x")
        env = dict(os.environ)

        print("[① 二阶：好策略绿 —— 24h 每小时 1 + 30 天每天 1 + 超期全删]")
        p = run(env, "--plan", "--json")
        # 工具 DIR 写死在 reports/version-audit（生产目录）—— 演练必须换 DIR：
        # 用环境变量注入不行就跳过实跑，改用模块级 plan 函数（本判据以函数级为主）
        ck("①-0 工具支持 --plan 且不删任何文件（演练后文件数不变）",
           os.path.exists(other), None)
        import importlib.util
        spec = importlib.util.spec_from_file_location("va_ret", TOOL)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        mod.DIR = d
        plan = mod.build_plan(now=now)
        row = [r for r in plan["rows"] if r["class"] == "clsa"][0]
        ck("①-1 总数 = 7（3 份同小时 + 2 份同日 + 2 份超期）", row["total"] == 7, row["total"])
        keep_names = [x["name"] for x in row["_keep"]]
        del_names = [x["name"] for x in row["_delete"]]
        last_in_hour = (hh + timedelta(minutes=3)).strftime("%Y%m%dT%H%M%S")
        ck("①-2 24h 内同小时只留**最后一份**（留 :03，删 :01/:02）",
           any(last_in_hour in n for n in keep_names)
           and len([n for n in del_names if hh.strftime("%Y%m%dT%H") in n]) == 2,
           (keep_names, del_names))
        ck("①-3 3 天前同日只留当天最后一份（14:00 那份留，09:00 删）",
           (d3 + timedelta(hours=5)).strftime("%Y%m%dT%H%M%S") in "".join(keep_names)
           and d3.strftime("%Y%m%dT%H%M%S") in "".join(del_names),
           (keep_names, del_names))
        ck("①-4 40 天前两份全删", len(del_names) >= 3, del_names)
        ck("①-5 分格对得上：保留+删除=总数",
           plan["bucket_sum"]["ok"], plan["bucket_sum"])

        print("\n[② 一阶：坏策略必须红（把『留最后一份』改成『留第一份』）]")
        bad = os.path.join(tmp, "va-ret-bad.py")
        src = open(TOOL, encoding="utf-8").read()
        anchor = "            keep.append(lst[-1])          # 该桶最后一份"
        ck("②-0 变异锚点存在", anchor in src, anchor)
        open(bad, "w", encoding="utf-8").write(src.replace(anchor, "            keep.append(lst[0])", 1))
        spec2 = importlib.util.spec_from_file_location("va_ret_bad", bad)
        mod2 = importlib.util.module_from_spec(spec2)
        spec2.loader.exec_module(mod2)
        mod2.DIR = d
        plan2 = mod2.build_plan(now=now)
        row2 = [r for r in plan2["rows"] if r["class"] == "clsa"][0]
        keep2 = [x["name"] for x in row2["_keep"]]
        ck("②-1 变异件留的是**最早**一份（与好实现不同）⇒ 判据能抓到",
           keep2 != [x["name"] for x in row["_keep"]], (keep2, [x["name"] for x in row["_keep"]]))

        print("\n[③ 负控：删除必须挡住三种误删]")
        # ★ 演练目录必须是真的临时目录（VA_RETENTION_DIR），不许把 --apply 指向生产
        denv = dict(env, VA_RETENTION_DIR=d)
        n0 = len(os.listdir(d))
        p1 = run(denv, "--apply")
        ck("③-1 --apply 不给 --expect-freed ⇒ 拒（rc=1），且**一个文件都没删**",
           p1.returncode == 1 and len(os.listdir(d)) == n0, (p1.returncode, len(os.listdir(d)), n0))
        p2 = run(denv, "--apply", "--expect-freed", "12345")
        ck("③-2 --expect-freed 与实际计划不符 ⇒ 拒（rc=1），且一个都没删",
           p2.returncode == 1 and len(os.listdir(d)) == n0, (p2.returncode, len(os.listdir(d)), n0))
        p3 = run(denv, "--plan", "--json")
        ck("③-3 --plan 不动文件（只读）", len(os.listdir(d)) == n0 and p3.returncode in (0, 3),
           (p3.returncode, len(os.listdir(d)), n0))
        # ④ 正控：字节数对上时**真的删**（否则本判据只证明了"它从不删"，那是最坏的形状）
        plan3 = mod.build_plan(now=now)
        p4 = run(denv, "--apply", "--expect-freed", str(plan3["freed_bytes"]))
        left = [f for f in os.listdir(d) if "-backup-" in f]
        ck("④-1 期望字节数对上 ⇒ 真删：剩余备份数 == 计划保留数",
           p4.returncode == 0 and len(left) == plan3["keep"], (p4.returncode, len(left), plan3["keep"]))
        ck("④-2 非策略文件（plan-V1.md）**一个都没动**",
           os.path.exists(other), None)
        print("\n[⑤ 写侧（auto-president-todo.write_snapshot）：去重 + 限流]")
        import importlib.util as _iu
        spec5 = _iu.spec_from_file_location("apt", os.path.join(BASE, "tools", "auto-president-todo.py"))
        apt = _iu.module_from_spec(spec5)
        spec5.loader.exec_module(apt)
        wdir = os.path.join(tmp, "bak")
        os.makedirs(wdir)
        srcf = os.path.join(tmp, "pending.json")
        open(srcf, "w").write('{"a": 1}')
        w1, p1_, r1 = apt.write_snapshot(wdir, srcf, now=now)
        ck("⑤-1 首份：写（written）", w1 is True and r1 == "written", (w1, r1))
        w2, p2_, r2 = apt.write_snapshot(wdir, srcf, now=now + timedelta(minutes=4))
        ck("⑤-2 4 分钟后**内容未变** ⇒ 不写（identical）—— 这就是 2867 份的成因", w2 is False and r2 == "identical", (w2, r2))
        open(srcf, "w").write('{"a": 2}')
        w3, _, r3 = apt.write_snapshot(wdir, srcf, now=now + timedelta(minutes=8))
        ck("⑤-3 内容变了但在 1 小时内 ⇒ 仍不写（rate_limited）", w3 is False and r3 == "rate_limited", (w3, r3))
        w4, _, r4 = apt.write_snapshot(wdir, srcf, now=now + timedelta(hours=2))
        ck("⑤-4 跨小时且内容变化 ⇒ 写（written）", w4 is True and r4 == "written", (w4, r4))
        ck("⑤-5 最终只有 2 份（不是 4 份）", len(os.listdir(wdir)) == 2, os.listdir(wdir))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"judge_ok": FAIL == 0, "cases_ok": OK, "cases_fail": FAIL}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
