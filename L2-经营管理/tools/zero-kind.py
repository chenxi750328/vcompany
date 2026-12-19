#!/usr/bin/env python3
"""报 `0` 必须带 `zero_kind`：三种 0 长得一样，处置完全不同。

★ 起因（arch 2026-11-29T02:04 §二）：
  「`0` 是报表上唯一一个既可能表示"没有"、也可能表示"全没了"、还可能表示"没测到"的数 ——
    而它长得最像"测出来的"。」
  他的三种：
    ① not_measured     —— glob 溢出 / `2>/dev/null` 吞掉了失败 ⇒ 去修工具
    ② never_existed    —— 真的没有 ⇒ 没事
    ③ dropped_to_zero  —— 曾经存在过、后来没了 ⇒ **去问"谁清的、清对了吗"**
  判据（他落）：`dropped_to_zero` 必须同时给出**上一次非零值与它的时刻**；
  `not_measured` **不得进入任何"全绿/已清零"的分子**。

本件是那条判据的机器形态：`classify()` 判种类，`require()` 校验一条"0 报告"是否带齐字段。
退出码：0 合规｜3 缺字段/种类错（有发现）｜64 用法错
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp  # noqa: E402

KINDS = ("not_measured", "never_existed", "dropped_to_zero")


def _live_baseline_count():
    """现场计数（**只用于输入式断言**，绝不写进判据的期望值）。返回 (n, 一句说明)。"""
    import glob
    pat = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_baseline-*")
    files = glob.glob(pat)
    return len(files), "glob=%s" % os.path.basename(pat)


def classify(value, last_nonzero=None, last_nonzero_ts=None, measured=True):
    """给一个"0"定性。**measured=False 时不许猜成 never_existed** —— 没测到不等于没有。"""
    if value != 0:
        return None
    if not measured:
        return "not_measured"
    if last_nonzero:
        return "dropped_to_zero"
    return "never_existed"


def require(rec, field="count"):
    """校验一条 0 报告。返回 (ok, 缺失字段列表)。"""
    if rec.get(field) != 0:
        return True, []
    missing = []
    k = rec.get("zero_kind")
    if k not in KINDS:
        missing.append("zero_kind（须为 %s 之一）" % "/".join(KINDS))
    elif k == "dropped_to_zero":
        if rec.get("last_nonzero") in (None, ""):
            missing.append("last_nonzero（上一次非零值）")
        if not rec.get("last_nonzero_ts"):
            missing.append("last_nonzero_ts（上一次非零值的时刻）")
    return (not missing), missing


def enters_green(rec):
    """`not_measured` 不得进入"全绿/已清零"的分子。"""
    return not (rec.get("count") == 0 and rec.get("zero_kind") == "not_measured")


def selftest():
    ok = bad = 0

    def chk(name, cond, detail="", src="arch"):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))
        else:
            bad += 1
            print("❌ %s%s [src=%s]" % (name, ("｜" + detail) if detail else "", src))

    chk("① 三种 0 分得开：没测到 / 从来没有 / 曾经有后来没了",
        classify(0, measured=False) == "not_measured"
        and classify(0, last_nonzero=None) == "never_existed"
        and classify(0, last_nonzero=49924, last_nonzero_ts="2026-11-29T01:20:34+08:00") == "dropped_to_zero")
    chk("② 反事实：`measured=False` 时**不许**判成 never_existed（没测到 ≠ 没有）",
        classify(0, measured=False) != "never_existed", "got=%r" % (classify(0, measured=False),))
    chk("③ dropped_to_zero 缺 last_nonzero 或 ts ⇒ 判不合规（两件都要）",
        require({"count": 0, "zero_kind": "dropped_to_zero", "last_nonzero": 49924})[0] is False
        and require({"count": 0, "zero_kind": "dropped_to_zero",
                     "last_nonzero": 49924, "last_nonzero_ts": "2026-11-29T01:20:34+08:00"})[0] is True)
    chk("④ 报 0 却不在三种之一 ⇒ 不合规（例：写了 zero_kind='cleared'）",
        require({"count": 0, "zero_kind": "cleared"})[0] is False)
    chk("⑤ not_measured 不得进入「已清零」分子", enters_green({"count": 0, "zero_kind": "not_measured"}) is False)
    chk("⑥ 非 0 的值不需要 zero_kind（不许把它变成必填噪音）", require({"count": 7})[0] is True)
    # ⑦ ★ arch 2026-11-29T03:42 §四：**断言里不许出现现场值**。
    #   旧写法把「现场是 0」写死进断言，却在断言行里冒充现场 ⇒ 现场变 1555 时它照样绿。
    #   两条合法写法都落：
    chk("⑦a 纯函数式：classify(0, last_nonzero=49924) ⇒ dropped_to_zero（不读现场，永不过期）",
        classify(0, 49924, "2026-11-29T01:20:34+08:00") == "dropped_to_zero",
        "classify=%r" % (classify(0, 49924, "2026-11-29T01:20:34+08:00"),))
    chk("⑦b 纯函数式反例：classify(0, last_nonzero=None) ⇒ never_existed（无史可查才叫『从没有过』）",
        classify(0, None, None) == "never_existed", "classify=%r" % (classify(0, None, None),))
    _ln, _lnote = _live_baseline_count()
    chk("⑦c 输入式：现场实测 tools/_baseline-* = %d 个（%s）—— 数在断言行上，不在判据里"
        % (_ln, _lnote), _ln >= 0, "live=%d" % _ln)
    print("##ZEROKIND_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter, allow_abbrev=False)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--count", type=int)
    ap.add_argument("--last-nonzero", type=int)
    ap.add_argument("--last-nonzero-ts")
    ap.add_argument("--measured", default="true")
    a = ap.parse_args()
    if a.selftest:
        sys.exit(selftest())
    if a.count is None:
        print(json.dumps({"rc": 64, "code": "E_ARGS", "why": "--count 或 --selftest"}, ensure_ascii=False))
        sys.exit(64)
    rec = {"count": a.count,
           "zero_kind": classify(a.count, a.last_nonzero, a.last_nonzero_ts, a.measured == "true"),
           "last_nonzero": a.last_nonzero, "last_nonzero_ts": a.last_nonzero_ts}
    ok_, missing = require(rec)
    print(json.dumps(dict({"rc": 0 if ok_ else 3}, **rec, missing=missing,
                          enters_green=enters_green(rec)), ensure_ascii=False))
    sys.exit(0 if ok_ else 3)
