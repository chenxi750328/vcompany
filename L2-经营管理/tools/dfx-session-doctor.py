#!/usr/bin/env python3
"""dfx-session-doctor.py —— 会话级 DFX：诊断 + 恢复建议（零 token）。

2026-11-12 事故产物：多个会话"界面在动但 LLM 一直失败"，监控只报"活没活"没报"能不能干活"。

诊断项：
  D1 最后成功 LLM 距今（区分「空闲」和「卡死」：末尾 turn 是 completed 即为空闲）
  D2 近 1h context overflow 次数
  D3 末尾 turn 的失败原因（503/504/overflow/其他）
  D4 会话上下文规模与最大单条消息

恢复建议：
  R1 空闲         → 无需动作（等派活）
  R2 503/504 网络 → 建议重试（网络类，重试可解）
  R3 overflow     → 建议压缩后再试；若压缩自身 502 则需人工介入
  R4 压缩失败     → 建议换压缩模型或分块
用法：python3 tools/dfx-session-doctor.py [--json]
"""
import glob, os, subprocess, re, datetime, json, sys

TZ = datetime.timezone(datetime.timedelta(hours=8))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))



# 2026-11-21 陈小九（VP 判定，TSK-DEL-0406 同批）：台账只认唯一真源。
# 原来用 glob "/home/cx/dptest/*/task-registry.jsonl" 三处，会连带读到
# reports/task-registry.jsonl（16 行、字段名是 task_id、8 条真源里根本没有的单）。
# 双读的后果不是"多读一点"，是**统计口径被污染**：doctor 报的任务数里混着未归并草稿。
# 处置：只读 data/task-registry.jsonl；其它同名文件降级为"旁证告警"，报出来但不计数。
REGISTRY_FILES = ["/home/cx/dptest/data/task-registry.jsonl"]


def _stray_registry_files():
    """列出真源之外的同名台账文件（只告警、不读入统计）。"""
    import glob as _g
    out = []
    for f in _g.glob("/home/cx/dptest/*/task-registry.jsonl"):
        if f not in REGISTRY_FILES:
            try:
                n = sum(1 for ln in open(f, encoding="utf-8", errors="ignore") if ln.strip())
            except Exception:
                n = -1
            out.append((f, n))
    return out

def inbox_last_age_min(sid):
    """收件箱最后一封距今多少分钟。收件箱 = storages/session-mail/<sid>.jsonl"""
    import glob as _g
    cands = _g.glob(os.path.expanduser(f'~/.dsh-02/storages/session-mail/*{sid}*.jsonl'))
    if not cands:
        return None
    try:
        mt = os.path.getmtime(cands[0])
        return (NOW_MS - mt * 1000) / 60000
    except Exception:
        return None




def roster_deadrefs():
    """派单表(roster)指向的 session 是否存在/是否已归档。

    2026-11-22 17:08 实测：chenzhengqi→48137f95（已归档）、chenzhengqiu→538ed7fd（已归档）
    ⇒ 派单成功、执行被拒，且回执照样「已投递」。只报不改：roster 是派单真源，改它属 VP/总裁裁定。
    """
    import glob as _g
    out = []
    try:
        import json as _j
        d = _j.load(open('config/dispatch/roster.json', encoding='utf-8'))
    except Exception:
        return out
    sroot = os.path.expanduser('~/.dsh-02/sessions')
    live = {os.path.basename(p) for p in _g.glob(f'{sroot}/*/session-*')}
    arch = _archived_ids()   # workspace.json global.archivedSessionIds，元素是前 8 位前缀
    for ag in (d.get('ags') or []):
        sid = ag.get('session_id')
        if not sid:
            continue
        short = str(sid)[8:16]
        if sid not in live:
            cands = [x for x in live if x[8:16] == short]
            out.append({'ag': ag.get('id'), 'seat': ag.get('name') or ag.get('ag'),
                        'sid': sid, 'state': 'no-such-session', 'alt': cands[0] if cands else None})
        elif short in arch:
            out.append({'ag': ag.get('id'), 'seat': ag.get('name') or ag.get('ag'),
                        'sid': sid, 'state': 'archived', 'alt': None})
    return out


def dead_mailboxes():
    """死信箱：session-mail/<sid>.jsonl 里的 sid 对不上任何会话目录。

    2026-11-22 16:02 实测发现：session_send 先写邮箱文件再报「已投递」，
    目标会话不存在/ id 敲错/ 短 id 都照样创建文件并成功回执 ⇒ 投递失败没有声音。
    本函数只报，不修（修 = 重投，会造成重复派单，必须人确认）。
    """
    import glob as _g
    sroot = os.path.expanduser('~/.dsh-02/sessions')
    mailroot = os.path.expanduser('~/.dsh-02/storages/session-mail')
    sessions = [os.path.basename(p) for p in _g.glob(f'{sroot}/*/session-*')]
    out = []
    for m in _g.glob(f'{mailroot}/session-*.jsonl'):
        base = os.path.basename(m)[:-6]
        if base in sessions:
            continue
        short = base.split('session-')[-1][:8]
        cands = [x for x in sessions if x[8:16] == short]
        try:
            n = sum(1 for ln in open(m, encoding='utf-8', errors='ignore') if ln.strip())
        except Exception:
            n = -1
        out.append({'mailbox': base, 'msgs': n,
                    'real': cands[0] if cands else None,
                    'kind': 'id-mistyped' if cands else 'no-such-session'})
    return out


OWNER_ANOMALIES = {"unmapped": [], "empty": 0, "multi": 0}
PREFIX_MERGES = []      # 前缀归并审计：(原始值, 命中的 key, 归并到)
FALLBACK_MERGES = []    # 括号姓名回退审计：(原始值, 括号内姓名, 归并到)
UNMAPPED_KIND = {}      # 原始值 → ('拼错'|'待登记'|'外部', 最近候选)


SEAT_OWNERS = {}          # seat 名 → [ag_id, ...]（>1 即歧义）
AMBIGUOUS_SEATS = {}      # seat 名 → [ag_id, ...]


def _owner_aliases():
    """ag_id / clone_id / 中文名 → 规范 ag_id。真源：config/dispatch/roster.json + config/agnet/clones.json"""
    import json as _j, os as _o
    root = _o.path.dirname(_o.path.dirname(_o.path.abspath(__file__)))
    alias = {'president': 'president', '总裁': 'president'}
    try:
        ros = _j.load(open(_o.path.join(root, 'config/dispatch/roster.json'), encoding='utf-8'))
        for a in ros.get('ags', []):
            aid = str(a.get('id') or '').strip()
            if not aid:
                continue
            alias[aid.lower()] = aid
            if a.get('name'):
                alias[str(a['name']).strip()] = aid
            if a.get('seat'):
                # 2026-11-21 实测缺陷：roster 里 seat="dev" 同时属于 chenzhengfei 与 chenfangjin，
                # setdefault 会把「角色名 dev」静默算到**先遇到的那一个**（陈方锦）头上
                # ⇒ 巡检报「陈方锦名下有 1 个未完成任务」，而那张单 owner_seat 写的是 "dev"，
                # 跟陈方锦毫无关系。角色名不是人，歧义必须显式化，不能挑一个当答案。
                seat_key = str(a['seat']).strip().lower()
                SEAT_OWNERS.setdefault(seat_key, []).append(aid)
    except Exception:
        pass
    for seat_key, ids in list(SEAT_OWNERS.items()):
        uniq = sorted(set(ids))
        if len(uniq) == 1:
            alias.setdefault(seat_key, uniq[0])
        else:
            AMBIGUOUS_SEATS[seat_key] = uniq      # 不映射，交由上层显式记录
            alias.pop(seat_key, None)
    try:
        cl = _j.load(open(_o.path.join(root, 'config/agnet/clones.json'), encoding='utf-8'))
        for c in cl.get('clones', []):
            cid = str(c.get('clone_id') or '').strip()
            seat = str(c.get('seat') or '').strip()
            if cid:
                alias.setdefault(cid.lower(), seat or cid)
    except Exception:
        pass
    return alias


def canonical_owner(raw, alias=None):
    """'陈小九(VP)+陈正飞(DEV)' / 'chenxiaojiu （VP）' / 'chenfanzhu' → (规范 ag_id 或 None, 是否多人)"""
    import re as _re
    alias = alias or _owner_aliases()
    s = str(raw or '').strip()
    if not s:
        return None, False
    parts = [x for x in _re.split(r'[+＋、,，/;；]| and ', s) if x.strip()]
    out = []
    for it in parts:
        inner = _re.findall(r'[（(【\[]([^）)】\]]+)[）)】\]]', it)
        t = _re.sub(r'[（(【\[].*?[）)】\]]', '', it)
        t = t.replace('派单', '').replace(' ', '').replace('\u3000', '').strip().lower()
        if not t:
            continue
        # 角色(姓名) 写法：'开发(陈正飞)' → 先剥括号得到"开发"（角色词，非席位），
        # 再回退到括号里的姓名找回真席位
        if t not in alias:
            for cand_inner in inner:
                ci = cand_inner.replace(' ', '').strip().lower()
                if ci in alias:
                    t = ci
                    FALLBACK_MERGES.append((str(raw), cand_inner, alias[ci]))
                    break
        if t in alias:
            out.append(alias[t])
            continue
        # 前缀/去后缀匹配：chenxiaojiu-CTO、chenxiaojiu(vp)d派单… → chenxiaojiu
        cand = None
        for a in alias:
            if len(a) >= 6 and t.startswith(a) and (cand is None or len(a) > len(cand)):
                cand = a
        if cand:
            PREFIX_MERGES.append((str(raw), cand, alias[cand]))
        out.append(alias[cand] if cand else None)
    mapped = [x for x in out if x]
    return (mapped[0] if mapped else None), len(parts) > 1


def _pending_entries():
    """config/dispatch/owner-pending-id.txt：待登记 ag_id 的真人席位（放行但告警）"""
    import os as _o, datetime as _dt
    root = _o.path.dirname(_o.path.dirname(_o.path.abspath(__file__)))
    pth = _o.path.join(root, 'config/dispatch/owner-pending-id.txt')
    out = {}
    if not _o.path.exists(pth):
        return out
    today = _dt.date.today().isoformat()
    for line in open(pth, encoding='utf-8', errors='ignore'):
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        parts = line.split()
        if not parts:
            continue
        key = parts[0]
        exp = None
        for i, w in enumerate(parts):
            if w == 'expires' and i + 1 < len(parts):
                exp = parts[i + 1]
        if exp and exp < today:
            continue
        out[key.lower()] = {'raw': key, 'expires': exp, 'line': line}
    return out


def _retired():
    """clones.json 里 status 非 active 的 clone_id / 席位"""
    import json as _j, os as _o
    root = _o.path.dirname(_o.path.dirname(_o.path.abspath(__file__)))
    out = set()
    try:
        for c in _j.load(open(_o.path.join(root, 'config/agnet/clones.json'), encoding='utf-8')).get('clones', []):
            # 只有明确的退役/停用标记才算退役；registered/standby/active_default 都是现役
            if str(c.get('status') or 'active').lower() in ('retired', 'deprecated', 'disabled', 'archived'):
                for k in (c.get('clone_id'), c.get('seat')):
                    if k:
                        out.add(str(k).lower())
    except Exception:
        pass
    return out


def owner_bucket(raw):
    """三桶：ok / pending(待登记) / unmapped(拒)。返回结构化结果，供建单与报告共用。"""
    ag, multi = canonical_owner(raw)
    if ag:
        # A5：能过 canonical 但已退役 ⇒ 也拒（改归属不能指向退役席位）
        if ag.lower() in _retired():
            return {'bucket': 'retired', 'ag': ag, 'multi': multi, 'raw': str(raw),
                    'message': '该席位 %s 已退役（config/agnet/clones.json status=retired），请重派给现役' % ag}
        return {'bucket': 'ok', 'ag': ag, 'multi': multi, 'raw': str(raw)}
    pend = _pending_entries()
    low = str(raw or '').strip().lower()
    inner = __import__('re').findall(r'[（(【\[]([^）)】\]]+)[）)】\]]', str(raw or ''))
    for k, v in pend.items():
        if low == k or low.startswith(k) or any(x.strip().lower() == k for x in inner):
            return {'bucket': 'pending', 'ag': None, 'raw': str(raw), 'expires': v['expires']}
    kind, cands = classify_unmapped(raw)
    retired_hit = None
    for k, a, r in cands:
        if a.lower() in _retired():
            retired_hit = a
            break
    return {'bucket': 'unmapped', 'ag': None, 'raw': str(raw), 'kind': kind,
            'candidates': cands, 'retired_candidate': retired_hit}


def classify_unmapped(raw):
    """未映射 ≠ 脏数据。返回 (类别, [(候选, 相似度), ...])。

    只自动判"外部"一类（含 writer/agent/bot/kimi 等非席位关键字）。
    其余一律「需人工定性」并给出 Top2 候选 —— 不做拼错/待登记的自动裁决：
      实测 'chenfangxiao'（陈方笑，真席位待登记）与 'chenfangxian' 编辑距离只有 2，
      自动判"拼错"会把一个真人判成另一个人的错字。宁可让人判，不要机器猜。
    """
    import difflib as _df
    alias = _owner_aliases()
    t = str(raw or '').strip()
    low = t.lower()
    if any(k in low for k in ('writer', 'agent_', 'external', 'kimi', 'gpt', 'bot')):
        return '外部', []
    scored = sorted(((_df.SequenceMatcher(None, low, k.lower()).ratio(), k, v) for k, v in alias.items()),
                    reverse=True)[:2]
    return '需人工定性', [(k, v, round(r, 2)) for r, k, v in scored]


def state_machine_invariant():
    """inertia 不变量：台账里出现 STATE_MACHINE 之外的状态词 ⇒ 报警。

    返回 (机内状态 dict, 机外状态 list[(状态, 条数, 最早出现时间)])
    真源：tools/task-update.py 的 STATE_MACHINE（只覆盖 9/19，这本身就是要报的事实）
    """
    import json as _j, glob as _g, os as _o
    root = _o.path.dirname(_o.path.dirname(_o.path.abspath(__file__)))
    legal = set()
    try:
        import importlib.util as _iu
        _sp = _iu.spec_from_file_location("_tu", _o.path.join(root, "tools/task-update.py"))
        _tu = _iu.module_from_spec(_sp); _sp.loader.exec_module(_tu)
        for st in getattr(_tu, "STATE_MACHINE", {}).values():
            legal |= {str(x).lower() for x in st}
    except Exception:
        pass
    first, count = {}, {}
    for f in REGISTRY_FILES:
        for line in open(f, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line:
                continue
            try:
                d = _j.loads(line)
            except Exception:
                continue
            st = str(d.get("status") or "").strip().lower()
            if not st:
                continue
            count[st] = count.get(st, 0) + 1
            ts = str(d.get("updated_ts") or d.get("ts") or "")
            if ts and (st not in first or ts < first[st]):
                first[st] = ts
    # 行级统计会包含历史行（如 263 行 stale 已被撤销、不再是任何任务的最新行）
    # ⇒ 同时给"最新行"口径，两个数必须一起看
    latest_st, latest_cnt = {}, {}
    for f in REGISTRY_FILES:
        for line in open(f, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line:
                continue
            try:
                d = _j.loads(line)
            except Exception:
                continue
            tid = str(d.get("id") or d.get("task_id") or "")
            if tid:
                latest_st[tid] = str(d.get("status") or "").strip().lower()
    for st in latest_st.values():
        if st:
            latest_cnt[st] = latest_cnt.get(st, 0) + 1
    inside = {k: v for k, v in count.items() if k in legal}
    outside = sorted([(k, v, first.get(k, "?"), latest_cnt.get(k, 0)) for k, v in count.items()
                      if k not in legal], key=lambda x: -x[1])
    return inside, outside


def clone_level_counts():
    """分身级统计（与 seat 级并排，回答"我的活谁在跑"）。

    owner 写成 clone_id（如 'DP'）时归该 clone；写成 seat/中文名时归该 seat 的默认 clone。
    反查不到 seat 的 clone ⇒ 单独成行「孤儿 clone」，不静默归并。
    """
    import json as _j, glob as _g, os as _o
    root = _o.path.dirname(_o.path.dirname(_o.path.abspath(__file__)))
    cl = {}
    try:
        for c in _j.load(open(_o.path.join(root, 'config/agnet/clones.json'), encoding='utf-8')).get('clones', []):
            cid = str(c.get('clone_id') or '').strip()
            if not cid:
                continue
            cl[cid.lower()] = {'seat': str(c.get('seat') or '').strip().lower(),
                               'status': str(c.get('status') or 'active').lower()}
    except Exception:
        pass
    # seat → 默认 clone（优先 clone_id == seat，其次 active_default）
    seat_default = {}
    for cid, v in cl.items():
        if v['seat'] == cid:
            seat_default[v['seat']] = cid
    for cid, v in cl.items():
        if v['status'] == 'active_default':
            seat_default.setdefault(v['seat'], cid)
    latest = {}
    for f in REGISTRY_FILES:
        for line in open(f, encoding='utf-8', errors='ignore'):
            line = line.strip()
            if not line:
                continue
            try:
                d = _j.loads(line)
            except Exception:
                continue
            tid = str(d.get('id') or d.get('task_id') or '')
            if tid:
                latest[tid] = d
    out, orphans = {}, []
    alias = _owner_aliases()
    for tid, d in latest.items():
        if str(d.get('status') or '').lower() not in ('open', 'pending', 'in_progress', 'doing'):
            continue
        raw = str(d.get('owner_seat') or '').strip()
        if not raw:
            continue
        key = raw.lower()
        if key in cl:                       # 直接写的是 clone_id
            cid = key
            if not cl[cid]['seat']:
                orphans.append((tid, raw))
                continue
        else:
            ag, _ = canonical_owner(raw, alias)
            if not ag:
                continue                    # 未映射已在 owner 侧报，不重复
            cid = seat_default.get(ag.lower(), ag.lower())
        out[cid] = out.get(cid, 0) + 1
    return out, orphans


# VP 2026-11-24 05:36（陈克劳 16 单那次）：R6「该收未收」必须加前置条件——
# **该席存在 status ∈ {open,in_progress} 且 blocked_by 为空的单，才判「该收未收」**；
# 否则判「空闲无活」。原实现把 ruled/executed/accepted/partial_done/rejected 这些
# 状态机里不存在的绝对值也算成"未完成"，于是"他有 16 单"其实全是异形状态堆出来的，
# 4 小时没 turn 的正确解释是"本来就没活"，不是"消息被丢"。
ACTIONABLE_TASKS = {}      # ag -> 真正可执行（open/in_progress 且未被 blocked_by 阻塞）的单数
ODD_STATUS = {}            # status 原文 -> 行数（不静默：异形状态要能看见）


def open_tasks_by_seat():
    """各席位未完成的台账任务数（按 task_id 去重取最新行 + owner canonical 化）。

    口径（2026-11-20 VP 对齐，两版修正）：
      1) 数据源 /home/cx/dptest/*/task-registry.jsonl，append-only ⇒ 必须先归约到每个 id 的最新行
      2) 去重后再判 status ∈ {open, pending, in_progress, doing}
      3) owner_seat 是自由文本（实测 26 种写法、含全角括号/多人串写/拼写错误/空值）
         ⇒ 经 roster.json + clones.json 映射成规范 ag_id 再分组
      4) 认不出的进 OWNER_ANOMALIES['unmapped']，空 owner 计入 ['empty']，都不静默丢弃
    """
    import json as _j
    import glob as _g
    alias = _owner_aliases()
    latest = {}
    for p in REGISTRY_FILES:
        try:
            with open(p, encoding="utf-8", errors="replace") as f:
                for line in f:
                    try:
                        d = _j.loads(line)
                    except Exception:
                        continue
                    tid = str(d.get("id") or d.get("task_id") or "")
                    if tid:
                        latest[tid] = d
        except Exception:
            continue
    out = {}
    OWNER_ANOMALIES["unmapped"] = []
    OWNER_ANOMALIES["empty"] = 0
    OWNER_ANOMALIES["multi"] = 0
    for tid, d in latest.items():
        _st = str(d.get("status") or "").lower()
        if _st not in ("open", "pending", "in_progress", "doing"):
            continue
        if _st != "open" and _st not in ("in_progress", "pending", "doing"):
            ODD_STATUS[_st] = ODD_STATUS.get(_st, 0) + 1
        _blocked = d.get("blocked_by") or []
        if isinstance(_blocked, str):
            _blocked = [x for x in _blocked.replace(" ", "").split(",") if x]
        # 可执行 = 正常状态 + 没被 blocked_by 挡住（pending/doing 是历史异形写法，仍算"未完成"但不算可执行）
        _actionable = (_st in ("open", "in_progress")) and not _blocked
        raw = d.get("owner_seat")
        if raw is None or str(raw).strip() == "":
            OWNER_ANOMALIES["empty"] += 1
            continue
        ag, multi = canonical_owner(raw, alias)
        if multi:
            OWNER_ANOMALIES["multi"] += 1
        if not ag and str(raw).strip().lower() in AMBIGUOUS_SEATS:
            # 角色名（如 "dev"）：既不丢、也不算到某个具体人头上
            key = "role:" + str(raw).strip().lower()
            out[key] = out.get(key, 0) + 1
            OWNER_ANOMALIES.setdefault("ambiguous_seat", []).append(
                (tid, str(raw), AMBIGUOUS_SEATS[str(raw).strip().lower()]))
            continue
        if not ag:
            OWNER_ANOMALIES["unmapped"].append((tid, str(raw)))
            if str(raw) not in UNMAPPED_KIND:
                UNMAPPED_KIND[str(raw)] = classify_unmapped(raw)
            continue
        out[ag] = out.get(ag, 0) + 1
        if _actionable:
            ACTIONABLE_TASKS[ag] = ACTIONABLE_TASKS.get(ag, 0) + 1
    return out


def wakes_dropped(minutes=10):
    """近 N 分钟内小脑是否把 wake 丢进 PP（没发 Main）。

    判据真源：reports/cerebellum.log 的 normal-mode 行
    「N wake_msgs 路由到 PP（…仅记录）」。这行出现 = wake 产生了但
    没送达 Main（PP 空壳只记不转），是「该收未收」的直接证据。
    「notify (wake) VP OK」或「quiet」则不含 wake_msgs，不会命中。
    """
    import re as _re
    p = os.path.join(ROOT, "reports", "cerebellum.log")
    if not os.path.exists(p):
        return False
    cutoff = NOW_MS - minutes * 60000
    try:
        # 只读末尾 64KB（≈600 行），避开整文件 readlines 与历史 null 字节块；
        # 小脑是 append 写入，读尾部字节即可覆盖近 10min 窗口。
        with open(p, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 65536))
            tail_bytes = f.read()
    except Exception:
        return False
    text = tail_bytes.decode("utf-8", "replace").replace("\x00", "")
    for line in text.splitlines():
        m = _re.search(r'(\d+)\s+wake_msgs', line)
        if not m or int(m.group(1)) <= 0:
            continue
        tm = _re.search(r'^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})', line)
        if not tm:
            continue
        try:
            dt = datetime.datetime.strptime(tm.group(1), "%Y-%m-%dT%H:%M:%S").replace(tzinfo=TZ)
            if dt.timestamp() * 1000 >= cutoff:
                return True
        except Exception:
            continue
    return False


def wake_targets():
    """小脑唤醒目标（收件箱长期陈旧但小脑仍在产 wake 时，只有这些目标算「该收未收」）。

    真源：cerebellum.py 的 VP_SESSION 常量 + reviews-site/data/cerebellum-subscribers.json。
    其余席位收件箱旧 = 没人给它发消息 = 真空闲，不算饥饿。
    """
    out = set()
    # VP_SESSION 硬编码在 cerebellum.py；正则抠出来避免两处漂移
    try:
        src = open(os.path.join(ROOT, "tools", "cerebellum.py"), encoding="utf-8").read()
        m = re.search(r'VP_SESSION\s*=\s*"session-([0-9a-f]{8})', src)
        if m:
            out.add(m.group(1))
    except Exception:
        out.add("f38ab9e2")
    try:
        subs = json.load(open(os.path.join(ROOT, "reviews-site", "data", "cerebellum-subscribers.json"), encoding="utf-8"))
        for s in subs:
            sid = (s.get("sessionId") or "").replace("session-", "")[:8]
            if sid:
                out.add(sid)
    except Exception:
        pass
    return out


WAKE_TARGETS = wake_targets()
OPEN_TASKS = open_tasks_by_seat()
CLONE_COUNTS, ORPHAN_CLONES = clone_level_counts()

# 停摆阈值（2026-11-13 事故）：陈小九-Main 06:23 干净完成后停摆 9 小时没人报。
# 原来只要「末尾 turn 正常完成」就判 IDLE/正常 —— 但「干净完成」只说明上一轮没报错，
# 不代表还有活干。一个该被定时叫醒的会话，长时间零 turn 就是故障。
STALL_MIN_WAKE_TARGET = int(os.environ.get("DOCTOR_STALL_MIN_WAKE_TARGET", "120"))  # 唤醒目标 2h
STALL_MIN_OTHER = int(os.environ.get("DOCTOR_STALL_MIN_OTHER", "240"))              # 其他席位 4h
# 轮内悬空阈值：turn/start 之后超过这么久还没有 turn/end ⇒ 卡死。
# 取 20 分钟：正常一轮（含几次工具调用）远小于此；留足长时间构建/大文件写入的余地。
DANGLING_MIN = int(os.environ.get("DOCTOR_DANGLING_MIN", "20"))


def load_seat_whitelist():
    """编制白名单：直接用分发表 config/dispatch/roster.json 的 session_id。

    不自己发明映射（2026-11-12 总裁纠正：已有分发表就别另搞一套）。
    返回 {short8: {ag, display, seat}}
    """
    try:
        d = json.load(open(os.path.join(ROOT, "config", "dispatch", "roster.json"), encoding="utf-8"))
    except Exception:
        return {}
    out = {}
    for a in (d.get("ags") or []):
        sid = (a.get("session_id") or "").strip()
        if not sid:
            continue
        short = sid.replace("session-", "")[:8]
        out[short] = {"ag": a.get("id"), "display": a.get("name"), "seat": a.get("seat")}

    # 2026-11-20 总裁纠正（AP 连挂 3 次无人报）：只取分发表 ⇒ 分身会话（如 陈小九-AP
    # session-9aac75fc，不在 roster）完全在巡检盲区（实测巡检日志里出现 0 次）。
    # 补：clones.json 的 sid_current 一并纳入；不覆盖分发表已有条目。
    try:
        cj = json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
        for c in (cj.get("clones") or []):
            sid = (c.get("sid_current") or "").strip()
            if not sid.startswith("session-"):
                continue
            short = sid.replace("session-", "")[:8]
            if short in out:
                continue
            out[short] = {"ag": c.get("instance_of") or c.get("clone_id"),
                          "display": c.get("dsh_title") or c.get("clone_id") or short,
                          "seat": c.get("seat") or "clone", "clone": c.get("clone_id")}
    except Exception:
        pass
    return out


SEATS = load_seat_whitelist()
NOW = datetime.datetime.now(TZ); NOW_MS = NOW.timestamp() * 1000


def _archived_ids():
    """会话归档名单（workspace.json global.archivedSessionIds）——2026-11-20 AP 定：单独一个判据。"""
    global _ARCH
    try:
        return _ARCH
    except NameError:
        pass
    ids = set()
    try:
        d = json.load(open(os.path.expanduser('~/.dsh-02/storages/workspace.json'), encoding='utf-8'))
        g = d.get('global') or {}
        for x in (g.get('archivedSessionIds') or []):
            ids.add(str(x).replace('session-', '').split('-')[0])
    except Exception:
        pass
    _ARCH = ids
    return ids


def scan(p):
    sid = p.split('/')[-2].replace('session-', '')[:8]
    # TSK 巡检 2026-11-24：8 位短 id 只够内部匹配，**发出去进死信箱**（VP 已实证台账 12 行写短 id）。
    # 完整 sid = 目录名，保留在 sid_full 里给「要发给谁」用，短 id 继续做 SEATS 键（不动既有逻辑）。
    sid_full = p.split('/')[-2]
    try:
        raw = subprocess.run(['zstd', '-dc', p], capture_output=True, timeout=150).stdout.decode('utf-8', 'replace')
    except Exception as e:
        return {'sid': sid, 'sid_full': sid_full, 'error': str(e)}
    seat = SEATS.get(sid)
    if seat is None:
        return {'sid': sid, 'sid_full': sid_full, 'outside': True}
    lo1h = NOW_MS - 3600000
    last_ok = 0; last_ev = 0; of1h = 0; rl1h = 0; last429 = 0
    last_turn_end = None; last_end_kind = None; last_end_err = ''
    last_turn_start = 0; retry_in_turn = 0
    biggest = 0; biggest_type = ''
    # 2026-11-20：新增两类"卡死但不是后端故障"的病理检测——
    # ①同一命令在本 turn 内反复执行（实测陈正飞 fe5eeb94 连跑 14 次 inbox-merge，turn 不结束）
    # ②尾部 compaction 反复 start 不 end（实测陈正落 d5b66305 73 分钟无成功 LLM，卡在压缩）
    cmd_in_turn = {}
    comp_open = 0; comp_max_open = 0; comp_tail_open = 0
    comp_tail = []; tail_ev = []; tail_cmds = []
    injected_in_turn = 0; inj_ts = []; cache_reads = []
    inj_total = 0; cmd_total = {}
    user_msgs = 0; asst_msgs = 0; turns = 0   # 2026-11-20 AP 批准：🧟 ZOMBIE / 🗄 ARCHIVED 判据
    for line in raw.splitlines():
        m = re.search(r'"time":(\d{13})', line)
        t = int(m.group(1)) if m else 0
        if t: last_ev = max(last_ev, t)
        if '"assistant/message"' in line:
            if t: last_ok = max(last_ok, t)
            m4 = re.search(r'"cacheReadTokens":(\d+)', line)
            if m4: cache_reads.append(int(m4.group(1)))
            if len(line) > biggest:
                biggest = len(line); biggest_type = 'assistant/message'
        if '"user/message"' in line:
            user_msgs += 1
        if '"turn/start"' in line:
            turns += 1
        if '"assistant/message"' in line:
            asst_msgs += 1
        if '"turn/start"' in line and t:
            last_turn_start = t
            retry_in_turn = 0
            cmd_in_turn = {}
        elif '"llm/retry"' in line and t and t >= last_turn_start:
            retry_in_turn += 1
        if '"command/run"' in line and t:
            m2 = re.search(r'"name":"([^"]{1,40})"', line)
            via_user = '"kind":"user"' in line   # cron/客户端注入（如 /inbox-merge run）
            if m2:
                if via_user:
                    injected_in_turn += 1
                    inj_ts.append(t)
                    inj_total += 1
                else:
                    cmd_total[m2.group(1)] = cmd_total.get(m2.group(1), 0) + 1
                    cmd_in_turn[m2.group(1)] = cmd_in_turn.get(m2.group(1), 0) + 1
        comp_tail.append('start' if '"compaction/start"' in line else ('end' if '"compaction/end"' in line else None))
        if '"compaction/start"' in line:
            comp_open += 1; comp_max_open = max(comp_max_open, comp_open)
        elif '"compaction/end"' in line:
            comp_open = max(0, comp_open - 1)
        tail_ev.append('cmd' if '"command/run"' in line else None)
        if '"command/run"' in line:
            m3 = re.search(r'"name":"([^"]{1,40})"', line)
            if m3:
                tail_cmds.append(m3.group(1))
        if '"turn/end"' in line and t:
            try: e = json.loads(line); d = e.get('data') or {}; r = d.get('reason') or {}
            except Exception: continue
            last_turn_end = t
            last_end_kind = r.get('kind')
            err = r.get('error') or {}
            last_end_err = str(err.get('message') or err)[:120] if err else ''
            # 只认真正的溢出错误（turn/end reason=error + code/message），
            # 不认推理正文里随口提到「context overflow」（2026-11-12 误报修复）
            if t >= lo1h and r.get('kind') == 'error':
                msg = str(err.get('message') or '').lower()
                if str(err.get('code') or '') == 'CONTEXT_WINDOW_EXCEEDED' or 'overflow' in msg or 'pi-ai detected' in msg:
                    of1h += 1
        # 2026-11-24 17:07：429 会在 llm/retry 事件里连打几十次，但最后一轮常被人 Stop
        # （turn/end=interrupted）⇒ 只看 last_end_err 会漏判成 R4。这里逐行扫、按窗口计数，判词归 R7。
        if '429' in line or 'free-models-per-day' in line or 'Rate limit exceeded' in line:
            if t >= lo1h:
                rl1h += 1
            if t > (last429 or 0):
                last429 = t

    d_ok = (NOW_MS - last_ok) / 60000 if last_ok else 9999
    d_ev = (NOW_MS - last_ev) / 60000
    # 2026-11-24 17:12：原来只有 completed 算 idle ⇒ 被人工 Stop 的会话（interrupted/aborted）
    # 会因「最后成功 LLM >30 分钟前」被判 R4 人工介入（噪告警，实测陈克劳 41021940）。
    idle = (last_end_kind in ('completed', 'interrupted', 'aborted'))
    ib = inbox_last_age_min(sid)
    return {'sid': sid, 'sid_full': sid_full, 'seat': seat.get('display'), 'ag': seat.get('ag'),
            'wake_dropped': wakes_dropped(10),
            'inbox_age_min': round(ib, 1) if ib is not None else None,
            'last_ok_min': round(d_ok, 1), 'last_ev_min': round(d_ev, 1),
            'overflow_1h': of1h, 'ratelimit_1h': rl1h, 'last429_min': (round((NOW_MS-last429)/60000,1) if last429 else None), 'last_end_kind': last_end_kind,
            'last_end_err': last_end_err, 'idle': idle,
            'biggest_msg_chars': biggest, 'file_mb': round(os.path.getsize(p)/1048576, 1),
            # 2026-11-13 新增：轮内悬空判定所需的两个字段。
            # 原来 doctor 只看 turn/end，一轮卡死不结束就完全看不见（Main 16:00 那次
            # turn 悬空 58.5 分钟，15 分钟一次的 doctor 一次都没报，只有 2 小时一次的
            # health-probe 报了出来 ⇒ 最长有近 2 小时盲窗）。
            # 2026-11-20 修假阳性：只有「turn 没结束 **且** 这一轮开始后没有任何成功回复」才算悬空。
            # 实测陈正齐 10bc88c7 报悬空 225 分钟，但 15:11 还在正常产出 —— 那是一个被丢弃的旧 turn
            # 一直没有 turn/end，却被当成"当前卡死"。判据改成 last_ok < last_turn_start。
            'dangling_min': round((NOW_MS - last_turn_start) / 60000, 1)
                            if (last_turn_start and last_turn_start > (last_turn_end or 0)
                                and last_ok < last_turn_start) else 0.0,
            'retry_in_turn': retry_in_turn,
            'cmd_loop_name': (max(set(tail_cmds[-100:]), key=tail_cmds[-100:].count)
                              if len(tail_cmds) >= 5 else ''),
            'cmd_loop_n': (tail_cmds[-100:].count(max(set(tail_cmds[-100:]), key=tail_cmds[-100:].count))
                           if len(tail_cmds) >= 5 else 0),
            'cmd_loop_total': (max(cmd_total.values()) if cmd_total else 0),
            'injected_in_turn': injected_in_turn,
            'injected_total': inj_total,
            'inject_interval_s': (round((inj_ts[-1] - inj_ts[0]) / 1000 / max(1, len(inj_ts) - 1), 1)
                                  if len(inj_ts) >= 2 else 0),
            'cache_read_p50': (sorted(cache_reads)[len(cache_reads) // 2] if cache_reads else 0),
            'compaction_tail_open': (1 if [x for x in comp_tail if x][-1:] == ['start'] else 0),
            'compaction_max_open': comp_max_open,
            'user_msgs': user_msgs, 'turns': turns, 'asst_msgs': asst_msgs}



def _assert_no_cost_in_inject(probs):
    """硬规矩（AP 2026-11-20 定）：INJECT 命中时报告里不得出现成本数字。
    理由：一旦出现，读的人会拿去乘（当天就是把 765 次注入 × 单次 cacheRead 乘成 1.55 亿 token，
    再拿这个假数批准"停共享 cron"）。有数字就必须没有 INJECT，有 INJECT 就必须没有数字。"""
    text = ' '.join(probs)
    bad = re.findall(r'token|Token|成本|消耗|费用|¥|\d{1,3}(?:,\d{3})+', text)
    if bad:
        raise AssertionError('INJECT 报告里出现了成本数字/词：%r（违反 2026-11-20 规矩）' % bad[:5])
    return True


def diagnose(r):
    if 'error' in r: return 'ERR', ['读取失败: ' + r['error']]
    probs = []
    # ⓪ 归档：DSH 对归档会话的每一步在 agent/pre-step 直接 reject ⇒ accepted:true 但永不执行。
    #    2026-11-20 实证：陈方筑 97917166 有 27 条 user/message、21 个 turn、0 条 assistant/message，
    #    prompt 返回 accepted，turn/end{blocked} 0 秒结束。改成 local 27B 也没用。
    archived = r.get('sid') in _archived_ids()
    if archived and r.get('asst_msgs', 0) == 0:
        return 'ARCHIVED', [
            "会话在归档名单内（workspace.json global.archivedSessionIds）",
            "→ 归档会话每一步被 agent/pre-step reject ⇒ turn/end{blocked}，prompt 的 accepted:true 只是入队",
            "→ 三个数：user/message %d 条 / turn %d 个 / assistant/message %d 条"
            % (r.get('user_msgs', 0), r.get('turns', 0), r.get('asst_msgs', 0)),
            "→ 先取消归档或新建会话交接，再谈模型/路由（改后端救不了它）",
        ]
    if archived:
        return 'ARCHIVED', [
            "会话在归档名单内，但历史上产出过 %d 条 assistant/message" % r.get('asst_msgs', 0),
            "→ 若仍在被派单，等于派进归档区：投递成功、执行被拒",
        ]
    # 🧟 僵尸：收到过 user/message 但从未产出 assistant/message
    if (r.get('user_msgs') or 0) > 0 and (r.get('asst_msgs') or 0) == 0:
        return 'ZOMBIE', [
            "收到过 user/message 但从未产出 assistant/message（有会话 ≠ 能干活）",
            "→ 三个数：user/message %d 条 / turn %d 个 / assistant/message 0 条"
            % (r.get('user_msgs', 0), r.get('turns', 0)),
            "→ 先查为什么没产出（归档/后端空响应/权限），别只看「在线」就派单",
        ]
    # 空会话：从无 assistant/message 且几乎无内容 → 从未使用，不是故障
    if r.get('last_ok_min', 0) >= 9999 and r.get('biggest_msg_chars', 0) == 0:
        return 'EMPTY', ['从未产生过 assistant/message（未使用的会话）']
    # ① 轮内悬空：turn/start 之后一直没有 turn/end。这是最硬的故障信号，
    #    必须排在 idle 判定**之前**——因为悬空时「上一次 turn/end」往往还是 completed，
    #    会被 idle 分支当成「干净完成」放过（Main 2026-11-13 就是这样漏了 58 分钟）。
    dang = r.get('dangling_min') or 0
    if dang >= DANGLING_MIN:
        # 2026-11-20：悬空要先区分「等后端」还是「自己在打转」。
        # 实测陈正飞 fe5eeb94 悬空 69 分钟、重试 0 次 —— 不是后端慢，是同一 turn 里
        # 连跑 14 次 inbox-merge，turn 永远结束不了。切 fallback 治不了这种。
        # 2026-11-20 更正：注入型命令（source.kind=user，如 cron 每 5 分钟一发的
        # /inbox-merge run）**不是模型在打转**。实测 14:05–14:36 全公司 15 个会话
        # 共 103 次、间隔严格 300s —— 那是 cron 在往每个会话里塞 turn，别误判成模型循环。
        if (r.get('injected_in_turn') or 0) >= 3 and (r.get('inject_interval_s') or 0) >= 60:
            est = (r.get('cache_read_p50') or 0) * (r.get('injected_in_turn') or 0)
            return 'INJECT', [
                "turn 已悬空 %.1f 分钟；注入次数：本 turn %d 次 / 全会话 %d 次（间隔约 %.0f 秒，来源 kind=user）"
                % (dang, r.get('injected_in_turn'), r.get('injected_total') or 0, r.get('inject_interval_s')),
                "→ 报数规矩：窗口数≠全量数（2026-11-20 教训，全会话 767 次被窗口数报成 100 次）",
                "→ 不是模型在打转，是**外部定时器/客户端**在反复往这个会话塞命令（实测多为 cron 的 inbox-merge）",
                "→ 2026-11-20 实测：注入本身**不触发模型轮次**（15 个被注入会话里 14 个当窗口 0 条 assistant/message；"
                "同一会话 76 分钟内 16 次注入、0 条模型输出），所以只按\"turn 收不了尾 / 状态误报\"处置，"
                "不许拿它当开销问题去动共享任务",
                "→ 处置：先看该 cron 是否该这么频繁；不要切模型后端，也不要因此停掉合并任务"]
            # 硬校验：INJECT 分支返回前不得含成本数字（见 _assert_no_cost_in_inject）
        if (r.get('cmd_loop_n') or 0) >= 3 and dang >= 10:
            return 'LOOP', [
                "turn 已悬空 %.1f 分钟，同一 turn 内 `%s` 执行了 %d 次（重试 %d 次）"
                % (dang, r.get('cmd_loop_name'), r.get('cmd_loop_n'), r.get('retry_in_turn', 0)),
                "→ 不是模型后端慢，是工具调用在打转：turn 结束不了",
                "→ 成本估算：同名命令 %d 次（全 turn，非窗口） × 单次上下文 %s token ≈ %s，"
                "**估算，未计入 prefill**；不给单一总数"
                % (r.get('cmd_loop_n') or 0, format(r.get('cache_read_p50') or 0, ','),
                   format((r.get('cache_read_p50') or 0) * (r.get('cmd_loop_n') or 0), ',')),
                "→ 处置：不要切 fallback；停掉该 turn 或人工确认命令幂等后收口"]
        return 'STUCK', [
            "turn 已悬空 %.1f 分钟未结束（阈值 %d 分钟），本轮内重试 %d 次"
            % (dang, DANGLING_MIN, r.get('retry_in_turn', 0)),
            "→ 上一轮 turn/end 是 %s，但这一轮开到现在没结束" % (r.get('last_end_kind') or '?'),
            "→ 查该会话模型后端（%s）与 llm/retry 事件；必要时切 fallback" % (r.get('ag') or '?')]
    # ② 压缩卡死：末尾 compaction 一直 start 不 end ⇒ 没有 assistant/message，但也不是后端超时。
    #    实测陈正落 d5b66305：73 分钟无成功 LLM，尾部全是 compaction/start。
    if ((r.get('compaction_tail_open') or 0) >= 1
            and (r.get('last_ok_min') or 0) >= 20
            and (r.get('last_ev_min') or 9999) <= 30):  # 必须"活着卡住"，不是陈年残留
        return 'COMPACT', [
            "末尾有 %d 个未闭合的 compaction（会话 %.1fMB，最大单条 %s 字符）"
            % (r.get('compaction_tail_open'), r.get('file_mb', 0), format(r.get('biggest_msg_chars', 0), ',')),
            "已 %.1f 分钟没有成功 LLM 输出" % (r.get('last_ok_min') or 0),
            "→ 压缩反复起不来（不是后端慢）：单条超大内容让压缩一遍遍重来，每遍都在烧 token",
            "→ 处置：先停该 turn，再按会话割接规范处理（超大单条必须切分/截断）"]
    if r['idle']:
        # 空闲分三种：真没事 / 该收没收（wake 被丢）/ 该叫醒但没人叫（停摆）。
        if r.get('sid') in WAKE_TARGETS and r.get('wake_dropped'):
            return 'STARVED', [
                "末尾 turn 正常完成（看似空闲），但小脑持续产生 wake 却只「路由到 PP 仅记录」",
                "→ 消息在 PP 段被丢（该收未收），Main 被饿死"]
        silence = r.get('last_ok_min') or 0
        is_target = r.get('sid') in WAKE_TARGETS
        limit = STALL_MIN_WAKE_TARGET if is_target else STALL_MIN_OTHER
        ib = r.get('inbox_age_min')
        # ① 「该被定时叫醒」的会话（WAKE_TARGETS，如 Main）长时间零 turn ⇒ 停摆。
        #    注意只对唤醒目标用这条：普通席位没派活时空闲 4 小时是正常的，
        #    用同一阈值会把 7 个没活的席位全报成饿死（2026-11-13 实跑一次就爆了）。
        if is_target and silence >= limit:
            return 'STARVED', [
                "末尾 turn 正常完成，但已 %.1f 小时没有任何 turn（阈值 %d 分钟）"
                % (silence / 60.0, limit),
                "→ 干净完成 ≠ 有活干：定时唤醒/小脑没有把它叫醒",
                "→ 查 reports/cerebellum.log 的 dedup / wake 投递，以及 reports/monitor"]
        # ② 名下有未完成任务却长时间零 turn ⇒ 有活没干。
        #    注意：不能用 inbox 文件 mtime 当「未读积压」——那只是「多久没收到信」，
        #    用它会立刻把 7 个没派活的席位全报成饿死（2026-11-13 实跑验证过）。
        ag = str(r.get('ag') or '').lower()
        pending = OPEN_TASKS.get(ag, 0) if ag else 0
        actionable = ACTIONABLE_TASKS.get(ag, 0) if ag else 0
        # VP 2026-11-24：**先问"有没有可执行的活"，再问"为什么没干"**。
        # 只有存在 open/in_progress 且 blocked_by 为空的单，才允许判「该收未收」。
        if actionable > 0 and silence >= (limit / 2):
            return 'STARVED', [
                "名下有 %d 个**可执行**任务（未被 blocked_by 阻塞），却已 %.1f 小时没有任何 turn"
                % (actionable, silence / 60.0),
                "→ 有活没干：不是没任务，是没人叫它干"]
        if pending > 0 and actionable == 0:
            # 有未完成单但一个都不能动手 ⇒ 空闲无活，与"消息被丢"是两件事，不许混报
            return 'IDLE', [
                "名下 %d 个未完成单，但**可执行 = 0**（全部 blocked_by 非空，或状态不属于 open/in_progress）"
                % pending,
                "→ 空闲无活：不是消息被丢，也不是故障；改判据的由来＝把异形状态当未完成算过 16 单"]
        return 'IDLE', ['末尾 turn 正常完成，已静默 %.0f 分钟，空闲等派活 —— 不是故障'
                        % silence]
    if r['overflow_1h'] > 0:
        probs.append(f"近1h context overflow {r['overflow_1h']} 次")
    err = r['last_end_err'].lower()
    if '503' in err or '504' in err or 'network' in err or 'timeout' in err:
        probs.append('末尾失败是网络类（503/504/timeout）→ 重试可解')
    elif 'overflow' in err:
        probs.append('末尾失败是上下文溢出 → 需压缩')
    elif 'peg-native' in err or 'pi_ai' in err or 'does not match' in err:
        probs.append('末尾失败是输出格式错误（PI_AI_ERROR）→ 换模型或重试')
    # ★ 2026-11-29T01:3x 巡检实测：这两行曾把**哨兵值当数字打印**
    #   （`9999` / `29931450` 分钟 = 约 56 年），读者会理解成"很久以前"，而真值是"从未"。
    #   陈克劳 41021940 就是这一类：判词写「最后成功 LLM 9999 分钟前」，
    #   而实测该会话**能收 turn**（本轮 ag-chat 即投递成功 acked_running）⇒ 不是停摆，是"从没有过成功记录"。
    #   「从未」与「很久以前」的处置相反：前者要查"为什么一次都没跑成"，后者只是"该派活了"。
    _NEVER_OK = r['last_ok_min'] >= 9999
    _NEVER_EV = (r['last_ev_min'] or 0) >= 999999
    if r['last_ok_min'] > 30 and not r['idle']:
        probs.append("最后成功 LLM：**从未有过成功记录**（哨兵值 9999，不是 9999 分钟）"
                     if _NEVER_OK else f"最后成功 LLM {r['last_ok_min']:.0f} 分钟前")
    if r['last_ev_min'] > 120 and not r['idle']:
        probs.append("最后事件：**从未**（哨兵值，不是 29931450 分钟）⇒ 该会话建卡以来没跑过任何一轮"
                     if _NEVER_EV else
                     f"最后事件 {r['last_ev_min']:.0f} 分钟前，会话已停摆（无人派活也无产出）")
    if not probs:
        return 'OK', ['正常']
    return 'BAD', probs


def advise(r, verdict, probs):
    if verdict == 'STARVED': return 'R6 该收未收：检查小脑→PP→Main 链路上的消息是否被丢（见 cerebellum.py route_to_main / discard_undelivered_wakes）'
    if verdict == 'ZOMBIE': return '有会话≠能干活：查为什么 0 产出（归档/空响应/权限），先别派单'
    if verdict == 'ARCHIVED': return '归档会话：取消归档或新建会话交接（改模型救不了）'
    if verdict == 'IDLE': return '无需动作'
    if verdict == 'OK': return '无需动作'
    e = r.get('last_end_err', '').lower()
    # 2026-11-24 15:53 加 R7（总裁实测陈正齐 session-10bc88c7）：
    # 原判据没有 429/rate-limit 分支 ⇒ 429 落到兜底「R4 人工介入」，而报告里最扎眼的两个数字
    # 是 file_mb / biggest_msg_chars ⇒ 读报告的人（我）把体积当成了病因，连错两轮。
    _l429 = r.get('last429_min')
    if not e and _l429 is not None and _l429 < (r.get('last_ok_min') or 9999):
        return ('R7 后端限流 429（最后一次 429 在 %.0f 分钟前，晚于最后一次成功 LLM %.0f 分钟前）：'
                '换后端或等额度重置；不是会话损坏、不是体积' % (_l429, r.get('last_ok_min') or 0))
    if r.get('ratelimit_1h', 0) > 0 and not e:
        return ('R7 后端限流 429（窗口内 %d 次，最后一轮被人 Stop 所以 last_end_err 为空）：'
                '换后端或等额度重置；不是会话损坏、不是体积' % r['ratelimit_1h'])
    if '429' in e or 'rate limit' in e or 'ratelimit' in e or 'quota' in e or 'free-models-per-day' in e:
        return ('R7 后端限流 429（不是会话损坏、不是体积）：换后端或等额度重置；'
                '判据=turn/end.reason 原文，见下方 last_end_err')
    if '503' in e or '504' in e or 'network' in e or 'timeout' in e:
        return 'R2 重试（网络类，发一条消息再跑即可）'
    if 'overflow' in e or r.get('overflow_1h', 0) > 0:
        return 'R3 上下文溢出：先压缩再试；若压缩自身 502/504 需换压缩模型或分块'
    if 'peg-native' in e or 'pi_ai' in e or 'does not match' in e:
        return 'R5 输出格式错误：切其他模型重试（该模型对当前请求返回格式不合规）'
    return 'R4 人工介入'


def warmup_ollama(model=None, timeout=200):
    """预热本地 ollama 模型，避免冷启动被打断导致 PI_AI_ERROR。

    2026-11-12 事故：27B 装 GPU 需 18.6s，期间请求超时→ollama 中止加载→
    下次又从头加载→死循环→模型吐残缺输出→PI_AI_ERROR。
    """
    import urllib.request
    if model is None:
        model = "qwen3.8:27b-16k"
    # 先看是否已驻留
    try:
        with urllib.request.urlopen("http://127.0.0.1:11434/api/ps", timeout=5) as r:
            ps = json.loads(r.read())
        for m in (ps.get("models") or []):
            if model.split(":")[0] in (m.get("name") or ""):
                return True, f"已驻留: {m.get('name')}"
    except Exception:
        pass
    body = json.dumps({"model": model, "prompt": "OK", "stream": False,
                       "options": {"num_predict": 2}}).encode()
    try:
        req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read())
        load_s = d.get("load_duration", 0) / 1e9
        return True, f"预热完成 加载{load_s:.1f}s 总计{d.get('total_duration',0)/1e9:.1f}s"
    except Exception as e:
        return False, f"预热失败: {str(e)[:80]}"


def main():
    import _cli
    _cli.parse_args(prog="tools/dfx-session-doctor.py", allowed=("--warmup", "--json"),
                    description="会话健康医生：扫描全部会话日志（慢）")
    rows = []
    for p in glob.glob(os.path.expanduser('~/.dsh-02/sessions/*/*/session.v4.jsonl.zstd')):
        # 2026-11-12 修：原 6h mtime 过滤把「卡死不动」的会话全排除了（恰恰是故障会话）。
        # 改为 7 天窗口：只要不是远古归档，一律进入判定。
        if os.path.getmtime(p) < (NOW - datetime.timedelta(days=7)).timestamp(): continue
        r = scan(p)
        if r.get('outside'):
            continue   # 编制外会话不管
        v, probs = diagnose(r)
        if v == 'INJECT':
            _assert_no_cost_in_inject(probs)
        r['verdict'] = v; r['problems'] = probs; r['advice'] = advise(r, v, probs) if v == 'BAD' else advise(r, v, probs)
        rows.append(r)
    rows.sort(key=lambda x: (0 if x['verdict'] == 'BAD' else 1, -x.get('last_ok_min', 0)))
    if '--warmup' in sys.argv:
        ok, msg = warmup_ollama()
        print(f"  QW27B 预热: {'✅' if ok else '❌'} {msg}")
        if not ok:
            return 2

    if '--json' in sys.argv:
        print(json.dumps(rows, ensure_ascii=False, indent=1)); return 0
    bad = 0
    for r in rows:
        if 'error' in r: print(f"  [{r['sid']}] 读取失败"); continue
        mark = {'BAD': '❌', 'IDLE': '💤', 'OK': '✅', 'ERR': '⚠', 'EMPTY': '⚪',
                'STARVED': '🍽', 'STUCK': '⏳',
                'LOOP': '🔁', 'COMPACT': '🗜', 'INJECT': '💉',
                'ZOMBIE': '🧟', 'ARCHIVED': '🗄'}[r['verdict']]
        if r['verdict'] in ('BAD', 'STARVED', 'STUCK', 'LOOP', 'COMPACT', 'INJECT', 'ZOMBIE', 'ARCHIVED'): bad += 1
        if r['verdict'] == 'EMPTY': continue
        print(f"  {mark} [{r['sid']}] {r.get('seat') or ''} ({r.get('ag') or ''})"
              + (f"  sid={r['sid_full']}" if r.get('sid_full') else ""))
        for p in r['problems']: print(f"        {p}")
        print(f"        → {r['advice']}")
        print(f"        会话 {r['file_mb']}MB · 最大单条 {r['biggest_msg_chars']:,} 字符")
    print(f"\n  合计：{bad} 个需处理 / {len(rows)} 个活动会话")
    # 台账口径并排（VP 2026-11-20 要求）：seat 级回答"谁的账"，clone 级回答"哪个会话在跑"
    _seat = dict(OPEN_TASKS)
    _top_seat = ", ".join(f"{k} {v}" for k, v in sorted(_seat.items(), key=lambda kv: -kv[1])[:4])
    _top_clone = ", ".join(f"{k} {v}" for k, v in sorted(CLONE_COUNTS.items(), key=lambda kv: -kv[1])[:5])
    print(f"  活跃任务·seat 级：{sum(_seat.values())} 条（{_top_seat}）")
    print(f"  活跃任务·clone 级：{sum(CLONE_COUNTS.values())} 条（{_top_clone}）")
    if ORPHAN_CLONES:
        print(f"  ⚠️ 孤儿 clone（clone_id 反查不到 seat，未归并）：{len(ORPHAN_CLONES)} 条 {ORPHAN_CLONES[:3]}")
    # 2026-11-22 17:08 新增：派单表指向失效/归档会话
    _refs = roster_deadrefs()
    if _refs:
        print(f"\n  🔗 派单表(roster)指向问题会话：{len(_refs)} 个席位")
        for r in _refs:
            alt = f" → 活会话可能是 {r['alt']}" if r.get('alt') else ""
            print(f"      {r['seat'] or r['ag']:14} {r['sid'][:26]:28} {r['state']}{alt}")
        print(f"      → 派进归档/不存在的会话 = 投递成功、执行被拒；roster 是派单真源，改它属 VP/总裁裁定")
    # 2026-11-22 16:02 新增：死信箱检查 —— session_send 对不存在的会话照样回「已投递」
    _dead = dead_mailboxes()
    if _dead:
        _msgs = sum(d['msgs'] for d in _dead)
        _mistyped = [d for d in _dead if d['kind'] == 'id-mistyped']
        _nosuch = [d for d in _dead if d['kind'] == 'no-such-session']
        print(f"\n  📮 死信箱：{len(_dead)} 个邮箱 / {_msgs} 条消息从未送达"
              f"（id 敲错或短 id {len(_mistyped)} 个｜真无此会话 {len(_nosuch)} 个）")
        for d in sorted(_dead, key=lambda x: -x['msgs'])[:5]:
            tgt = f"→ 应为 {d['real']}" if d['real'] else "→ 无对应会话"
            print(f"      {d['mailbox'][:38]:40} {d['msgs']} 条  {tgt}")
        if len(_dead) > 5:
            print(f"      …… 其余 {len(_dead) - 5} 个见 storages/session-mail/")
        # 2026-11-26 VP 判据：死信箱的指标不该是「积压条数」（永远不变），该是「未判定条数」（可归零）。
        # 处置标记在 reports/dead-letter-disposition.jsonl（append-only，同 mailbox 后写覆盖）。
        _led = os.path.expanduser('/home/cx/dptest/reports/dead-letter-disposition.jsonl')
        _disp = {}
        if os.path.exists(_led):
            for _l in open(_led, encoding='utf-8', errors='ignore'):
                try:
                    _o = json.loads(_l)
                    _disp[_o['mailbox']] = _o
                except Exception:
                    pass
        _und = [d for d in _dead if d['mailbox'] not in _disp]
        _und_msgs = sum(d['msgs'] for d in _und)
        _done_n = len(_dead) - len(_und)
        _done_msgs = _msgs - _und_msgs
        if _und:
            print(f"      ⚠ 未判定 {len(_und)} 个邮箱 / {_und_msgs} 条（已判定 {_done_n} 个 / {_done_msgs} 条）"
                  f" → 未判定必须归零，不能只看积压总数")
            for d in sorted(_und, key=lambda x: -x['msgs'])[:5]:
                print(f"        {d['mailbox'][:40]:42} {d['msgs']} 条  {d['kind']}")
        else:
            print(f"      ✅ 未判定 0（{_done_n} 个邮箱 / {_done_msgs} 条全部已判：bad_id/no_session）")
        print(f"      → 只报不修：重投会造成重复派单，须人确认（2026-11-22 VP 16:08 认可）")
    # 2026-11-21 VP 判定：真源之外的同名台账只告警、不计数（不删不改，等提单人确认后再归并）
    for _f, _n in _stray_registry_files():
        print(f"  ⚠️ 旁证台账（未归并，未计入统计）：{_f} {_n} 行 —— 归并与否待提单人确认，勿删")
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
