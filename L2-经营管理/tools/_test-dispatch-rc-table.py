#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-dispatch-rc-table.py — 判据：dispatch-poll 的 rc 契约（v3.5 第 1 项）

要证的命题（架构师席 R4/R7 条件、测试席 R6 要求）：
  ① 文件头声明的 rc 集合 == `main()` 里**实际 return 的集合**（声明与代码不许漂移）；
  ② 工作路径缺 `--spec-hash` ⇒ rc=12（fail-closed），队列一个字不长；
  ③ 台账卡非 open（含已终态）⇒ rc=13，队列不长；
  ④ 同 (task, session, spec_hash) 重复入队 ⇒ rc=3 `E_DUPLICATE_ENQUEUE`（**语义=可当成功并回读**）；
  ⑤ 负控：把 ② 那段检查从代码里挖掉 ⇒ 本判据必须红（证明它真在测代码，不是测注释）。

只读判据：全部在 /tmp 副本 + 环境变量隔离（DISPATCH_REGISTRY / DISPATCH_QUEUE），生产队列不碰。

用法：python3 tools/_test-dispatch-rc-table.py
退出码：0 全绿 / 1 有格红
"""
import ast
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DP = os.path.join(ROOT, "tools/dispatch-poll.py")
PY = sys.executable
FAILS, CELLS = [], []
ALLOWED = {0, 1, 2, 3, 10, 11, 12, 13, 64}


def cell(name, ok, detail=""):
    CELLS.append(name)
    if not ok:
        FAILS.append(name)
    print(("%s %s" % ("✅" if ok else "❌", name)) + ("  ｜ " + detail if detail else ""))


def declared_rcs(path):
    src = open(path, encoding="utf-8").read()
    m = re.search(r"rc 表（已实现.*?\n\n", src, re.S)
    block = m.group(0) if m else ""
    return {int(x) for x in re.findall(r"^\s+(\d+)\s+", block, re.M)}


def actual_rcs(path):
    """CLI 实际可能返回的整型码集合。

    不只是 `main()` 里的字面量：`main` 里写 `return nudge(...)` 时，nudge 的返回码**就是** CLI 的
    返回码（`dispatch-poll --nudge` 实测走这条）。只扫字面量会把 11 漏掉，反过来逼着实现把返回码
    写死在 main 里 —— 那是"让代码迁就判据"。这里按一层传播把被 return 的 helper 也纳入。
    """
    tree = ast.parse(open(path, encoding="utf-8").read())
    fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}

    def ints(fn, depth=0):
        out = set()
        for sub in ast.walk(fn):
            if not isinstance(sub, ast.Return):
                continue
            v = sub.value
            if isinstance(v, ast.Constant) and isinstance(v.value, int) and not isinstance(v.value, bool):
                out.add(v.value)
            elif depth == 0 and isinstance(v, ast.Call) and isinstance(v.func, ast.Name) \
                    and v.func.id in fns:
                out |= ints(fns[v.func.id], depth + 1)
        return out

    return ints(fns["main"]) if "main" in fns else set()


class Box:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="rc-")
        self.reg = os.path.join(self.dir, "reg.jsonl")
        self.queue = os.path.join(self.dir, "queue.jsonl")
        open(self.reg, "w", encoding="utf-8").write(
            json.dumps({"id": "TSK-RC1", "status": "open"}) + "\n" +
            json.dumps({"id": "TSK-RC2", "status": "closed"}) + "\n")
        open(self.queue, "w").close()

    def env(self):
        return dict(os.environ, DISPATCH_REGISTRY=self.reg, DISPATCH_QUEUE=self.queue,
                    DISPATCH_TRIAGE=os.path.join(self.dir, "triage.jsonl"))

    def run(self, args, script=None):
        p = subprocess.run([PY, script or DP] + args, capture_output=True, text=True, env=self.env())
        return p.returncode, (p.stdout + p.stderr)

    def qlen(self):
        return sum(1 for l in open(self.queue, encoding="utf-8") if l.strip())

    def close(self):
        shutil.rmtree(self.dir, ignore_errors=True)


def main():
    print("=" * 72)
    print("判据：dispatch-poll rc 契约")
    print("=" * 72)

    dec, act = declared_rcs(DP), actual_rcs(DP)
    cell("① 头注释声明的 rc 集合 == main() 实际 return 的集合",
         dec == act, "声明=%s 实际=%s 差=%s" % (sorted(dec), sorted(act), sorted(dec ^ act)))
    cell("①b 实际 rc 全在允许集合内（未声明杂码）", act <= ALLOWED,
         "越界=%s" % sorted(act - ALLOWED))

    box = Box()
    n0 = box.qlen()
    rc, out = box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
                       "--note", "判据", "--require-spec-hash"])
    cell("② 缺 --spec-hash ⇒ rc=12 且队列不长",
         rc == 12 and box.qlen() == n0 and "E_SPEC_HASH_MISSING" in out,
         "rc=%d 队列 %d→%d" % (rc, n0, box.qlen()))

    rc, out = box.run(["--enqueue", "--task", "TSK-RC2", "--seat", "chenzhengqi",
                       "--note", "判据", "--spec-hash", "f/N1/v1/e0"])
    cell("③ 台账非 open ⇒ rc=13 且队列不长",
         rc == 13 and box.qlen() == n0 and "E_STATUS_NOT_OPEN" in out,
         "rc=%d 队列 %d→%d" % (rc, n0, box.qlen()))

    rc1, _ = box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
                      "--note", "判据", "--spec-hash", "f/N1/v1/e0"])
    n1 = box.qlen()
    rc2, out2 = box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
                         "--note", "判据", "--spec-hash", "f/N1/v1/e0"])
    cell("④ 同 spec_hash 重复入队 ⇒ rc=3 E_DUPLICATE_ENQUEUE 且队列不长",
         rc1 == 0 and rc2 == 3 and box.qlen() == n1 and "E_DUPLICATE_ENQUEUE" in out2,
         "首派 rc=%d 重派 rc=%d 队列 %d→%d" % (rc1, rc2, n1, box.qlen()))

    rc3, out3 = box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
                         "--note", "判据", "--spec-hash", "f/N1/v2/e0"])
    cell("④b 换 spec_hash（返工 v2）⇒ 放行（不被 delivered 永久挡）",
         rc3 == 0 and box.qlen() == n1 + 1,
         "rc=%d 队列 %d→%d" % (rc3, n1, box.qlen()))
    box.close()

    # ④c 关键：已 delivered 的旧 spec 不许永久挡住新 spec（R1/R2 阻断项的判据）
    box = Box()
    box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
             "--note", "判据", "--spec-hash", "f/N1/v1/e0"])
    last = json.loads([l for l in open(box.queue, encoding="utf-8") if l.strip()][-1])
    sid = last.get("session_id")
    with open(box.queue, "a", encoding="utf-8") as f:      # 用真实 sid 补一条 delivered
        f.write(json.dumps({"ev": "delivered", "task_id": "TSK-RC1", "session_id": sid,
                            "spec_hash": "f/N1/v1/e0"}) + "\n")
    rc_same, _ = box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
                          "--note", "判据", "--spec-hash", "f/N1/v1/e0"])
    rc_new, _ = box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
                         "--note", "判据", "--spec-hash", "f/N1/v2/e0"])
    cell("④c 已 delivered 的旧 spec 挡住同 spec（rc=3）、但放行新 spec（rc=0）",
         rc_same == 3 and rc_new == 0, "同 spec rc=%d ｜ 新 spec rc=%d" % (rc_same, rc_new))
    box.close()

    # ⑤ 负控：把 rc=12 那段从副本里挖掉 ⇒ 同样的调用必须不再返回 12 ⇒ 判据能抓到
    tmp = tempfile.mkdtemp(prefix="rccopy-")
    try:
        cp = os.path.join(tmp, "dispatch-poll.py")
        src = open(DP, encoding="utf-8").read()
        start = src.index("        if a.require_spec_hash and not str(a.spec_hash or \"\").strip():")
        end = src.index("return 12", start) + len("return 12")
        mutated = src[:start] + "        pass" + src[end:]
        open(cp, "w", encoding="utf-8").write(mutated)
        for helper in ("lib-dispatch-queue.py",):
            shutil.copyfile(os.path.join(ROOT, "tools", helper), os.path.join(tmp, helper))
        box = Box()
        rc, out = box.run(["--enqueue", "--task", "TSK-RC1", "--seat", "chenzhengqi",
                           "--note", "判据", "--require-spec-hash"], script=cp)
        cell("⑤ 负控：挖掉 rc=12 检查后不再返回 12（判据真在测代码）",
             rc != 12, "变异件 rc=%d（应≠12）" % rc)
        box.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print("-" * 72)
    print("判据：✅ %d ❌ %d" % (len(CELLS) - len(FAILS), len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
