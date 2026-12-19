#!/usr/bin/env python3
"""AC 现值视图：把「现行条款」与「历史条款」分开打印（陈方弦 2026-11-28 §9.35/§9.41）。

为什么需要它：`acceptance_criteria` 是 **append-only** 字段 ⇒ 旧内容在前、新内容在后，
于是"字段名承诺现状、内容给的是历史"。实测 TSK-DEL-0661：现行 1207 字里，
开头的 `『A1–A5 判定：✅19 ❌0』` 与 `2948312f^` 都是**已作废**的旧条款，
而它排在第一位 —— 下一个读者先读到的是作废件。

判据（机器可判的三条）：
  C1 现行段 = `ac_versions[-1].new`（若无 ac_versions 则取字段本身）
  C2 字段内容必须以现行段**开头**且不得比它短 —— 否则说明字段被绕过 ac_versions 直接改过
  C3 历史段数 = len(ac_versions)-1，逐段打印 at/by/reason/长度摘要，**不打印全文**（避免又一次"读历史当现值"）

rc：0 = 现行/历史分层清楚｜20 = 字段被绕过 ac_versions 直接改（C2 失败）｜2 = 卡不存在
用法：python3 tools/ac-view.py --id TSK-DEL-0661 [--full-history]
"""

import json, os, sys
# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

REG = os.environ.get("TASK_REGISTRY") or os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "task-registry.jsonl")


def rows_of(path, tid):
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("id") == tid:
                out.append(d)
    return out


def main():
    ap = _UP()
    ap.add_argument("--id", required=True)
    ap.add_argument("--registry", default=REG)
    ap.add_argument("--full-history", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rs = rows_of(a.registry, a.id)
    if not rs:
        print(json.dumps({"ok": False, "code": "E_CARD_NOT_FOUND", "id": a.id}, ensure_ascii=False))
        return 2
    row = rs[-1]
    cur = str(row.get("acceptance_criteria") or "")
    vers = [v for v in (row.get("ac_versions") or []) if isinstance(v, dict)]
    now = str((vers[-1].get("new") if vers else cur) or "")
    c2 = bool(now) and cur.startswith(now) and len(cur) >= len(now)
    payload = {
        "ok": c2, "id": a.id, "at": row.get("updated_ts"),
        "current_len": len(cur), "current_is_last_version": cur == now if vers else True,
        "versions": len(vers),
        # ★ 陈方弦 2026-11-29T04:19 §二/§三 的镜像：本件 C3 写「历史段数 = len(ac_versions)-1」，
        #   文本报表照做（打印 2 段），而 json 的 `history` 原来把**现行段**也算进去了（3 条）——
        #   同一个词在两处指不同东西，正是本件要防的「字段名承诺现状、内容给的是历史」的**镜像版本**：
        #   **字段名叫 history，内容却含现在。** ⇒ `history` 只留历史（不含现行段），现行段单列 `current_version`。
        "history": [{"v": i, "at": v.get("at"), "by_session": v.get("by_session"),
                     "reason": (v.get("reason") or "")[:60],
                     "old_len": len(v.get("old") or ""), "new_len": len(v.get("new") or "")}
                    for i, v in list(enumerate(vers, 1))[:-1]],
        "history_n": max(len(vers) - 1, 0),
        "current_version": ({"v": len(vers), "old_len": len(vers[-1].get("old") or ""),
                             "new_len": len(vers[-1].get("new") or ""),
                             "by_session": vers[-1].get("by_session")} if vers else None),
        "history_rule": "history 不含现行段（历史段数 = len(ac_versions)-1），与文本报表 C3 同口径",
        "current": now if a.json else now[:400],
        "code": None if c2 else "E_AC_BYPASSED_VERSIONS",
    }
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0 if c2 else 20
    print("[ac-view] %s @%s｜字段 %d 字｜ac_versions %d 段" % (a.id, row.get("updated_ts"), len(cur), len(vers)))
    print("[ac-view] ── 现行条款（最后一段，%d 字）────────────" % len(now))
    print(now if (a.full_history or len(now) <= 400) else now[:400] + "…")
    if len(vers) > 1:
        print("[ac-view] ── 历史条款（%d 段，**不许当判据用**）──────" % (len(vers) - 1))
        for i, v in enumerate(vers[:-1], 1):
            print("  v%d at=%s by=%s old=%d→new=%d｜%s"
                  % (i, v.get("at") or "(无时刻)", str(v.get("by_session") or "")[:18],
                     len(v.get("old") or ""), len(v.get("new") or ""), (v.get("reason") or "")[:50]))
    if not c2:
        print("[ac-view] 🔴 E_AC_BYPASSED_VERSIONS：字段内容不以现行段开头/被直接改过 ⇒ 现值不可信")
        return 20
    print("[ac-view] ✅ 现行/历史分层清楚（C1/C2 通过）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
