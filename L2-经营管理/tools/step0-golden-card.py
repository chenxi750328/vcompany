#!/usr/bin/env python3
"""STEP0 金卡复核：在生产台账里找「三席真闭环」的卡，并逐条验它够不够格。

为什么需要：八判据里的 ⑤ 是沙箱里造的闭环（可复算，但**不是生产卡**）；
验收人要能回答一句「你们真有一张生产卡，派单方≠执行方≠核验方，交付物齐全，关单落账吗」。
本工具只读生产台账，不改任何东西；找不到合格卡就 rc=1（不许拿沙箱结果冒充生产证据）。

金卡判据（全部满足才算）：
  G1 status=closed 且 closed_ts 非空
  G2 派单方 dispatcher_ag 非空，且 ≠ 执行方 owner_seat
  G3 核验方 verified_by_ag 非空，且 ∉ {owner_seat, dispatcher_ag}（第二席核验，不是自签）
  G4 deliverables 非空且每条带 path（有 commit 更好）
  G5 台账里该 id 的行数 ≥2（有流转，不是一次写入）
用法：--verify（默认）｜--json｜--task <id>（只验一张）
"""
import argparse, json, os, sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.environ.get("TASK_REGISTRY") or os.path.join(BASE, "data", "task-registry.jsonl")


def load():
    rows = []
    with open(REG, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    pass
    return rows


def judge(card, n_rows):
    fails = []
    if card.get("status") != "closed":
        fails.append("G1 非 closed")
    # G1 的时间证据：优先 closed_ts（2026-12-02 起写入）；更早的卡没有该字段，
    # 退用「closed 那一行自己的 updated_ts」（它就是关单那次写入的时刻）。
    # 不追认、不回填 —— 只如实标注时间来源，避免用"回填的时间戳"冒充证据。
    ts_src = "closed_ts" if card.get("closed_ts") else ("updated_ts(legacy)" if card.get("updated_ts") else None)
    if not ts_src:
        fails.append("G1 无时间证据（closed_ts 与 updated_ts 都空）")
    disp, owner = card.get("dispatcher_ag"), card.get("owner_seat")
    if not disp:
        fails.append("G2 无派单方")
    elif disp == owner:
        fails.append("G2 派单方 == 执行方（自己派给自己）")
    ver = card.get("verified_by_ag")
    if not ver:
        fails.append("G3 无核验方")
    elif ver in (owner, disp):
        fails.append("G3 核验方 ∈ {执行方, 派单方}（自签）")
    dv = card.get("deliverables")
    if not dv:
        fails.append("G4 交付物空")
    else:
        if isinstance(dv, str):
            dv = [{"path": dv}]
        bad = [d for d in dv if not (isinstance(d, dict) and d.get("path"))]
        if bad:
            fails.append("G4 交付物缺 path（%d 条）" % len(bad))
    if n_rows < 2:
        fails.append("G5 台账只有 1 行（无流转）")
    return fails, ts_src


def negctl():
    """造 4 张"只差一格"的卡，逐张要求判红（缺一判红 ⇒ 判据太松）。"""
    import tempfile, subprocess
    gold = {"id": "T-BASE", "status": "closed", "closed_ts": "2026-12-02T00:00:00+08:00",
            "dispatcher_ag": "甲", "owner_seat": "乙", "verified_by_ag": "丙",
            "deliverables": [{"path": "reports/x.md", "commit": "abc1234"}], "updated_ts": "2026-12-02T00:00:00+08:00"}
    cases = [
        ("a_自签核验", dict(gold, **{"id": "T-A", "verified_by_ag": "乙"}), "G3"),
        ("b_派单派给自己", dict(gold, **{"id": "T-B", "dispatcher_ag": "乙"}), "G2"),
        ("c_无交付物", dict(gold, **{"id": "T-C", "deliverables": None}), "G4"),
        ("d_无核验方", dict(gold, **{"id": "T-D", "verified_by_ag": None}), "G3"),
    ]
    d = tempfile.mkdtemp(prefix="gold-")
    reg = os.path.join(d, "reg.jsonl")
    ok = bad = 0
    print("[negctl] 4 张差一格的卡，每张都必须判不合格")
    for name, card, want in cases:
        with open(reg, "w", encoding="utf-8") as f:
            f.write(json.dumps(card, ensure_ascii=False) + "\n")
            f.write(json.dumps(dict(card, status="closed"), ensure_ascii=False) + "\n")
        r = subprocess.run([sys.executable, os.path.abspath(__file__), "--task", card["id"], "--json"],
                           capture_output=True, text=True, env=dict(os.environ, TASK_REGISTRY=reg))
        out = (r.stdout or "").strip()
        j = json.loads(out.splitlines()[-1]) if out.startswith("{") else {}
        hit = any(want in x for x in j.get("fails", []))
        print(("  ✅ " if (r.returncode == 1 and hit) else "  ❌ ") + "%s ⇒ rc=%d 点名 %s" % (name, r.returncode, want))
        ok, bad = ok + (1 if (r.returncode == 1 and hit) else 0), bad + (0 if (r.returncode == 1 and hit) else 1)
    # 正控：合格卡必须绿（证明判据不是"永远红"）
    with open(reg, "w", encoding="utf-8") as f:
        f.write(json.dumps(dict(gold, id="T-OK"), ensure_ascii=False) + "\n")
        f.write(json.dumps(dict(gold, id="T-OK"), ensure_ascii=False) + "\n")
    r = subprocess.run([sys.executable, os.path.abspath(__file__), "--task", "T-OK", "--json"],
                       capture_output=True, text=True, env=dict(os.environ, TASK_REGISTRY=reg))
    print(("  ✅ " if r.returncode == 0 else "  ❌ ") + "[正控] 合格卡 ⇒ rc=%d（不是永远红）" % r.returncode)
    ok, bad = ok + (1 if r.returncode == 0 else 0), bad + (0 if r.returncode == 0 else 1)
    print("\n负控结果：%d 按期望 / %d 不符合（沙箱 %s）" % (ok, bad, d))
    return 0 if bad == 0 else 1


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--task")
    ap.add_argument("--limit", type=int, default=0, help="只报前 N 张合格金卡")
    ap.add_argument("--negctl", action="store_true",
                    help="负控：在夹具台账里造 4 张「差一格」的卡，每一张都必须被判不合格")
    a = ap.parse_args()

    if a.negctl:
        return negctl()

    rows = load()
    last, cnt = {}, {}
    for r in rows:
        tid = r.get("id")
        if not tid:
            continue
        last[tid] = r
        cnt[tid] = cnt.get(tid, 0) + 1

    if a.task:
        card = last.get(a.task)
        if not card:
            print("❌ 台账查不到 %s" % a.task, file=sys.stderr)
            return 1
        fails, ts_src = judge(card, cnt.get(a.task, 0))
        out = {"task": a.task, "verdict": "金卡 ✅" if not fails else "不合格 ❌",
               "fails": fails,
               "card": {k: card.get(k) for k in ("status", "dispatcher_ag", "owner_seat",
                                                 "verified_by_ag", "closed_ts")},
               "rows": cnt.get(a.task, 0), "time_source": ts_src}
        if a.json:
            print(json.dumps(out, ensure_ascii=False))
        else:
            print("%s %s" % (a.task, out["verdict"]))
            for f in fails:
                print("  - " + f)
            if not fails:
                print("  派单 %s → 执行 %s → 核验 %s｜closed_ts %s｜台账 %d 行"
                      % (card.get("dispatcher_ag"), card.get("owner_seat"),
                         card.get("verified_by_ag"), card.get("closed_ts"), cnt.get(a.task, 0)))
        return 0 if not fails else 1

    golden = []
    for tid, card in last.items():
        if card.get("status") != "closed":
            continue
        _f, _ts = judge(card, cnt.get(tid, 0))
        if not _f:
            card["_time_source"] = _ts
            golden.append(card)
    golden.sort(key=lambda c: c.get("closed_ts") or c.get("updated_ts") or "")

    mine = [c for c in golden if c.get("dispatcher_ag") == "chenxiaojiu"]
    out = {"registry": REG, "closed_cards": sum(1 for c in last.values() if c.get("status") == "closed"),
           "golden": len(golden), "golden_by_chenxiaojiu": len(mine),
           "time_sources": {src: sum(1 for c in golden if c.get("_time_source") == src)
                            for src in ("closed_ts", "updated_ts(legacy)")},
           "latest": [{k: c.get(k) for k in ("id", "dispatcher_ag", "owner_seat", "verified_by_ag", "closed_ts")}
                      for c in (mine or golden)[-5:]]}
    if a.json:
        print(json.dumps(out, ensure_ascii=False))
    else:
        print("生产台账：closed %d 张｜金卡（三席真闭环、交付物齐全、有流转）%d 张｜其中我派单 %d 张"
              % (out["closed_cards"], out["golden"], out["golden_by_chenxiaojiu"]))
        for c in (mine or golden)[-5:]:
            print("  %-16s 派单 %-13s 执行 %-13s 核验 %-13s %s"
                  % (c.get("id"), c.get("dispatcher_ag"), c.get("owner_seat"),
                     c.get("verified_by_ag"), c.get("closed_ts")))
    return 0 if golden else 1


if __name__ == "__main__":
    sys.exit(main())
