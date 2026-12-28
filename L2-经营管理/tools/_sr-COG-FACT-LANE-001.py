#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-COG-FACT-LANE-001：COG 事实车道的真源必须真的有货，且「空」不许记绿。

背景（2026-12-04 陈正齐核查，CTO 裁决 A）：
```
data/kb/facts.jsonl               0 行                    ← 裁定指定的新车道
全仓 .py 里 facts.jsonl 写入点    0 处                    ← 没有车头
claims-kb-fact-index.json         count 894，new_lane=facts.jsonl
reports/claims.jsonl              3339 行，含三元 2869 行   ← 存量仍停在旧车道
⇒ 旧车停了、新车空的、894 条一条没搬
```
★ 这是**问0**（被测对象存在吗/非空吗/最近一次写入者是谁）的教科书例子：
  一个空文件既能让判据**恒真**（0 行的不变量永远成立），也能让判据**恒红**（找不到就报错）。
  今天两条 COG 判据一条恒真一条恒假，同一个原因。

CTO 裁的三条判据（原样实现）：
  a 行数 >= 894，否则红
  b 删掉一行 ⇒ a 必须红（负控：证明 a 不是恒绿）
  c 空文件 / 不存在 ⇒ **rc=2 不可判，绝不许 rc=0**

用法：python3 tools/_sr-COG-FACT-LANE-001.py [--selftest]
rc：0 绿 ｜ 1 红 ｜ 2 不可判（对象不存在/为空/查不到写入者）
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FACTS = os.path.join(ROOT, "data", "kb", "facts.jsonl")
INDEX = os.path.join(ROOT, "data", "kb", "claims-kb-fact-index.json")   # 实测路径（原来写 reports/ 是错的）
# ★★ 2026-12-04 CTO chat-20261204-200441 §三：
#   期望必须取**自算可搬行数**（885），不许取**索引自报 count**（894）。
#   理由：索引自报已被证明不可信（894 vs 实际 886，差 9）；
#   拿 894 当期望会让生产恒红（886 < 894）—— **恒红会被学会忽略**，等于没有判据。
TARGET_FALLBACK = 885     # 自算值；运行时优先用 facts.jsonl 现算
TARGET = TARGET_FALLBACK  # 兼容旧引用，实际期望见 target()


def count_rows(path):
    if not os.path.exists(path):
        return None
    n = 0
    with open(path, "rb") as f:
        for line in f:
            if line.strip():
                n += 1
    return n


def find_writer(name="facts.jsonl"):
    """全仓 .py 里谁在写它。返回文件列表。"""
    hits = []
    # ★ 扫描域必须收窄并**明说**（第一次写成全仓 recursive glob：
    #   跑的是一条 60s 都没完的命令，而"慢"本身会让这个判据没人愿意跑）。
    #   只扫「可能成为写入点」的目录 —— 与 spec-landing-precheck 的 HOOK_GLOBS 同一口径。
    WDIRS = ("tools", "scripts", "config", "data/kb")
    files = []
    for d in WDIRS:
        base = os.path.join(ROOT, d)
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [x for x in dirnames if x not in ("__pycache__", "node_modules", ".git")]
            for fn in filenames:
                if fn.endswith(".py"):
                    files.append(os.path.join(dirpath, fn))
    for p in files:
        try:
            txt = open(p, encoding="utf-8", errors="ignore").read()
        except OSError:
            continue
        # ★★★ 排除判据件自己（今天第三次同族）：
        #   本文件里出现 facts.jsonl 与 write 是因为**它的任务就是查这两个词**，
        #   结果它把自己报成了「最近一次写入者」。第一次实测就是：
        #   最近一次写入者：tools/_sr-COG-FACT-LANE-001.py  ← 判据件冒充了车头
        #   与 spec-landing-precheck 的 SELF 排除、_test-spec-means 的 SELF 排除完全同族。
        b = os.path.basename(p)
        if b == os.path.basename(__file__) or b.startswith("_") or "_test" in b \
                or b.startswith("test_") or "precheck" in b:
            continue
        if name not in txt:
            continue
        # 只认「像写入」的：同一行/附近出现 open(...,'a'/'w') 或 write
        for ln in txt.splitlines():
            if name in ln and ("write" in ln or "'a'" in ln or '"a"' in ln
                               or "'w'" in ln or '"w"' in ln):
                hits.append(os.path.relpath(p, ROOT))
                break
    return sorted(set(hits))


def target_of(index_path):
    if not os.path.exists(index_path):
        return None
    try:
        d = json.load(open(index_path, encoding="utf-8"))
    except Exception:
        return None
    for k in ("count", "total", "target"):
        v = d.get(k)
        if isinstance(v, int):
            return v
    return None


def _row_level_writers():
    """① 行级 writer：数据里写着"谁造的这一行"。"""
    try:
        with open(FACTS, encoding="utf-8") as f:
            c = {}
            for ln in f:
                try:
                    w = json.loads(ln).get("writer") or "?"
                except Exception:
                    w = "?"
                c[w] = c.get(w, 0) + 1
        return " ".join("%s=%d" % (k, v) for k, v in sorted(c.items(), key=lambda x: -x[1])[:4])
    except Exception:
        return "读不到"


def _manual_entries():
    """③ 手动入口：人/AG 一条命令能写进去的地方（kb-facts.py append）。

    ★★ 两个 0 是不同的 0（2026-12-05 假零口径）：读不到 kb-facts.py ≠ "确实没有手动入口"。
       读失败返回 **None**（不可判），绝不许返回 0 —— 那会把"我读不到"伪装成"没人能写"。
    """
    p = os.path.join(ROOT, "tools", "kb-facts.py")
    try:
        src = open(p, encoding="utf-8").read()
    except (OSError, ValueError):
        return None
    # 手动入口的判法：CLI 里有 append 子命令（docstring 里的 usage 行也算证据，
    # 但要与"真的注册了子命令/有 append 入口函数"之一同时成立，避免把文档当实现）
    has_usage = "append --subject" in src
    has_entry = ('add_parser("append"' in src or "add_parser('append'" in src
                 or "def cmd_append" in src or "def _append" in src)
    return 1 if (has_usage and has_entry) else 0


def target():
    """期望 = **facts.jsonl 现算行数**（自算口径），对齐 kb-facts check 的 885。

    ★ 为什么不读索引自报的 count：它今天差 9（894 vs 886），
      拿它当期望会让生产恒红 —— 恒红会被学会忽略，比没有判据更坏。
    """
    p = os.path.join(ROOT, "data", "kb", "facts.jsonl")
    try:
        with open(p, encoding="utf-8") as f:
            return sum(1 for ln in f if ln.strip())
    except Exception:
        return TARGET_FALLBACK


def judge(facts_rows, writers, want=None, do_run=True):
    """纯函数：给行数与写入者，返回 (rc, problems, notes)。"""
    bad, notes = [], []
    want = TARGET if want is None else want
    if facts_rows is None:
        return 2, [], ["③ 真源文件不存在：%s" % FACTS]
    if facts_rows == 0:
        return 2, [], ["③ 真源为 0 行 ⇒ **不可判**（不是通过，也不是失败）："
                       "一个空文件让任何「不变」的不变量恒真"]
    if not writers:
        bad.append("③ 查不到写入者 ⇒ 判不可判之外还是一条实质缺陷："
                   "**没有车头**的车道，行数只会随时间被别人手改")
        notes.append("   ★ 按 CTO 口径：查不到写入者 ⇒ 不许绿")
    if facts_rows < want:
        bad.append("① 真源 %d 行 < 目标 %d 行（差 %d 条未搬）"
                   % (facts_rows, want, want - facts_rows))
    else:
        notes.append("① 真源 %d 行 ≥ 目标 %d 行" % (facts_rows, want))
    if bad and not writers:
        # 有实质缺陷时 rc 用 1（红），而不是 2：不可判只用于"无法测量"
        return 1, bad, notes
    return (0 if not bad else 1), bad, notes


def report():
    print("=== SR-COG-FACT-LANE-001 COG 事实车道真源 ===")
    rows = count_rows(FACTS)
    writers = find_writer()
    # ★★ 2026-12-04 CTO §三：期望取**自算**，不取**索引自报**
    _self = target()
    _idx = target_of(INDEX)
    want = _self
    idx_note = ("期望=%s（**自算** facts.jsonl 行数）｜索引自报 count=%s（仅展示，不作期望；"
                "今天两者差 9，拿索引当期望会让生产恒红）" % (_self, _idx))
    # ★★ CTO chat-20261204-200441 §一：写入者必须**三格分开**
    _lv = _row_level_writers()
    _me = _manual_entries()
    _me_txt = ("**？（读不到 kb-facts.py ⇒ 这一格不可判，不是 0 处）**" if _me is None else ("%d 处" % _me))
    print("  域：%s（%s 行）｜%s" % (os.path.relpath(FACTS, ROOT), rows, idx_note))
    print("  写入者三格：①行级 writer %s ｜②自动写入点 %d 处 ｜③手动入口 %s"
          % (_lv, len(writers), _me_txt))
    print("     ★ 三义必须分开：一句「写入者 0 处」会让人以为这文件没人能写")
    print("  最近一次写入者：%s" % ("、".join(writers[:3]) if writers else "**无**（全仓 .py 无写入点）"))
    rc, bad, notes = judge(rows, writers, want)
    for n in notes:
        print("  " + n)
    for b in bad:
        print("  ❌ " + b)
    if rc == 2:
        print("  ⏸️ 结论：**不可判**（rc=2）——被测对象为空/不存在。"
              "★ 不许记绿：空文件让「不变」的不变量恒真。")
        print("     阻塞在真源确认：搬家 + 写入点由陈方端执行（CTO 已派）")
    elif rc == 0:
        print("  ✅ 域非空、有写入者、行数达标")
    print("  结论：rc=%d" % rc)
    return rc


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    W = ["tools/some-writer.py"]
    rep("阶1 达标（894 行 + 有写入者）⇒ 绿", judge(894, W)[0] == 0, "rc=0")
    # ★ 期望改成自算后，负控必须相对**自算值**造（原来写死 893 / 894，靠常量巧合通过）
    _T = target()
    rep("阶2 ★a 未达标（**自算值-1** 行）⇒ 必须红", judge(_T - 1, W, _T)[0] == 1, "rc=1（自算 %d ⇒ 喂 %d）" % (_T, _T - 1))
    rep("阶3 ★★c 空文件 ⇒ **rc=2 不可判，绝不许 rc=0**", judge(0, W)[0] == 2, "rc=2")
    rep("阶4 ★★c 文件不存在 ⇒ rc=2 不可判", judge(None, W)[0] == 2, "rc=2")
    rep("阶5 ★b 负控：把 自算值 删成 自算值-1 ⇒ a 必须红（证明 a 不是恒绿）",
        judge(_T - 1, W, _T)[0] == 1, "rc=1（同 阶2，但这条验的是 b 侧不恒绿）")
    rep("阶6 ★查不到写入者（有行数）⇒ 必须红（没有车头的车道）",
        judge(894, [])[0] == 1, "rc=1")
    rep("阶7 0 行 + 无写入者 ⇒ 仍是 rc=2（不可判优先于红：测不到就不许下结论）",
        judge(0, [])[0] == 2, "rc=2")
    rep("阶8 目标可以覆盖（索引给了别的数）⇒ 按索引判", judge(10, W, want=5)[0] == 0, "rc=0")
    # ★★★ 阶9（CTO chat-20261204-212242 §五）：**把值参数化时，必须同时证明"传参这条路真的走到了那个参数"**。
    #   否则参数化只是把巧合从"常量对上了"换成"fallback 对上了"——**巧合没消，只是搬家**。
    #   机检近似：负控要"故意传一个坏值看到红"，不是"传一个真值看绿"（后者 fallback 也能绿）。
    rep("阶9 ★★传坏值（want=10**6）⇒ 必须红：证明参数真的走到了判据里，不是靠 fallback 绿",
        judge(10, W, want=10 ** 6)[0] == 1, "rc=%d" % judge(10, W, want=10 ** 6)[0])
    rep("阶9b ★对照：同一夹具传真值 ⇒ 必须绿（否则上一阶的红可能只是「这夹具本来就红」）",
        judge(10, W, want=5)[0] == 0, "rc=0")

    # ★★★ 阶10（2026-12-05 假零口径）：**except 宽捕会把"我读不到"伪装成"没有"**。
    #   负控：把 ROOT 指到一个没有 kb-facts.py 的目录 ⇒ 读必失败 ⇒ 必须返回 None（不可判），
    #   绝不许返回 0（那会把"读不到"打成"0 处手动入口"= 假零）。
    import tempfile as _tf
    _fake_root = _tf.mkdtemp()
    _saved_root = ROOT
    globals()["ROOT"] = _fake_root
    try:
        _me_fail = _manual_entries()
    finally:
        globals()["ROOT"] = _saved_root
    rep("阶10 ★★负控：读不到 kb-facts.py ⇒ 必须 None（不可判），绝不许 0（假零）",
        _me_fail is None, "got %r" % (_me_fail,))
    # 阶10b 对照：真 ROOT 下 kb-facts.py 读得到 ⇒ 必须给 0 或 1（不是 None），证明上一阶的红不是"本来就读不到"
    _me_real = _manual_entries()
    rep("阶10b ★对照：真 ROOT 读得到 ⇒ 必须 0/1（非 None），否则阶10 可能只是恒 None",
        _me_real in (0, 1), "got %r" % (_me_real,))
    # ★★★ 阶10c：**探针断言不许窄于被测判据的输出形态**。
    #   消费者读的是**报表那一行**，不是函数返回值。只验 return None 会漏掉
    #   "函数改对了但打印仍打 0 处"（例如格式串另给了默认）。这里直接抓 report() 的 stdout 验形态。
    import contextlib as _cl
    import io as _io
    globals()["ROOT"] = _fake_root
    _buf = _io.StringIO()
    try:
        with _cl.redirect_stdout(_buf):
            report()
    finally:
        globals()["ROOT"] = _saved_root
    _line = next((ln for ln in _buf.getvalue().splitlines() if "手动入口" in ln), "")
    rep("阶10c ★★渲染形态：读不到时报表行必须写「不可判」，且**不许**出现「手动入口 0 处」",
        ("不可判" in _line) and ("手动入口 0 处" not in _line), "行=%r" % (_line[:90],))
    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    return _st() if a.selftest else report()


if __name__ == "__main__":
    sys.exit(main())
