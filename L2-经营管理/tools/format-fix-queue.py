#!/usr/bin/env python3
"""format-fix-queue.py — 「待 VP 补全」队列的状态入口（VP 2026-11-21 判据）。

背景：发布端（stage-president-item.py / serve.py）把格式不合规的卡写进
`reports/pending-format-fix.jsonl`，然后**卡就从台面消失**：
  · 文件层 pending-rulings.json 里还留着旧卡 → 生成器认为「已在台面」不再新增
  · API 合规门判它不合格 → 移出 president_items
  ⇒ 提交方零通知、VP 看不见、总裁更看不见。今天在同一个洞上栽了两次（0385、0373）。

VP 的判据：**「待补全」不是状态，是待办 —— 它必须有负责人看得见的入口。**

本工具就是那个入口：不猜、不改文件，按「这张卡现在到底在哪里」给每行派一个去向。
  visible     台面上的 president_items 里有它
  incomplete  合规门挡住的 incomplete_items 里有它（总裁能看到「待补全」标记）
  archived    溢出归档里（archived_items）
  ruled       已有裁决记录
  unresolved  ★上面都不在 —— 这才是真正需要 VP 动手补全的
"""
import datetime
import json
import os
import sys
from collections import Counter

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

# BASE 可用 FAKE_BASE 覆盖 —— 让"新增会不会报警"能用**临时目录里的假数据**验，
# 不必往生产队列里塞测试行（今天立的那条规则：验证行为的动作不许拿生产当靶子）。
BASE = os.environ.get("FAKE_BASE") or "/home/cx/dptest"
QUEUE = f"{BASE}/reports/pending-format-fix.jsonl"
# ★★ 2026-11-29T19:4x（总裁「VP 队列要爆炸了」）：这个队列原来**只有入水口没有出水口**。
#   出水 = 把"格式不合规"退回**提交方**（那是提交方的活），写 append-only 台账 format-fix-drain.jsonl。
#   本工具读它，把已退回的从 VP 的 unresolved 里去掉 —— **不是删行，是换收件人**。
DRAIN = os.environ.get("FAKE_DRAIN") or f"{BASE}/reports/format-fix-drain.jsonl"
BOARD = f"{BASE}/reviews-site/data/pending-rulings.json"
RULINGS = f"{BASE}/reports/president-rulings.jsonl"   # 散文裁决（无 id 字段）⇒ 不作判据，仅留档
# TSK-DEL-0406：判定「已裁」的真源 —— 总裁工作台点签的落盘产物（判据实现见 tools/ruling_signature.py）
SIGNS = os.environ.get("FORMAT_FIX_SIGNS") or f"{BASE}/reviews-site/data/ruling-signs.jsonl"
# 清账目标（VP 2026-11-21 定）：本周内 75 → ≤40，之后每周 -35；逾期由 VP 带清单报总裁。
WEEKLY_GOAL = 40
WEEKLY_DROP = 35
# 基线（VP 判法落地所必需）：队列本身只有 6 天历史，纯靠"7 天窗口"会把首周 67 条全算成新账
# ⇒ 首周增量≈总量，等于又变成"到处报警"。故以「基线时刻已在账上的 target」为老账分界：
#   基线里的 = 待清账（看板）；基线之后新出现的 = 新账（报警）。基线文件落 evidence，可复查。
BASELINE = f"{BASE}/reports/evidence/format-fix-baseline.json"


def _baseline():
    try:
        return set(json.load(open(BASELINE, encoding="utf-8")).get("targets") or [])
    except Exception:
        return None


def write_baseline(rows):
    tgt = sorted(r["target"] for r in rows if r["state"] == "unresolved")
    os.makedirs(os.path.dirname(BASELINE), exist_ok=True)
    json.dump({"taken_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
               "count": len(tgt), "targets": tgt,
               "note": "基线内的 unresolved = 老账（看板口径）；基线之后新进入的 = 新账（报警口径）"},
              open(BASELINE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return len(tgt)


def _rows():
    out = []
    if not os.path.exists(QUEUE):
        return out
    for ln in open(QUEUE, encoding="utf-8", errors="replace"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            continue
    return out


def _ids(items):
    """卡片 id 的候选键（不同年份的卡字段名不一样，别只认一个）。"""
    ids = set()
    for it in items or []:
        for k in ("id", "task_id", "target", "card_id"):
            v = it.get(k)
            if v:
                ids.add(str(v))
    return ids


def _registry_rows():
    """task-registry.jsonl 最新行（后出现的覆盖前面的），只用于取「行内裁决证据」。"""
    path = f"{BASE}/data/task-registry.jsonl"
    by_id, order, no_id = {}, [], []
    if not os.path.exists(path):
        return []
    for ln in open(path, encoding="utf-8", errors="replace"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln)
        except Exception:
            continue
        if not isinstance(r, dict):
            continue
        rid = r.get("id")
        if not rid:
            no_id.append(r)
            continue
        if rid not in by_id:
            order.append(rid)
        by_id[rid] = r
    return no_id + [by_id[i] for i in order]


def _ruled_ids():
    """「已裁」= 有总裁裁决证据。判据单点定义在 tools/ruling_signature.py（TSK-DEL-0406 AC①②）。

    证据只有两种来源（AC①）：ruling-signs.jsonl 的签名行；台账行内的裁决结论 + 总裁署名。
    **不读 registry.status** —— 旧实现读 `reports/president-rulings.jsonl`（散文裁决、无 id 字段）
    根本映射不回任务号，等于没有判据；拿 status 顶替就会静默吃掉卡（TSK-DEC-0372 事故）。
    """
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from ruling_signature import load_signs_file, is_ruled
    except Exception as _e:
        print(f"[warn] 判据不可用（{_e}）⇒ 按「无证据」处理（不摘卡）", file=sys.stderr)
        return set()
    signs, _stats = load_signs_file(SIGNS)
    ids = {str(k) for k in signs}
    for row in _registry_rows():
        if row.get("id") and is_ruled(row, signs):
            ids.add(str(row["id"]))
    return ids


def _drained():
    """drain 台账（append-only，同 target 末行胜）里被判为"退回提交方"的 target 集合。"""
    out = {}
    try:
        with open(DRAIN, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                out[str(r.get("target") or "")] = r.get("action")
    except OSError:
        return set()
    return {t for t, act in out.items() if act == "return_to_submitter"}


def classify():
    board = {}
    if os.path.exists(BOARD):
        board = json.load(open(BOARD, encoding="utf-8"))
    vis = _ids(board.get("president_items"))
    inc = _ids(board.get("incomplete_items"))
    arc = _ids(board.get("archived_items"))
    ruled = _ruled_ids()

    # 同一 target 可能被拒多次（每次一份 issue 清单）⇒ 取最后一行（最新原因）
    # 同时记「第一次被拒的时间」= 它进入这个队列的时刻（VP 2026-11-21：
    #   报警只看本周新增，所以必须区分「新账」和「老账」）
    drained = _drained()
    latest, first_ts = {}, {}
    for r in _rows():
        t = str(r.get("target") or r.get("id") or "")
        if not t:
            continue
        latest[t] = r
        ts = str(r.get("ts") or "")
        if ts and (t not in first_ts or ts < first_ts[t]):
            first_ts[t] = ts

    now = datetime.datetime.now().astimezone()
    out = []
    for t, r in latest.items():
        if t in vis:
            st = "visible"
        elif t in inc:
            st = "incomplete"
        elif t in arc:
            st = "archived"
        elif t in ruled:
            st = "ruled"
        elif t in drained:
            # ★ 已退回提交方：不再是 VP 的待办（但行还在台账里，append-only）
            st = "returned"
        else:
            st = "unresolved"
        try:
            age_h = round((now - datetime.datetime.fromisoformat(str(r.get("ts")))).total_seconds() / 3600, 1)
        except Exception:
            age_h = None
        ft = first_ts.get(t)
        try:
            age_first_h = round((now - datetime.datetime.fromisoformat(ft)).total_seconds() / 3600, 1) if ft else None
        except Exception:
            age_first_h = None
        out.append({"target": t, "state": st, "age_hours": age_h, "first_ts": ft,
                    "age_first_hours": age_first_h,
                    "is_new_7d": bool(st == "unresolved" and age_first_h is not None and age_first_h <= 24 * 7),
                    "ts": r.get("ts"), "title": r.get("title"),
                    "issues": r.get("issues"), "doc": r.get("doc")})
    out.sort(key=lambda x: (x["state"] != "unresolved", -(x["age_hours"] or 0)))
    return out


def main():
    ap = _UP()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--bootstrap-baseline", action="store_true",
                    help="把当前 unresolved 记成基线（首次接线时用一次）")
    ap.add_argument("--strict", action="store_true",
                    help="本周新增 unresolved > 0 ⇒ rc=1（巡检显式带；看增量不看存量）")
    a = ap.parse_args()

    rows = classify()
    if a.bootstrap_baseline:
        n = write_baseline(rows)
        print(f"基线已落：{BASELINE}（{n} 个 target 记为老账）")
        return 0
    cnt = Counter(r["state"] for r in rows)
    un = [r for r in rows if r["state"] == "unresolved"]
    base = _baseline()
    if base is None:
        # 没有基线就没法区分新老账 ⇒ 只用时间窗口，并显式说明这是退化的口径（不假装精确）
        new7 = [r for r in un if r.get("is_new_7d")]
        basis = "时间窗（无基线，退化口径）"
    else:
        new7 = [r for r in un if r["target"] not in base]
        basis = f"基线分界（基线 {len(base)} 条，{os.path.basename(BASELINE)}）"
    if a.json:
        print(json.dumps({"counts": dict(cnt),
                                            "returned_total": len([r for r in rows if r["state"] == "returned"]),
        "unresolved_total": len(un),
                          "unresolved_new_7d": len(new7),
                          "weekly_goal": WEEKLY_GOAL,
                          "rows": rows}, ensure_ascii=False, indent=1))
    else:
        print(f"待补全队列：{len(rows)} 个 target（同一 target 多次被拒只算一次）")
        for st in ("unresolved", "returned", "incomplete", "visible", "archived", "ruled"):
            n = cnt.get(st, 0)
            mark = "★" if st == "unresolved" else " "
            print(f" {mark} {st:11s} {n}")
        # VP 2026-11-21 判法：报警看增量，看板看总量。
        #   「老账挂在 rc 上，第一天就会有人把这条判据关掉 —— 之后新账发生也没人知道。」
        print(f"\n 新增（{basis}）：{len(new7)}  ← 报警只看这个数")
        print(f" 总量 {len(un)}（待清账，看板口径，不进 rc）"
              f"｜本周目标 ≤{WEEKLY_GOAL}（每周 -{WEEKLY_DROP}，逾期由 VP 带清单报总裁）")
        if new7:
            print("\n⚠️ 新增（这几张要人马上接）：")
            for r in new7[:10]:
                print(f"  {r['target']:44s} 进入 {r['age_first_hours']}h 前｜{str(r['title'])[:34]}")
        if un:
            print("\n老账（不报警，但必须在看板上可见）：")
            for r in [x for x in un if x.get("target") in base][:8] if base is not None else [x for x in un if not x.get("is_new_7d")][:8]:
                print(f"  {r['target']:44s} 挂着 {r['age_first_hours']}h｜{str(r['title'])[:34]}")
                if r["issues"]:
                    print(f"      缺：{str(r['issues'])[:110]}")
    # ★ 2026-12-04 19:5x（CTO，测试席 chat-20261204-191516 定位）：**默认 rc=0 等于"存量没人看"**。
    #   实测：unresolved 76 ｜新增 55 ｜最老 399.6h；默认只报增量 ⇒ 76 条存量在任何日常巡检里永远不响。
    #   口径改成：默认就判「存量而且老」——unresolved > 0 且最老者 > 168h（一周）⇒ rc=1。
    #   --strict 保留（本周新增 > 0 即红，比默认更紧），两者取或。
    #   ★ 三格必须先打：unresolved ｜ 新增 ｜ 最老——否则读者不知道红的是新账还是陈账。
    _oldest = max([r.get("age_first_hours") or 0 for r in un], default=0)
    print("\n【三格】unresolved = %d ｜本周新增 = %d ｜最老 = %.1fh" % (len(un), len(new7), _oldest))
    if (len(un) > 0 and _oldest > 168) or a.strict and new7:
        if len(un) > 0 and _oldest > 168:
            print("结论：存量 %d 条、最老 %.1fh（> 168h）⇒ rc=1（不是新账，但已经挂了一周以上）"
                  % (len(un), _oldest))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
