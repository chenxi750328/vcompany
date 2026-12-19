#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据件：`withdraw_history` 不得每轮重复追加（SR-OPS-BOARD-001-02 · 与 filtered_at 同族）

★ 由来（我自己打脸的一段）：
  我先按「纯追加 ⇒ 合法」把 11 张 withdraw_history 判为可放宽，并回陈方思建议
  「列表字段放宽成旧列表是新列表的前缀」。**这个建议是错的** ——
  实测把同一份快照连跑两轮，那 11 张每轮各再追加一条，内容是**完全相同**的四元组：
      RUL-GATE-SIGNOFF-GAP-20261129-041030：withdraw_history 总长 884，唯一项 1，重复 883
  ⇒ 「每轮跑批追加一条相同项」不是事件留痕，是列表无限膨胀。
     若按我原来的建议放宽，就把这个膨胀**合法化**了 —— 正是 CTO 拒绝给 filtered_at
     白名单时说的那个理由（白名单会合法化「每轮刷 now」）。我原样改口。

判据（三条，缺一不成立）：
  ① 旧列表必须是新列表的前缀（只许追加，不许改写既有项 / 不许删项）
  ② 追加项不得与列表中已有项重复（按 by+at+status+from_status 四元组判）
  ③ 追加项的 at 必须是**历史时刻**：不得等于「本轮跑批的 now」（容差 300s）
     —— 这一条把 filtered_at 型缺陷也一并盖住：它的值就是 now

用法：
  python3 tools/_test-withdraw-history-no-repeat-sr-ops-board-001-02.py
  python3 tools/_test-withdraw-history-no-repeat-sr-ops-board-001-02.py --selftest
退出码：0 绿 / 1 红 / 12 不可判
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "auto-president-todo.py")
PROD = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")
GATE = os.path.join(ROOT, "tools", "commit-clean-gate.py")
FIELD = "withdraw_history"
KEY = ("by", "at", "status", "from_status")
TOL = 300


def cards(path):
    d = json.load(open(path, encoding="utf-8"))
    o = {}
    for b in ("president_items", "archived_items", "malformed_items"):
        for it in (d.get(b) or []):
            if isinstance(it, dict) and it.get("id"):
                o[str(it["id"])] = it
    return o


def sig(e):
    return tuple(str(e.get(k)) for k in KEY) if isinstance(e, dict) else ("<%r>" % e,)


def judge(before, after, run_started):
    """before/after 是 cards() 的返回。run_started 是本轮跑批开始时刻（datetime）。"""
    out = {"not_prefix": [], "dup": [], "now_stamped": []}
    cut = run_started - timedelta(seconds=TOL)
    for k in set(before) & set(after):
        a = before[k].get(FIELD) or []
        b = after[k].get(FIELD) or []
        if a == b:
            continue
        if not (isinstance(a, list) and isinstance(b, list) and b[:len(a)] == a):
            out["not_prefix"].append(k)
            continue
        added = b[len(a):]
        known = set(sig(e) for e in a)
        for e in added:
            if sig(e) in known:
                out["dup"].append((k, sig(e)))
            else:
                known.add(sig(e))
            at = (e or {}).get("at") if isinstance(e, dict) else None
            if at:
                try:
                    ts = datetime.fromisoformat(str(at))
                    if ts.tzinfo is not None:
                        ts = ts.replace(tzinfo=None) - timedelta(hours=0)
                    if ts >= cut.replace(tzinfo=None):
                        out["now_stamped"].append((k, at))
                except Exception:
                    pass
    return out


def run_tool(target, sb):
    env = dict(os.environ)
    env["AUTO_PENDING"] = target
    env["AUTO_BACKUP_DIR"] = os.path.join(sb, "bak")
    env["AUTO_PENDING_LOCK"] = os.path.join(sb, ".lock")
    return subprocess.run([sys.executable, TOOL], capture_output=True, text=True,
                          env=env, cwd=ROOT, timeout=900)


def experiment(verbose=True):
    sb = tempfile.mkdtemp(dir="/tmp", prefix="wh-nr-")
    p = os.path.join(sb, "pending-rulings.json")
    shutil.copy2(PROD, p)
    snap0 = os.path.join(sb, "round0.json")
    shutil.copy2(p, snap0)
    t1 = datetime.now()
    r1 = run_tool(p, sb)
    snap1 = os.path.join(sb, "round1.json")
    shutil.copy2(p, snap1)
    t2 = datetime.now()
    r2 = run_tool(p, sb)
    f1 = judge(cards(snap0), cards(snap1), t1)
    f2 = judge(cards(snap1), cards(p), t2)
    if verbose:
        print("  沙箱：%s" % sb)
        print("  轮1 rc=%d ｜ 轮2 rc=%d" % (r1.returncode, r2.returncode))
        for tag, f in (("轮1（生产→轮1）", f1), ("轮2（轮1→轮2）", f2)):
            print("  %s：非前缀%d ／ 重复追加%d ／ now 时间戳%d"
                  % (tag, len(f["not_prefix"]), len(f["dup"]), len(f["now_stamped"])))
    return f1, f2, sb


# ---------------- selftest ----------------
def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + d) if d else ""))

    d = tempfile.mkdtemp(dir="/tmp", prefix="wh-nr-st-")
    now = datetime(2026, 12, 4, 18, 0, 0)
    good = {"at": "2026-11-29T04:10:30+08:00", "by": "x", "status": "superseded",
            "from_status": "pending_president"}

    # 阶1 合法：追加一条历史事件
    b = {"A": {FIELD: []}}
    a = {"A": {FIELD: [good]}}
    f = judge(b, a, now)
    rep("阶1 合法追加一条历史事件 ⇒ 全绿", not (f["not_prefix"] or f["dup"] or f["now_stamped"]))

    # 阶2 重复追加（每轮加同一条）⇒ ②红
    b = {"A": {FIELD: [good] * 10}}
    a = {"A": {FIELD: [good] * 11}}
    f = judge(b, a, now)
    rep("阶2 重复追加同一条（每轮+1）⇒ 判据②必须红", len(f["dup"]) == 1, "dup=%d" % len(f["dup"]))

    # 阶3 追加项时间戳是 now ⇒ ③红
    fresh = dict(good, at="2026-12-04T17:59:30+08:00")
    f = judge({"A": {FIELD: []}}, {"A": {FIELD: [fresh]}}, now)
    rep("阶3 追加项 at = 本轮 now ⇒ 判据③必须红", len(f["now_stamped"]) == 1)

    # 阶4 改写既有项 ⇒ ①红
    b = {"A": {FIELD: [good]}}
    a = {"A": {FIELD: [dict(good, by="hacker")]}}
    f = judge(b, a, now)
    rep("阶4 改写既有项 ⇒ 判据①必须红", len(f["not_prefix"]) == 1)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    if "--selftest" in sys.argv:
        return _st()
    print("=== withdraw_history 不得每轮重复追加 ===")
    for pth in (TOOL, PROD):
        if not os.path.exists(pth):
            print("  ⏭️  缺 %s ⇒ 不可判" % pth)
            return 12
    if os.path.exists(GATE):
        r = subprocess.run([sys.executable, GATE, "--path", TOOL], capture_output=True, text=True)
        if r.returncode != 0:
            print("  ⏭️  被测工具未提交（gate rc=%d）⇒ 记「未提交」，不记「已修复」" % r.returncode)
            return 12
        print("  ✅ 元判据：被测工具已提交")
    f1, f2, sb = experiment()
    npre = len(f1["not_prefix"]) + len(f2["not_prefix"])
    ndup = len(f1["dup"]) + len(f2["dup"])
    nnow = len(f1["now_stamped"]) + len(f2["now_stamped"])
    print()
    print("  ❌ ① 列表只许追加" if npre else "  ✅ ① 列表只许追加", "违规 %d" % npre)
    print("  ❌ ② 追加项不得与已有项重复" if ndup else "  ✅ ② 追加项不得与已有项重复", "重复 %d" % ndup)
    if f2["dup"]:
        k, s = f2["dup"][0]
        print("       例：%s 又追加了 %s" % (k[:40], list(s)[:2]))
    print("  ❌ ③ 追加项 at 不得是本轮 now" if nnow else "  ✅ ③ 追加项 at 不得是本轮 now", "违规 %d" % nnow)
    bad = npre + ndup + nnow
    print("\n合计 3 条，失败 %d 条" % (0 if bad == 0 else 1))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
