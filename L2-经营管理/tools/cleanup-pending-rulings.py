#!/usr/bin/env python3
"""
cleanup-pending-rulings.py — 待裁决台去重清理工具（RCA-PB-002 根治）

用法:
  python3 tools/cleanup-pending-rulings.py --dry-run   # 只分析，不写
  python3 tools/cleanup-pending-rulings.py --execute   # 执行清理
  python3 tools/cleanup-pending-rulings.py --report     # 输出清理报告

根因（RCA-PB-002）:
  stage-president-item.py dedup_key=(category,doc,target,title)
  → 同一根因不同措辞 = 不同 key = 去重失效
  → 自动执法/巡检/AG 反复上报 → 待裁决台堆积

清理规则:
  1. 同根因（category+note 关键词）只保留最早一条，其余标记 closed_duplicate
  2. note 为空的批注项（ANN-*）标记 closed_invalid
  3. 信息性建议（SEQ 类无"总裁裁"字样）标记 closed_informational
  4. 不删行（台账只追加），只改 status/ruling 字段
"""
import json, os, re, sys, hashlib, fcntl, shutil, time
from collections import Counter, defaultdict
from datetime import datetime

DPT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PENDING = os.path.join(DPT, "reviews-site", "data", "pending-rulings.json")
QUEUE = os.path.join(DPT, "reports", "president-pending-queue.jsonl")
BACKUP_DIR = os.path.join(DPT, "reviews-site", "data")
ARCHIVE_LOG = os.path.join(DPT, "reports", "cleanup-pending-rulings-archive.jsonl")
REPORT_HISTORY = os.path.join(DPT, "reports", "cleanup-pending-rulings-report-history.jsonl")

# DEF-1（TSK-DEL-0430 复验打回 2026-11-24）: 旧实现「先 open('w') 截断 PENDING，再 flock」
#   在截断与加锁之间留了无锁窗口；无锁 load_pending 在该窗口读到空文件 ⇒ JSONDecodeError 崩溃
#   （陈方瑟 75 并发实测 3/75；本席 100 并发复现 9/100）。
# 修复: 稳定锁文件串行化本工具读写 + 写盘走「临时文件 + fsync + os.replace」原子替换，
#   任何时刻 PENDING 要么是旧的完整文件、要么是新的完整文件，不存在半截状态；
#   load_pending 对非本工具的外部写者（如 auto-president-todo.py 非原子写）加共享锁 + 重试兜底。
LOCK_FILE = PENDING + ".lock"
_MAX_RETRIES = 20
_RETRY_SLEEP = 0.05


def load_pending():
    """共享锁读取 + JSONDecodeError 重试（防御外部非原子写者）。"""
    last_err = None
    for _ in range(_MAX_RETRIES):
        lf = open(LOCK_FILE, "a+")
        try:
            fcntl.flock(lf.fileno(), fcntl.LOCK_SH)
            with open(PENDING, encoding="utf-8") as f:
                return json.load(f)
        except json.JSONDecodeError as e:
            last_err = e
            time.sleep(_RETRY_SLEEP)
        finally:
            try:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
            finally:
                lf.close()
    raise last_err


def save_pending(d):
    """独占锁 + 原子替换写盘。
    bak = 写前旧状态快照（可回滚），名字含 %f 微秒 + pid（O-2：并发不碰撞）。"""
    d["updated"] = datetime.now().isoformat()
    now = datetime.now()
    uniq = f"{now.strftime('%Y%m%d-%H%M%S-%f')}-{os.getpid()}"
    bak = f"{PENDING}.bak-{uniq}-cleanup"
    tmp = f"{PENDING}.tmp-{uniq}"
    lf = open(LOCK_FILE, "a+")
    try:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        if os.path.exists(PENDING):
            shutil.copyfile(PENDING, bak)
        else:
            with open(bak, "w", encoding="utf-8") as fb:
                json.dump(d, fb, ensure_ascii=False, indent=2)
        with open(tmp, "w", encoding="utf-8") as fp:
            json.dump(d, fp, ensure_ascii=False, indent=2)
            fp.flush()
            os.fsync(fp.fileno())
        os.replace(tmp, PENDING)
    finally:
        try:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        finally:
            lf.close()
    return bak


def get_root_cause(item):
    """从 item 提取稳定根因键。"""
    iid = item.get("id", "")
    note = str(item.get("note", ""))
    title = str(item.get("title", ""))
    text = f"{iid} {note} {title}"

    # 按根因分类
    if "RR-05" in text or "RR05" in text or "自核验" in text:
        return "RR-05-self-verify"
    if "78件" in text or "78条" in text or "批量关闭" in text:
        return "78-batch-close"
    if "Stop hook" in text or "stophook" in text.lower():
        return "stop-hook"
    if "24h" in text or "G-001" in text or "审计.*未处理" in re.sub(r"\s+", "", text):
        return "audit-24h"
    if "CLOSURE" in text or "patrol" in text.lower():
        return "patrol-closure"
    if "sidebar" in text.lower() or "侧边栏" in text:
        return "sidebar-icon"
    if iid.startswith("ANN-"):
        return f"ann:{iid}"
    if "CCB" in iid:
        return f"ccb:{iid}"
    if "BUDGET" in iid:
        return f"budget:{iid}"
    if "INDEPENDENT" in iid:
        return f"review:{iid}"
    if "HIGH-SEV" in iid or "ANNOTATION" in iid:
        return f"sev:{iid}"
    if "AUDIT-REJECTED" in iid or "RERULE" in iid:
        return f"rerule:{iid}"
    if "SEQ" in iid:
        return f"seq:{iid}"
    return f"other:{hashlib.md5(text.encode()).hexdigest()[:8]}"


def _board_items(d):
    """兼容 president_items（现行）与 items（旧结构）。"""
    if isinstance(d.get("president_items"), list) and d["president_items"]:
        return d["president_items"]
    if isinstance(d.get("items"), list):
        return d["items"]
    return []


def analyze(d):
    """分析并返回清理计划。"""
    items = _board_items(d)
    by_root = defaultdict(list)
    for i in items:
        rc = get_root_cause(i)
        by_root[rc].append(i)

    plan = {"close": [], "keep": [], "stats": {}}
    for rc, group in by_root.items():
        if len(group) == 1:
            plan["keep"].append(group[0])
            continue
        # 多条同根因：保留最早，关闭其余
        group.sort(key=lambda x: x.get("ts", x.get("created", "9999")))
        plan["keep"].append(group[0])
        for dup in group[1:]:
            dup["_cleanup_reason"] = f"closed_duplicate (root={rc}, kept={group[0]['id']})"
            plan["close"].append(dup)

    # ANN 空 note
    for i in items:
        if i.get("id", "").startswith("ANN-") and not str(i.get("note", "")).strip():
            if i not in plan["close"]:
                i["_cleanup_reason"] = "closed_invalid (ANN empty note)"
                plan["close"].append(i)

    # SEQ 信息性
    for i in items:
        if "SEQ" in i.get("id", "") and "总裁" not in str(i.get("note", "")) and "建议" in str(i.get("note", "")):
            if i not in plan["close"]:
                i["_cleanup_reason"] = "closed_informational (SEQ suggestion)"
                plan["close"].append(i)

    plan["stats"] = {
        "total": len(items),
        "close": len(plan["close"]),
        "keep": len(plan["keep"]),
        "roots": {k: len(v) for k, v in by_root.items() if len(v) > 1},
    }
    return plan


def execute(plan, by=None):
    """执行清理（写盘：归档写 status + archived_at/archived_by/archive_reason，不删行）。
    返回：[(task_id, archived_at, archived_by, archive_reason), ...] 用于后续 append-only 留痕。"""
    now = datetime.now().isoformat()
    by = by or os.environ.get("AG_ID") or "cleanup-tool"
    archived_records = []
    for i in plan["close"]:
        i["status"] = "closed"
        i["status_text"] = i.get("_cleanup_reason", "closed_by_cleanup")
        i["ruling"] = "closed_by_cto_dedup_20261115"  # 总裁同意同根因聚合；serve 过滤 closed
        # 归档三字段（VP 0430 判据：archived_at / archived_by / archive_reason）
        i["archived_at"] = now
        i["archived_by"] = by
        i["archive_reason"] = i.get("_cleanup_reason", "closed_by_cleanup")
        archived_records.append((
            i.get("id", ""), now, by, i.get("_cleanup_reason", "closed_by_cleanup")
        ))
        # 删除临时字段
        i.pop("_cleanup_reason", None)
    # 保留项也清理临时字段
    for i in plan["keep"]:
        i.pop("_cleanup_reason", None)
    return archived_records


def main():
    import _cli
    _cli.parse_args(prog="tools/cleanup-pending-rulings.py",
                    description="待裁清理分析（默认只分析输出，不写盘；--execute 与 --apply 写盘；--report 只读）",
                    allowed=("--dry-run", "--execute", "--report", "--apply"),
                    writes=True)
    dry_run = "--dry-run" in sys.argv
    execute_mode = "--execute" in sys.argv or "--apply" in sys.argv
    report_mode = "--report" in sys.argv

    d = load_pending()
    plan = analyze(d)

    s = plan["stats"]
    print(f"=== 待裁决清理分析 ===")
    print(f"总: {s['total']}  关闭: {s['close']}  保留: {s['keep']}")
    print(f"\n重复根因（>1 条）:")
    for k, v in sorted(s["roots"].items(), key=lambda x: -x[1]):
        print(f"  {k}: {v} 条")

    if dry_run:
        print("\n[dry-run] 未写入")
        return

    if report_mode and not execute_mode:
        # --report 只读（VP 0430 判据：前后 mtime+sha256 全等、零写）
        print("\n=== 清理报告（只读）===")
        print(json.dumps({
            "total": s["total"],
            "close": s["close"],
            "keep": s["keep"],
            "duplicate_roots": s["roots"],
            "note": "只读报告，未写任何文件；加 --apply 或 --execute 才落盘",
        }, ensure_ascii=False, indent=2))
        return

    if execute_mode:
        archived_records = execute(plan, by=os.environ.get("AG_ID") or "陈方锦")
        bak = save_pending(d)
        print(f"\n[execute] 已清理 {s['close']} 条，保留 {s['keep']} 条")
        print(f"备份: {bak}")

        # 追加归档留痕（C3 归档留痕：task_id / 归档时间 / 原状态 / 操作者）
        if archived_records:
            try:
                with open(ARCHIVE_LOG, "a", encoding="utf-8") as af:
                    fcntl.flock(af.fileno(), fcntl.LOCK_EX)
                    for record in archived_records:
                        af.write(json.dumps(record, ensure_ascii=False) + "\n")
                    af.flush()
                    os.fsync(af.fileno())
                    fcntl.flock(af.fileno(), fcntl.LOCK_UN)
                print(f"归档留痕: {len(archived_records)} 条")
            except Exception as e:
                print(f"[WARN] 归档留痕失败: {e}", file=sys.stderr)

        # 输出清理报告文件
        report = {
            "ts": datetime.now().isoformat(),
            "total_before": s["total"],
            "closed": s["close"],
            "kept": s["keep"],
            "duplicate_roots": s["roots"],
            "backup": bak,
        }
        # O-3（复验建议项）: 报告文件同样原子写（旧实现截断后再写，并发下可被读到半截）；
        # 另 append 一条到历史 jsonl，避免「单槽覆盖」丢失历史报告（O-3 原始缺陷）。
        report_path = os.path.join(DPT, "reports", "cleanup-pending-rulings-report.json")
        tmp_report = f"{report_path}.tmp-{int(time.time() * 1000000)}-{os.getpid()}"
        with open(tmp_report, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_report, report_path)
        with open(REPORT_HISTORY, "a", encoding="utf-8") as hf:
            fcntl.flock(hf.fileno(), fcntl.LOCK_EX)
            hf.write(json.dumps(report, ensure_ascii=False) + "\n")
            hf.flush()
            os.fsync(hf.fileno())
            fcntl.flock(hf.fileno(), fcntl.LOCK_UN)
        print(f"报告: {report_path}")
        print(f"报告历史: {REPORT_HISTORY}")


if __name__ == "__main__":
    main()
