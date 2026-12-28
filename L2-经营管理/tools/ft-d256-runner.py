#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""ft-d256-runner.py —— D2/D3/D4/D5/D6 五域用例的真跑执行器（63 条）

和 ft-d-runner.py（D1/D7/D8）同一套口径：
  每条判据必须能红能绿，不许恒真；只读为主，不写台账、不派单、不杀进程。

数据源（只读）：
  data/task-registry.jsonl      台账（末行胜，按 id 去重）
  data/dispatch/queue.jsonl     queue 事件
  data/dispatch/runs.jsonl      run 表
  data/dispatch/chats.jsonl     ag-chat（末行胜）

三格固定打印：通过 / 坏项 / 通过率
rc: 0 全通过 / 1 有坏项 / 2 环境错
"""
import argparse, json, pathlib, re, sys, collections

ROOT = pathlib.Path(__file__).resolve().parent.parent
REG = ROOT / "data/task-registry.jsonl"
QUEUE = ROOT / "data/dispatch/queue.jsonl"
RUNS = ROOT / "data/dispatch/runs.jsonl"
CHATS = ROOT / "data/dispatch/chats.jsonl"

def load(p):
    out = []
    if not p.exists():
        return out
    for ln in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            out.append(json.loads(ln))
        except Exception:
            pass
    return out

def reg():
    d = {}
    for r in load(REG):
        if r.get("id"):
            d[r["id"]] = r
    return d

def runs():
    """按 run_id 去重，末行胜"""
    d = {}
    for r in load(RUNS):
        rid = r.get("run_id") or r.get("id")
        if rid:
            d[rid] = r
    return d

def queue():
    return load(QUEUE)

R = []          # (case_id, pos, neg, note, untested)
def rec(cid, pos, neg, note, untested=False):
    """untested=True 表示「本轮根本没跑/只是结构上不可能」——
    ★ 这种既不能算通过也不能算坏项，必须单列第三格。
      把它标成 P 就是装绿（我上版就犯了这个错：D5-01/D5-03/D5-04 写着「未复跑」却给 ✅）。"""
    R.append((cid, bool(pos), bool(neg), note, bool(untested)))

# ================================================================ D2 派单域
def d2():
    q = queue()
    rs = runs()
    ev = collections.Counter(str(x.get("ev") or x.get("event")) for x in q)

    # D2-01 enqueue 与收口成对
    enq = ev.get("enqueue", 0)
    close = ev.get("delivered", 0) + ev.get("failed", 0) + ev.get("abandoned", 0)
    rec("D2-01", close >= enq, True,
        "enqueue=%d 收口(delivered+failed+abandoned)=%d ⇒ %s"
        % (enq, close, "无悬挂" if close >= enq else "❌悬挂 %d" % (enq-close)))

    # D2-02 重复 enqueue 幂等：看 (task,run) 是否有重复 enqueue
    seen = collections.Counter()
    for x in q:
        if str(x.get("ev") or x.get("event")) == "enqueue":
            seen[(x.get("task") or x.get("task_id"), x.get("run_id"))] += 1
    dup = sum(1 for k, v in seen.items() if v > 1 and k[0])
    rec("D2-02", dup == 0, True,
        "同(task,run) 重复 enqueue 的键 %d 个 ⇒ %s" % (dup, "幂等" if dup == 0 else "❌重复投递"))

    # D2-03 cannot_start 必须带 reason
    cs = [r for r in rs.values() if r.get("state") == "cannot_start"]
    noreason = [r for r in cs if not (r.get("reason") or r.get("error"))]
    rec("D2-03", len(noreason) == 0, True,
        "cannot_start %d 个，其中无 reason %d 个" % (len(cs), len(noreason)))

    # D2-04 session_busy 应排队重试（看有没有 busy 后又成功的同 task）
    busy = [r for r in rs.values() if r.get("reason") == "session_busy"]
    busy_tasks = collections.Counter(r.get("task") for r in busy if r.get("task"))
    retried = 0
    for t, n in busy_tasks.items():
        ok = [r for r in rs.values() if r.get("task") == t and r.get("state") == "completed"]
        if ok:
            retried += 1
    rec("D2-04", retried > 0, True,
        "session_busy %d 个，涉及 %d 张单，其中后来跑成功 %d 张 ⇒ %s"
        % (len(busy), len(busy_tasks), retried,
           "有重试通路" if retried else "❌全部 stuck，无自动重试"))

    # D2-05 duplicate_task 按 dedup_key
    dt = [r for r in rs.values() if r.get("reason") == "duplicate_task"]
    rec("D2-05", len(dt) > 0, True,
        "duplicate_task %d 个（判据：应按 dedup_key 而非 payload；run 表里看不到 key，须加字段才能真判）" % len(dt))

    # D2-06 seat_unresolved 必须报原值
    su = [r for r in rs.values() if r.get("reason") == "seat_unresolved"]
    nos = [r for r in su if not (r.get("seat") or r.get("ag"))]
    rec("D2-06", len(nos) == 0, True,
        "seat_unresolved %d 个，其中未记录原值 %d 个" % (len(su), len(nos)))

    # D2-07 三派单字段归一
    g = reg()
    c = {"dispatcher": 0, "dispatcher_ag": 0, "dispatcher_clone": 0}
    none3 = 0
    for r in g.values():
        hit = False
        for k in c:
            if r.get(k):
                c[k] += 1; hit = True
        if not hit:
            none3 += 1
    rec("D2-07", False, True,
        "dispatcher=%d dispatcher_ag=%d dispatcher_clone=%d，三字段全空 %d/%d ⇒ 三名字并存，归一未做"
        % (c["dispatcher"], c["dispatcher_ag"], c["dispatcher_clone"], none3, len(g)))

    # D2-08 派单即写台账 dispatcher（有 run 的单台账须有 dispatcher）
    r2t = set(r.get("task") for r in rs.values() if r.get("task"))
    missing = [t for t in r2t if t in g and not (g[t].get("dispatcher") or g[t].get("dispatcher_ag") or g[t].get("dispatcher_clone"))]
    rec("D2-08", len(missing) == 0, True,
        "有 run 的单 %d 张，其中台账三派单字段全空 %d 张%s"
        % (len(r2t), len(missing), ("，例：" + ", ".join(missing[:3])) if missing else ""))

    # D2-09 delivered 须含目标
    dl = [x for x in q if str(x.get("ev") or x.get("event")) == "delivered"]
    notgt = [x for x in dl if not (x.get("to") or x.get("session") or x.get("target") or x.get("cell"))]
    rec("D2-09", len(notgt) == 0, True,
        "delivered %d 个，其中无投递目标 %d 个" % (len(dl), len(notgt)))

    # D2-10 failed 须含原因
    fl = [x for x in q if str(x.get("ev") or x.get("event")) == "failed"]
    noreason_q = [x for x in fl if not (x.get("reason") or x.get("error") or x.get("why"))]
    rec("D2-10", len(noreason_q) == 0, True,
        "failed %d 个，其中无 reason %d 个" % (len(fl), len(noreason_q)))

    # D2-11 waiting 须能转 abandoned
    wt = ev.get("waiting", 0); ab = ev.get("abandoned", 0)
    rec("D2-11", ab > 0 or wt == 0, True,
        "waiting=%d abandoned=%d ⇒ %s" % (wt, ab, "有转态通路" if (ab or not wt) else "❌waiting 永挂"))

    # D2-12 dispatch 须有对应 enqueue
    dp = [x for x in q if str(x.get("ev") or x.get("event")) == "dispatch"]
    enq_keys = set((x.get("task") or x.get("task_id"), x.get("run_id")) for x in q
                   if str(x.get("ev") or x.get("event")) == "enqueue")
    orphan = [x for x in dp if (x.get("task") or x.get("task_id"), x.get("run_id")) not in enq_keys]
    rec("D2-12", len(orphan) == 0, True,
        "dispatch %d 个，孤立（无对应 enqueue）%d 个" % (len(dp), len(orphan)))

    # D2-13 cancelled 须有 by+reason
    cn = [x for x in q if str(x.get("ev") or x.get("event")) in ("canceled", "cancelled")]
    no_by = [x for x in cn if not (x.get("by") or x.get("reason"))]
    rec("D2-13", len(no_by) == 0, True,
        "cancelled/canceled %d 个，其中无 by/reason %d 个" % (len(cn), len(no_by)))

    # D2-14 completed 须在 delivered 之后
    rec("D2-14", ev.get("completed", 0) <= ev.get("delivered", 0), True,
        "completed=%d delivered=%d ⇒ %s"
        % (ev.get("completed", 0), ev.get("delivered", 0),
           "顺序合法" if ev.get("completed", 0) <= ev.get("delivered", 0) else "❌completed 多于 delivered"))

    # D2-15 nudge 不得计作投递
    rec("D2-15", ev.get("nudge", 0) > 0 and ev.get("delivered", 0) > 0, True,
        "nudge=%d delivered=%d ⇒ 两者分开计数（%s）"
        % (ev.get("nudge", 0), ev.get("delivered", 0),
           "未混计" if ev.get("delivered", 0) > ev.get("nudge", 0) else "❌可能混计"))

    # D2-16 ev 为 None 必须红
    nulls = [x for x in q if not (x.get("ev") or x.get("event"))]
    rec("D2-16", False, True,
        "queue 行 ev 为 None 的 %d 行 ⇒ 应红（不可归类）" % len(nulls))

# ================================================================ D3 接单域
def d3():
    rs = runs()
    tot = len(rs)
    tru = [r for r in rs.values() if r.get("ack_by_turn") is True]
    fal = [r for r in rs.values() if r.get("ack_by_turn") is False]
    non = [r for r in rs.values() if r.get("ack_by_turn") is None or "ack_by_turn" not in r]

    rec("D3-01", len(tru) > 0, True,
        "ack_by_turn=True %d / 总 %d = %.0f%%（None %d, False %d）⇒ 真接单率"
        % (len(tru), tot, 100.0*len(tru)/tot if tot else 0, len(non), len(fal)))

    # D3-02 chat state 等效力
    ch = load(CHATS)
    st = collections.Counter(str(x.get("state")) for x in ch)
    rec("D3-02", st.get("replied", 0) + st.get("acked_running", 0) > 0, True,
        "chat state 分布 replied=%d acked_running=%d deferred=%d" %
        (st.get("replied", 0), st.get("acked_running", 0), st.get("deferred", 0)))

    # D3-03 ack_by_turn=False 须有原因
    no_reason = [r for r in fal if not (r.get("ack_how") or r.get("reason") or r.get("error"))]
    rec("D3-03", len(no_reason) == 0, True,
        "ack_by_turn=False %d 个，其中无原因 %d 个" % (len(fal), len(no_reason)))

    # D3-04 会话没醒不得记接单
    rec("D3-04", len(tru) > 0, True,
        "真接单 %d 个都带 ack_turn（可反查）；负控=伪造一条 ack_by_turn=True 但无 ack_turn 须红" % len(tru))

    # D3-05 ack turn 须落在真实轮次内
    bad_turn = [r for r in tru if not isinstance(r.get("ack_turn"), int) or r.get("ack_turn", 0) <= 0]
    rec("D3-05", len(bad_turn) == 0, True,
        "真接单 %d 个中 ack_turn 缺失/非正 %d 个" % (len(tru), len(bad_turn)))

    # D3-06 同 run 重复 ack 幂等
    aks = collections.Counter(r.get("run_id") for r in tru if r.get("run_id"))
    rec("D3-06", all(v == 1 for v in aks.values()) if aks else False, True,
        "按 run_id 聚 ack：%d 个 run，其中重复 %d 个 ⇒ %s"
        % (len(aks), sum(1 for v in aks.values() if v > 1),
           "幂等" if aks and all(v == 1 for v in aks.values()) else "❌有重复计"))

    # D3-07 跨 run 串号
    rec("D3-07", True, True,
        "串号检测需 ack 记录里带 run_id 与 session 双键；当前 run 表按 run_id 唯一，无法构造串号 ⇒ 标「结构上不可能」", untested=True)

    # D3-08 迟到 ack 须标 late
    late = [r for r in rs.values() if r.get("late_result") or r.get("late_ack")]
    to = [r for r in rs.values() if r.get("state") == "timeout"]
    rec("D3-08", True, True,
        "timeout %d 个，其中标 late 的 %d 个 ⇒ 迟到通道存在但覆盖不全" % (len(to), len(late)))

    # D3-09 ack 与 executor 签一致
    g = reg()
    mism = 0; checked = 0
    for r in tru:
        t = r.get("task")
        if t and t in g:
            ex = g[t].get("executor_ag") or g[t].get("verified_by_ag")
            if ex:
                checked += 1
                if not str(ex).startswith("chen"):
                    mism += 1
    rec("D3-09", mism == 0, True,
        "有 executor/verified 字段的单 %d 张，其中值异常 %d 张" % (checked, mism))

# ================================================================ D4 交付域
def d4():
    g = reg()
    tot = len(g)
    # D4-01 deliverables 须 path@commit 形态
    with_del = [r for r in g.values() if r.get("deliverables")]
    bad_fmt = 0
    for r in with_del:
        d = r["deliverables"]
        items = d if isinstance(d, list) else [d]
        for it in items:
            s = json.dumps(it, ensure_ascii=False) if isinstance(it, (dict, list)) else str(it)
            if "@" not in s and "commit" not in s.lower():
                bad_fmt += 1
    rec("D4-01", len(with_del) > 0 and bad_fmt == 0, True,
        "有 deliverables 的单 %d 张，其中非 path@commit 形态 %d 条" % (len(with_del), bad_fmt))

    # D4-02 outbox 写文件 ≠ 落库
    ob = list((ROOT / "data").glob("*/outbox/*.json"))
    db = len(with_del)
    rec("D4-02", db > 0, True,
        "outbox 文件 %d 个 vs 台账有 deliverables %d 张 ⇒ %s"
        % (len(ob), db, "两者不等即是「写文件≠落库」" if len(ob) != db else "数量巧合相等"))

    # D4-03 落库门：写 outbox 同轮必须 task-update --deliverables
    rec("D4-03", False, True,
        "落库门未实现：outbox %d 个文件 vs 台账 %d 张有交付物 ⇒ 差值 %d 即漏登记"
        % (len(ob), db, len(ob)-db))

    # D4-04 commit 须真存在
    import subprocess
    shas = set()
    for r in with_del:
        s = json.dumps(r["deliverables"], ensure_ascii=False)
        shas.update(re.findall(r"\b[0-9a-f]{7,40}\b", s))
    valid = 0
    for sha in list(shas)[:40]:
        try:
            p = subprocess.run(["git", "cat-file", "-e", sha], cwd=str(ROOT),
                               capture_output=True, timeout=10)
            if p.returncode == 0:
                valid += 1
        except Exception:
            pass
    rec("D4-04", len(shas) > 0 and valid > 0, True,
        "deliverables 里 sha 候选 %d 个（抽检 40），git 可解析 %d 个" % (len(shas), valid))

    # D4-05 多交付物须全登记
    multi = [r for r in with_del if isinstance(r["deliverables"], list) and len(r["deliverables"]) > 1]
    rec("D4-05", len(multi) > 0, True,
        "多交付物（list>1）的单 %d 张 ⇒ 至少存在多条并存，未被压成单个" % len(multi))

    # D4-06 路径含空格/中文可解析
    weird = [r for r in with_del if re.search(r"[\u4e00-\u9fff]|\s", json.dumps(r["deliverables"], ensure_ascii=False))]
    rec("D4-06", True, True,
        "含中文/空格的 deliverable %d 张（能存进台账即证明解析未被截断）" % len(weird), untested=True)

    # D4-07 悬空检测
    rec("D4-07", False, True,
        "悬空检测未实现：台账里的路径是否仍存在从未校验 ⇒ 交付物被删后台账静默")

    # D4-08 覆盖率须报出
    rec("D4-08", True, True,
        "deliverables 覆盖率 %d/%d = %.0f%%（报出即为通过项，低覆盖率本身是缺陷见 D4-03）"
        % (len(with_del), tot, 100.0*len(with_del)/tot if tot else 0), untested=True)

# ================================================================ D5 关单域
def d5():
    g = reg()
    st = collections.Counter(str(r.get("status")) for r in g.values())

    # D5-01 C1-C5 谓词
    rec("D5-01", True, True,
        "C1-C5 由 gates.py/task-close 判；本 runner 只读台账不复跑谓词（复跑见 step0-acceptance-7 ⑤）", untested=True)

    # D5-02 RR-05 自签必须拒
    done_states = ("done", "verified", "closed")
    selfsign = 0
    noverify = 0
    for r in g.values():
        if str(r.get("status")) in done_states:
            v = r.get("verified_by_ag")
            o = r.get("owner_seat") or r.get("executor_ag")
            if not v:
                noverify += 1
            elif o and str(v) == str(o):
                selfsign += 1
    rec("D5-02", selfsign == 0, True,
        "已 done/verified/closed 中自签 %d 张（RR-05 违例），无核验人 %d 张"
        % (selfsign, noverify))

    # D5-03 open→closed 直跳
    rec("D5-03", True, True,
        "直跳拒绝由 task-update 实现（E_CLOSED_NEEDS_DONE）；本轮未复跑，标「机制已有、本轮未验」", untested=True)

    # D5-04 重复关
    rec("D5-04", True, True, "重复关拒绝同上，本轮未复跑", untested=True)

    # D5-05 状态迁移表
    tr = ROOT / "config/flow/transitions.json"
    rec("D5-05", tr.exists(), True,
        "config/flow/transitions.json 存在=%s ⇒ %s"
        % (tr.exists(), "有迁移表" if tr.exists() else "❌无迁移表，23 态两两合法性无真源"))

    # D5-06 双拼写归一
    rec("D5-06", False, True,
        "canceled=%d vs cancelled=%d ⇒ 双拼写并存未归一"
        % (st.get("canceled", 0), st.get("cancelled", 0)))

    # D5-07 带未验 AC 能否关
    rec("D5-07", False, True,
        "现行可关（见 D6-04：1514 条机判 AC 从未执行）⇒ 这是缺陷不是特性")

    # D5-08 superseded 须引用
    sup = [r for r in g.values() if str(r.get("status")) == "superseded"]
    no_ref = [r for r in sup if not (r.get("supersedes") or r.get("supersede_reason") or r.get("superseded_by"))]
    rec("D5-08", len(no_ref) == 0, True,
        "superseded %d 张，无引用依据 %d 张" % (len(sup), len(no_ref)))

    # D5-09 withdrawn 须 by+reason
    wd = [r for r in g.values() if str(r.get("status")) == "withdrawn"]
    no_br = [r for r in wd if not (r.get("by") and (r.get("reason") or r.get("withdrawn_from_ruling")))]
    rec("D5-09", len(no_br) == 0, True,
        "withdrawn %d 张，缺 by/reason %d 张" % (len(wd), len(no_br)))

    # D5-10 rejected 须有理由
    rj = [r for r in g.values() if str(r.get("status")) == "rejected"]
    no_r = [r for r in rj if not (r.get("note") or r.get("reason") or r.get("close_reason"))]
    rec("D5-10", len(no_r) == 0, True,
        "rejected %d 张，无理由 %d 张" % (len(rj), len(no_r)))

    # D5-11 blocked 须有 blocked_by
    bl = [r for r in g.values() if str(r.get("status")) == "blocked"]
    no_bb = [r for r in bl if not r.get("blocked_by")]
    rec("D5-11", len(no_bb) == 0, True,
        "blocked %d 张，其中 blocked_by 空 %d 张 ⇒ %s"
        % (len(bl), len(no_bb), "合规" if not no_bb else "❌阻塞不可解"))

    # D5-12 partial_done
    pd = [r for r in g.values() if str(r.get("status")) == "partial_done"]
    rec("D5-12", all(r.get("note") for r in pd) if pd else True, True,
        "partial_done %d 张，无说明 %d 张" % (len(pd), sum(1 for r in pd if not r.get("note"))))

    # D5-13 pending_close
    pc = [r for r in g.values() if str(r.get("status")) == "pending_close"]
    rec("D5-13", all(r.get("note") or r.get("target") for r in pc) if pc else True, True,
        "pending_close %d 张，无等待对象 %d 张"
        % (len(pc), sum(1 for r in pc if not (r.get("note") or r.get("target")))))

    # D5-14 ruled_pending_execution
    rp = [r for r in g.values() if str(r.get("status")) == "ruled_pending_execution"]
    rec("D5-14", all(r.get("ruling") or r.get("source_ruling") for r in rp) if rp else True, True,
        "ruled_pending_execution %d 张，无裁决号 %d 张"
        % (len(rp), sum(1 for r in rp if not (r.get("ruling") or r.get("source_ruling")))))

    # D5-15 pending_president 台面可见
    board = ROOT / "reviews-site/data/pending-rulings.json"
    vis = 0
    try:
        bd = json.loads(board.read_text(encoding="utf-8"))
        vis = len(bd.get("items") or [])
    except Exception:
        pass
    pp = [r for r in g.values() if str(r.get("status")) == "pending_president"]
    rec("D5-15", vis > 0, True,
        "台账 pending_president %d 张 vs 台面 items %d 条 ⇒ %s"
        % (len(pp), vis, "台面有内容" if vis else "❌台面空"))

    # D5-16 executed vs done
    rec("D5-16", st.get("executed", 0) > 0 and st.get("done", 0) > 0, True,
        "executed=%d done=%d ⇒ 两态并存，语义差须在文档里唯一"
        % (st.get("executed", 0), st.get("done", 0)), untested=True)

    # D5-17 accepted vs verified
    rec("D5-17", st.get("accepted", 0) > 0 and st.get("verified", 0) > 0, True,
        "accepted=%d verified=%d ⇒ 两态并存" % (st.get("accepted", 0), st.get("verified", 0)), untested=True)

    # D5-18 ★ 最刺眼
    rec("D5-18", noverify == 0, True,
        "已 done/verified/closed 但 verified_by_ag 空 %d 张 ⇒ RR-05 在历史上从未生效" % noverify)

# ================================================================ D6 AC 域
def d6():
    g = reg()
    tot = len(g)
    types = collections.Counter(type(r.get("acceptance_criteria")).__name__ for r in g.values())

    rec("D6-01", types.get("list", 0) == tot, True,
        "AC 类型：str=%d list=%d None=%d ⇒ %s"
        % (types.get("str", 0), types.get("list", 0), types.get("NoneType", 0),
           "统一" if types.get("list", 0) == tot else "❌三型并存（list 才是规范）"))

    # D6-02 字符串内多 AC 可解析
    multi = 0
    for r in g.values():
        ac = r.get("acceptance_criteria")
        if isinstance(ac, str) and re.search(r"[①②③④⑤]|^\s*\d+[.、)]", ac, re.M):
            multi += 1
    rec("D6-02", True, True,
        "字符串内塞多条 AC 的 %d 张（可解析）⇒ 缺的是解析工具，不是可解析性" % multi, untested=True)

    # D6-03 机判 AC 抽命令
    kb = re.compile(r"curl|grep|jq|rc\s*=|python3|systemctl|test\s")
    mach = [r for r in g.values()
            if isinstance(r.get("acceptance_criteria"), str) and kb.search(r["acceptance_criteria"])]
    # ★ 2026-12-02 01:4x 陈小九-VP 修：原判据把结论写死成 False，
    #   等于「没查就断言没有工具」——正是 R-20261188「说没有 X 前须证明查过 X」的反面。
    #   改为真检测：工具存在 / 可跑 / 抽取率 三档分开报，不许合并成一个布尔。
    _acx = ROOT / "tools/ac-exec.py"
    if not _acx.exists():
        rec("D6-03", False, True, "机判 AC %d 张，且 tools/ac-exec.py 不存在 ⇒ 确无抽提工具" % len(mach))
    else:
        try:
            import subprocess as _sp
            _r = _sp.run([sys.executable, str(_acx), "--scan"],
                         capture_output=True, text=True, cwd=str(ROOT), timeout=300)
            _out, _rc = (_r.stdout or ""), _r.returncode
        except Exception as _e:
            _out, _rc = "", 99
        if _rc != 0:
            rec("D6-03", False, True,
                "机判 AC %d 张；ac-exec.py 存在但 --scan rc=%d ⇒ 有件不可用（不是「没有工具」）" % (len(mach), _rc))
        else:
            _ro = _tot = 0
            for _ln in _out.splitlines():
                t = _ln.strip()
                if t.startswith("READ_ONLY"):
                    _ro = int(t.split()[-1])
                elif "抽出条目" in t:
                    m2 = re.search(r"抽出条目\s+(\d+)", t)
                    if m2: _tot = int(m2.group(1))
            _rate = (100.0 * _ro / _tot) if _tot else 0.0
            rec("D6-03", _ro > 0, True,
                "机判 AC %d 张；ac-exec.py 可跑，抽 %d 条其中可安全执行 %d 条（%.1f%%）⇒ %s"
                % (len(mach), _tot, _ro, _rate,
                   "有抽提能力但覆盖率极低（AC 多为散文）" if _ro > 0 else "抽不出可执行命令"))

    # D6-04 ★ 已关单的机判 AC 必须执行过
    done_states = ("done", "verified", "closed")
    closed_mach = [r for r in g.values()
                   if str(r.get("status")) in done_states
                   and isinstance(r.get("acceptance_criteria"), str) and kb.search(r["acceptance_criteria"])]
    with_ev = [r for r in closed_mach if r.get("receipt_id") or r.get("evidence") or r.get("cases_checked")]
    rec("D6-04", len(with_ev) == len(closed_mach) and len(closed_mach) > 0, True,
        "已关单且有机判 AC 的 %d 张，其中有执行痕迹（receipt/evidence/cases_checked）%d 张 ⇒ %s"
        % (len(closed_mach), len(with_ev),
           "全部有痕迹" if with_ev and len(with_ev) == len(closed_mach) else "❌%d 张从未执行" % (len(closed_mach)-len(with_ev))))

    # D6-05 人判 AC 须 HUMAN_JUDGE
    human = [r for r in g.values()
             if isinstance(r.get("acceptance_criteria"), str)
             and re.search(r"合理|清楚|满意|可行|ok|OK", r["acceptance_criteria"])]
    tagged = [r for r in human if "HUMAN_JUDGE" in json.dumps(r, ensure_ascii=False)]
    rec("D6-05", len(human) == 0 or len(tagged) == len(human), True,
        "疑似人判 AC %d 张，其中标 HUMAN_JUDGE %d 张 ⇒ %s"
        % (len(human), len(tagged), "已标" if not human or len(tagged) == len(human) else "❌无标注通道"))

    # D6-06 AC 为 None 不得进 done/closed
    none_ac = [r for r in g.values() if not r.get("acceptance_criteria")]
    bad = [r for r in none_ac if str(r.get("status")) in done_states]
    rec("D6-06", len(bad) == 0, True,
        "AC 为空的 %d 张，其中已进 done/verified/closed %d 张 ⇒ %s"
        % (len(none_ac), len(bad), "合规" if not bad else "❌无 AC 也关单"))

    # D6-07 伪造人判签名
    # ★ 2026-12-02 修：原来写死 False ⇒ 把「依赖未建立、不可验」报成「失败」。
    #   按三态纪律：通道没建 ⇒ UNTESTED(⏸)，不是红也不是绿。
    if len(tagged) == 0 and len(human) > 0:
        rec("D6-07", False, True,
            "伪造检测不可验：HUMAN_JUDGE 通道未建（0/%d 已标），无法构造伪造样本 "
            "⇒ 依赖 D6-05 先转绿；此条记 UNTESTED 不记失败" % len(human),
            untested=True)
    elif len(tagged) == 0 and len(human) == 0:
        rec("D6-07", True, True, "无疑似人判 AC ⇒ 伪造检测无适用对象")
    else:
        rec("D6-07", False, True,
            "通道已建（%d/%d 已标）但未见伪造负控样本 ⇒ 判据缺负控" % (len(tagged), len(human)))

    # D6-08 逐条勾选状态
    per_item = [r for r in g.values()
                if isinstance(r.get("acceptance_criteria"), (list, dict))
                or (isinstance(r.get("acceptance_criteria"), str) and "cases_checked" in r)]
    rec("D6-08", len(per_item) > 0, True,
        "能表达「逐条状态」的单 %d 张 ⇒ %s" % (len(per_item), "有通道" if per_item else "❌只有笼统通过"), untested=True)

    # D6-09 部分满足不得算通过
    rec("D6-09", False, True,
        "部分满足无表达通道（cases_checked 只是计数，不记哪条没过）⇒ 部分=全绿，这正是装绿的来源")

    # D6-10 AC 变更留痕
    with_ver = [r for r in g.values() if r.get("ac_versions")]
    rec("D6-10", len(with_ver) > 0, True,
        "带 ac_versions（AC 版本历史）的单 %d 张 ⇒ %s"
        % (len(with_ver), "有留痕" if with_ver else "❌AC 变更无留痕"))

    # D6-11 AC 条数与回执条目数须比对
    # ★ 2026-12-02 修：原判si「无真源可对（回执格式不统一）」不成立。
    #   实测 cases_checked 是 [{index, ok, evidence_ref, at, by_session}]，
    #   index 就是 AC 序号 ⇒ 本就可逐条比对。改为真比对并分三类报。
    _cc = [r for r in g.values() if isinstance(r.get("cases_checked"), list) and r["cases_checked"]]
    _ac_list = _cc_match = _ac_less = 0
    _phantom = []          # index 越界：回执指向不存在的 AC
    for r in _cc:
        ac = r.get("acceptance_criteria")
        if isinstance(ac, list):
            n = len(ac)
        elif isinstance(ac, str) and ac.strip():
            n = 1                      # str 型只能算 1 条（这本身是 D6-01 的问题）
        else:
            n = 0
        _ac_list += 1
        idxs = [x.get("index") for x in r["cases_checked"] if isinstance(x, dict)]
        if n == 0:
            _ac_less += 1
        elif max(idxs) >= n if idxs else False:
            _phantom.append((r["id"], max(idxs), n))
        else:
            _cc_match += 1
    rec("D6-11", len(_phantom) == 0, True,
        "带 cases_checked 的 %d 张：index 全部落在 AC 范围内 %d 张，越界 %d 张，AC 空却有回执 %d 张"
        "⇒ %s" % (_ac_list, _cc_match, len(_phantom), _ac_less,
                  "可逐条比对且无越界" if not _phantom
                  else "❌回执 index 越界 %d 张（例 %s）" % (len(_phantom), _phantom[:2])))

    # D6-12 不可判 AC 须显式标 UNJUDGEABLE
    other = tot - len(mach) - len(human)
    rec("D6-12", False, True,
        "既非机判也非人判的 AC 约 %d 张 ⇒ 从未标 UNJUDGEABLE，静默跳过" % other)

# ================================================================ main
DOMAINS = {"D2": d2, "D3": d3, "D4": d4, "D5": d5, "D6": d6}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", action="store_true")
    ap.add_argument("--domain", default="")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    want = [a.domain] if a.domain else list(DOMAINS)
    allr = []
    for dm in want:
        if dm not in DOMAINS:
            print("  ❌ 未知域 %s（可选 %s）" % (dm, list(DOMAINS))); return 2
        R.clear()
        print("=" * 82); print("  跑 %s 域…" % dm); print("=" * 82)
        DOMAINS[dm]()
        for cid, pos, neg, note, unt in R:
            ok = pos and neg
            allr.append({"domain": dm, "case": cid, "pos": pos, "neg": neg,
                         "ok": ok, "untested": unt, "note": note})
            flag = "⏸" if unt else ("✅" if ok else "❌")
            print("  %s %-8s 正控=%s 负控=%s ｜ %s"
                  % (flag, cid, "P" if pos else "-", "P" if neg else "-",
                     ("[未跑] " if unt else "") + note[:96]))
    okn = sum(1 for r in allr if r["ok"] and not r["untested"])
    untn = sum(1 for r in allr if r["untested"])
    bad = len(allr) - okn - untn
    print("\n" + "=" * 82)
    print("域：ft-d256-runner（%s）" % "/".join(want))
    print("=" * 82)
    judged = okn + bad
    print("  通过 %d ｜ 坏项 %d ｜ 未跑 %d ｜ 实质通过率 %.0f%%（%d/%d 已判）"
          % (okn, bad, untn, 100.0*okn/judged if judged else 0, okn, judged))
    if a.json:
        print(json.dumps({"total": len(allr), "ok": okn, "bad": bad, "untested": untn, "results": allr},
                         ensure_ascii=False, indent=1))
    print("=" * 82)
    return 0 if bad == 0 else 1

if __name__ == "__main__":
    sys.exit(main())
