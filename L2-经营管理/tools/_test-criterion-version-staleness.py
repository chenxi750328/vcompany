#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""判据版本号不许过期：期望值表里记的 criterion_commit12 必须等于判据件当前 blob 前 12 位。

口径（CTO 2026-12-04 19:2x，答测试席 §五）：
  · 期望值表的版本号**两个都记**：
      criterion_commit12 —— 机读，git blob 前 12 位，自动可得、天天会变（重构也变）
      criterion_semver   —— 人读，只在**判据语义变了**时才改（改期望/改域/改断言）
  · 机检只管一件事：**criterion_commit12 与判据件当前 blob 不一致 ⇒ 红**。
    含义不是"你忘了改版本号"，而是"**判据件变了，而它对应的期望值没被重新确认过**"。
  · semver 不机检（人维护的东西机器判不了），但改动时必须同时更新 commit12 —— 这个是自动的。

用法：python3 tools/_test-criterion-version-staleness.py [--json]
rc：0 全部新鲜 ｜ 1 有 stale ｜ 2 不可判（无补录件）
"""
from __future__ import annotations

import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTRA = os.path.join(ROOT, "data/qa/regression-cases-extra.json")


def blob12(path):
    try:
        r = subprocess.run(["git", "hash-object", path], cwd=ROOT,
                           capture_output=True, text=True)
        if r.returncode != 0:
            return None
        return (r.stdout or "").strip()[:12]
    except Exception:
        return None


def main():
    if not os.path.isfile(EXTRA):
        print("⏭️ 不可判：%s 不存在" % EXTRA)
        return 2
    d = json.load(open(EXTRA, encoding="utf-8"))
    cases = d.get("cases") or []
    if not cases:
        print("⏭️ 不可判：补录件 0 条 ⇒ 空集不记通过")
        return 2
    fresh, stale, nofield = [], [], []
    for c in cases:
        f = c.get("criterion_file")
        want = c.get("criterion_commit12")
        if not f or not want:
            nofield.append(c.get("case_id"))
            continue
        got = blob12(os.path.join(ROOT, f))
        (fresh if got == want else stale).append((c.get("case_id"), want, got))
    print("【三格】域 = %d 条 ｜ stale = %d ｜ 新鲜 = %d"
          % (len(cases), len(stale) + len(nofield), len(fresh)))
    for cid, want, got in stale:
        print("  ❌ %s 判据件已变 ｜ 表里 %s ｜ 现 %s ⇒ 期望值需重新确认" % (cid, want, got))
    if nofield:
        print("  ❌ 缺 criterion_file/commit12：%s" % nofield)
    rc = 1 if (stale or nofield) else 0
    print("结论：stale %d 条 ⇒ rc=%d" % (len(stale) + len(nofield), rc))
    return rc


if __name__ == "__main__":
    sys.exit(main())
