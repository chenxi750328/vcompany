#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""队列/台面 `options` 形状普查（生产读侧）：类型三态 + 空选项 + 合成选项 + 重复上台。

来由（陈方瑟 2026-11-29T01:18 实测，我复算）：
  队列 416 行（withdrawn 11 ⇒ 405）：options = list 100｜str 279｜**key_missing 26｜null 0**；
  queued 291 行：list 76｜str 207｜**key_missing 8｜null 0**。
  ★ 原先把 key_missing 印成 `None`（陈方瑟 02:26 就是读这一格数错的）⇒ 桶名已改，值 None 单列 null 桶。
  ⇒ ① 类型不一致：`json.loads(row["options"])` 对 str 可用、对 list/None 抛 TypeError，
       按一种形态写的读者会静默跳过另一类；
     ② queued 里 8 行没有选项（我复算：其实只有 **2 张卡** TSK-DEC-0491/0493，各重复上台 4 次）。

本工具不改行为，只把四件事量出来并给 rc：
  E_OPTIONS_SHAPE   队列行 options 既不是 list 也不是 str/None（或 str 解析不出数组）
  E_OPTIONS_EMPTY   queued 行选项为空（要人裁却不给选项）
  W_OPTIONS_SYNTH   台面卡选项是系统合成的 A/B/C（options_synthetic=True）
  W_OPTIONS_DUP     同一 (task_id, doc) 在 queued 里出现多次

rc：0 无 E/W｜20 有 E｜2 只有 W（可用但需知情）
用法：tools/options-shape-census.py [--json]
"""
import collections
import json
import os
import sys

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.path.join(ROOT, "reports", "president-pending-queue.jsonl")
BOARD = os.path.join(ROOT, "reviews-site", "data", "pending-rulings.json")


_MISSING = object()


def typ(row, key="options"):
    """★★ 陈方瑟 2026-11-29T02:26 §三（我认，而且她指出**我的工具自己在印错标**）：
    原来这一格返回 `"None"`，把**键不在**和**值为空**折成同一个标签 ——
    而今晚这个形状已经咬了三次（`created_ts` 我撤回 148、`acceptance_criteria` 109、`options` 她的 91/279/35）。
    她说：「我今晚就是读了这一格才数错的 —— 标签错一次，代价是下一个人重新踩一遍。」

    ⇒ `key_missing`（键真的不在）与 `null`（键在、值是 None）**分开两个桶**，且 `null` 必须被看见。
      代价是一次函数签名改动；收益是"值为空"这个形状以后能被发现，而不是继续藏在缺键里。
    """
    x = row.get(key, _MISSING) if isinstance(row, dict) else _MISSING
    if x is _MISSING:
        return "key_missing"
    if x is None:
        return "null"
    if isinstance(x, list):
        return "list"
    if isinstance(x, str):
        return "str"
    return type(x).__name__


def parse_ok(x):
    """能不能被"按一种形态写"的读者安全读成 list。"""
    if isinstance(x, list):
        return True
    if isinstance(x, str):
        try:
            v = json.loads(x)
            return isinstance(v, list)
        except Exception:
            return False
    return x is None


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    # ★★★ 陈方瑟 2026-11-29T04:06 §二/§三（我认，这是"零桶恒出现"的**另一个轴**）：
    #   列方向我报了零桶；**行方向我把剔掉的 11 行 withdraw 吞掉了** ——
    #   「文件里只有 413 行」与「我剔了 11 行没告诉你」同形。
    #   而她算出偏向不是随机的：被剔侧缺 options 9/11 = 82%，保留侧 26/413 = 6.3% ⇒
    #   key_missing 从 35(8.3%) 变成 26(6.3%)：**看起来改善 26%，实际一行没变好**。
    #   ⇒ 改：① 报 `filtered_out`（按原因分桶）+ 恒等式 `rows_read + filtered_out == wc_l(file)`；
    #        ② 同屏报**两侧缺键率**，让"过滤把结论往哪边抬"可被读者自己看见（不靠他复算）。
    _all, _parse_fail = [], 0
    with open(QUEUE, encoding="utf-8") as f:
        for ln in f:
            if not ln.strip():
                continue
            try:
                _all.append(json.loads(ln))
            except Exception:
                _parse_fail += 1
    _wc = sum(1 for ln in open(QUEUE, encoding="utf-8") if ln.strip())
    _excl = [r for r in _all if (r.get("status") or r.get("state")) == "withdrawn"]
    rows = [r for r in _all if (r.get("status") or r.get("state")) != "withdrawn"]
    _filtered = {"withdrawn": len(_excl)}
    _filtered_total = sum(_filtered.values()) + _parse_fail
    _ident_ok = (len(rows) + _filtered_total == _wc)
    def _miss_rate(lst):
        _km = sum(1 for r in lst if typ(r) == "key_missing")
        return (_km, len(lst), round(_km / len(lst), 4) if lst else None)
    _mr_kept, _mr_excl = _miss_rate(rows), _miss_rate(_excl)
    queued = [r for r in rows if (r.get("status") or r.get("state")) == "queued"]

    shape = collections.Counter(typ(r) for r in rows)
    qshape = collections.Counter(typ(r) for r in queued)
    # ★ 桶不存在 ≠ 桶为 0：Counter 不打零桶 ⇒ 读者看不到 "null 0"，只能看到"没有 null 这一项"，
    #   而"没有这一项"与"我没统计它"同形（陈方瑟要的正是"值为空一旦出现能被看见"）。
    #   ⇒ 五类桶**恒出现**，零也打印。
    for _c in (shape, qshape):
        for _k in ("list", "str", "key_missing", "null"):
            _c.setdefault(_k, 0)
    bad_shape = [r for r in rows if not parse_ok(r.get("options"))]
    empty = [r for r in queued if not r.get("options")]
    dup = collections.Counter((r.get("task_id") or r.get("id"), r.get("doc")) for r in queued)
    dups = {k: v for k, v in dup.items() if v > 1}

    # ★★★ 第三层（陈方瑟 2026-11-29T04:41）：**恒等式只证"没丢行"，不证"读数没偏"。**
    #   实测：`key_missing` 保留口径 **26（6.3%）** vs 全量口径 **35（8.3%）** —— 相差的 9 行来自被剔的 11 行
    #   （被剔侧缺键率 **82%**）。而这个 26 出现在"读入 426 = 保留 415 + 剔除 11、恒等式成立"的下一行，
    #   读者会合理地推断"26 就是全貌" ⇒ **闭环把一个有偏的读数合法化了，比不闭环更危险**（不闭环时读者至少会怀疑）。
    #   ⇒ 判据：**凡"过滤后报数"，必须同屏给"过滤前同一个数"** —— 这一步不是加解释，是加一个数。
    _shape_all = collections.Counter(typ(r) for r in list(rows) + list(_excl))
    for _k in ("list", "str", "key_missing", "null"):
        _shape_all.setdefault(_k, 0)
    _n_all = len(rows) + len(_excl)
    metrics = {}
    for _k in ("list", "str", "key_missing", "null"):
        _kept_n, _all_n = shape.get(_k, 0), _shape_all.get(_k, 0)
        metrics[_k] = {
            "kept": _kept_n, "all": _all_n,
            "kept_rate": (round(_kept_n / len(rows), 4) if rows else None),
            "all_rate": (round(_all_n / _n_all, 4) if _n_all else None),
            "delta": _all_n - _kept_n,
        }
    _km = metrics["key_missing"]
    pairs_note = ("每个桶同屏两个值（保留 / 全量）：key_missing %d（保留 %.1f%%）/ %d（全量 %.1f%%）—— "
                  "恒等式成立只说明没丢行，**不说明这个数没偏**"
                  % (_km["kept"], (_km["kept_rate"] or 0) * 100, _km["all"], (_km["all_rate"] or 0) * 100))

    board = {}
    if os.path.exists(BOARD):
        board = json.load(open(BOARD, encoding="utf-8"))
    items = (board.get("president_items") or []) + (board.get("incomplete_items") or [])
    synth = [it for it in items if it.get("options_synthetic") is True]
    no_opt = [it for it in items if not it.get("options")]

    payload = {
        "queue_rows": len(rows), "queued_rows": len(queued),
        "rows_read": len(rows) + _filtered_total, "wc_l": _wc,
        "filtered_out": _filtered, "filtered_out_total": _filtered_total,
        "parse_fail": _parse_fail, "identity_rows_read_plus_filtered_eq_wc": _ident_ok,
        "key_missing_kept": {"n": _mr_kept[0], "of": _mr_kept[1], "rate": _mr_kept[2]},
        "key_missing_filtered": {"n": _mr_excl[0], "of": _mr_excl[1], "rate": _mr_excl[2]},
        "filter_bias_note": ("被剔侧缺键率 %s vs 保留侧 %s ⇒ 只报保留侧会把缺陷率报低；"
                             "过滤是业务动作，但分母必须两截都报" % (_mr_excl[2], _mr_kept[2])),
        "options_types_kept": dict(shape), "options_types_all": dict(_shape_all),
        "options_types_queued": dict(qshape),
        "metrics_kept_vs_all": metrics, "kept_vs_all_note": pairs_note,
        "bad_shape": len(bad_shape), "queued_empty_options": len(empty),
        "queued_empty_cards": sorted({r.get("task_id") or r.get("id") for r in empty}),
        "queued_duplicate_groups": [{"task_id": k[0], "doc": (k[1] or "")[:60], "count": v}
                                    for k, v in sorted(dups.items(), key=lambda kv: -kv[1])][:10],
        "board_items": len(items), "board_synthetic_options": len(synth),
        "board_items_without_options": len(no_opt),
        "code": ("E_OPTIONS_SHAPE" if bad_shape or empty else ("W_OPTIONS_SYNTH" if synth or dups else "OK")),
    }
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("行方向分母：读入 %d = 保留 %d + 剔除 %d（%s，解析失败 %d）｜wc_l(文件)=%d｜恒等式 %s"
              % (len(rows) + _filtered_total, len(rows), _filtered_total, _filtered, _parse_fail,
                 _wc, "成立" if _ident_ok else "❌不成立"))
        print("  ★ 缺键率：保留侧 %s（%d/%d）｜**被剔侧 %s（%d/%d）** ⇒ 只报保留侧会把缺陷率报低"
              % (_mr_kept[2], _mr_kept[0], _mr_kept[1], _mr_excl[2], _mr_excl[0], _mr_excl[1]))
        print("队列 %d 行（queued %d）｜类型 **保留 %s**｜**全量 %s**｜queued %s"
              % (payload["queue_rows"], payload["queued_rows"], dict(shape), dict(_shape_all), dict(qshape)))
        print("  ★ 同一指标两值同屏：key_missing **%d（保留 %.1f%%）/ %d（全量 %.1f%%）**"
              "—— 恒等式成立只说明没丢行，**不说明这个数没偏**"
              % (_km["kept"], (_km["kept_rate"] or 0) * 100, _km["all"], (_km["all_rate"] or 0) * 100))
        print("坏形状 %d 行｜queued 空选项 %d 行（卡：%s）｜重复上台组 %d"
              % (payload["bad_shape"], payload["queued_empty_options"],
                 ",".join(payload["queued_empty_cards"][:6]) or "无", len(dups)))
        print("台面 %d 卡｜合成选项 %d｜无选项 %d"
              % (payload["board_items"], payload["board_synthetic_options"], payload["board_items_without_options"]))
        for g in payload["queued_duplicate_groups"][:5]:
            print("  ↻ %s ×%d  %s" % (g["task_id"], g["count"], g["doc"]))
        print("[options-census] rc=%d code=%s" % (20 if (bad_shape or empty) else (2 if (synth or dups) else 0),
                                                 payload["code"]))
    if bad_shape or empty:
        return 20
    if synth or dups:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
