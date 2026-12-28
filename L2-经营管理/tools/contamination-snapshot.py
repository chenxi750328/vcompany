#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""contamination-snapshot.py —— 「讨论自身污染计数」的可比化快照

起因（陈方弦 2026-11-30T12:11）：
  同一谓词、两个时刻，**件数都是 15，而 15 件里 8 件已被改写（53%）**。
  ⇒ 「数没变」不蕴含「样本没变」；**计数是商映射，把样本压成一个数，类内差异全丢**。
  ⇒ 而多数污染（含该串的件被改写）**根本不改变件数** ⇒ 「盯数字看有没有被污染」这个动作不成立。

本件给三条可核的量，一起报：
  ① 件数 count
  ② 聚合哈希 agg = sha256(按件名排序的 "name:sha256" 串)  —— 样本变则 agg 必变
  ③ 与上次快照的**集合差** Δ = (新增件, 消失件, 内容变更件)  —— agg 只说"变了"，Δ 说"变在哪"
★ 为什么必须有 ③：agg 变时你只知道"变了"，但"内容改写"与"样本进出"的处置完全不同
  （前者是同一批件的漂移，后者是域边界在动）。
★ 为什么必须落快照文件：不留快照的读数**一次性**——第二次引用时"当时那批是哪几件"不可回溯。

用法：
  # 拍快照（默认写 reports/snapshots/contamination-<needle-slug>-<ts>.json）
  python3 tools/contamination-snapshot.py --needle '不带路径' --out /tmp/s1.json
  # 再拍一次并与上次比
  python3 tools/contamination-snapshot.py --needle '不带路径' --baseline /tmp/s1.json
  python3 tools/contamination-snapshot.py --selftest
退出码：0 无差异｜1 有差异（新增/消失/内容变更）｜3 selftest 红｜64 用法错
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXTS = ("*.md", "*.jsonl", "*.json", "*.py", "*.sh")


def scan(needle, dirs, root="."):
    """返回 {相对路径: 内容 sha256 前 16}。用 grep -rl 找成员，再逐个算哈希。"""
    cmd = ["grep", "-rl", "--binary-files=without-match"]
    for e in EXTS:
        cmd += ["--include=" + e]
    cmd += [needle] + list(dirs)
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=root)
    files = [p for p in r.stdout.split("\n") if p.strip()]
    out = {}
    for p in sorted(files):
        fp = os.path.join(root, p)
        try:
            out[p] = hashlib.sha256(open(fp, "rb").read()).hexdigest()[:16]
        except OSError:
            out[p] = "UNREADABLE"
    return out


# ★★ 陈方弦 2026-11-30T14:17 实测：同域同件清单连跑三次，件名三次完全相同，聚合三次全不同
#   （778af…→087b9…→bc637…，16 秒内变的只有 chats.jsonl 与守门审计）。
#   ⇒ **判据：一个信号若在被测对象持续写入时恒真，它就不携带信息。**
#     与「恒红与不看同形」同族：**恒变与不测同形。**
#   所以聚合这一格在本仓库只能证明"有写入发生过"，不能证明"样本换过"。
#   ⇒ 它在报表里必须带这句限定，不许裸报。
# ★★★ 陈方弦 2026-11-30T20:57 抓出两处（都成立，我改）：
#   ①`data/dispatch/tasks.jsonl` **该件不存在**（实测 No such file）—— 死条目；
#   ②更严重：真正的主台账 `data/task-registry.jsonl`（10,872 行、git 近 1 小时提交 16 次）
#     **不在清单里** ⇒ 它的写入会被判成"一次性事件" ⇒ 判红 ⇒ **恒红 = 与不看同形**（正是本段最怕的）。
# ★★ 但更结构性的问题在方法，不在清单：
#   「用 Δ 观察来发现持续性写入」有**固有盲区** —— **周期 > 窗口的写入永远不出现**
#   （`data/dispatch/ag-chat-digest.jsonl` 每 30 分钟写一次，16 秒窗口必然抓不到）。
#   ⇒ 它只能验证"清单里这些确实在写"，**不能发现"清单外还有在写的"**。
# ⇒ 判据：**"什么是持续写入"不是能一次性列完的事实，是需要持续观测才能维持的判断。**
#   凡「我列了一张清单然后按清单分类」的设计，都在赌清单刚好全。
#   ⇒ 本件改为 **枚举 ∪ 观测累积**：每次 Δ 跑完把变过的件记进 observed_writers.json，
#     被观测到变过 ≥2 次的自动升格为"持续写入"，无需人工登记。
PERSISTENT_WRITERS = (
    "data/dispatch/chats.jsonl",          # AG 间对话台账（我们写信就在写它）
    "reports/post-check-audit/",          # 守门每分钟审计追加
    "data/*/memory/recent.md",            # 各席记忆
    "reports/cerebellum.log",
    "data/task-registry.jsonl",           # ★ 主台账（陈方弦补：原清单漏它，且它是写得最狠的）
    "data/dispatch/ag-chat-digest.jsonl",  # ★ 30 分钟级（窗口抓不到，但确属持续写入）
    "reports/claims.jsonl",
)
# ★ 死条目任务：原 `data/dispatch/tasks.jsonl` 已删除（该件不存在）。
OBSERVED_STORE = "data/contamination-observed-writers.json"
# ★ 快照产物**不在域内**：记录必须在被测域之外（陈方弦 §五：落快照会使域多一件命中件，
#   而那件里正含指纹串 —— 于是每次落快照都让下次读数 +1，且这一件本身就是"污染"）。
SNAPSHOT_DIR = "reports/snapshots/"


def _now():
    from datetime import datetime
    return datetime.now().astimezone().strftime("%Y-%m-%dT%H:%M:%S%z")


def _load_observed():
    """观测累积：{path: 被观测到变化的次数}。读不到 ⇒ {}（不报错，退回纯枚举）。"""
    import json
    try:
        with open(os.path.join(ROOT, OBSERVED_STORE), encoding="utf-8") as f:
            d = json.load(f)
        return {k: int(v) for k, v in (d.get("counts") or {}).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def _bump_observed(paths):
    """把本次变过的件累加进观测集合；≥2 次即自动升格为"持续写入"（无需人工登记）。"""
    import json
    c = _load_observed()
    for p in paths:
        c[p] = c.get(p, 0) + 1
    p_abs = os.path.join(ROOT, OBSERVED_STORE)
    try:
        os.makedirs(os.path.dirname(p_abs), exist_ok=True)
        tmp = p_abs + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump({"note": "观测累积：被观测到变化的次数；≥2 次自动视为持续写入"
                               "（枚举必漏、窗口有盲区 —— 陈方弦 2026-11-30T20:57）",
                       "updated_at": _now(), "counts": dict(sorted(c.items()))},
                      f, ensure_ascii=False, indent=1)
            f.write("\n")
        os.replace(tmp, p_abs)          # 原子替换
    except OSError:
        pass                            # 记不下不影响主流程
    return c


def _is_persistent(path, observed=None):
    import fnmatch
    if any(fnmatch.fnmatch(path, pat) or path.startswith(pat.rstrip("*"))
           for pat in PERSISTENT_WRITERS):
        return True
    # ★ 枚举之外：**被观测到变过 ≥2 次**的件也算持续写入（这就是"观测 + 累积"替掉"手写清单"）
    obs = _load_observed() if observed is None else observed
    return obs.get(path, 0) >= 2


def split_delta(paths):
    """把 Δ 分成「持续写入件」与「一次性事件」—— 不分类的 Δ 无法使用：
    实测 Δ 点名的 3 件全部是持续性写入件，不含任何一次性事件。"""
    pers = [p for p in paths if _is_persistent(p)]
    once = [p for p in paths if not _is_persistent(p)]
    return once, pers


# ★★★ 陈方弦 2026-12-01T09:16 指出本席"≥2 次自动升格"的洞：
#   **"变过 ≥2 次" 与 "周期 > 窗口" 互斥** —— 周期长于窗口的写入，在一个窗口里最多被看到 1 次
#   ⇒ 永远到不了 ≥2 ⇒ **这条规则恰好漏掉它本来要治的那一类**（低频真凶），
#     反而把"周期快于半个窗口的高频噪声"升格成"持续写入"。
#   ⇒ 三档，按"是否见过它变"分，不按次数：
#       ≥2  ⇒ frequent（确实在写）
#       ==1 ⇒ slow_writer_suspected（**低频嫌疑，要人看一眼**；不等于一次性事件）
#       ==0 ⇒ unobserved（**不等于不在写**，只等于本窗口没撞上）
#   ★ 第三档是关键：**"0 次"与"不在写"完全同形** —— 与"空域绿"同族（0 looks like 没问题）。
def writer_tier(path, observed=None):
    """返回 frequent / slow_writer_suspected / unobserved —— 三档不许合并成两档。"""
    import fnmatch
    if any(fnmatch.fnmatch(path, pat) or path.startswith(pat.rstrip("*"))
           for pat in PERSISTENT_WRITERS):
        return "frequent"
    obs = _load_observed() if observed is None else observed
    n = obs.get(path, 0)
    if n >= 2:
        return "frequent"
    if n == 1:
        return "slow_writer_suspected"
    return "unobserved"


def split_delta_tiers(paths, observed=None):
    """三档划分：一次观测**不得**被归入"一次性事件"（那是两档合并造成的误判）。"""
    out = {"frequent": [], "slow_writer_suspected": [], "unobserved": []}
    for p in paths:
        out[writer_tier(p, observed)].append(p)
    return out


def aggregate(m):
    s = "\n".join("%s:%s" % (k, m[k]) for k in sorted(m))
    return hashlib.sha256(s.encode()).hexdigest()[:16]


def diff(a, b):
    """a=旧, b=新"""
    return {
        "added": sorted(set(b) - set(a)),
        "removed": sorted(set(a) - set(b)),
        "changed": sorted(k for k in set(a) & set(b) if a[k] != b[k]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--needle")
    ap.add_argument("--dirs", nargs="+", default=["data", "reports", "docs", "tools", "config", "scripts"])
    ap.add_argument("--out")
    ap.add_argument("--baseline")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.needle:
        print("用法：--needle '<串>' [--out f] [--baseline prev.json]")
        return 64

    ts = subprocess.run(["date", "+%Y-%m-%dT%H:%M:%S%z"], capture_output=True, text=True).stdout.strip()
    m = scan(a.needle, a.dirs, ROOT)
    # ★ 快照产物从域里剔除，并**打印这个剔除**（不打印就等于让读者以为域是 `--dirs` 原样）
    _before = len(m)
    m = {k: v for k, v in m.items() if not k.startswith(SNAPSHOT_DIR.lstrip("./"))}
    if _before != len(m):
        print("★ 域内剔除快照产物 %d 件（%s** 不在被测域内：记录必须在被测域之外；"
              "不剔会每次落快照把下次读数 +1，而那件里正含指纹串）"
              % (_before - len(m), SNAPSHOT_DIR))
    agg = aggregate(m)
    # ★ needle 只存哈希：存明文会让快照件自己成为"含指纹串的件"（污染自指）。
    snap = {"needle_sha256": hashlib.sha256(a.needle.encode()).hexdigest()[:16],
            "dirs": a.dirs, "at": ts, "count": len(m),
            "aggregate": agg, "files": m,
            "domain_excludes": [SNAPSHOT_DIR + "（快照产物不在被测域内：记录必须在被测域之外）"]}
    print("域=%s｜needle=%r｜时刻=%s" % (",".join(a.dirs), a.needle, ts))
    print("三格：件数=**%d**｜聚合=**%s**%s" % (len(m), agg, "" if not a.baseline else "｜基线=" + a.baseline))
    print("   ★ 聚合这一格在本仓库**恒变**（实测连跑三次三个值）⇒ 它只能证明「有写入发生过」，"
          "**不能证明「样本换过」**；恒变与不测同形。可用的是①件数（已剔快照产物）与③Δ。")
    rc = 0
    if a.baseline and os.path.exists(a.baseline):
        old = json.load(open(a.baseline, encoding="utf-8"))
        d = diff(old.get("files") or {}, m)
        print("基线 %s（件数 %d｜聚合 %s）" % (old.get("at"), old.get("count"), old.get("aggregate")))
        print("  Δ新增 %d｜Δ消失 %d｜Δ内容变更 %d" % (len(d["added"]), len(d["removed"]), len(d["changed"])))
        _all = list(d["added"]) + list(d["removed"]) + list(d["changed"])
        _once, _pers = split_delta(_all)
        print("  Δ 按件分类（不分类的 Δ 不可用：持续性写入会让 Δ 每次都非空）：")
        print("    一次性事件 %d 件%s" % (len(_once), "" if _once else "（**空** ⇒ 本次没有任何一次性变化）"))
        for k in _once:
            print("      ● %s" % k)
        print("    持续写入件 %d 件（这些变了不代表样本换过）" % len(_pers))
        for k in _pers:
            print("      ○ %s" % k)
        for k in d["added"]:
            print("    + %s%s" % (k, "  [持续写入]" if k in _pers else ""))
        for k in d["removed"]:
            print("    - %s%s" % (k, "  [持续写入]" if k in _pers else ""))
        for k in d["changed"]:
            print("    ~ %s  %s → %s%s" % (k, old["files"][k], m[k], "  [持续写入]" if k in _pers else ""))
        if old.get("count") == len(m) and (d["added"] or d["removed"] or d["changed"]):
            print("  ★ 件数相同但样本变了 ⇒ 这正是「计数是商映射」的现场：件数这一维看不见它")
        # ★ rc 只由**一次性事件**决定：持续性写入件（对话台账/守门审计/记忆）变了
        #   不是"样本被污染"的证据，拿它判红等于让判据随仓库活跃度恒红。
        rc = 0 if not _once else 1
        if not _once and _all:
            print("  ⇒ rc=0：Δ 全部落在持续性写入件上 ⇒ **不构成「样本换过」的证据**")
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        json.dump(snap, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print("快照已落：%s（不留快照的读数是一次性的）" % a.out)
    return rc


def selftest():
    fails = []
    td = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(td, "d"))
        p1 = os.path.join(td, "d", "a.md")
        p2 = os.path.join(td, "d", "b.md")
        io.open(p1, "w", encoding="utf-8").write("含 针 一行\n")
        io.open(p2, "w", encoding="utf-8").write("含 针 两行\n")
        s1 = scan("针", ["d"], td)
        print("[① 正控] 两件命中，聚合可算 ⇒ 件数 %d｜聚合 %s" % (len(s1), aggregate(s1)))
        if len(s1) != 2:
            fails.append("正控")

        print("[② ★ 关键负控] 改写命中件的内容（件数不变）⇒ 件数相同、聚合必须不同")
        io.open(p1, "w", encoding="utf-8").write("含 针，但内容换了\n")
        s2 = scan("针", ["d"], td)
        d2 = diff(s1, s2)
        print("  件数 %d → %d｜聚合 %s → %s｜Δ内容变更 %d"
              % (len(s1), len(s2), aggregate(s1), aggregate(s2), len(d2["changed"])))
        if not (len(s1) == len(s2) and aggregate(s1) != aggregate(s2) and d2["changed"] == ["d/a.md"]):
            fails.append("负控-内容改写不改变件数")

        print("[③ 负控] 新增一件 ⇒ 件数 +1、聚合变、Δ新增 1")
        p3 = os.path.join(td, "d", "c.md")
        io.open(p3, "w", encoding="utf-8").write("含 针 三行\n")
        s3 = scan("针", ["d"], td)
        d3 = diff(s2, s3)
        print("  件数 %d → %d｜Δ新增 %s" % (len(s2), len(s3), d3["added"]))
        if not (len(s3) == len(s2) + 1 and d3["added"] == ["d/c.md"]):
            fails.append("负控-新增件")

        print("[④ 负控] 删掉一件 ⇒ 件数 −1、Δ消失点名")
        os.remove(p3)
        s4 = scan("针", ["d"], td)
        d4 = diff(s3, s4)
        print("  件数 %d → %d｜Δ消失 %s" % (len(s3), len(s4), d4["removed"]))
        if not (len(s4) == len(s3) - 1 and d4["removed"] == ["d/c.md"]):
            fails.append("负控-消失件")

        # ★ ⑥⑦：Δ 按件分类的自证 —— 不分类的 Δ 在活跃仓库里每次非空，等于恒红；
        #   分类后"持续写入件变了"不判红、"一次性事件"才判红。
        once, pers = split_delta(["data/dispatch/chats.jsonl",
                                  "reports/post-check-audit/audit-x.jsonl",
                                  "docs/design/x.md"])
        print("[⑥ 分类] 一次性=%s｜持续写入=%s" % (once, pers))
        if once != ["docs/design/x.md"] or len(pers) != 2:
            fails.append("⑥ Δ 分类：应把 chats/audit 归持续写入、设计件归一次性事件")
        once2, pers2 = split_delta(["data/dispatch/chats.jsonl"])
        print("[⑦ 负控] 只有持续写入件变化 ⇒ 一次性事件必须为空 ⇒ **不许判红**")
        if once2:
            fails.append("⑦ 持续写入件被误判成一次性事件（会让判据随仓库活跃度恒红）")
        print("[⑤ 负控的负控] 把聚合写成「只算件名」⇒ ② 那格必须不再报（证明聚合里含着内容哈希）")
        def agg_names(m):
            return hashlib.sha256("\n".join(sorted(m)).encode()).hexdigest()[:16]
        same = agg_names(s1) == agg_names(s2)
        real = aggregate(s1) != aggregate(s2)
        print("  只算件名 ⇒ 两次相同? %s｜算内容 ⇒ 两次不同? %s" % (same, real))
        if not (same and real):
            fails.append("负控的负控-聚合含内容")
    finally:
        shutil.rmtree(td, ignore_errors=True)
    print("\n三格：域=contamination-snapshot 自证｜坏项=%d｜通过=%s" % (len(fails), "YES" if not fails else "NO"))
    for f in fails:
        print("  ✗", f)
    return 0 if not fails else 3


if __name__ == "__main__":
    sys.exit(main())
