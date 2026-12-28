#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""cite-path.py — 给「件」一个封闭坐标（件名 + 时刻 + 提交 + blob 同指判定）

为什么不能只报提交号：
  `git log -1 -- <path>` 给的是**该路径上次提交**。worktree 有未提交改动时，
  那个提交**不指向你手上的内容** —— 于是「件名+行号+时刻+提交」四个都齐，坐标依然是假的。
  ⇒ 第四要件必须是 **blob**（工作树内容的 hash），或等价地「提交 + dirty=0」。

它印什么：
  path | 提交(短) | 提交说明 | head_blob | work_blob | 同指=YES|NO | dirty=YES|NO

用法：
  python3 tools/cite-path.py docs/ipd/TR1/ors-task-closure.json [更多件...]
  python3 tools/cite-path.py --selfcheck

退出码：0 全部同指（work_blob == head_blob 且 dirty=no）；3 有件不同指（未提交改动）；2 非 git 仓/路径不存。
"""

import datetime
import subprocess
import sys


def _git(*args):
    return subprocess.run(("git",) + args, capture_output=True, text=True)


def cite(path):
    head = _git("log", "-1", "--format=%h\t%s", "--", path)
    if head.returncode != 0 or not head.stdout.strip():
        return None
    short, subject = head.stdout.rstrip("\n").split("\t", 1)
    shown = _git("show", f"{short}:{path}")
    head_blob = _git("rev-parse", f"{short}:{path}").stdout.strip() or "(新件)"
    work_blob = _git("hash-object", path).stdout.strip()
    dirty = _git("status", "--porcelain", "--", path).stdout.strip()
    same = "YES" if (work_blob and work_blob == head_blob) else "NO"
    return {
        "path": path, "commit": short, "subject": subject,
        "head_blob": head_blob[:12], "work_blob": work_blob[:12],
        "same": same, "dirty": "YES" if dirty else "no",
        "shown_ok": shown.returncode == 0,
    }


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    if argv[0] == "--selfcheck":
        # 自证：拿本工具自己当件 —— 它此刻若已被提交且未改动，必须同指=YES；
        # 若有未提交改动，则必须同指=NO（两种都自洽，故只校验字段齐全 + 判定逻辑一致）。
        row = cite("tools/cite-path.py")
        if row is None:
            print("SELFCHECK_FAILED: 本件未被 git 跟踪，无法自证")
            return 1
        expect = "YES" if row["head_blob"] == row["work_blob"] else "NO"
        ok = row["same"] == expect and row["dirty"] == ("no" if expect == "YES" else "YES")
        print(f"selfcheck: {row['path']}｜commit={row['commit']}｜head={row['head_blob']}｜"
              f"work={row['work_blob']}｜同指={row['same']}｜dirty={row['dirty']}｜{'✅' if ok else '❌'}")
        return 0 if ok else 1

    # ★★ 2026-11-30T23:4x 架构席：报"上一次跑的值"必须带三项才能被复算 ——
    #   ① 命令原文（rc 在管道外取）② **件的内容指纹 sha256[:12] + 行数** ③ 时刻。
    #   他只靠①③去复现我的行号，必然得到另一组数（同命令同件 13 vs 12，漂移量 +2/+94/+62 非常数）。
    #   ⇒ `--stamp <file>` 把 ②③ 机械化，让人**没法忘**（忘是这类分歧的唯一成因）。
    if argv[0] == "--stamp":
        import hashlib
        rc2 = 0
        for p in argv[1:]:
            try:
                b = open(p, "rb").read()
            except OSError:
                print(f"UNJUDGEABLE:DATA_MISSING {p}（本节一个数都没算）", file=sys.stderr)
                rc2 = 2
                continue
            _ts = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M")
            print(f"{p}｜sha256_12={hashlib.sha256(b).hexdigest()[:12]}｜行数(wc -l)={b.count(chr(10).encode())}｜@ts={_ts}")
        return rc2

    # 自证：`--stamp` 必须自带一正一负（否则"印了戳"与"戳是错的"同形）
    if argv[0] == "--selfcheck-stamp":
        import subprocess
        tgt = "tools/cite-path.py"
        out = subprocess.run([sys.executable, __file__, "--stamp", tgt],
                             capture_output=True, text=True)
        wc = subprocess.run(["wc", "-l", tgt], capture_output=True, text=True).stdout.split()[0]
        ok1 = out.returncode == 0 and f"行数(wc -l)={wc}" in out.stdout
        print(f"  {'✅' if ok1 else '❌'} 正控：--stamp 的行数 == wc -l（{wc}）")
        bad = subprocess.run([sys.executable, __file__, "--stamp", "/tmp/does-not-exist-xyz"],
                             capture_output=True, text=True)
        ok2 = bad.returncode == 2 and "sha256_12=" not in bad.stdout
        print(f"  {'✅' if ok2 else '❌'} 负控：不存在的件 ⇒ rc=2 且**不产出任何数**（不是印 0）")
        print(f"\n自证：{'✅ 全绿' if (ok1 and ok2) else '❌ 有红'}")
        return 0 if (ok1 and ok2) else 1

    rc = 0
    for p in argv:
        row = cite(p)
        if row is None:
            print(f"UNJUDGEABLE:NO_COMMIT {p}（未被 git 跟踪或路径不存在）", file=sys.stderr)
            rc = 2
            continue
        _ts = datetime.datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")
        print(f"{row['path']}｜提交 {row['commit']}｜{row['subject'][:42]}｜"
              f"head_blob {row['head_blob']}｜work_blob {row['work_blob']}｜"
              # ★ 架构席 2026-11-30T14:3x：只报 blob + 所属 commit，读者仍不知道它**现在过期了没有**
              #   ⇒ 必须显式给一格「==HEAD」（git rev-parse HEAD:<path> 的 blob 与 work_blob 是否相等）。
              #   他还指出更深一层：**括注"它还会过期"不是解释，是保险声明**；
              #   一个已失效的保险声明比没有声明更坏 —— 读者不会再去核。
              f"同指={row['same']}｜**==HEAD={row['same']}**｜dirty={row['dirty']}｜@ts={_ts}")
        if row["same"] != "YES" and rc == 0:
            rc = 3
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
