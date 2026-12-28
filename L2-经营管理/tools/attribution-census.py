#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""归因覆盖率普查（只读）：把「无痕」变成一个**随新行变化的数**，而不是一句感觉。

★ 起因（我 2026-11-29T04:10 犯的错，写在这里防止下一个人重犯）：
  我看行级字段 `by="task-update"`、`by_session=None` ⇒ 报「0679 的 23 行没有一行能说出是谁写的」。
  往下查一层才发现：`change_history[]` 里每条 `intent_changed` **都带 by_session**，
  0679 那两次 AC 变更（v4/v5）都写着我的会话。
  ⇒ 教训：**行级 `by` 记的是"哪把工具"，变更级 `by_session` 记的是"哪个人"。**
     前者是工具的产物，后者才是人的动作 —— 读错层级就会报出一个不存在的缺陷。
  ⇒ 所以本件**分行级与变更级两层分别计数**，不许合并成"无痕 XX%"。

判据（本件的可判声明）：
  - 变更级（change_history 里 intent_changed 的 by_session）= 主要指标；缺 ⇒ 记 `(unattributed)`
  - 行级（顶层 by）= 只统计"值是工具名"的行，**不作为缺陷**，只作为分层说明
★ ①′（陈小九-VP 2026-11-29 05:06 §三，我认：「比例会被分母稀释，绝对值不会」）：
  coverage 是**一个会自己变好的数**：洞恒为 92，只要新写入正常，
  1466/1558=94.09% → +100000 行 → 99908/100000=99.91%，而 92 个洞**一个没补**。
  ⇒ 本件现在每次运行落一行快照，并与上一行比：
     · missing 相同而 coverage 上升 ⇒ tag=`diluted_not_fixed`（涨了，但没修）
     · missing 减少（fixed_old_holes>0）⇒ tag=`fixed_old_holes`（真补洞）
     · missing 增加 ⇒ tag=`holes_increased`（又漏了）
     · 无上一行 ⇒ tag=`no_baseline`（**不许拿 0 当基线**，那是「绿在没有输入」）
  ⇒ 并且把成果拆成两个量：added_attributed（本期新增归因）/ fixed_old_holes（补上的旧洞）。
    只报 coverage 的上升，读者无法区分这两者 —— 而这两者的价值完全不同。

退出码：0 变更级全归因 ｜ 1 有缺归因 ｜ 4 什么都没看（0 条变更）
"""
import argparse
import json
import os
import sys

ROOT = os.environ.get("ATTRIBUTION_ROOT") or "/home/cx/dptest"
LEDGER = os.path.join(ROOT, "data", "task-registry.jsonl")
# 快照历史：只 append（O_APPEND 单次写，多进程同时跑不会互相截断）
HISTORY = os.environ.get("ATTRIBUTION_HISTORY") or os.path.join(
    ROOT, "reports", "evidence", "attribution-census-history.jsonl")
TOOL_NAMES = {"task-update.py", "task-amend.py", "task-update", "task-amend",
              "task-register.py", "task-gate.py"}


def load(path=LEDGER):
    rows = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    return rows


def _last_snapshot(path=HISTORY):
    """读最后一行有效快照；没有 ⇒ None（调用方必须打 no_baseline，不许当 0 用）。"""
    try:
        last = None
        with open(path, encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if not line.startswith("{"):
                    continue
                try:
                    last = json.loads(line)
                except ValueError:
                    continue
        return last
    except OSError:
        return None


def _delta(cur, prev):
    """把「变化」拆成两个量 —— 只报 coverage 上升，读者分不清是补洞还是稀释。"""
    if not prev:
        return {"tag": "no_baseline", "prev": None,
                "added_attributed": None, "fixed_old_holes": None,
                "coverage_delta": None,
                "why": "首次运行或历史被清空：**不许拿 0 当基线**（那是「绿在没有输入」）"}
    # ★★ 2026-11-29T11:57：口径从「行级」改成「卡级」后，第一版立刻报出「补上 73 个旧洞」——
    #   那是拿旧口径的行级快照跟新口径比出来的**假改善**（同一件事换尺子量当然变小）。
    #   ⇒ 口径不同一律判 basis_changed（不可比），不许出任何增减数字。
    if str(prev.get("basis") or "") and str(prev.get("basis")) != str(cur.get("basis") or "card"):
        return {"tag": "basis_changed", "prev_ts": prev.get("ts"),
                "prev_basis": prev.get("basis"), "basis": cur.get("basis") or "card",
                "added_attributed": None, "fixed_old_holes": None, "coverage_delta": None,
                "why": "统计口径从 %s 换成 %s ⇒ 两次数字**不可比**，不许记改善/变差"
                       % (prev.get("basis"), cur.get("basis") or "card")}
    pm, cm = int(prev.get("missing") or 0), int(cur["missing"])
    pa, ca = int(prev.get("attributed") or 0), int(cur["attributed"])
    pc, cc = prev.get("coverage"), cur.get("coverage")
    fixed = pm - cm                    # >0 才是真补上旧洞
    added = ca - pa                    # 本期新增归因行数
    if cm > pm:
        tag = "holes_increased"
    elif fixed > 0:
        tag = "fixed_old_holes"
    elif added > 0 and (cc or 0) > (pc or 0):
        tag = "diluted_not_fixed"      # 洞没补，比例却涨了：分母把它稀释了
    elif added == 0 and (cc or 0) == (pc or 0):
        tag = "no_change"
    else:
        tag = "unchanged_ratio"
    return {"tag": tag, "prev_ts": prev.get("ts"), "prev_missing": pm, "prev_attributed": pa,
            "fixed_old_holes": fixed, "added_attributed": added,
            "coverage_delta": (round((cc or 0) - (pc or 0), 4)),
            "why": ("洞没补而比例上升 ⇒ **这是被分母稀释，不是改善**"
                    if tag == "diluted_not_fixed" else
                    ("补上了 %d 个旧洞 ⇒ 真改善" % fixed if tag == "fixed_old_holes" else
                     ("新增洞 %d 个 ⇒ 变差了" % (cm - pm) if tag == "holes_increased" else "")))}


def _append_snapshot(row, path=HISTORY):
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        line = json.dumps(row, ensure_ascii=False) + "\n"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, line.encode("utf-8"))     # 单次写，不重写全文
        finally:
            os.close(fd)
        return True
    except OSError:
        return False


def _count(rows):
    """数一组行的 change_history.intent_changed。"""
    tot = with_sid = missing = 0
    miss_ex = []
    for r in rows:
        for h in (r.get("change_history") or []):
            if not isinstance(h, dict) or h.get("action") != "intent_changed":
                continue
            tot += 1
            sid = str(h.get("by_session") or "").strip()
            if sid and sid not in ("(unknown)", "(unattributed)"):
                with_sid += 1
            else:
                missing += 1
                if len(miss_ex) < 5:
                    miss_ex.append({"id": r.get("id"), "by": h.get("by"), "ts": h.get("ts")})
    return tot, with_sid, missing, miss_ex


def latest_rows(rows):
    """台账的全局语义是「同 id 最后一行是真值」⇒ 卡级必须去重后再数。

    ★★ 2026-11-29T11:55（改 ①′ 时量出来的，比"稀释"更硬）：
      台账每写一次就追加**一整行快照**，而 `change_history` 是随行携带的全量历史
      ⇒ 一张卡有 N 行，它的每条变更就被数 N 遍。
      实测（9723 行 / 1453 张卡）：
        行级：intent_changed 1647 条｜缺 92
        卡级：intent_changed  127 条｜缺 19
      ⇒ 行级的分母被行复制放大 12.9 倍，**缺失被放大 4.8 倍（92 vs 19 个真洞）**。
      而 missing 只增不减 ⇒ 在行级口径下 `fixed_old_holes` 永远为 0（补洞也不会让 92 变小），
      于是 ①′ 的「稀释 vs 真补洞」根本无法区分 —— **先把口径改成卡级，比例才有意义**。
    """
    last = {}
    for r in rows:
        tid = r.get("id")
        if tid:
            last[tid] = r          # 后行覆盖前行
    return [last[k] for k in last]


def census(path=LEDGER):
    rows = load(path)
    _cards = latest_rows(rows)
    tot, with_sid, missing, miss_ex = _count(_cards)        # ★ 卡级（主口径）
    _rt, _ra, _rm, _rex = _count(rows)                      # 行级（保留以对账，不作缺陷）
    row_level_tool = sum(1 for r in rows if str(r.get("by") or "") in TOOL_NAMES)
    _cl = {"total": tot, "attributed": with_sid, "missing": missing,
           "coverage": (round(with_sid / tot, 4) if tot else None),
           "missing_examples": miss_ex}
    _cl["basis"] = "card"      # ★ 主口径 = 卡级（去重后），行级只用于对账
    _cl["dilution"] = _delta(_cl, _last_snapshot())
    return {"ledger": path, "rows": len(rows),
            "change_level": _cl,
            "row_level": {"tool_named": row_level_tool,
                          "note": "行级 by 是**工具名**（工具的产物），不是人；不作为缺陷，只分层说明"},
            # ★ 行级与卡级必须并列报出：一个是"台账行"，一个是"卡"，混在一份报告里就会互相冒充
            "change_level_rowwise": {"total": _rt, "attributed": _ra, "missing": _rm,
                                     "coverage": (round(_ra / _rt, 4) if _rt else None),
                                     "note": "**行级**：同一张卡的 change_history 会被它的每一行各数一遍 ⇒ 只用于对账"},
            "duplication": {"rows": len(rows), "cards": len(_cards),
                            "entries_card": tot, "entries_row": _rt,
                            "factor": (round(_rt / tot, 2) if tot else None)}}


def main():
    ap = argparse.ArgumentParser(description="归因覆盖率普查（只读台账；快照写入 evidence）")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--no-history", action="store_true",
                    help="只算不落快照（纯只读；此时 dilution 仍按已存历史判）")
    a = ap.parse_args()
    c = census()
    cl = c["change_level"]
    _d = cl.get("dilution") or {}
    if not a.no_history:
        import datetime
        _row = {"ts": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
                "ledger": os.path.basename(c["ledger"]), "rows": c["rows"],
                "total": cl["total"], "attributed": cl["attributed"],
                "missing": cl["missing"], "coverage": cl["coverage"],
                "basis": cl.get("basis") or "card", "tag": _d.get("tag")}
        c["snapshot_written"] = _append_snapshot(_row)
    if a.json:
        print(json.dumps(c, ensure_ascii=False, indent=1))
    else:
        print("归因普查（只读）｜台账 %d 行" % c["rows"])
        # ★ ①′：**比例不许单独出现** —— 同一个「坑位」里必须带绝对缺口，
        #   否则读的人只能看到「99.9%」，看不到那 92 个洞还在。
        print("  变更级（change_history.intent_changed）：%d 条｜带 by_session %d｜"
              "缺 %d 条（绝对缺口）｜覆盖率 %s"
              % (cl["total"], cl["attributed"], cl["missing"],
                 ("%.1f%%" % (cl["coverage"] * 100)) if cl["coverage"] is not None else "—"))
        if _d.get("tag"):
            print("  判读：tag=%s｜本期新增归因 %s｜补上旧洞 %s｜覆盖率变化 %s%s"
                  % (_d.get("tag"), _d.get("added_attributed"), _d.get("fixed_old_holes"),
                     _d.get("coverage_delta"),
                     ("｜" + _d["why"]) if _d.get("why") else ""))
        if _d.get("tag") == "basis_changed":
            print("  ⚠ 口径已变更（%s → %s）：本行**不作为改善/变差**，从下一行起才可比"
                  % (_d.get("prev_basis"), _d.get("basis")))
        _rw = c["change_level_rowwise"]
        _dup = c["duplication"]
        print("  行级同名指标（**只用于对账，不作判定**）：%d 条｜缺 %d 条（绝对缺口）｜覆盖率 %s"
              % (_rw["total"], _rw["missing"],
                 ("%.1f%%" % (_rw["coverage"] * 100)) if _rw["coverage"] is not None else "—"))
        print("  口径差异：行 %d / 卡 %d｜同一变更被数 %s 遍 —— 行级分母会被行复制放大，别拿它报百分比"
              % (_dup["rows"], _dup["cards"], _dup["factor"]))
        print("  行级（顶层 by）：值为工具名 %d 行 —— **这不是缺陷**，行是工具的产物，变更是人的动作"
              % c["row_level"]["tool_named"])
        for e in cl["missing_examples"]:
            print("    缺例: %s by=%s at=%s" % (e["id"], e["by"], e["ts"]))
    if cl["total"] == 0:
        return 4
    return 1 if cl["missing"] else 0


if __name__ == "__main__":
    sys.exit(main())
