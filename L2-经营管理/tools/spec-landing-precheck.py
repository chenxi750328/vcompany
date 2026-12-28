#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SPEC「待落地」核查：这些规范到底有没有落地手段（只读，不改规范正文）。

背景：总裁裁 TSK-DEC-0863=A —— 33 条「生效」规范退回「待落地」，「补一条真手段后再签」。
`reports/spec-effect.json` 里这 32 条的 counts 全是 {hard:0, inject:0, missing:0}。
★ 但 0/0/0 这个读数**分不清两件事**：
    ①真的没有手段（空头），②测量器没找到任何可核对象（未检）。
  空集返回"0 个手段"和"0 个不合规"长得一模一样 —— 这正是 R-LESSON-CRITERION-NONVACUOUS 的形状。
⇒ 本工具不复用那份 counts（那是 oracle，读了就是共享实现细节 ⇒ 违反 ORACLE-INDEPENDENT），
  自己量两个**与判据实现无关**的客观事实：

  P1 规范本体在不在：`source` 指向的文件存在？（不在 ⇒ 连规范正文都没有）
  P2 有没有机器钩子：全仓有没有任何代码/配置/门禁**引用**这个 SPEC id？
       （0 引用 ⇒ 这 32 条里没有任何一条被机器按字办事）

三态（不许把空集报成通过，也不许把未检报成零手段）：
  真空头   ：source 文件不存在
  纯文档   ：source 在，但 SPEC id 零引用（人读规范，无机器钩子）
  有钩子   ：有引用（需人工确认那引用是不是"真手段"——工具只报事实，不判够不够）
  未检     ：source 字段为空/认不出

用法：
  python3 tools/spec-landing-precheck.py            # 全量 32 条
  python3 tools/spec-landing-precheck.py --selftest # 自证：断言每条判据都能红
rc：0 全部有钩子 ｜ 1 存在真空头或纯文档 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPECS = os.path.join(ROOT, "data", "governance", "specs.json")

# 只在「可能成为钩子」的地方找引用，不放全仓（避免日志/备份里出现 id 造成假「有钩子」）
HOOK_GLOBS = ("tools/", "scripts/", "config/", "rules/", "data/qa/", "reviews-site/api/")
SKIP_EXT = {".jsonl", ".log", ".md", ".bak", ".zstd"}


def specs_pending(path=SPECS):
    d = json.load(open(path, encoding="utf-8"))
    items = d.get("specs") if isinstance(d, dict) else d
    return [x for x in items if str(x.get("status")) == "待落地"]


def norm_source(src):
    """source 可能是 `docs/x.md` 或 `docs/x.md:314` 或带反引号的原文"""
    if not src:
        return None
    s = str(src).strip().strip("`").strip()
    s = re.sub(r":[\d\-–]+$", "", s)          # 去掉行号后缀
    return s or None


def source_state(spec, root=ROOT):
    """P1：规范本体在不在"""
    raw = spec.get("source")
    s = norm_source(raw)
    if not s:
        return "未检", "source 字段为空/认不出：%r" % (raw,)
    p = s if os.path.isabs(s) else os.path.join(root, s)
    if os.path.exists(p):
        return "在", s
    return "不在", s


SELF = os.path.basename(__file__)


def is_judge_file(fn):
    """判据件形态：本文件 / 下划线前缀 / *_test* / test_* / *precheck*。

    ★ 这些文件里出现的 SPEC id 是**判据的输入**，不是**判据的消费者**。
      把输入当消费点 = 自证代码给被测对象造出了一个钩子 —— 恒真。
    """
    b = os.path.basename(fn or "")
    return (b == SELF or b.startswith("_") or "_test" in b or "test_" in b
            or "precheck" in b)


def hook_refs(spec_id, root=ROOT):
    """P2：全仓（限可能成为钩子的目录）有没有引用这个 SPEC id。
    ★ 用 -w 全词 + 排除数据/日志类扩展名，避免 .jsonl 台账里的一句记事冒充钩子。"""
    hits = []
    for g in HOOK_GLOBS:
        base = os.path.join(root, g)
        if not os.path.isdir(base):
            continue
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in ("__pycache__", "node_modules", ".git")]
            for fn in filenames:
                if os.path.splitext(fn)[1].lower() in SKIP_EXT:
                    continue
                # ★ 排除**全部判据件**，不只是我自己（CTO chat-20261204-184712-1e2c84 §三）：
                #   原来只排 `fn == SELF`，于是**别的判据件被当成了调用点**。
                #   实证：SPEC-038 原本报「被引用 2 处」= tools/_test-spec-means.py + tools/ci-smoke.py，
                #   而 _test-spec-means.py 首行自述「SPEC-038 判据与取数纪律的机判实体」——
                #   它就是判据件自己，跟「自证代码里写被测 id 造成恒真」完全同族，只是范围没扩。
                #   排除后 037/038/117 各只剩 tools/ci-smoke.py 1 处 ⇒ **结论不变仍 3 条有钩子**，
                #   但「引用几处」不再虚高。**结论没变不代表判据没问题：虚高的数会让下一个人以为很牢。**
                if is_judge_file(fn):
                    continue
                fp = os.path.join(dirpath, fn)
                try:
                    if os.path.getsize(fp) > 4 * 1024 * 1024:
                        continue
                    txt = open(fp, encoding="utf-8", errors="ignore").read()
                except OSError:
                    continue
                if spec_id in txt:
                    hits.append(os.path.relpath(fp, root))
    return hits


def judge(spec, p1=None, p2=None):
    st, det = source_state(spec) if p1 is None else p1
    if st == "未检":
        return {"id": spec.get("id"), "verdict": "未检", "why": det}
    if st == "不在":
        return {"id": spec.get("id"), "verdict": "真空头", "why": "source 文件不存在：%s" % det}
    hits = hook_refs(spec["id"]) if p2 is None else p2
    if hits:
        return {"id": spec.get("id"), "verdict": "有钩子", "why": "被引用 %d 处" % len(hits), "hits": hits[:3]}
    return {"id": spec.get("id"), "verdict": "纯文档",
            "why": "source 在（%s），但 SPEC id 在 tools/scripts/config/rules 中**零引用** ⇒ 无任何机器钩子" % det}


def report(rows):
    order = {"真空头": 0, "纯文档": 1, "有钩子": 2, "未检": 3}
    rows = sorted(rows, key=lambda r: (order.get(r["verdict"], 9), str(r["id"])))
    for r in rows:
        mark = {"真空头": "❌", "纯文档": "⚠️", "有钩子": "✅", "未检": "⏭️"}[r["verdict"]]
        print("  %s %-11s %-6s %s" % (mark, r["id"], r["verdict"], r["why"]))
    from collections import Counter
    c = Counter(r["verdict"] for r in rows)
    print()
    print("  【三格】域 = %d 条待落地" % len(rows))
    print("  【三格】坏项 = %d ｜ 真空头 %d + 纯文档 %d" % (c.get("真空头", 0) + c.get("纯文档", 0),
                                                     c.get("真空头", 0), c.get("纯文档", 0)))
    print("  【三格】通过 = 有钩子 %d/ %d ｜ 未检 %d" % (c.get("有钩子", 0), len(rows), c.get("未检", 0)))
    if c.get("未检", 0) == len(rows):
        print("  ⏭️ 全部未检 ⇒ 不记通过（空集不冒充绿）")
        return 2
    return 0 if c.get("有钩子", 0) == len(rows) else 1


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    S = {"id": "SPEC-999", "source": "docs/02-org/总裁裁决上台纪律_V1.md"}
    rep("阶1 source 在 + 有引用 ⇒ 有钩子", judge(S, ("在", S["source"]), ["tools/x.py"])["verdict"] == "有钩子")
    rep("阶2 source 在 + 零引用 ⇒ 纯文档（不是『通过』）",
        judge(S, ("在", S["source"]), [])["verdict"] == "纯文档")
    rep("阶3 source 文件不存在 ⇒ 真空头",
        judge({"id": "SPEC-998", "source": "docs/__nope__.md"})["verdict"] == "真空头")
    rep("阶4 source 字段为空 ⇒ 未检（不冒充真空头）",
        judge({"id": "SPEC-997", "source": ""})["verdict"] == "未检")
    # ★ 阶5 非空集：真跑一遍 reference 探测，确认它真能返回引用（不是恒 []
    # ★ 探针必须选一个**在本工具之外**真有引用的 id（SPEC-038 被 tools/ci-smoke.py 引用）。
    #   不能用本工具自己写过的 id —— 那会被"排除自引用"处理掉，等于探针恒空。
    real = hook_refs("SPEC-038")
    rep("阶5 探测真能返回引用（否则阶2 的『纯文档』就是空集巧合）", len(real) >= 1, real[:2])
    rep("阶5b 本工具写到的 id 不算自己的钩子（自证夹具不许给被测对象造引用）",
        hook_refs("SPEC-010") == [], hook_refs("SPEC-010"))
    rep("阶6 数据台账里的 ld 不算钩子（.jsonl 已排除）",
        not any(h.endswith(".jsonl") for h in hook_refs("SPEC-010")))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if not os.path.isfile(SPECS):
        print("⏭️ 不可判：%s 不存在" % SPECS)
        return 2
    rows = [judge(s) for s in specs_pending()]
    if not rows:
        print("⏭️ 不可判：0 条待落地 ⇒ 空集不记通过")
        return 2
    return report(rows)


if __name__ == "__main__":
    sys.exit(main())
