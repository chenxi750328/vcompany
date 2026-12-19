#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-ACCEPTANCE-TRUNCATED-001 · **acceptance 被未转义 `|` 切断的 SR，下游判据必须 rc=2**。

★★ 这件是来还债的：`data/qa/acceptance-truncated.json` 的 `_doc` 里写着
   「下游判据必须 rc=2 未检，不许判绿/判红」，而**全仓 0 处代码读它**（CTO 2026-12-04 复核）。
   ⇒ 一句声明挂了半天没有执行者 = **DECLARED-NOT-ENFORCED**，正是今天第 4 个同族。
   CTO chat-20261204-204519 第二节点明：「你若打算实现它，请明确写"我来实现"，别让这句话继续悬空。」
   ⇒ **我来实现，本件就是那个消费者。**

判据：
  ① 读 sidecar；sidecar 不存在 ⇒ rc=2（不可判：没有它就无法知道哪些 SR 的 acceptance 是残句）
  ② `count > 0` ⇒ **rc=2 未检**（不是绿、不是红——凡判这些 SR 的结论一律不许出）
  ③ `count == 0` ⇒ rc=0，但必须打「本件是唯一消费者」+ sidecar 的 sha 与 rebuilt_at
  ④ ★ sidecar 自身自证：`count` 必须等于 `len(rows)`，不等 ⇒ rc=2（sidecar 自己坏了）

★ 反面（为什么不做成 rc=1）：残句不是"坏"，是"不可判"。
  判红会让下游以为"修好了就绿"，而实际要做的是**补齐 acceptance 原文**。

退出码：0 绿（count==0 且自洽）｜2 不可判（有残句／sidecar 缺／sidecar 不自洽）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIDECAR = os.path.join(ROOT, "data", "qa", "acceptance-truncated.json")


def _sha12(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for c in iter(lambda: f.read(1 << 20), b""):
                h.update(c)
        return h.hexdigest()[:12]
    except Exception:
        return None


def judge(path=None):
    """返回 (rc, 说明列表, 统计)。"""
    path = path or SIDECAR
    notes = []
    if not os.path.exists(path):
        return 2, ["⏸️ sidecar 不存在 ⇒ 不可判（不知道哪些 SR 的 acceptance 是残句）"], {}
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return 2, ["⏸️ sidecar 读不了/解析失败：%s ⇒ 不可判" % e], {}
    cnt = d.get("count")
    rows = d.get("rows") or []
    st = {"count": cnt, "rows_len": len(rows), "rebuilt_at": d.get("rebuilt_at"),
          "sha": _sha12(path),
          "ids": [r.get("id") or r.get("sr_id") for r in rows if isinstance(r, dict)]}
    # ④ sidecar 自洽
    if not isinstance(cnt, int) or cnt != len(rows):
        return 2, ["⏸️ **sidecar 自身不自洽**：count=%r 但 rows 有 %d 条 ⇒ 不可判"
                   % (cnt, len(rows))], st
    if cnt > 0:
        notes.append("⏸️ **rc=2 未检**：%d 个 SR 的 acceptance 是被未转义 `|` 切断的残句" % cnt)
        for i in st["ids"][:10]:
            notes.append("     · %s" % i)
        notes.append("   ⇒ 凡对这些 SR 出「绿」或「红」的判据结论，一律作废（残句判不了对错）")
        notes.append("   ⇒ 正确动作：补齐 acceptance 原文，不是改判据")
        return 2, notes, st
    notes.append("✅ 残句清单为空（count=0）⇒ 没有 SR 的 acceptance 处于残句状态")
    return 0, notes, st


def report():
    print("=== SR-ACCEPTANCE-TRUNCATED-001 · 残句清单的下游消费者（**本件就是那个消费者**）===")
    rc, notes, st = judge()
    if st:
        print("  sidecar：%s ｜sha %s ｜rebuilt_at %s ｜count %s ｜rows %s"
              % (os.path.relpath(SIDECAR, ROOT), st.get("sha"), st.get("rebuilt_at"),
                 st.get("count"), st.get("rows_len")))
    for n in notes:
        print("  " + n)
    print()
    print("  结论：%s ⇒ rc=%d" % ("红 0 项（清单空且自洽）" if rc == 0
                                  else "不可判（未检）", rc))
    return rc


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    import tempfile
    t = tempfile.mkdtemp(prefix="sr-acc-")

    def W(name, obj):
        p = os.path.join(t, name)
        json.dump(obj, open(p, "w", encoding="utf-8"), ensure_ascii=False)
        return p

    # 阶1 count=0 且自洽 ⇒ rc=0
    rc, _n, _s = judge(W("a.json", {"count": 0, "rows": []}))
    rep("阶1 count=0 且 rows 空 ⇒ rc=0", rc == 0, "rc=0")
    # 阶2 ★ 有残句 ⇒ **rc=2 未检**（既不是绿也不是红）
    rc, n2, _s = judge(W("b.json", {"count": 2, "rows": [{"id": "SR-A"}, {"id": "SR-B"}]}))
    rep("阶2 ★有残句 ⇒ 必须 rc=2 未检（不许判绿，也不许判红——残句判不了对错）",
        rc == 2 and any("未检" in x for x in n2), "rc=2")
    # 阶3 sidecar 不存在 ⇒ rc=2
    rc, _n, _s = judge(os.path.join(t, "__no_such__.json"))
    rep("阶3 sidecar 不存在 ⇒ 必须 rc=2（不知道哪些是残句，不许当没有）", rc == 2, "rc=2")
    # 阶4 ★ sidecar 自己不自洽（count 与 rows 不等）⇒ rc=2
    rc, n4, _s = judge(W("c.json", {"count": 5, "rows": [{"id": "SR-A"}]}))
    rep("阶4 ★sidecar 自身不自洽（count=5 但 rows=1）⇒ 必须 rc=2（尺子自己坏了）",
        rc == 2 and any("不自洽" in x for x in n4), "rc=2")
    # 阶5 ★★ 生产现读：必须真的读了那个 sidecar（不是空跑）
    #   ——「已知存在的坏样本」的变体：这里要求"已知存在的好样本"必须被读到
    rc5, _n5, st5 = judge()
    rep("阶5 ★生产 sidecar 真的被读到（有 sha、有 count）⇒ 证明本件不是空转",
        bool(st5.get("sha")) and st5.get("count") is not None,
        "count=%s sha=%s" % (st5.get("count"), st5.get("sha")))
    # ★★★ 阶6/阶6b（CTO chat-20261204-215703 §三「两端鉴别力」）：
    #   每阶必须回答两问：
    #     Q1 把被测对象改成**最理想状态** ⇒ 这阶还红不红？（还红 = 它判的不是那件事）
    #     Q2 改成**最坏状态** ⇒ 这阶还绿不绿？（还绿 = 恒真式）
    #   本阶对"① 清单本身"做两端：
    #     Q1 理想 = 清单空且自洽（真没有残句）⇒ 必须 **rc=0**
    #     Q2 最坏 = 每条都是残句（全部有未闭合的引号/括号）⇒ 必须 **rc=2 未检**（不是绿）
    _ideal = {"count": 0, "rows": []}
    _worst = {"count": 2, "rows": [{"id": "SR-A"}, {"id": "SR-B"}]}
    _rci, _ni, _ = judge(W("ideal.json", _ideal))
    _rcw, _nw, _ = judge(W("worst.json", _worst))
    rep("阶6 ★★Q1 最理想态（清单真空）⇒ 必须 rc=0（不许因为「没东西可判」就红）",
        _rci == 0, "rc=%d" % _rci)
    rep("阶6b ★★Q2 最坏态（全是残句）⇒ 必须 rc=2 未检（不许因为它「有内容」就绿）",
        _rcw == 2, "rc=%d" % _rcw)

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
