#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""TSK-DEL-0723 判据：旧名残留扫描（陈方弦 2026-11-29T00:16 五条逐条落实）。

★ 最要紧的一条不是"能扫到"，而是**负控放在扫面内**：
  我今晚第 4 次假绿的成因就是"变异体写 /tmp ⇒ import 崩 ⇒ 该码不出现 ⇒ 读成通过"。
  `/tmp` 里的件，消费者集合恒为空 —— 所以负控必须落在**会被扫描面覆盖**的目录里。
  而扫面用 `git ls-files`（不用 find，避免扫到未跟踪物）⇒ 负控件必须**先进索引**才能被扫到，
  这就是"两条要求互相牵制"的地方：判据必须同时守住两边。
"""
import json
import os
import shutil
import subprocess
import sys

BASE = "/home/cx/dptest"
TOOL = os.path.join(BASE, "tools", "lint-stale-refs.py")
NEGDIR = os.path.join(BASE, "reports", "evidence", "_negctl")
NEGFILE = os.path.join(NEGDIR, "negctl-stale-ref.sh")
OK = FAIL = 0


def ck(name, cond, detail=""):
    global OK, FAIL
    if cond:
        OK += 1
        print("  ✅ %s" % name)
    else:
        FAIL += 1
        print("  ❌ %s" % name)
        if detail != "":
            print("     → %s" % (str(detail)[:500],))


def run(extra=()):
    r = subprocess.run([sys.executable, TOOL, "--json", *extra], capture_output=True, text=True)
    try:
        j = json.loads(r.stdout)
    except Exception:
        j = {}
    return r.returncode, j


def main():
    print("[① 扫面口径：git ls-files（不是 find）]")
    src = open(TOOL, encoding="utf-8").read()
    ck("①-1 源码里用 git ls-files 取清单（含 'ls-files' 且不含 os.walk/glob 扫面）",
       "ls-files" in src and "os.walk" not in src, "")
    rc, j = run()
    ck("①-2 三个扫面前缀都在（reports/evidence, docs, reports）",
       set(["reports/evidence", "docs", "reports"]) <= set(j.get("roots") or []), j.get("roots"))

    print("\n[② 输出三件：扫了多少文件 / 命中几个文件 / 每个命中的 文件:行（hits=0 也要打）]")
    ck("②-1 scanned_files 是数且 > 1000", isinstance(j.get("scanned_files"), int) and j["scanned_files"] > 1000,
       j.get("scanned_files"))
    ck("②-2 hit_files 是列表（hits=0 时也要存在）", isinstance(j.get("hit_files"), list), j.get("hit_files"))
    ck("②-3 每个命中都带 file 与 line", all(h.get("file") and h.get("line") for h in (j.get("hits") or [])),
       (j.get("hits") or [])[:2])
    ck("②-4 listed 附了「谁定的」（--limit）—— 否则 `N/M` 会读成『我只发现 N 条』",
       "limit" in j, j.get("limit"))

    print("\n[③ 散文提及不判红（否则那种红会教人删注释）]")
    ck("③-1 prose 与 hits 分开两列，且 prose 非空（本仓确有诚实的旧名叙述）",
       isinstance(j.get("prose"), list) and len(j["prose"]) > 0, len(j.get("prose") or []))
    ck("③-2 记录面（*.jsonl / reports/evidence/**）里的旧名进 prose 不进 hits",
       all(not (h["file"].endswith(".jsonl") or h["file"].startswith("reports/evidence/"))
           for h in (j.get("hits") or [])), [h["file"] for h in (j.get("hits") or [])][:3])

    print("\n[④ 负控必须放在**扫面内**，且必须真的被判红]")
    os.makedirs(NEGDIR, exist_ok=True)
    try:
        with open(NEGFILE, "w", encoding="utf-8") as f:
            f.write("#!/bin/bash\npython3 tools/whatever.py --in reports/stage-submissions.jsonl\n")
        # 扫面用 git ls-files ⇒ 负控件必须先进索引才可见（两条要求互相牵制，判据要同时守）
        subprocess.run(["git", "-C", BASE, "add", "-N", NEGFILE], capture_output=True, text=True)
        rc2, j2 = run()
        hit = [h for h in (j2.get("hits") or []) if "_negctl" in h["file"]]
        ck("④-1 负控件进索引后被扫到（扫面覆盖）", bool(hit), hit[:2])
        ck("④-2 旧名出现在**命令串**里 ⇒ 判红（kind=ref）", bool(hit) and rc2 == 1, (rc2, hit[:1]))
        ck("④-3 负控目录**不享受记录豁免**（否则负控必然假绿）",
           not any(h["file"].startswith("reports/evidence/_negctl") for h in (j2.get("prose") or [])),
           "")
    finally:
        subprocess.run(["git", "-C", BASE, "rm", "--cached", "-q", NEGFILE], capture_output=True, text=True)
        shutil.rmtree(NEGDIR, ignore_errors=True)
    rc3, j3 = run()
    ck("④-4 清理后回到清理前的形态（负控不留痕）",
       [h["file"] for h in (j3.get("hits") or [])] == [h["file"] for h in (j.get("hits") or [])], "")

    print("\n[⑤ 只扫不改：证据件一个字不动]")
    ev = os.path.join(BASE, "reports", "evidence")
    before = subprocess.run(["git", "-C", BASE, "status", "--porcelain", "--", "reports/evidence"],
                            capture_output=True, text=True).stdout
    run()
    after = subprocess.run(["git", "-C", BASE, "status", "--porcelain", "--", "reports/evidence"],
                           capture_output=True, text=True).stdout
    ck("⑤-1 跑一次不改动 reports/evidence 的任何内容", before == after, (before[:200], after[:200]))

    print("\n[⑥ 什么都没看 ⇒ rc=4（0 组重命名不是全绿）]")
    rc4, j4 = run(["--roots", "docs/__不存在的目录__"])
    ck("⑥-1 扫面为空 ⇒ rc=**4**", rc4 == 4, (rc4, j4.get("scanned_files")))

    print("\n[⑦ 变异必翻转：把分类一律判散文 ⇒ 负控不再红]")
    mut = src.replace('        return "prose" if record else "ref"', '        return "prose"', 1)
    ck("⑦-0 变异确实改到了分类", mut != src, "")
    mp = "/tmp/_mut-stale-refs.py"
    open(mp, "w", encoding="utf-8").write(mut)
    os.makedirs(NEGDIR, exist_ok=True)
    try:
        with open(NEGFILE, "w", encoding="utf-8") as f:
            f.write("#!/bin/bash\npython3 tools/whatever.py --in reports/stage-submissions.jsonl\n")
        subprocess.run(["git", "-C", BASE, "add", "-N", NEGFILE], capture_output=True, text=True)
        r7 = subprocess.run([sys.executable, mp, "--json"], capture_output=True, text=True)
        try:
            _j7 = json.loads(r7.stdout)
        except Exception:
            _j7 = {}
        # ★ 不许用 rc 当判据：本仓别处还有**链接目标**形态的真残留（那条分支没被变异），
        #   于是 rc 仍是 1 —— 我第一版就是拿 rc 断言，结果红在"变异没翻转向量"上，而不是真问题。
        #   正确的断言是**逐对象比**：负控那一条命中必须消失。
        ck("⑦-1 变异后**负控那条命中消失**（逐对象比，不用 rc —— rc 会被别处的真残留挡住）",
           not any("_negctl" in h.get("file", "") for h in (_j7.get("hits") or [])),
           [h.get("file") for h in (_j7.get("hits") or [])][:3])
        ck("⑦-2 变异体无 Traceback（崩溃也是一种结果，也要被断言）",
           "Traceback" not in (r7.stderr or ""), (r7.stderr or "")[:300])
    finally:
        subprocess.run(["git", "-C", BASE, "rm", "--cached", "-q", NEGFILE], capture_output=True, text=True)
        shutil.rmtree(NEGDIR, ignore_errors=True)

    print("\n判据：✅%d ❌%d" % (OK, FAIL))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/lint-stale-refs.py", "measured_domain": OK + FAIL,
                      "target_domain": 17, "pass": OK, "fail": FAIL,
                      "rc": 0 if FAIL == 0 else 1}, ensure_ascii=False))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
