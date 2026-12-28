#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ac-scope-judge 的三阶自证：用**临时 git 仓库**做夹具（不绑本仓历史）。

为什么不绑本仓：本仓历史会被别人改，夹具一改就红/改回去就绿 —— 那是测件不是测判据。
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools/ac-scope-judge.py")
COUNT = [0]
FAIL = []


def chk(name, cond, detail=""):
    COUNT[0] += 1
    if cond:
        print("  ✅ %s%s" % (name, ("｜" + detail) if detail else ""))
    else:
        FAIL.append(name)
        print("  ❌ %s%s" % (name, ("｜" + detail) if detail else ""))


def sh(repo, *a):
    return subprocess.run(list(a), cwd=repo, capture_output=True, text=True)


def newrepo():
    d = tempfile.mkdtemp(prefix="acscope-")
    sh(d, "git", "init", "-q")
    sh(d, "git", "config", "user.email", "t@t")
    sh(d, "git", "config", "user.name", "t")
    for f in ("tools/", "docs/"):
        os.makedirs(os.path.join(d, f), exist_ok=True)
    return d


def commit(repo, files):
    for f, c in files.items():
        p = os.path.join(repo, f)
        os.makedirs(os.path.dirname(p) or repo, exist_ok=True)
        open(p, "w", encoding="utf-8").write(c)
    sh(repo, "git", "add", "-A")
    sh(repo, "git", "commit", "-qm", "c")


def wl(repo, prefixes, never=("docs/", "config/ac-scope.json")):
    p = os.path.join(repo, "config/ac-scope.json")
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump({"impl_prefixes": list(prefixes), "never_impl": list(never),
               "default_range_head": "HEAD"}, open(p, "w", encoding="utf-8"), ensure_ascii=False)
    return p


def run(repo, wlp, rng):
    r = subprocess.run([sys.executable, TOOL, "--repo", repo, "--whitelist", wlp, "--range", rng, "--json"],
                       capture_output=True, text=True)
    try:
        return json.loads(r.stdout), r.returncode
    except Exception:
        return {"code": -1, "raw": (r.stdout + r.stderr)[-300:]}, r.returncode


def main():
    repo = newrepo()
    try:
        wlp = wl(repo, ["tools/"])
        commit(repo, {"tools/a.py": "x=1\n", "config/ac-scope.json": open(wlp, encoding="utf-8").read()})
        base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()

        # ① 好样本：只改 tools/ ⇒ rc=0
        commit(repo, {"tools/b.py": "y=2\n"})
        v, rc = run(repo, wlp, base + "..HEAD")
        chk("① 只改实现面（tools/）⇒ rc=0", rc == 0, "rc=%d｜%s" % (rc, v.get("why")))

        # ② 越界：改 docs/ ⇒ rc=3 OUT_OF_SCOPE
        b2 = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        commit(repo, {"docs/rule.md": "改了判据正文\n"})
        v, rc = run(repo, wlp, b2 + "..HEAD")
        kinds = [f["kind"] for f in v.get("findings", [])]
        chk("② 改判据正文（docs/）⇒ rc=3 且标 OUT_OF_SCOPE", rc == 3 and "OUT_OF_SCOPE" in kinds,
            "rc=%d｜%s" % (rc, kinds))

        # ③ 自我扩权：同批改了白名单 ⇒ rc=3 WHITELIST_TOUCHED（核心规则）
        b3 = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        wl2 = wl(repo, ["tools/", "docs/"])          # 作者把自己的判据路径塞进白名单
        commit(repo, {"config/ac-scope.json": open(wl2, encoding="utf-8").read(), "docs/rule.md": "又改\n"})
        v, rc = run(repo, wl2, b3 + "..HEAD")
        kinds = [f["kind"] for f in v.get("findings", [])]
        chk("③ 同批改白名单自我扩权 ⇒ rc=3 WHITELIST_TOUCHED", rc == 3 and "WHITELIST_TOUCHED" in kinds,
            "rc=%d｜%s" % (rc, kinds))

        # ④ never_impl 兜底：白名单里写了 docs/，但 never_impl 也写了 docs/ ⇒ 仍不许
        b4 = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo, capture_output=True, text=True).stdout.strip()
        commit(repo, {"docs/rule2.md": "再改\n"})
        v, rc = run(repo, wl2, b4 + "..HEAD")
        kinds = [f["kind"] for f in v.get("findings", [])]
        chk("④ impl 里含 docs/ 但 never_impl 优先 ⇒ 仍 rc=3", rc == 3 and "WHITELIST_TOUCHED" in kinds,
            "rc=%d｜%s" % (rc, kinds))

        # ⑤ 空跑：范围内无改动 ⇒ rc=22
        v, rc = run(repo, wlp, "HEAD..HEAD")
        chk("⑤ 空跑（无改动）⇒ rc=22，不许绿", rc == 22, "rc=%d｜%s" % (rc, v.get("why")))

        # ⑥ 白名单不存在 ⇒ rc=1（判据自身坏，不是"全绿"）
        v, rc = run(repo, os.path.join(repo, "nope.json"), "HEAD~1..HEAD")
        chk("⑥ 白名单缺失 ⇒ rc=1（判据自身坏）", rc == 1, "rc=%d" % rc)
    finally:
        shutil.rmtree(repo, ignore_errors=True)

    print("\n判据：✅ %d ❌ %d" % (COUNT[0] - len(FAIL), len(FAIL)))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
