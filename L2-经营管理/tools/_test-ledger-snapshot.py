#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""_test-ledger-snapshot.py — 台账快照轮转的判据（GIT 策略 V1 · 方案 B 的保险）

为什么必须判：台账移出 git 之后，快照就是唯一历史。快照工具若"看起来成功但恢复不了"，
等于把"没有历史"伪装成"有历史"——比不分层更坏。所以本判据重点测**恢复**与**坏包必红**。

判据（5 格 + 2 负控）：
  ① 生成：archive 落盘 + 索引追加 + members 数与源一致
  ② 校验：--verify 通过（rc=0）
  ③ 负控·坏包：包体被改 ⇒ --verify 必须 rc=4（证明 sha256 校验真在判，不是恒真）
  ④ 保留策略：dry-run 不删；--apply 按「日 N / 周 N / release 永久」真删，release 不被删（第二个负控：删多了也红）
  ⑤ list 可读：份数与策略一致

隔离：全部在 /tmp 临时目录里造（SNAP_DIR / SNAP_KEEP_* / --src 三个 seam），不碰真台账。
rc：0 全绿 ｜ 1 有红
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

R = "/home/cx/dptest"
TOOL = os.path.join(R, "tools/ledger-snapshot.py")
FAILS = []
PASSED = [0]


def ck(name, cond, detail=""):
    print(("✅ " if cond else "❌ ") + name + (("  ｜ " + detail) if detail else ""))
    if cond:
        PASSED[0] += 1
    else:
        FAILS.append(name)


def run(args, env_extra):
    env = dict(os.environ, **env_extra)
    return subprocess.run([sys.executable, TOOL] + args, capture_output=True, text=True, timeout=180, env=env)


def main():
    print("=" * 68)
    print("判据：台账快照轮转（方案 B 的保险）")
    print("=" * 68)
    tmp = tempfile.mkdtemp(prefix="snapjudge-")
    src = os.path.join(tmp, "src")
    snap = os.path.join(tmp, "snap")
    os.makedirs(src)
    for n in ("a.jsonl", "b.jsonl", "c.jsonl"):
        with open(os.path.join(src, n), "w", encoding="utf-8") as f:
            f.write('{"k":"%s"}\n' % n)
    env = {"SNAP_DIR": snap, "SNAP_KEEP_DAILY": "2", "SNAP_KEEP_WEEKLY": "1"}

    # ① 生成
    r = run(["--create", "--src", src], env)
    idx = os.path.join(snap, "index.jsonl")
    ok1 = r.returncode == 0 and os.path.exists(idx)
    rows = [json.loads(l) for l in open(idx, encoding="utf-8")] if ok1 else []
    ck("① 生成快照 + 追加索引", ok1 and len(rows) == 1, "rc=%s rows=%d" % (r.returncode, len(rows)))
    arch = rows[0]["archive"] if rows else ""
    ck("① 索引记 3 个成员且含 sha256", bool(rows) and len(rows[0].get("members") or []) == 3
       and all(m.get("sha256") for m in rows[0]["members"]), "members=%d" % len(rows[0].get("members") or []) if rows else "无")

    # ② 校验通过
    r = run(["--verify", arch], env)
    ck("② --verify 恢复演练通过", r.returncode == 0, "rc=%s %s" % (r.returncode, (r.stdout or "").strip()[:60]))

    # ③ 负控：坏包必红
    bad = os.path.join(snap, "bad.tar.zst")
    shutil.copyfile(os.path.join(snap, arch), bad)
    with open(bad, "r+b") as f:
        f.seek(max(0, os.path.getsize(bad) // 2))
        b = f.read(1) or b"\x00"
        f.seek(max(0, os.path.getsize(bad) // 2))
        f.write(bytes([b[0] ^ 0xFF]))
    with open(idx, "a", encoding="utf-8") as f:
        rec = dict(rows[0]); rec["archive"] = "bad.tar.zst"
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    r = run(["--verify", "bad.tar.zst"], env)
    ck("③ 负控·坏包 ⇒ --verify rc=4（校验真在判）", r.returncode == 4, "rc=%s" % r.returncode)

    # ④ 保留策略：造 5 份跨天 + 1 份 release
    with open(idx, "w", encoding="utf-8") as f:
        import datetime as dt
        base = dt.datetime.now().astimezone()
        plan = [(base, "a"), (base, "b"), (base - dt.timedelta(days=1), "c"),
                (base - dt.timedelta(days=2), "d"), (base - dt.timedelta(days=20), "e")]
        for ts, suf in plan:
            name = "ledger-%s.tar.zst" % ts.strftime("%Y%m%dT%H%M%S")
            open(os.path.join(snap, name), "wb").write(b"x")
            f.write(json.dumps({"ts": ts.isoformat(timespec="seconds"), "archive": name,
                                "bytes": 1, "sha256": "x", "tag": "", "members": []},
                               ensure_ascii=False) + "\n")
        rel = "ledger-release-2026.12.07.tar.zst"
        open(os.path.join(snap, rel), "wb").write(b"x")
        f.write(json.dumps({"ts": (base - dt.timedelta(days=60)).isoformat(timespec="seconds"),
                            "archive": rel, "bytes": 1, "sha256": "x",
                            "tag": "release-2026.12.07", "members": []}, ensure_ascii=False) + "\n")
    before = len([x for x in os.listdir(snap) if x.endswith(".zst")])
    r = run(["--prune"], env)                       # dry-run
    after_dry = len([x for x in os.listdir(snap) if x.endswith(".zst")])
    ck("④a dry-run 不删任何文件", before == after_dry, "%d→%d" % (before, after_dry))
    r = run(["--prune", "--apply"], env)
    left = [x for x in os.listdir(snap) if x.endswith(".zst") and not x.startswith("bad")]
    ck("④b --apply 按策略删（留 ≤ 日2+周1+release1）", 1 <= len(left) <= 4, "剩=%d" % len(left))
    ck("④c 负控·release 归档永久保留（删多了也红）",
       os.path.exists(os.path.join(snap, "ledger-release-2026.12.07.tar.zst")), "release 在盘")

    # ⑤ list
    r = run(["--list"], env)
    ck("⑤ --list 可读且显示保留策略", r.returncode == 0 and "保留策略" in (r.stdout or ""),
       (r.stdout or "").strip().splitlines()[-1][:60] if r.stdout else "")


    # ⑥ 并发写：快照期间源文件仍在被追加 ⇒ verify 仍必须通过
    #   （真实场景：data/health/*.jsonl 每秒都在写。这条格抓到过真 bug：
    #     原来"tar 完再回头读工作区算 sha"，心跳文件在这两者之间被写 ⇒ sha256 不符，
    #     把"工具算错"伪装成"数据被篡改"。）
    import threading, time as _t
    src2 = os.path.join(tmp, "src2"); os.makedirs(src2, exist_ok=True)
    hot = os.path.join(src2, "hot.jsonl")
    with open(hot, "w", encoding="utf-8") as f:
        f.write("".join('{"n":%d}\n' % i for i in range(2000)))
    stop = threading.Event()

    def writer():
        with open(hot, "a", encoding="utf-8") as f:
            i = 0
            while not stop.is_set():
                f.write('{"n":%d}\n' % i)
                f.flush()
                i += 1
                _t.sleep(0.002)

    th = threading.Thread(target=writer, daemon=True)
    th.start()
    snap2 = os.path.join(tmp, "snap2")
    env2 = {"SNAP_DIR": snap2, "SNAP_KEEP_DAILY": "7", "SNAP_KEEP_WEEKLY": "4"}
    r = run(["--create", "--src", src2], env2)
    stop.set(); th.join(timeout=5)
    rows2 = [json.loads(l) for l in open(os.path.join(snap2, "index.jsonl"), encoding="utf-8")] if r.returncode == 0 else []
    if rows2:
        r2 = run(["--verify", rows2[0]["archive"]], env2)
        ck("⑥ 并发写期间建快照 ⇒ verify 仍通过（sha 从包内算，不回头读活文件）", r2.returncode == 0,
           "rc=%s %s" % (r2.returncode, (r2.stdout or r2.stderr or "").strip()[:70]))
    else:
        ck("⑥ 并发写期间建快照 ⇒ verify 仍通过", False, "快照未生成 rc=%s" % r.returncode)

    shutil.rmtree(tmp, ignore_errors=True)
    print("-" * 68)
    print("判据：✅ %d ❌ %d" % (PASSED[0], len(FAILS)))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
