#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0616 判据自测：台账 str/list 混存不得再按字符拆、AC 不得丢原文。

三阶自证（R-20261211：一阶证明坏实现会失败 / 二阶证明修好后通过 / 三阶反例不得误伤）：
  T1 坏实现复现：把 list(str) 的老写法跑一遍，断言它确实拆成字符（证明判据抓得住）
  T2 修后同路径：TASK_REGISTRY 指向沙箱账本，跑 task-amend --add-test-case，断言用例数 +1 而非 +len
  T3 task-update --test-cases 同路径
  T4 task-update --acceptance-criteria：原 AC 保留、类型仍为 str、ac_versions 有 before/after
  T5 反例：本来就是 list 的字段，追加行为不变（不重复、不丢）
用法：python3 tools/_test-ledger-field-types.py  ；退出码 0=全绿
"""
import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
import _ledger_fields as lf  # noqa: E402

PASS, FAIL = [], []


def ck(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(("  ✓ " if cond else "  ✗ ") + name + ("" if cond else f"  ← {detail}"))


def row(**kw):
    base = {"id": "TSK-T-0001", "category": "DEL", "title": "沙箱卡", "status": "open",
            "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
            "dedup_key": "sandbox-1", "origin": "test", "channel": "test",
            "acceptance_criteria": "1) 原判据甲\n2) 原判据乙",
            "test_cases": "T1 原用例一\nT2 原用例二"}
    base.update(kw)
    return base


def sandbox(rows):
    d = tempfile.mkdtemp(prefix="reg-")
    p = os.path.join(d, "task-registry.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return d, p


def last(p):
    rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip().startswith("{")]
    return rows[-1]


print("T1 坏实现复现（老写法 list(str) 必须拆字符）")
bad = list("T1 原用例一\nT2 原用例二")
ck("老写法把字符串拆成单字（判据抓得住）", len(bad) > 5 and bad[0] == "T", f"len={len(bad)}")

print("T2 task-update --test-cases-replace（str 字段不得按字符拆；入口已按 TSK-DEL-0684 收敛到一处）")
d, p = sandbox([row()])
env = dict(os.environ, TASK_REGISTRY=p)
r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                    "--id", "TSK-T-0001", "--reason", "T2 夹具：整份覆盖三条",
                    "--test-cases-replace", "T1 原用例一",
                    "--test-cases-replace", "T2 原用例二",
                    "--test-cases-replace", "T3 新增的第三条验收用例"],
                   capture_output=True, text=True, env=env, cwd=ROOT)
cur = last(p)
ck("命令成功", r.returncode == 0, (r.stdout or r.stderr)[:120])
ck("用例变成 3 条（不是按字符拆）", len(cur.get("test_cases") or []) == 3, str(cur.get("test_cases"))[:120])
ck("原有两条保留", (cur.get("test_cases") or [])[:2] == ["T1 原用例一", "T2 原用例二"], str(cur.get("test_cases"))[:120])

print("T3 task-update --test-cases（同路径）")
d2, p2 = sandbox([row(id="TSK-T-0002")])
env2 = dict(os.environ, TASK_REGISTRY=p2)
r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                    "--id", "TSK-T-0002", "--test-cases", "T4 新增的第四条验收用例"],
                   capture_output=True, text=True, env=env2, cwd=ROOT)
cur2 = last(p2)
ck("命令成功", r.returncode == 0, (r.stdout or r.stderr)[:150])
ck("用例 3 条且无单字", len(cur2.get("test_cases") or []) == 3 and all(len(c) > 1 for c in cur2.get("test_cases") or []),
   str(cur2.get("test_cases"))[:120])

print("T4 task-update --acceptance-criteria（保原文 + 保 str + 留痕）")
r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                    "--id", "TSK-T-0002", "--acceptance-criteria", "3) 新判据丙"],
                   capture_output=True, text=True, env=env2, cwd=ROOT)
cur3 = last(p2)
ac = cur3.get("acceptance_criteria")
ck("命令成功", r.returncode == 0, (r.stdout or r.stderr)[:150])
ck("AC 仍是 str（不是 list）", isinstance(ac, str), type(ac).__name__)
ck("原判据甲/乙都还在", "原判据甲" in str(ac) and "原判据乙" in str(ac), str(ac)[:100])
ck("新判据已追加", "新判据丙" in str(ac), str(ac)[:100])
ck("ac_versions 有 before/after", bool((cur3.get("ac_versions") or [{}])[0].get("old") is not None), str(cur3.get("ac_versions"))[:100])

print("T5 反例：本来就是 list 的 test_cases，整份覆盖后顺序不变（TSK-DEL-0684 后唯一写入路径）")
d3, p3 = sandbox([row(id="TSK-T-0003", test_cases=["A 用例甲", "B 用例乙"], acceptance_criteria=["1) 列表判据"])])
env3 = dict(os.environ, TASK_REGISTRY=p3)
subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                "--id", "TSK-T-0003", "--reason", "T5 夹具：整份覆盖三条",
                "--test-cases-replace", "A 用例甲",
                "--test-cases-replace", "B 用例乙",
                "--test-cases-replace", "C 新增的第三条用例"],
               capture_output=True, text=True, env=env3, cwd=ROOT)
cur4 = last(p3)
ck("list 覆盖为 3 条且顺序不变", cur4.get("test_cases") == ["A 用例甲", "B 用例乙", "C 新增的第三条用例"], str(cur4.get("test_cases"))[:120])


print("T6 task-register 写入侧归一（陈方瑟 15:31：建单入口仍收 str ⇒ 每建一张就是新雷）")
d4, p4 = sandbox([])
env4 = dict(os.environ, TASK_REGISTRY=p4)
payload = {"category": "DEL", "title": "沙箱建单归一验证", "owner_seat": "chenxiaojiu", "goal": "验证写入侧归一", "process_template": "WO-FIX", "dispatcher": "chenxiaojiu", "witness_seat": "chenzhengqi",
           "acceptance_criteria": "1) 判据甲；2) 判据乙", "origin": "test", "channel": "test",
           "dispatcher": "chenxiaojiu", "stage": "开发", "dedup_key": "sandbox-reg-1",
           "test_cases": "T1 用例一;T2 用例二"}
r4 = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-register.py"), "--json",
                     json.dumps(payload, ensure_ascii=False)], capture_output=True, text=True, env=env4, cwd=ROOT)
reg4 = last(p4) if os.path.getsize(p4) else {}
ck("建单成功", r4.returncode == 0, (r4.stdout or r4.stderr)[:150])
ck("写入侧把 str 用例归一成 list", isinstance(reg4.get("test_cases"), list) and len(reg4.get("test_cases")) == 2,
   str(reg4.get("test_cases"))[:80])
ck("AC 写入保持 str", isinstance(reg4.get("acceptance_criteria"), str), type(reg4.get("acceptance_criteria")).__name__)
ck("ts 与用例等长", len(reg4.get("test_cases_ts") or []) == len(reg4.get("test_cases") or []),
   f"{len(reg4.get('test_cases_ts') or [])} vs {len(reg4.get('test_cases') or [])}")

print("T7 task-register AC 传 list（陈方瑟 §7：原 validate 里 ac.strip() 崩，写入侧归一成死分支）")
d5, p5 = sandbox([])
env5 = dict(os.environ, TASK_REGISTRY=p5)
payload2 = {"category": "DEL", "title": "沙箱 AC 传 list 不得崩", "owner_seat": "chenxiaojiu", "goal": "验证死分支打通", "process_template": "WO-FIX", "dispatcher": "chenxiaojiu", "witness_seat": "chenzhengqi",
            "acceptance_criteria": ["判据甲含半角;分号", "判据乙在此"], "origin": "test", "channel": "test",
            "dispatcher": "chenxiaojiu", "stage": "开发", "dedup_key": "sandbox-ac-list-1",
            "test_cases": "T1 用例一\nT2 用例二"}
r5 = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-register.py"), "--json",
                     json.dumps(payload2, ensure_ascii=False)], capture_output=True, text=True, env=env5, cwd=ROOT)
ck("AC 传 list 不再 AttributeError（rc=0）", r5.returncode == 0, (r5.stdout or r5.stderr)[-160:].replace("\n", " "))
reg5 = last(p5) if os.path.getsize(p5) else {}
ck("AC 落库为 str 且两条都在", isinstance(reg5.get("acceptance_criteria"), str)
   and "判据甲含半角;分号" in str(reg5.get("acceptance_criteria")) and "判据乙在此" in str(reg5.get("acceptance_criteria")),
   repr(reg5.get("acceptance_criteria"))[:100])

print("T8 切分口径必须与读侧 task-intent 一致（全角「；」不切条 = B 方案的已知代价）")
ck("全角「；」不切（与 task-intent.py:42 一致）", lf.as_list("T1 甲；T2 乙") == ["T1 甲；T2 乙"], str(lf.as_list("T1 甲；T2 乙")))
ck("半角 ; 切分", lf.as_list("T1 甲;T2 乙") == ["T1 甲", "T2 乙"], str(lf.as_list("T1 甲;T2 乙")))
ck("换行切分", lf.as_list("T1 甲\nT2 乙") == ["T1 甲", "T2 乙"], str(lf.as_list("T1 甲\nT2 乙")))


print("T9 task-register AC 传 None / dict / 数字（陈方瑟 15:40：别只测 list 和 str）")
for label, acv, expect in (("None", None, "缺 AC 应被拒"), ("dict", {"a": 1}, "dict 不得抛异常"),
                           ("数字", 12345, "数字不得抛异常")):
    d9 = tempfile.mkdtemp(); p9 = os.path.join(d9, "task-registry.jsonl")
    env9 = dict(os.environ, TASK_REGISTRY=p9)
    pay = {"category": "DEL", "title": "沙箱 AC 异常类型", "owner_seat": "chenxiaojiu", "goal": "x", "process_template": "WO-FIX", "dispatcher": "chenxiaojiu", "witness_seat": "chenzhengqi",
           "acceptance_criteria": acv, "origin": "test", "channel": "test",
           "dispatcher": "chenxiaojiu", "stage": "开发", "dedup_key": "sbx-ac-" + str(label),
           "test_cases": ["用例甲足够长的一条"]}
    r9 = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-register.py"), "--json",
                         json.dumps(pay, ensure_ascii=False)], capture_output=True, text=True, env=env9, cwd=ROOT)
    crashed = "Traceback" in (r9.stderr or "") or r9.returncode not in (0, 1, 2, 3, 10)
    if label == "None":
        ck(f"AC={label} 被校验拒绝（{expect}）", r9.returncode != 0 and not crashed, f"rc={r9.returncode}")
    else:
        ck(f"AC={label} 不抛异常（{expect}）", not crashed, (r9.stderr or "")[-120:])


print("T10 test_cases 传 dict / 数字：必须拒收，不许把 repr 当用例（陈方瑟 15:42 A）")
for label, tcv in (("dict", {"a": "T1 甲"}), ("数字", 123)):
    dq = tempfile.mkdtemp(); pq = os.path.join(dq, "task-registry.jsonl")
    envq = dict(os.environ, TASK_REGISTRY=pq)
    payq = {"category": "DEL", "title": "沙箱 test_cases 异常类型", "owner_seat": "chenxiaojiu", "goal": "x", "process_template": "WO-FIX", "dispatcher": "chenxiaojiu", "witness_seat": "chenzhengqi",
            "acceptance_criteria": "1) 判据甲足够长可以过校验；2) 判据乙也在这里",
            # ★ 2026-11-29T18:1x 夹具漂移：原来缺 process_template（现为必填）、且 dispatcher 写成
        #   `chenxiaojiu/DP`（"ag/分身"串，已不在有效 ag_id 表里）⇒ 建单被拒 ⇒ 账本文件不存在
        #   ⇒ 本件直接 FileNotFoundError **崩**（不是失败，是崩：崩了看板把它当"没跑"）。
        "process_template": "WO-FIX", "dispatcher": "chenxiaojiu",
        # 自领单（owner_seat == dispatcher）现在要求见证席，否则 E_WITNESS_REQUIRED
        "witness_seat": "chenzhengqi",
        "origin": "t", "channel": "t", "stage": "开发",
            "dedup_key": "sbx-tc-" + label, "test_cases": tcv}
    rq = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-register.py"), "--json",
                         json.dumps(payq, ensure_ascii=False)], capture_output=True, text=True, env=envq, cwd=ROOT)
    _sz = os.path.getsize(pq) if os.path.exists(pq) else 0
    ck(f"test_cases={label} 被拒收（rc!=0 且台账无行）", rq.returncode != 0 and _sz == 0,
       f"rc={rq.returncode} size={_sz}")

print("T11 建单与补录对重复用例同一口径（陈方瑟 15:42 B）")
dr = tempfile.mkdtemp(); pr = os.path.join(dr, "task-registry.jsonl")
envr = dict(os.environ, TASK_REGISTRY=pr)
payr = {"category": "DEL", "title": "沙箱重复用例口径", "owner_seat": "chenxiaojiu", "goal": "x",
        "acceptance_criteria": "1) 判据甲足够长可以过校验；2) 判据乙也在这里",
        # ★ 2026-11-29T18:1x 夹具漂移（T11 这份）：task-register 现在必填 process_template；
        #   dispatcher 不许写成 "ag/分身" 串（不在有效 ag_id 表里）；自领单还要求见证席。
        "process_template": "WO-FIX", "dispatcher": "chenxiaojiu", "witness_seat": "chenzhengqi",
        "origin": "t", "channel": "t", "stage": "开发",
        "dedup_key": "sbx-dup-1", "test_cases": "T1 甲;T1 甲"}
rr = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-register.py"), "--json",
                     json.dumps(payr, ensure_ascii=False)], capture_output=True, text=True, env=envr, cwd=ROOT)
regr = last(pr) if os.path.getsize(pr) else {}
ck("建单也去重（1 条而不是 2 条）", regr.get("test_cases") == ["T1 甲"], str(regr.get("test_cases")))
subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-amend.py"), "--id", "TSK-DEL-0001",
                "--add-test-case", "T1 甲", "--by-session", "sandbox"], capture_output=True, text=True, env=envr, cwd=ROOT)
amr = last(pr) if os.path.getsize(pr) else {}
ck("补录同一用例不重复追加", amr.get("test_cases") == ["T1 甲"], str(amr.get("test_cases")))

print("T12 并发三个追加不得丢更新（陈方瑟 15:42 第 3 条：读-改-写全程持锁；入口=task-update.py 唯一真源）")
dc = tempfile.mkdtemp(); pc = os.path.join(dc, "task-registry.jsonl")
base = {"id": "TSK-T-9001", "category": "DEL", "title": "并发沙箱", "status": "open",
        "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
        "dedup_key": "conc-1", "origin": "t", "channel": "t",
        "acceptance_criteria": "1) 判据甲足够长", "test_cases": ["初始用例一条够长"], "test_cases_ts": ["TS_UNKNOWN"]}
open(pc, "w", encoding="utf-8").write(json.dumps(base, ensure_ascii=False) + "\n")
envc = dict(os.environ, TASK_REGISTRY=pc)
# ★ 2026-11-29T18:1x：`--add-test-case` 已按 VP 裁定 1064 从 task-amend **存档移除**（只留拒绝，现返 64）
#   ⇒ 这条并发断言原来测的是一个不存在的入口（rc 全 64）。改用唯一真源 task-update.py --test-cases。
procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tools/task-update.py"), "--id", "TSK-T-9001",
                           "--test-cases", f"并发追加用例编号{i}足够长"],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=envc) for i in (1, 2, 3)]
codes = [p.wait() for p in procs]
conc = last(pc)["test_cases"]
ck("三进程 rc 全 0", codes == [0, 0, 0], str(codes))
ck("三个追加都不丢（4 条）", len(conc) == 4, f"{len(conc)} 条：{conc}")


print("T13 task-update 同 id 并发写不丢（陈方瑟 15:44 给的 repro）")
du = tempfile.mkdtemp(); pu = os.path.join(du, "task-registry.jsonl")
base_u = {"id": "TSK-T-9101", "category": "DEL", "title": "并发写沙箱", "status": "open",
          "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
          "dedup_key": "conc-upd-1", "origin": "t", "channel": "t",
          "acceptance_criteria": "1) 判据甲足够长", "test_cases": ["初始用例一条够长"],
          "test_cases_ts": ["TS_UNKNOWN"], "change_history": []}
open(pu, "w", encoding="utf-8").write(json.dumps(base_u, ensure_ascii=False) + "\n")
envu = dict(os.environ, TASK_REGISTRY=pu)
pu_procs = [subprocess.Popen([sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                              "--id", "TSK-T-9101", "--note", f"并发探针{n}"],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=envu) for n in ("A", "B")]
u_codes = [p.wait() for p in pu_procs]
u_notes = [h.get("reason") for h in (last(pu).get("change_history") or []) if h.get("action") == "note"]
ck("两进程 rc 全 0", u_codes == [0, 0], str(u_codes))
ck("两条 note 都在（不静默丢）", "并发探针A" in u_notes and "并发探针B" in u_notes, str(u_notes))


print("T14 跨工具并发：amend 加用例 与 update 写 note 同写一张卡，两边都不丢（陈方瑟 15:48 实测形状）")
dx = tempfile.mkdtemp(); px = os.path.join(dx, "task-registry.jsonl")
base_x = {"id": "TSK-T-9201", "category": "DEL", "title": "跨工具并发沙箱", "status": "open",
          "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
          "dedup_key": "conc-x-1", "origin": "t", "channel": "t",
          "acceptance_criteria": "1) 判据甲足够长", "test_cases": ["初始用例一条够长"],
          "test_cases_ts": ["TS_UNKNOWN"], "change_history": []}
open(px, "w", encoding="utf-8").write(json.dumps(base_x, ensure_ascii=False) + "\n")
envx = dict(os.environ, TASK_REGISTRY=px)
# ★ 2026-11-29T18:2x：amend 的 --add-test-case 已存档移除 ⇒ 跨工具并发改测 update(用例) × update(note)
pa = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools/task-update.py"), "--id", "TSK-T-9201",
                       "--test-cases", "跨工具并发追加用例足够长"],
                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=envx)
pb = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools/task-update.py"), "--id", "TSK-T-9201",
                       "--note", "跨工具并发写入的note"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                      text=True, env=envx)
x_codes = [pa.wait(), pb.wait()]
xr = last(px)
x_cases = xr.get("test_cases") or []
x_notes = [h.get("reason") for h in (xr.get("change_history") or []) if h.get("action") == "note"]
ck("两进程 rc 全 0", x_codes == [0, 0], str(x_codes))
ck("用例落了（2 条）", len(x_cases) == 2, str(x_cases))
ck("note 也落了", any("跨工具并发" in str(n) for n in x_notes), str(x_notes))

print("T15 锁路径单一来源：amend 与 update 必须指向同一把锁文件")
# 2026-11-27（陈方瑟 15:58）：原来这里两条是 grep 源码文本（「有没有这串字」），
# 证明不了「两工具用同一把锁」「amble 不会自锁」。改成运行时取值 + 行为判据（见下）。


def _load_mod(name, fname):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, "tools", fname))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


_upd = _load_mod("_tu_probe", "task-update.py")
_amd = _load_mod("_ta_probe", "task-amend.py")
ck("运行时：两工具的锁路径值相同（==，跨模块不同对象）",
   getattr(_upd, "_LOCK_PATH", None) == getattr(_amd, "_LOCK_PATH", None) is not None,
   f"update={getattr(_upd, '_LOCK_PATH', None)} amend={getattr(_amd, '_LOCK_PATH', None)}")
ck("运行时：锁文件名就是 .task-registry.lock",
   os.path.basename(_upd._LOCK_PATH) == os.path.basename(_amd._LOCK_PATH) == ".task-registry.lock",
   f"{os.path.basename(_upd._LOCK_PATH)} / {os.path.basename(_amd._LOCK_PATH)}")

print("T15b 跨进程互斥（**不覆盖嵌套调用**，嵌套见 T15c）：连调 acquire 后锁仍被持有，release 后放开")
# ★ 变异实验如实记录（我做过了，结论对我不利，所以写在这里）：
#   把 acquire 里的 `if _LOCK_FH is not None: return` 删掉，本用例**仍然绿**。
#   原因：第二次 open 覆盖 _LOCK_FH 时旧 fd 被回收、锁瞬时释放，但紧接着对新 fd flock 又拿回来了
#   ⇒ 净效果"锁还在"，行为不可观测。
#   ⇒ 因此本用例**不能**证明「early return 存在」，只证明「跨进程互斥 + 不泄漏」。
#   ★ 但陈方瑟 16:04 纠正了我的推断链条：不红只说明**本用例不覆盖嵌套调用**，
#     不能推出「early return 不是防线」——在 task-update 里 main 持锁 + append_row 调
#     _task_registry_flock，嵌套是真实路径，删掉 early return 就会自己等自己（她实测 1.51s TimeoutError）。
#     所以另立 T15c 覆盖嵌套。
_lt = tempfile.mkdtemp()
_lp = os.path.join(_lt, ".task-registry.lock")
_amd2 = _load_mod("_ta_probe2", "task-amend.py")
_amd2._LOCK_PATH = _lp
_amd2.acquire_registry_lock()
_amd2.acquire_registry_lock()          # 第二次：可重入则不该影响外层锁


def _probe_lock(path):
    """子进程尝试拿同一把锁：0=拿到了（说明锁已丢）／1=被挡（说明仍被持有）。"""
    code = ("import fcntl,sys\n"
            "f=open(sys.argv[1],'w')\n"
            "try:\n"
            "    fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
            "except OSError:\n"
            "    sys.exit(1)\n"
            "sys.exit(0)\n")
    return subprocess.run([sys.executable, "-c", code, path], capture_output=True, text=True).returncode


_held = _probe_lock(_lp)
ck("两次 acquire 后外层锁仍被持有（别的进程拿不到）", _held == 1, f"probe rc={_held}（0=锁已丢）")
_amd2.release_registry_lock()
_after = _probe_lock(_lp)
ck("释放后别的进程能拿到（锁确实被释放，不是泄漏）", _after == 0, f"probe rc={_after}")

import time as _t
print("T15c task-update 嵌套锁调用：外层持锁后内层必须复用同一 fd（陈方瑟 16:04 判据）")
_nt = tempfile.mkdtemp()
_tu2 = _load_mod("_tu_probe2", "task-update.py")
_tu2.TASK_REG_LOCK = os.path.join(_nt, ".task-registry.lock")
_tu2._LOCK_PATH = _tu2.TASK_REG_LOCK
_tu2._LOCK_FH = None
_tu2._acquire_process_lock()
_outer_fd = _tu2._LOCK_FH.fileno()
_t1 = _t.time()
_inner_fd = _tu2._task_registry_flock(timeout=1.0)
_dt2 = _t.time() - _t1
ck("内层调用 < 0.2s 返回（不自锁）", _dt2 < 0.2, f"{_dt2:.3f}s")
ck("内层复用的是外层 fd（同一把锁对象）", _inner_fd == _outer_fd, f"inner={_inner_fd} outer={_outer_fd}")
_tu2._release_process_lock()

print("T15d 锁入口分流：漏持锁立即报错（不等 timeout）＋ 真竞争才等锁（陈方瑟 16:08 判据）")
# 情形 A：本进程没走 _acquire_process_lock，锁也没人持有 ⇒ 编程错误，必须立即 RuntimeError
_lt2 = tempfile.mkdtemp(); _lp2 = os.path.join(_lt2, ".task-registry.lock")
_tu2.TASK_REG_LOCK = _lp2
_tu2._LOCK_PATH = _lp2
_tu2._LOCK_FH = None
_t0a = _t.time()
try:
    _tu2._task_registry_flock(timeout=30)          # 给 30s：若实现是"等满超时"，这条会明显慢
    _a_raised, _a_msg = False, ""
except RuntimeError as _e:
    _a_raised, _a_msg = True, str(_e)
_a_dt = _t.time() - _t0a
ck("漏持锁调用 < 0.2s 立即 RuntimeError（不白等 timeout）", _a_raised and _a_dt < 0.2, f"{_a_dt:.3f}s raised={_a_raised}")
ck("错误消息指路（_acquire_process_lock）", "_acquire_process_lock" in _a_msg, _a_msg[:80])

# 情形 B：别的进程真持锁 ⇒ 这是正常竞争，应带超时等待后 TimeoutError（而不是 RuntimeError）
_holder = subprocess.Popen([sys.executable, "-c",
                            "import fcntl,sys,time\n"
                            "f=open(sys.argv[1],'w')\n"
                            "fcntl.flock(f,fcntl.LOCK_EX)\n"
                            "time.sleep(3)\n", _lp2],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
_t.sleep(0.4)
_tu2._LOCK_FH = None
_t0b = _t.time()
try:
    _tu2._task_registry_flock(timeout=0.3)
    _b_kind = "none"
except TimeoutError:
    _b_kind = "timeout"
except RuntimeError:
    _b_kind = "runtime"
_b_dt = _t.time() - _t0b
_holder.kill()
ck("他进程持锁 ⇒ TimeoutError（正常竞争，不误判为编程错误）", _b_kind == "timeout", f"kind={_b_kind} {_b_dt:.2f}s")

print("T15e RuntimeError 分支不得泄漏锁（陈方瑟 16:09 补验：漏 close 会让后续所有写入白等）")
_leak = tempfile.mkdtemp(); _lpl = os.path.join(_leak, ".task-registry.lock")
_tu3 = _load_mod("_tu_probe3", "task-update.py")
_tu3.TASK_REG_LOCK = _lpl
_tu3._LOCK_PATH = _lpl
_tu3._LOCK_FH = None
try:
    _tu3._task_registry_flock(timeout=30)
except RuntimeError:
    pass
_t0c = _t.time()
_probe_rc = subprocess.run([sys.executable, "-c",
                            "import fcntl,sys\n"
                            "f=open(sys.argv[1],'w')\n"
                            "fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)\n"
                            "sys.exit(0)\n", _lpl], capture_output=True, text=True).returncode
_probe_dt = _t.time() - _t0c
ck("报错后锁没被占住（子进程能立即拿到）", _probe_rc == 0 and _probe_dt < 1.0, f"rc={_probe_rc} {_probe_dt:.2f}s")

print("T20 task-amend --set-ac 对 list 型 AC：old 必须归一为 str（陈方瑟 16:12 实测 TSK-DEL-0535 的活 bug）")
_la = tempfile.mkdtemp(); _par = os.path.join(_la, "task-registry.jsonl")
_listac = {"id": "TSK-T-9401", "category": "DEL", "title": "AC 是 list 的卡", "status": "open",
           "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
           "dedup_key": "list-ac-1", "origin": "t", "channel": "t",
           "acceptance_criteria": ["判据甲足够长的第一条", "判据乙足够长的第二条", "  ", "判据丁足够长的第四条"],
           "test_cases": ["初始用例一条够长"], "test_cases_ts": ["TS_UNKNOWN"], "change_history": []}
open(_par, "w", encoding="utf-8").write(json.dumps(_listac, ensure_ascii=False) + "\n")
_ra = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-amend.py"), "--id", "TSK-T-9401",
                      "--set-ac", "沙箱验证用的一条新判据内容", "--ac-reason", "沙箱",
                      "--by-session", "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"],
                     capture_output=True, text=True, env=dict(os.environ, TASK_REGISTRY=_par), cwd=ROOT)
_rowa = last(_par)
_ver = (_rowa.get("ac_versions") or [{}])[-1]
ck("old 归一为 str（不再是 list）", isinstance(_ver.get("old"), str), type(_ver.get("old")).__name__)
ck("old 保留全部非空条目（3 条，空串已剔）",
   isinstance(_ver.get("old"), str) and _ver["old"].count("\n") == 2, repr(_ver.get("old"))[:70])
ck("new 也是 str", isinstance(_ver.get("new"), str), type(_ver.get("new")).__name__)
ck("消息分开报条数与字数（不再把条数当字数）",
   "条数 3→1" in (_ra.stdout or "") and "字数" in (_ra.stdout or ""), (_ra.stdout or "")[:120])

# ★ 2026-11-27（陈方瑟 16:14）：str 型 AC 的 old 必须**逐字保真**（分号不得被换成换行），
# 否则 ac_versions 记的不是"改前是什么"、回滚也回不到原 hash。这条在修前会红，正好证明能红。
_lb = tempfile.mkdtemp(); _pbs = os.path.join(_lb, "task-registry.jsonl")
_raw = "1. 权限; 2. 自动入会; 3. 发送文本消息; 4. bot leave; 5. 验收：连跑两次"
_sac = {"id": "TSK-T-9402", "category": "DEL", "title": "AC 含分号的卡", "status": "open",
        "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
        "dedup_key": "semi-ac-1", "origin": "t", "channel": "t", "acceptance_criteria": _raw,
        "test_cases": ["初始用例一条够长"], "test_cases_ts": ["TS_UNKNOWN"], "change_history": []}
open(_pbs, "w", encoding="utf-8").write(json.dumps(_sac, ensure_ascii=False) + "\n")
_rbs = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-amend.py"), "--id", "TSK-T-9402",
                       "--set-ac", "新的判据内容够长一条", "--ac-reason", "沙箱",
                       "--by-session", "session-f601be3a-e19a-4cdd-9925-d5f1dae074d6"],
                      capture_output=True, text=True, env=dict(os.environ, TASK_REGISTRY=_pbs), cwd=ROOT)
_vb = (last(_pbs).get("ac_versions") or [{}])[-1]
ck("str 型 AC：ac_versions.old 与变更前**逐字相等**（分号原样保留）",
   _vb.get("old") == _raw, f"eq={_vb.get('old') == _raw} 分号数={str(_vb.get('old')).count(';')} 换行数={str(_vb.get('old')).count(chr(10))}")

print("T21 结构化用例（dict 元素）不得被追加动作拍平（陈方瑟 16:16 实测 TSK-DEL-0581 静默损坏）")
_ls = tempfile.mkdtemp(); _pst = os.path.join(_ls, "task-registry.jsonl")
_struct = {"id": "TSK-T-9501", "category": "DEL", "title": "结构化用例卡", "status": "open",
           "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
           "dedup_key": "struct-1", "origin": "t", "channel": "t",
           "acceptance_criteria": "1) 判据甲足够长",
           "test_cases": [{"id": "T1", "desc": "结构化甲", "expect": "ok"}, "普通用例一条够长",
                          {"id": "T2", "desc": "结构化乙", "expect": "ok"}],
           "test_cases_ts": ["TS_UNKNOWN", "TS_UNKNOWN", "TS_UNKNOWN"], "change_history": []}
open(_pst, "w", encoding="utf-8").write(json.dumps(_struct, ensure_ascii=False) + "\n")
_envs = dict(os.environ, TASK_REGISTRY=_pst)
# ★ 2026-11-29T18:2x：`--add-test-case` 已存档移除 ⇒ 本组断言改测**唯一真源** task-update.py --test-cases
_rs = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-update.py"), "--id", "TSK-T-9501",
                      "--test-cases", "新追加的常规用例足够长"],
                     capture_output=True, text=True, env=_envs, cwd=ROOT)
# ★ 2026-11-29T18:2x 判据改口径（criterion_changed）：原来测的是"amend 拒绝拍平"，
#   现在 append 入口只剩 task-update.py（amend 的 --add-test-case 已存档移除）⇒
#   要测的是**在唯一真源上追加之后，原有 dict 用例仍然一条不少、形状不变**。
ck("唯一真源上追加成功（rc=0）", _rs.returncode == 0, (_rs.stdout or "")[:120])
_cases2 = last(_pst).get("test_cases") or []
ck("追加后结构化用例仍在（dict 2 条，不拍平成 str）",
   sum(1 for c in _cases2 if isinstance(c, dict)) == 2,
   "dict=%d cases=%s" % (sum(1 for c in _cases2 if isinstance(c, dict)), str(_cases2)[:100]))
ck("原三条逐字保留在前三位（顺序与内容都不许变）",
   _cases2[:3] == _struct["test_cases"], str(_cases2[:3])[:120])
ck("新用例已追加（共 4 条）", len(_cases2) == 4, str(len(_cases2)))

print("T22 as_list(strict) 是元素级严格：list 里的非 str 元素必须拒收")
try:
    _lfmod = _load_mod("_lf_probe", "_ledger_fields.py")
    _lfmod.as_list(["ok", {"id": "T1"}], strict=True)
    _strict_raised = False
except Exception as _e:
    _strict_raised = type(_e).__name__ == "FieldTypeError"
ck("list 含 dict + strict ⇒ FieldTypeError", _strict_raised)
ck("append_case 保真（dict 元素逐字保留）",
   _lfmod.append_case([{"id": "T1"}, "a"], "b")[0] == [{"id": "T1"}, "a", "b"],
   str(_lfmod.append_case([{"id": "T1"}, "a"], "b")[0]))

print("T16 半行注入：读侧行为必须一致（不崩 + 有告警），坏行由体检工具点名（陈方瑟 15:50 判据）")
dh = tempfile.mkdtemp(); ph = os.path.join(dh, "task-registry.jsonl")
with open(ph, "w", encoding="utf-8") as fh:
    fh.write(json.dumps({"id": "TSK-T-9301", "category": "DEL", "title": "半行沙箱", "status": "open",
                         "owner_seat": "chenxiaojiu", "dispatcher": "chenxiaojiu", "stage": "开发",
                         "dedup_key": "half-1", "origin": "t", "channel": "t",
                         "acceptance_criteria": "1) 判据甲足够长", "test_cases": ["初始用例一条够长"],
                         "test_cases_ts": ["TS_UNKNOWN"], "change_history": []}, ensure_ascii=False) + "\n")
    fh.write('{"id": "TSK-T-9BAD", "title": "半行, "stage": "开发"')   # 无尾换行 + 非法 JSON
envh = dict(os.environ, TASK_REGISTRY=ph)
h_upd = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-update.py"),
                        "--id", "TSK-T-9301", "--note", "半行注入下的写入探针"],
                       capture_output=True, text=True, env=envh, cwd=ROOT)
ck("task-update 不再崩（无 traceback、rc=0）",
   h_upd.returncode == 0 and "Traceback" not in (h_upd.stderr or ""), (h_upd.stderr or "")[-160:])
ck("task-update 对坏行有告警（不静默）", "第 2 行非法" in (h_upd.stderr or ""), (h_upd.stderr or "")[:120])
h_amd = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-amend.py"), "--id", "TSK-T-9301",
                        "--add-test-case", "半行注入下的追加用例足够长", "--by-session", "sandbox"],
                       capture_output=True, text=True, env=envh, cwd=ROOT)
ck("task-amend 也有同样的告警", "第 2 行非法" in (h_amd.stderr or ""), (h_amd.stderr or "")[:120])
h_chk = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-ledger-check.py")],
                       capture_output=True, text=True, env=envh, cwd=ROOT)
ck("体检工具点名行号且 rc=1", h_chk.returncode == 1 and "第 2 行" in (h_chk.stdout or ""), (h_chk.stdout or "")[:160])
h_chk2 = subprocess.run([sys.executable, os.path.join(ROOT, "tools/task-ledger-check.py"), "--json"],
                        capture_output=True, text=True, env=envh, cwd=ROOT)
badjson = json.loads(h_chk2.stdout) if h_chk2.stdout.strip().startswith("{") else {}
ck("--json 给出坏行结构（line/err/head）",
   bool(badjson.get("bad")) and badjson["bad"][0].get("line") == 2, str(badjson.get("bad"))[:120])

print("T17 锁路径兜底死分支已删（陈方瑟 15:50：TASK_REG_LOCK 必然已定义，else 走不到）")
ck("运行时：update._LOCK_PATH is TASK_REG_LOCK（同一对象，兜底分支已删）",
   _upd._LOCK_PATH is _upd.TASK_REG_LOCK,
   f"{_upd._LOCK_PATH!r} is {_upd.TASK_REG_LOCK!r} -> {_upd._LOCK_PATH is _upd.TASK_REG_LOCK}")


print("T18 生产审计工具也要可见坏行（陈方瑟 15:58 残留 1）")
da = tempfile.mkdtemp(); pa2 = os.path.join(da, "task-registry.jsonl")
with open(pa2, "w", encoding="utf-8") as fa:
    fa.write(json.dumps({"id": "TSK-DEC-9001", "category": "DEC", "title": "审计沙箱", "status": "closed",
                         "deliverables": [], "change_history": []}, ensure_ascii=False) + "\n")
    fa.write('{"id": "BAD, "x": 1')
a_env = dict(os.environ, DEC_AUDIT_REGISTRY=pa2)
a_run = subprocess.run([sys.executable, os.path.join(ROOT, "tools/_audit-dec-anchors.py"), "--json"],
                       capture_output=True, text=True, env=a_env, cwd=ROOT)
ck("审计工具对坏行有告警", "第 2 行非法" in (a_run.stderr or ""), (a_run.stderr or "")[:100])
aj = json.loads(a_run.stdout) if (a_run.stdout or "").strip().startswith("{") else {}
ck("机读汇总带 registry_bad_lines=1", aj.get("registry_bad_lines") == 1, str(aj.get("registry_bad_lines")))

# 2026-11-27（陈方瑟 16:00 用变异证明）：原 T19 是「自我满足断言」——
# 它 grep 的那串字就写在它自己这一行，把 T17 的真实断言从 is 改回 == 后 T19 仍然绿。
# ⇒ 已删除。守「T17 用 is」的只能是一条真正执行 is 的断言（T17 自己），grep 源码守不住语义。
# 教训写在这里而不是写成一条假绿的用例。

print(f"\n结果：{len(PASS)} 通过 / {len(FAIL)} 失败")
if FAIL:
    print("失败项：" + "、".join(FAIL))
sys.exit(0 if not FAIL else 1)
