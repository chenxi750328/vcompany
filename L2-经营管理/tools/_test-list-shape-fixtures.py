#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""列表字段形态最小夹具（四条）—— 对**任意**判定实现跑同一套。

CTO chat-20261204-174616-1c56bd §2 的要求，我把它做成可跑件：
  判据自证必须含列表形态最小夹具四条，缺一条就等于该形态没有被测过：
    ① [] → [x]       绿   （合法首次回填）
    ② [x] → [x,y]    绿   （合法追加一条全新项）
    ③ [x] → [x,x]    红   （四元组重复追加）
    ④ [x,y] → [x]    红   （删项/截断）

为什么必须单独立这一件（CTO 原话 + 今日实证）：
  三个"看起来合理"的夹具（[]→[x] / 归档迁移 / 不同 at 追加）在两版实现上全绿，
  只有形态③④ 才把"前缀规则会不会合法化重复"与"严格相等会不会误杀合法回填"分开。
  ⇒ 用真实数据形状测出来的红，不是判据的能力，是运气的产物。

用法（对任意实现跑）：
  python3 tools/_test-list-shape-fixtures.py <impl.py> [<impl2.py> ...]
  python3 tools/_test-list-shape-fixtures.py            # 默认：作者正本 + 测试席独立实现
rc：0 四形态全对 ｜ 1 有形态不对 ｜ 2 不可判（实现跑不起来）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_IMPLS = [
    ("作者正本", os.path.join(ROOT, "data/chenfangsi/outbox/pr-whitelist-check.py")),
    ("测试席独立实现", os.path.join(ROOT, "tools/_test-pr-predicate-cfs-sr-ops-board-001-02.py")),
]
BUCKETS = ("president_items", "archived_items", "incomplete_items", "malformed_items")
E1 = {"by": "chenxiaojiu", "at": "2026-12-01T00:00:00+08:00",
      "from_status": "pending_president", "status": "superseded"}
E2 = dict(E1, at="2026-12-02T00:00:00+08:00", status="readmitted")


def card(hist):
    return {"id": "X1", "status": "archived", "status_text": "已归档",
            "archived_at": "2026-12-01T00:00:00+08:00", "archived_reason": "board_filtered",
            "withdraw_history": list(hist)}


def write(d, path, bucket="archived_items"):
    for b in BUCKETS:
        d[b] = []
    d[bucket] = [card(d.pop("_hist"))]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


def make_pair(tmp, before_hist, after_hist, bucket="archived_items"):
    base = {b: [] for b in BUCKETS}
    p0 = os.path.join(tmp, "b.json")
    p1 = os.path.join(tmp, "a.json")
    write(dict(base, _hist=before_hist), p0, bucket)
    write(dict(base, _hist=after_hist), p1, bucket)
    return p0, p1


SHAPES = [
    ("① [] → [x]      合法首次回填", [], [E1], 0),
    ("② [x] → [x,y]   合法追加全新项", [E1], [E1, E2], 0),
    ("③ [x] → [x,x]   四元组重复追加", [E1], [E1, dict(E1)], 1),
    ("④ [x,y] → [x]   删项/截断", [E1, E2], [E1], 1),
]


def run_impl(impl, tmp):
    rows = []
    for name, b, a, want_nonzero in SHAPES:
        p0, p1 = make_pair(tmp, b, a)
        r = subprocess.run([sys.executable, impl, p0, p1], capture_output=True, text=True, timeout=180)
        rc = r.returncode
        got_nonzero = rc != 0
        rows.append({"shape": name, "rc": rc, "want": "红" if want_nonzero else "绿",
                     "ok": got_nonzero == bool(want_nonzero),
                     "why": ((r.stdout or "") + (r.stderr or "")).strip()[:160]})
    return rows


def main(argv):
    impls = [(n, p) for n, p in DEFAULT_IMPLS if os.path.exists(p)]
    if len(argv) > 1:
        impls = [(os.path.basename(p), p) for p in argv[1:]]
    if not impls:
        print("⏭️ 不可判：没有可跑的实现在场")
        return 2

    allok = True
    for label, impl in impls:
        print("=== %s ===" % label)
        print("    %s" % os.path.relpath(impl, ROOT))
        tmp = tempfile.mkdtemp(prefix="lshape-")
        try:
            rows = run_impl(impl, tmp)
        except Exception as e:
            print("  ⏭️ 不可判：跑不起来（%s）" % e)
            return 2
        bad = 0
        for r in rows:
            mark = "✅" if r["ok"] else "❌"
            if not r["ok"]:
                bad += 1
                allok = False
            print("  %s %-30s 期望%s 实得 rc=%d" % (mark, r["shape"], r["want"], r["rc"]))
            if not r["ok"]:
                print("       %s" % r["why"])
        print("  %s" % ("四形态全对" if bad == 0 else "有 %d 个形态不对" % bad))
        print()
    return 0 if allok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
