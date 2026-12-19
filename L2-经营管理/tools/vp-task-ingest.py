#!/usr/bin/env python3
"""
vp-task-ingest.py — 审计结果 → VP 任务队列（确定性机制）

总裁要求：审计结果自动进入处理任务，不靠总裁喊。
机制：
  1. 扫描所有事件源（审计结论/已裁待执行/巡检红灯/Goal PENDING）
  2. 提取"可执行项"
  3. 生成统一任务队列 reports/vp-task-queue.jsonl
  4. 每条任务带：来源/动作/验收标准/异议通道
  5. VP 空转自检时自动消费队列（不靠总裁提醒）

异议通道：VP 对某条任务有异议 → 调 stage-president-item.py 上台，不等待。
核心原则：审计出了结论 = 任务自动产生，不需要总裁再说一遍。
"""

import json, os, sys, time, hashlib, datetime

# ★ TSK-DEL-0731：绝对路径硬编码 ⇒ 判据只能"复制一份改常量"来测（测的就不是真件了）。
#   改为环境变量可覆盖：生产不设 = 原路径；判据设 DPT_ROOT 指向夹具。
DPT = os.environ.get("DPT_ROOT") or "/home/cx/dptest"
QUEUE_FILE = os.path.join(DPT, "reports", "vp-task-queue.jsonl")
PROCESSED_FILE = os.path.join(DPT, "reports", "vp-task-processed.json")  # 已处理事件 id 集合

def log(msg):
    print(f"[vp-ingest] {msg}")

def event_id(source, key):
    """Stable id for dedup."""
    raw = f"{source}:{key}"
    return hashlib.md5(raw.encode()).hexdigest()[:12]

def load_processed():
    if os.path.exists(PROCESSED_FILE):
        try:
            return set(json.load(open(PROCESSED_FILE)))
        except: pass
    return set()

def save_processed(ids):
    os.makedirs(os.path.dirname(PROCESSED_FILE), exist_ok=True)
    json.dump(list(ids), open(PROCESSED_FILE, "w"))

def scan_rulings():
    """已裁待执行的裁决 → 任务"""
    tasks = []
    pf = os.path.join(DPT, "reviews-site", "data", "pending-rulings.json")
    if not os.path.exists(pf): return tasks
    try:
        d = json.load(open(pf))
        items = d if isinstance(d, list) else d.get("items", d.get("rulings", []))
        for i in items:
            if not isinstance(i, dict): continue
            status = str(i.get("status", ""))
            # 已裁但未执行
            if ("已裁" in status or "已拍板" in status or "已驳回" in status) and "已落格" not in status and "已闭环" not in status:
                rid = i.get("id", "")
                tasks.append({
                    "source": "ruling",
                    "event_id": event_id("ruling", rid),
                    "item_id": rid,
                    "title": str(i.get("title", i.get("note", rid)))[:80],
                    "action": "执行该裁决（已裁待执行）",
                    "acceptance": "裁决要求的动作已完成 + 留痕",
                    "disagreement": "如有异议 → stage-president-item.py --category AUDIT_REJECTED_NEEDS_RERULE",
                    "priority": "high",
                })
    except Exception as e:
        log(f"rulings scan error: {e}")
    return tasks

_age25 = []          # 本件扫描到的审计件年龄（天）
_AGE_BY_EID = {}     # event_id → 年龄（天），供 g001_new/g001_overdue 按同一口径计数


def _age25_of(task):
    return float(_AGE_BY_EID.get(task.get("event_id"), 0.0))


def scan_audit():
    """审计报告中未处理的发现 → 任务

    ★ TSK-DEL-0731：**不按年龄过滤**。年龄只用于打印，不用于丢弃（旧 = 更该办，不是更该忽略）。
    """
    tasks = []
    outbox = os.path.join(DPT, "data", "chenkelao", "outbox")
    if not os.path.isdir(outbox): return tasks
    for fn in sorted(os.listdir(outbox), reverse=True):
        if not fn.startswith("AUDIT-") or not fn.endswith(".md"): continue
        fp = os.path.join(outbox, fn)
        mtime = os.path.getmtime(fp)
        # ★★ TSK-DEL-0731 AC1（VP chat-…121332 §二③）：原文是「只处理 7 天内的」——
        #   而 G-001 是 enforcer 24h 起报警 ⇒ **两个窗口不兼容：7d 以上是无人区**，
        #   7 件 739h 的审计落进去就再也出不来（实跑 total events 0）。
        #   ⇒ 判"处理没处理"只能按**已处理态**（processed.json 的 event_id），不许按年龄：
        #     年龄回答的是"旧不旧"，不是"办了没办"。旧且没办 = 最该入队的那批。
        age_days = (time.time() - mtime) / 86400.0
        _age25.append(round(age_days, 1))
        _AGE_BY_EID[event_id("audit", fn)] = age_days
        content = open(fp, encoding="utf-8").read()
        # 提取结论行
        conclusions = []
        for line in content.split("\n"):
            if any(kw in line for kw in ["不合规", "不成立", "未闭环", "不满足", "FAIL", "❌"]):
                conclusions.append(line.strip()[:100])
        # ★ TSK-DEL-0731：**无结论行也要入队**。原实现只在 conclusions 非空时建事件 ⇒
        #   VP 那 7 件里有 2 件（PLAN-C13 / GOV-CHANGE-PROP-ap-dispatcher-seat）因一行关键词都没命中
        #   而**静默消失** —— 「没判」与「判了没问题」在入队侧同形（今晚第三次撞这个病）。
        eid = event_id("audit", fn)
        tasks.append({
            "source": "audit",
            "event_id": eid,
            "item_id": fn,
            "title": f"审计发现：{fn[:50]}" + ("" if conclusions else "（无结论行·需人读）"),
            "action": "逐条处理审计发现（建单/分派/纠正）" if conclusions
                      else "本件没有命中关键词的结论行 ⇒ 必须人工读一遍再决定（**未判 ≠ 无问题**）",
            "conclusions": conclusions[:5],
            **({"no_conclusion_line": True} if not conclusions else {}),
            "acceptance": "每条发现要么执行完毕、要么有异议上台" if conclusions
                          else "人读后给出：要办 / 不用办（并写理由）",
            "disagreement": "stage-president-item.py --category AUDIT_REJECTED_NEEDS_RERULE",
            "priority": "high",
        })
    return tasks

def scan_patrol():
    """巡检红灯 → 任务"""
    tasks = []
    pf = os.path.join(DPT, "reports", "patrol-trigger.json")
    if not os.path.exists(pf): return tasks
    try:
        d = json.load(open(pf))
        if d.get("gate_fail", 0) > 0 or d.get("fails"):
            tasks.append({
                "source": "patrol",
                "event_id": event_id("patrol", str(d.get("ts", ""))),
                "item_id": "patrol-red",
                "title": f"巡检红灯：{d.get('fails', [])[:3]}",
                "action": "排查并修复巡检红灯项",
                "acceptance": "patrol gate_fail=0",
                "disagreement": "如认为巡检判据有误 → 上台",
                "priority": "critical",
            })
    except: pass
    return tasks

def scan_goal_pending():
    """Goal 里 PENDING 且 VP 可执行的 → 任务"""
    tasks = []
    # 读 goal 文件（如果有）
    goal_files = [
        os.path.join(DPT, "reports", "goal-state.json"),
    ]
    for gf in goal_files:
        if not os.path.exists(gf): continue
        try:
            g = json.load(open(gf))
            obj = g.get("objective", "")
            for line in obj.split("\n"):
                if "[PENDING]" in line:
                    desc = line.replace("[PENDING]", "").strip()
                    # 排除明确阻塞在总裁的
                    if any(b in desc for b in ["总裁", "授权", "开新 session", "CCB"]):
                        continue
                    eid = event_id("goal", desc[:40])
                    tasks.append({
                        "source": "goal",
                        "event_id": eid,
                        "item_id": desc[:40],
                        "title": desc[:80],
                        "action": "执行此 PENDING 项",
                        "acceptance": "完成 + 留痕",
                        "disagreement": "如不可执行 → 上台说明原因",
                        "priority": "medium",
                    })
        except: pass
    return tasks

def write_queue(base_dir, all_tasks, new_tasks, ts=None):
    """写队列三件（**件名即承诺**，陈方弦 2026-11-29T12:23 §四）：

    ```
    vp-task-queue.json      汇总对象（一整份 JSON）—— 只能整份读
    vp-task-queue.jsonl     **真 JSONL**：一行一个任务对象（原样承诺）
    vp-task-queue-lines.jsonl  兼容别名（历史上就有读者/文档引用这名字，保留同样内容）
    ```
    ★ 事故：这个函数之前把 pretty-print 的**单对象**写进 `.jsonl` —— 后缀承诺"一行一个对象"，
      实际第 1 行只有 `{` ⇒ 任何按行读的消费者直接崩（陈方弦的脚本就崩在这件上，
      而 `tools/owner-validation-hook.py:7` 早就用注释记着这个不一致 —— 记在注释里 ≠ 修掉）。
    ★ 空队列时 `.jsonl` 允许 0 行，但 `.json` 必须有 total/new/ts 三键：
      "空"（写了，0 条）与"没写"（文件不存在/半截）必须能分开 —— 否则 0 与"我没统计"同形。
    """
    ts = ts or datetime.datetime.now().astimezone().isoformat(timespec="microseconds")
    summary = {"ts": ts, "total": len(all_tasks), "new": len(new_tasks), "tasks": all_tasks}
    pj = os.path.join(base_dir, "vp-task-queue.json")
    with open(pj, "w", encoding="utf-8") as f:
        f.write(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    lines = json.dumps(summary, ensure_ascii=False) + "\n"   # 单行版：老读者（json.load 整份）也吃得下
    for name in ("vp-task-queue.jsonl", "vp-task-queue-lines.jsonl"):
        with open(os.path.join(base_dir, name), "w", encoding="utf-8") as f:
            for t in all_tasks:
                t = dict(t)
                t["ingested_at"] = ts
                f.write(json.dumps(t, ensure_ascii=False) + "\n")
    if not all_tasks:
        # 0 条时 jsonl 是空文件：留一行"空"标记不行（会破坏 JSONL 语义）⇒ 由 .json 承担可读性，
        # 判据侧要求"读 .json 看 total=0"而不是"看 jsonl 有没有内容"。
        pass
    _ = lines  # 单行版保留给需要的读者（当前无人用；留在此处说明为何不写进 .jsonl）
    return pj


_ARGS = None


def main():
    global _ARGS
    import argparse
    _ap = argparse.ArgumentParser(description="VP 待办入队（按已处理态过滤，不按年龄）")
    _ap.add_argument("--dry-run", action="store_true", help="只列 event_id 与两个窗口的数，不写队列")
    _ARGS = _ap.parse_args()

    log("scanning event sources...")
    all_tasks = []
    all_tasks.extend(scan_rulings())
    all_tasks.extend(scan_audit())
    all_tasks.extend(scan_patrol())
    all_tasks.extend(scan_goal_pending())

    processed = load_processed()
    new_tasks = [t for t in all_tasks if t["event_id"] not in processed]

    log(f"total events: {len(all_tasks)}, new (unprocessed): {len(new_tasks)}")

    # ★ TSK-DEL-0731 AC4（VP §三 AC4）：两个窗口必须**同处声明并印两个数**。
    #   g001_new     = ≤24h 的审计（正常态，还没到期）
    #   g001_overdue = >24h 的审计（G-001 违规口径；ingest 侧再细分为"已办/未办"）
    #   —— 只印一个数时，"刚来的"与"烂了 739 小时的"在报表上同形。
    # ★ 定义与 enforcer 逐字相同：只数**未处理**的审计件。
    #   g001_new     = 未处理且 ≤24h（还没到期，正常）｜g001_overdue = 未处理且 >24h（违规）
    _audit_ages = sorted(_age25)
    _unproc = {t["event_id"] for t in all_tasks if t["event_id"] not in processed}
    _new_24h = sum(1 for t in all_tasks
                   if t["event_id"] in _unproc and _age25_of(t) <= 1)
    _overdue = sum(1 for t in all_tasks
                   if t["event_id"] in _unproc and _age25_of(t) > 1)
    _oldest = max(_audit_ages) if _audit_ages else 0
    log(f"g001_new={_new_24h} g001_overdue={_overdue} "
        f"（审计件 {len(_audit_ages)} 个，最老 {_oldest:.1f} 天；窗口声明：enforcer 24h 报警 / ingest 不设年龄窗）")

    if getattr(_ARGS, "dry_run", False):
        # AC1：dry-run 必须列出 7 件（此处=全部未处理）event_id，且**不写队列**
        print("DRY-RUN（不写队列）")
        print("g001_new=%d g001_overdue=%d" % (_new_24h, _overdue))
        print("events=%d new=%d" % (len(all_tasks), len(new_tasks)))
        for t in all_tasks:
            print("  %-8s %s  %s  %s" % ("NEW" if t["event_id"] not in processed else "DONE",
                                         t["event_id"], t["source"], t["title"][:60]))
        return len(new_tasks)

    # Write queue
    os.makedirs(os.path.dirname(QUEUE_FILE), exist_ok=True)
    write_queue(os.path.dirname(QUEUE_FILE), all_tasks, new_tasks)

    log(f"queue written: {QUEUE_FILE}")
    log(f"new tasks: {len(new_tasks)}")
    for t in new_tasks[:10]:
        log(f"  [{t['priority']}] {t['title']}")

    # If no new tasks, still write heartbeat
    if not new_tasks:
        log("no new actionable items — all processed or blocked")

    return len(new_tasks)

if __name__ == "__main__":
    sys.exit(0 if main() >= 0 else 1)
