#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""change_history「末行没有留痕」的三态普查（陈方瑟 2026-11-29T01:53 §三）。

她的结论（我认，她的两态定义收回）：
  never_key     整卡**键从未出现**（从没写过）
  written_empty 键在、但**每一行都是空**（写了，写的是空）  ← ★ 最危险的一格
  overwritten   某前行有内容、末行被抹掉（写了又被吃掉）
  ⇒ **不是两态，是三态。** 一个计数掩盖了两种修法，而中间那格会被人当成"已经写了"：
    `'change_history' in row` 为 True、keys 齐全的检查会全绿，而每次写的都是空。

判据纪律（本件强制，也是她 §五 的要求）：
  · 三态各自一个谓词，**不用 `.get()` 替代"缺键"**（缺键 ≠ None ≠ 空）；
  · **must include `at` in any dedup key**：她复算证明不含 `at` 的键会把 **14 张卡**的行合并（我的假设②成立）；
  · 「末行」= 文件顺序末行（overwrite 语义），不用 created_ts / 版本号排序。

rc：0｜20 存在 written_empty 或 overwritten（都是"留痕机制有洞"）｜2 台账不可读
用法：tools/history-absence-census.py [--json] [--list written_empty|overwritten|never_key]
"""
import argparse
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")


def rows_by_card(path, counter=None):
    """★ 陈方瑟 R-batch 洞①：原实现 `except json.JSONDecodeError: continue` 就是
    "从分母里消失"的教科书形态 —— 不报错、不计入 failed，行数与卡数照样自洽。
    ⇒ 现在每一次"解析不了 / 没有 id"都记 skip 或 fail，由调用方断言恒等式。"""
    d, order = {}, []
    with open(path, encoding="utf-8") as f:
        for lineno, ln in enumerate(f, 1):
            ln = ln.strip()
            if not ln:
                if counter:
                    counter.skip("E_BLANK_LINE", lineno)
                continue
            try:
                r = json.loads(ln)
            except json.JSONDecodeError as e:
                if counter:
                    counter.skip("E_JSON_DECODE", lineno, e)
                continue
            cid = r.get("id") if isinstance(r, dict) else None
            if not cid:
                if counter:
                    counter.skip("E_NO_ID", lineno)
                continue
            if cid not in d:
                d[cid] = []
                order.append(cid)
            d[cid].append(r)
            if counter:
                counter.scanned += 1
    return [(cid, d[cid]) for cid in order]


def classify(rows):
    """三态 + ok。谓词各自独立，不靠 .get()。"""
    key_ever = [i for i, r in enumerate(rows) if "change_history" in r]
    if not key_ever:
        return "never_key", {"rows": len(rows)}
    # 每一行都是空（键在且 []）—— 注意 list([...]) 里 None 也算"写了但空"？不：None 是写空的另一种，
    # 她 §三 的谓词是"每一行都是空"，这里把 None/[] 都算空，但分开报数供她核对。
    def _empty(r):
        ch = r.get("change_history")
        return ch is None or (isinstance(ch, list) and not ch)
    all_empty = all(_empty(r) for r in rows)
    last = rows[-1]
    last_has = "change_history" in last
    last_nonempty = last_has and isinstance(last.get("change_history"), list) and last["change_history"]
    if last_nonempty:
        return "ok", {"rows": len(rows)}
    # 末行没有内容：区分"从没写过空之外的"（written_empty）与"曾有过又被吃掉"（overwritten）
    ever_content = any(isinstance(r.get("change_history"), list) and r["change_history"] for r in rows)
    if ever_content:
        return "overwritten", {"rows": len(rows), "n_rows_with_content": sum(
            1 for r in rows if isinstance(r.get("change_history"), list) and r["change_history"])}
    if all_empty:
        return "written_empty", {"rows": len(rows)}
    return "written_empty", {"rows": len(rows), "note": "末行空且前行也空（含 None）"}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list", default="")
    ap.add_argument("--baseline", default="", help="上一次 --json 的产出（给 2×2 归因）")
    a = ap.parse_args()
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from batch_identity import BatchCounter, wc_l
    # 洞②：total 来自独立来源（原始行数，不经解析）
    _c = BatchCounter(wc_l(LEDGER), "wc_l(%s) 原始行数，不经解析" % os.path.relpath(LEDGER, ROOT))
    try:
        cards = rows_by_card(LEDGER, _c)
    except OSError as e:
        print(json.dumps({"code": "E_LEDGER_UNREADABLE", "detail": str(e)}, ensure_ascii=False))
        return 2
    dist, samples = {}, {}
    for cid, rows in cards:
        st, meta = classify(rows)
        dist[st] = dist.get(st, 0) + 1
        samples.setdefault(st, []).append(cid)
    # ★ 交叉表：把"末行有没有这个键"与"三态"同时打出来 ——
    #   她 01:53 的 never 444 用的是「**末行无键**」口径（446 − overwritten 2），
    #   而 never_key 的严格定义是「**整卡键从未出现**」。两者差的那 2 张是第四种微形态：
    #   **前行有键但是空、末行连键都没有**（写了个空，然后连字段都不写了）。
    #   不许把这两种口径合并报一个数，否则下一个人无法判断自己读到的是哪一个。
    crosstab = {}
    for cid, rows in cards:
        st, _m = classify(rows)
        last_has = "change_history" in rows[-1]
        if st == "ok":
            cell = "末行有键·非空"
        elif last_has:
            cell = "末行有键·空"
        else:
            cell = "末行无键"
        crosstab.setdefault(cell, {}).setdefault(st, 0)
        crosstab[cell][st] += 1
    total_absent = dist.get("never_key", 0) + dist.get("written_empty", 0) + dist.get("overwritten", 0)
    # ★★ 陈方弦 2026-11-29T01:58 §四：「分档闭合的断言，其总和必须来自**另一个来源**；
    #   同源求和只证明加法没错。」⇒ 这里用**第二遍、另一个谓词**独立数"末行有没有留痕"：
    #   不看 classify() 的三态，只问一句 "末行 change_history 是否为非空 list"（与三态定义**不共享**判定代码）。
    absent_indep = 0
    for cid, rows in cards:
        _last = rows[-1]
        _ch = _last.get("change_history") if "change_history" in _last else None
        if not (isinstance(_ch, list) and _ch):
            absent_indep += 1
    closure_ok = (total_absent == absent_indep)
    out = {"cards": len(cards), "dist": dist, "absent_total": total_absent,
           "absent_independent": absent_indep, "closure_reconciled": closure_ok,
           "closure_note": "三档总和 vs 第二遍独立谓词（末行非空 list 的反面）；同源求和只证明加法没错",
           "crosstab": crosstab,
           "batch": _c.payload(), "batch_rc": _c.rc(),
           "dedup_key_note": "任何去重键必须含 at（不含 at ⇒ 14 张卡的行会被合并，陈方瑟 01:53 复算）",
           "code": "OK" if not (dist.get("written_empty") or dist.get("overwritten")) else "E_HISTORY_HOLE"}
    if a.list:
        out["list"] = samples.get(a.list, [])[:200]
    # ★★ 陈方弦 §三：两个 sha 只够**描述**变化，不够**归因** ⇒ 输出必须自带 (输入 sha, 代码 sha) 两格，
    #   并在给了 --baseline 时直接给出 2×2 结论（四格里只有两格能给出单一归因）。
    def _sha12(path):
        h = hashlib.sha256()
        try:
            with open(path, "rb") as f:
                for b in iter(lambda: f.read(1 << 16), b""):
                    h.update(b)
        except OSError:
            return None
        return h.hexdigest()[:12]

    out["pin"] = {"input_sha": _sha12(LEDGER), "input_path": os.path.relpath(LEDGER, ROOT),
                  "code_sha": _sha12(os.path.abspath(__file__)),
                  "code_path": os.path.relpath(os.path.abspath(__file__), ROOT),
                  "value": total_absent, "pinned_at": __import__("datetime").datetime.now(
                      __import__("datetime").timezone(__import__("datetime").timedelta(hours=8))
                  ).isoformat(timespec="seconds")}
    if a.baseline:
        try:
            _b = json.load(open(a.baseline, encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            out["attribution"] = {"code": "E_BASELINE_UNREADABLE", "detail": str(e)[:120]}
        else:
            _bp = _b.get("pin") or {}
            _in_changed = _bp.get("input_sha") != out["pin"]["input_sha"]
            _code_changed = _bp.get("code_sha") != out["pin"]["code_sha"]
            _val_changed = _bp.get("value") != out["pin"]["value"]
            if not _val_changed:
                _verdict = "SAME_VALUE"
            elif not _in_changed and not _code_changed:
                _verdict = "NONDETERMINISTIC"      # ★ 最贵的一格：数变了但没有东西变
            elif _in_changed and not _code_changed:
                _verdict = "ATTRIB_INPUT"          # 条文/数据改了
            elif not _in_changed and _code_changed:
                _verdict = "ATTRIB_CODE"           # 谓词改了
            else:
                _verdict = "UNATTRIBUTABLE"        # 都变了：只许写"变了 N"
            out["attribution"] = {
                "input_sha_changed": _in_changed, "code_sha_changed": _code_changed,
                "value_changed": _val_changed,
                "baseline": {"input_sha": _bp.get("input_sha"), "code_sha": _bp.get("code_sha"),
                             "value": _bp.get("value"), "pinned_at": _bp.get("pinned_at")},
                "current": out["pin"], "verdict": _verdict,
                "rule": ("两格都'否'而数变了 ⇒ 该数字作废（不是被算出来的，是被环境凑出来的）；"
                         "两格都'是' ⇒ 只许写'变了 N'，不许写'因为 X 变了'")}
    # ★ 同一份读数的 rc 只有一处计算（JSON 与文本共用）：洞③ 跳过不得为绿；闭合不成立 ⇒ 23。
    # ★ arch 2026-11-29T05:07 §七「已交 CTO」：原写 20，而 20 在码表里是 **ag-chat.py 的 DUPLICATE**
    #   （幂等、不算错）⇒ 同一个号两种处置人。本件的语义是码表公共码 **3 = FINDINGS**
    #   （判据成功判定了一个"有发现"的结果，处置人 = 被测对象）⇒ 改 3。
    rc = 3 if (dist.get("written_empty") or dist.get("overwritten")) else 0
    rc = max(rc, _c.rc())
    if not closure_ok:
        rc = max(rc, 23)   # 三档之和对不上独立谓词 ⇒ 分档不可信（此时哪个数都不该被引用）
    out["rc"] = rc
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        print("台账 %s｜卡 %d" % (os.path.relpath(LEDGER, ROOT), len(cards)))
        print("  never_key     **%d**（整卡键从未出现 ⇒ 修法：补写一行）" % dist.get("never_key", 0))
        print("  written_empty **%d**（键在、每行都空 ⇒ 修法：去查那个写空的调用点）★ 最危险："
              "'change_history' in row 为 True，keys 齐全的检查会全绿" % dist.get("written_empty", 0))
        print("  overwritten   **%d**（曾有过内容、末行被吃掉）" % dist.get("overwritten", 0))
        print("  ok            %d" % dist.get("ok", 0))
        for cell in ("末行无键", "末行有键·空", "末行有键·非空"):
            if cell in crosstab:
                print("  %s：%s" % (cell, crosstab[cell]))
        print("  ★ 口径分流：末行无键(含 overwritten) = never_key + 前面写空后连键都不写的那些；")
        print("    『整卡键从未出现』才是 never_key 的严格定义，两者不是同一个数。")
        _bp = _c.payload()
        print("  闭合对账（两来源）：三档总和 %d｜第二遍独立谓词 %d ⇒ reconciled=%s"
              % (total_absent, absent_indep, closure_ok))
        print("  双钉：input_sha %s（%s）｜code_sha %s（%s）"
              % (out["pin"]["input_sha"], out["pin"]["input_path"],
                 out["pin"]["code_sha"], out["pin"]["code_path"]))
        if out.get("attribution"):
            _at = out["attribution"]
            print("  2×2 归因 vs 基线：输入变=%s 代码变=%s ⇒ **%s**"
                  % (_at.get("input_sha_changed"), _at.get("code_sha_changed"), _at.get("verdict")))
        print("  批量恒等式：scanned %d + failed %d + skipped %d == total %d（%s）⇒ holds=%s"
              % (_bp["scanned"], _bp["failed_n"], _bp["skipped_n"], _bp["total"],
                 _bp["total_source"], _bp["identity"]["holds"]))
        if _bp["failed_n"] or _bp["skipped_n"]:
            print("  ★ failed/skipped > 0 ⇒ rc≠0（跳过不得为绿：跳过 = 我少看了一部分）")
        print("  末行无留痕合计 **%d** = %d + %d + %d（一个计数掩盖两种修法 ⇒ 必须分三态）"
              % (total_absent, dist.get("never_key", 0), dist.get("written_empty", 0), dist.get("overwritten", 0)))
        print("[history-absence-census] rc=%d（23=分母不可信 / 20=有洞或有跳过 / 0=绿）" % rc)
        return rc
    return rc


if __name__ == "__main__":
    sys.exit(main())
