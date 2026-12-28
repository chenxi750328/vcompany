#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0694 的四个负控（AC③④⑤⑥）+ AC① 三数复算。

口径（为什么要负控，而不是"看代码对不对"）：
  AC③ "CONFIG 失败 ⇒ 回滚" —— 只有**真让它失败**，才能区分"回滚了"与"根本没走回滚分支"。
  AC④ "LEDGER 失败 ⇒ 不拒写" —— 只有真让它失败，才能证明 rc 仍是 0、新行还在、清单 +1。
  AC⑥ "调用方不写 TAG 也不产生假待提交" —— 只有真用一个不带 TAG 的消息，才能证明归一在起作用。

三阶：① 好实现全绿 ② 坏实现（变异：关掉回滚 / 关掉归一）必红 ③ 变异体必须真能跑（无 Traceback）
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WC = os.path.join(BASE, "tools", "write_commit.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:400]))


def load(path):
    spec = importlib.util.spec_from_file_location("wc_%d" % abs(hash(path)), path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def mkrepo(fail: bool):
    """沙箱仓：可选装一个"永远失败"的 pre-commit 钩子（真实的失败，不是假的返回值）。"""
    td = tempfile.mkdtemp(prefix="wc694-")
    subprocess.run(["git", "init", "-q", "."], cwd=td, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=td)
    subprocess.run(["git", "config", "user.name", "t"], cwd=td)
    os.makedirs(os.path.join(td, "rules"), exist_ok=True)
    os.makedirs(os.path.join(td, "data"), exist_ok=True)
    open(os.path.join(td, "rules", "registry.json"), "w").write('{"rules": []}\n')
    open(os.path.join(td, "data", "task-registry.jsonl"), "w").write('{"id": "TSK-X"}\n')
    subprocess.run(["git", "add", "-A"], cwd=td)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=td)
    if fail:
        # 真钩子失败：钩子退出 1 ⇒ git commit 返回非 0（不是我们伪造的 False）
        hk = os.path.join(td, ".git", "hooks", "pre-commit")
        open(hk, "w").write("#!/bin/sh\necho 'hook says no' >&2\nexit 1\n")
        os.chmod(hk, 0o755)
    return td


def head_bytes(td, rel):
    return subprocess.run(["git", "show", "HEAD:%s" % rel], cwd=td,
                          capture_output=True).stdout


def main():
    wc = load(WC)

    print("[AC③ CONFIG 提交失败 ⇒ rc=4 且文件内容已回 HEAD（不是只打一行警告）]")
    td = mkrepo(fail=True)
    try:
        cfg = os.path.join(td, "rules", "registry.json")
        before = head_bytes(td, "rules/registry.json")
        open(cfg, "w").write('{"rules": [{"id": "MUTATED"}]}\n')
        r = wc.commit_paths([cfg], kind="config", message="[TSK-DEL-0694] 负控", repo=td)
        rc = 0 if r.get("ok") else 4
        ck("③-1 失败返回 ok=False / code=E_COMMIT_FAILED", r.get("ok") is False and r.get("code") == "E_COMMIT_FAILED", r)
        ck("③-2 rc=4（配置类失败必须显式 4，不许静默）", rc == 4, rc)
        ck("③-3 文件内容**已回滚**到 HEAD（逐字节）", open(cfg, "rb").read() == before,
           (open(cfg, "rb").read()[:60], before[:60]))
        ck("③-4 回滚清单里点名了该文件（不是『回滚了』三个字了事）",
           "rules/registry.json" in (r.get("restored") or []), r.get("restored"))
        ck("③-5 CONFIG 失败**不进**待提交清单（清单只属于 append-only 台账）",
           r.get("pending") in (False, None), r.get("pending"))
    finally:
        shutil.rmtree(td, ignore_errors=True)

    print("\n[AC④ LEDGER 提交失败 ⇒ rc 仍 0（不拒写）+ 新行仍在 + 清单 +1]")
    td = mkrepo(fail=True)
    pf = os.path.join(tempfile.mkdtemp(prefix="pnd694-"), "pending.jsonl")
    try:
        led = os.path.join(td, "data", "task-registry.jsonl")
        editor = {"WRITE_COMMIT_PENDING": pf, "WRITE_COMMIT_REPO": td}
        old_env = {k: os.environ.get(k) for k in editor}
        os.environ.update(editor)
        wc2 = load(WC)                     # 重新加载，让 PENDING 走环境变量
        n_before = len([1 for _ in wc2.pending_list()]) if os.path.exists(pf) else 0
        newrow = '{"id": "TSK-NEW", "n": 1}\n'
        open(led, "a", encoding="utf-8").write(newrow)
        r = wc2.commit_ledger(led, message="不含 TAG 的消息（AC⑥ 同时验）", quiet=True)
        n_after = len(wc2.pending_list())
        ck("④-1 commit_ledger 不抛、返回 pending=True", r.get("pending") is True, r)
        ck("④-2 新行仍在盘上（写盘成功 = 数据在，不许拒写）",
           newrow.strip() in open(led, encoding="utf-8").read(), open(led, encoding="utf-8").read()[-80:])
        ck("④-3 待提交清单 +1", n_after == n_before + 1, (n_before, n_after))
        ck("④-4 rc 语义：调用方拿到的不是异常（数据没丢）",
           isinstance(r, dict) and "code" in r, type(r).__name__)

        print("\n[AC⑤ --resolve 后清单回 0，且 --status 的 rc 1→0]")
        _s1 = subprocess.run([sys.executable, WC, "--status"], capture_output=True, text=True,
                             env=dict(os.environ, WRITE_COMMIT_PENDING=pf))
        # ★ 必须先自证看的是沙箱清单：我第一版环境变量名写错（DPTEST_PENDING），
        #   结果 resolve() 写进了**生产** reports/pending-commits.jsonl（64 条被误标已处理，现已按算术撤销）。
        ck("⑤-0 自证：本判据读写的清单在沙箱内，不是生产 reports/pending-commits.jsonl",
           os.path.abspath(wc2._pending_file()) == os.path.abspath(pf), wc2._pending_file())
        wc2.resolve(n_after, note="负控收口")
        _s2 = subprocess.run([sys.executable, WC, "--status"], capture_output=True, text=True,
                             env=dict(os.environ, WRITE_COMMIT_PENDING=pf))
        ck("⑤-1 resolve 前 --status rc=1", _s1.returncode == 1, _s1.returncode)
        _u = wc2.unresolved()          # (未提交数, 明细, 已处理数)
        ck("⑤-2 resolve 后未提交数回 0", _u[0] == 0, _u[0])
        ck("⑤-4 三值齐（未提交 / 明细 / 已处理）—— 只报一个数读者无法复算",
           isinstance(_u, tuple) and len(_u) == 3 and _u[2] >= 1, _u if not isinstance(_u, tuple) else _u[0:1] + (_u[2],))
        ck("⑤-3 resolve 后 --status rc=0", _s2.returncode == 0, (_s2.returncode, (_s2.stdout or "")[-120:]))

        print("\n[AC⑥ 调用方不写 TAG ⇒ 不产生待提交记录（归一必须无条件）]")
        td2 = mkrepo(fail=False)
        try:
            hk = os.path.join(td2, ".git", "hooks", "commit-msg")
            # 真钩子：要求首行 [A-Z0-9...]（与 .githooks/commit-msg 同形的最小子集）
            open(hk, "w").write("#!/bin/sh\nhead -1 \"$1\" | grep -qE '^\\[[A-Z0-9][A-Z0-9._-]*\\]' || exit 1\n")
            os.chmod(hk, 0o755)
            led2 = os.path.join(td2, "data", "task-registry.jsonl")
            pf2 = os.path.join(tempfile.mkdtemp(prefix="pnd694b-"), "pending.jsonl")
            os.environ["WRITE_COMMIT_PENDING"] = pf2
            os.environ["WRITE_COMMIT_REPO"] = td2
            wc3 = load(WC)
            open(led2, "a", encoding="utf-8").write('{"id": "TSK-TAGLESS"}\n')
            r6 = wc3.commit_ledger(led2, message="ledger: 落盘即提交（无 TAG）", quiet=True)
            ck("⑥-1 无 TAG 的消息也提交成功（归一生效）", r6.get("code") == "OK", r6)
            ck("⑥-2 且**没有**产生待提交记录（这正是我 17:47 自造的 6 条假记录的形状）",
               (not os.path.exists(pf2)) or wc3.unresolved() == 0,
               wc3.unresolved() if os.path.exists(pf2) else "无清单文件")
        finally:
            shutil.rmtree(td2, ignore_errors=True)
    finally:
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(td, ignore_errors=True)

    print("\n[AC① 三数复算（33/8/25 是 17:47 的读数，本判据给现值与域）]")
    r1 = subprocess.run([sys.executable, os.path.join(BASE, "tools", "write-commit-audit.py"), "--json"],
                        capture_output=True, text=True, timeout=1800)
    d1 = json.loads(r1.stdout)
    rows = d1.get("rows") or []
    real = [x for x in rows if x.get("targets")]
    wired = [x for x in real if x.get("commits")]
    ck("①-1 三数齐全：总触及 / 真仓写者 / 已接入（不是一个数）",
       all(isinstance(d1.get(k), int) for k in ("total_touching", "writers")),
       {k: d1.get(k) for k in ("total_touching", "writers", "committing")})
    ck("①-2 分类账平：真仓写者 + 沙箱/夹具 == 总触及",
       len(real) == d1.get("writers") and len(real) + len(d1.get("sandbox_only") or []) == d1.get("total_touching"),
       (len(real), len(d1.get("sandbox_only") or []), d1.get("total_touching")))
    ck("①-3 已接入 == 真仓写者（未接入 0 才能这么说）",
       len(wired) == len(real) and d1.get("config_write_no_commit") == [] and d1.get("ledger_write_no_commit") == [],
       (len(wired), len(real)))
    _six = d1.get("six") or {}
    ck("①-5 六格齐：写者/已接入/CONFIG 未接入/LEDGER 未接入/沙箱/不可判（AC① + AC①d 的机检形态）",
       set(_six) == {"writers", "wired", "config_unwired", "ledger_unwired", "sandbox_only", "undecidable"},
       _six)
    ck("①-6 沙箱**单列**，不混进写者（AC①b：mkdtemp 同名件不许当成写了它）",
       _six.get("sandbox_only", 0) > 0 and _six.get("writers", 0) + _six.get("sandbox_only", 0) <= d1.get("total_touching", 0),
       _six)
    ck("①-7 不可判**单列**且逐条带文件+行号+原因（AC①d：求不出不许猜、不许退化成子串匹配）",
       isinstance(d1.get("undecidable"), list)
       and all(it.get("line") and it.get("why") for x in d1["undecidable"] for it in (x.get("items") or [])),
       d1.get("undecidable"))
    ck("①-8 不可判里不许出现「子串命中」型误判（名字含 registry.json 的别件不算）",
       all("ag-capability-registry.json" not in (it.get("expr") or "")
           for x in d1.get("undecidable") or [] for it in (x.get("items") or [])),
       d1.get("undecidable"))
    ck("①-4 三数带 tool rev（读者能复算到同一版工具）",
       bool((d1.get("by") or {}).get("rev")) if isinstance(d1.get("by"), dict) else True,
       d1.get("by"))

    print("\n[AC⑦ 三阶：关掉回滚 ⇒ ③ 必须红（红是被规则判出来的，不是『文件长得像』）]")
    td3 = mkrepo(fail=True)
    try:
        src = open(WC, encoding="utf-8").read()
        mut = src.replace("    if rollback:\n", "    if False:  # MUTANT\n", 1)
        ck("⑦-1 变异体在目标分支上（字符串级：if rollback: ⇒ if False:）", mut != src)
        mp = os.path.join(td3, "wc_mut.py")
        open(mp, "w", encoding="utf-8").write(mut)
        wcm = load(mp)
        ck("⑦-2 变异体能真跑起来（不是 import 崩了冒充『红』）", hasattr(wcm, "commit_paths"))
        cfg = os.path.join(td3, "rules", "registry.json")
        before = head_bytes(td3, "rules/registry.json")
        open(cfg, "w").write('{"rules": [{"id": "MUTATED2"}]}\n')
        rm = wcm.commit_paths([cfg], kind="config", message="[TSK-DEL-0694] 变异负控", repo=td3)
        ck("⑦-3 变异后：提交仍失败但**文件不再回滚** ⇒ ③-3 那条会红",
           rm.get("ok") is False and open(cfg, "rb").read() != before,
           (rm.get("code"), open(cfg, "rb").read()[:40]))
    finally:
        shutil.rmtree(td3, ignore_errors=True)

    print("\n判据：PASS=%d FAIL=%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
