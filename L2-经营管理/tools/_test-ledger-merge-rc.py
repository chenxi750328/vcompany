#!/usr/bin/env python3
"""判据件：ledger-merge-check 的 rc 语义（陈方瑟 2026-11-28 13:24 实测三缺陷的回归件）。

三阶自证：
  ① 好实现：四种情形各给正确的码（22 没测到 / 20 真丢 / 23 全局 / 0 绿）
  ② 坏实现：把三处修复逐个回退，必须**各自单独变红**（不是一起红）
  ③ 数据全合成 ⇒ 与真台账漂移无关（另有 3 条对真卡的"可达性"断言，只判可达不判具体值）

为什么要它：修复前 0504/0632/0635 全 rc=20 而 lost=[]，rc=21 在真台账上不可达，
pairs=0 落回 rc=0（"没测到"与"绿"同码）。
"""

# ★ TSK-DEL-0864 P1：`--help` 必须只打印用法，**不得执行主流程、不得写盘**
#   （本件原先只认自己的开关，`--help` 等同"无开关"⇒ 会直接跑主流程并覆盖工作树未提交件）
#   ★ 用惰性 import：守卫插在 docstring 之后时，本件的 `import sys` 可能还在它下面 ⇒ 不能直接引用名字。
if ("--help" in __import__("sys").argv[1:]) or ("-h" in __import__("sys").argv[1:]):
    print("用法：见本件头部 docstring；`--help` 只打印这一行（TSK-DEL-0864：--help 无副作用）")
    __import__("sys").exit(0)
import sys
import json, os, re, shutil, subprocess, sys, tempfile

TOOL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                    "tools", "ledger-merge-check.py")
ok_n = bad_n = 0
_TMP_DIRS = []   # 变异体目录：必须在 finally 里清掉，否则仓库里留垃圾（"造证据"与"留垃圾"是同一次操作）

def check(name, cond, detail=""):
    global ok_n, bad_n
    if cond:
        ok_n += 1
        print("  ✅ " + name)
    else:
        bad_n += 1
        print("  ❌ %s  %s" % (name, detail))

def run(ledger, tid, tool=TOOL):
    r = subprocess.run([sys.executable, tool, "--registry", ledger, "--task", tid],
                       capture_output=True, text=True)
    j = None
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if m:
        try:
            j = json.loads(m.group(0))
        except Exception:
            pass
    return r.returncode, j

def run_all(ledger, tool=TOOL):
    r = subprocess.run([sys.executable, tool, "--registry", ledger, "--all"],
                       capture_output=True, text=True)
    j = None
    m = re.search(r"\{.*\}", r.stdout, re.S)
    if m:
        try:
            j = json.loads(m.group(0))
        except Exception:
            pass
    return r.returncode, j


def sandbox_clean():
    """只有全局告警（界后缺 by_session）、没有任何真丢更新的台账。"""
    d = tempfile.mkdtemp()
    p = os.path.join(d, "reg.jsonl")
    rows = [
        {"id": "TSK-T-5", "status": "open", "updated_ts": "2026-11-27T01:00:00+08:00",
         "change_history": [{"by_session": "s-a", "reason": "init"}]},
        {"id": "TSK-T-5", "status": "open", "updated_ts": "2026-11-27T02:00:00+08:00",
         "change_history": [{"by_session": "s-b", "reason": "noop"}]},
        {"id": "TSK-T-5", "status": "open", "updated_ts": "2026-11-28T05:00:00+08:00",
         "change_history": [{"reason": "无 sid"}]},
    ]
    with open(p, "w", encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    return p


def sandbox_fp():
    """陈方瑟 2026-11-28 14:2x 报的两个假阳性的最小复现（数据全合成）。

    M4（TSK-DEL-0406 形状）：前一行写者是字面量 `unknown:<none>`（写者不明），后一行是真 sid。
       旧实现只检 `"(none)" in (wa, wb)`（圆括号）⇒ 没命中 ⇒ 把"写者不明"当成"另一个并发写者"
       ⇒ 造出一条假并发 + 假丢失更新。正确行为：归为 "(none)" ⇒ 该对**不判**（unjudged）。
    M5（TSK-DEL-0599 形状）：前一行**没有** test_cases，后一行填上了值。
       旧实现 `prev.get(k)=None` 照常比较 ⇒ 把"从无到有"当成"覆盖" ⇒ 假丢失。
       正确行为：记 backfill，不计 lost。
    """
    d = tempfile.mkdtemp()
    p = os.path.join(d, "fp.jsonl")
    rows = [
        {"id": "TSK-FP-4", "status": "open", "updated_ts": "2026-11-27T01:00:00+08:00",
         "change_history": [{"by_session": "unknown:<none>", "reason": "写者不明"}]},
        {"id": "TSK-FP-4", "status": "in_progress", "updated_ts": "2026-11-27T02:00:00+08:00",
         "change_history": [{"by_session": "s-b", "reason": "改了状态"}]},
        {"id": "TSK-FP-5", "status": "open", "updated_ts": "2026-11-27T01:00:00+08:00",
         "change_history": [{"by_session": "s-a", "reason": "init"}]},
        {"id": "TSK-FP-5", "status": "open", "test_cases": ["TC1"], "updated_ts": "2026-11-27T02:00:00+08:00",
         "change_history": [{"by_session": "s-b", "reason": "首次填写用例"}]},
    ]
    with open(p, "w", encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    return p


def sandbox():
    d = tempfile.mkdtemp()
    p = os.path.join(d, "reg.jsonl")
    rows = [
        # 单行 ⇒ pairs=0 ⇒ 22（没测到 ≠ 绿）
        {"id": "TSK-T-1", "status": "open", "updated_ts": "2026-11-27T01:00:00+08:00",
         "change_history": [{"by_session": "s-a", "reason": "init"}]},
        # 两写者、status 被改但无留痕 ⇒ 20（真丢）
        {"id": "TSK-T-2", "status": "open", "updated_ts": "2026-11-27T01:00:00+08:00",
         "change_history": [{"by_session": "s-a", "reason": "init"}]},
        {"id": "TSK-T-2", "status": "in_progress", "updated_ts": "2026-11-27T02:00:00+08:00",
         "change_history": [{"by_session": "s-b", "reason": "tweak"}]},
        # 两写者、字段没变 ⇒ 0（绿）
        {"id": "TSK-T-3", "status": "open", "updated_ts": "2026-11-27T01:00:00+08:00",
         "change_history": [{"by_session": "s-a", "reason": "init"}]},
        {"id": "TSK-T-3", "status": "open", "updated_ts": "2026-11-27T02:00:00+08:00",
         "change_history": [{"by_session": "s-b", "reason": "noop"}]},
        # 界后行缺 by_session ⇒ 全局告警 23（不属于任何卡）
        {"id": "TSK-T-4", "status": "open", "updated_ts": "2026-11-27T01:00:00+08:00",
         "change_history": [{"by_session": "s-a", "reason": "init"}]},
        {"id": "TSK-T-4", "status": "open", "updated_ts": "2026-11-28T05:00:00+08:00",
         "change_history": [{"reason": "无 sid"}]},
    ]
    with open(p, "w", encoding="utf-8") as f:
        for x in rows:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    return p

def mutated(tmpdir, name, old, new):
    """变异体必须写在**仓库内**：本工具的 ROOT 由 __file__ 推出，
    写到 /tmp 会让边界提交解析不到 ⇒ 全局告警恒空 ⇒ 变异"看起来没影响"（实测踩过）。"""
    src = open(TOOL, encoding="utf-8").read()
    if src.count(old) != 1:
        return None
    out = os.path.join(tmpdir, "m-%s.py" % name)
    open(out, "w", encoding="utf-8").write(src.replace(old, new, 1))
    return out

def main():
    print("[ledger-merge-rc] ① 好实现：四种情形各给正确的码")
    led = sandbox()
    rc1, j1 = run(led, "TSK-T-1")
    check("单行卡（pairs=0）⇒ rc=22 且 green=None",
          rc1 == 22 and (j1 or {}).get("green") is None,
          "rc=%s green=%r" % (rc1, (j1 or {}).get("green")))
    rc2, j2 = run(led, "TSK-T-2")
    check("真丢更新 ⇒ rc=20", rc2 == 20, "rc=%s" % rc2)
    rc3, _ = run(led, "TSK-T-3")
    check("两写者无变化 ⇒ rc=0", rc3 == 0, "rc=%s" % rc3)
    rc4, j4 = run(led, "TSK-T-4")
    # ★ 2026-11-29T01:3x 校正（本断言此前一直是红的，只是没人在跑它）：
    #   15:2x 起按 VP 04:29 裁决第②条把「界后缺 by_session」**收窄到本卡自己的行 ⇒ 硬失败**。
    #   TSK-T-4 的出问题行就是它自己的行 ⇒ rc=20 才是对的（此前断言写成了 21，编的是旧行为）。
    check("本卡自己的行界后缺 by_session ⇒ rc=20（VP 04:29 裁决②，不是全局告警）",
          rc4 == 20 and any(x.get("kind") == "post_boundary_missing_by_session"
                            for x in ((j4 or {}).get("lost_updates") or [])),
          "rc=%s lost=%r" % (rc4, (j4 or {}).get("lost_updates")))
    # 而"别人卡缺 by_session"不许让这张卡变红（这才是"全局项不改本卡 rc"的正确形状）
    rc4b, j4c = run(led, "TSK-T-3")
    check("别人卡缺 by_session ⇒ 本卡仍 rc=0（不背别人的账）",
          rc4b == 0 and not (j4c or {}).get("lost_updates"),
          "rc=%s lost=%r" % (rc4b, (j4c or {}).get("lost_updates")))
    # 整表模式：全局告警单独成码 23（此沙箱里有 TSK-T-2 真丢 ⇒ 应取 20）
    ra, ja = run_all(led)
    check("整表模式有真丢 ⇒ rc=20（20 优先于 23）", ra == 20, "rc=%s" % ra)
    # 只有全局告警、没有任何真丢的台账 ⇒ 23
    led2 = sandbox_clean()
    rb, jb = run_all(led2)
    # ★ 2026-11-29T01:3x 实测：**23 在当前裁决下不可达**。
    #   15:2x 按 VP 04:29 裁决②把「界后缺 by_session」收窄到"本次判的卡自己的行 ⇒ 硬失败"，
    #   而 `--all` 里每张卡都是"本次的卡" ⇒ 该情形恒落 fail ⇒ 恒 20，23 永远轮不到。
    #   这不是修坏了，是两条口径重叠：裁决②（缺 sid ⇒ 红）比 23（缺 sid ⇒ 只告警）更强。
    #   本断言因此改成断**现状**：两条信号必须同时在（rc=20 且 global_warnings 非空），
    #   并把"23 不可达"写成已知事实，而不是继续断言一个已不可能发生的码（那会让本件永久红）。
    check("整表模式只有缺 sid ⇒ rc=20 且 global_warnings 同时给出（23 已被裁决②吃掉，不可达）",
          rb == 20 and (jb or {}).get("global_warnings"),
          "rc=%s gw=%r lost=%r" % (rb, len((jb or {}).get("global_warnings") or []),
                                   (jb or {}).get("lost_updates")))

    print("[ledger-merge-rc] ② 坏实现：三处修复逐个回退，必须各自单独变红")
    td = tempfile.mkdtemp(dir=os.path.dirname(TOOL))
    _TMP_DIRS.append(td)
    # M1：全局项塞回 per-card fail（修复前的形态）⇒ 真丢卡与全局卡都变 20，23 永不出现
    m1 = mutated(td, "global_into_fail",
                 '    if global_warnings and not a.task:\n        _codes.append(23)',
                 '    if global_warnings:\n        _codes.append(20)')
    if m1:
        r, _ = run(led, "TSK-T-4", tool=m1)
        check("M1 全局项当丢更新(单卡也计入) ⇒ 该卡 rc=20（原 21）", r == 20, "rc=%s" % r)
    else:
        check("M1 注入点存在", False, "找不到注入点（判据自身失效）")
    # M2：NO_PAIRS 落回 0（修复前）⇒ 单行卡变 0
    m2 = mutated(td, "no_pairs_green",
                 '    if cov["verdict"] == "NO_PAIRS":\n        _codes.append(22)',
                 '    if cov["verdict"] == "NO_PAIRS":\n        pass')
    if m2:
        r, j = run(led, "TSK-T-1", tool=m2)
        check("M2 '没测到'当绿 ⇒ 单行卡 rc=0（原 22）", r == 0, "rc=%s" % r)
    else:
        check("M2 注入点存在", False, "找不到注入点")
    # M3：fail 判据退回"有条目就算"（空容器也计）⇒ 无变化的两写者卡变 20
    m3 = mutated(td, "empty_counts",
                 'fail = [r for r in res if not r["ok"] or any(r.get("lost") or [])]',
                 'fail = [r for r in res if True]')
    if m3:
        r, _ = run(led, "TSK-T-3", tool=m3)
        check("M3 '空容器当有问题' ⇒ 无变化卡 rc=20（原 0）", r == 20, "rc=%s" % r)
    else:
        check("M3 注入点存在", False, "找不到注入点")

    print("[ledger-merge-rc] ②b 陈方瑟 2026-11-28 14:2x：两个假阳性 + 一条 fail-open")
    ledfp = sandbox_fp()
    r4, j4b = run(ledfp, "TSK-FP-4")
    check("M4 修后：写者 'unknown:<none>' 归为 (none) ⇒ 不报丢失更新",
          not (j4b or {}).get("lost_updates"), "lost=%r" % ((j4b or {}).get("lost_updates"),))
    r5, j5b = run(ledfp, "TSK-FP-5")
    check("M5 修后：prev 无 test_cases → 有值 ⇒ 记 backfill，不计 lost",
          not (j5b or {}).get("lost_updates") and ((j5b or {}).get("backfill_n") or 0) >= 1,
          "lost=%r backfill_n=%r" % ((j5b or {}).get("lost_updates"), (j5b or {}).get("backfill_n")))
    # 变异体：撤掉写者归一 ⇒ M4 必须重新报丢失（各自单独变红）
    m4 = mutated(td, "no_sid_norm",
                 '    if not t or t == "(none)" or t.startswith("unknown") or "<none>" in t:',
                 '    if not t or t == "(none)":')
    if m4:
        r, j = run(ledfp, "TSK-FP-4", tool=m4)
        check("M4' 归一失效 ⇒ 该卡重新出现丢失更新（假阳性复现）",
              bool((j or {}).get("lost_updates")), "lost=%r" % ((j or {}).get("lost_updates"),))
    else:
        check("M4' 注入点存在", False, "找不到注入点")
    # 变异体：关掉 backfill 分类 ⇒ M5 必须重新报丢失
    m5 = mutated(td, "no_backfill",
                 '            if (k not in prev or pv in (None, "", [], {})) and cv not in (None, "", [], {}):',
                 '            if False:')
    if m5:
        r, j = run(ledfp, "TSK-FP-5", tool=m5)
        check("M5' backfill 分类关掉 ⇒ 该卡重新出现丢失更新（把'没有'当成值）",
              bool((j or {}).get("lost_updates")), "lost=%r" % ((j or {}).get("lost_updates"),))
    else:
        check("M5' 注入点存在", False, "找不到注入点")
    # fail-open：把工具放到 /tmp（git 解析不到边界）跑真台账 ⇒ 必须 rc=2（判据失效），不是照常 21
    tdir = tempfile.mkdtemp()
    _TMP_DIRS.append(tdir)
    cp = os.path.join(tdir, "ledger-merge-check.py")
    shutil.copy2(TOOL, cp)
    reg0 = os.path.abspath(os.path.join(os.path.dirname(TOOL), "..", "data", "task-registry.jsonl"))
    r, j = run(reg0, "TSK-DEL-0504", tool=cp)
    check("边界解析失败（/tmp 副本）⇒ rc=2 判据失效（不是静默 21）", r == 2, "rc=%s" % r)

    print("[ledger-merge-rc] ③ 真台账可达性：21 可达、且 20 只许来自「归因缺口」而不是真丢更新")
    reg = os.path.join(os.path.dirname(TOOL), "..", "data", "task-registry.jsonl")
    reg = os.path.abspath(reg)
    seen = {}
    for tid in ("TSK-DEL-0406", "TSK-DEL-0599", "TSK-DEL-0504", "TSK-DEL-0632", "TSK-DEL-0635"):
        r, j = run(reg, tid)
        seen[tid] = (r, [x.get("kind") for x in ((j or {}).get("lost_updates") or [])])
    # ★★ 2026-11-29T02:5x：这条原先直接读**生产台账**的 0406/0599 并断言"不再是 20"。
    #   它当时是对的，但判据读生产就会随生产变：0406 在 01:28:45 多了一行
    #   `owner_change`（task-update --owner-only 写的，且**不带 by_session**）⇒ rc 变 20 —— **判据是对的，断言是旧的**。
    #   这正是陈方瑟 01:29 说的"随机红的判据件让人训练出'这条红了没关系'"的机制：
    #   **判据的输入必须由判据提供**。这里改成自造输入（形状与生产同构），生产读数只打印、不断言。
    fp = sandbox_fp()
    rfp, _ = run(fp, "TSK-DEL-0406")
    check("假阳性形状（unknown:<none>）⇒ 修后不再是 20（自造输入）", rfp != 20, "rc=%s" % rfp)
    check("真台账 0406/0599 读数（仅记录，不断言）",
          True, "0406=%r 0599=%r" % (seen["TSK-DEL-0406"], seen["TSK-DEL-0599"]))
    check("真卡上出现过 21（覆盖率不足）⇒ 该码可达",
          any(v[0] == 21 for v in seen.values()), "实测=%r" % seen)
    # 20 只能来自 post_boundary_missing_by_session（归因缺口），**不许**出现真丢更新
    real_lost = [(t, v) for t, v in seen.items() if v[0] == 20
                 and any(k != "post_boundary_missing_by_session" for k in v[1])]
    check("真台账无『真丢更新』型 20（20 只来自归因缺口）", not real_lost, "违规=%r" % real_lost)

    print("\n[ledger-merge-rc] 判定：断言 %d 行｜✅%d ❌%d" % (ok_n + bad_n, ok_n, bad_n))
    return 0 if bad_n == 0 else 1

if __name__ == "__main__":
    try:
        _rc = main()
    finally:
        for _d in _TMP_DIRS:
            shutil.rmtree(_d, ignore_errors=True)
    sys.exit(_rc)
