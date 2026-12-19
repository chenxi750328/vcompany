#!/usr/bin/env python3
"""判据稳定性检查：同一条命令连跑 N 次，结论必须一致。

陈正齐 2026-12-02 08:06：他在同一回合里跑了 4 次 judge-selftest-all，1 次 FAIL（ag-chat 接口）。
「抖动」比恒红恒绿更难发现，因为只跑一次时会以为它确定。
判据：N 次的 (rc, 归一化输出) 全部相同 ⇒ 稳定（绿）；任一不同 ⇒ 抖动（红）。
"""
import argparse, hashlib, subprocess, sys


def norm(s):
    """归一化：抹掉时刻/耗时/会话 id 等每跑必变的字段，只比结论。"""
    import re
    s = re.sub(r"\d+\.\d+s", "<T>", s)
    s = re.sub(r"\b\d{2}:\d{2}:\d{2}\b", "<CLK>", s)
    s = re.sub(r"chat-\d{8}-\d{6}-[0-9a-f]+", "<CHAT>", s)
    return s


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--cmd", default="")
    ap.add_argument("--repeat", type=int, default=3)
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args()
    if a.self_test:
        # 自证：稳定命令必须绿，抖动命令必须红
        cases = [("正例 稳定命令", "python3 -c \"print(1)\"", True),
                 ("负控 抖动命令", "python3 -c \"import random;print(random.random())\"", False)]
        badl = []
        for n, c, want in cases:
            r = run(c, 3)
            ok = r == want
            print(("  ✅ " if ok else "  ❌ ") + "%s ⇒ 稳定=%s（应 %s）" % (n, r, want))
            if not ok:
                badl.append(n)
        print("SELFTEST: %s（2 条：1 正例 / 1 负控）" % ("PASS" if not badl else "FAIL %s" % badl))
        return 0 if not badl else 1
    if not a.cmd:
        print("E_USAGE: 缺 --cmd（或用 --self-test 自证）"); return 64
    r = run(a.cmd, a.repeat)
    print("STABILITY: %s（连跑 %d 次）" % ("稳定" if r else "**抖动**", a.repeat))
    return 0 if r else 1


def run(cmd, n):
    sigs = set()
    for _ in range(n):
        p = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=600)
        sigs.add((p.returncode, hashlib.sha256(norm(p.stdout + p.stderr).encode()).hexdigest()))
    return len(sigs) == 1


if __name__ == "__main__":
    sys.exit(main())
