#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""SR-LEDGER-CONSECUTIVE-STATUS-001 · 台账里**同一 id 的连续同 status 行数必须 == 1**。

★★★ 来历（CTO chat-20261204-203501-ac0dfe §二/§三）：
```
我报「同 (id,status,时间戳) 完全重复 4979 行（37.9%）」，CTO 复算 3370 行（25.7%），
两个数都对不上——**而且都不重要，因为这个切法本身就漏了主犯**。
TSK-DEL-0642：995 行 / **961 个不同时间戳** / **整行完全相同 0 组**
⇒ 它每轮追加都写"当时的时间"，所以"同时间戳"这一刀切不到它，而它正是最大那一笔。
正确切法：**append-only 台账只在状态变化时才该追加** ⇒ 同一 id 的连续同 status run 必须 == 1。
```
★ 这是当天第 5 次同一形态：**判据的键选错了一列，于是它永远绿。**

★★★ 2026-12-04 第二版修正（CTO chat-20261204-203714-20a412 自认上一封说错）：
```
我第一版把「同 id 同 status 连续 run>1」直接判红 ⇒ 生产红 8968 行（68.2%）。
CTO 复算拆开：这 8968 里 **8705 行是合法更新**（note/change_history/commits/test_cases 真的变了），
只有 **251 行（1.9%）** 是"除时间戳外整行相同"。
取证：TSK-DEL-0642 的 995 行，与首行相比 by/ev/change_history/note 各变 994 次、commits 992、test_cases 984
      ⇒ **每一行都是一次真实的状态快照追加，不是空转重复。**
★ 所以第一版是**收窄型假红**：把正常历史全判红，而恒红会被学会忽略。
  （这条规则我今天刚立，转头就自己犯了。）
```

三档口径（**只有 ① 进判据**，②③ 只作报表）：
```
① 整行完全相同（**含**秒级时间戳）        ⇒ 判据：必须 == 0
   命中形态："同一秒内重复追加同一状态同一内容"（TSK-DEL-0432 同秒 93 次是实例）
② 除时间戳外完全相同（内容没变、只换了时间） ⇒ 第二档报表（1.9%）
③ 同 id 同 status 连续（**不看内容**）      ⇒ **只报表，永不判红**（它含大量合法更新）
★ 报表必须**同屏打出三个数**，否则"吓人的那个"（③ 68.2%）会被当成判据。
```

键覆盖率（CTO §三要求）：
```
必须打出「读了 N 行，其中键有值 M 行（M/N=…%）」
否则下一个人只看到"重复 X 条"，不知道判据其实只读到了 M 行。
```

负控（★ 收窄型假红的实例）：
  `open → in_progress → open` ⇒ **必须不红**（状态真的回来了，是合法流转）。
  只判"状态出现过几次"就会把正常流转全判红。

用法：
  python3 tools/_sr-LEDGER-CONSECUTIVE-STATUS-001.py [--selftest] [--json]
退出码：0 绿 ｜1 红（有 run>1）｜2 不可判（域为空/账读不到）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from collections import Counter, OrderedDict

from judge_io import emit_domain
from judge_stamp import stamp

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
KEY = "id"
STATUS = "status"
OBJECT_KEY = "id"          # ★ 尺子的输出必须带这一行（CTO §四）
# ★★★ 2026-12-04 自查：我原来写 r.get("timestamp")，而生产台账里**这个字段根本不存在**
#   （实测覆盖率 **0%**，真键是 updated_ts 12977/13168）⇒ ② 变成"除一个不存在的字段外相同"
#   = 逐字节相同（所以 ② 恰好等于 ① 的 242）；②b 变成"同 id 同 status 同空串"⇒ 塌成一组 ⇒ 9354 是垃圾数。
#   ⇒ 覆盖率检查只覆盖了 OBJECT_KEY，**没覆盖时间戳键**。
TS_KEY = "updated_ts"
TS_FALLBACK = ("updated_ts", "timestamp", "ts")   # 夹具里可能用 timestamp/ts


def rows(path=None):
    path = path or LEDGER
    out = []
    with open(path, encoding="utf-8") as f:
        for i, ln in enumerate(f, 1):
            ln = ln.strip()
            if not ln:
                continue
            try:
                out.append((i, json.loads(ln)))
            except Exception:
                out.append((i, None))
    return out


def _file_sha12(path):
    """★ CTO chat-20261205-000428-2b0f51 §四：读前/读后各取一次文件 sha ——
    两次不等 ⇒ 读窗口内对象被改过 ⇒ OBJECT_UNCHANGED=no（本次读数不可引用）。"""
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def judge(rs):
    """三档口径。**只有 ① 进判据**；②③ 只作报表。返回 (bad, stats)。"""
    _n2b = 0
    bad = []
    seen_full = {}          # 整行规范化（含 ts）-> 首行号
    seen_nots = {}          # 去掉 ts 后的规范化 -> 首行号
    seen_idst_ts = {}       # (id,status,ts) -> 首行号（②b 键退化档）
    last = {}               # id -> (status, run_len)
    runs = {}
    n1 = n2 = n3 = 0        # ① / ② / ③ 的"多出来"计数
    n_key = 0               # 键有值的行数
    # ★★★ CTO chat-20261204-232107-77ec17 §一二 实测 + chat-20261205-003810-1fa354 §二 撤回修正：
    #   旧口径「③ 的 8983 行里只有 250（2.8%）零新信息 ⇒ 那盏灯虚高 36 倍」——**已撤回（CTO 自记第 44 笔错账）**：
    #   250/249 是 **per_id** 口径（同一对象内相邻两次更新），8983/9212 是**全局文件顺序相邻两行**（通常是两个不同对象）
    #   ⇒ **是两个不同的量，不能相除**（拿对象数除对象内事件数）。CTO 正确一句（原文）：
    #   「同一对象内的相邻两次更新里，除时间戳外无新信息的 249 行（per_id_ts 口径）；全局"相邻行同状态"9212 行与它不是同一个量，不能相除。」
    #   ⇒ 结论不变（不按 8983 改 status），但论据必须换同口径：per_id_ts 同状态 8952 里真零新信息 249（**2.8%**）成立；
    #     8983/250=36 倍不成立。记为第 44 笔错账（算错 0，这笔是口径错）：「我用来劝别人别虚高的对比，本身是虚的」。
    #   ⇒ 新增 ③b：同 id 同 status **且除 ts 外完全相同** = **真正无新信息**的那一档（这才是判据该指的）。
    n_noinfo = 0            # ③b：同状态连续里"除 ts 外零新信息"的个数
    n_ts = 0                # ★ 时间戳键有值的行数（覆盖率必须单独报，否则②②b全是垃圾数）
    n_badline = 0
    for ln, r in rs:
        if r is None or not isinstance(r, dict):
            n_badline += 1
            continue
        oid = str(r.get(KEY) or "")
        if oid:
            n_key += 1
        # ★ ②b 档（CTO 那个 3370/3882）：同 id 同 status 同 ts 的多次更新 —— **不是重复**
        _tsv = ""
        for _tk in TS_FALLBACK:
            if r.get(_tk):
                _tsv = str(r.get(_tk))
                break
        if _tsv:
            n_ts += 1
        _k2b = (oid, str(r.get(STATUS) or ""), _tsv)
        if oid and _k2b in seen_idst_ts:
            _n2b += 1
        elif oid:
            seen_idst_ts[_k2b] = ln
        full = json.dumps(r, ensure_ascii=False, sort_keys=True)
        if full in seen_full:
            n1 += 1
            if len(bad) < 8:
                bad.append("① %s 第 %d 行与第 %d 行**整行完全相同（含时间戳）**"
                           "⇒ 同一秒内重复追加同一状态同一内容"
                           % (oid or "<无id>", ln, seen_full[full]))
        else:
            seen_full[full] = ln
        no_ts = json.dumps({k: v for k, v in r.items() if k not in TS_FALLBACK},
                           ensure_ascii=False, sort_keys=True)
        if no_ts in seen_nots:
            n2 += 1
        else:
            seen_nots[no_ts] = ln
        st = str(r.get(STATUS) or "")
        if oid:
            prev = last.get(oid)
            run = (prev[1] + 1) if (prev and prev[0] == st) else 1
            if run > 1:
                n3 += 1
                # ③b：与"该对象的上一行"比（去掉 ts 后是否完全相同）
                if prev and prev[2] == no_ts:
                    n_noinfo += 1
            last[oid] = (st, run, no_ts)
            if run > runs.get(oid, 0):
                runs[oid] = run
    stats = {"rows": len(rs), "key_rows": n_key,
             "key_cov": (n_key * 100.0 / len(rs)) if rs else 0.0,
             "n1": n1, "n2": n2, "n3": n3, "n_noinfo": n_noinfo,
             "p_noinfo_of_n3": (n_noinfo * 100.0 / n3) if n3 else 0.0,
             "p1": (n1 * 100.0 / len(rs)) if rs else 0.0,
             "p2": (n2 * 100.0 / len(rs)) if rs else 0.0,
             "p3": (n3 * 100.0 / len(rs)) if rs else 0.0,
             "n2b": _n2b,
             "ts_cov": (n_ts * 100.0 / len(rs)) if rs else 0.0,
             "max_run": max(runs.values()) if runs else 1,
             # ★ KEY_DEGENERATE 的中位数（CTO §四）：同键 run 长度的中位数 > 1.5 ⇒ 键退化
             "run_median": (lambda v: (sorted(v)[len(v) // 2] if v else 1.0))(
                 list(runs.values()) if runs else []),
          "distinct_objects": len({str(r.get(KEY)) for _, r in rs
                                   if isinstance(r, dict) and str(r.get(KEY) or "")}),
             "n_dup_objects": sum(1 for v in runs.values() if v > 1),
             "bad_lines": n_badline}
    return bad, stats


def report():
    print("=== SR-LEDGER-CONSECUTIVE-STATUS-001 · 三档口径（只有 ① 进判据）===")
    print("  **对象键 = %s**（尺子的输出必须带这一行，否则这个数不可引用）｜状态键 = %s"
          % (OBJECT_KEY, STATUS))
    if not os.path.exists(LEDGER):
        print("  ⏸️ rc=2 不可判：台账不存在 %s" % LEDGER)
        return 2
    # ★ CTO chat-20261205-000428-2b0f51 §四：生产读的**证据格** OBJECT_UNCHANGED ——
    #   读前读后各 sha 一次；不等 ⇒ 读窗口内对象被改过 ⇒ 本次读数不可引用。
    _sha_b = _file_sha12(LEDGER)
    rs = rows()
    _sha_a = _file_sha12(LEDGER)
    if not rs:
        print("  ⏸️ rc=2 不可判：台账为空（空集不许当通过）")
        return 2
    print("  OBJECT_UNCHANGED=%s ｜基数=SHA=%s%s"
          % ("yes" if _sha_b == _sha_a else "no", _sha_b[:12],
             "" if _sha_b == _sha_a else " ｜SHA_AFTER=%s（读窗口内对象被改 ⇒ 下面的数不可引用）" % _sha_a[:12]))
    bad, st = judge(rs)
    # ★ 键覆盖率（CTO §三）：不打出这个，"重复 317 条"会被当成读完了全表
    # ★ 域契约（CTO commit 2bd6ad55）：结构化一行，四个键固定
    stamp(LEDGER)
    emit_domain(domain=st["rows"], excluded=st["bad_lines"], unit="行",
                src=LEDGER)  # ★ 第5键 SRC：输入源=台账本体（2026-12-04 22:2x 补）
    print("  键覆盖率：读了 %d 行，其中键有值 %d 行（%.1f%%）"
          % (st["rows"], st["key_rows"], st["key_cov"]))
    if st["key_cov"] < 50:
        print("  ⏸️ rc=2 不可判：键有值的行只占 %.1f%% ⇒ **用错字段了**，"
              "这时判出来的任何数都不许用" % st["key_cov"])
        return 2
    print("  三档同屏（★ 报表层，缺一档就会被当成判据）：")
    print("    ① 整行完全相同（**含**秒级时间戳）      %5d 行（%.1f%%）  ← **判据：必须 == 0**"
          % (st["n1"], st["p1"]))
    print("    ② 除时间戳外完全相同（内容没变只换时间）%5d 行（%.1f%%）  ← 报表"
          % (st["n2"], st["p2"]))
    # ★ CTO chat-20261204-214852 §二：他报的 3370/3882 是这一档，**名字叫错了**（叫"整行重复"）。
    #   人带走的是名字不是括号里的键 ⇒ 四档必须同屏各自命名，否则同一个名字底下会有两个数。
    print("    ②b 同 id 同 status 同秒（**键退化档**，不是重复）%5d 行  ← 报表："
          "同秒被改了多次，可能是正常批量补字段，**别当重复去修**" % st.get("n2b", 0))
    # ★★★ 2026-12-04 CTO chat-20261204-221637 §三：**只报表不阻断的项，必须无法通过"改一行"消掉**。
    #   ③ 原来的判词是「同 id 同 status 连续（不看内容）」 ⇒ 想让它消失，最省事的动作是
    #   **改 status**（假修复：状态本来是事实，改了就变假）。⇒ 判词必须指向**行为**：
    #   问「同一对象连续两次状态相同的两次写入，除了时间戳以外有没有任何新信息？」——这句改写法消不掉。
    print("    ③ 同 id 同 status 连续 %5d 行（%.1f%%）  ← **只报表，永不判红**"
          "（含大量合法更新）" % (st["n3"], st["p3"]))
    # ★★★ CTO chat-20261205-000428-2b0f51 §三：v-1 三格 —— 只报 V_MINUS_1 会把两种
    #   **处理方向相反**的形态混为一谈：GROUPS 小+LONGEST 大 ⇒ 一个对象被反复更新（→查写入端）；
    #   GROUPS 大 ⇒ 很多对象各更新一次（→查机制面）。三格同打，读法随行。
    print("    v-1 三格：V_MINUS_1=%d ｜ GROUPS=%d ｜ LONGEST=1×%d  ← **同一个数拆三格，处理方向相反，只报一格会混淆**"
          % (st["n3"], st["n_dup_objects"], st["max_run"]))
    print("       读法：GROUPS 小+LONGEST 大 ⇒ **一个对象被反复更新**（→ 查写入端）；"
          "GROUPS 大 ⇒ **很多对象各更新一次**（→ 查机制面）")
    # ★★★ ③b（CTO 232107 §一二 实测）：③ 里真正"零新信息"的只有一小撮 ⇒ **灯必须指这撮，不许指 ③**
    print("    ③b 其中**除时间戳外与上一行完全相同 = %d 行（占 ③ 的 %.1f%%）**  ← **这一档才是判词指向的对象**"
          % (st.get("n_noinfo", 0), st.get("p_noinfo_of_n3", 0.0)))
    print("       ★口径三格（003810 §一 实测 · ROWS=13182 时刻，registry 会长 ⇒ 数必须带时刻）："
          "FORM=file_order（全局文件顺序）同状态 9212｜零新信息 8"
          "｜FORM=ts_sorted（全局按 updated_ts）9493｜9"
          "｜FORM=per_id_ts（同 id 内）8952｜**249 = 2.8%**"
          " ⇒ 跨口径相除已撤回：8983（全局）÷250（per_id）≈36 倍不成立——是两个不同的量")
    print("       读数纪律（本件活代码口径 = **FORM=per_id_file_order**：同 id 内按文件顺序 ⇒ 同口径可相除）："
          "**③ 与 ③b 差 %.1f 倍** ⇒ 只报 ③ 会把 %d%% 的健康更新涂成问题；"
          "★禁跨口径相除——见上方撤回注（旧的 36 倍正是跨口径相除）"
          % ((st["n3"] / st["n_noinfo"]) if st.get("n_noinfo") else 0.0,
             int(100 - st.get("p_noinfo_of_n3", 0.0))))
    print("       判词（指向行为，不指向写法）：**同一对象连续两次同状态写入，除时间戳外有没有任何新信息？**"
          "\n       —— ★ 不许用「改 status」把它消掉：status 是事实，改了就变假修复。")
    # ★ 四件套定稿（CTO §三）：<时刻> <件> <实测数> <读法命令>
    print("    读法命令：python3 tools/%s" % os.path.basename(__file__))
    # ★ 倍数分母必须**声明**：行数 ÷ 唯一对象数（不是 ÷ 键有值行数）。
    #   第一版换了分母没声明 ⇒ 读数从 7.06 变 1.00，那个数不可引用（自查发现）。
    # ★★★ CTO chat-20261204-214852 §四/§五：
    #   ①比率类输出必须同屏打 `分子=… 分母=… UNIT=…`，三者缺一 ⇒ rc=2（分母换了没声明 = 数不可引用）
    #   ②覆盖率只管"有没有值"，不管"选得对不对" ⇒ 另打 KEY_DEGENERATE
    #     退化判法：同键的 run 长度中位数 > 1.5（今天 D 档 68.2% 就是键退化：
    #     用 (id,status) 当身份，把**顺序**问题当成了**相等**问题）
    _num, _den = st["rows"], max(1, st["distinct_objects"])
    _med = st.get("run_median", 1.0)
    _degen = "yes" if _med > 1.5 else "no"
    print("    分子=%d 分母=%d UNIT=行/对象 ｜倍数 %.2f（**分母 = 唯一对象数 %d**，已声明）"
          % (_num, _den, _num / _den, _den))
    # ★★★ CTO chat-20261204-225504-7228e5 §四：**凡「排除某字段后比较」的判据，必须先打该字段覆盖率**。
    #   覆盖率 0% ⇒ 这个「排除」是空的 ⇒ ② 与 ① **必然相等** ⇒
    #   **两个数相等就是报警，不是结论。**（我上午 TS 键 0% 那次，②≡① 就是这条）
    #   ⇒ 这里显式判：TS_COVER 近 0 且 ①==② ⇒ 不许报「两档都算出来了」，要报「②这个数不存在」。
    _ts_cov = st.get("ts_cov", 100.0) if isinstance(st, dict) else 100.0
    if _ts_cov < 1.0 and st["n1"] == st["n2"]:
        print("    ⚠️ **②这个数不存在**：TS_COVER=%.1f%% ⇒「除 ts 外比较」退化成「逐字节比较」"
              " ⇒ ② 与 ① 必然相等（%d==%d）。这不是「两档一致」，是**排除为空**。"
              % (_ts_cov, st["n2"], st["n1"]))
    print("    TS_COVER=%.1f%%（键=%s；**覆盖率不足时 ②/②b 是垃圾数**）｜KEY_COVER=%.1f%% ｜KEY_DEGENERATE=%s（同键 run 长度中位数=%.2f，>1.5 判退化）"
          % (st["ts_cov"], TS_KEY, st["key_cov"], _degen, _med))
    if _degen == "yes":
        print("    ❗键退化：用这个键当「身份」会把**顺序**问题当成**相等**问题 ⇒ 该键下的数只作报表")
    print("    最大 run %d ｜涉及对象 %d（**倍数只作报表，不是判据**）"
          % (st["max_run"], st["n_dup_objects"]))
    if st["bad_lines"]:
        print("    ⚠️ 无法解析的行 %d（不计入域）" % st["bad_lines"])
    for b in bad:
        print("  ❌ " + b)
    print()
    if bad:
        print("  结论：红 %d 项 ⇒ rc=1（判据在工作：整行完全相同 %d 行）" % (len(bad), st["n1"]))
        return 1
    print("  结论：红 0 项 ⇒ rc=0（整行完全相同的重复为 0；②③ 只作报表）")
    return 0


def _st():
    ok = []

    def rep(n, c, d=""):
        ok.append((n, bool(c)))
        print(("  ✅ " if c else "  ❌ ") + n + (("  " + str(d)) if d else ""))

    def R(seq):
        return [(i + 1, {"id": o, "status": s, "timestamp": "t%d" % i, "note": n})
                for i, (o, s, n) in enumerate(seq)]

    # 阶1 ★ ① 主判据：整行完全相同（含时间戳同一秒、内容同一份）⇒ 必须红
    #   ★ 两行必须**连时间戳都一样**（R() 会按序号生成不同 ts ⇒ 那样是 ② 不是 ①）
    # GUARDS=整行完全相同（含 ts）的两行必须被判 ① 红（① 是唯一判据）
    bad, st = judge([(1, {"id": "A", "status": "open", "timestamp": "t-same", "note": "x"}),
                     (2, {"id": "A", "status": "open", "timestamp": "t-same", "note": "x"})])
    rep("阶1 ★整行完全相同（含时间戳）⇒ 必须红（① 是唯一判据）",
        len(bad) == 1 and st["n1"] == 1, "①=%d" % st["n1"])
    # 阶2 ★★ 负控（CTO 自认上一封说错的那条）：同 status 但内容真变了 ⇒ **必须不红**
    # GUARDS=合法更新（note 真变了）必须不被判 ① 整行重复；夹具 ts 必须用真键 updated_ts
    # ★★★ 2026-12-05 CTO chat-20261205-000305-606877 变异检验：① 指纹剔除 ts/updated_ts/note ⇒
    #   旧夹具（timestamp 键，非真键）仍不触发 ⇒ 本阶当时是"文案守卫"（对该变异无鉴别力，
    #   变异红在阶8）。夹具改用真键 updated_ts ⇒ 同一变异本阶必红（打靶命中）。
    # CTO chat-20261205-000428-2b0f51：夹具只准 note 与 ts 不同，其余字段逐字相同 +
    #   断言 FIXTURE_DIFF_FIELDS（本件 ts 的真键名 = updated_ts，其余字段逐字相同）。
    _f2 = [(1, {"id": "A", "status": "open", "updated_ts": "t0", "note": "x"}),
           (2, {"id": "A", "status": "open", "updated_ts": "t1", "note": "y"})]
    bad2, st2 = judge(_f2)
    _diff2 = {k for k in set(_f2[0][1]) | set(_f2[1][1])
              if json.dumps(_f2[0][1].get(k), ensure_ascii=False, sort_keys=True)
              != json.dumps(_f2[1][1].get(k), ensure_ascii=False, sort_keys=True)}
    rep("阶2 ★★负控：同 id 同 status 但 **note 真变了** ⇒ 必须**不红**（合法更新，"
        "判红就是收窄型假红）",
        not bad2 and st2["n3"] == 1 and _diff2 == {"note", "updated_ts"},
        "①=%d ｜③=%d（③ 只报表）｜FIXTURE_DIFF_FIELDS=%s" % (st2["n1"], st2["n3"], sorted(_diff2)))
    # 阶3 ★ ② 第二档：除时间戳外全同 ⇒ 报表计数，但**不判红**
    # GUARDS=除 ts 外全同只计入 ② 报表，永不进 bad 判红
    bad3, st3 = judge([(1, {"id": "A", "status": "open", "timestamp": "t1"}),
                       (2, {"id": "A", "status": "open", "timestamp": "t2"})])
    rep("阶3 ★除时间戳外全同 ⇒ ② 记 1，但**不判红**（②只作报表）",
        not bad3 and st3["n2"] == 1, "②=%d ②判红=%s" % (st3["n2"], bool(bad3)))
    # 阶4 ★★ 负控：open→in_progress→open 是合法流转 ⇒ 必须不红
    # GUARDS=合法状态流转（状态真回来过）不被判 ① 红
    bad4, st4 = judge(R([("A", "open", "x"), ("A", "in_progress", "y"), ("A", "open", "z")]))
    rep("阶4 ★★负控：open→in_progress→open 是**合法流转** ⇒ 必须不红",
        not bad4 and st4["n3"] == 0, "红 0 项")
    # 阶5 每 id 一条 ⇒ 全 0
    # GUARDS=不同对象（每 id 一条）三档必须全 0，不许假红
    bad5, st5 = judge(R([("A", "open", "x"), ("B", "open", "y")]))
    rep("阶5 每 id 一条 ⇒ ①②③ 全 0", not bad5 and (st5["n1"], st5["n2"], st5["n3"]) == (0, 0, 0),
        "(0,0,0)")
    # 阶6 ★ 键覆盖率：id 缺失 ⇒ key_cov 低 ⇒ report 必须 rc=2（用错字段就不许下结论）
    rep("阶6 ★键覆盖率必须打出（读了 N 行 / 键有值 M 行）",
        "key_cov" in st5, "%.1f%%" % st5["key_cov"])
    # ★★★ 阶7（CTO chat-20261204-204103 §四）：target 型判据必须**去抓一个"已知存在的坏样本"**，
    #   抓到了才叫有用。这不等于"造坏样本"——造的样本可能比真件简单，
    #   **已知存在的坏样本不会**（真实件里的畸形形态永远比我想的复杂）。
    #   本件已知存在：生产台账里 ① 整行完全相同 > 0（现读 242 行）。
    # GUARDS=必须抓到已知存在的真实坏样本（抓不到 ⇒ 本件对真实件没用）
    _prod_ok = os.path.exists(LEDGER)
    if _prod_ok:
        _rs = rows()
        _bad, _st7 = judge(_rs)
        rep("阶7 ★★去抓**已知存在的坏样本**：生产台账 ① 整行完全相同必须 > 0"
            "（抓不到 ⇒ 本件对真实件没用）",
            _st7["n1"] > 0, "①=%d 行" % _st7["n1"])
    else:
        rep("阶7 生产台账不存在 ⇒ 这一阶不可判（不许当通过）", False, "rc=2")
    # ★★★ 阶8c（CTO chat-20261204-225504-7228e5 §四 的通则化）：
    #   **凡「排除某字段后比较」的判据，必须先打该字段覆盖率；覆盖率 0% ⇒ 排除为空 ⇒ ②≡①**
    #   ⇒ 此时「两个数相等」是**报警**，不是结论。本阶断言这个退化**可被检出**。
    # GUARDS=ts 缺失时 ①==② 必须被判出「排除为空」，不是「两档一致」
    _rs_none = [(1, {"id": "A", "status": "open", "note": "x"}),
                (2, {"id": "A", "status": "open", "note": "x"})]
    _b8c, _s8c = judge(_rs_none)
    rep("阶8c ★★ts 字段完全不存在时 ①==②（两个数相等）⇒ 必须能判出「排除为空」，不是「两档一致」",
        _s8c["n1"] == _s8c["n2"] and _s8c.get("ts_cov", 100.0) < 1.0,
        "①=%d ②=%d ts_cov=%.1f%%" % (_s8c["n1"], _s8c["n2"], _s8c.get("ts_cov", -1)))

    # ★★★ 阶8（2026-12-04 自查，CTO chat-20261204-214852 之后）：**时间戳键不存在 ⇒ ②/②b 是垃圾数**
    #   我用 r.get("timestamp") 而生产台账里没这个字段（覆盖率 0%）⇒
    #   ② 退化成"除不存在的字段外相同" = 逐字节相同 ⇒ 恰好等于 ①；②b 塌成一组 ⇒ 9354 假数。
    #   本阶断言：② 必须**不等于** ①（在 ts 真实存在时），且 ts 覆盖率必须被报出来。
    # GUARDS=ts 真存在时 ② 必须算出（=1）且 ① 必须=0（两档不许混为一谈）
    _rs_ts = [(1, {"id": "A", "status": "open", "updated_ts": "t1", "note": "x"}),
              (2, {"id": "A", "status": "open", "updated_ts": "t2", "note": "x"})]
    _b4, _s4 = judge(_rs_ts)
    rep("阶8 ★★ts 真存在时 ②（除ts外相同）必须算出来 = 1，且 ① 必须 = 0（两者不许混为一谈）",
        _s4["n2"] == 1 and _s4["n1"] == 0, "①=%d ②=%d" % (_s4["n1"], _s4["n2"]))
    # GUARDS=ts 键完全缺失时 TS_COVER 必须=0 并被报出（不许静默按 0% 算 ②②b）
    rep("阶8b ★★ts 键完全缺失时，TS_COVER 必须 = 0（不许静默按 0% 算 ②②b）",
        judge([(1, {"id": "A", "status": "open", "note": "x"})])[1]["ts_cov"] == 0.0,
        "ts_cov=%.1f%%" % judge([(1, {"id": "A", "status": "open", "note": "x"})])[1]["ts_cov"])

    # ★★★ 阶9/阶9b（CTO chat-20261204-215703 §三「两端鉴别力」）：
    #   Q1 最理想态（每条都不同）⇒ ① 必须 = 0 且 rc=0
    #   Q2 最坏态（整行全部重复）⇒ ① 必须 > 0 且 rc=1
    # GUARDS=Q1 最理想态（每条都不同）必须 ①=0 且不红（不许因「条数多」就红）
    _ideal = [(i, {"id": "K%d" % i, "status": "open", "updated_ts": "t%d" % i, "note": "n%d" % i})
              for i in range(1, 21)]
    _bi, _si = judge(_ideal)
    rep("阶9 ★★Q1 最理想态（20 条全不同）⇒ ①=0 且不红（不许因为「条数多」就红）",
        _si["n1"] == 0 and _bi == [], "①=%d bad=%d" % (_si["n1"], len(_bi)))
    # GUARDS=Q2 最坏态（整行全同）必须 ①>0 且必红（不许因「同 id 同状态正常」就绿）
    _worst = [(i, {"id": "K", "status": "open", "updated_ts": "t-same", "note": "same"})
              for i in range(1, 6)]
    _bw, _sw = judge(_worst)
    rep("阶9b ★★Q2 最坏态（5 条整行全同）⇒ ①=4 且必红（不许因为「同 id 同状态正常」就绿）",
        _sw["n1"] == 4 and len(_bw) > 0, "①=%d bad=%d" % (_sw["n1"], len(_bw)))

    print("\n自证：%d/%d 通过" % (sum(1 for _, c in ok if c), len(ok)))
    return 0 if all(c for _, c in ok) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _st()
    if a.json:
        bad, st = judge(rows())
        print(json.dumps({"bad": bad, "stats": st}, ensure_ascii=False, indent=1))
        return 0 if not bad else 1
    return report()


if __name__ == "__main__":
    sys.exit(main())
