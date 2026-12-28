#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据：TSK-DEL-0736 —— 待提交清单必须**能被读**（分诊 / 可自动 vs 要人 / 是否落地 / 有无消费方）。

三阶：
  ① 正常：造一份夹具清单，分诊表、未核销数、落地判定、消费方扫描都必须给得出且**分子分母同屏**
  ② 负控：只放锁竞争 ⇒ rc=4（可自动重试，**不许判"已处理"**）；放一条 pathspec ⇒ rc=3（要人）
  ③ 变异：把 `root_cause` 的 pathspec 分支删掉 ⇒ 落进 other ⇒ ① 的分诊表必变（证明分诊表由那行产生）
另：write_commit 的两处（add / commit）必须**同一条物理条件同一个码**：锁竞争一律 E_INDEX_LOCKED。
"""
import json
import os
import subprocess
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUD = os.path.join(BASE, "tools", "pending-commits-audit.py")
P = F = 0


def ck(name, cond, detail=None):
    global P, F
    if cond:
        P += 1
        print("  ✅ %s" % name)
    else:
        F += 1
        print("  ❌ %s  %r" % (name, detail))


def run(ledger, tool=AUD):
    e = dict(os.environ, PENDING_COMMITS=ledger)
    r = subprocess.run([sys.executable, tool, "--json"], capture_output=True, text=True, env=e, timeout=600)
    try:
        return json.loads((r.stdout or "").strip() or "{}"), r.returncode
    except Exception:                                              # noqa: BLE001
        return {"_raw": (r.stdout or "")[-300:], "_err": (r.stderr or "")[-300:]}, r.returncode


def write_rows(rows):
    td = tempfile.mkdtemp(prefix="pc736-")
    p = os.path.join(td, "pending.jsonl")
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return p


def main():
    print("[① 分诊表：根因 / 可自动 vs 要人 / 核销 / 落地 / 消费方]")
    p1 = write_rows([
        {"at": "2026-11-29T05:00:00+08:00", "kind": "ledger", "code": "E_INDEX_LOCKED",
         "paths": ["data/task-registry.jsonl"], "sha8": {"data/task-registry.jsonl": "deadbeef"},
         "message": "m", "detail": "fatal: Unable to create '.git/index.lock': File exists."},
        {"at": "2026-11-29T05:01:00+08:00", "kind": "ledger", "code": "E_ADD_FAILED",
         "paths": ["data/task-registry.jsonl"], "sha8": {"data/task-registry.jsonl": "deadbeef"},
         "message": "m", "detail": "error: pathspec 'x' did not match any file(s) known to git"},
        {"at": "2026-11-29T05:02:00+08:00", "kind": "ledger", "code": "E_COMMIT_FAILED",
         "paths": ["rules/x.json"], "sha8": {"rules/x.json": "cafebabe"},
         "message": "m", "detail": "提交信息首行需含 [TAG] 标签"},
        {"at": "2026-11-29T05:03:00+08:00", "kind": "resolve", "count": 1, "note": "核销 1 条"},
    ])
    d1, rc1 = run(p1)
    ck("①-1 三个根因各归各位（index_lock / pathspec / tag_label），不许落 other",
       d1.get("by_cause") == {"index_lock": 1, "tag_label": 1, "pathspec": 1}, d1.get("by_cause"))
    ck("①-2 码×根因同屏（这就是 VP 说的『同一条件两个 code』能被看见的地方）",
       len(d1.get("code_x_cause") or {}) >= 3, d1.get("code_x_cause"))
    ck("①-3 可自动 vs 要人分开报，且分子分母同屏（real_n 在）",
       d1.get("auto_fixable_n") == 1 and d1.get("needs_human_n") == 2 and d1.get("real_n") == 3, d1)
    ck("①-4 核销**两种形态分开报**：按条数 1、按路径 0 ⇒ 未核销 2（不是拿总数减一个笼统的 done）",
       d1.get("resolved_n_count") == 1 and d1.get("resolved_n_by_path") == 0
       and d1.get("unresolved_n") == 2, d1)
    ck("①-5 内容落地给了三档（landed / absent / unknown），不缺省成布尔",
       set(d1.get("landed_by_content") or {}) >= {"landed_n", "absent_n", "unknown_n"}, d1.get("landed_by_content"))
    ck("①-6 消费方是**扫出来的**，不是写的（至少扫到 write_commit.py 自己）",
       any("write_commit" in r for r in (d1.get("readers") or [])), d1.get("readers"))
    ck("①-7 原因代码侧状态分开：tag_label=fixed_in_code（不需要人处理）",
       ((d1.get("cause_code_state") or {}).get("tag_label") or {}).get("state") == "fixed_in_code"
       and d1.get("obsolete_n") == 1, (d1.get("cause_code_state", {}).get("tag_label"), d1.get("obsolete_n")))

    print("\n[② 负控：可自动重试 ≠ 已处理]")
    p2 = write_rows([
        {"at": "2026-11-29T05:00:00+08:00", "kind": "ledger", "code": "E_INDEX_LOCKED",
         "paths": ["a.json"], "sha8": {"a.json": "x"}, "message": "m",
         "detail": "fatal: Unable to create '.git/index.lock': File exists."},
    ])
    d2, rc2 = run(p2)
    ck("②-1 只有锁竞争 ⇒ rc=4（不可判/待自动），**不许** rc=0 当成处理完", rc2 == 4, rc2)
    p3 = write_rows([
        {"at": "2026-11-29T05:00:00+08:00", "kind": "ledger", "code": "E_ADD_FAILED",
         "paths": ["a.json"], "sha8": {"a.json": "x"}, "message": "m",
         "detail": "error: pathspec 'y' did not match any file(s) known to git"},
    ])
    d3, rc3 = run(p3)
    ck("②-2 有要人处置的 ⇒ rc=3（与可自动分开，否则人会被 60 条噪音淹掉）", rc3 == 3, rc3)
    p4 = write_rows([])
    d4, rc4 = run(p4)
    ck("②-3 空清单 ⇒ rc=0 且 real_n=0（空与全绿不许同形，但这里确实是空）",
       rc4 == 0 and d4.get("real_n") == 0, (rc4, d4.get("real_n")))

    print("\n[③ 变异：删掉 pathspec 分支 ⇒ 落 other]")
    src = open(AUD, encoding="utf-8").read()
    anc = '    if "did not match any file" in d or "pathspec" in d:\n        return "pathspec"'
    ck("③-0 变异锚点存在", anc in src, "锚点未命中")
    if anc in src:
        mp = os.path.join(BASE, "tools", "_mut_pc736.py")
        try:
            open(mp, "w", encoding="utf-8").write(src.replace(anc, '    if False:\n        return "pathspec"', 1))
            d5, _rc5 = run(p1, tool=mp)
            ck("③-1 pathspec 落进 other ⇒ ①-1 必红（证明分诊表由那几行产生，不是碰巧）",
               d5.get("by_cause") != d1.get("by_cause") and "other" in (d5.get("by_cause") or {}),
               d5.get("by_cause"))
        finally:
            if os.path.exists(mp):
                os.unlink(mp)

    print("\n[④ 两处写者：同一条物理条件同一个码（add 与 commit 都重试且都落 E_INDEX_LOCKED）]")
    ws = open(os.path.join(BASE, "tools", "write_commit.py"), encoding="utf-8").read()
    ck("④-1 add 段的锁判定存在", '"E_INDEX_LOCKED" if "index.lock" in _tail else "E_ADD_FAILED"' in ws, "")
    ck("④-2 commit 段也判锁且落同一个码（4 条 E_COMMIT_FAILED×index_lock 就是这么来的）",
       '"E_INDEX_LOCKED" if "index.lock" in tail else "E_COMMIT_FAILED"' in ws, "")
    ck("④-3 两段都有有限重试（range(1, 9)）", ws.count("for _tries in range(1, 9):") == 2,
       ws.count("for _tries in range(1, 9):"))

    print("\n判据：✅%d ❌%d" % (P, F))
    print(json.dumps({"measured_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
                      "subject": "tools/pending-commits-audit.py + tools/write_commit.py",
                      "measured_domain": P + F, "target_domain": P + F,
                      "pass": P, "fail": F, "rc": 0 if F == 0 else 1}, ensure_ascii=False))
    return 0 if F == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
