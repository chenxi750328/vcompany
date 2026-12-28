#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：`git add` 抢锁失败必须"重试 + 换码"，不许与真失败同码同形。

来由（2026-11-29T03:26 实测，我自己的台账提交）：六个会话同时落台账时有人的 `git add` 撞上
`.git/index.lock`：
    fatal: Unable to create '/home/cx/dptest/.git/index.lock': File exists.
而当时这条失败被记成 `E_ADD_FAILED` —— 与"路径不对 / 真的加不进去"**同码同形**。
⇒ 于是**并发问题伪装成内容问题**：人看见 E_ADD_FAILED 会去查路径，而真因是别人正在提交。

三阶（坏实现必须红）：
  ① 瞬时抢锁（前两次失败、第三次成功）⇒ 必须**成功**，且 add 被调了 3 次
  ② 一直抢锁 ⇒ 码必须是 `E_INDEX_LOCKED`（rc=2 作废口径），**不许**是 `E_ADD_FAILED`
  ③ 非抢锁错误 ⇒ **立刻放弃**（只调 1 次），码是 `E_ADD_FAILED` —— 不许把真错误重试成超时
  ④ 变异：删掉"不是抢锁就 break" ⇒ ③ 必红
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE, "tools"))
import write_commit as W

# ★ 判据**不许污染生产待提交清单**：本件会故意制造 add 失败，若不改道，
#   `reports/pending-commits.jsonl` 会多出 3 条 fixture 假记录（我第一次跑就污染了 3 条）。
_PEND = os.path.join(tempfile.mkdtemp(prefix="lockpending-"), "pending.jsonl")
os.environ["WRITE_COMMIT_PENDING"] = _PEND

OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1; print("  ✅ %s" % name)
    else:
        FAIL += 1; print("  ❌ %s  %s" % (name, str(detail)[:300]))


class FakeGit:
    """按脚本返回结果，并记账调用次数与命令。"""
    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def __call__(self, *args, cwd=None):
        self.calls.append(args)
        step = self.script.pop(0) if self.script else ("ok", "")
        kind, msg = step
        rc = 0 if kind == "ok" else 1
        return subprocess.CompletedProcess(args=args, returncode=rc, stdout=msg, stderr="" if rc == 0 else msg)


LOCK = "fatal: Unable to create '/x/.git/index.lock': File exists. Another git process seems to be running"
REAL = "fatal: pathspec 'nope.py' did not match any files"


def run(script, rel="tools/x.py"):
    """在**本仓内**造一个临时台账路径，绕开 OUTSIDE_REPO 分支。"""
    fake = FakeGit(script)
    orig = W._git
    W._git = fake
    try:
        p = os.path.join(BASE, "reports", ".lock-retry-fixture.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write("{}\n")
        res = W.commit_ledger(p, message="[T] lock retry fixture", quiet=True)
    finally:
        W._git = orig
        try:
            os.remove(os.path.join(BASE, "reports", ".lock-retry-fixture.jsonl"))
        except OSError:
            pass
    return res, fake.calls


print("=== ① 瞬时抢锁：重试后必须成功 ===")
res, calls = run([("lock", LOCK), ("lock", LOCK), ("ok", "add ok"),
                  ("ok", "[feat/x 1234abcd] [T] fixture")])
adds = [c for c in calls if c and c[0] == "add"]
ck("①-1 最终成功（ok=True）", res.get("ok") is True, res)
ck("①-2 add 被调了 3 次（两次抢锁 + 一次成功）", len(adds) == 3, [len(adds), calls])

print("\n=== ② 一直抢锁：码必须换，不许与真失败同形 ===")
res2, calls2 = run([("lock", LOCK)] * 12)
ck("②-1 码 == E_INDEX_LOCKED（并发口径）", res2.get("code") == "E_INDEX_LOCKED", res2.get("code"))
ck("②-2 码 != E_ADD_FAILED（同形会让并发伪装成内容问题）",
   res2.get("code") != "E_ADD_FAILED", res2.get("code"))
ck("②-3 有限重试（8 次上限，不许无限等锁）",
   len([c for c in calls2 if c and c[0] == "add"]) == 8,
   len([c for c in calls2 if c and c[0] == "add"]))
ck("②-4 detail 里写明重试了几次（读者能区分『它试过了』与『它没试』）",
   "重试" in str(res2.get("detail")), str(res2.get("detail"))[:120])

print("\n=== ③ 非抢锁错误：必须立刻放弃 ===")
res3, calls3 = run([("bad", REAL)] * 12)
ck("③-1 码 == E_ADD_FAILED（真失败就是真失败）", res3.get("code") == "E_ADD_FAILED", res3.get("code"))
ck("③-2 add 只调 1 次（不把真错误重试成超时）",
   len([c for c in calls3 if c and c[0] == "add"]) == 1,
   len([c for c in calls3 if c and c[0] == "add"]))

print("\n=== ④ 变异：删掉『不是抢锁就 break』 ⇒ ③-2 必须红 ===")
src = open(os.path.join(BASE, "tools", "write_commit.py"), encoding="utf-8").read()
mut = src.replace('        if "index.lock" not in _tail:\n            break', '        if False:\n            break', 1)
ck("④-0 变异体真的改到了（不是空转）", mut != src)
_ns = {"__name__": "mutant", "__file__": os.path.join(BASE, "tools", "write_commit.py")}
exec(compile(mut, "write_commit_mutant", "exec"), _ns)
Wm = _ns                       # ★ exec 出来的函数以 _ns 为全局域 —— 必须直接换 _ns["_git"]，
                               #   套一层 types.ModuleType 再赋属性是**改不到**的（第一版就这么假绿/假红）
fake = FakeGit([("bad", REAL)] * 12)
orig_git = Wm["_git"]
Wm["_git"] = fake
try:
    p = os.path.join(BASE, "reports", ".lock-retry-fixture2.jsonl")
    open(p, "w").write("{}\n")
    resm = Wm["commit_ledger"](p, message="[T] mutant", quiet=True)
finally:
    Wm["_git"] = orig_git
    try:
        os.remove(p)
    except OSError:
        pass
_mads = [c for c in fake.calls if c and c[0] == "add"]
ck("④-1 变异体把真错误重试了多次（说明这条断言真的在测东西）", len(_mads) > 1, len(_mads))

print("\n判据：PASS=%d FAIL=%d" % (OK, FAIL))
import json
print(json.dumps({"pass": OK, "fail": FAIL, "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
sys.exit(0 if FAIL == 0 else 1)
