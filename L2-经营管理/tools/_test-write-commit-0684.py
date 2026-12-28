#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：落盘即提交（TSK-DEC-0684）—— 缺口在命令里，所以判据也必须在命令层判。

★ 本件**自造环境**：临时 git 仓库（`git init` + 一次初始提交），不碰真仓、不依赖谁在跑。
  （这是 0681 学到的：判据的绿必须是"件的性质"，不是"人的性质"。）

三阶 + 两类失败处置（VP AC⑥ 的核心：config 与 ledger 必须分开）：
  ① 坏实现必红：写完不提交 ⇒ 机检 `git show HEAD:<file>` 计数 0 ⇒ 能判出"没落地"
  ② 好实现不误伤：写完即提交 ⇒ HEAD 计数 1 且该文件 `git status --porcelain` 为空
  ③ commit 失败 · CONFIG：rc=4 + 文件**回滚到 HEAD 内容**（不许"文件已改、只打一行警告"）
  ④ commit 失败 · LEDGER：**不拒写**（新行还在）+ 落待提交清单 + 清单有读取方（--status 能读出来）
  ⑤ mutation：关掉回滚 ⇒ ③ 的"已回滚"断言必须变红（证明那条断言有牙）
  ⑥ 真仓清点：audit 能跑通并给出「写 CONFIG 却不提交」的入口数（只报告，不在本件里改人代码）
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
WC = os.path.join(BASE, "tools", "write_commit.py")
AUDIT = os.path.join(BASE, "tools", "write-commit-audit.py")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s  %s" % (name, str(detail)[:300]))


def sh(cmd, cwd, env=None):
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, env=env)


def mkrepo():
    d = tempfile.mkdtemp(prefix="wc0684-")
    sh(["git", "init", "-q", "-b", "main"], d)
    os.makedirs(os.path.join(d, "rules"), exist_ok=True)
    os.makedirs(os.path.join(d, "data"), exist_ok=True)
    open(os.path.join(d, "rules", "registry.json"), "w").write('{\n "rules": []\n}\n')
    open(os.path.join(d, "data", "task-registry.jsonl"), "w").write('{"id": "T0"}\n')
    sh(["git", "add", "-A"], d)
    sh(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "init"], d)
    return d


def envfor(d, pending=None):
    e = dict(os.environ)
    e["WRITE_COMMIT_REPO"] = d
    e["WRITE_COMMIT_PENDING"] = pending or os.path.join(d, "pending.jsonl")
    return e


def run_wc(d, args, pending=None):
    return sh([PY, WC] + args, d, env=envfor(d, pending))


def head_count(d, path, pat):
    r = sh(["git", "show", "HEAD:%s" % path], d)
    return sum(1 for l in r.stdout.splitlines() if pat in l) if r.returncode == 0 else -1


def main():
    global OK, FAIL
    d = mkrepo()
    try:
        # ① 坏实现：写完不提交
        print("[① 坏实现必红：写完不提交 ⇒ 机检必须判出「没落地」]")
        p = os.path.join(d, "rules", "registry.json")
        open(p, "w").write('{\n "rules": [{"id": "R-BAD"}]\n}\n')
        c = head_count(d, "rules/registry.json", "R-BAD")
        ck("①-1 HEAD 里计数 0（说明这条机检能判出未落地）", c == 0, c)
        st = sh(["git", "status", "--porcelain", "--", "rules/registry.json"], d).stdout.strip()
        ck("①-2 工作树有改动（这正是「文件已改、没 commit」的形状）", bool(st), st)
        r = run_wc(d, ["--verify", "rules/registry.json", "R-BAD"])
        ck("①-3 --verify 给出两棵树（HEAD/main 都要有数，904）",
           '"HEAD"' in r.stdout and '"main"' in r.stdout, r.stdout[:200])

        # ② 好实现：写完即提交
        print("\n[② 好实现不误伤：写完即提交 ⇒ 落地且工作树干净]")
        r = run_wc(d, ["--paths", "rules/registry.json", "--kind", "config", "--message", "t: good"])
        ck("②-1 提交成功（rc=0）", r.returncode == 0, (r.returncode, r.stdout[-200:], r.stderr[-200:]))
        ck("②-2 HEAD 里计数 1（真落地了）", head_count(d, "rules/registry.json", "R-BAD") == 1,
           head_count(d, "rules/registry.json", "R-BAD"))
        st = sh(["git", "status", "--porcelain", "--", "rules/registry.json"], d).stdout.strip()
        ck("②-3 该文件工作树为空（提交带 pathspec，只提交本次文件 877）", st == "", st)

        # ②c 仓钩子要求首行 `[TAG]`：调用方不记得也必须提交成功（今天真实踩到的坑）
        print("\n[②c 提交信息归一：仓钩子要求 [TAG] 首行，调用方没写也必须成功]")
        hook = os.path.join(d, ".git", "hooks", "commit-msg")
        os.makedirs(os.path.dirname(hook), exist_ok=True)
        open(hook, "w").write("#!/bin/sh\nhead -1 \"$1\" | grep -qE '^\\[[A-Z0-9]' || { echo 'FAIL: 首行需含标签' >&2; exit 1; }\n")
        os.chmod(hook, 0o755)
        open(p, "w").write('{\n "rules": [{"id": "R-BAD"}, {"id": "R-TAG"}]\n}\n')
        r = run_wc(d, ["--paths", "rules/registry.json", "--kind", "config", "--message", "没有标签的消息"])
        ck("②c-1 无标签消息也必须提交成功（钩子是别人的契约，不能假设调用方记得）", r.returncode == 0,
           (r.returncode, r.stdout[-200:]))
        os.unlink(hook)

        # ③ CONFIG 提交失败 ⇒ 回滚 + rc=4
        print("\n[③ commit 失败 · CONFIG：必须回滚并显式报错，不许只打一行警告]")
        open(p, "w").write('{\n "rules": [{"id": "R-BAD"}, {"id": "R-NEW"}]\n}\n')
        lock = os.path.join(d, ".git", "index.lock")
        open(lock, "w").write("")
        try:
            r = run_wc(d, ["--paths", "rules/registry.json", "--kind", "config", "--message", "t: fail"])
        finally:
            os.path.exists(lock) and os.unlink(lock)
        ck("③-1 rc=4（显式失败，不是 0）", r.returncode == 4, (r.returncode, r.stdout[-200:]))
        body = open(p).read()
        ck("③-2 文件已回滚到 HEAD 内容（R-NEW 不在盘上了）", "R-NEW" not in body, body[:200])
        ck("③-3 打印里说明了处置（回滚 / 需人工）", "回滚" in r.stdout, r.stdout[-200:])

        # ④ LEDGER 提交失败 ⇒ 不拒写 + 待提交清单 + 有读取方
        print("\n[④ commit 失败 · LEDGER：不拒写、落待提交清单、清单有读取方（AC⑥）]")
        pend = os.path.join(d, "pending.jsonl")
        led = os.path.join(d, "data", "task-registry.jsonl")
        with open(led, "a") as f:
            f.write('{"id": "T1"}\n')
        open(lock, "w").write("")
        try:
            r = run_wc(d, ["--paths", "data/task-registry.jsonl", "--kind", "ledger",
                           "--message", "t: ledger fail"], pending=pend)
        finally:
            os.path.exists(lock) and os.unlink(lock)
        ck("④-1 rc=0（台账**不许**因 commit 失败拒写）", r.returncode == 0, (r.returncode, r.stdout[-200:]))
        ck("④-2 新行还在盘上（没丢数据）", '{"id": "T1"}' in open(led).read(), open(led).read()[-120:])
        ck("④-3 落了待提交记录", os.path.exists(pend) and "task-registry.jsonl" in open(pend).read(),
           open(pend).read()[:200] if os.path.exists(pend) else "无清单")
        r2 = run_wc(d, ["--status"], pending=pend)
        ck("④-4 读取方能读出这条（rc=1 表示有待提交）", r2.returncode == 1 and "task-registry.jsonl" in r2.stdout,
           (r2.returncode, r2.stdout[:200]))

        # ⑤ mutation：关掉回滚 ⇒ ③-2 那条断言必须变红
        print("\n[⑤ mutation：关掉回滚 ⇒ ③-2 必须变红（证明那条断言有牙）]")
        src = open(WC, encoding="utf-8").read()
        mut = src.replace("    if rollback:", "    if False:  # 变异：关掉回滚", 1)
        ck("⑤-0 变异打到回滚分支", mut != src, "")
        wcm = os.path.join(BASE, "tools", "_mut-write-commit.py")
        open(wcm, "w", encoding="utf-8").write(mut)
        try:
            open(p, "w").write('{\n "rules": [{"id": "R-BAD"}, {"id": "R-NEW2"}]\n}\n')
            open(lock, "w").write("")
            try:
                sh([PY, wcm, "--paths", "rules/registry.json", "--kind", "config"], d, env=envfor(d))
            finally:
                os.path.exists(lock) and os.unlink(lock)
            ck("⑤-1 关掉回滚后 R-NEW2 **仍在**盘上（⇒ ③-2 那种断言不是恒真）",
               "R-NEW2" in open(p).read(), open(p).read()[:160])
        finally:
            os.path.exists(wcm) and os.unlink(wcm)

        # ⑥ 真仓清点
        print("\n[⑥ 真仓清点（只报告）]")
        r = sh([PY, AUDIT, "--json"], BASE)
        try:
            j = json.loads(r.stdout)
        except Exception:
            j = {}
        ck("⑥-1 audit 能跑通并给出写盘入口数", isinstance(j.get("writers"), int), r.stdout[-200:])
        print("    真仓现值：触及 %s 个 / 有写动作 %s 个 / 写 CONFIG 却不提交 %s 个 / 写 LEDGER 却不提交 %s 个"
              % (j.get("total_touching"), j.get("writers"),
                 len(j.get("config_write_no_commit") or []), len(j.get("ledger_write_no_commit") or [])))
    finally:
        shutil.rmtree(d, ignore_errors=True)

    # ⑦ 清点工具自身的判据（我在这上面翻过两次车，所以它必须有判据）
    #   翻车史：①「附近有写」不是「写了它」 ②「名字里有 registry.json」也不是「写了 rules/registry.json」
    print("\n[⑦ 清点器的假阳/假阴：造件喂它（--tools）]")
    td = tempfile.mkdtemp(prefix="audit-fixture-")
    try:
        # A 假阳类：仓库内**不是**目标的文件，basename 却含 registry.json
        open(os.path.join(td, "fx_false_pos.py"), "w", encoding="utf-8").write(
            'import json\n'
            'P = "/home/cx/dptest/reviews-site/data/ag-capability-registry.json"\n'
            'json.dump({"a": 1}, open(P, "w"))\n')
        # B 假阳类：临时沙箱里的同名文件（mkdtemp）
        open(os.path.join(td, "fx_sandbox.py"), "w", encoding="utf-8").write(
            'import os, tempfile, json\n'
            'sd = tempfile.mkdtemp()\n'
            'reg = os.path.join(sd, "task-registry.jsonl")\n'
            'with open(reg, "a") as f:\n    f.write("x")\n')
        # C 假阴类：f-string 拼出的真 CONFIG 写者，且**没提交**
        open(os.path.join(td, "fx_fstring_bad.py"), "w", encoding="utf-8").write(
            'import os, json\n'
            'BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n'
            'REG = f"{BASE}/rules/registry.json"\n'
            'json.dump({}, open(REG, "w"), ensure_ascii=False)\n')
        # D 假阴类：`os.environ.get(...) or join(BASE, ...)` 写法 + 已接提交原语
        open(os.path.join(td, "fx_or_ok.py"), "w", encoding="utf-8").write(
            'import os, json, sys\n'
            'BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n'
            'REG = os.environ.get("TASK_REGISTRY") or os.path.join(BASE, "data", "task-registry.jsonl")\n'
            'with open(REG, "a") as f:\n    f.write("x")\n'
            'from write_commit import commit_ledger\n'
            'commit_ledger(REG)\n')
        r = sh([PY, AUDIT, "--json", "--tools", td], BASE)
        try:
            j = json.loads(r.stdout)
        except Exception:
            j = {}
        files = set(j.get("committing") or []) | set(j.get("config_write_no_commit") or []) \
            | set(j.get("ledger_write_no_commit") or [])
        names = {os.path.basename(x) for x in files}
        ck("⑦-1 仓库内非目标件（reviews-site/…-registry.json）不算写者", "fx_false_pos.py" not in names, names)
        ck("⑦-2 临时沙箱里的同名文件不算写者（单列 sandbox_only）",
           os.path.basename("fx_sandbox.py") not in names
           and "fx_sandbox.py" in {os.path.basename(x) for x in (j.get("sandbox_only") or [])},
           (names, j.get("sandbox_only")))
        ck("⑦-3 f-string 拼的真 CONFIG 写者**必须**被算成「写 CONFIG 却不提交」",
           "fx_fstring_bad.py" in {os.path.basename(x) for x in (j.get("config_write_no_commit") or [])},
           j.get("config_write_no_commit"))
        ck("⑦-4 `or` / environ.get 写法 + 已接原语 ⇒ 判为写完即提交",
           "fx_or_ok.py" in {os.path.basename(x) for x in (j.get("committing") or [])},
           j.get("committing"))
        ck("⑦-5 四个造件里恰好 2 个写者（A、B 不算）", j.get("writers") == 2, j.get("writers"))
    finally:
        shutil.rmtree(td, ignore_errors=True)

    # ⑧ 归一标签不许冒充某张卡（VP 1227：0685/0686 怎么办？）
    print("\n[⑧ 消息归一用机制自己的标签，不冒充卡号（VP 1227）]")
    import subprocess as _sp, tempfile as _tf, importlib.util as _iu
    _spec = _iu.spec_from_file_location("_wc8", os.path.join(BASE, "tools", "write_commit.py"))
    _wc = _iu.module_from_spec(_spec); _spec.loader.exec_module(_wc)
    td8 = _tf.mkdtemp(prefix="wc8-")
    try:
        _sp.run(["git", "init", "-q", "."], cwd=td8, check=True)
        _sp.run(["git", "config", "user.email", "t@t"], cwd=td8)
        _sp.run(["git", "config", "user.name", "t"], cwd=td8)
        _f8 = os.path.join(td8, "a.txt")
        open(_f8, "w").write("1\n")
        _sp.run(["git", "add", "a.txt"], cwd=td8)
        _sp.run(["git", "commit", "-qm", "init"], cwd=td8)

        def _last8():
            return _sp.run(["git", "log", "-1", "--format=%s"], cwd=td8,
                           capture_output=True, text=True).stdout.strip()

        def _bump8(i):
            open(_f8, "w").write("%d\n" % i)
            return _wc.commit_paths([_f8], kind="ledger", repo=td8)

        _bump8(2)
        ck("⑧-1 无 tag 的消息被归一成**机制标签**（不再冒充 TSK-DEC-0684）",
           "TSK-DEC-0684" not in _last8() and _last8().startswith("[%s]" % _wc.MECH_TAG), _last8())
        open(_f8, "w").write("3\n")
        _wc.commit_paths([_f8], kind="ledger", message="[TSK-DEL-0685] 显式卡号", repo=td8)
        ck("⑧-2 调用方显式带卡号 ⇒ 原样保留（卡的归属不许被机制改写）",
           _last8().startswith("[TSK-DEL-0685]"), _last8())
        open(_f8, "w").write("4\n")
        _wc.commit_paths([_f8], kind="ledger", message="落盘即提交: x", repo=td8, tag="MECH-TEST")
        ck("⑧-3 显式 tag 参数可覆盖（夹具/特殊场景）", _last8().startswith("[MECH-TEST]"), _last8())
        # 结构：归一只有一处（否则"钩子契约住在哪"就不唯一）
        _hits = []
        for _f in sorted(os.listdir(os.path.join(BASE, "tools"))):
            if not _f.endswith(".py"):
                continue
            try:
                _src = open(os.path.join(BASE, "tools", _f), encoding="utf-8", errors="ignore").read()
            except OSError:
                continue   # 别的会话正在增删 _baseline-*.py：清单与磁盘有时间差，跳过即可
            if "msg.startswith(\"[\")" in _src or "msg.startswith('[\")" in _src:
                _hits.append(_f)
        ck("⑧-4 消息归一只有一处实现（钩子契约只住在一个公共件里）", _hits == ["write_commit.py"], _hits)
    finally:
        shutil.rmtree(td8, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
