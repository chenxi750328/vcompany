#!/usr/bin/env python3
"""rul-bind.py —— 把台面上的 RUL-* 卡绑到台账孪生（口径 A，VP 2026-11-21）。

为什么需要它：
    台面上 10 张 `RUL-*` 卡**在台账里 0 命中**，所以「状态以台账终态为准」这条规则
    对它们永不触发 —— 裁过多少次都会永久滞留台面。
    实测：`RUL-INDEPENDENT-REVIEW-ASSIGN-20261028-015558` 的孪生 `TSK-DEC-0033`
    28 天前已 closed，判词「告警/执行类，VP 自行处理，不占总裁待裁队列」。

绑定表真源：reports/rul-binding.jsonl（append-only，每行 {rul_id, task_id, evidence, by, ts}）
    —— 存在理由是今晚反复吃到的教训：**凭证不能只落派生件，派生件会被重写。**

纪律：
    · --evidence 必须存在（写一个不存在的路径比不写更坏，它看起来有凭证）
    · 台账里必须真有这个 task_id，且标题与 RUL 卡标题高度相似才允许绑（防手滑绑错）
      —— 相似度不够时用 --force 并写 --reason，两者必填其一

用法：
    python3 tools/rul-bind.py --rul RUL-XXX --twin TSK-DEC-0033 --evidence reports/evidence/xx.md
    python3 tools/rul-bind.py --list                 # 列出全部绑定
    python3 tools/rul-bind.py --candidates           # 列出未绑定的 RUL 卡 + 疑似孪生（只读建议）
"""
import argparse
import datetime
import difflib
import json
import os
import sys

ROOT = "/home/cx/dptest"
BINDING = os.environ.get("RUL_BINDING") or os.path.join(ROOT, "reports", "rul-binding.jsonl")
REGISTRY = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data", "task-registry.jsonl")
MIN_RATIO = 0.75          # 标题相似度门槛（difflib.SequenceMatcher）


def now_iso():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load_registry():
    by = {}
    with open(REGISTRY, encoding="utf-8", errors="replace") as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            if r.get("id"):
                by[str(r["id"])] = r       # 后行覆盖前行
    return by


def load_bindings():
    out = {}
    try:
        with open(BINDING, encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                if r.get("rul_id") and r.get("task_id"):
                    out[str(r["rul_id"])] = r
    except FileNotFoundError:
        pass
    return out


def board_cards():
    """从发布端只读拿当前台面上的 RUL 卡（不改任何东西）。"""
    import urllib.request
    base = os.environ.get("BOARD_BASE", "http://127.0.0.1:8300")
    d = json.load(urllib.request.urlopen(f"{base}/api/president-todo", timeout=30))
    out = {}
    for sec in ("president_items", "incomplete_items", "orphan_rul_items"):
        for x in d.get(sec) or []:
            i = str(x.get("id") or "")
            if i.startswith("RUL-"):
                out[i] = x
    return out


def candidates():
    reg = load_registry()
    cards = board_cards()
    binds = load_bindings()
    rows = []
    for cid, c in sorted(cards.items()):
        if cid in binds:
            continue
        t = str(c.get("title") or "")
        best, ratio = None, 0.0
        for tid, r in reg.items():
            rt = str(r.get("title") or "")
            if not t or not rt:
                continue
            q = difflib.SequenceMatcher(None, t, rt).ratio()
            if q > ratio:
                best, ratio = tid, q
        rows.append({"rul_id": cid, "title": t[:60],
                     "suspected_twin": best if ratio >= MIN_RATIO else None,
                     "ratio": round(ratio, 2),
                     "twin_status": (reg.get(best) or {}).get("status") if best and ratio >= MIN_RATIO else None})
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--rul")
    ap.add_argument("--twin")
    ap.add_argument("--evidence")
    ap.add_argument("--by", default="chenxiaojiu")
    ap.add_argument("--force", action="store_true", help="标题不像也允许绑（必须同时给 --reason）")
    ap.add_argument("--reason", default="")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--candidates", action="store_true")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    if a.list:
        b = load_bindings()
        if a.json:
            print(json.dumps(list(b.values()), ensure_ascii=False, indent=2))
            return 0
        print(f"绑定 {len(b)} 条（{BINDING}）")
        for r in b.values():
            print(f"  {r['rul_id']} → {r['task_id']}  evidence={r.get('evidence')} by={r.get('by')} at={r.get('ts')}")
        return 0

    if a.candidates:
        rows = candidates()
        if a.json:
            print(json.dumps(rows, ensure_ascii=False, indent=2))
            return 0
        print(f"未绑定的 RUL 卡 {len(rows)} 张（疑似孪生只是建议，绑定需人确认）：")
        for r in rows:
            print(f"  {r['rul_id']}")
            print(f"     标题 {r['title']}")
            print(f"     疑似孪生 {r['suspected_twin'] or '（无，ratio<%.2f）' % MIN_RATIO}"
                  f" ratio={r['ratio']} status={r['twin_status']}")
        return 0

    # ---- 绑定 ----
    problems = []
    if not (a.rul and a.twin):
        problems.append("必须同时给 --rul 与 --twin")
    if not a.evidence:
        problems.append("必须给 --evidence（凭证路径）")
    elif not os.path.exists(a.evidence):
        problems.append(f"evidence 路径不存在: {a.evidence}")
    if a.force and not a.reason:
        problems.append("--force 必须同时给 --reason（说明为什么不看标题相似度）")
    reg = load_registry()
    if a.twin and a.twin not in reg:
        problems.append(f"台账查无 {a.twin}（绑到不存在的单等于没绑）")
    if problems:
        print(json.dumps({"status": "rejected", "code": "E_RUL_BIND_PROBLEMS",
                          "problems": problems, "rc": 20}, ensure_ascii=False))
        return 20

    cards = board_cards()
    card = cards.get(a.rul) or {}
    if not card:
        print(json.dumps({"status": "rejected", "code": "E_RUL_CARD_ABSENT",
                          "problems": [f"台面上没有 {a.rul}（或它已不在待裁区）"], "rc": 20},
                         ensure_ascii=False))
        return 20
    ratio = difflib.SequenceMatcher(None, str(card.get("title") or ""),
                                    str(reg[a.twin].get("title") or "")).ratio()
    if ratio < MIN_RATIO and not a.force:
        print(json.dumps({"status": "rejected", "code": "E_TITLE_RATIO_LOW", "rc": 20,
                          "problems": [f"标题相似度 {ratio:.2f} < {MIN_RATIO}，疑似绑错；"
                                       f"确认无误请加 --force --reason '<为什么>'"],
                          "rul_title": str(card.get("title") or "")[:120],
                          "twin_title": str(reg[a.twin].get("title") or "")[:120]}, ensure_ascii=False))
        return 20

    row = {"rul_id": a.rul, "task_id": a.twin, "evidence": os.path.abspath(a.evidence),
           "by": a.by, "ts": now_iso(), "title_ratio": round(ratio, 2),
           "forced": bool(a.force), "reason": a.reason,
           "twin_status": str(reg[a.twin].get("status") or "")}
    os.makedirs(os.path.dirname(BINDING), exist_ok=True)
    with open(BINDING, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print(json.dumps({"status": "bound", **row}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
