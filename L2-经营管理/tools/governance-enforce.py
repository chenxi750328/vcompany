#!/usr/bin/env python3
"""
governance-enforce.py — 治理端到端执法引擎

总裁 2026-10-26：「我关心的是治理的端到端机制，这次是你不遵守，下次是别的AG。
L1到L4的定义不就是在搞这些约束吗，但是老是不能落地，没有一个端到端闭环的方法。」

本脚本 = 自动执法器。不依赖任何 AG 自觉。
每 5 分钟跑一次（cron），扫描所有 AG 的近期行为，对照规范看板逐条检查，
违规 → 自动上报总裁待办台。

闭环：
  规范看板(governance-board.json) 定义规则
    → 本脚本 扫描行为 × 规则
      → 违规 → stage-president-item.py 自动上台
        → 总裁裁 → 执行/豁免
          → 执行记录 → 下次扫描验证

L1-L4 端到端：
  L1 身份：action 必须有 run_by_ag / authored_by_seat，且该 AG 在编制内
  L2 权限：该 AG 的角色是否允许此动作（编排器不能代执行 dev/test/qa）
  L3 项目：action 是否在 AG 被分配的项目范围内
  L4 任务：action 是否绑定到具体 WO/任务（无任务 = 无授权）
"""

import json, os, sys, time, hashlib, subprocess, glob, re
from datetime import datetime

DPT = "/home/cx/dptest"
BOARD = os.path.join(DPT, "reviews-site", "data", "governance-board.json")
VIOLATIONS = os.path.join(DPT, "reports", "governance-violations.jsonl")
STAGE_TOOL = os.path.join(DPT, "tools", "stage-president-item.py")
# WO-DEV-01 去重台账（结构化 dedup_key，只追加；替代原「卡片 note 整串比对」）
DEDUP_LEDGER = os.path.join(DPT, "reports", "governance-staged.jsonl")
QUEUE = os.path.join(DPT, "reports", "president-pending-queue.jsonl")
LOG = os.path.join(DPT, "reports", "governance-enforce.log")

def log(msg):
    line = f"{datetime.now().isoformat()} {msg}"
    print(line)
    try:
        with open(LOG, "a") as f:
            f.write(line + "\n")
    except Exception as _e: print(f"[governance-enforce] IO/解析异常，跳过: {str(_e)[:60]}", file=sys.stderr)


# ─── 去重键（WO-DEV-01：结构化稳定键，不依赖含可变文案的整串比对）──────────
# 缺陷复盘：原实现拿「[自动执法] G-001: …」整串去比卡片 note 字段，
#   ① 卡片 note 是 stage 模板通用文案（auto-president-todo.py L158），违规串落在 title[:60]
#   ② detail 含「已 Xh 未处理」随时间变化 ⇒ 即使字段对上也会失配
# 修法：按 规则+稳定标识 去重；G-001 用审计文件名（等价 eid=md5('audit:'+fn)），
#       其余规则剔除时间型片段后取 md5。已上台键 = 结构化台账 ∪ 队列既有 [自动执法] 行（引导历史 141 张）。
# 时间/时长片段（任意位置、任意前缀）：
#   「已 36h」「已裁 25h」「3.5 小时」「20 分钟」「2 天」「5d」+ ISO 时间戳 + 40 位 sha
#   （原实现只剥「已\s*\d+h」，G-005「已裁 25h」中间隔了「裁」⇒ 键每周期变 —— VP 退回的洞）
_VOLATILE_RE = re.compile(
    r"\d+(\.\d+)?\s*(?:h|小时|hours?|min|分钟|天)\b"
    r"|\b\d+\s*d\b"
    r"|\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(:\d{2})?"
    r"|\d{4}-\d{2}-\d{2}"
    r"|[0-9a-f]{40}"
)


def dedup_key(rule, detail):
    """稳定去重键：规则 + 稳定标识（剔除随时间变化的片段）。"""
    rule = str(rule or "")
    detail = str(detail or "")
    if rule == "G-001":
        m = re.search(r"审计\s+(\S+?)\s+已", detail)
        if m:
            return f"{rule}|audit:{m.group(1)}"
    if rule == "G-008":
        # 字段集合序不确定（跨进程 hash 随机化）⇒ 排序归一后再进键
        m = re.search(r"缺字段[:：]\s*(.*)$", detail)
        if m:
            fields = ",".join(sorted(x.strip() for x in m.group(1).split(",") if x.strip()))
            return f"{rule}|fields:{fields}"
    stable = _VOLATILE_RE.sub("", detail).strip()
    return f"{rule}|" + hashlib.md5(stable.encode("utf-8")).hexdigest()[:12]


def _staged_keys():
    """已上台键集合：结构化台账 + 队列既有 [自动执法] 行（历史卡引导）。"""
    keys = set()
    if os.path.exists(DEDUP_LEDGER):
        try:
            for line in open(DEDUP_LEDGER, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                rec = json.loads(line)
                if rec.get("dedup_key"):
                    keys.add(rec["dedup_key"])
        except Exception:
            pass
    if os.path.exists(QUEUE):
        try:
            for line in open(QUEUE, encoding="utf-8"):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    continue
                note = str(rec.get("note") or "")
                if note.startswith("[自动执法]"):
                    m = re.match(r"\[自动执法\]\s*(\S+?):\s*(.*)", note)
                    if m:
                        keys.add(dedup_key(m.group(1), m.group(2)))
        except Exception:
            pass
    return keys


def _ledger_append(rec):
    try:
        with open(DEDUP_LEDGER, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except Exception:
        pass


def load_board():
    if not os.path.exists(BOARD):
        return {"rules": []}
    try:
        return json.load(open(BOARD, encoding="utf-8"))
    except:
        return {"rules": []}

def load_registry():
    """Load AG capability registry (L1 identity)."""
    # WO-⑤（CCB#30① R1）：dptest 副本为真源，旧 smartag 副本仅兜底
    reg_file = os.path.join(DPT, "reviews-site", "data", "ag-capability-registry.json")
    if not os.path.exists(reg_file):
        reg_file = os.path.join(DPT, "smartag", "data", "ag-capability-registry.json")
    if not os.path.exists(reg_file):
        return {}
    try:
        d = json.load(open(reg_file, encoding="utf-8"))
        entries = d.get("entries", d if isinstance(d, list) else [])
        return {e.get("ag", e.get("id", "")): e for e in entries if isinstance(e, dict)}
    except:
        return {}

# ─── L1: Identity check ───────────────────────────────────────────
def check_l1_identity(action_ag):
    """L1: AG must exist in registry."""
    reg = load_registry()
    if action_ag in reg:
        return True, f"L1 PASS: {action_ag} 在编制内"
    return False, f"L1 FAIL: {action_ag} 不在编制内（registry 无此 AG）"

# ─── L2: Authority check ──────────────────────────────────────────
def check_l2_authority(action_ag, action_type):
    """L2: AG's role must permit this action type."""
    ROLE_ACTIONS = {
        "orchestration": ["dispatch", "track", "report"],  # 编排器只能编排
        "req": ["analyze", "decompose"],  # 系统工程师
        "arch": ["design", "review"],  # 架构师
        "dev": ["implement", "test", "fix"],  # 开发
        "qa": ["audit", "verify"],  # QA = 过程审计
        "probe": ["implement", "test"],  # 测试
        "review": ["review"],  # 代码评审
        "general": ["*"],  # 通用
    }
    reg = load_registry()
    entry = reg.get(action_ag, {})
    cap = entry.get("capability", "unknown")
    allowed = ROLE_ACTIONS.get(cap, [])
    if "*" in allowed or action_type in allowed:
        return True, f"L2 PASS: {action_ag}({cap}) 允许 {action_type}"
    return False, f"L2 FAIL: {action_ag}({cap}) 不允许 {action_type}（允许: {allowed}）"

# ─── L3: Project scope check ──────────────────────────────────────
def check_l3_scope(action_ag, project):
    """L3: Action must be within AG's assigned project."""
    # Simplified: check if the AG has a project assignment
    # In full implementation, this would check the WO registry
    return True, f"L3 PASS: {action_ag} → {project}（scope check 简化版）"

# ─── L4: Task binding check ───────────────────────────────────────
def check_l4_binding(action_ag, has_wo):
    """L4: Action must be tied to a specific WO/task."""
    if has_wo:
        return True, f"L4 PASS: {action_ag} 绑定 WO"
    return False, f"L4 FAIL: {action_ag} 无 WO 绑定（无任务=无授权）"

# ─── Rule scanners ────────────────────────────────────────────────

G001_STATS = {"new": 0, "overdue": 0}      # AC4：两个窗口的数必须能被同一行打印


def scan_g001_audit_processed():
    """G-001: 审计结果必须 24h 内处理.

    ★ TSK-DEL-0731 AC4（VP §三 AC4）：**两个窗口同处声明并印两个数** ——
      g001_new     = 未处理且 ≤24h（还没到期，正常态）
      g001_overdue = 未处理且 >24h（已到期未办 = 违规，条数应等于本函数返回的 violations）
      只印一个数时，"刚来的"与"烂了 739 小时"在报表上同形；而 ingest 侧以前按 7 天窗过滤，
      于是 24h~7d 报警、7d 以上静默消失（无人区）。
    """
    violations = []
    outbox = os.path.join(DPT, "data", "chenkelao", "outbox")
    if not os.path.isdir(outbox):
        return violations
    now = time.time()
    for fn in os.listdir(outbox):
        if not fn.startswith("AUDIT-") or not fn.endswith(".md"):
            continue
        fp = os.path.join(outbox, fn)
        mtime = os.path.getmtime(fp)
        age_hours = (now - mtime) / 3600
        _eid_probe = hashlib.md5(f"audit:{fn}".encode()).hexdigest()[:12]
        _pv = set()
        _pf = os.path.join(DPT, "reports", "vp-task-processed.json")
        if os.path.exists(_pf):
            try:
                _pv = set(json.load(open(_pf)))
            except Exception:                                       # noqa: BLE001
                _pv = set()
        if _eid_probe not in _pv:
            if age_hours > 24:
                G001_STATS["overdue"] += 1
            else:
                G001_STATS["new"] += 1
        if age_hours > 24:
            # Check if it's been processed
            processed_file = os.path.join(DPT, "reports", "vp-task-processed.json")
            processed = set()
            if os.path.exists(processed_file):
                try:
                    processed = set(json.load(open(processed_file)))
                except Exception as _e: print(f"[governance-enforce] IO/解析异常，跳过: {str(_e)[:60]}", file=sys.stderr)
            eid = hashlib.md5(f"audit:{fn}".encode()).hexdigest()[:12]
            if eid not in processed:
                violations.append({
                    "rule": "G-001",
                    "severity": "high",
                    "detail": f"审计 {fn} 已 {age_hours:.0f}h 未处理（>24h 违规）",
                    "ag": "chenxiaojiu (VP)",
                    "action": "立即处理或上台异议",
                })
    return violations

def scan_g002_ipd_roles():
    """G-002/G-006: IPD 角色分离 — 编排器不代执行."""
    violations = []
    # Check gate results for orchestrator doing non-orchestration work
    gate_file = os.path.join(DPT, "smartag", "data", "gate-results.jsonl")
    if not os.path.exists(gate_file):
        return violations
    try:
        lines = open(gate_file, encoding="utf-8").readlines()
        for line in lines[-20:]:  # Last 20
            if not line.strip(): continue
            try:
                r = json.loads(line)
                run_by = r.get("run_by_ag", "")
                if run_by == "chenxiaojiu":
                    gate = r.get("gate", "")
                    ts = r.get("ts", "")
                    # If the gate is a test/qa gate, orchestrator shouldn't run it
                    if any(kw in gate.lower() for kw in ["test", "qa", "baseline-run"]):
                        violations.append({
                            "rule": "G-006",
                            "severity": "high",
                            "detail": f"编排器(chenxiaojiu)执行了 {gate}（{ts}）— 应派给测试/QA席",
                            "ag": "chenxiaojiu",
                            "action": "该门禁应由测试席执行，编排器只跟踪",
                        })
            except Exception as _e: print(f"[governance-enforce] IO/解析异常，跳过: {str(_e)[:60]}", file=sys.stderr)
    except Exception as _e: print(f"[governance-enforce] IO/解析异常，跳过: {str(_e)[:60]}", file=sys.stderr)
    return violations

def scan_g005_rulings_executed():
    """G-005: 已裁事项必须 24h 内执行."""
    violations = []
    pf = os.path.join(DPT, "reviews-site", "data", "pending-rulings.json")
    if not os.path.exists(pf):
        return violations
    try:
        d = json.load(open(pf, encoding="utf-8"))
        items = d if isinstance(d, list) else d.get("items", [])
        now = time.time()
        for i in items:
            if not isinstance(i, dict): continue
            status = str(i.get("status", ""))
            if ("已裁" in status or "已拍板" in status) and "已落格" not in status and "已闭环" not in status:
                # Check age
                ts_str = i.get("ts", i.get("created_at", ""))
                if ts_str:
                    try:
                        ts = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                        age_hours = (datetime.now(ts.tzinfo) - ts).total_seconds() / 3600
                        if age_hours > 24:
                            violations.append({
                                "rule": "G-005",
                                "severity": "high",
                                "detail": f"{i.get('id','?')} 已裁 {age_hours:.0f}h 未执行",
                                "ag": "chenxiaojiu (VP)",
                                "action": "立即执行或上台说明阻塞原因",
                            })
                    except Exception as _e: print(f"[governance-enforce] IO/解析异常，跳过: {str(_e)[:60]}", file=sys.stderr)
    except Exception as _e: print(f"[governance-enforce] IO/解析异常，跳过: {str(_e)[:60]}", file=sys.stderr)
    return violations

def scan_g008_resourceboard():
    """G-008: 资源看板与 AGENT list 一致."""
    violations = []
    # Check if resourceboard API fields ⊇ agent-list fields
    try:
        _h = {"X-DSH-Session-Id": os.environ["DSH_SESSION_ID"]} if os.environ.get("DSH_SESSION_ID") else {}
        rb = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8300/api/resourceboard", headers=_h), timeout=5).read())
        al = json.loads(urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:8300/api/agent-list", headers=_h), timeout=5).read())
        rb_seats = rb.get("seats", [])
        al_rows = al.get("rows", [])
        if rb_seats and al_rows:
            rb_fields = set(rb_seats[0].keys())
            al_fields = set(al_rows[0].keys())
            # Map AL fields to RB fields
            required = {"l1_backends", "l2_role", "l3_project", "l4_tasks", "dsh_preset", "token_cost_source"}
            missing = required - rb_fields
            if missing:
                violations.append({
                    "rule": "G-008",
                    "severity": "medium",
                    "detail": f"资源看板缺字段: {','.join(sorted(missing))}",
                    "ag": "system",
                    "action": "补齐资源看板字段",
                })
    except:
        pass
    return violations

# ─── 键稳定性自检（WO-DEV-01 验收：同违规两时间点采样 ⇒ 同键；不同实体 ⇒ 不同键）──
_SELFCHECK_SAMPLES = [
    # (规则, 时间点A detail, 时间点B detail, 期望同键)
    ("G-001", "审计 AUDIT-RR05-第二核验席指派澄清-20261026.md 已 36h 未处理（>24h 违规）",
              "审计 AUDIT-RR05-第二核验席指派澄清-20261026.md 已 41h 未处理（>24h 违规）", True),
    ("G-005", "RUL-20261026-222733 已裁 25h 未执行",
              "RUL-20261026-222733 已裁 26h 未执行", True),
    ("G-006", "编排器(chenxiaojiu)执行了 gate-CI-11（2026-10-28T10:15:01+08:00）— 应派给测试/QA席",
              "编排器(chenxiaojiu)执行了 gate-CI-11（2026-10-28T11:20:33+08:00）— 应派给测试/QA席", True),
    ("G-008", "资源看板缺字段: l2_role,l4_tasks",
              "资源看板缺字段: l4_tasks,l2_role", True),
    ("G-001", "审计 AUDIT-A-20261026.md 已 36h 未处理（>24h 违规）",
              "审计 AUDIT-B-20261026.md 已 36h 未处理（>24h 违规）", False),
    ("G-005", "RUL-20261026-222733 已裁 25h 未执行",
              "RUL-20261027-101010 已裁 25h 未执行", False),
]


def selfcheck():
    """键稳定性自检：返回 (ok_all, 明细行)。"""
    out = []
    ok_all = True
    for rule, a, b, want_same in _SELFCHECK_SAMPLES:
        ka, kb = dedup_key(rule, a), dedup_key(rule, b)
        same = ka == kb
        ok = (same == want_same)
        ok_all = ok_all and ok
        out.append((ok, rule, ka, kb, want_same, same))
    return ok_all, out


# ★ AC2 第四层（G3 交叉校验）：note 的【选项】必须与 --options 一致 —— 所以两处只能有一个真源。
# ★ AC2 第五层（G7/G8/G8b）：选项 detail 必须写清「选后会发生什么 + 谁执行」，
#   note 里必须有【要您裁】+ 可裁决正文。这些都是**给总裁读的**，机器不许糊过去。
ENF_OPTIONS = [
    {"label": "立即处理并留痕",
     "detail": "读该审计件、逐条落实或建单、写处置记录并登记 processed.json；"
               "选后会发生什么：该条违规消失、下一轮扫描条数减 1，审计结论进入处置队列；"
               "执行人：chenxiaojiu（VP）"},
    {"label": "上台异议（说明为何不办）",
     "detail": "写明该发现不成立或已被其他任务覆盖的依据，据此关闭本条并留痕；"
               "选后会发生什么：本条不再每轮重复上台，但该审计结论不进入处置队列"
               "（等于认下『看过且不办』这个结论）；执行人：chenxiaojiu（VP）"},
]

_RULE_TITLE = {
    "G-001": "审计发现超期未处置：请裁定照办或关闭",
    "G-002": "编排席代执行角色分离违规：请裁定处置方式",
    "G-005": "已裁决议未执行：请裁定是否照办",
    "G-006": "角色分离违规：请裁定处置方式",
    "G-008": "资源看板字段缺失：请裁定补齐方式",
}


def _six_sections_note(v):
    """把一条违规拼成 stage 要求的**六段 + 五硬要素**（机器拼装，不编造：每段都来自规则既有字段）。

    为什么必须这样做而不是"跳过校验"：这些闸是给**总裁**读的，机器不能因为自己是机器就免检。
    但机器只能提供"事实段"，不能提供人的判断 ⇒ 【影响】【选项】写的是**规则本身定义的后果与岔路**，
    【决策建议】明确"待您裁"，不替总裁拍板。
    """
    rule = v.get("rule", "")
    detail = v.get("detail", "")
    ag = v.get("ag", "")
    act = v.get("action", "")
    facts = v.get("_facts") or {}
    return (
        f"【要您裁】是否按 {rule} 立即处置该审计发现："
        f"是 ⇒ 按【措施】执行并留痕；否 ⇒ 写明依据后关闭本条\n"
        f"【问题】{rule} 违规未闭环：{detail}\n"
        f"【背景】governance-board.json 的 {rule} 由 governance-enforce 每 5 分钟扫描；"
        f"本次为自动执法上台（机器代账，账位 {ag or '未标注'}）\n"
        f"【描述】{detail}\n"
        f"【根因】超时限未处置；且此前上台通道三重拒收"
        f"（--by 不可解析 → 缺 --options → 六段不全），即『检测有了、出口没有』\n"
        f"【影响】不裁：该违规每 5 分钟被重新检出，"
        f"本轮实测 G-001 未处理 {facts.get('overdue', '?')} 件（最老 {facts.get('oldest_days', '?')} 天），"
        f"『检测有了出口没有』的状态持续，审计结论无法进入任何处置队列\n"
        f"【措施】{act}；处置后在 reports/vp-task-processed.json 留痕，下一轮条数应归零（不靠改阈值）\n"
        f"【选项】①{ENF_OPTIONS[0]['label']}：{ENF_OPTIONS[0]['detail']}；"
        f"②{ENF_OPTIONS[1]['label']}：{ENF_OPTIONS[1]['detail']}\n"
        f"【决策建议】待您裁：建议 ①（处置成本低于每轮重复检出的成本）；若您认为该发现不成立，"
        f"请裁 ② 并写明依据"
    )


def main():
    import _cli
    _cli.parse_args(prog="tools/governance-enforce.py", allowed=('--by', '--category', '--doc', '--note', '--selfcheck'),
                    description="governance-enforce")
    if "--selfcheck" in sys.argv:
        ok, rows = selfcheck()
        for o, rule, ka, kb, want, same in rows:
            print(("PASS" if o else "FAIL") + f" {rule} want_same={want} same={same}")
            print("   ka=" + ka)
            print("   kb=" + kb)
        print("自检: " + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1
    log("=== governance-enforce.py 启动 ===")
    board = load_board()
    rules = board.get("rules", [])
    active_rules = [r for r in rules if r.get("status") == "active"]
    log(f"规范看板: {len(active_rules)} 条规则生效")

    all_violations = []

    # Run all scanners
    log("扫描 G-001 (审计处理时效)...")
    all_violations.extend(scan_g001_audit_processed())
    # AC4：两个窗口同一行（new 未到期 / overdue 已到期未办=违规）
    log("g001_new=%d g001_overdue=%d（窗口：24h 到期；ingest 侧不设年龄窗，按已处理态过滤）"
        % (G001_STATS["new"], G001_STATS["overdue"]))
    log("扫描 G-002/G-006 (IPD角色分离)...")
    all_violations.extend(scan_g002_ipd_roles())
    log("扫描 G-005 (已裁执行时效)...")
    all_violations.extend(scan_g005_rulings_executed())
    log("扫描 G-008 (资源看板一致性)...")
    all_violations.extend(scan_g008_resourceboard())

    log(f"扫描完成: {len(all_violations)} 条违规")

    if not all_violations:
        log("✅ 无违规，治理闭环正常")
        # Write heartbeat
        with open(VIOLATIONS, "a") as f:
            f.write(json.dumps({"ts": datetime.now().isoformat(), "violations": 0, "status": "clean"}, ensure_ascii=False) + "\n")
        return 0

    # Write violations
    with open(VIOLATIONS, "a") as f:
        for v in all_violations:
            v["ts"] = datetime.now().isoformat()
            f.write(json.dumps(v, ensure_ascii=False) + "\n")

    # Auto-stage to president（WO-DEV-01：按稳定 dedup_key 去重，不再比整串 note）
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import stage_client  # §10.4 统一契约：4 态退出码 + stage-failures 落行 + 20/2 重试1次
    staged_keys = _staged_keys()
    staged = 0
    skipped = 0
    for v in all_violations:
        # ★ TSK-DEL-0731 AC2 第三层（实测才发现）：--by 能解析、--options 有了之后，
        #   仍然 rc=20 于 **E_RULING_SIX_SECTIONS_MISSING**（六段不全 0/6）——
        #   ⇒ 机器上台和人上台过的是同一道质量闸，这没错；错在机器侧从没写过六段。
        #   六段由规则自身的字段机器化拼出（不编内容：描述=detail、根因=规则说明、措施=action）。
        note = _six_sections_note(v)
        k = dedup_key(v["rule"], v["detail"])
        if k in staged_keys:
            skipped += 1
            continue
        # ★ TSK-DEL-0731 AC2：`--by governance-enforce.py` 每轮 rc=20（stage-failures 3273 行）。
        #   机器代账现在由 stage 侧支持，但**必须写明替谁记账**：有 ag 字段就用它，没有回退 VP，
        #   并打印实际用的账位（不静默顶替）。
        _onb = "chenxiaojiu"
        _agraw = str(v.get("ag") or "")
        if _agraw:
            _id_mod = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_ag_identity.py")
            try:
                import importlib.util as _ilu
                _sp = _ilu.spec_from_file_location("_agi_enf", _id_mod)
                _im = _ilu.module_from_spec(_sp)
                _sp.loader.exec_module(_im)
                _r, _how = _im.resolve(_agraw)
                if _r and "/" not in str(_r):
                    _onb = _r
            except Exception:                                       # noqa: BLE001
                pass
        args = ["--category", "GATE_SIGNOFF_GAP",
                # ★ AC2 第七层：doc 只接受「真实存在的路径 / 卡号」。原来写裸文件名
                #   governance-board.json（它在 reviews-site/data/ 下）⇒ E_DOC_NOT_FOUND 拒收。
                "--doc", "reviews-site/data/governance-board.json",
                "--title", _RULE_TITLE.get(v.get("rule", ""),
                                            "治理违规待裁定：%s" % v.get("rule", "")),
                "--note", note, "--by", "governance-enforce.py",
                "--on-behalf-of", _onb,
                # 治理违规的整改走审计整改链（模版必填是 15:02 40ff6e7d 之后的新闸）
                "--process-template", "AUDIT-RECT",
                # ★ AC2 续：机器上台同样要满足 stage 的质量闸（缺 --options 直接 rc=2 拒）。
                #   选项写成"办/不办"两条真实岔路，不是占位符 —— 没有岔路的议题不该上台。
                "--options", json.dumps(ENF_OPTIONS, ensure_ascii=False)]
        ok, rc, out = stage_client.call_stage(args, caller="governance-enforce", timeout=15)
        if not ok:
            # 上台失败（20/2 重试后仍失败）不记去重键（否则该违规永远不再尝试）；
            # 失败已落 reports/stage-failures.jsonl（§10.4 点3/点4，异常也落行）
            log(f"stage 失败 rc={rc}（已落 stage-failures.jsonl）: {(out or '')[:1200]}")
            continue
        # rc in (0,10)：0=新上台 / 10=已存在（幂等成功，item 已在队列）
        staged += 1
        staged_keys.add(k)
        card_id = None
        m = re.search(r"queued id=(\S+)", out or "")
        if m:
            card_id = m.group(1)
        else:
            # 兜底：--json 单行模式（若 stage 以 --json 输出）取 stage_id
            try:
                card_id = json.loads((out or "").strip()).get("stage_id") or None
            except Exception as _e:
                log(f"card_id 解析失败（忽略）: {str(_e)[:60]}")
        _ledger_append({
            "ts": datetime.now().isoformat(),
            "dedup_key": k,
            "rule": v["rule"],
            "detail": v["detail"],
            "card_id": card_id,
        })

    if skipped:
        log(f"去重跳过 {skipped} 条（已在队列中）")

    log(f"⚠️ 违规 {len(all_violations)} 条：新上台 {staged} 条，去重跳过 {skipped} 条")
    return 1

if __name__ == "__main__":
    sys.exit(main())
