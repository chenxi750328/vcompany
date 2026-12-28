#!/usr/bin/env python3
"""静默假成功判据：命令返回 success，但台账没有相应变化 —— 这类"没生效还报成功"是最贵的假绿。

今晚实例：VP 报 task-update 的 --note-append「给了参数却没生效还返回 success」。
本判据不猜，直接把三条滥用路径在沙箱里跑一遍，读**台账真实变化**而不是读返回值。
判据：
  N1 --note-append 单独（不给 --note）⇒ 不得 success（否则 = 空转成功）
  N2 --note "X" --note-append ⇒ 台账必须真的多出含 X 的记录（否则 = 假成功）
  N3 --note-append "X"（把 flag 当取值）⇒ 必须非 0 退出（否则 = 静默吞掉取值）
用法：--check ｜ --self-test
"""
import argparse, json, os, shutil, subprocess, sys, tempfile

ROOT = "/home/cx/dptest"
LEDGER = os.path.join(ROOT, "data/task-registry.jsonl")
TASK = "TSK-GRV-0369"


def sandbox():
    d = tempfile.mkdtemp(prefix="silent-noop-")
    rows = [json.loads(l) for l in open(LEDGER, encoding="utf-8") if l.strip()]
    r = [x for x in rows if x.get("id") == TASK][-1]
    open(os.path.join(d, "task-registry.jsonl"), "w", encoding="utf-8").write(
        json.dumps(r, ensure_ascii=False) + "\n")
    return d


def run(d, args):
    env = dict(os.environ, TASK_REGISTRY=os.path.join(d, "task-registry.jsonl"),
               TASK_REGISTER_ROOT=d)
    p = subprocess.run([sys.executable, "tools/task-update.py", "--id", TASK] + args,
                       cwd=ROOT, capture_output=True, text=True, env=env, timeout=90)
    out = p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""
    try:
        j = json.loads(out)
    except Exception:
        j = {}
    return p.returncode, j, out


def ledger_text(d):
    return open(os.path.join(d, "task-registry.jsonl"), encoding="utf-8").read()


def judge(cases):
    """cases: [(name, rc, json, ledger_before, ledger_after)]；判据只认台账与 rc。"""
    bad = []
    n1, n2, n3 = cases
    if n1[2].get("success") is True:
        bad.append("N1 --note-append 单独返回 success（空转成功）")
    if n3[1] == 0:
        bad.append("N3 --note-append 取值被静默吞掉（rc=0）")
    if "NOOP-MARK-9182" not in n2[4]:
        bad.append("N2 报 success 但台账没有该记录（假成功）")
    return bad


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        # 负控：喂一条"报 success 但台账没变"的假记录 ⇒ 判据必须红
        fake = [("N1", 0, {"success": False}, "", ""),
                ("N2", 0, {"success": True}, "", "台账无标记"),
                ("N3", 0, {}, "", "")]
        b = judge(fake)
        ok1 = len(b) == 2   # N2 假成功 + N3 静默吞取值
        print(("  ✅ " if ok1 else "  ❌ ") + "负控 假成功样本 ⇒ 判红 %d 条（应 2）" % len(b))
        good = [("N1", 1, {"success": False}, "", ""),
                ("N2", 0, {"success": True}, "", "NOOP-MARK-9182 在台账"),
                ("N3", 1, {}, "", "")]
        ok2 = judge(good) == []
        print(("  ✅ " if ok2 else "  ❌ ") + "正例 真实生效样本 ⇒ 判绿")
        print("SELFTEST: %s（正例 1 / 负控 1）" % ("PASS" if ok1 and ok2 else "FAIL"))
        return 0 if (ok1 and ok2) else 1
    d = sandbox()
    try:
        before = ledger_text(d)
        rc1, j1, _ = run(d, ["--note-append"])
        rc2, j2, _ = run(d, ["--note", "NOOP-MARK-9182", "--note-append"])
        after = ledger_text(d)
        rc3, j3, _ = run(d, ["--note-append", "NOOP-MARK-9182"])
        bad = judge([("N1", rc1, j1, before, after), ("N2", rc2, j2, before, after),
                     ("N3", rc3, j3, before, after)])
        for x in bad:
            print("  ❌ " + x)
        print("RESULT: %s（N1 rc=%d / N2 rc=%d / N3 rc=%d / 台账含标记=%s）"
              % ("PASS" if not bad else "FAIL", rc1, rc2, rc3,
                 "NOOP-MARK-9182" in after))
        return 0 if not bad else 1
    finally:
        shutil.rmtree(d, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
