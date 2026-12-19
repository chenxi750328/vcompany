#!/usr/bin/env python3
"""TSK-DEL-0584 用例：`--enqueue --dry-run` 必须真的 dry

缺陷：--enqueue 路径做完全部校验后**没看 a.dry_run**，直接 append enqueue 事件 ⇒
空跑污染队列，紧接着的真入队被自己制造的 E_DUPLICATE_ENQUEUE 拒掉。

四条用例（对应 AC①②③④），全部跑在**临时队列**上（DISPATCH_QUEUE 环境变量），不碰生产队列。
退出码：0 全绿 ｜ 1 有红
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "dispatch-poll.py")
SID = "session-fe5eeb94-2e19-4362-9f22-94dd1fba1268"   # 本会话（活着、可投递）
FAILS = []


def chk(name, ok, detail=""):
    print("  %s %s%s" % ("✅" if ok else "❌", name, ("  ← " + str(detail)[:200]) if (detail and not ok) else ""))
    if not ok:
        FAILS.append(name)


def run(queue, *args):
    env = dict(os.environ, DISPATCH_QUEUE=queue)
    return subprocess.run([sys.executable, TOOL] + list(args),
                          capture_output=True, text=True, env=env, cwd=BASE)


def stat(queue):
    if not os.path.exists(queue):
        return (None, 0)
    return (os.stat(queue).st_mtime_ns, sum(1 for _ in open(queue, encoding="utf-8") if _.strip()))


def main():
    tmp = tempfile.mkdtemp(prefix="q0584-")
    queue = os.path.join(tmp, "queue.jsonl")
    open(queue, "w").close()
    base = ["--enqueue", "--task", "TSK-DEL-0584", "--session", SID, "--note", "0584 自证用派单正文"]
    other = ["--enqueue", "--task", "TSK-DEL-0584-B", "--session", SID, "--note", "0584 T3 用第二条"]

    # ---------- T1 dry-run 不得改 mtime / 行数 ----------
    print("[T1] --enqueue --dry-run ⇒ 队列 mtime 与行数都不变")
    before = stat(queue)
    r1 = run(queue, *(base + ["--dry-run"]))
    after = stat(queue)
    chk("T1.1 rc=0", r1.returncode == 0, (r1.stdout + r1.stderr).strip()[-160:])
    chk("T1.2 mtime 未变", before[0] == after[0], "%s → %s" % (before[0], after[0]))
    chk("T1.3 行数未变", before[1] == after[1], "%s → %s" % (before[1], after[1]))
    chk("T1.4 输出显式说明是 dry-run", "dry-run" in (r1.stdout + r1.stderr), (r1.stdout + r1.stderr)[:160])

    # ---------- T2 紧接真入队必须成功（不得被空跑制造的重复杂掉）----------
    print("[T2] 紧接 T1 跑真 --enqueue（同 task 同 seat）⇒ 必须成功")
    r2 = run(queue, *base)
    chk("T2.1 rc=0", r2.returncode == 0, (r2.stdout + r2.stderr).strip()[-200:])
    chk("T2.2 不得出现 E_DUPLICATE_ENQUEUE", "E_DUPLICATE_ENQUEUE" not in (r2.stdout + r2.stderr),
        (r2.stdout + r2.stderr)[:200])
    chk("T2.3 恰好写入 1 条 enqueue", stat(queue)[1] == 1, stat(queue)[1])

    # ---------- T3 真入队仍写真事件（防修成"永不写"）----------
    print("[T3] 不 dry-run 的真 --enqueue 仍写一条（防修过头成永不写）")
    r3 = run(queue, *other)
    chk("T3.1 rc=0", r3.returncode == 0, (r3.stdout + r3.stderr).strip()[-160:])
    chk("T3.2 行数 1 → 2", stat(queue)[1] == 2, stat(queue)[1])

    # ---------- T4 去重判据不得被削弱 ----------
    print("[T4] 同一 task 同 seat 再真入队一次 ⇒ 仍须 E_DUPLICATE_ENQUEUE（AC④）")
    before4 = stat(queue)
    r4 = run(queue, *base)
    chk("T4.1 rc≠0", r4.returncode != 0, r4.returncode)
    chk("T4.2 报 E_DUPLICATE_ENQUEUE", "E_DUPLICATE_ENQUEUE" in (r4.stdout + r4.stderr),
        (r4.stdout + r4.stderr)[:200])
    chk("T4.3 队列未变", stat(queue) == before4, "%s → %s" % (before4, stat(queue)))

    print("")
    if FAILS:
        print("%d 条红：%s" % (len(FAILS), "; ".join(FAILS)))
        return 1
    print("T1–T4 全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
