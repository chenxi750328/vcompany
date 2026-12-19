#!/usr/bin/env python3
"""workflow-view.py —— 工作流「展示 + 运行」一体化件（总裁 2026-11-29 定）

总裁原话（这是需求真源，不是我的复述）：
  「总裁桌面已经有了啊，我一直以为你建的 WORKFLOW 就是 A+总裁工作台；底层用什么不重要，
    可以用适配器实现，可以换底层引擎，先把这个 WORKFLOW 的展示和运行搞起来，
    否则我完全不知道你们在干啥，每天看到一堆的 TASK 没有结果。」

⇒ 本件按"适配器 + 展示 + 运行"三层做，**底层可换**：

  【适配层】`Source` 接口：只要实现 `cards()`（返回 id→卡 dict，末行胜）即可换底层。
           目前两个实现：
             LedgerSource  —— data/task-registry.jsonl（现在用这个，是唯一审计真源）
             JsonSource    —— 任意 JSONL（给将来 Temporal/Camunda 导出用，一行一卡，键同名）
           换引擎时**只换这一层**，展示与运行不动 ⇒ 总裁要的"可以用适配器实现"。

  【展示层】五列看板：待办 / 进行中 / 待核验 / 阻塞 / 已闭环。
           每卡现算：停了多久（age_h）、该谁做（owner）、下一动作（next_action）、
           什么时候该催（due_at，超时标红）。页面 60s 自刷新。

  【运行层】`--advance`：对**超期**的卡按 due_at 发一次唤醒（走 dispatch-poll，幂等去重），
           把"谁在什么时候被叫醒"落到 data/workflow/advance.jsonl。
           ★ 红线：**只发唤醒，绝不改卡状态**。卡的状态只能由承接的 AG 自己写；
             自动件替人推进状态，等于绕过 RR-05 的人审。

用法：
  python3 tools/workflow-view.py                 # 生成 reviews-site/WORKFLOW.html
  python3 tools/workflow-view.py --json           # 机读（展示层同一份计算）
  python3 tools/workflow-view.py --advance --dry-run   # 看会叫醒谁（不发）
  python3 tools/workflow-view.py --advance        # 真发（每个卡 6h 内只发一次）
  python3 tools/workflow-view.py --check          # 页面是否过期 / 关键段是否齐全
退出码：0 正常 / 3 有红（有超期卡或有卡无人可唤醒）/ 20 写不了
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
CLONES = os.path.join(ROOT, "config/agnet/clones.json")
OUT = os.path.join(ROOT, "reviews-site/WORKFLOW.html")
PLAN = os.path.join(ROOT, "data/workflow/plan.jsonl")      # 人工/CTO 指定的下一动作与时限（sidecar）
WFAPI = os.path.join(ROOT, "tools/workflow-api.py")        # WORKFLOW 创建/展示/挂接接口（模版真源在文档）
MODEL_JSON = os.path.join(os.environ.get("VCOMPANY_LEDGER_ROOT") or ROOT, "reviews-site/data/workflow-model.json")  # TSK-DEL-0975：与 serve DATA 同一份，供 /api/workflow 读取
ADV = os.path.join(ROOT, "data/workflow/advance.jsonl")    # 推进流水（append-only）
POLL = os.path.join(ROOT, "tools/dispatch-poll.py")

# 列定义：status → 列。★ 不在表里的状态**不猜**，落到"未知"列并在页面上点名（新增状态必须显式归类）
# ★ 2026-11-29T14:4x：第一版只归了 12 个状态，实测台账里有 **378 张落到"未知"** ——
#   而"未知"这一列如果没人看，等于把 378 张卡从看板上删掉（比不显示更坏：页面看着是齐全的）。
#   实测未知分布：ruled 250｜executed 64｜canceled 45｜accepted 6｜proposed 5｜其余 8。
#   归类依据（写在这里，便于反驳）：
#     ruled/ruled_pending_execution  → 已裁决 ≠ 已闭环，但**没有下一步可催**（等人执行），放"已闭环"会在语义上骗人，
#                                      故单列"已裁决"，SLA=None（不催，但要能看见）
#     executed/accepted/partial_done → 已执行/已接受 = 终态族 ⇒ 已闭环
#     canceled/superseded            → 终态 ⇒ 已闭环
#     proposed/pending_clarification/queued → 等答复/等派 ⇒ 阻塞（要催）
COLUMNS = [
    ("todo", "待办", {"open"}),
    ("doing", "进行中", {"in_progress"}),
    ("verify", "待核验", {"done"}),
    ("blocked", "阻塞", {"blocked", "pending", "pending_president", "proposed",
                         "pending_clarification", "queued"}),
    ("ruled", "已裁决(待执行)", {"ruled", "ruled_pending_execution", "pending_close"}),
    ("closed", "已闭环", {"closed", "verified", "cancelled", "canceled", "rejected", "archived",
                          "withdrawn", "executed", "accepted", "partial_done", "superseded"}),
]
# 每列的"该催时长"（小时）。★ 这是策略参数，不是事实；改它等于改推进节奏，须写下理由。
SLA_H = {"todo": 48, "doing": 6, "verify": 12, "blocked": 36, "ruled": None, "closed": None, "unknown": None}
# 不是人的 owner 值（自动化/历史脏值），唤醒它们没有意义
NON_HUMAN = {"wake", "task-update.py", "president", "总裁", "backfill-cases", "cerebellum", "-", "", "None"}


class Source:
    """适配层接口：换底层引擎只实现 cards()。"""

    name = "abstract"

    def cards(self):
        raise NotImplementedError


class LedgerSource(Source):
    name = "ledger(data/task-registry.jsonl，末行胜)"

    def __init__(self, path=LEDGER):
        self.path = path

    def cards(self):
        out = {}
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError:
                    continue
                cid = r.get("id")
                if cid:
                    out[str(cid)] = r          # 文件序末行覆盖 = 末行胜
        return out


class JsonSource(Source):
    """任意 JSONL（一行一卡，键同名）—— 给将来从 Temporal/Camunda 导出用。"""

    name = "jsonl(外部引擎导出)"

    def __init__(self, path):
        self.path = path

    def cards(self):
        out = {}
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    r = json.loads(line)
                    out[str(r.get("id"))] = r
        return out


def now():
    return datetime.datetime.now().astimezone()


def parse_ts(s):
    """★ 台账里混着两种写法：带时区（+08:00）与不带时区。不统一就会
    `TypeError: can't subtract offset-naive and offset-aware datetimes`——
    这不是"数据脏"，是**同一字段承载两种时间表示**；本函数按本机时区补齐，别的什么都不改。"""
    if not s:
        return None
    try:
        d = datetime.datetime.fromisoformat(str(s))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.datetime.now().astimezone().tzinfo)
    return d


def seat_sessions():
    m = {}
    try:
        for c in json.load(open(CLONES, encoding="utf-8")).get("clones", []):
            sid = str(c.get("sid_current") or "")
            for key in (c.get("ledger_actor"), c.get("clone_id")):
                if sid and key:
                    m[str(key)] = sid
    except Exception:
        pass
    return m


def load_plan():
    plan = {}
    if os.path.exists(PLAN):
        for line in open(PLAN, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            if r.get("id"):
                plan[str(r["id"])] = r          # 末行胜
    return plan


def column_of(status):
    s = str(status)
    for key, _label, sts in COLUMNS:
        if s in sts:
            if key == "verify":
                return key
            return key
    return "unknown"


def next_action(card, col):
    st = str(card.get("status"))
    owner = str(card.get("owner_seat") or "")
    if col == "todo":
        return "指派 owner 并认领" if not owner or owner in NON_HUMAN else "认领并执行"
    if col == "doing":
        return "交付（产出件 + 回执），或说明卡在哪"
    if col == "verify":
        return "第二席核验（≠执行者，≠派单方）"
    if col == "blocked":
        return "解阻：先答『在等谁 / 等什么』，等不到就升级上台"
    if col == "ruled":
        return "裁决已下，等执行人落笔（不催签，催执行）"
    if col == "closed":
        return "—"
    return "状态未归类 ⇒ 先补归类规则"


def build_model(src=None, ts_now=None):
    src = src or LedgerSource()
    cards = src.cards()
    ts_now = ts_now or now()
    plan = load_plan()
    sess = seat_sessions()
    rows = []
    for cid, c in cards.items():
        st = str(c.get("status"))
        col = column_of(st)
        upd = c.get("updated_ts") or c.get("created_ts")
        d = parse_ts(upd)
        age = round((ts_now - d).total_seconds() / 3600, 1) if d else None
        p = plan.get(cid) or {}
        sla = p.get("sla_h") or SLA_H.get(col)
        due = p.get("due_at")
        if not due and sla is not None and d is not None:
            due = (d + datetime.timedelta(hours=sla)).isoformat(timespec="seconds")
        dd = parse_ts(due)
        overdue = bool(dd and ts_now > dd and col != "closed")
        owner = str(c.get("owner_seat") or "")
        rows.append({
            "id": cid, "title": str(c.get("title") or c.get("subject") or "")[:70],
            "status": st, "column": col, "owner": owner,
            "updated": upd, "age_h": age, "sla_h": sla,
            "due_at": due, "overdue_h": (round((ts_now - dd).total_seconds() / 3600, 1) if overdue else None),
            "next_action": p.get("next_action") or next_action(c, col),
            "plan_src": "plan.jsonl" if p else "rule",
            "owner_has_session": owner in sess,
            "vba": c.get("verified_by_ag"),
        })
    cols = {}
    for key, label, _ in COLUMNS + [("unknown", "未知", set())]:
        cols[key] = {"label": label, "cards": [r for r in rows if r["column"] == key]}
    for k in cols:
        cols[k]["n"] = len(cols[k]["cards"])
    overdue_rows = sorted([r for r in rows if r["overdue_h"]], key=lambda x: -x["overdue_h"])
    return {"generated_at": ts_now.isoformat(timespec="seconds"), "source": src.name,
            "cards": len(rows), "columns": cols, "overdue": overdue_rows[:30],
            "overdue_n": len(overdue_rows)}


def advance(model, dry=True, cap=5, cooldown_h=6, only=None):
    """运行层：对超期卡发唤醒（走 dispatch-poll），只发唤醒、不改卡状态。"""
    ts_now = now()
    done_recent = {}
    if os.path.exists(ADV):
        for line in open(ADV, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            # ★ 冷却只认**真发出去的**那一次（sent=true）。第一版把"失败尝试"也记成冷却，
            #   于是修好原因后重跑会静默跳过 6 小时（screen 上只有 tried=0，看不出为什么）。
            #   判据：冷却的前提是"已经做过"，不是"试过一次"。
            if r.get("sent"):
                done_recent[str(r.get("id"))] = r.get("ts")
    sess = seat_sessions()
    events, skipped = [], []
    # ★ 不能只在"超期榜前 30 条"里挑：榜是页面用的截断视图（`overdue[:30]`），
    #   而推进要覆盖**全部**超期卡，否则 --only 指定一张不在榜上的卡会"找不到"，
    #   屏幕上表现为"什么都没干"（tried=0），这正是我第一版的表现。
    _all = [r for col in model["columns"].values() for r in col["cards"] if r["overdue_h"]]
    _all.sort(key=lambda x: -(x["overdue_h"] or 0))
    pool = _all if only is None else [r for r in _all if r["id"] in only]
    for r in pool:
        if len([e for e in events if e["sent"]]) >= cap:
            skipped.append({"id": r["id"], "why": "cap"})
            continue
        # ★★ 实测（2026-11-29T14:32）：派单队列**只收 status=open 的卡**
        #   （`dispatch-poll --enqueue` 回 `E_STATUS_NOT_OPEN`），所以"待核验/阻塞/已裁决"三列
        #   不能靠这个通道推进 —— 它们的推进动作分别是"派第二席核验""解阻""催执行"，
        #   通道不同。这里如实记为 channel_unavailable，不许假装发出去了。
        if r["column"] != "todo":
            skipped.append({"id": r["id"], "why": "channel_unavailable:列=%s（队列只收 open 单）" % r["column"]})
            continue
        owner = r["owner"]
        sid = sess.get(owner)
        if owner in NON_HUMAN or not sid:
            skipped.append({"id": r["id"], "why": "no_session:%s" % (owner or "未指派")})
            continue
        prev = parse_ts(done_recent.get(r["id"]))
        if prev and (ts_now - prev).total_seconds() < cooldown_h * 3600:
            skipped.append({"id": r["id"], "why": "cooldown"})
            continue
        reason = "workflow-advance：%s 已停 %sh（列=%s，SLA=%sh）⇒ %s" % (
            r["id"], r["age_h"], r["column"], r["sla_h"], r["next_action"])
        # ★ 实测：enqueue 必须带 --note（派单正文），否则 `E_NOTE_REQUIRED` 拒收
        #   —— 这正是"空壳派单"防线：叫醒一个人却不说要干什么，等于发噪音。
        #   正文用"该卡的下一动作 + 停了多久 + 什么时限"，一句话能干活。
        note = ("【推进】%s《%s》现停在「%s」列 %sh（时限 %sh）。下一步：%s。"
                "完成后请把结果写回卡（task-update --id %s --status … --note-append …），"
                "需要第二席核验的在这一条里点名。此条由 workflow-view --advance 按 due_at 自动叫醒，"
                "只叫醒、不改卡状态。"
                % (r["id"], r["title"][:40], r["column"], r["age_h"], r["sla_h"],
                   r["next_action"], r["id"]))
        cmd = [sys.executable, POLL, "--enqueue", "--task", r["id"], "--seat", owner,
               "--session", sid, "--reason", reason, "--note", note]
        if dry:
            cmd.append("--dry-run")
        rc, out = 99, ""
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
            rc, out = p.returncode, (p.stdout or p.stderr or "").strip()[:300]
        except Exception as e:
            out = "%s: %s" % (type(e).__name__, e)
        ev = {"ts": ts_now.isoformat(timespec="seconds"), "id": r["id"], "owner": owner,
              "session": sid, "dry_run": dry, "poll_rc": rc, "poll_out": out,
              "next_action": r["next_action"], "age_h": r["age_h"], "sent": rc == 0 and not dry}
        events.append(ev)
    if not dry and events:
        os.makedirs(os.path.dirname(ADV), exist_ok=True)
        with open(ADV, "a", encoding="utf-8") as f:
            for e in events:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return {"at": ts_now.isoformat(timespec="seconds"), "dry_run": dry, "cap": cap,
            "tried": len(events), "sent": len([e for e in events if e["sent"]]),
            "skipped": skipped, "events": events}


def wf_model():
    """取 WORKFLOW 挂接模型（调 workflow-api --json）。取不到就如实返回错误，不编造。"""
    try:
        p = subprocess.run([sys.executable, WFAPI, "--json"], capture_output=True, text=True, timeout=300)
        if p.stdout.strip().startswith("{"):
            return json.loads(p.stdout), ""
        return None, (p.stderr or p.stdout or "").strip()[:200]
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)


# ───────────────────── 流程图（FLOW）─────────────────────
# 总裁 2026-11-29T14:5x：「我看了，只有一个一个的卡，没看到 FLOW 的展示啊。」
# ⇒ 要的不是"卡列表"，是**流程在跑**：阶段一格一格，卡在哪一格、那一格堵了几张、堵了多久。
#
# ★ 阶段判定是**推断**，不是台账里的字段（实测 1499 卡里 `substage` 出现 **0** 次）——
#   真源文档 §"各模板的阶段 → 系统状态映射" 要求靠 substage 判断业务阶段，但生产数据里没有它。
#   所以本页把推断规则**印在页面上**，不藏着：状态定大格、关键词定小格、缺证据就落"未定位"格。
STAGE_ALIAS = {
    "TR1": ["需求", "分析", "or 入"],
    "TR2": ["分解", "设计", "接口", "方案"],
    "TR3": ["ar", "基线", "评审", "钉住"],
    "CDCP": ["立项", "go", "概念"],
    "PDCP": ["排期", "资源", "计划"],
    "开发": ["实现", "开发", "编码", "dev"],
    "测试": ["测试", "用例", "回归", "test"],
    "TR4": ["集成", "交付评审"],
    "TR5": ["发布", "版本"],
    "验收": ["验收", "accept"],
    "审计": ["审计", "audit"],
    "定位": ["定位", "复现", "根因"],
    "修复": ["修复", "fix"],
    "自测": ["自测", "selftest"],
    "复核": ["复核", "独立核验", "review"],
    "关单": ["关单", "关闭", "闭环"],
    "提案": ["提案", "提出"],
    "批准": ["批准", "总裁批"],
    "落地": ["落地", "实施"],
}


def _stage_keywords(name):
    base = re.sub(r"[（(].*?[)）]", "", str(name)).strip()
    kws = [base.lower()]
    for k, al in STAGE_ALIAS.items():
        if k.lower() in base.lower():
            kws.extend(a.lower() for a in al)
    return [k for k in kws if k]


# ★ 状态优先、关键词其次：真源文档给了「阶段 → 系统 status」的映射表（WO-FIX 一节），
#   所以**同一 status 在不同模版里落不同格**是设计如此，不是模糊。第一版只按关键词匹配，
#   结果 GOVERN-CHANGE 的 507 张里 168 张被塞进"评审"格（因为"评审"这个词在标题里到处都是）——
#   这就是"用词频当阶段"的典型错法。改成：先按模版的状态映射落格，状态本身不定阶段时（in_progress）
#   才用关键词细分。
STATUS_STAGE = {
    "GOV-CHANGE": {"open": "提案", "in_progress": "评审", "pending": "批准",
                   "pending_president": "批准", "ruled": "落地",
                   "ruled_pending_execution": "落地", "pending_close": "落地"},
    "WO-FIX": {"open": "定位", "in_progress": "修复", "done": "复核", "verified": "关单"},
    "PB-FLOW": {"open": "under_review", "in_progress": "locating", "done": "testing",
                "verified": "pending_close"},
    "IPD-FULL": {"open": "TR1", "in_progress": "TR2", "done": "验收", "verified": "验收"},
    "IPD-LITE": {"open": "需求-设计", "in_progress": "需求-设计", "done": "验收"},
    "EMERGENCY": {"open": "止血", "in_progress": "止血", "done": "复盘"},
    "BUDGET-REQ": {"open": "申请", "in_progress": "评估", "pending": "批准", "done": "核对"},
    "AUDIT-RECT": {"open": "整改", "in_progress": "整改", "done": "复核"},
}


def _stage_index_by_name(stages, want):
    """按阶段名子串找格号（want 可以是真源里的英文状态名或阶段名）。"""
    w = str(want).lower()
    for i, st in enumerate(stages):
        if w and w in str(st).lower():
            return i
    return None


def stage_of(card, stages, template=""):
    """把一张卡放到模版的某一格。规则（页面同印）：
       终态 → 末格之后（已闭环，不计入在途）
       status=done → 倒数第二格（待复核/待验收）
       其余 → 用 substage/标题/note 的关键词匹配阶段名；匹配不到落第 2 格（= 已开工未定位）。
    """
    st = str(card.get("status") or "")
    if st in ("closed", "verified", "executed", "accepted", "cancelled", "canceled",
              "rejected", "archived", "withdrawn", "superseded", "partial_done"):
        return len(stages), "终态"
    # ① 模版级状态映射优先（真源给了这张表）
    m = STATUS_STAGE.get(str(template), {})
    if st in m:
        i = _stage_index_by_name(stages, m[st])
        if i is not None:
            return i, "状态 %s → 模版映射『%s』" % (st, m[st])
        # 映射到的名字不在该模版阶段链里（如 IPD-FULL 的"验收"含在全称里）⇒ 落到匹配不到的关键词路径
    if st == "done":
        return max(0, len(stages) - 2), "状态=done（待复核/待验收）"
    hay = " ".join(str(card.get(k) or "") for k in ("substage", "title", "note", "subject")).lower()
    best, best_score = None, 0
    for i, s in enumerate(stages):
        score = sum(1 for kw in _stage_keywords(s) if kw and kw in hay)
        if score > best_score:
            best, best_score = i, score
    if best is not None:
        return best, "关键词命中阶段『%s』" % stages[best]
    return min(1, max(0, len(stages) - 1)), "无阶段证据 ⇒ 落『已开工未定位』"


def _jl(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    out.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    return out


def flow_instances():
    """读 FLOW 实例（调度层）与成员台账。★ 两层模型（总裁 2026-11-29）：
       调度层 = FLOW 实例（母卡 + 子卡）；执行层 = stage/substage（**冻结，本函数不碰**）。
       task↔FLOW 是多对多 ⇒ 成员关系只在台账 flow-members.jsonl 里，末行胜。
    """
    flo = _jl(os.path.join(ROOT, "data/flow/flows.jsonl"))
    last = {}
    for r in _jl(os.path.join(ROOT, "data/flow/flow-members.jsonl")):
        last[(r.get("flow_id"), r.get("task_id"))] = str(r.get("action") or "link")
    live = {}
    for (f, t), act in last.items():
        if act == "link":
            live.setdefault(f, set()).add(t)
    for f in flo:
        f["_members"] = sorted(live.get(f.get("flow_id"), set()))
    return flo


def _flow_cell(flows, limit=2):
    """把一个 task 的 FLOW 实例渲染成单元格：最多列 limit 个，其余记 +N（**不丢信息**：总数写明）。"""
    if not flows:
        return '<span style="color:#9ca3af">未挂 FLOW</span>'
    head = "、".join("<code>%s</code>" % esc(f) for f in flows[:limit])
    more = (' <span style="color:#6b7280">+%d</span>' % (len(flows) - limit)) if len(flows) > limit else ""
    return head + more


def task_flows():
    """★ 总裁 2026-11-29：「增加 flow 实例 ID 就行了。每个 TASK 都能连到 FLOW 实例上」。

    成员关系只在台账 data/flow/flow-members.jsonl（末行胜：同 (flow,task) 取最后一行；
    action=unlink 表示已摘除，不算）。task↔FLOW 是多对多 ⇒ 一张卡可能挂多个实例。
    返回 {task_id: [flow_id, ...]}（按 flow_id 排序，稳定）。
    """
    last = {}
    for r in _jl(os.path.join(ROOT, "data/flow/flow-members.jsonl")):
        last[(r.get("flow_id"), r.get("task_id"))] = str(r.get("action") or "link")
    out = {}
    for (f, t), act in last.items():
        if act == "link" and f and t:
            out.setdefault(t, []).append(f)
    for t in out:
        out[t].sort()
    return out


def render_flow_instances(model, wm):
    """FLOW 实例一行：母卡 + 子卡按阶段泳道。总裁 2026-11-29「只看到一个个卡，没看到 FLOW」。"""
    cards = {r["id"]: r for col in model["columns"].values() for r in col["cards"]}
    flows = flow_instances()
    if not flows:
        return ['<div class="note">读不到 FLOW 实例（<code>data/flow/flows.jsonl</code>）—— '
                '先跑 <code>python3 tools/flow-instance.py list</code>。</div>']
    # 模版 → 阶段链：从既有 WF 模型取（同一模版共用一条链），取不到给通用五格
    tpl = {}
    for w in ((wm or {}).get("workflows") or []):
        if w.get("stages") and w.get("template") not in tpl:
            tpl[w["template"]] = w["stages"]
    DEFAULT = ["提案", "评审", "批准", "落地", "验证"]

    h = []
    h.append('<div class="meta">两层模型（总裁 2026-11-29）：<b>调度层</b>=FLOW 实例（母卡 + 子卡），'
             '<b>执行层</b>=stage/substage（<b>冻结，不动</b>）。task↔FLOW 可多对多，'
             '关系只在台账 <code>data/flow/flow-members.jsonl</code>（末行胜，unlink 留痕不删行）。</div>')
    # 汇总表
    h.append('<table><tr><th>FLOW 实例</th><th>模版</th><th>母卡（主 TASK）</th>'
             '<th class="n">子卡</th><th class="n">在途</th><th class="n">终态</th></tr>')
    rows = []
    for f in flows:
        mem = f.get("_members") or []
        main = str(f.get("main_task") or "")
        subs = [t for t in mem if t != main]
        term = [t for t in subs if cards.get(t, {}).get("column") in ("terminal", "done", "closed")]
        rows.append((f, mem, main, subs, term))
    for f, mem, main, subs, term in sorted(rows, key=lambda r: -len(r[1])):
        h.append('<tr><td><code>%s</code></td><td>%s</td><td>%s</td>'
                 '<td class="n">%d</td><td class="n">%d</td><td class="n">%d</td></tr>'
                 % (esc(f.get("flow_id")), esc(f.get("template")),
                    ('<code>%s</code> %s' % (esc(main), esc(str(cards.get(main, {}).get("title") or "")[:34])))
                    if main else '<span class="b warn">未设母卡</span>',
                    len(subs), len(subs) - len(term), len(term)))
    h.append("</table>")

    for f, mem, main, subs, term in sorted(rows, key=lambda r: -len(r[1])):
        stages = tpl.get(str(f.get("template"))) or DEFAULT
        buckets = {i: [] for i in range(len(stages) + 1)}
        for t in subs:
            c = cards.get(t)
            if not c:
                continue
            i, _why = stage_of(c, stages, f.get("template"))
            buckets[min(i, len(stages))].append(c)
        inflight = sum(len(v) for k, v in buckets.items() if k < len(stages))
        h.append('<h3 style="font-size:13px;margin:16px 0 4px">%s <small>%s｜%s｜挂 %d 卡（子 %d）｜在途 %d｜终态 %d</small></h3>'
                 % (esc(f.get("flow_id")), esc(f.get("title")), esc(f.get("template")),
                    len(mem), len(subs), inflight, len(term)))
        mc = cards.get(main) if main else None
        if mc:
            h.append('<div class="meta" style="margin:0 0 6px">母卡 <code>%s</code> %s '
                     '（%s／%s／停 %sh）</div>'
                     % (esc(main), esc(str(mc.get("title"))[:70]), esc(str(mc.get("column"))),
                        esc(str(mc.get("owner") or "")), mc.get("age_h")))
        if not mem:
            h.append('<div class="note">这一实例还没有成员：跑 '
                     '<code>tools/flow-instance.py link --flow %s --task &lt;id&gt;</code></div>'
                     % esc(f.get("flow_id")))
            continue
        h.append('<div style="display:flex;gap:6px;align-items:stretch;overflow-x:auto;padding-bottom:4px">')
        for i, nm in enumerate(stages + ["✔ 已闭环"]):
            cs = buckets.get(i, [])
            mx = max([c.get("age_h") or 0 for c in cs], default=0)
            border = "#9ca3af" if not cs else ("#dc2626" if mx > 72 else ("#f59e0b" if mx > 24 else "#25653a"))
            col = "#991b1b" if (cs and mx > 72) else "#111827"
            h.append('<div style="flex:1 0 120px;background:#fff;border-top:3px solid %s;border-radius:4px;'
                     'padding:6px 8px;box-shadow:0 1px 2px rgba(0,0,0,.06)">'
                     '<div style="font-size:11.5px;color:#6b7280">%s</div>'
                     '<div style="font-size:18px;font-weight:700;color:%s">%d</div>'
                     '<div style="font-size:11px;color:#6b7280">最长停 %sh</div>%s</div>'
                     % (border, esc(nm), col, len(cs), mx,
                        "".join('<div style="font-family:ui-monospace,monospace;font-size:10.5px;'
                                'color:#374151;margin-top:2px">%s</div>' % esc(c["id"])
                                for c in sorted(cs, key=lambda x: -(x.get("age_h") or 0))[:2])))
        h.append("</div>")
    return h


def render_flow(wm, model):
    """每个 WORKFLOW 一行流程图：阶段格 + 每格卡数/最长停滞/代表卡号。"""
    if not wm:
        return ['<div class="note">没有 WORKFLOW 模型，画不出流程。</div>']
    cards = {r["id"]: r for col in model["columns"].values() for r in col["cards"]}
    h = []
    h.append('<div class="meta">每一格：<b>卡数 · 最长停滞 h · 代表卡号</b>（格边框转红 = 有卡停 &gt;72h）。'
             '阶段判定规则（<b>推断</b>，台账里 <code>substage</code> 实测 0 次）：'
             '①终态→末格「已闭环」②<b>先按模版的状态映射表</b>（GOV-CHANGE: open→提案/pending→批准/ruled→落地；'
             'WO-FIX: open→定位/in_progress→修复/done→复核/verified→关单；IPD: open→TR1/in_progress→TR2/done→验收）'
             '③状态本身不定阶段时（in_progress）再用标题/note 关键词细分 ④都没有⇒「已开工未定位」。</div>')
    for w in sorted(wm["workflows"], key=lambda x: -x["n_task"]):
        stages = w.get("stages") or []
        ids = w.get("member_ids") or [w["id"]]
        if not stages:
            h.append('<h3 style="font-size:13px;margin:12px 0 4px">%s <small>%s · 卡 %d · '
                     '<span class="b warn">无阶段链（非流程单）</span></small></h3>'
                     % (esc(w["id"]), esc(w["template"]), w["n_task"]))
            continue
        buckets = {i: [] for i in range(len(stages) + 1)}
        why = {}
        for cid in ids:
            c = cards.get(cid)
            if not c:
                continue
            i, r = stage_of(c, stages, w.get("template"))
            buckets[i].append(c)
            why[r] = why.get(r, 0) + 1
        inflight = sum(len(v) for k, v in buckets.items() if k < len(stages))
        h.append('<h3 style="font-size:13px;margin:14px 0 4px">%s <small>%s｜挂 %d 卡｜在途 %d｜'
                 '终态 %d</small></h3>'
                 % (esc(w["id"]), esc(w["template"]), w["n_task"], inflight,
                    len(buckets.get(len(stages), []))))
        # 进度条
        tot = max(1, w["n_task"])
        done_n = len(buckets.get(len(stages), []))
        h.append('<div style="height:6px;background:#e5e7eb;border-radius:3px;margin:4px 0 8px">'
                 '<div style="height:6px;width:%d%%;background:#25653a;border-radius:3px"></div></div>'
                 % int(100 * done_n / tot))
        h.append('<div style="display:flex;gap:6px;align-items:stretch;overflow-x:auto;padding-bottom:4px">')
        for i, st in enumerate(stages):
            cs = buckets[i]
            n = len(cs)
            mx = max([c["age_h"] or 0 for c in cs], default=0)
            top = sorted(cs, key=lambda c: -(c["age_h"] or 0))[:3]
            warm = "od" if (n and mx > 72) else ("na" if n and mx > 24 else "")
            bar = {"od": "#dc2626", "na": "#f59e0b"}.get(warm, "#9ca3af")
            h.append('<div style="flex:1 0 130px;background:#fff;border-top:3px solid %s;'
                     'border-radius:4px;padding:6px 8px;box-shadow:0 1px 2px rgba(0,0,0,.06)">'
                     '<div style="font-size:11.5px;color:#6b7280">%d. %s</div>'
                     '<div style="font-size:19px;font-weight:700;%s">%d</div>'
                     '<div style="font-size:11px;color:#6b7280">最长停 %sh</div>'
                     '%s</div>'
                     % (bar, i + 1, esc(st[:14]),
                        "color:#991b1b" if warm == "od" else "", n, round(mx, 0),
                        "".join('<div style="font-family:ui-monospace,monospace;font-size:10.5px;'
                                'color:#374151;margin-top:2px">%s</div>' % esc(c["id"][-22:]) for c in top)))
        # 已闭环格
        n = len(buckets.get(len(stages), []))
        h.append('<div style="flex:0 0 110px;background:#eef7ef;border-top:3px solid #25653a;'
                 'border-radius:4px;padding:6px 8px"><div style="font-size:11.5px;color:#25653a">'
                 '✔ 已闭环</div><div style="font-size:19px;font-weight:700;color:#25653a">%d</div>'
                 '<div style="font-size:11px;color:#6b7280">占 %d%%</div></div>'
                 % (n, int(100 * n / tot)))
        h.append("</div>")
        if w.get("template_doc"):
            h.append('<div class="meta" style="margin:2px 0 10px">模版真源：%s</div>'
                     % esc(w["template_doc"]))
    return h


def esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")



def _demo_path():
    return os.path.join(ROOT, "data/workflow/step0-taskdispatch-demo.json")


def render_step0_demo():
    """STEP0 任务调度 FT 的 WORKFLOW 模版+实例（总裁 2026-12-02 要求：模版/实例/运行模式/
    每个 TASK 节点的简述·责任 AG·可直接当 run-prompt 的结构化描述·正常与异常的 NEXT ACTION）。
    评审按钮：同意 / 批注+驳回 —— 复用 8300 既有 /api/verdicts（总裁签）与 /api/annotations。
    """
    try:
        d = json.load(open(_demo_path(), encoding="utf-8"))
    except Exception as e:
        return ['<div class="note">读不到 STEP0 示范实例（data/workflow/step0-taskdispatch-demo.json）：%s</div>' % esc(str(e))]
    tpl = d.get("template") or {}
    ins = (d.get("instances") or [{}])[0]
    doc = ins.get("flow_id") or "WF-STEP0"
    h = []
    _corr = d.get("president_corrections") or []
    if _corr:
        h.append('<div class="note"><b>本版按总裁 2026-12-02 三条纠正重做：</b><ul style="margin:4px 0 0 18px">'
                 + "".join('<li>%s</li>' % esc(c) for c in _corr) + '</ul></div>')
    h.append('<div class="meta">本段由 <code>data/workflow/step0-taskdispatch-demo.json</code> 生成 · '
             '复算：<code>python3 tools/workflow-view.py</code>｜评审键：同意／批注＋驳回（写入 '
             '<code>data/verdicts.log.jsonl</code> 与 <code>data/annotations.jsonl</code>）</div>')
    # 模版 + 实例头
    h.append('<table><tr><th>模版</th><td><code>%s</code> %s</td></tr>'
             '<tr><th>模版阶段链</th><td>%s</td></tr>'
             '<tr><th>实例</th><td><code>%s</code> %s</td></tr>'
             '<tr><th>运行模式</th><td><b>%s</b> —— %s</td></tr>'
             '<tr><th>调度模式</th><td><b>软 %s</b>｜<b>硬 %s</b></td></tr>'
             '<tr><th>主 TASK / 现态</th><td><code>%s</code> · %s</td></tr>'
             '<tr><th>身份口径</th><td>%s</td></tr></table>'
             % (esc(tpl.get("id")), esc(tpl.get("name")),
                " → ".join(esc(x) for x in (tpl.get("stages") or [])),
                esc(ins.get("flow_id")), esc(ins.get("title")),
                esc(ins.get("run_mode")), esc((d.get("run_modes") or {}).get(ins.get("run_mode"), "")),
                esc((d.get("scheduling_modes") or {}).get("SOFT", {}).get("def", "")),
                esc((d.get("scheduling_modes") or {}).get("HARD", {}).get("def", "")),
                esc(ins.get("main_task")), esc(ins.get("status_now")),
                esc(ins.get("identity_note"))))
    # 软调度触发方式（总裁第 4 点）
    sm = (d.get("scheduling_modes") or {}).get("SOFT") or {}
    h.append('<h2>软调度：触发调度器的方式</h2><table><tr><th>项</th><th>内容</th></tr>')
    h.append('<tr><td>调度器</td><td><code>%s</code> / %s / %s</td></tr>'
             % (esc((sm.get("current") or {}).get("ag")), esc((sm.get("current") or {}).get("title")),
                esc((sm.get("current") or {}).get("sid"))))
    for i, t in enumerate(sm.get("trigger") or [], 1):
        h.append('<tr><td>触发 %d</td><td>%s</td></tr>' % (i, esc(t)))
    h.append('</table>')
    # 节点
    h.append('<h2>FLOW 节点（每个 TASK：简述 · 责任 AG/SUBAG · 可直接当 run-prompt · 正常/异常 NEXT ACTION）</h2>')
    h.append('<table><tr><th>#</th><th>阶段</th><th>TASK 卡（点进原始信息）</th><th>TASK 简述</th>'
             '<th>责任 AG（clone/role）</th><th>SUBAG</th><th>结构化执行描述（可直接喂 run_start）</th>'
             '<th>正常 ⇒ NEXT</th><th>异常 ⇒ NEXT</th></tr>')
    for n in ins.get("nodes") or []:
        ow = n.get("owner") or {}
        subs = "、".join("%s(%s)" % (x.get("name"), x.get("why")) for x in (n.get("subags") or [])) or "—"
        ok = n.get("on_success") or {}
        bad = n.get("on_fail") or {}
        _ref = n.get("task_ref")
        _link = ('<a href="/TASK.html?id=%s"><code>%s</code></a>' % (esc(_ref), esc(_ref))) if _ref \
                else '<span class="b warn">未建单</span>'
        h.append('<tr><td><b>%s</b></td><td>%s</td><td>%s</td><td>%s</td>'
                 '<td><code>%s</code>/%s<br><span class="f">role=%s</span></td><td>%s</td>'
                 '<td><code style="white-space:pre-wrap;display:block">%s</code>'
                 '<span class="f">期望：%s</span></td>'
                 '<td><b>%s</b><br><span class="f">%s</span></td>'
                 '<td><b>%s</b><br><span class="f">%s</span></td></tr>'
                 % (esc(n.get("id")), esc(n.get("stage")), _link, esc(n.get("brief")),
                    esc(ow.get("clone")), esc(ow.get("ag")), esc(ow.get("role")), esc(subs),
                    esc(n.get("run_prompt")), esc(n.get("expect")),
                    esc(ok.get("next")), esc(ok.get("action")),
                    esc(bad.get("next")), esc(bad.get("action"))))
    h.append('</table>')
    # 评审区
    h.append('<h2>总裁评审（同意 / 批注＋驳回）</h2>')
    h.append('<div class="note" id="wfverd">评审对象：<code>%s</code>（这份 WORKFLOW 模版 + 实例）。'
             '同意 ⇒ 记 <code>GO</code>；批注＋驳回 ⇒ 记 <code>NO-GO</code> 并把批注原文一起落盘。'
             '签字只认总裁身份（服务端校验），AG 不得代签。</div>' % esc(doc))
    h.append('<div style="margin:6px 0 14px"><button onclick="wfVerd(\'GO\')">✅ 同意</button> '
             '<button onclick="wfVerd(\'NO-GO\')">📝 批注 + 驳回</button> '
             '<span id="wfmsg" class="f"></span></div>')
    h.append("""<script>
async function wfVerd(decision){
  let cond='';
  if(decision==='NO-GO'){ cond=prompt('请写批注（驳回理由，会原样落盘）：',''); if(cond===null) return; if(!cond.trim()){alert('驳回必须写批注');return;} }
  const r=await fetch('/api/verdicts',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({doc:'%s',decision:decision,conditions:cond})});
  let j={}; try{j=await r.json()}catch(e){}
  document.getElementById('wfmsg').textContent=(r.ok?('已记录：'+decision+(cond?('（批注已落盘）'):'')):('失败 rc='+r.status+' '+(j.code||j.error||'')));
  if(r.ok) setTimeout(()=>location.reload(),800);
}
</script>""" % esc(doc))
    return h



_FLOW_SNAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..",
                          "reviews-site", "data", "wf-WF-STEP0-FT.json")


def _load_flow_snap():
    """实例状态快照：优先现算（tools/workflow-instance.py --write），失败才读上次落盘。"""
    try:
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "workflow-instance.py"),
                        "--flow", "WF-STEP0-FT", "--write"],
                       capture_output=True, text=True, timeout=120)
    except Exception:
        pass
    try:
        return json.load(open(_FLOW_SNAP, encoding="utf-8"))
    except Exception:
        return None


_ST_BADGE = {"完成": "ok", "已核验": "ok", "待核验": "warn", "进行中": "warn",
             "阻塞": "bad", "定义错误": "bad", "待验收": "warn", "未建单": "", "未开始": ""}


def render_ft_flow():
    """总裁 2026-12-02 11:4x 四条要求：
       ① 链要全（设计→设计评审→开发→开发评审→测试→测试评审→上库(CI)→QA→版本发布），最终要交付版本
       ② 每步的分支/循环要写出来（评审出问题回设计/回开发），WORKFLOW 是动态的
       ③ 要展示实例运行状态、每个节点的状态
       ④ 它不只是给人看，而是**实例状态真源**，给调度器提供信息推进调度
    """
    snap = _load_flow_snap()
    if not snap:
        return ['<div class="note">读不到实例状态（tools/workflow-instance.py 未产出）——'
                '页面不猜状态。</div>']
    demo = {}
    try:
        demo = json.load(open(_demo_path(), encoding="utf-8"))
    except Exception:
        pass
    h = []
    # ① 全链
    h.append('<div class="note"><b>这是一条完整链，不是六段</b>：'
             '设计 → 设计评审 → 开发 → 开发评审 → 测试 → 测试评审 → 上库(CI 状态) → QA → 版本发布。'
             '末端必须落到<b>版本交付</b>（投 VP 验收），否则前面的绿都不算数。</div>')
    pills = []
    for it in snap["nodes"]:
        cls = _ST_BADGE.get(it["state"], "")
        flowbox = 'background:#fff;border:1px solid #d1d5db'
        if cls == "ok":
            flowbox = "background:#dcfce7;border:1px solid #16a34a"
        elif cls == "bad":
            flowbox = "background:#fee2e2;border:1px solid #dc2626"
        elif cls == "warn":
            flowbox = "background:#fef3c7;border:1px solid #d97706"
        pills.append('<div style="%s;border-radius:6px;padding:6px 8px;min-width:96px;font-size:12px">'
                     '<div style="font-weight:600">%s</div>'
                     '<div style="color:#4b5563">%s</div></div>'
                     % (flowbox, esc(it["stage"]), esc(it["state"])))
    h.append('<div style="display:flex;gap:6px;overflow-x:auto;margin:8px 0;align-items:center">'
             + '<span style="color:#9ca3af">→</span>'.join(pills) + "</div>")
    # ② 调度器读数（状态真源）
    h.append("<h2>调度器读数（节点状态的机器可读真源）</h2>")
    h.append('<div class="note">页面只是本快照的视图。<b>调度器不读页面文本、不读聊天</b>，只读：'
             '<code>python3 tools/workflow-instance.py --next</code> 或 '
             '<code>GET /api/workflow/instance?id=WF-STEP0-FT</code>。'
             '节点状态 = 台账末行胜：<code>%s</code>（坏行 %d）。</div>'
             % (esc(snap["ledger"]["path"]), snap["ledger"]["bad_lines"]))
    nxt = snap.get("next")
    h.append('<table><tr><th>flow.state</th><th>next 节点</th><th>为什么是它</th><th>可直接当 run prompt</th></tr>')
    if nxt:
        h.append("<tr><td><span class='b %s'>%s</span></td><td><b>%s %s</b>（%s）</td><td>%s</td>"
                 "<td style='font-size:11.5px'>%s</td></tr>"
                 % (_ST_BADGE.get(nxt["state"], ""), esc(snap["state"]), esc(nxt["node"]),
                    esc(nxt["stage"]), esc(nxt["task_ref"] or "无卡"), esc(nxt["reason"]),
                    esc(nxt.get("run_prompt") or "")))
    else:
        h.append("<tr><td><span class='b ok'>done</span></td><td colspan=3>全链完成（无下一步）</td></tr>")
    h.append("</table>")
    if snap.get("blocked"):
        h.append('<div class="note" style="background:#fef2f2;border-color:#dc2626">'
                 '<b>阻塞节点</b>：' + "；".join("%s（%s）%s" % (b["node"], esc(b["task_ref"] or "无卡"), esc(b["why"]))
                                                for b in snap["blocked"]) + "</div>")
    cnt = snap["counts"]
    h.append('<div class="meta">节点状态计数：' + "｜".join(
        "%s %d" % (k, v) for k, v in cnt.items() if v) + '</div>')
    # ②.5 越序判据（总裁 2026-12-02 11:5x「为何设计评审没完测试核验就跑了」）
    viol = snap.get("violations") or []
    if viol:
        h.append('<div class="note" style="background:#fef2f2;border-color:#dc2626">'
                 '<b>越序 %d 处：这条链我们并没有按顺序跑</b> —— 页面照实显示说明不了"链是对的"，'
                 '只有顺序判据能说明。逐条：%s</div>'
                 % (len(viol), "；".join("<b>%s %s</b>（%s）卡在前序 %s 之后"
                                        % (esc(v["node"]), esc(v["stage"]), esc(v["state"]),
                                           esc("、".join("%s %s" % (b["node"], b["state"])
                                                        for b in v["blocked_by"])))
                                        for v in viol)))
    h.append('<div class="note">推进只走一个口：<code>tools/workflow-instance.py --advance N&lt;节点&gt;</code>'
             ' —— 不是 next、或存在越序 ⇒ 直接拒绝（E_NOT_NEXT / E_ORDER_VIOLATION），'
             '并落 <code>data/workflow/advances.jsonl</code>。手改卡状态绕不过这条。</div>')
    # ③ 节点状态表
    h.append("<h2>每个节点：谁做、什么状态、凭什么这么判、下一步/失败回哪儿</h2>")
    h.append("<table><tr><th>节点</th><th>阶段</th><th>状态</th><th>TASK 原始信息</th>"
             "<th>判据（为什么是这个状态）</th><th>交付物</th><th>通过 → 下一步</th>"
             "<th>失败/驳回 → 回到哪</th></tr>")
    for it in snap["nodes"]:
        ref = it["task_ref"]
        link = ('<a href="/TASK.html?id=%s">%s</a>' % (esc(ref), esc(ref))) if ref else \
            '<span class="b warn">未建单</span>'
        fails = "；".join("%s ← %s" % (esc(f.get("to")), esc(f.get("when")))
                         for f in (it.get("on_fail") or [])) or "—"
        ok_to = it.get("on_pass") or {}
        h.append("<tr><td><b>%s</b></td><td>%s</td><td><span class='b %s'>%s</span></td>"
                 "<td>%s</td><td>%s</td><td>%s</td><td>%s ← %s</td><td>%s</td></tr>"
                 % (esc(it["id"]), esc(it["stage"]), _ST_BADGE.get(it["state"], ""), esc(it["state"]),
                    link, esc(it["why"]) + ("　<span class='b bad'>越序</span>" if it.get("order_violation") else ""),
                    esc(it.get("deliverable") or ""),
                    esc(str(ok_to.get("to") or "—")), esc(ok_to.get("when") or ""), fails))
    h.append("</table>")
    # ④ 分支与循环
    h.append("<h2>分支与循环（WORKFLOW 是动态的，不是一条直线）</h2>")
    h.append('<div class="note">回退<b>不许就地改</b>：评审发现实现错 ⇒ 回开发；发现方案错 ⇒ 回设计。'
             '判据错（负控不红）⇒ 回测试改判据，<b>不许改实现让它变绿</b>。'
             'CI 红 ⇒ 回开发，不许跳门禁上库。VP 不收 ⇒ 按批注指向回开发或回设计。</div>')
    h.append("<table><tr><th>从</th><th>条件</th><th>回到</th><th>理由</th></tr>")
    for it in snap["nodes"]:
        for f in (it.get("on_fail") or []):
            h.append("<tr><td>%s %s</td><td>失败/驳回</td><td><b>%s</b></td><td>%s</td></tr>"
                     % (esc(it["id"]), esc(it["stage"]), esc(f.get("to")), esc(f.get("when"))))
    h.append("</table>")
    # ⑤ 运行模式与调度模式
    modes = (demo.get("run_modes") or {}), (demo.get("scheduling_modes") or {})
    if any(modes):
        h.append("<h2>运行模式 / 调度模式（本实例怎么跑）</h2>")
        h.append("<table><tr><th>项</th><th>本实例</th><th>说明</th></tr>")
        h.append("<tr><td>运行模式</td><td><b>%s</b></td><td>%s</td></tr>"
                 % (esc(snap.get("run_mode") or ""),
                    esc((demo.get("run_modes") or {}).get("SINGLE-AG") or "")))
        h.append("<tr><td>调度模式</td><td><b>%s</b></td><td>%s</td></tr>"
                 % (esc(snap.get("sched_mode") or ""),
                    esc(((demo.get("scheduling_modes") or {}).get("SOFT") or {}).get("def") or "")))
        h.append("<tr><td>责任 AG</td><td>%s / %s</td><td>%s</td></tr>"
                 % (esc((snap.get("owner") or {}).get("ag") or ""),
                    esc((snap.get("owner") or {}).get("role") or ""),
                    esc((demo.get("run_modes") or {}).get("AG-TEAM") or "")))
        h.append("</table>")
    corr = demo.get("president_corrections") or []
    if corr:
        h.append("<h2>总裁 2026-12-02 纠正逐条落地</h2><table><tr><th>#</th><th>总裁要求</th></tr>")
        for i, c in enumerate(corr if isinstance(corr, list) else list(corr), 1):
            h.append("<tr><td>%d</td><td>%s</td></tr>" % (i, esc(c)))
        h.append("</table>")
    return h


def render(model):
    ts = model["generated_at"]
    h = ["<!doctype html><html lang=zh><head><meta charset=utf-8>",
         "<title>工作流 · 展示与运行</title><style>",
         """body{font:14px/1.55 -apple-system,"Segoe UI","PingFang SC",sans-serif;margin:0;padding:20px 24px;background:#f7f8fa;color:#111}
h1{font-size:19px;margin:0 0 2px}h2{font-size:14px;margin:22px 0 6px;color:#374151}
.meta{color:#6b7280;font-size:12px;margin-bottom:14px}
.board{display:flex;gap:10px;align-items:flex-start;overflow-x:auto}
.col{flex:1 1 0;min-width:210px;background:#eef1f5;border-radius:6px;padding:8px}
.col h3{margin:0 0 8px;font-size:13px;display:flex;justify-content:space-between}
.col h3 b{font-size:16px}
.card{background:#fff;border-radius:5px;padding:7px 9px;margin-bottom:6px;box-shadow:0 1px 2px rgba(0,0,0,.06);font-size:12.5px}
.card .id{font-family:ui-monospace,monospace;font-size:11.5px;color:#374151}
.card .t{color:#1f2937;margin:2px 0}
.card .f{color:#6b7280;font-size:11.5px}
.card.od{border-left:3px solid #dc2626}
.card.na{border-left:3px solid #f59e0b}
.b{display:inline-block;padding:0 5px;border-radius:3px;font-size:11px;font-weight:600}
.b.ok{background:#dcfce7;color:#166534}.b.bad{background:#fee2e2;color:#991b1b}.b.warn{background:#fef3c7;color:#92400e}
@media (max-width:900px){body{padding:14px 10px}h1{font-size:17px}}
table{border-collapse:collapse;width:100%;background:#fff;margin:6px 0}
th,td{border:1px solid #e5e7eb;padding:5px 8px;font-size:12.5px;text-align:left}
th{background:#f3f4f6;font-size:11.5px}
td.n{text-align:right;font-variant-numeric:tabular-nums}
.note{background:#fff7ed;border-left:3px solid #f59e0b;padding:8px 11px;font-size:12.5px;margin:8px 0}
code{background:#f3f4f6;padding:1px 4px;border-radius:3px;font-size:11.5px}""",
         "</style></head><body>"]
    # ── WORKFLOW 工作台（总裁 2026-12-03：建立/可视运行/人工介入/事后审计统一在一张页面上）
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) + "/flow-sim")
        import console_html
        h.append(console_html.HTML)
    except Exception as _e:  # 工作台挂了不能把整张页面拖死
        h.append(f"<div class=note>WORKFLOW 工作台区块加载失败：{_e}</div>")
    h.append("<h1>工作流 · 展示与运行</h1>")
    h.append('<div class="meta">生成 %s｜适配层：%s｜%d 卡｜60 秒自刷新｜'
             '复算：<code>python3 tools/workflow-view.py --json</code>'
             '｜<a href="/STEP0-WORKFLOW.html">STEP0 逐条闸门明细（S0-1…S0-5b / 五域）→</a></div>'
             % (esc(ts), esc(model["source"]), model["cards"]))
    h.append('<div class="note"><b>这一页回答的是"你们在干啥"</b>：每张卡现在<b>该谁做、下一步是什么、'
             '停了多久、什么时候该催</b>。红边 = 已超期（该催未催）；橙边 = 到期但还没到点。'
             '<br><b>运行</b>＝对超期卡发唤醒（<code>--advance</code>），<b>只叫醒人，不改卡状态</b> —— '
             '状态只能由承接的 AG 自己写（RR-05 不许自动件替人推进）。</div>')
    wm_flow, werr_flow = model.get("_wf") or (None, "未生成")
    # ★★ 总裁 2026-11-29T15:3x：「② 绘制 FLOW 页面」——FLOW 实例（调度层）必须在最前面，
    #   因为这一页原来只有"一个个卡"和"模版级 WF 行"，读者看不到"这一堆卡属于哪个 FLOW"。
    h.append("<h2>STEP0 任务调度 FT：WORKFLOW 全链 + 实时状态（实例状态真源）</h2>")
    h.extend(render_ft_flow())
    h.append("<h2>附：模版本体与评审按钮（模版/实例 JSON、同意/批注驳回）</h2>")
    h.extend(render_step0_demo())
    h.append("<h2>FLOW 实例（调度层）：每个实例的母卡与子卡</h2>")
    h.extend(render_flow_instances(model, wm_flow))
    h.append("<h2>流程图：每个 WORKFLOW 模版走到哪一格</h2>")
    h.extend(render_flow(wm_flow, model))
    if wm_flow is None:
        h.append('<div class="note">读不到 WORKFLOW 模型：%s</div>' % esc(werr_flow))

    # 看板
    _tf2 = task_flows()
    _n_noflow = sum(1 for r in model["overdue"] if r["id"] not in _tf2)
    h.append('<h2>五列看板（按状态）</h2><div class="board">')
    for key, label, _ in COLUMNS + [("unknown", "未知", set())]:
        c = model["columns"][key]
        h.append('<div class="col"><h3><span>%s</span><b>%d</b></h3>' % (esc(label), c["n"]))
        shown = 0
        # 排序：超期优先、其次停得久
        for r in sorted(c["cards"], key=lambda x: (-(x["overdue_h"] or 0), -(x["age_h"] or 0))):
            if shown >= 12:
                h.append('<div class="f" style="padding:4px 2px;color:#6b7280">… 还有 %d 张（见下方表格）</div>'
                         % (c["n"] - shown))
                break
            cls = "card od" if r["overdue_h"] else ("card na" if r["owner"] and not r["owner_has_session"] else "card")
            h.append('<div class="%s"><div class="id">%s</div><div class="t">%s</div>'
                     '<div class="f">%s｜停 %sh%s</div><div class="f">FLOW %s</div><div class="f">→ %s</div></div>'
                     % (cls, esc(r["id"]), esc(r["title"][:46]),
                        esc(r["owner"] or "未指派"), esc(r["age_h"]),
                        ("｜超期 %sh" % esc(r["overdue_h"])) if r["overdue_h"] else "",
                        _flow_cell(_tf2.get(r["id"])),
                        esc(r["next_action"][:40])))
            shown += 1
        h.append("</div>")
    h.append("</div>")

    # 超期榜
    h.append("<h2>该催的（超期 %d 张，按超期时长）</h2>" % model["overdue_n"])
    h.append("<table><tr><th>卡</th><th>FLOW</th><th>列</th><th>owner</th><th>停了</th><th>超期</th><th>下一动作</th><th>能叫醒?</th></tr>")
    _tf = task_flows()
    for r in model["overdue"][:30]:
        h.append("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td class=n>%sh</td><td class=n>%sh</td>"
                 "<td>%s</td><td>%s</td></tr>"
                 % (esc(r["id"]), _flow_cell(_tf.get(r["id"])), esc(r["column"]), esc(r["owner"] or "未指派"), esc(r["age_h"]),
                    esc(r["overdue_h"]), esc(r["next_action"][:44]),
                    '<span class="b ok">是</span>' if r["owner_has_session"] else '<span class="b bad">无会话</span>'))
    h.append("</table>")

    # 今日推进
    h.append("<h2>今日推进流水（advance.jsonl 末 12 条）</h2>")
    evs = []
    if os.path.exists(ADV):
        for line in open(ADV, encoding="utf-8"):
            line = line.strip()
            if line:
                try:
                    evs.append(json.loads(line))
                except json.JSONDecodeError:
                    pass
    if evs:
        h.append("<table><tr><th>时刻</th><th>卡</th><th>发给</th><th>结果</th></tr>")
        for e in evs[-12:]:
            ok = "已送达" if e.get("sent") else ("dry-run" if e.get("dry_run") else "未送达")
            b = "ok" if e.get("sent") else "warn"
            h.append('<tr><td>%s</td><td><code>%s</code></td><td>%s</td>'
                     '<td><span class="b %s">%s</span> <small>%s</small></td></tr>'
                     % (esc(str(e.get("ts"))[11:19]), esc(e.get("id")), esc(e.get("owner")),
                        b, ok, esc(str(e.get("poll_out"))[:80])))
        h.append("</table>")
    else:
        h.append('<div class="note">还没有推进记录。跑 <code>python3 tools/workflow-view.py --advance --dry-run</code> '
                 '先看会叫醒谁，再去掉 <code>--dry-run</code> 真发。</div>')

    h.append('<div class="meta">数据源：台账（唯一审计真源）+ data/workflow/plan.jsonl（下一动作/时限，可由人指定）+ '
             'data/workflow/advance.jsonl（推进流水）。换底层引擎只改适配层 <code>Source.cards()</code>，'
             '本页与推进逻辑不动。</div></body></html>')
    return "\n".join(h)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--advance", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cap", type=int, default=5)
    ap.add_argument("--only", default="", help="只推进这些卡（逗号分隔）")
    ap.add_argument("--only-plan", action="store_true",
                    help="只推进 data/workflow/plan.jsonl 里点名的卡（定时器默认用它，避免全站叫醒造成噪音）")
    a = ap.parse_args()
    model = build_model()
    if a.advance:
        only = set(x.strip() for x in a.only.split(",") if x.strip()) or None
        if a.only_plan:
            # ★ 定时器默认只推"计划内"的卡：285 张超期全叫一遍=噪音，人会把所有唤醒都忽略，
            #   推进机制就此失效。判据：**自动叫醒必须有名单**，名单来自 plan.jsonl（可被人审）。
            only = set(load_plan().keys())
        res = advance(model, dry=a.dry_run, cap=a.cap, only=only)
        print(json.dumps(res, ensure_ascii=False, indent=1))
        return 0 if not res["skipped"] or res["sent"] or res["dry_run"] else 3
    if a.json:
        print(json.dumps(model, ensure_ascii=False, indent=1))
        return 3 if model["overdue_n"] else 0
    if a.check:
        if not os.path.exists(OUT):
            print("❌ 页面不存在", file=sys.stderr)
            return 3
        html = open(OUT, encoding="utf-8").read()
        need = ["五列看板", "该催的", "今日推进流水"]
        miss = [n for n in need if n not in html]
        stale = os.path.getmtime(OUT) < os.path.getmtime(LEDGER)
        print("页 %d 字节｜缺段 %s｜比台账旧 %s" % (len(html), miss or "无", "是" if stale else "否"),
              file=sys.stderr)
        return 3 if (miss or stale) else 0
    model["_wf"] = wf_model()
    html = render(model)
    try:
        os.makedirs(os.path.dirname(MODEL_JSON), exist_ok=True)
        wm = model["_wf"][0]
        with open(MODEL_JSON + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"workflow": wm, "error": model["_wf"][1],
                       "generated_at": model["generated_at"]}, f, ensure_ascii=False)
        os.replace(MODEL_JSON + ".tmp", MODEL_JSON)
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(html)
        os.replace(tmp, OUT)
    except OSError as e:
        print("❌ 写失败：%s" % e, file=sys.stderr)
        return 20
    print("✅ %s（%d 字节）｜卡 %d｜超期 %d｜%s"
          % (OUT, len(html), model["cards"], model["overdue_n"],
             "，".join("%s %d" % (v["label"], v["n"]) for k, v in model["columns"].items())),
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
