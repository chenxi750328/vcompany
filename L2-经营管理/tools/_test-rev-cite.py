#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：rev 引用必须带类型（陈方思 2026-11-29T12:42 §一 的机械落地）。

一阶：commit 前缀必须判成 commit；工作区 sha256 前缀必须判成 worktree_sha256（不是 commit）。
二阶：裸 token 不可判时 lint 必须报出来；带 sha256: 前缀则放行（读者不用猜）。
三阶：变异——把「不可判 → 报出来」改成静默跳过 ⇒ ①-3 必红。
现场复现：我写过的 `_judge_guard.py@137fb218`，137fb218 其实是 tsv 的工作区 sha256 前 8 位。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(BASE, "tools", "rev-cite.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def run(*args):
    r = subprocess.run([sys.executable, TOOL] + list(args), capture_output=True, text=True, timeout=300)
    return r.returncode, (r.stdout or "") + (r.stderr or "")


def main():
    print("[① repo 里真实存在的对象：类型必须判得出来]")
    rc, out = run("check", "HEAD")
    ck("①-0 HEAD 可判（判据自身能跑）", "commit" in out, out[:120])
    rc, out = run("check", "fa30c270")
    ck("①-1 fa30c270 ⇒ commit（陈方思 12:42 给的那张表的真提交）",
       '"kind": "commit"' in out and rc == 0, out[:160])

    _td = tempfile.mkdtemp(prefix="revcite-")
    _f = os.path.join(_td, "t.tsv")
    open(_f, "w", encoding="utf-8").write("kind\treason\n")
    import hashlib
    _h8 = hashlib.sha256(open(_f, "rb").read()).hexdigest()[:8]
    rc, out = run("check", _h8, "--file", _f)
    ck("①-2 工作区 sha256 前缀 ⇒ worktree_sha256（**不是 commit**），且给出建议写法 sha256:…",
       '"kind": "worktree_sha256"' in out and ("sha256:%s" % _h8) in out, out[:160])
    ck("①-3 不可判的裸 token ⇒ rc=3（FINDINGS），不许静默放行",
       run("check", "deadbeef")[0] == 3, run("check", "deadbeef")[:2])

    print("\n[② 文件级 lint：裸 token 要被指出来，带类型前缀的放行]")
    _bad = os.path.join(_td, "bad.md")
    open(_bad, "w", encoding="utf-8").write("按 `_judge_guard.py@%s` 出的表\n" % _h8)
    rc2, out2 = run("lint", _bad, "--json")
    ck("②-1 裸的工作区哈希被指出（现场复现：@137fb218 那种写法）",
       rc2 == 3 and json.loads(out2.strip().splitlines()[-1]).get("n") == 1, out2[:200])
    _ok = os.path.join(_td, "ok.md")
    open(_ok, "w", encoding="utf-8").write("按 `_judge_guard.py@sha256:%s` 出的表\n" % _h8)
    ck("②-2 带 `sha256:` 前缀 ⇒ 放行（读者不用猜类型）", run("lint", _ok)[0] == 0, run("lint", _ok))

    print("\n[③ 三阶：变异 ⇒ ②-1 必红]")
    _src = open(TOOL, encoding="utf-8").read()
    _anchor = '        if kind == "unknown":'
    ck("③-0 变异锚点存在", _anchor in _src, "锚点未命中")
    if _anchor in _src:
        _mut = _src.replace(_anchor, '        if False:', 1)
        _mp = os.path.join(BASE, "tools", "_mut_revc_lint.py")
        try:
            open(_mp, "w", encoding="utf-8").write(_mut)
            r = subprocess.run([sys.executable, _mp, "lint", _bad, "--json"],
                               capture_output=True, text=True, timeout=300)
            d = {}
            for ln in (r.stdout or "").strip().splitlines():
                try:
                    d = json.loads(ln)
                except Exception:                                  # noqa: BLE001
                    pass
            ck("③-1 不报不可判 token ⇒ n=0（证明 ②-1 的绿由那条判定产生）", d.get("n") == 0, d.get("n"))
        finally:
            if os.path.exists(_mp):
                os.unlink(_mp)

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/rev-cite.py", "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
