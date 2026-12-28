#!/usr/bin/env python3
"""TSK-DEL-0499 AC4：给「未经 C1–C5 就 closed」的历史单打留痕标记（append-only）。

不重开、不改状态、不动 owner；只在台账追加一行，带 `legacy_closure` 字段：
  {disposition, reason, prev_status, evidence_ref, by, ts}   ← VP 2026-11-24 05:36 定的字段名
disposition（**处置动作**，不是"我没处置"的标签）：
  - superseded ：该单的 closed 行已被后来的口径取代，不再补核验（历史留痕）
  - backfill   ：有回执且有 deliverable ⇒ 交第二席按 done→closed 重走（附 evidence_ref 指向回执）
reason：
  - no_prior_row              台账里该 id 没有更早的行（无前态，无法证明曾过 done）
  - no_receipt                有前态但无回执
  - no_deliverables           有回执但无 deliverables
  - owner_left                **必须附编制变更/会话不存在的可核证据**（VP 硬要求），否则不许用
  - has_receipt_and_deliverables   可回填
ts：由 `datetime.now().astimezone().isoformat(timespec="seconds")` 生成（等同 date -Iseconds），禁止手写。

用法：
  python3 tools/task-mark-legacy-closure.py --list                 # 只看，不写
  python3 tools/task-mark-legacy-closure.py --apply --by 陈小九      # 真写（追加行）
校验（--apply 结束时自动跑）：打完标记的单数必须等于清单数，否则 exit 3。
"""
import argparse, json, os, glob, sys, datetime, collections
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from write_commit import commit_ledger  # TSK-DEC-0684：统一提交原语

ROOT = "/home/cx/dptest"
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
CATS = ("DEL", "GRV", "DSH", "COG")

def load():
    rows = []
    for i, l in enumerate(open(REG, encoding="utf-8"), 1):
        l = l.strip()
        if not l:
            continue
        try:
            rows.append((i, json.loads(l)))
        except Exception:
            continue
    return rows

def cat_of(tid):
    p = str(tid).split("-")
    return p[1] if len(p) > 1 else "?"

def classify():
    hist = {}
    for ln, d in load():
        tid = d.get("id")
        if tid:
            hist.setdefault(tid, []).append((ln, d))
    out = []
    for tid, h in hist.items():
        if cat_of(tid) not in CATS:
            continue
        last_ln, last = h[-1]
        if d_get(last, "status") != "closed":
            continue
        if last.get("legacy_closure"):
            continue
        prev_status, prev_ln = None, None
        for ln, d in reversed(h[:-1]):
            if d_get(d, "status") == "closed":
                continue
            prev_status, prev_ln = d_get(d, "status"), ln
            break
        if prev_status in ("done", "verified"):
            continue
        receipt = glob.glob(os.path.join(ROOT, "data/*/outbox/%s.json" % tid))
        dels = last.get("deliverables") or []
        if prev_status is None:
            disp, reason = "superseded", "no_prior_row"
        elif receipt and dels:
            disp, reason = "backfill", "has_receipt_and_deliverables"
        elif not receipt:
            # owner_left 不许凭印象：只有当该单 owner 在编制表里已不存在、且有可核证据时才用它
            disp, reason = "superseded", ("owner_left" if _owner_gone(last.get("owner")) else "no_receipt")
        else:
            disp, reason = "superseded", "no_deliverables"
        out.append({"id": tid, "prev_status": prev_status or "<无前态>", "prev_line": prev_ln,
                    "closed_line": last_ln, "disposition": disp, "reason": reason,
                    "has_receipt": bool(receipt), "deliverables": len(dels),
                    "evidence_ref": (receipt[0].replace(ROOT + "/", "") if receipt
                                     else "reports/evidence/tsk-del-0499/affected-70.csv")})
    out.sort(key=lambda r: (r["disposition"], r["reason"], r["id"]))
    return out

ROSTER = os.path.join(ROOT, "reports", "smartag-roster.json")

def _owner_gone(owner):
    """owner_left 的**可核证据**：owner 在编制表里查不到，且该系 name/session_id 均不匹配。
    返回 True 才允许写 owner_left；否则退化为 no_receipt（VP：这个 reason 最容易被用来合法地不干活）。"""
    if not owner:
        return False
    try:
        blob = json.load(open(ROSTER, encoding="utf-8"))
    except Exception:
        return False
    seats = blob.get("seats") if isinstance(blob, dict) else blob
    if not isinstance(seats, (list, dict)):
        return False
    it = seats.values() if isinstance(seats, dict) else seats
    for sv in it:
        if isinstance(sv, dict):
            names = {str(sv.get(k)) for k in ("ag", "ag_id", "name", "seat", "session_id") if sv.get(k)}
            if str(owner) in names:
                return False
    return True


def d_get(d, k):
    return str(d.get(k)) if d.get(k) is not None else None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--by", default="陈小九")
    a = ap.parse_args()
    items = classify()
    cnt = collections.Counter(r["disposition"] for r in items)
    cnt2 = collections.Counter(r["reason"] for r in items)
    print(json.dumps({"total": len(items), "by_disposition": dict(cnt), "by_reason": dict(cnt2)}, ensure_ascii=False))
    if a.list or not a.apply:
        for r in items:
            print("%-11s %-18s %-14s prev=%-12s L%s→L%s"
                  % (r["disposition"], r["reason"], r["id"], r["prev_status"], r["prev_line"], r["closed_line"]))
        return 0
    # 只有 legacy_* 打标；backfillable 交第二席补核验，本工具不碰
    # 两种处置都留痕：superseded 记"已被取代"，backfill 记"交第二席重走"（VP 取①，不自行补 C1–C5）
    todo = [r for r in items if r["disposition"] in ("superseded", "backfill")]
    if not todo:
        print("无可打标项")
        return 0
    hist = {}
    for ln, d in load():
        tid = d.get("id")
        if tid:
            hist[tid] = (ln, d)
    ts = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    # 并发安全：一次 flock + 单次 write，避免与其他会话的追加交错
    import fcntl
    blob = ""
    for r in todo:
            ln, row = hist[r["id"]]
            new = dict(row)
            new["legacy_closure"] = {
                "disposition": r["disposition"],
                "reason": r["reason"],
                "prev_status": r["prev_status"],
                "closed_line": r["closed_line"],
                "evidence_ref": r["evidence_ref"],
                "note": ("TSK-DEL-0499 AC4：该单 closed 未经 C1–C5 谓词（直跳）。不重开、不改状态，只留痕。"
                         + ("处置=已被取代（不补核验）。" if r["disposition"] == "superseded"
                            else "处置=交第二席按 done→closed 重走（执行席不自行补 C1–C5，避免自证）。")),
                "by": a.by, "ts": ts,
            }
            blob += json.dumps(new, ensure_ascii=False) + "\n"
    with open(REG, "a", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(blob)
        f.flush()
        fcntl.flock(f, fcntl.LOCK_UN)
    # task=None 是**有理由的**：本处一次写多张卡（批处理），没有单一卡片上下文。
    # 按 VP 2026-11-29T19:23 裁：无 task 上下文 ⇒ 静默不做（不告警、不产生待提交记录）。
    # ⇒ 这里刻意不传 task：传任意一张都会给那张卡记上不属于它的提交。
    commit_ledger(REG)  # TSK-DEC-0684 AC⑥：落盘即提交（失败只落清单，不拒写）
    # 校验：打完标记的单数 == 清单里 legacy_* 数
    marked = 0
    got = {}
    for ln, d in load():
        if d.get("legacy_closure"):
            lc = d["legacy_closure"]
            got[d.get("id")] = lc.get("disposition") or lc.get("kind")   # 兼容 05:05 那批旧字段
    marked = sum(1 for r in todo if got.get(r["id"]) == r["disposition"])
    print(json.dumps({"applied": len(todo), "verified": marked}, ensure_ascii=False))
    return 0 if marked == len(todo) else 3

if __name__ == "__main__":
    sys.exit(main())
