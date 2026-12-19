#!/usr/bin/env python3
"""TSK-GRV-0344③ 并发回归脚本（只读账本 + 只打测试实例，不碰生产）

用法:
  python3 tools/check-ledger-concurrency.py --url http://127.0.0.1:8411 \
      --registry /tmp/reg-conc.jsonl --task TSK-DEC-TEST-CONC --procs 20 --rounds 5

断言:
  A) HTTP 并发裁决：N 进程 × M 次同卡提交 → 恰好 1 个 200，其余 409（REV_CONFLICT），
     台账该卡只有 1 条 decided 行，JSON 行全部可解析（零丢行）
  B) 追加写并发：N 进程 × M 次 task-update 追加 → 行数增量 == N*M（O_APPEND 单写 + 同锁）
退出码：0=全绿；1=有断言失败
"""
from __future__ import annotations

import concurrent.futures as cf
import hashlib
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

BASE = "/home/cx/dptest"


def canon(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def http_choice(url, task_id, choice, rev, by="TEST"):
    body = {"task_id": task_id, "choice": choice, "by": by, "note": "并发回归(selftest)", "rev": rev}
    req = urllib.request.Request(url + "/api/rulings/task-choice",
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except Exception:
            return e.code, {}
    except Exception as e:  # 连接失败等
        return 0, {"error": str(e)}


def parse_ok(path):
    """所有行都能 json 解析 = 零丢行/零截断"""
    broken = 0
    total = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            total += 1
            try:
                json.loads(line)
            except Exception:
                broken += 1
    return total, broken


def main():
    ap = _UP()
    ap.add_argument("--url", default="http://127.0.0.1:8411")
    ap.add_argument("--registry", default="/tmp/reg-conc.jsonl")
    ap.add_argument("--task", default="TSK-DEC-TEST-CONC")
    ap.add_argument("--procs", type=int, default=20)
    ap.add_argument("--rounds", type=int, default=5)
    ap.add_argument("--by", default="TEST", help="提交身份；默认 TEST（selftest）。裁决路径需 --by 总裁，且签名账必须隔离")
    ap.add_argument("--signs", default=os.environ.get("JIANGHU_RULING_SIGNS") or "",
                    help="测试实例的签名账路径（必须非生产）")
    a = ap.parse_args()
    problems = []

    if a.by != "TEST" and not a.signs:
        print("拒绝运行：by=%s 时必须显式给 --signs 并把签名账隔离到临时目录" % a.by)
        return 2
    if a.by != "TEST":
        print("⚠ by=%s：仅打测试实例（%s），签名账=%s（非生产）" % (a.by, a.url, a.signs))

    # 0344 隔离硬断言：生产路径一律拒绝运行（2026-11-18 污染事故后加）
    PROD_PREFIXES = ("/home/cx/dptest/reviews-site/data/", "/home/cx/dptest/data/")
    for name, path in (("registry", a.registry), ("signs", a.signs)):
        if not path:
            continue
        real = os.path.realpath(path)
        if real.startswith(PROD_PREFIXES):
            print("拒绝运行：%s 指向生产路径 %s（测试必须用临时目录）" % (name, real))
            return 2

    # ── A) HTTP 并发裁决 ──────────────────────────────────────────
    rows = [json.loads(l) for l in open(a.registry, encoding="utf-8") if l.strip()]
    base = next((r for r in rows if r.get("id") == a.task), None)
    if base is None:
        print("缺少种子行：%s" % a.task)
        return 2
    seed = dict(base)
    seed["ruling"] = None
    seed["status"] = "pending"
    seed["title"] = "并发回归 A 轮"
    with open(a.registry, "a", encoding="utf-8") as f:
        f.write(json.dumps(seed, ensure_ascii=False) + "\n")
    rev = hashlib.sha256(canon(seed).encode()).hexdigest()[:16]
    dec_before = sum(1 for r in rows if r.get("id") == a.task and isinstance(r.get("ruling"), dict)
                     and r["ruling"].get("status") == "decided" and r.get("title") == "并发回归 A 轮")

    jobs = [(c, rev) for i in range(a.procs * a.rounds) for c in ("A", "B")]
    with cf.ThreadPoolExecutor(max_workers=a.procs) as ex:
        res = [f.result() for f in [ex.submit(http_choice, a.url, a.task, c, r, a.by) for c, r in jobs]]
    ok = sum(1 for st, _ in res if st == 200)
    conflict = sum(1 for st, _ in res if st == 409)
    other = [(st, b.get("code")) for st, b in res if st not in (200, 409)]
    print("A) 并发裁决尝试 %d 次 → 200=%d  409=%d  其他=%s" % (len(jobs), ok, conflict, other or "无"))
    if ok != 1:
        problems.append("A: 期望恰好 1 个 200，实际 %d" % ok)
    lines = [json.loads(l) for l in open(a.registry, encoding="utf-8") if l.strip()]
    dec = [r for r in lines if r.get("id") == a.task and isinstance(r.get("ruling"), dict)
           and r["ruling"].get("status") == "decided" and r.get("title") == "并发回归 A 轮"]
    delta = len(dec) - dec_before
    print("   A) 本轮新增 decided 行数 = %d（期望 1；历史累计 %d）" % (delta, len(dec)))
    if delta != 1:
        problems.append("A: 本轮 decided 增量 %d != 1" % delta)

    # ── B) 追加写并发（task-update 同锁 + O_APPEND）────────────────
    tmp_reg = a.registry + ".append-test"
    open(tmp_reg, "w").close()
    row = {"id": "TSK-DEL-CONC-APPEND", "category": "DEL", "title": "追加并发自测", "status": "open",
           "dedup_key": "conc-append", "origin": "self", "channel": "self", "note": "", "history": [], "change_history": []}
    with open(tmp_reg, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    before, _ = parse_ok(tmp_reg)
    env = dict(os.environ, TASK_REGISTRY=tmp_reg)

    def do_update(i):
        return subprocess.run([sys.executable, os.path.join(BASE, "tools/task-update.py"),
                               "--id", "TSK-DEL-CONC-APPEND", "--owner", "chenzhengfei"],
                              capture_output=True, text=True, env=env).returncode

    with cf.ThreadPoolExecutor(max_workers=a.procs) as ex:
        rcs = list(ex.map(do_update, range(a.procs * a.rounds)))
    okn = sum(1 for rc in rcs if rc == 0)
    after, broken = parse_ok(tmp_reg)
    print("B) 追加 %d 次 → 成功 %d，行数 %d → %d（期望 +%d），坏行 %d"
          % (a.procs * a.rounds, okn, before, after, a.procs * a.rounds, broken))
    if after - before != a.procs * a.rounds:
        problems.append("B: 行数增量 %d != %d（丢行）" % (after - before, a.procs * a.rounds))
    if broken:
        problems.append("B: 出现 %d 行不可解析（写截断）" % broken)

    print("\n结果:", "全绿" if not problems else "失败：" + "；".join(problems))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
