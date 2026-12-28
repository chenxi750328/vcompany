#!/usr/bin/env python3
"""任务图提取器（只读）—— tools/task-graph.py

背景（2026-11-21 总裁）：
  「这状态机里少了一个异常状态，需要走总裁或者 VP 组织 CCB 评审，这个异常能在图上表示出来么？
    事先可能不知道啊，动态图啊。」

现状对账（为什么需要这个工具）：
  data/task-registry.jsonl 3,766 行 → 788 个唯一任务，但：
    blocked_by 有值 1 行 ｜ depends_on 0 行 ｜ stage/phase 4 行
  ⇒ 这是一张**没有边的表**，调度器无法算"就绪集"，只能人肉每 30 分钟扫。

输出文件约定（2026-11-21 与 VP 撞过一次，见 reports/exception-graph.json）：
  reports/task-graph.json      ← 本工具产出：全量 registry 图（788 节点）
  reports/exception-graph.json ← VP 产出的例外叠加层（1 根因节点 + 119 边），不要覆盖

本工具做三件只读的事：
  ① 把 registry 变成节点（work / gate / exception / duty）
  ② 回填边：escalates_from（工作节点 → 决策单）、supersedes（裁决派生新单）、blocks
     —— 例外节点不再"事先声明"，而是**运行时插入**：只要 registry 里出现 DEC 单，
        就从它提到的 TSK 反推一条 escalates_from 边。这就是动态图。
  ③ 出指标：例外覆盖率、裁决停留时长、无主集、静默集、就绪集

不做：不写 registry、不改任何台账、不建单。
用法：
  python3 tools/task-graph.py --scan
  python3 tools/task-graph.py --scan --backfill-exceptions --json reports/task-graph.json
"""
import argparse
import collections
import datetime as dt
import json
import os
import re
import statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG = os.path.join(ROOT, "data", "task-registry.jsonl")
OUT_JSON = os.path.join(ROOT, "reports", "task-graph.json")
OUT_MD = os.path.join(ROOT, "reports", "graph-view.md")

WORK_PREFIX = ("DEL", "DEV", "TEST", "DSH", "COG", "ECO", "REQ", "ARC")
EXC_PREFIX = ("DEC",)
DUTY_PREFIX = ("GRV",)
TSK_RE = re.compile(r"TSK-(DEL|DEV|TEST|DSH|COG|ECO|REQ|ARC|DEC)-(\d{3,4})")

# 阶段启发式（registry 里 stage/phase 只有 4 行，先从标题/子类型推）
PHASE_RULES = [
    ("TR1-需求", r"需求分析|TR1|OR 登记|入 tr1"),
    ("TR1-设计", r"架构设计|ARCH|设计稿"),
    ("TR2-分解", r"TR2|SR|接口|追溯"),
    ("R1-定位", r"定位|复现|根因"),
    ("R2-修复", r"修复|独占复跑|改代码|落地"),
    ("R3-验收", r"验收|门禁|判据|复核"),
    ("R4-仲裁", r"裁决|裁定|CCB|打回|争议"),
    ("交付", r"交付|关单|归档|发布"),
]


def iso2dt(s):
    """容错解析：naive 时间按本机时区补上，避免和 aware now 相减报错"""
    try:
        d = dt.datetime.fromisoformat(str(s))
    except Exception:
        return None
    if d.tzinfo is None:
        d = d.astimezone()
    return d


def load_latest(path):
    """append-only 日志 → 每个 id 的最新一行（同一 id 后写覆盖前写）"""
    latest = {}
    order = []
    bad = 0
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except Exception:
                bad += 1
                continue
            tid = r.get("id") or r.get("task_id")
            if not tid:
                continue
            if tid not in latest:
                order.append(tid)
            latest[tid] = r
    return latest, order, bad


def kind_of(tid):
    m = re.match(r"TSK-([A-Z]+)-", tid or "")
    p = m.group(1) if m else "?"
    if p in EXC_PREFIX:
        return "exception"
    if p in DUTY_PREFIX:
        return "duty"
    return "work"


def phase_of(row):
    blob = " ".join(str(row.get(k) or "") for k in ("sub_type", "title", "note", "category"))
    for name, pat in PHASE_RULES:
        if re.search(pat, blob, re.I):
            return name
    return "未标注"


def refs_in(row, skip_self=None):
    blob = " ".join(str(row.get(k) or "") for k in ("title", "note", "description", "ref", "context"))
    out = []
    for m in TSK_RE.finditer(blob):
        tid = "TSK-%s-%s" % (m.group(1), m.group(2))
        if tid != skip_self and tid not in out:
            out.append(tid)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--backfill-exceptions", action="store_true")
    ap.add_argument("--json", default=OUT_JSON)
    ap.add_argument("--md", default=OUT_MD)
    ap.add_argument("--silent-hours", type=float, default=48.0)
    ap.add_argument("--sla-hours", type=float, default=24.0)
    a = ap.parse_args()

    latest, order, bad = load_latest(REG)
    now = dt.datetime.now(dt.timezone.utc).astimezone()

    nodes = {}
    for tid in order:
        r = latest[tid]
        k = kind_of(tid)
        st = r.get("status") or "?"
        nodes[tid] = {
            "id": tid,
            "kind": k,
            "state": st,
            "phase": phase_of(r) if k == "work" else (r.get("sub_type") or st),
            "owner": r.get("owner_seat") or None,
            "title": (r.get("title") or "")[:80],
            "created": r.get("created_ts"),
            "updated": r.get("updated_ts"),
            "superseded_by": None,
        }

    # ---- 边 ----
    edges = []
    seen = set()

    def add_edge(src, dst, etype, how):
        if not src or not dst or src == dst:
            return
        key = (src, dst, etype)
        if key in seen:
            return
        seen.add(key)
        # basis 区分「机器可判」与「人的判断」（VP 2026-11-21 提出，防 judgment 边伪装成 mechanical）
        # mechanical = 台账字段为空/正文出现 TSK id 这类可复跑复现的事实；judgment = 需读语义才能判
        _basis = "mechanical" if "正文引用" in str(how) else "judgment"
        edges.append({"from": src, "to": dst, "type": etype, "how": how, "basis": _basis})

    exc_total = 0
    for tid in order:
        r = latest[tid]
        k = nodes[tid]["kind"]
        if k == "exception":
            exc_total += 1
            for target in refs_in(r, skip_self=tid):
                if target not in nodes:
                    continue
                if nodes[target]["kind"] == "exception":
                    add_edge(target, tid, "escalates_from", "DEC 正文引用另一 DEC")
                else:
                    add_edge(target, tid, "escalates_from", "DEC 正文引用工作单")
                    nodes[target]["superseded_by"] = nodes[target]["superseded_by"] or None
        # 工作单之间：标题里"XXXX 转 YYYY"/"由 X 派生" → supersedes
        if k == "work":
            n = r.get("note") or ""
            blob = str(r.get("title") or "") + " " + n
            if re.search(r"转 |转为|派生|接替|重开", blob):
                for target in refs_in(r, skip_self=tid):
                    if nodes.get(target, {}).get("kind") == "work":
                        add_edge(target, tid, "supersedes", "标题/说明含 转/派生/接替")
        bb = r.get("blocked_by")
        if isinstance(bb, str):
            bb = [bb]
        for dep in (bb or []):
            if dep in nodes:
                add_edge(dep, tid, "blocks", "blocked_by 字段")

    # ---- 邻接（用于"无出边"判定）----
    out_deg = collections.Counter()
    for e in edges:
        out_deg[e["from"]] += 1

    # ---- 指标 ----
    by_kind_state = collections.Counter((n["kind"], n["state"]) for n in nodes.values())
    no_owner = [n for n in nodes.values() if n["kind"] == "work" and not n["owner"]
                and n["state"] in ("open", "pending", "in_progress", "stale", "pending_dispatch")]
    silent = []
    for n in nodes.values():
        if n["kind"] not in ("work", "exception"):
            continue
        if n["state"] not in ("open", "pending", "in_progress", "stale", "pending_dispatch", "ruled"):
            continue
        d = iso2dt(n["updated"])
        if not d:
            continue
        hours = (now - d).total_seconds() / 3600.0
        if hours >= a.silent_hours:
            silent.append((round(hours, 1), n))

    # 例外覆盖率：DEC 是否至少有一条 escalates_from 出/入边
    exc_ids = [tid for tid in order if nodes[tid]["kind"] == "exception"]
    exc_connected = {e["from"] for e in edges if e["type"] == "escalates_from"} | \
                    {e["to"] for e in edges if e["type"] == "escalates_from"}
    exc_orphan = [t for t in exc_ids if t not in exc_connected]

    # 裁决停留时长：exception 且已终结
    dwell = []
    for t in exc_ids:
        n = nodes[t]
        if n["state"] not in ("closed", "ruled", "executed", "canceled", "done"):
            continue
        c, u = iso2dt(n["created"]), iso2dt(n["updated"])
        if c and u:
            dwell.append((u - c).total_seconds() / 3600.0)

    # 例外率：近 7 天新建 exception ÷ 近 7 天终结 work
    # 注意：缺 created_ts 的行（早期登记）不进分母，否则会把历史单算成"今天新增"
    week_ago = now - dt.timedelta(days=7)
    new_exc_7d = sum(1 for t in exc_ids
                     if iso2dt(nodes[t]["created"]) and iso2dt(nodes[t]["created"]) >= week_ago)
    fin_work_7d = sum(1 for n in nodes.values() if n["kind"] == "work"
                      and n["state"] in ("closed", "done", "verified", "accepted")
                      and (iso2dt(n["updated"]) or now) >= week_ago)

    # 就绪集（无依赖阻塞且在跑的/可开工的 work）
    blocked_targets = {e["to"] for e in edges if e["type"] == "blocks"}
    ready = [n for n in nodes.values() if n["kind"] == "work"
             and n["state"] in ("open", "pending", "pending_dispatch")
             and n["id"] not in blocked_targets]
    inprog = [n for n in nodes.values() if n["kind"] == "work" and n["state"] == "in_progress"]

    stats = {
        "generated_at": now.isoformat(timespec="seconds"),
        "registry_rows": sum(1 for _ in open(REG, encoding="utf-8")),
        "registry_unique": len(nodes),
        "registry_bad_lines": bad,
        "nodes": dict(collections.Counter(n["kind"] for n in nodes.values())),
        "states": dict(collections.Counter(n["state"] for n in nodes.values()).most_common(12)),
        "edges": dict(collections.Counter(e["type"] for e in edges)),
        "exception_total": exc_total,
        "exception_orphan": len(exc_orphan),
        "exception_connected_pct": round(100.0 * (exc_total - len(exc_orphan)) / exc_total, 1) if exc_total else 0.0,
        "exception_dwell_h_median": round(statistics.median(dwell), 1) if dwell else None,
        "exception_dwell_h_p90": round(sorted(dwell)[max(0, int(len(dwell) * 0.9) - 1)], 1) if dwell else None,
        "exception_rate_7d": {"new_exception": new_exc_7d, "finished_work": fin_work_7d,
                              "pct": round(100.0 * new_exc_7d / fin_work_7d, 1) if fin_work_7d else None},
        "no_owner_work": len(no_owner),
        "silent_over_threshold": len(silent),
        "silent_threshold_h": a.silent_hours,
        "ready_now": len(ready),
        "in_progress": len(inprog),
        "missing_created_ts": sum(1 for r in latest.values() if not r.get("created_ts")),
        "exception_missing_created_ts": sum(1 for tid in order
                                           if nodes[tid]["kind"] == "exception"
                                           and not latest[tid].get("created_ts")),
    }

    payload = {
        "stats": stats,
        "nodes": list(nodes.values()),
        "edges": edges,
        "orphan_exceptions": [{"id": t, "title": nodes[t]["title"], "state": nodes[t]["state"]}
                              for t in exc_orphan[:40]],
        "no_owner": [{"id": n["id"], "title": n["title"], "state": n["state"]} for n in no_owner[:40]],
        "silent": [{"id": n["id"], "hours": h, "state": n["state"], "kind": n["kind"],
                    "title": n["title"]} for h, n in sorted(silent, key=lambda x: -x[0])[:40]],
    }
    os.makedirs(os.path.dirname(a.json), exist_ok=True)
    with open(a.json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)

    # ---- 人看的视图 ----
    L = []
    L.append("# 任务图视图（自动生成，勿手改）\n")
    L.append("生成时间：%s ｜ 来源：data/task-registry.jsonl\n" % stats["generated_at"])
    L.append("## 一、规模\n")
    L.append("| 项 | 值 |\n|---|---|")
    L.append("| registry 行数 / 唯一任务 | %s / %s |" % (stats["registry_rows"], stats["registry_unique"]))
    L.append("| 坏行 | %s |" % bad)
    L.append("| 节点：work / exception / duty | %s / %s / %s |" % (
        stats["nodes"].get("work", 0), stats["nodes"].get("exception", 0), stats["nodes"].get("duty", 0)))
    L.append("| 边：escalates_from / supersedes / blocks | %s / %s / %s |" % (
        stats["edges"].get("escalates_from", 0), stats["edges"].get("supersedes", 0), stats["edges"].get("blocks", 0)))
    L.append("\n## 二、例外节点（裁决）\n")
    L.append("| 项 | 值 |\n|---|---|")
    L.append("| 例外节点总数 | %s |" % stats["exception_total"])
    L.append("| 能连回触发源的比例 | %s%% |" % stats["exception_connected_pct"])
    L.append("| 连不上的（口头建单证据） | %s |" % stats["exception_orphan"])
    L.append("| 裁决停留中位 / p90 | %s h / %s h |" % (stats["exception_dwell_h_median"], stats["exception_dwell_h_p90"]))
    L.append("| 近 7 天：新例外 ÷ 终结工作单 = 例外率 | %s ÷ %s = %s%% |" % (
        new_exc_7d, fin_work_7d, stats["exception_rate_7d"]["pct"]))
    L.append("\n## 三、调度器要用的三个集合\n")
    L.append("| 集合 | 数量 | 含义 |\n|---|---|---|")
    L.append("| 就绪集 ready_now | %s | 无依赖阻塞、可开工 |" % stats["ready_now"])
    L.append("| 在办 in_progress | %s | 有人认领 |" % stats["in_progress"])
    L.append("| 无主集 no_owner | %s | 工作单没 owner，永远轮不到人 |" % stats["no_owner_work"])
    L.append("| 缺 created_ts | %s（其中例外 %s） | SLA/停留时长不可算，属历史欠账 |" % (
        stats["missing_created_ts"], stats["exception_missing_created_ts"]))
    L.append("| 静默集 silent ≥%sh | %s | 有状态无进展，按规则应插例外节点 |" % (
        int(a.silent_hours), stats["silent_over_threshold"]))
    if payload["orphan_exceptions"]:
        L.append("\n## 四、连不上触发源的例外（前 10）\n")
        L.append("| id | 状态 | 标题 |\n|---|---|---|")
        for x in payload["orphan_exceptions"][:10]:
            L.append("| %s | %s | %s |" % (x["id"], x["state"], x["title"]))
    if payload["silent"]:
        L.append("\n## 五、静默最久（前 10）\n")
        L.append("| id | 类型 | 状态 | 静默 h | 标题 |\n|---|---|---|---|---|")
        for x in payload["silent"][:10]:
            L.append("| %s | %s | %s | %s | %s |" % (x["id"], x["kind"], x["state"], x["hours"], x["title"]))
    with open(a.md, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")

    print(json.dumps(stats, ensure_ascii=False, indent=1))
    print("\n写出：%s\n写出：%s" % (a.json, a.md))


if __name__ == "__main__":
    main()
