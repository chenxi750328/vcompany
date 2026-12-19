#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
★ 留证：一次"无法复现的假红"（CTO chat-20261204-195605 §四 要求写进件里，不许只留在记忆里）
```
① 现象
   REG-SR-DSH-PLUGIN-001-01 被判"跑完弄脏工作区"：`task-registry.jsonl` M。
   当时看着像"这条用例有副作用"，差点去改用例。

② 复现尝试（全部为负）
   · 单独复跑该条          ⇒ dirty=0
   · 朴素版连跑三条取差集  ⇒ 全 0
   · 空闲对照 45s 不跑用例 ⇒ 0 次变化

③ 当前处置（本件已实装）
   两遍法：同一条跑两遍，**两遍都变且内容一致**才算"这条用例脏"；
           **只脏一遍** ⇒ 记「◐ 不可归因（疑似并发写）」，不判红也不吞掉。
   空闲对照：不跑用例只空等同样时长，若该路径**自己也在变** ⇒ 有别的写者 ⇒ 不扣给用例。
   不可归因 > 0 ⇒ **rc=2（不许判绿：我没能证明它干净）**，且必须逐条打印（用例/路径/哪一遍变的）。
★ 为什么必须写进件里：**下一个人遇到同类现象时，会以为是自己新发现的。**
  今天已经因为"结论没留证据"返工过两次（sidecar 虚高、acceptance 残句）。
```元判据：判据不许有副作用（CTO 2026-12-04 5445326b 立）。

背景（真实发生）：REG-SR-TRACE-EXPORT-001-03 的 cmd 本身往仓库里写
  `python3 tools/ft-trace-export.py --export --out reports/ft-trace-export.jsonl`
⇒ 跑一次回归，工作区立刻多一个 M 文件；之后所有「版本/干净度」读数都带一个脏件。
CTO 的原话：**判据不许有副作用。**

★ 本件为什么必须单独存在，而不能靠人看：
  「跑完看看 git status」这件事，**没人会在每条用例后都做**；
  而一旦不做，脏件会污染之后所有的干净度判断——今天已经被脏件坑过一次。

★ 域（必须写清，不许默认扩大）：
  **只覆盖 git 工作区里的 tracked 路径**。
  · 用例写到仓库外（如 ~/.dsh-02 的备份文件）**本件看不见** ⇒ 那类副作用必须在用例自己的
    `side_effects` 字段里声明，并在用例自证里证明它可接受。本件不冒充覆盖。
  · 未跟踪文件也会被抓（`??` 行），因为「多出一个新文件」同样是一次写入。

判据：
  ① 每条用例跑前/跑后，`git status --porcelain` 必须完全一致（含顺序归一）
  ② 若有差异，必须**指名到具体用例**（逐条跑 + 逐条快照，不做整体对比——
     整体对比只能告诉你"有人弄脏了"，不能告诉你是谁）
  ③ 允许显式豁免：用例 `side_effects` 里列出的路径，出现差异时**记豁免但仍打印**，
     不算红；豁免必须有到期日，过期即失效（沿用 R-LESSON-EXEMPT-IS-NOT-EMPTY）
  ④ 域非空：至少要有一条用例被检查，否则判空集不许绿（NONVACUOUS）

用法：python3 tools/_test-no-side-effect.py [--selftest] [--case <case_id> ...] [--max-seconds N]
rc：0 绿 ｜ 1 红 ｜ 2 不可判
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CASES = os.path.join(ROOT, "data", "qa", "regression-cases.json")
EXTRA = os.path.join(ROOT, "data", "qa", "regression-cases-extra.json")


def _fp(rel):
    """文件内容指纹：不存在返回 None。用于区分"状态行没变但内容变了"。"""
    import hashlib
    p = os.path.join(ROOT, rel)
    if not os.path.exists(p):
        return None
    h = hashlib.sha256()
    try:
        with open(p, "rb") as f:
            for b in iter(lambda: f.read(1 << 20), b""):
                h.update(b)
    except Exception:
        return "ERR"
    return h.hexdigest()[:16]


def snapshot(with_fp=True):
    """返回 {路径: 指纹}。★ 只比 `git status` 行不够：
       未跟踪文件第一次出现后，状态行一直是 `?? x`，**第二遍再写也看不出变化**——
       两遍法第一版就是这么把「真脏」误判成「只脏一遍」的（阶2 当场红）。"""
    r = subprocess.run(["git", "status", "--porcelain"], capture_output=True, text=True,
                       cwd=ROOT, timeout=180)
    out = {}
    for l in (r.stdout or "").splitlines():
        if not l.strip():
            continue
        rel = paths_of([l])[0]
        out[rel] = _fp(rel) if with_fp else l.strip()
    return out


def paths_of(lines):
    out = []
    for l in lines:
        p = l[3:].strip()
        if " -> " in p:
            p = p.split(" -> ")[-1]
        out.append(p)
    return out


def load_cases():
    """从注册表 + 补录件取「可跑的」用例（含 cmd 的）。"""
    cases = []
    for p in (CASES, EXTRA):
        if not os.path.exists(p):
            continue
        try:
            d = json.load(open(p, encoding="utf-8"))
        except Exception:
            continue
        pool = d.get("cases") or d.get("automated") or d.get("auto_cases") or []
        for c in pool:
            if isinstance(c, dict) and c.get("cmd") and c.get("case_id"):
                cases.append(c)
    # 补录件覆盖注册表里的同 id
    seen = {}
    for c in cases:
        seen[c["case_id"]] = c
    return list(seen.values())


def judge_run(case, timeout=900):
    """跑一条用例，返回 (dirty_lines, elapsed)。"""
    before = snapshot()
    t0 = time.time()
    try:
        subprocess.run(["bash", "-lc", case["cmd"]], cwd=ROOT, capture_output=True,
                       text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        pass
    el = time.time() - t0
    after = snapshot()
    dirty = []
    for k, v in after.items():
        if before.get(k) != v:
            dirty.append("%s %s" % ("??" if k not in before else "M ", k))
    for k in before:
        if k not in after:
            dirty.append("-- " + k)
    return sorted(dirty), el


def verdict(cases, max_seconds=None, do_run=True):
    bad, notes = [], []
    unattr = []          # [(case_id, [说明…])] —— 本次跑里"只脏一遍/空闲也变"的那些
    if not cases:
        bad.append("④ 域为空：没有任何带 cmd 的用例可检 ⇒ 空集不记通过（NONVACUOUS）")
        return bad, notes
    if not do_run:
        return bad, notes
    for c in cases:
        if max_seconds is not None and c.get("_est", 0) > max_seconds:
            notes.append("⏭️ 跳过（预计 %ss > %ss）：%s" % (c.get("_est"), max_seconds, c["case_id"]))
            continue
        # ★★★ 两遍法（2026-12-04 实测逼出来的）：
        #   第一版单遍判定，把 REG-SR-DSH-PLUGIN-001-01 判成"弄脏 data/task-registry.jsonl"。
        #   单独复跑该条 ⇒ dirty=0，**不可复现**。
        #   真因：task-registry.jsonl 是**多写者共享件**（小脑/调度器/别的会话都在写），
        #        我恰好在这条用例跑的那 1.8 秒里有人写了它 ⇒ 我**把并发写的锅扣给了用例**。
        #   ⇒ 归因必须可复现：同一条用例连跑两遍，**两遍都把同一路径弄脏才算它的**。
        #     并发写是随机的，两遍同向概率极低。
        #   ⇒ 只脏一遍的记为「◐ 不可归因（疑似并发写）」并**打印**，不判红也不吞掉。
        _unattr_this_run = []
        dirty1, el = judge_run(c)
        if dirty1:
            dirty2, el2 = judge_run(c)
            # ★ 必须按**路径**比，不能按整行字符串比：
            #   第一遍是 `?? x`（新出现），第二遍是 `M  x`（已存在又被改）
            #   ⇒ 整行比会说"两遍不一样" ⇒ 把真脏判成不可归因（阶2 当场红）。
            p2 = {paths_of([d])[0] for d in dirty2}
            both = [d for d in dirty1 if paths_of([d])[0] in p2]
            once = [d for d in dirty1 if paths_of([d])[0] not in p2]
            for d in once:
                _m = ("◐ 不可归因（疑似并发写，第二遍内容未变）：%s 期间 `%s` 变了"
                      % (c["case_id"], d.strip()))
                notes.append(_m)
                _unattr_this_run.append(_m)
            dirty, el = both, el + el2
            if dirty:
                # ★ 空闲对照：不跑用例，只空等同样长的时间，看这些路径会不会自己变。
                #   会变 ⇒ 有别的写者在动它 ⇒ 不能扣给用例。
                d0 = snapshot()
                time.sleep(max(0.5, min(2.0, el)))
                d1 = snapshot()
                idle = {k for k in set(d0) | set(d1) if d0.get(k) != d1.get(k)}
                still = []
                for d in dirty:
                    k = paths_of([d])[0]
                    if k in idle:
                        _m2 = ("◐ 不可归因（**空闲时它自己也在变** ⇒ 有别的写者）："
                               "%s 期间 `%s`" % (c["case_id"], d.strip()))
                        notes.append(_m2)
                        _unattr_this_run.append(_m2)
                    else:
                        still.append(d)
                dirty = still
        else:
            dirty = []
        ex = c.get("side_effects") or []
        exp = c.get("side_effects_expires") or ""
        exempt_ok = bool(ex) and bool(exp)
        for d in dirty:
            p = paths_of([d])[0]
            if exempt_ok and any(p.startswith(e) for e in ex):
                notes.append("◐ 豁免（到期 %s）：%s 写了 %s" % (exp, c["case_id"], p))
                continue
            bad.append("① %s 跑完弄脏工作区：`%s`" % (c["case_id"], d.strip()))
        notes.append("   %s  %.1fs  dirty=%d" % (c["case_id"], el, len(dirty)))
        # ★ CTO chat-20261204-195605 §三：**不可归因必须被看见，且不许计入通过**
        if _unattr_this_run:
            unattr.append((c["case_id"], list(_unattr_this_run)))
    # ★ 三格（CTO 要求）：域 N ｜已归因 dirty M ｜不可归因 K
    globals()["_UNATTR"] = unattr
    globals()["_ATTRIB_BAD"] = bad
    return bad, notes


def report(case_ids, max_seconds):
    print("=== 元判据 · 判据不许有副作用（域=git 工作区 tracked 路径）===")
    cases = load_cases()
    if case_ids:
        cases = [c for c in cases if c["case_id"] in set(case_ids)]
    print("  域：%d 条带 cmd 的用例 ｜仓库 %s" % (len(cases), os.path.basename(ROOT)))
    print("  ★ 不覆盖：写到仓库外的副作用（如 ~/.dsh-02 备份）——须在用例 side_effects 里声明")
    print()
    bad, notes = verdict(cases, max_seconds)
    _un = globals().get("_UNATTR") or []
    k_un = sum(len(v) for _c, v in _un)
    # ★★ 三格必须在**正常跑**也打（CTO chat-20261204-195605 §三）：
    #   以前不可归因只在 notes 里 append，正常跑只看得到 dirty=0 ⇒
    #   若某次"只脏一遍"，它会**消失在一行 dirty=0 里** —— 正是"只报结论不报域"。
    #   不可归因 = "我没能证明它干净"，必须被看见，且**不许计入通过**。
    print("  三格：域 %d 条 ｜已归因 dirty %d 条 ｜**不可归因 %d 处**%s"
          % (len(cases), len(bad), k_un,
             "" if not k_un else " ⇒ **不算通过**（K>0 时逐条见下）"))
    if k_un:
        for cid, msgs in _un:
            for m in msgs:
                print("     ◐ [%s] %s" % (cid, m))
    for n in notes:
        print("  " + n)
    for b in bad:
        print("  ❌ " + b)
    if not bad:
        print("  ✅ ① 每条用例跑完工作区与跑前逐行一致")
        print("  ✅ ② 逐条跑、逐条快照 ⇒ 一旦脏能指名到用例")
        print("  ✅ ④ 域非空（%d 条）" % len(cases))
    print()
    # ★ 不可归因 > 0 ⇒ **不许判绿**：我没能证明它干净。
    #   但它也不是"红"（红 = 证明确实脏）⇒ rc=2 不可判，语义与 SR-DSH-LOG 那件的 NOCALL 一致。
    if bad:
        print("  结论：红 %d 项 ⇒ rc=1" % len(bad))
        return 1
    if k_un:
        print("  结论：红 0 项，但**不可归因 %d 处 ⇒ rc=2（不许判绿：我没能证明它干净）**" % k_un)
        return 2
    print("  结论：红 0 项 ｜不可归因 0 ⇒ rc=0")
    return 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    # ★★★ 自证第一版把脏探针写到 /tmp —— 结果阶2..6 全"没红"：
    #   因为本判据的域是 **git 工作区**，写 /tmp 根本不在域内，看不见。
    #   ⇒ 这又是一次「夹具没触发」：探针不在被检域里，等于什么都没写。
    #   修：脏探针必须写进**仓库内的未跟踪路径**，跑完删掉。
    REL = "reports/.nse-selftest-probe-%d.txt" % os.getpid()
    ABS = os.path.join(ROOT, REL)
    clean_cmd = "true"
    dirty_cmd = "echo x >> %s" % ABS

    def clean():
        # ★ 每阶之间必须清掉探针：否则探针文件在第二阶**跑之前就在**，
        #   `git status` 前后一致 ⇒ 判据"看不见"它，阶3/5/6 全变成空触发（第二次踩同一坑）。
        try:
            os.remove(ABS)
        except OSError:
            pass

    rep("阶1 干净用例 ⇒ 不许误红",
        not verdict([{"case_id": "C-CLEAN", "cmd": clean_cmd}])[0], "0 项")
    clean()
    rep("阶2 ★脏用例（写进仓库的未跟踪文件）⇒ 必须红",
        any("C-DIRTY" in b for b in verdict([{"case_id": "C-DIRTY", "cmd": dirty_cmd}])[0]), "1 项")
    clean()
    rep("阶3 ★★多用例时能**指名**到脏的那一条（不做整体对比）",
        [b for b in verdict([{"case_id": "C-CLEAN", "cmd": clean_cmd},
                             {"case_id": "C-DIRTY", "cmd": dirty_cmd}])[0]
         if "C-DIRTY" in b] != [], "指名成功")
    rep("阶4 ★退化解：没有用例 ⇒ 必须判空集不许绿（NONVACUOUS）",
        any("④" in b for b in verdict([])[0]), "1 项")
    # 阶5 豁免：声明了路径 + 到期日 ⇒ 记豁免但不红
    clean()
    ex_bad, ex_notes = verdict([{"case_id": "C-EXEMPT", "cmd": dirty_cmd,
                                 # ★ 声明必须是**真实相对路径**：第一版写 "probe.txt"，
                                 #   而实际脏的是 reports/.nse-... ⇒ startswith 不成立 ⇒ 阶5 空触发
                                 "side_effects": [REL],
                                 "side_effects_expires": "2026-12-31"}])
    rep("阶5 已声明副作用 + 有到期日 ⇒ 记豁免不判红（但仍打印）",
        (not ex_bad) and any("豁免" in n for n in ex_notes), "1 项豁免")
    # 阶6 反向：声明了但没有到期日 ⇒ 不许豁免
    clean()
    ex2, _ = verdict([{"case_id": "C-EXEMPT2", "cmd": dirty_cmd,
                       "side_effects": [REL]}])
    rep("阶6 ★反向：声明了副作用但**没有到期日** ⇒ 不许豁免（永久豁免=无法回收）",
        any("C-EXEMPT2" in b for b in ex2), "1 项")
    # 阶8 ★两遍法：只脏一遍的必须记为不可归因（不判红、不吞掉）
    #   夹具：一条用例**随机**弄脏（用 /dev/urandom 决定），模拟并发写——
    #   实际做法：让它写两次不同文件，第二遍新写的那份第一遍没有，等价于"只脏一遍"。
    # ★ 阶8 夹具必须"**只脏第一遍**"：靠一个哨兵文件实现——
    #   哨兵不在 ⇒ 写 ABS + 建哨兵（第一遍：两处都脏）；哨兵在 ⇒ 什么都不做（第二遍：不脏）。
    #   第一版我用随机文件名模拟，但 ABS 两遍都写了 ⇒ 判据正确地判成"可归因"，
    #   于是阶8 红。**是夹具错了，不是判据错了。**
    SENT = ABS + ".sentinel"
    try:
        os.remove(SENT)
    except OSError:
        pass
    flaky = "test -f %s || { echo x >> %s; touch %s; }" % (SENT, ABS, SENT)
    fb, fn = verdict([{"case_id": "C-FLAKY", "cmd": flaky}])
    rep("阶8 ★★只脏一遍（第二遍未复现）⇒ 记不可归因，**不许判红**（防把并发写的锅扣给用例）",
        (not fb) and any("不可归因" in n for n in fn), "%d 项不可归因" % len([n for n in fn if "不可归因" in n]))
    clean()
    try:
        os.remove(SENT)
    except OSError:
        pass
    # 收尾：确保自证不留痕（自证自己也得守这条）
    for f in (ABS,):
        try:
            os.remove(f)
        except OSError:
            pass
    _left = [l for l in snapshot() if REL in l]
    rep("阶7 ★自证自己不许留痕（跑完该路径必须不在 git status 里）", not _left, "%d 处残留" % len(_left))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--case", action="append", default=None)
    ap.add_argument("--max-seconds", type=int, default=None)
    a = ap.parse_args()
    if a.selftest:
        return _st()
    return report(a.case, a.max_seconds)


if __name__ == "__main__":
    sys.exit(main())
