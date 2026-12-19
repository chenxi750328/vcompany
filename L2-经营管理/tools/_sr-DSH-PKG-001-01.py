#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""回归用例 SR-DSH-PKG-001-01（FT-DSH-PKG-001）
验收原文：`tools/dsh-pkg-lock.sh --status` 显示全锁（基线 908）。

★ 判据不能只 grep「✅ 全部上锁」——
  那句话是脚本自己打印的乐观结论，**锁真的在不在没被验证**。
  一条只会读对方自述的用例，等于把被测件的结论当证据（假绿的标准形态）。
  所以本条判两件事，缺一不算：
    ① `--status` 输出里的**计数**：已锁 == 总文件数，且未锁 == 0
    ② **抽检真实锁位**：随机抽 N 个文件跑 `lsattr`，必须含 `i` 标志（不可变）
  ⇒ ①是对方的自述，②是自己量的。两个都过才算绿。

★ 基线 908 的含义：908 是 2026-11-02 事故后上锁的文件数。
  文件总数会随升级变化（升级时先解锁再加文件），所以**不判"== 908"**，
  而是判「已锁数 == 当前文件总数 且 未锁 == 0」；908 只作为下界报警
  （总数 < 908 ⇒ 有文件不见了，报红）。

三态：绿 / 红 / 未检（lsattr 不可用 ⇒ ②未检 ⇒ 整条记未检，不冒充绿）
rc：0 绿 ｜ 1 红 ｜ 2 不可判

用法：
  python3 tools/_sr-DSH-PKG-001-01.py
  python3 tools/_sr-DSH-PKG-001-01.py --selftest    # 自证：锁掉了必须能红
"""
from __future__ import annotations

import argparse
import os
import random
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOCK = os.path.join(ROOT, "tools", "dsh-pkg-lock.sh")
PKG = os.path.expanduser("~/.local/dsh-02/node_modules/@deepseek-ai")
BASELINE_FILES = 908


def sh(cmd, timeout=180):
    try:
        r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=timeout, cwd=ROOT)
        return r.returncode, (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return -1, str(e)


def parse_status(text):
    """从 --status 输出里取计数：共 N，已锁 M，未锁 K"""
    m = re.search(r"共\s*(\d+)\s*个.*?已锁\s*(\d+).*?未锁\s*(\d+)", text)
    if not m:
        return None
    return {"total": int(m.group(1)), "locked": int(m.group(2)), "unlocked": int(m.group(3))}


def lsattr_i(path):
    rc, out = sh("lsattr %s" % path, timeout=30)
    if rc != 0:
        return None
    first = out.split()
    return bool(first) and "i" in first[0]


def sample_locked_files(n=5, seed=0):
    """从上游包目录随机抽 n 个 lib/*.js（确定性：固定 seed，便于复核）"""
    if not os.path.isdir(PKG):
        return None
    files = []
    for d in sorted(os.listdir(PKG)):
        lib = os.path.join(PKG, d, "lib")
        if not os.path.isdir(lib):
            continue
        for f in sorted(os.listdir(lib)):
            if f.endswith(".js"):
                files.append(os.path.join(lib, f))
    if not files:
        return None
    rnd = random.Random(seed)
    return rnd.sample(files, min(n, len(files)))


def judge(text=None, probe=None):
    """text/probe 参数用于自证注入；生产传 None 走真跑"""
    if text is None:
        rc, text = sh("bash tools/dsh-pkg-lock.sh --status")
        if rc != 0:
            return {"state": "未检", "why": "dsh-pkg-lock.sh --status rc=%d 跑不起来" % rc}
    cnt = parse_status(text)
    if cnt is None:
        return {"state": "未检", "why": "输出里认不出「共N 已锁M 未锁K」，无法判"}

    findings = []
    # ① 自述计数
    if cnt["unlocked"] != 0:
        findings.append("未锁 %d 个 ≠ 0" % cnt["unlocked"])
    if cnt["locked"] != cnt["total"]:
        findings.append("已锁 %d ≠ 总数 %d" % (cnt["locked"], cnt["total"]))
    if cnt["total"] < BASELINE_FILES:
        findings.append("总数 %d < 基线 %d（有文件不见了）" % (cnt["total"], BASELINE_FILES))

    # ② 真实锁位抽检（不看对方自述）
    if probe is None:
        samples = sample_locked_files()
        if samples is None:
            return {"state": "未检", "why": "上游包目录不存在，②抽检做不了", "counts": cnt, "findings": findings}
        probe = {p: lsattr_i(p) for p in samples}
    bad = []
    unknown = []
    for p, v in probe.items():
        if v is None:
            unknown.append(p)
        elif not v:
            bad.append(p)
    if bad:
        findings.append("抽检 %d 个文件**没有 i 标志**：%s"
                        % (len(bad), [os.path.basename(b) for b in bad[:3]]))
    if unknown and not bad:
        return {"state": "未检", "why": "lsattr 不可用（%d 个抽检读不到），②做不了 ⇒ 不冒充绿" % len(unknown),
                "counts": cnt, "findings": findings}

    state = "红" if findings else "绿"
    return {"state": state, "counts": cnt, "probe": probe, "findings": findings,
            "why": ("；".join(findings) if findings else
                    "已锁 %d/%d 未锁 0，且抽检 %d 个文件真带 i 标志" % (cnt["locked"], cnt["total"], len(probe)))}


def report(r):
    print("=== SR-DSH-PKG-001-01 · 上游包只读锁 ===")
    if r.get("counts"):
        c = r["counts"]
        print("  ① 自述计数：共 %d ｜ 已锁 %d ｜ 未锁 %d" % (c["total"], c["locked"], c["unlocked"]))
    if r.get("probe"):
        print("  ② 真实锁位抽检（自己量，不看对方自述）：")
        for p, v in sorted(r["probe"].items()):
            print("       %s  i=%s" % (os.path.basename(p)[:48], v))
    for f in r.get("findings") or []:
        print("     ✗ %s" % f)
    print()
    print("  结果：%s —— %s" % (r["state"], r["why"]))
    return 0 if r["state"] == "绿" else (1 if r["state"] == "红" else 2)


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    GOOD = "上游包只读锁：共 908 个 lib/*.js，已锁 908，未锁 0\n✅ 全部上锁\n"
    GOODP = {"/x/a.js": True, "/x/b.js": True}

    rep("阶1 计数合规+抽检带 i ⇒ 绿", judge(GOOD, GOODP)["state"] == "绿")
    rep("阶2 未锁 3 个 ⇒ 红", judge("共 908 个 lib/*.js，已锁 905，未锁 3", GOODP)["state"] == "红")
    rep("阶3 已锁≠总数 ⇒ 红", judge("共 908 个 lib/*.js，已锁 900，未锁 0", GOODP)["state"] == "红")
    rep("阶4 总数 < 基线 908 ⇒ 红（有文件不见了）",
        judge("共 900 个 lib/*.js，已锁 900，未锁 0", GOODP)["state"] == "红")
    # ★ 阶5 关键：对方自述"全上锁"但抽检没 i 标志 ⇒ 必须红（本条存在的理由）
    r = judge(GOOD, {"/x/a.js": True, "/x/b.js": False})
    rep("阶5 ★自述'✅ 全部上锁'但抽检没 i 标志 ⇒ 红（不信自述，自己量）",
        r["state"] == "红", r["findings"][:1])
    # 阶6 lsattr 不可用 ⇒ 未检，不许冒充绿
    rep("阶6 lsattr 读不到 ⇒ 未检（不冒充绿）", judge(GOOD, {"/x/a.js": None})["state"] == "未检")
    # 阶7 输出认不出计数 ⇒ 未检
    rep("阶7 输出认不出计数 ⇒ 未检", judge("随便一段话", GOODP)["state"] == "未检")

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if not os.path.isfile(LOCK):
        print("⏭️  不可判：%s 不存在" % LOCK)
        return 2
    return report(judge())


if __name__ == "__main__":
    sys.exit(main())
