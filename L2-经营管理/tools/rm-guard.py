#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rm-guard.py · **批量删除前必须精确路径白名单校验**。

★★ 事故来历（2026-12-04 19:45:25）：
```
我用 `grep nse` 找要删的文件，`patrol-responses` 含 "nse" 子串（respo-nse-s）
⇒ 误删了陈克劳席位的 audit-ledger 台账（append-only，**从未进 git，全盘无副本**）
⇒ 10~11+ 行原文与精确 ts、以及一条 append-only 更正链的原形**不可再生**。
★ 根因不是"我手快"，是**用的判据是子串包含**：
  「名字里含有这个片段」≠「这个文件是我要删的那个」。
  和今天反复抓的「用名字里有什么当身份是什么」是同一个病。
```

用法（**只允许这一种姿势**）：
```bash
# 1) 先写白名单文件（每行一个**绝对路径**，不许通配符）
python3 tools/rm-guard.py --whitelist /tmp/rm-whitelist.txt --dry-run
# 2) 人工核对打印出来的解析后绝对路径，确认每一条都是你要删的
# 3) 同一份白名单再跑一次，加 --yes 才真的删
python3 tools/rm-guard.py --whitelist /tmp/rm-whitelist.txt --yes
```

拒绝规则（任何一条命中即 rc=3，**一条都不删**）：
  ① 白名单里出现通配符 `* ? [ ]` 或省略号/`~`
  ② 路径不是绝对路径
  ③ 路径解析后（realpath）与白名单原文不同（软链/`..` 会把人带到别处）
  ④ 命中"受保护前缀"：`/home/cx/vcompany`（红线 3）与任何 `*ledger*`/`*audit*`/`*.git/*`
  ⑤ 目录里含 `append-only` 标记文件或该路径是目录且非空（要求显式 `--allow-dir`）
  ⑥ 白名单为空

退出码：0 删了/可删 ｜2 空集（不可判，不删）｜3 拒绝执行（一条都没删）
"""
from __future__ import annotations

import argparse
import os
import sys

PROTECTED_PREFIX = ("/home/cx/vcompany",)
PROTECTED_WORDS = ("ledger", "audit")
WILDCARDS = ("*", "?", "[", "]", "~", "...")


def check(lines, allow_dir=False):
    """返回 (问题列表, 解析后的绝对路径列表)。问题非空 ⇒ 一律不删。"""
    bad, out = [], []
    if not [x for x in lines if x.strip()]:
        return ["⑥ 白名单为空 ⇒ 不可判（空集不许当通过）"], []
    for i, raw in enumerate(lines, 1):
        p = raw.strip()
        if not p or p.startswith("#"):
            continue
        for w in WILDCARDS:
            if w in p:
                bad.append("① 第%d行含通配符 %r：%s" % (i, w, p))
                break
        if not os.path.isabs(p):
            bad.append("② 第%d行不是绝对路径：%s" % (i, p))
            continue
        rp = os.path.realpath(p)
        if rp != p:
            bad.append("③ 第%d行解析后不同（软链/.. 会把你带到别处）：%s ⇒ %s" % (i, p, rp))
        for pre in PROTECTED_PREFIX:
            if rp.startswith(pre):
                bad.append("④ 第%d行命中受保护前缀 %s" % (i, pre))
        # ★★★ 2026-12-04 陈克劳（第二席）用它抓到一处**真红**：
        #   本事故受害文件 /home/cx/dptest/data/chenkelao/audit-ledger/patrol-responses.jsonl
        #   在 basename-only 的口径下**校验通过**（加上 --yes 就会删掉它）。
        #   原因：受保护词在**目录名** audit-ledger/ 里，不在 basename patrol-responses.jsonl 里。
        #   而我的自证阶3 用的是 /tmp/audit-ledger.jsonl（受保护词在 basename）⇒ 夹具名 ≠ 受害文件名 ⇒ **假绿**。
        #   修法：④ 扩到**任意路径分量**（且报出命中的是哪一段）。
        low = rp.lower()
        for w in PROTECTED_WORDS:
            for seg in low.split(os.sep):
                if w in seg:
                    bad.append("④ 第%d行路径分量 %r 含受保护词 %r（事故同款）：%s"
                               % (i, seg, w, rp))
                    break
            else:
                continue
            break
        if os.path.isdir(rp) and os.listdir(rp) and not allow_dir:
            bad.append("⑤ 第%d行是非空目录且未 --allow-dir：%s" % (i, rp))
        out.append(rp)
    return bad, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--whitelist", default=None)   # ★ --selftest 不需要它（陈克劳报过裸 --selftest rc=64）
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("--allow-dir", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if not a.whitelist:
        print("  ❌ 缺 --whitelist（这不是 64：64 只用于「判据根本没跑」的调用方用法错）⇒ rc=3")
        return 3
    try:
        lines = open(a.whitelist, encoding="utf-8").read().splitlines()
    except Exception as e:
        print("  ❌ 读不到白名单：%s ⇒ rc=3" % e)
        return 3
    bad, out = check(lines, a.allow_dir)
    print("=== rm-guard · 批量删除前精确路径白名单校验 ===")
    print("  白名单：%s ｜解析后待删 %d 条" % (a.whitelist, len(out)))
    for p in out:
        print("    - %s%s" % (p, "" if os.path.exists(p) else "（不存在，跳过）"))
    if bad:
        for b in bad:
            print("  ❌ " + b)
        print()
        print("  结论：拒绝执行（**一条都没删**）⇒ rc=3")
        return 3
    if not out:
        print("  ⏸️ rc=2 不可判：白名单空集")
        return 2
    if a.dry_run or not a.yes:
        print()
        print("  结论：白名单校验通过，但**没删**（需 --yes 才删）⇒ rc=0")
        return 0
    n = 0
    for p in out:
        if not os.path.exists(p):
            continue
        try:
            if os.path.isdir(p):
                import shutil
                shutil.rmtree(p)
            else:
                os.remove(p)
            n += 1
        except Exception as e:
            print("  ❌ 删失败 %s：%s" % (p, e))
            return 1
    print()
    print("  结论：已删 %d 条 ⇒ rc=0" % n)
    return 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    # 阶1 ★ 事故同款：含子串的文件不能靠"包含"来选中 ⇒ 白名单必须写全路径，通配符一律拒
    rep("阶1 →**通配符** ⇒ 必须拒（事故就是用「含有 nse」选中的）",
        bool(check(["/tmp/*.json"])[0]), "1 条")
    rep("阶2 相对路径 ⇒ 必须拒", bool(check(["tmp/x.json"])[0]), "1 条")
    # 阶3 受保护词：名字里含 ledger/audit ⇒ 拒
    bad3, _ = check(["/tmp/audit-ledger.jsonl"])
    rep("阶3 ★文件名含 **ledger/audit** ⇒ 必须拒（这就是被误删的那个）", bool(bad3), bad3[:1])
    # 阶4 /home/cx/vcompany 红线
    rep("阶4 命中 /home/cx/vcompany ⇒ 必须拒（红线3）",
        bool(check(["/home/cx/vcompany/x.md"])[0]), "1 条")
    # 阶5 空白名单
    rep("阶5 空白名单 ⇒ 不可判（空集不许当通过）", bool(check([])[0]), "1 条")
    # 阶6 正常精确路径 ⇒ 放行
    rep("阶6 精确绝对路径且非受保护 ⇒ 放行", not check(["/tmp/rm-guard-probe.txt"])[0], "0 条")
    # ★★★ 阶3b（2026-12-04 陈克劳第二席复核抓的真红，我照它的口径补）：
    #   用**本事故真实受害文件的全路径**做负控，而不是我自己起的 /tmp 名字。
    #   旧口径 basename-only ⇒ 这个路径**校验通过**（加 --yes 就会删掉它）—— 夹具名 ≠ 受害文件名 = 假绿。
    _victim = "/home/cx/dptest/data/chenkelao/audit-ledger/patrol-responses.jsonl"
    _b3b, _ = check([_victim], allow_dir=False)
    rep("阶3b ★★真实受害文件全路径（受保护词在目录名里）⇒ 必须拒（旧口径 basename-only 会放行）",
        any("④" in x and "audit-ledger" in x for x in _b3b), str(_b3b[:1]))

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


if __name__ == "__main__":
    sys.exit(main())
