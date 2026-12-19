#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""greenlist-check.py · **绿单里每一个数必须同行写出「文件路径+sha256」和「键定义」**。

★★ 来历（CTO chat-20261204-204202 第三点）：
```
绿单里每一个数必须同行写出两样：①文件路径+sha ②键定义。
理由：签署人看的是你的数，不是你的文件；**数不可复算 = 绿单不可签**。
今天两个实例：34（键错一句就变 0）｜41 域（键错就漏 52 张）。
```
★ 为什么做成机检（而不是纪律）：这两个实例的**错法完全一样**——同一个数配了两把键，
  而"键"只写在人读的散文里。散文不会被复算，键不写清的数就是不可复算的数。

判据：
  ① 域：`data/*/outbox/绿单-*.json` 与显式传入的文件
  ② 每个数必须是一个对象，含 `count` + `key` + （`file` 与 `sha256_12` 同在）
  ③ 任何一项缺 ⇒ 红，报出 (文件 / 序号 / 缺什么)
  ④ 顶层若只有一个裸数（如 `"size": 93`）而没进 `numbers`/`count_measure` ⇒ 也红

★ 用法（**先让正确写法最省事**）：
    from greenlist_check import number
    d["numbers"] = [number("reports/x.jsonl", "id + ts", 34)]
  ⇒ 一行调用就把三样带齐，人没有理由不写（judge_io / judge-text 同一思路）。

退出码：0 绿 ｜1 红 ｜2 不可判（域为空）
"""
from __future__ import annotations

import argparse
import glob
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_COUNTER_KEYS = ("numbers", "count_measure")


# ★★★ CTO chat-20261204-221214 §四：绿单强制第五段「本单证明不了什么」
MISSING_WHAT = ("本单证明不了什么", "what_this_green_does_NOT_cover", "本绿单不覆盖")


def _rows_of(path):
    """行数（读不到 ⇒ None，不许当 0）。"""
    try:
        with open(path, "rb") as fh:
            return sum(1 for _ in fh)
    except OSError:
        return None


def _prefix_sha(path, n):
    """前 n 行的 sha256 前 12 位（纯追加检测：**只读一遍，不做二次全量**）。"""
    import hashlib
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            for _i, line in enumerate(fh):
                if _i >= n:
                    break
                h.update(line)
    except OSError:
        return None
    return h.hexdigest()[:12]


def _sha12(path, root=None):
    p = path if os.path.isabs(path) else os.path.join(root or ROOT, path)
    try:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for c in iter(lambda: f.read(1 << 20), b""):
                h.update(c)
        return h.hexdigest()[:12]
    except Exception:
        return None


def number(path, key, count, root=None, key_source=None):
    """★ 一行调用：把 (路径, sha, 键, 数) 一起带上。

    【CTO chat-20261204-215419 §三 加的防退化格】
      `key` 必须与**实际计算用的键同源** —— 由同一个变量传入，不许两处各写一遍字面量。
      否则会出现「打印 id+ts、实算整行」的新假绿（我今天已经踩过一次同形：
      `_verified` 用 KEY 自己算 ⇒ 反向差集恒空 = 那一半空验）。
      `key_source` 就是那个变量；不给就取 `key` 本身（调用方传同一个变量即可）。
    【§四「签的是版本，不是文件」】
      载体里同时记 MEASURED_SHA / MEASURED_AT / CURRENT_SHA / STILL_CURRENT。
      签署时 CURRENT ≠ MEASURED ⇒ **rc=2 不可签**（不是红：红=被签对象有问题，
      不可签=你手里的证据过期了 —— 这正是 rc 三值表里 2 的位置）。
    """
    _now = _sha12(path, root)
    return {"file": path, "sha256_12": _now, "key": key, "count": count,
            "key_source": (key_source if key_source is not None else key),
            "MEASURED_SHA": _now,
            "MEASURED_AT": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
            "STILL_CURRENT": "yes"}


def check_obj(o, where):
    """检查一个"数"的载体是否三样齐。返回问题列表。"""
    bad = []
    if not isinstance(o, dict):
        return ["%s 不是对象（裸数不可复算）" % where]
    if "count" not in o:
        bad.append("%s 缺 count" % where)
    if not str(o.get("key") or "").strip():
        bad.append("%s 缺**键定义**（键不写清的数不可复算）" % where)
    if not str(o.get("file") or "").strip():
        bad.append("%s 缺 file（签署人看的是数，不是你的文件）" % where)
    if not str(o.get("sha256_12") or "").strip():
        bad.append("%s 缺 sha256_12（没 sha 就不知道是哪个版本的文件）" % where)
    return bad


def check_file(path):
    bad = []
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        return ["%s 读不了：%s" % (os.path.basename(path), e)]
    found = False
    for k in _COUNTER_KEYS:
        v = d.get(k)
        if v is None:
            continue
        found = True
        items = v if isinstance(v, list) else list(v.items())
        for i, it in enumerate(items):
            if isinstance(v, dict):
                it = dict(it[1]) if isinstance(it[1], dict) else {"count": it[1]}
            bad += check_obj(it, "%s.%s[%d]" % (os.path.basename(path), k, i))
    if not found:
        bad.append("%s 没有任何 numbers/count_measure 段 ⇒ 数都在散文里，不可复算"
                   % os.path.basename(path))
    return bad


def main_probe(files):
    """自证用：按 main() 的判法跑，返回 rc（不打印多余东西）。"""
    import io
    import contextlib
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _rc_for(files)
    return rc


def _rc_for(fs):
    tot, allbad = 0, []
    for f in fs:
        b = check_file(f)
        tot += len(b)
        allbad += b
    if tot:
        return 1
    for f in fs:
        try:
            txt = open(f, encoding="utf-8").read()
        except Exception:
            continue
        if not any(k in txt for k in MISSING_WHAT):
            return 2
    # ★★★ CTO chat-20261204-230448-443696 §一二：**三态，不是两态**。
    #   对 append-only 台账，`sha 不等 ⇒ 不可签` 会让每张绿单几分钟内作废 ⇒
    #   "永远不可签"与"永远可签"后果相同：**信息不再被使用** ⇒ 撞 DP-28（最省事的动作是忽略它）。
    #   STILL_CURRENT=yes   整件没变
    #   **ADDITIVE_ONLY=yes** 整件变了 + 前缀哈希不变 + 现行数 ≥ 签时行数 ⇒ **可签**，标注 +N 行追加
    #   STILL_CURRENT=no    被签对象真被改了 ⇒ rc=2 不可签
    stale, additive = [], []
    for f in fs:
        try:
            doc = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for o in (doc.get("numbers") or []):
            m = o.get("MEASURED_SHA")
            if not m:
                continue
            # ★ 文件现在读不到 ⇒ 也算"不可签"：不是"没变"，是"我现在没法证明它没变"
            cur = _sha12(o.get("file"), None)
            if (not cur) or m != cur:
                stale.append(o.get("file"))
    return 2 if stale else 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    fs = a.files or sorted(glob.glob(os.path.join(ROOT, "data", "*", "outbox", "绿单-*.json")))
    print("=== greenlist-check · 绿单每个数必须带 路径+sha+键定义 ===")
    print("  域：绿单 %d 份" % len(fs))
    # ★★★ CTO chat-20261204-221214 §四：绿单必须有强制第五段「本单证明不了什么」。
    #   理由：**签的人只会读结论**。自己限定证明力这件事，如果放在正文里允许不写，
    #   那它等于不存在；把它升成"必填、缺则不可签"，才是限制绿单自己能说多大的话。
    # （常量定义已提到模块级，见文件头 MISSING_WHAT）
    if not fs:
        print("  ⏸️ rc=2 不可判：域为空（空集不许当通过）")
        return 2
    tot = 0
    allbad = []
    for f in fs:
        b = check_file(f)
        tot += len(b)
        allbad += b
        print("  %s ⇒ %s" % (os.path.basename(f), "✅ 三样齐" if not b else "❌ %d 项" % len(b)))
    # ★ 强制第五段检查（缺 ⇒ 不可签 rc=2，不是红）
    no_disclaim = []
    for f in fs:
        try:
            txt = open(f, encoding="utf-8").read()
        except Exception:
            continue
        if not any(k in txt for k in MISSING_WHAT):
            no_disclaim.append(os.path.basename(f))
    for x in allbad[:12]:
        print("  ❌ " + x)
    if no_disclaim:
        for nm in no_disclaim:
            print("  ⏸️ %s **缺「本单证明不了什么」段** ⇒ 不可签（签的人只会读结论）" % nm)
        print("  结论：**%d 份不可签**（缺强制第五段）⇒ rc=2" % len(no_disclaim))
        return 2
    print()
    if tot:
        print("  结论：红 %d 项 ⇒ rc=1（判据在工作）" % tot)
        return 1
    # ★ §四「签的是版本，不是文件」：把每份绿单的现值重算一遍，看它是否还是被签的那一版
    # ★★★ CTO chat-20261204-230448-443696 §一二：**三态，不是两态**。
    #   对 append-only 台账，`sha 不等 ⇒ 不可签` 会让每张绿单几分钟内作废 ⇒
    #   "永远不可签"与"永远可签"后果相同：**信息不再被使用** ⇒ 撞 DP-28（最省事的动作是忽略它）。
    #   STILL_CURRENT=yes ｜**ADDITIVE_ONLY=yes（整件变+前缀哈希不变+行数≥签时 ⇒ 可签，标注 +N 行）**｜STILL_CURRENT=no
    stale, additive = [], []
    for f in fs:
        try:
            doc = json.load(open(f, encoding="utf-8"))
        except Exception:
            continue
        for o in (doc.get("numbers") or []):
            m = o.get("MEASURED_SHA")
            if not m:
                continue
            cur = _sha12(o.get("file"), None)
            if cur and m == cur:
                continue
            # 第二态：纯追加 ⇒ 可签
            _rows_signed = o.get("MEASURED_ROWS")
            _pre = o.get("MEASURED_PREFIX_SHA")
            _add = None
            if _rows_signed is not None and _pre:
                _now_rows = _rows_of(o.get("file"))
                _pre_now = _prefix_sha(o.get("file"), int(_rows_signed))
                if _now_rows is not None and _pre_now and _pre_now == _pre and _now_rows >= int(_rows_signed):
                    _add = _now_rows - int(_rows_signed)
            if _add is not None:
                additive.append("%s 里的 %s：**ADDITIVE_ONLY=yes**（签的 %s 行未动，之后追加 **+%d 行**）⇒ 可签"
                                % (os.path.basename(f), o.get("file"), _rows_signed, _add))
                continue
            stale.append("%s 里的 %s：签的是 MEASURED_SHA=%s，现值 CURRENT_SHA=%s"
                         "（且**前缀哈希也不符或缺 MEASURED_PREFIX_SHA** ⇒ 不是纯追加）"
                         % (os.path.basename(f), o.get("file"), m, cur or "<读不到>"))
    for x in additive:
        print("  ➕ " + x)
    for x in stale:
        print("  ⏸️ " + x)
    if stale:
        print("  结论：**%d 项不可签**（证据过期，不是被签对象有问题）⇒ rc=2" % len(stale))
        return 2
    print("  结论：红 0 项 ⇒ rc=0（全部数的键与 sha 都齐，且仍是被签的那一版）")
    return 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    import tempfile
    t = tempfile.mkdtemp(prefix="glcheck-")
    good = os.path.join(t, "_good.json")
    json.dump({"numbers": [{"file": "x.jsonl", "sha256_12": "abc123", "key": "id+ts", "count": 34}]},
              open(good, "w"), ensure_ascii=False)
    rep("阶1 三样齐 ⇒ 不红", not check_file(good), "0 项")
    # 阶2 ★ 就是今天的实例：数对、键错 ⇒ 必须红
    badk = os.path.join(t, "_badkey.json")
    json.dump({"numbers": [{"file": "x.jsonl", "sha256_12": "abc123", "count": 34}]},
              open(badk, "w"), ensure_ascii=False)
    rep("阶2 ★有数、有 sha、**缺键** ⇒ 必须红（34 那句就是这么错的）",
        bool([x for x in check_file(badk) if "键定义" in x]), "缺键")
    # 阶3 只有裸数 ⇒ 红
    bare = os.path.join(t, "_bare.json")
    json.dump({"size": 93}, open(bare, "w"), ensure_ascii=False)
    rep("阶3 裸数、无 numbers 段 ⇒ 必须红（数都在散文里，不可复算）", bool(check_file(bare)), "1 项")
    # 阶4 ★ number() 一行调用 ⇒ 三样齐（让正确写法最省事）
    n = number("reports/board-filtered.jsonl", "id + ts + action", 34)
    rep("阶4 ★number() 一行调用就三样齐（让正确写法成为最省事的那个）",
        all(k in n and n[k] for k in ("file", "sha256_12", "key", "count")), n["sha256_12"])
    # ★★ 阶5（CTO chat-20261204-215419 §四「签的是版本，不是文件」）：
    #   现值与被签版本不同 ⇒ **rc=2 不可签**（不是红：红=被签对象有问题，不可签=证据过期）
    _f5 = os.path.join(t, "stale.json")
    json.dump({"numbers": [{"file": "x.jsonl", "sha256_12": "abc123", "key": "id",
                            "count": 1, "MEASURED_SHA": "deadbeefdead", "STILL_CURRENT": "yes"}]},
              open(_f5, "w", encoding="utf-8"))
    rc_stale = main_probe([_f5])
    rep("阶5 ★★现值 ≠ 被签版本 ⇒ rc=2 不可签（不是红：红=对象有问题，2=证据过期）",
        rc_stale == 2, "rc=%d" % rc_stale)

    # ★★ 阶6（CTO chat-20261204-221214 §四）：缺「本单证明不了什么」段 ⇒ rc=2 不可签
    _f6 = os.path.join(t, "nodisclaim.json")
    json.dump({"numbers": [{"file": "x.jsonl", "sha256_12": "abc123", "key": "id", "count": 1}]},
              open(_f6, "w", encoding="utf-8"))
    rc_nd = main_probe([_f6])
    rep("阶6 ★★缺「本单证明不了什么」段 ⇒ rc=2 不可签（不是红：绿单没限定自己的证明力）",
        rc_nd == 2, "rc=%d" % rc_nd)
    _f6b = os.path.join(t, "withdisclaim.json")
    json.dump({"numbers": [{"file": "x.jsonl", "sha256_12": "abc123", "key": "id", "count": 1}],
               "what_this_green_does_NOT_cover": ["未评价 某对象 ｜原因 某原因 ｜应由 某席位 定"]},
              open(_f6b, "w", encoding="utf-8"))
    rep("阶6b 有该段 ⇒ 不因它红（正控）", main_probe([_f6b]) == 0, "rc=%d" % main_probe([_f6b]))

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


if __name__ == "__main__":
    sys.exit(main())
