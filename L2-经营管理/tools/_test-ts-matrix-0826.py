#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""0826 返工判据 · 时刻比较矩阵 8 格（陈正齐矩阵 + VP 加的两格）

★ VP 2026-11-30T14:41 钉死：
  - **前 6 格全绿是入场券，不是成绩**。合格判据是 **格 7 + 格 8 绿**。
    理由：只测"同格式"样本时，连"一个字没改"的实现也全绿。
  - 三种不合格修法**必须被本矩阵抓住**（B 只改 POLICY 字面量／C 在字符串上剥补冒号／D 特判 08 点）。
    **能通过"同格式全部样本"的修法，恰恰是没做换算的那种修法。**
  - 格 8（无 offset）不许静默按"最早"处理。

本文件不复制判据：直接 import ledger-closure-check 的 `classify_ts`。
"""
import datetime
import importlib.util
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _load():
    p = os.path.join(ROOT, "tools/ledger-closure-check.py")
    spec = importlib.util.spec_from_file_location("lcc", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


m = _load()

# (格号, 原值, 期望桶, 说明)
# ★★★★★ 为什么边界夹具**必须两点、且必须是 policy 值本身与 policy−1s**（VP 2026-12-01T08:44 裁）
#   本席此前"做法对、理由没落盘" ⇒ 按 VP 判据只能记「现象满足、判据未立」：
#   **没写理由的绿，下一次重构会把它改掉，而且没有任何东西会红。**
#   ⇒ 一句话理由：**一个点证明不了边界在哪，三个点证明不了哪一侧是哪一侧。**
#     - 只留 policy 值（13:02:00）⇒ 把判据改成 `>=` 还是 `>` 都绿 ⇒ **无法区分包含与不包含**
#     - 再加 policy+1s ⇒ 仍是"同一侧的两个点"，删除 −1s 那格照样绿
#     - 两点（13:01:59 legacy / 13:02:00 new）是**同时确定"边界的值"与"边界属于哪一侧"的最小集**
#   ★ 因此：删掉 −1s 那格，表面仍全绿，但判据失去判别力 —— 这就是为什么理由必须留在件里。
# ★★★ 期望值依赖 POLICY_SINCE（VP 2026-11-30T19:1x 裁：08:00 是取整、方向错 ⇒ 改 13:02 = a846b5ea 提交时刻）。
#   本文件所有 new/legacy 期望**都是相对这条界算的**；界再变 ⇒ 期望要跟着重算（不是失效，是不许当审定值）。
#   现状：POLICY_SINCE = 2026-11-30T13:02:00+0800（见 ledger-closure-check.py 的 SINCE_EVIDENCE）。
#   ★ 2026-12-01 00:2x：本文件**全部字面量已按 13:02 重锚**（原 08:xx 全部抬到 13:xx；
#     UTC 形态由 00:xx 抬到 05:xx）。重锚是必须的：不重锚则 08:39:35+08:00 < 13:02 ⇒ 全部变 legacy，
#     表现为"矩阵突然全红"，而红的是期望值不是实现。
CELLS = [
    ("格1", "2026-11-30T13:01:59+08:00", "legacy", "policy 前 1 秒"),
    ("格2", "2026-11-30T13:02:00+08:00", "new", "policy 当刻（含等号）"),
    ("格3", "2026-11-30T13:39:35+08:00", "new", "实测受损行 TSK-DEC-0781"),
    ("格4", "2026-11-30T13:59:59+08:00", "new", "那一小时的最后一秒"),
    ("格5", "2026-11-30T14:00:00+08:00", "new", "第二小时起"),
    ("格6a", "2026-11-30T13:01:59+0800", "legacy", "同格1 的 +0800 写法"),
    ("格6b", "2026-11-30T130200+0800", "new", "同格2 的**主用**无冒号写法"),
    ("格6c", "2026-11-30T133935+0800", "new", "同格3 的主用写法"),
    ("格7", "2026-11-30T05:39:35+0000", "new",
     "★同一真实时刻的 UTC 写法（08:39:35+08:00）—— **必须用 00:xx/23:xx**，用 08:xx 会假绿"),
    ("格7b", "2026-11-30T13:39:35+0000", "new",
     "★VP 加：小时位恰好相同 ⇒ 纯靠字符串比较也会『对』，属侥幸，单列一格标出来"),
    ("格8", "2026-11-30T08:39:35", "undecidable",
     "★VP 18:06 F8 裁：无 offset ⇒ **undecidable 第三桶**，既不落 new 也不落 legacy（原期望 new 已废）"),
    ("格8b", "2026-11-30T08:39:35.123456", "undecidable",
     "★台账里 534 行的主用格式（微秒无时区）⇒ 同样不可判，不许假设 +08:00"),
    ("格8c", "2026-11-30", "undecidable",
     "★台账里 97 行的仅日期格式 ⇒ 同样不可判（连时刻都没有，更不许猜）"),
    # ★★ VP 2026-11-30T20:09 两条（chat-20261130-200915-cb0e86）：
    ("格7c", "2026-11-30T05:39:35+00:00", "new",
     "★VP：格7 的**同义不同形**（+00:00 带冒号 vs +0000 无冒号）—— 若只有格7 一处红，"
     "可能抓的是格式不是语义；加这一格才能证明抓的是语义"),
    ("格8d", "2026-11-30T00:39:35", "undecidable",
     "★VP 的反例形状：无 offset 且**两种假设会给出相反结论**（as +08:00 ⇒ legacy｜as UTC ⇒ new）"
     "⇒ 所以无 offset 不许假设，只能 undecidable"),
]


def weak_B(policy_lit):
    """B：只把 POLICY 字面量改成与 key 同格式，仍字符串比较。"""
    def f(raw):
        p = policy_lit
        k = raw
        if len(k) == 19:                       # 补个 offset 让它"同格式"
            k = k + "+0800"
        return "new" if k >= p else "legacy"
    return f


def weak_C(raw):
    """C：在字符串上剥/补冒号使两侧一致（+0800 ↔ +08:00），仍字符串比较。"""
    def strip_colon(x):
        s = x.replace("+08:00", "+0800").replace("+00:00", "+0000")
        if "T" in s and s.split("T")[1][:2].isdigit() and len(s.split("T")[1]) >= 9:
            body, off = s.rsplit("+", 1) if "+" in s else (s, "")
            body = body.replace(":", "")
            return body + ("+" + off if off else "")
        return s
    return "new" if strip_colon(raw) >= strip_colon("2026-11-30T08:00:00+0800") else "legacy"


def weak_D(raw):
    """D：把 08 点那一小时特判掉（其余照旧字符串比较）。"""
    if raw.startswith("2026-11-30T08") or raw.startswith("2026-11-30T0800"):
        return "new"
    k = raw if len(raw) != 19 else raw + "+0800"
    return "new" if k >= "2026-11-30T08:00:00+0800" else "legacy"


def old_impl_readings():
    """★★ VP 2026-11-30T18:06 ③：修好后必须同时给出这两行**在旧实现上的读数**，
    且旧实现上必须是"错的那些值" —— 否则新加的格子只证明"这段代码跑了"。
    旧实现 = 字符串折叠（B/C/D 三形态），此处取 C（最像"看起来对"的那种）。"""
    out = {}
    for cid in ("格7", "格8"):
        raw = dict((c[0], c[1]) for c in CELLS)[cid]
        try:
            out[cid] = weak_C(raw)
        except Exception as e:
            out[cid] = "ERR:%s" % type(e).__name__
    return out


def run_real():
    rows, bad = [], []
    for cid, raw, want, note in CELLS:
        got, parsed, assumed = m.classify_ts(raw)
        ok = (got == want)
        rows.append((cid, raw, got, want, str(parsed), "TZ_ASSUMED" if assumed else "-", ok, note))
        if not ok:
            bad.append(cid)
    return rows, bad


def run_weak(name, fn):
    rows, bad = [], []
    for cid, raw, want, note in CELLS:
        try:
            got = fn(raw)
        except Exception as e:
            got = "ERR:%s" % type(e).__name__
        ok = (got == want)
        rows.append((cid, raw, got, want, ok))
        if not ok:
            bad.append(cid)
    return rows, bad


def show(rows, title):
    print("\n=== %s ===" % title)
    print("  %-5s %-28s %-8s %-8s %-34s %-10s %s"
          % ("格", "原值", "判", "应", "解析后(真时刻)", "标记", "✓/✗"))
    for r in rows:
        if len(r) == 8:
            cid, raw, got, want, parsed, mark, ok, note = r
            print("  %-5s %-28s %-8s %-8s %-34s %-10s %s"
                  % (cid, raw, got, want, parsed, mark, "✓" if ok else "✗ ← %s" % note))
        else:
            cid, raw, got, want, ok = r
            print("  %-5s %-28s %-8s %-8s %-34s %-10s %s"
                  % (cid, raw, got, want, "-", "-", "✓" if ok else "✗"))


def main():
    rows, bad = run_real()
    show(rows, "现行实现（classify_ts，真时刻比较）")
    # 归一化两侧同屏（VP 要求）
    print("  归一化两侧同屏：policy = %s ｜ policy 解析 = %s"
          % (m.POLICY_SINCE, m.POLICY_DT))
    for cid, raw, got, want, parsed, mark, ok, _n in rows:
        if cid in ("格3", "格7", "格8"):
            print("    %s: key 原值 = %-28s ⇒ 解析 = %s" % (cid, raw, parsed))

    # 三阶自证：弱版必须红（否则矩阵没有判别力）
    weak = [("B 只改 POLICY 字面量", weak_B("2026-11-30T08:00:00+0800")),
            ("B' 字面量对齐 +08:00 冒号", weak_B("2026-11-30T13:02:00+08:00")),
            ("C 字符串剥补冒号", weak_C),
            ("D 特判 08 点", weak_D)]
    print("\n=== 三阶自证：弱版实现必须被矩阵抓住（B/C/D 形态 = 未修）===")
    weak_ok = 0
    for name, fn in weak:
        wr, wbad = run_weak(name, fn)
        caught = [c for c, _raw, got, want in [(r[0], r[1], r[2], r[3]) for r in wr] if False]
        fails = [r[0] for r in wr if not r[4]]
        # ★ VP F4 口径：三阶 = **弱版实现 + 同输入 + 断言它在同格式格上绿**
        #   （不是"夹具形状不同"）。它在前 6 格绿，恰恰证明"矩阵全绿"不是成绩；
        #   只有当它在格 7/格 8 红，才说明本矩阵的判别力来自**换算**而不是夹具。
        fmt_cells = [c for c in ("格1", "格2", "格3", "格4", "格5", "格6a", "格6b", "格6c")]
        fmt_green = [r[0] for r in wr if r[0] in fmt_cells and r[4]]
        hard = [c for c in fails if c in ("格7", "格7b", "格7c", "格8", "格8d")]
        print("  %-24s 同格式格绿 %d/%d ⇒ 入场券%s｜硬格红 = %s"
              % (name, len(fmt_green), len(fmt_cells),
                 "（这正是『矩阵全绿不算成绩』的实证）" if len(fmt_green) >= 6 else "",
                 hard or "无 ⇒ **本矩阵抓不住它**"))
        if hard:
            weak_ok += 1
    # ★★ VP 2026-11-30T18:06 ③：修好后必须同时给出这两行**在旧实现上的读数**，
    #   且旧实现上必须是"错的那个值" —— 否则新格子只证明"这段代码跑了"。
    #   （"修了"与"修对了"在自证栏上长得一样；唯一区分办法是 before **在旧实现上取**。）
    _oi = old_impl_readings()
    _now = dict((r[0], r[2]) for r in rows)
    print("\n=== 旧实现上的读数（VP ③ 双向：必须是『错的那个值』）===")
    # ===== VP §二：无 offset 的两种假设 ⇒ 印出判界是否翻转（这是 undecidable 的**依据**，不是注释）=====
    print("\n=== 无 offset 的两种假设下的判界（VP 20:09 要求同屏）===")
    import datetime as _dt
    _SINCE = m.POLICY_DT   # ★ 用模块已解析好的 POLICY_DT（不重复解析：重复解析=第二份真源）
    for _raw in ("2026-11-30T08:39:35", "2026-11-30T00:39:35"):
        _naive = _dt.datetime.strptime(_raw, "%Y-%m-%dT%H:%M:%S")
        _as8 = _naive.replace(tzinfo=_dt.timezone(_dt.timedelta(hours=8)))
        _as0 = _naive.replace(tzinfo=_dt.timezone.utc)
        _v8 = "new" if _as8 >= _SINCE else "legacy"
        _v0 = "new" if _as0 >= _SINCE else "legacy"
        _flip = "**判界翻转 ⇒ 结论不可用**" if _v8 != _v0 else "两种假设同结论"
        print("  %s ⇒ as +08:00 ⇒ %-6s｜as UTC ⇒ %-6s｜%s" % (_raw, _v8, _v0, _flip))
    print("  ⇒ 现实现：两种都判 **undecidable**（不选边）——比『选一种再印标记』更强；"
          "TZ_ASSUMED 因此不再出现在结论里")

    for _c in ("格7", "格8"):
        _raw = dict((c[0], c[1]) for c in CELLS)[_c]
        _old = _oi[_c]
        _new_v = _now.get(_c, "?")
        _verdict = "✓ 旧实现错、现实现对" if (_old != _new_v and _old in ("legacy", "new")) else "⚠ 旧实现也对（这一格不承重）"
        print("  %-5s %-26s 旧实现判=%-6s｜现实现判=%-12s ⇒ %s" % (_c, _raw, _old, _new_v, _verdict))

    print("\n三格（行数）：域=时刻比较矩阵 %d 格｜坏项=%d（现行实现红格 %s）｜通过=%s"
          % (len(CELLS), len(bad), bad or "无", "YES" if not bad else "NO"))
    print("  三阶：弱版被抓住 %d / %d ⇒ %s"
          % (weak_ok, len(weak), "矩阵有判别力" if weak_ok == len(weak) else "矩阵判别力不足"))
    bad_total = len(bad) + (len(weak) - weak_ok)
    return 0 if bad_total == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
