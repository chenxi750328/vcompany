#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0572 判据：双向查询（task→commit / commit→task）必须**分别**可判，且断链时必须报错不许静默。

对应卡上三条用例 T1/T2/T3。TDD 顺序：先跑本件 ⇒ 必须全红（被测件不存在），实现后转绿。
★ 本件刻意让"被测件不存在"表现为**红**，而不是"跳过" —— 跳过在一张全红的报表上与"通过"同形。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _judge_guard import guard_begin, guard_end      # ★ 陈方瑟 19:07 §三：跑前跑后取 sha，不同则作废
from _judge_guard import bucket_sum_line, bucket_sum_check   # TSK-DEL-0685 AC⑨
OK = FAIL = 0
TOOL = os.path.join(BASE, "tools", "task-commits.py")


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, detail))


def run(args, env=None):
    e = dict(os.environ)
    e.pop("TASK_REGISTRY", None)
    if env:
        e.update(env)
    r = subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True, timeout=120, env=e)
    return r.returncode, r.stdout, r.stderr


_GUARD = guard_begin([TOOL])


def main():
    print("[⓪ 被测件存在性（不存在 ⇒ 红，不是跳过）]")
    ck("⓪-1 tools/task-commits.py 存在", os.path.exists(TOOL), TOOL)

    tmp = tempfile.mkdtemp(prefix="tc0572-")
    # 夹具：一张带 commits[] 的台账 + 一张不带的台账
    reg_nocommits = os.path.join(tmp, "reg-nocommits.jsonl")
    with open(reg_nocommits, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-DEL-0572", "status": "open"}, ensure_ascii=False) + "\n")
        # ★ 第二张卡：同样无 commits[] 字段，但**没有任何带 trailer 的提交** ——
        #   ⑤-5 靠它证明「⑤-1 的放行来自来源存在，不是恒真放行」。
        f.write(json.dumps({"id": "TSK-DEL-9000", "status": "open"}, ensure_ascii=False) + "\n")
    reg_ok = os.path.join(tmp, "reg-ok.jsonl")
    with open(reg_ok, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-DEL-0572", "status": "open",
                            "commits": ["deadbeefcafe"]}, ensure_ascii=False) + "\n")

    print("\n[① 方向 B：task→commit]")
    rc1, out1, _ = run(["--task", "TSK-DEL-0572", "--json"], {"TASK_REGISTRY": reg_ok})
    ck("①-1 有 commits[] 时 rc=0 且输出 commits 非空",
       rc1 == 0 and "deadbeefcafe" in out1, (rc1, out1[:120]))

    rc2, out2, _ = run(["--task", "TSK-DEL-0572", "--json"], {"TASK_REGISTRY": reg_nocommits})
    # ★ 用例 T1 的"期望红"：台账**没有 commits[] 字段**时必须报错，不许返回空数组当"没有提交"
    ck("①-2 台账无 commits[] 字段 ⇒ rc=2 且明说『方向 B 未落地』（空数组 ≠ 没有提交）",
       rc2 == 2 and "commits[]" in (out2 or "") and "未落地" in (out2 or ""), (rc2, out2[:160]))

    print("\n[② 方向 A：commit→task（按 trailer 取号，不按分支名猜）]")
    # 用本仓库真实历史：找一个带 `Task:` trailer 的提交；没有就是 0 个 ⇒ 也要能说出来
    rc3, out3, _ = run(["--commit", "HEAD", "--json"])
    ck("②-1 对一个提交能给出结论（rc=0 有 task 或 rc=3 明说无 trailer），不许 rc=0 且空",
       (rc3 == 0 and "task" in out3) or (rc3 == 3 and "trailer" in (out3 or "")), (rc3, out3[:160]))

    print("\n[③ 反例自证：判据真的有牙]")
    # mutation：把"无 commits[] 字段 ⇒ rc=2"改成"返回空数组" ⇒ ①-2 必须变红
    if os.path.exists(TOOL):
        src = open(TOOL, encoding="utf-8").read()
        # ★ 变异必须改到**判定那一行**，不能只改错误码字符串 ——
        #   第一版我替换的是错误码常量，行为没变（照样 rc=2），于是 ③-2 红。
        #   这正是"mutation 打驱动副本而不是被测对象"的同族：**变异没打到判别处，就不是反例自证。**
        mut = src.replace('if "commits" not in row:', 'if False:  # 变异：去掉未落地判定', 1)
        ck("③-1 mutation 确实改到关键分支", mut != src, "找不到 `commits not in row` 判定行")
        mp = os.path.join(BASE, "tools", "_mut-task-commits.py")
        open(mp, "w", encoding="utf-8").write(mut)
        try:
            e = dict(os.environ); e.pop("TASK_REGISTRY", None); e["TASK_REGISTRY"] = reg_nocommits
            r = subprocess.run([sys.executable, mp, "--task", "TSK-DEL-0572", "--json"],
                               capture_output=True, text=True, timeout=120, env=e)
            ck("③-2 变异后『无字段』不再报 rc=2（证明 ①-2 是算出来的，不是常量）",
               r.returncode != 2, r.returncode)
        finally:
            try:
                os.unlink(mp)
            except OSError:
                pass
    else:
        ck("③-1 mutation 确实改到关键分支", False, "被测件不存在，无法变异")

    print("\n[⑤ 方向 B 落地后的三档必须分开：无字段(rc=2) / 字段空(rc=3) / 有记录(rc=0)]")
    print("    ★ 我 18:11 的 d8d1a7a0 删掉了『有 trailer 就 rc=0』的快路（有数据可查 ≠ 机制在位），")
    print("      而当时的 ⑤ 还按老契约断言 —— 于是 19:00 这 4 条红渲染成『判据坏了』。真相是**判据没跟着改**。")
    sbx = tempfile.mkdtemp(prefix="tc0572-")
    subprocess.run(["git", "init", "-q"], cwd=sbx, capture_output=True, text=True)
    open(os.path.join(sbx, "a.txt"), "w").write("1")
    subprocess.run(["git", "add", "-A"], cwd=sbx, capture_output=True, text=True)
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "-m", "[TSK-DEL-0572] test: 带 trailer", "-m", "Task: TSK-DEL-0572"],
                   cwd=sbx, capture_output=True, text=True)
    e2 = dict(os.environ)
    e2["TASK_REGISTRY"] = reg_nocommits
    e2["TASK_COMMITS_REPO"] = sbx
    r5 = subprocess.run([sys.executable, TOOL, "--task", "TSK-DEL-0572", "--json"],
                        capture_output=True, text=True, timeout=120, env=e2)
    try:
        d5 = json.loads(r5.stdout or "{}")
    except Exception:
        d5 = {}
    # ⑤-1 无字段 + 有 trailer ⇒ 仍是 rc=2（「机制没落地」与「还没登记」修法不同）
    ck("⑤-1 无 commits[] 字段但 trailer 能查到 ⇒ 仍 rc=2（不许因为『毕竟能回答』就放行）",
       r5.returncode == 2 and d5.get("code") == "E_NO_COMMITS_FIELD", (r5.returncode, d5.get("code")))
    # ⑤-2 但 trailer 信息不许丢
    ck("⑤-2 红的同时把 trailer 写进 payload（信息不丢）",
       bool(d5.get("trailers")) and d5.get("trailers_present") is True,
       (d5.get("trailers"), d5.get("trailers_present")))
    ck("⑤-3 报错文案必须同时说清两件事：机制未落地 + 另有 N 个提交来自 trailer",
       "未落地" in str(d5.get("message")) and "trailer" in str(d5.get("message")), d5.get("message"))

    # ⑤-4 字段在且有记录 ⇒ rc=0 且 sources 分两栏
    reg_full = os.path.join(tmp, "reg-full.jsonl")
    with open(reg_full, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-DEL-0572", "status": "open",
                            "commits": [{"sha": "deadbeefcafe0123456789abcdef0123456789abcd",
                                         "at": "2026-11-28T18:00:00+08:00"}]},
                           ensure_ascii=False) + "\n")
    e3 = dict(os.environ); e3["TASK_REGISTRY"] = reg_full; e3["TASK_COMMITS_REPO"] = sbx
    r7 = subprocess.run([sys.executable, TOOL, "--task", "TSK-DEL-0572", "--json"],
                        capture_output=True, text=True, timeout=120, env=e3)
    try:
        d7 = json.loads(r7.stdout or "{}")
    except Exception:
        d7 = {}
    ck("⑤-4 字段在且有记录 ⇒ rc=0 且 sources 分 ledger/trailer 两栏（来源不许合并成一个数）",
       r7.returncode == 0 and (d7.get("sources") or {}).get("ledger") == 1,
       (r7.returncode, d7.get("sources")))

    # ⑤-5 字段在但空、且没有 trailer ⇒ rc=3（第三档，与「无字段」不同）
    reg_empty = os.path.join(tmp, "reg-empty.jsonl")
    with open(reg_empty, "w", encoding="utf-8") as f:
        f.write(json.dumps({"id": "TSK-DEL-9000", "status": "open", "commits": []},
                           ensure_ascii=False) + "\n")
    e4 = dict(os.environ); e4["TASK_REGISTRY"] = reg_empty; e4["TASK_COMMITS_REPO"] = sbx
    r8 = subprocess.run([sys.executable, TOOL, "--task", "TSK-DEL-9000", "--json"],
                        capture_output=True, text=True, timeout=120, env=e4)
    ck("⑤-5 字段在但为空且无 trailer ⇒ rc=3 E_COMMITS_EMPTY（三档不许坍缩成两档）",
       r8.returncode == 3 and "E_COMMITS_EMPTY" in (r8.stdout or ""), (r8.returncode, r8.stdout[:140]))

    # ★★ TSK-DEL-0685 AC⑨ 接入（VP 11-29T01:24 §三）：三档也要有合计行。
    #    ★ 顺手纠一处登记错误：MANIFEST 里本件被写成「签名三档（consistent / stale / unjudgeable）」，
    #      而本件实际的三档是「无字段(rc=2) / 字段空(rc=3) / 有记录(rc=0)」—— 那三个词是 sign-invariants 的词汇。
    #      登记描述错了不影响分母，但会让下一个读 MANIFEST 的人找错件。
    _bsl = bucket_sum_line([("无字段", 1 if r5.returncode == 2 else 0),
                            ("字段空", 1 if r8.returncode == 3 else 0),
                            ("有记录", 1 if r7.returncode == 0 else 0)], 3, (),
                           "task-commits.三档")
    print("    " + _bsl)
    ck("⑤-6 三档合计行可被认出且可加性成立（零档也不省略）",
       bucket_sum_check(_bsl)[0] and "⇒ 成立" in _bsl
       and all(("%s=" % k) in _bsl for k in ("无字段", "字段空", "有记录")), _bsl)

    # ★ 陈方瑟 19:00 §五：rc=2 与 rc=3 必须共用 fail_kind（否则下游读成"偶发"与"有缺陷"）
    print("\n[⑥ 两档同 kind：commits[] 没落地 = 一件事的两种程度]")
    import subprocess as _sp, tempfile as _tf, json as _json
    _td = _tf.mkdtemp(prefix="fc0572-")
    try:
        _reg = os.path.join(_td, "reg.jsonl")
        # 甲：无 commits 字段，但有 trailer（rc=2）｜乙：字段在但空、无 trailer（rc=3）
        with open(_reg, "w", encoding="utf-8") as _f:
            _f.write(_json.dumps({"id": "TSK-DEL-A", "status": "done"}, ensure_ascii=False) + "\n")
        _env = dict(os.environ, TASK_REGISTRY=_reg)
        _ra = _sp.run([sys.executable, TOOL, "--task", "TSK-DEL-A", "--json"], capture_output=True, text=True,
                      env=_env, timeout=120)
        _ja = _json.loads(_ra.stdout.strip().splitlines()[-1]) if _ra.stdout.strip() else {}
        ck("⑥-1 无字段档（rc=2）带 fail_kind=commits_field_absent",
           _ja.get("fail_kind") == "commits_field_absent" and _ja.get("rc") == 2, _ja)
        with open(_reg, "w", encoding="utf-8") as _f:
            _f.write(_json.dumps({"id": "TSK-DEL-B", "status": "done", "commits": []},
                                 ensure_ascii=False) + "\n")
        _rb = _sp.run([sys.executable, TOOL, "--task", "TSK-DEL-B", "--json"], capture_output=True, text=True,
                      env=_env, timeout=120)
        _jb = _json.loads(_rb.stdout.strip().splitlines()[-1]) if _rb.stdout.strip() else {}
        ck("⑥-2 空字段档（rc=3）带同一个 fail_kind",
           _jb.get("fail_kind") == _ja.get("fail_kind") and _jb.get("rc") == 3, _jb)
        ck("⑥-3 两档仍可区分（code 不同 + trailer_count 写出）",
           _ja.get("code") != _jb.get("code") and "trailer_count" in _ja and "trailer_count" in _jb,
           (_ja.get("code"), _jb.get("code")))
    finally:
        import shutil as _sh
        _sh.rmtree(_td, ignore_errors=True)

    from _judge_guard import summary_line          # ★ 陈方瑟 19:00 §二 §四
    summary_line("TSK-DEL-0572", OK, FAIL, guard=_GUARD)
    if not guard_end(_GUARD):
        return 2                      # 作废，不是红：跑的过程中被测件被改了
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
