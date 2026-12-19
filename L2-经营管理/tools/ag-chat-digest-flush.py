#!/usr/bin/env python3
"""ag-chat-digest-flush.py —— 把延后的回执**按收件人合并成一条**投出去（TSK-DEC-0760）

## 契约（与 ag-chat.py 成对）
```
ag-chat.py send --kind receipt  ⇒ **不投递**，append 一行到 data/dispatch/ag-chat-digest.jsonl
                                   （state="deferred"，台账 state 也写 deferred，不写 sent）
本件（每 30 分钟，cron）        ⇒ 按「收件人+会话」分组，每组合成**一条**摘要，走 seat-send 投递
                                   ⇒ 投成功才 append 一行 {"type":"receipt_flush", "chat_ids":[…], "digest_chat_id":…}
★ 状态三分，不许混：
    deferred（已受理，还没投）≠ flushed（已投，不知对方看没看）≠ replied（对方真回了）
  flush 行只记 flushed。**"投出去了"永远不等于"他知道了"**（ag-chat 纪律第 2 条）。
★ 不丢：flush 失败不动队列（行还在，下轮再试）；成功才记 flush 行 ⇒ 队列 = 全部行 - 已 flush 行。
退出码：0 有投出｜2 无待投（队列空）｜3 有组投失败（其余组照投）｜22 队列读不到
"""
import argparse
import collections
import datetime
import datetime
import fcntl
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIGEST = os.environ.get("AG_CHAT_DIGEST") or os.path.join(ROOT, "data", "dispatch", "ag-chat-digest.jsonl")
STORE = os.environ.get("AG_CHAT_STORE") or os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
SEAT_SEND = os.environ.get("AG_CHAT_SEAT_SEND") or os.path.join(ROOT, "tools", "seat-send.py")
MAX_LINES = int(os.environ.get("AG_CHAT_DIGEST_MAX_LINES") or 12)
# ★ 2026-12-05 01:0x：摘要抬头的「新增 / 积压」拆分要用一个**持久游标**（上次成功投递的时刻）。
#   没有它就只能写 NEW=?，而"?"又会被人读成"大概都是新的"。
CURSOR = os.environ.get("AG_CHAT_DIGEST_CURSOR") or os.path.join(ROOT, "data", "dispatch", "ag-chat-digest-cursor.txt")
GLOBALS = {}


def _cursor_read():
    try:
        with open(CURSOR, encoding="utf-8") as f:
            return float(f.read().strip() or 0) or None
    except (OSError, ValueError):
        return None


def _cursor_write(t=None):
    t = time.time() if t is None else t
    try:
        with open(CURSOR, "w", encoding="utf-8") as f:
            fcart = ("%.6f\n" % t)
            f.write(fcart)
        GLOBALS["_digest_since"] = t
        return True
    except OSError:
        return False


def ts():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def read_rows():
    rows = []
    try:
        with open(DIGEST, encoding="utf-8") as f:
            for ln in f:
                ln = ln.strip()
                if ln:
                    try:
                        rows.append(json.loads(ln))
                    except ValueError:
                        pass
    except FileNotFoundError:
        return []
    return rows


CLAIM_TTL = int(os.environ.get("AG_CHAT_CLAIM_TTL") or 900)


def _ev_ts(r):
    """事件时刻（秒）。**必须能解析 ISO 字符串**。

    ★★ 2026-11-30T20:0x 事故（总裁贴出的 20:01 摘要里，前 3 条是 19:31 那批的重复）：
      旧实现只认数字（claim_ts/sent_ts），flush 行只有 ISO 的 "ts" ⇒ 落到 0.0
      ⇒ flush 事件排在 claim **之前**（0 < 19:31:25）⇒ 状态机最后一步又被 claim 改成 inflight
      ⇒ TTL（900s）一过就变 open ⇒ **已投过的回执 15 分钟后复活重投**。
      判据教训：**"时间字段类型不统一"会让排序静默失效**，而失效方向是"重复发送"——
      恰好是最贵的那个方向。所以这里把三种写法（epoch 秒/毫秒、ISO）都解析掉，解析失败返回 None 而不是 0。
    """
    for k in ("claim_ts", "sent_ts", "ts", "sent_at"):
        v = r.get(k)
        if v is None:
            continue
        if isinstance(v, (int, float)):
            return float(v)
        sv = str(v).strip()
        if not sv:
            continue
        if sv.replace(".", "", 1).isdigit():
            f = float(sv)
            return f / 1000.0 if f > 1e11 else f          # 毫秒 → 秒
        try:
            return datetime.datetime.fromisoformat(sv).timestamp()
        except ValueError:
            continue
    return None


def four_cell(rows):
    """把摘要队列折叠成**四格**（分母=状态机覆盖的 chat 件数 N）。

    ★ 抽成函数的理由（第 64 笔）：原来是内联在 `--stats` 打印里的一段算式，
      于是判据件只能"跑一遍 --stats 看字符串"——断的是**输出文本**，不是**口径**。
      而这次要断的恰恰是口径本身（负数格）。**算在函数里，才断得住。**

    返回键：
      pending_in      分母内的 pending（有事件、终态 open）
      pending_queued  **已排队、尚无任何事件**（正常态；不进分母，单独印）
      done / inflight 分母内的终态
      other_open      「有事件但无 deferred 行」的 open 件 —— **按集合差算，天然非负**
      n               分母（= |事件覆盖面|）
      dc_count        deferred 行去重件数
      only_ev         有事件无 deferred 行（差集口径，须点名）
      ok, nonneg      恒等式 / 全格非负
    """
    _ev = event_chats(rows)
    _dc = {r.get("chat_id") for r in rows if r.get("type") == "receipt_deferred" and r.get("chat_id")}
    _states = fold_states(rows)
    _k_all = {c for c in _dc if _states.get(c, "open") == "open"}
    _pend_chats = {r.get("chat_id") for r in pending(rows)}
    _k_in = sum(1 for c in _ev if c in _k_all)
    _k_q = len(_k_all - _ev)
    _d = sum(1 for c in _ev if _states.get(c) == "done")
    _i_ = sum(1 for c in _ev if _states.get(c) == "inflight")
    _o = sum(1 for c in _ev if _states.get(c, "open") == "open" and c not in _dc)
    _n = len(_ev)
    _nonneg = all(x >= 0 for x in (_k_in, _o, _d, _i_))
    return {"pending_in": _k_in, "pending_queued": _k_q, "done": _d, "inflight": _i_,
            "other_open": _o, "n": _n, "dc_count": len(_dc), "only_ev": _ev - _dc,
            "nonneg": _nonneg,
            "ok": (_k_in + _o + _d + _i_ == _n) and _nonneg
                  and (len(_pend_chats) == _k_in + _k_q)}


def fold_states(rows, now_ts=None):
    """把事件折叠成 {chat_id: 终态}，终态 ∈ {open, inflight, done}。

    ★ 2026-12-05 05:0x（陈方端 §三 建议）：`pending()` 原来**边折叠边挑**，于是"当前还开着几个口"
      只能靠 len(pending()) 间接看 —— 而 `pending=0` 既可能是"全投完"、也可能是"全判错"，
      两个数在数字上一样。所以把折叠抽成这个函数，让 `--stats` 能印恒等式 K+D+I==N。
      **pending() 必须改用本函数**（否则两套折叠 = 两份真源，正是今晚反复踩的那个病）。
    """
    now = float(now_ts if now_ts is not None else time.time())
    evs = {}
    for i, r in enumerate(rows or []):
        t = r.get("type")
        # ★ 2026-12-02 04:0x：过期行（ev="expired"）此前**不进状态机** ⇒ 作废了照样重投。
        if t not in ("receipt_claim", "receipt_release", "receipt_flush", "receipt_noop") \
                and r.get("ev") != "expired":
            continue
        if r.get("ev") == "expired":
            t = "receipt_flush"
        _t = _ev_ts(r)
        if _t is None:
            # flush 是**终态**：没有时刻也必须算完结（否则"已投过的"会因为一条缺时刻的行复活重投）。
            # 其余类型没有时刻 ⇒ 跳过（宁可下轮再判，也不许猜）。
            if t not in ("receipt_flush", "receipt_noop"):
                continue
            _t = float("inf")
        for c in (r.get("chat_ids") or ([r.get("chat_id")] if r.get("chat_id") else [])):
            evs.setdefault(c, []).append((_t, i, t))
    state = {}
    for c, lst in evs.items():
        # ★★ 2026-12-05 04:0x（陈方端实测复现，我复核后改）：**排序键不能用时刻，要用行号**。
        #   病根：同一秒里两类行的时刻来源不同 ——
        #     claim 行 `claim_ts = time.time()`（浮点，带小数）→ 1796410810.7108
        #     flush 行 `ts = ISO(秒级截断)`                → 1796410810.0
        #   于是同一秒内 flush 排到 claim **前面** ⇒ 终态算成 inflight（而不是 done）
        #   ⇒ 认领满 CLAIM_TTL=900s 后自动变 open ⇒ **15 分钟后必然再投一次**，静默、无报错。
        #   为什么改行号而不是"把 claim_ts 取整"：取整只是把倒序推到下一秒，秒级相同仍会倒
        #   （陈方端复现过）。append-only 日志**行号就是事件顺序**，只有一个来源、不会倒流；
        #   claim_ts 保留，只用来算 TTL 新鲜度（与先后无关）。
        lst.sort(key=lambda x: x[1])
        st = "open"
        for _ts, _i, t in lst:
            if t in ("receipt_flush", "receipt_noop"):
                st = "done"
            elif t == "receipt_release":
                st = "open"
            elif t == "receipt_claim":
                st = "inflight" if (now - _ts) < CLAIM_TTL else "open"
        state[c] = st
    return state


def event_chats(rows):
    """状态机的**覆盖面** = 事件里出现过的 chat（与 fold_states 同一份过滤口径）。

    ★ 2026-12-05 06:0x（陈方端 053035 §二）：她按事件表独立重算，发现恒等式分母差 1 件 ——
      `chat-20261130-070542-78ab8a` **只有一条 receipt_flush、没有 receipt_deferred 行**
      （历史归档/裁剪掉的那种）。它落在状态机里（done），却不进"deferred 行去重"的分母
      ⇒ 恒等式 **不报错地把它免除了**。
      这正是"绿着但什么都没证明"的近亲：不是抓错，是**分母把这一类免除了**。
      ⇒ 分母改用事件覆盖面，并把"有事件无 deferred 行"的差集**显式印出来**。
    """
    evs = set()
    for r in rows or []:
        t = r.get("type")
        if t not in ("receipt_claim", "receipt_release", "receipt_flush", "receipt_noop") \
                and r.get("ev") != "expired":
            continue
        for c in (r.get("chat_ids") or ([r.get("chat_id")] if r.get("chat_id") else [])):
            evs.add(c)
    return evs


def pending(rows, now_ts=None):
    """队列 = deferred 行 − 已 flush − 认领中未过 TTL 的 chat_id。

    ★★ 2026-11-30 18:3x 事故（总裁第三次收到同一条「1 条摘要」）：
      同一个 chat 在 17:58 / 18:00 / 18:05 被投了**三次**。根因不是"合并"，是**顺序**：
      旧实现「先投递、后记账」——投出去了，但记账那步判失败 ⇒ 下一轮重投。
      ⇒ 两阶段：**先认领（claim）→ 再投递 → 投成功后记账（flush）**；失败 release 回去重投。
    折叠逻辑见 fold_states()（本函数只做挑选，不再自带一套折叠）。
    """
    state = fold_states(rows, now_ts=now_ts)
    # ★★ 2026-12-05 05:0x（判据自伤发现）：同一 chat 曾有**两条** deferred 行时，
    #   这里会把它返回两次 ⇒ 上层按"每条一次发送"处理就会**同一件投两遍**。
    #   口径：一个 chat 只返回**一条**代表行（取最早那条 deferred，正文在它身上）。
    _seen = set()
    out = []
    for r in (rows or []):
        if r.get("type") != "receipt_deferred":
            continue
        c = r.get("chat_id")
        if c in _seen or state.get(c, "open") != "open":
            continue
        _seen.add(c)
        out.append(r)
    return out


def _append(rec):
    try:
        with open(DIGEST, "a", encoding="utf-8") as f:
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return True
    except OSError:
        return False


# ★★ 2026-11-30T22:1x（总裁贴图质问）：**「回执·无需动作」这种自报空转的回执仍在占一轮**。
#   发件人写这个标签的**本意就是"没有可动作内容"**；我们却把它当正文投递给收件人，
#   收件人读到"无需动作"本身就要花一整轮上下文。⇒ 尊重标签：这类条目不投递、只记账，
#   条数并入该收件人**下一次真投递**的头部（"另有 k 条无需动作回执未投"），不静默丢。
_NOOP_PREFIXES = ("【回执·无需动作】", "【回执·无新内容】", "【回执·不展开】", "【回执·同前】")


def _is_noop(text):
    """标签 + **正文确实空**，两个条件都满足才算空转件。

    ★★ 2026-11-30T22:5x 反例（陈方弦那封）：标题写着「【回执·无需动作】」，
      正文却有 2,300 字、6 条新判据、1 个变异红证。**标签会撒谎，正文不会。**
      只按标签判 ⇒ 我这条"省 token"的规则会把整封实质内容静默吞掉，
      比它省下的那几轮贵得多。
    ⇒ 判据：**抑制的前提是"内容确为空"，不是"发件人说它为空"**。
      门限：去掉标签后正文 < 120 字，且不含判据/证据/坐标类标记（判据|commit|rc=|blob|★|｜|:）。
    """
    t = (text or "").lstrip()
    if not any(t.startswith(x) for x in _NOOP_PREFIXES):
        return False
    body = t
    for x in _NOOP_PREFIXES:
        if body.startswith(x):
            body = body[len(x):]
            break
    body = body.strip()
    if len(body) >= 120:
        return False                      # 正文够长 ⇒ 里面有东西，必须投
    if any(m in body for m in ("判据", "commit", "rc=", "blob", "★", "｜", "证据")):
        return False
    return True


def _attempt_no(rows, ids):
    """这批 chat_id 之前被尝试过几次（claim 行数）。用于给每次尝试编号。"""
    n = 0
    for r in rows:
        if r.get("type") == "receipt_claim" and set(r.get("chat_ids") or []) & set(ids):
            n += 1
    return n


def _claim(rows, to, sid, ids, attempt=None):
    """投递前**先记账**：认领这批 chat_id（TTL 内视为已投，不再重复）。"""
    return _append({"type": "receipt_claim", "ts": ts(), "to": to, "session": sid,
                    "chat_ids": ids, "claim_ts": time.time(), "ttl_sec": CLAIM_TTL,
                    "attempt": attempt})


def _release(rows, to, sid, ids, why, attempt=None):
    """投递失败：显式释放认领，使下轮可重投（不静默丢）。失败**必须留痕**。"""
    return _append({"type": "receipt_release", "ts": ts(), "to": to, "session": sid,
                    "chat_ids": ids, "why": str(why)[:200], "claim_ts": time.time(),
                    "attempt": attempt})


_CLONES_CACHE = {}


def _ambiguous_seat(to):
    """裸席位名指向 ≥2 个分身 ⇒ 歧义（与 ag-chat.py 同一口径，rc=13）。

    ★ 2026-12-01T03:2x：send 侧已拒发；摘要侧若照旧解析，就会用 clones.json 键序挑一个分身，
      等于把"歧义"从直投挪到合并投递里重演一次。
    """
    try:
        if not _CLONES_CACHE:
            _p = os.path.join(ROOT, "config", "agnet", "clones.json")
            _d = json.load(open(_p, encoding="utf-8"))
            _items = _d.get("clones") if isinstance(_d, dict) else _d
            _CLONES_CACHE["items"] = [c for c in (_items or []) if isinstance(c, dict)]
    except (OSError, ValueError):
        return False
    hits = set()
    for c in _CLONES_CACHE.get("items") or []:
        names = {str(c.get("clone_id") or ""), str(c.get("ag_id") or ""), str(c.get("seat") or "")}
        if str(to) in names:
            hits.add(c.get("clone_id"))
    return len(hits) >= 2


def _resolvable_to(to):
    """收件人是否像一个能解析的席位：排除占位符与裸 session-id。
    不做网络/roster 查询（本件每 30 分钟跑，别把 IO 拖进来）；判据只认形态 + 明显占位符。"""
    t = str(to or "").strip()
    if not t or t.startswith("session-") or t in ("任何席", "all", "全部", "any"):
        return False
    if _ambiguous_seat(t):
        return False        # 歧义席位名：不做"挑一个"的猜测，出队并记账
    return len(t) <= 32 and " " not in t


def compose(items, target_label):
    """把一批回执压成一条正文。

    ★★ 2026-11-30 18:2x 总裁（收到的实际摘要）：
    「【回执摘要·无需动作】1 条（合并投递，…）…本摘要把 1 条压成 1 条」
    这里有两个错，都是我的：
      ① **N=1 还套摘要壳**：一条回执被包上两行抬头、还自称"把 1 条压成 1 条" —— 合并没带来任何收益，
         只多花了两行 token。合并在 N=1 时**必须是恒等变换**。
      ② 标题写「无需动作」：那条正文是陈方弦对账的判断（"四项全等…是同一处实现的两个时刻"），
         是要读的内容，标成"无需动作"等于叫收件人别读。**标题不能替收件人下结论。**
    ⇒ 现在：N=1 原样投正文；标题只陈述事实（几条、最高优先级），不判断"要不要动作"。
    """
    if len(items) == 1:
        return (items[0].get("text") or "").rstrip()
    _top = min((r.get("prio") or "p2") for r in items) if items else "p2"
    _urgent = sum(1 for r in items if (r.get("prio") or "p2") != "p2")
    # ★ 2026-12-05 01:0x（自查）：同一批陈旧条目被反复合并投递 ——
    #   00:30 收到「53 条里 51 条」，01:00 收到「53 条」，而 digest 文件这半小时只涨了 11 行。
    #   ⇒ 这行抬头把**两件事合成一个数**：「自上次以来新增」与「一直没完结的积压」。
    #     读的人看到"51 条"以为一小时进来 51 条新东西，实际只有 2 条是新的。
    #   修法：拆成两个数打印（NEW / BACKLOG），积压另给最老一条的 AGE_MIN。
    _old_ts = None
    for r in items:
        _t = _ev_ts(r)
        if _t is not None and (_old_ts is None or _t < _old_ts):
            _old_ts = _t
    _age_min = int((time.time() - _old_ts) / 60) if _old_ts else -1
    _since = GLOBALS.get("_digest_since")
    _new = sum(1 for r in items if _since is not None and (_ev_ts(r) or 0) > _since) if _since else -1
    head = ("【回执合并·共 %d = 新增 %s + 积压 %s｜最高优先级=%s｜高优 %d｜最老 AGE_MIN=%d｜%s】\n"
            "（逐条投递会各占一轮；内容未删减。**积压是历次没完结的旧条目，不是这一轮新来的**；"
            "AGE_MIN>720 ⇒ 先查为什么它一直没完结，别当成新消息读）\n"
            % (len(items),
               ("%d" % _new) if _new >= 0 else "unknown",
               ("%d" % (len(items) - _new)) if _new >= 0 else "unknown",
               _top, _urgent, _age_min, ts()))
    lines = []
    for r in items[:MAX_LINES]:
        t = (r.get("text") or "").replace("\n", " ")
        t = t.replace("【回执·无需动作】", "")[:90]
        lines.append("- %s ｜ %s" % (r.get("chat_id"), t))
    if len(items) > MAX_LINES:
        lines.append("- …共 %d 条，其余见 %s" % (len(items), DIGEST))
    return head + "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(allow_abbrev=False)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--to", help="只投这个收件人（调试用）")
    ap.add_argument("--stats", action="store_true",
                    help="只报积压现状（按 state / 收件人 / 最老一条），不投不写")
    ap.add_argument("--expire-to", default="",
                    help="配合 --expire-older-than：只作废收件人属于该名单（逗号分隔）的行。"
                         "用途：某收件人已读并处理过的旧回执，留着 deferred 会被每轮重投（2026-12-02 实测同一批 6 条被重投 4 轮）")
    ap.add_argument("--expire-older-than", type=float, default=0.0, metavar="HOURS",
                    help="把入队超过 N 小时的 deferred 标 expired（不投、不丢历史行；0=不启用。配合 --dry-run 先看数）")
    a = ap.parse_args()
    GLOBALS["_digest_since"] = _cursor_read()

    if a.stats:
        _rows = read_rows()
        st = collections.Counter(r.get("state") for r in _rows)
        _dep = [r for r in _rows if r.get("state") == "deferred"]
        _ts = [float(r.get("sent_ts") or 0) for r in _dep if r.get("sent_ts")]
        _old = min(_ts) if _ts else None
        payload = {"measured_at": ts(), "rows": len(_rows), "state": dict(st),
                   "deferred": len(_dep),
                   "oldest_deferred": (datetime.datetime.fromtimestamp(_old).strftime("%Y-%m-%dT%H:%M:%S")
                                       if _old else None),
                   "by_to_top": collections.Counter(str(r.get("to")) for r in _dep).most_common(5)}
        # ★★ 2026-12-05 05:0x（陈方端 §四 建议，我落）：**印恒等式，并且说清它能抓什么、抓不到什么**。
        #   今晚的教训就在这条数上：`pending=0` 既可能是"全投完"，也可能是"全判错"——
        #   两个结论在数字上一模一样。印 K+D+I==N 能抓的是**覆盖/算术漂移**
        #   （某个 chat 的事件没落下终态、同 chat 的多条 deferred 被重复计数），
        #   **抓不到**状态机本身判错（那要靠一阶负控：_test-digest-flush-order.py 阶5 挖掉排序键）。
        #   不写清这两句，这条恒等式就会变成"绿着但什么都没证明"的东西——今晚栽过好几次。
        # ★★ 2026-12-05 06:1x（陈方端 053035 §二/§四，两条都收）：
        #   ① 分母从「deferred 行去重」改成「**事件覆盖面**」，并把差集显式印出来 ——
        #      否则"有事件、无 deferred 行"的件（她实测 1 件，历史归档裁剪造成）会被**分母免除**，
        #      恒等式照样绿 ⇒ 又成了"绿着但什么都没证明"。
        #   ② 同一份输出里每个数都要标口径：`deferred 921 行 / 924 件`。
        #      原样印"deferred 921 … 总 924"会让读者当成"漏了 3 件"——同屏异口径就是误导。
        _ev = event_chats(_rows)
        _dc = {r.get("chat_id") for r in _rows if r.get("type") == "receipt_deferred" and r.get("chat_id")}
        _states = fold_states(_rows)
        # ★★ 2026-12-05 07:3x（第 64 笔）：**负数格被算术平衡掩盖**。
        #   原式 `_o = |ev 中 open| - _k`：_k 数的是 deferred 行全集里的 open 件，_o 数的是事件覆盖里的，
        #   **两个分母的差集直接相减** ⇒ 只要有 1 件"已排队但尚无事件"，_o 就变负；
        #   而 K+O+D+I==N 因为 +K 与 -O 互相抵消**照样绿**（实测 pending=2/done=946/其他 open=-2/总 946 ✅）。
        #   口径：计数格**天然非负**，出现负数不是"平衡"，是有人把两个分母混着减了。
        #   修法：把两格拆干净 ——
        #     _k_in = |pending ∩ ev|      （分母内的 pending）
        #     _k_q  = |pending ∉ ev|      （**已排队、尚无任何事件**：正常态，不是缺失）
        #     _o    = |ev 中 open 且 ∉ dc|（永远不会为负）
        _fc = four_cell(_rows)
        _k_in, _k_q = _fc["pending_in"], _fc["pending_queued"]
        _k, _o, _d, _i_, _n = _k_in, _fc["other_open"], _fc["done"], _fc["inflight"], _fc["n"]
        _pend_chats = {r.get("chat_id") for r in pending(_rows)}
        _only_ev = _fc["only_ev"]
        _nonneg = _fc["nonneg"]
        _identity_ok = _fc["ok"]
        _ident = ("pending=%d（分母内 %d + 已排队尚无事件 %d）｜ done=%d ｜ inflight=%d ｜ 其他 open=%d ｜ 总 %d "
                  "（K+O+D+I==N %s；全格非负 %s；pending() 去重后==K_in+K_q %s）"
                  % (_k_in + _k_q, _k_in, _k_q, _d, _i_, _o, _n,
                     "✅" if _k + _o + _d + _i_ == _n else "❌",
                     "✅" if _nonneg else "❌**有负数格（两分母混减）**",
                     "✅" if len(_pend_chats) == _k_in + _k_q else "❌(%d≠%d)"
                     % (len(_pend_chats), _k_in + _k_q)))
        _denom = ("分母：事件里出现的 chat=%d 件 ｜ deferred 行去重=%d 件 ｜ **有事件无 deferred 行=%d 件%s**"
                  % (_n, len(_dc), len(_only_ev),
                     ("（%s）" % "、".join(sorted(_only_ev)[:3]) if _only_ev else "")))
        payload["identity"] = {"pending": _k, "done": _d, "inflight": _i_, "other_open": _o,
                               "total_events": _n, "deferred_chats": len(_dc),
                               "events_without_deferred": len(_only_ev),
                               "ok": _identity_ok,
                               "catches": "覆盖/算术漂移 + 「有事件无 deferred 行」这类分母免除",
                               "misses": "状态机判错本身（那要一阶负控，见 _test-digest-flush-order.py 阶5）"}
        print(json.dumps(payload, ensure_ascii=False) if a.json else
              "摘要队列 %d 行｜deferred %d 行 / %d 件｜最老 %s\n按收件人 top5：%s\n结论：%s\n%s"
              % (payload["rows"], payload["deferred"], len(_dc), payload["oldest_deferred"],
                 payload["by_to_top"], _ident, _denom))
        if not _identity_ok:
            print("  ❌ 恒等式不成立 ⇒ 本组数字**不可判**（别当成 0 投；也别说'全投完了'）",
                  file=sys.stderr)
            return 2
        return 0

    if a.expire_older_than > 0:
        # ★ 06:2x：停摆期间 deferred 只进不出（实测 492 条，最老 2 天前）。恢复投递前必须能**先清陈货**，
        #   否则一开 timer 就把 2 天前的旧消息整批灌给收件人（每人被唤醒一整轮）。
        #   语义：只给"入队超过 N 小时"的 deferred 追加一行 expired（append-only，不删历史、不改旧行）。
        _cut = datetime.datetime.now().timestamp() - a.expire_older_than * 3600
        _rows = read_rows()
        _only = [x.strip() for x in str(a.expire_to or "").split(",") if x.strip()]
        _exp = [r for r in _rows if r.get("state") == "deferred"
                and float(r.get("sent_ts") or 0) and float(r.get("sent_ts")) < _cut
                and (not _only or str(r.get("to")) in _only)]
        if a.dry_run:
            print("将作废 %d 条（>%.1fh%s，最老 %s）" % (len(_exp), a.expire_older_than,
                  ("，仅限 " + ",".join(_only)) if _only else "",
                  datetime.datetime.fromtimestamp(min([float(r['sent_ts']) for r in _exp])).strftime('%m-%d %H:%M')
                  if _exp else "-"))
            return 0
        with open(DIGEST, "a", encoding="utf-8") as f:
            for r in _exp:
                f.write(json.dumps({"ev": "expired", "type": "receipt_flush",
                                    "chat_id": r.get("chat_id"), "chat_ids": [r.get("chat_id")],
                                    "to": r.get("to"),
                                    "state": "expired", "sent_ts": r.get("sent_ts"),
                                    # ★ 事件时刻必须是**作废那一刻**。若沿用原 sent_ts（入队时刻），
                                    #   过期事件会排在之后的 claim 之前 ⇒ 被 claim 改回 inflight ⇒ TTL 到了又复活。
                                    #   2026-12-02 04:2x 实测：作废 227 条后 pending 又冒出同样 5 条，就是这个原因。
                                    "claim_ts": time.time(),
                                    "reason": "超过 %.1fh 未投，按过期作废（停摆期陈货）" % a.expire_older_than,
                                    "ts": ts()}, ensure_ascii=False) + "\n")
        print("已作废 %d 条（append-only，历史行未改）" % len(_exp))
        return 0

    rows = read_rows()
    if not rows and not os.path.exists(DIGEST):
        payload = {"measured_at": ts(), "pending_n": 0, "groups": 0, "sent": 0,
                   "note": "摘要队列还没建立（没人用 --kind receipt 发过）"}
        print(json.dumps(payload, ensure_ascii=False) if a.json else
              "回执摘要队列为空（%s）" % DIGEST)
        return 2

    todo = pending(rows)
    if a.to:
        todo = [r for r in todo if str(r.get("to")) == a.to]
    if not todo:
        payload = {"measured_at": ts(), "pending_n": 0, "groups": 0, "sent": 0,
                   "queue_rows": len(rows)}
        print(json.dumps(payload, ensure_ascii=False) if a.json else
              "无待投回执（队列 %d 行，全已 flush）｜measured_at=%s" % (len(rows), ts()))
        return 2

    # ★ QoS（总裁 2026-11-30 16:1x）：没有优先级与插队，排队就只剩延迟。
    #   p0 一进队列 ⇒ 该收件人的**整队立即投**（p0 不是"排第一"，是把队带着一起走）
    #   p1 积压 ≥3 ⇒ 先投；p2 常规 ⇒ 按 MAX_LINES / 超时
    P1_URGENT = int(os.environ.get("AG_CHAT_DIGEST_P1_MIN") or 3)
    # ★★ 2026-11-30T22:0x（总裁贴图：两条 0791 回执没合并成一条，我却付出两轮）
    #   根因：分组键是 `(to, session)` **字符串** —— 同一个人有三种写法时，
    #   `chenxiaojiu` / `陈小九-CTO` / 裸 `session-…` 会被分成三组，
    #   实测 21:30 那 30 秒里同一会话收到 **3 条**（n=3 / n=1 / n=1）。
    #   判据：**合并的键必须是"他是不是同一个人"，不是"发件人怎么写的名字"。**
    #   ⇒ 改为按**解析后的 session** 分组；显示名取该组第一条的 to（保持可读）。
    groups = collections.OrderedDict()
    for r in todo:
        groups.setdefault(r.get("session") or ("?" + str(r.get("to"))), []).append(r)
    _label = {}
    for _k, _items in groups.items():
        _label[_k] = _items[0].get("to")
    # ★ 2026-11-30T23:0x：**撤销**按标签吞件的做法。
    #   理由：那个标签是 ag-chat 自己给每个 receipt 加的抬头，不代表正文为空；
    #   照标签吞会静默吃掉实质内容（陈方弦一封"无需动作"里 2,293 字、6 条新判据）。
    #   ⇒ 吞与不吞只在 **send 入口**由发件人显式 `--kind noop` 决定，摘要侧不猜。
    _prio_rank = {"p0": 0, "p1": 1, "p2": 2}
    for k, items in list(groups.items()):
        items.sort(key=lambda r: _prio_rank.get(r.get("prio") or "p2", 2))
        groups[k] = items

    sent, failed, results = 0, 0, []

    # ★★ 2026-11-30 18:1x：死信处理。实测有 12 条队列项的 `to` 根本不是席位
    #   （"任何席" 这种占位符、或直接把 session-id 当收件人）⇒ seat-send rc=4 永远投不出去，
    #   而队列又"投不成功就不记 flush" ⇒ 它们会**永久占住队列**，每轮重试、每轮失败。
    #   处理：不可解析的组**记账后出队**（写 receipt_flush + skipped 原因，chat_ids 全保留），
    #   既不静默丢消息（行还在、可查），也不让死信堵住活信。
    for _gkey, items in groups.items():
        sid = _gkey if str(_gkey).startswith("session-") else None
        to = _label.get(_gkey)
        if not _resolvable_to(to):
            _ids = [r.get("chat_id") for r in items]
            try:
                with open(DIGEST, "w" if False else "a", encoding="utf-8") as f:
                    fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                    f.write(json.dumps({"type": "receipt_flush", "ts": ts(), "to": to, "session": sid,
                                        "n": len(items), "chat_ids": _ids,
                                        "skipped": "unresolvable_to",
                                        "why": "收件人不是可解析席位（占位符或裸 session-id）⇒ 记为死信并出队"},
                                       ensure_ascii=False) + "\n")
                    fcntl.flock(f.fileno(), fcntl.LOCK_UN)
            except OSError as _e:
                failed += 1
                results.append({"to": to, "n": len(items), "ok": False,
                                "why": "死信行写不进：%s" % _e})
                continue
            sent += 1
            results.append({"to": to, "n": len(items), "ok": True, "dead_letter": True,
                            "why": "unresolvable_to", "chat_ids": _ids})
            continue
        if not sid:
            failed += 1
            results.append({"to": to, "n": len(items), "ok": False, "why": "无会话（解析不到 sid）"})
            continue
        _tos = {str(r.get("to")) for r in items}
        if len(_tos) > 1 and sid:
            # 同一会话多种写法 ⇒ 合并成一条，并向下游说明"这批原写法有几种"
            to = _label[_gkey]
        text = compose(items, to)
        if a.dry_run:
            results.append({"to": to, "n": len(items), "ok": None, "dry_run": True,
                            "head": text.splitlines()[0]})
            continue
        _ids = [r.get("chat_id") for r in items]
        # ★★ 2026-11-30T20:4x 陈方弦 §二/§四①：**一次"失败时不记账"的重试循环，事后无法回答它重试了几次**
        #   —— 而这恰是唯一需要知道的事（重复投递 = 对方被唤醒一整轮）。
        #   ⇒ 每次投递尝试都必须留痕：claim 带 attempt 序号；任何非成功出口都写 release（含异常/中断）。
        _att = _attempt_no(rows, _ids) + 1
        _claim(rows, to, sid, _ids, attempt=_att)     # ① 先认领（崩在这里 ⇒ TTL 后重投，不重复）
        ok, why = False, None
        _flushed = False
        try:
            sr = subprocess.run([sys.executable, SEAT_SEND, "--to", to, "--text", text, "--wait", "0"],
                                capture_output=True, text=True, timeout=180)
            # ★★ 2026-11-30 18:0x 抓到的**队列黑洞**（我自己造的）：
            #   seat-send 的约定是 `sent=true, woke=false ⇒ rc=3`（"已投进会话队列，但对方还没醒"）。
            #   旧代码 `ok = (rc==0)` 把"送达但未醒"判成失败 ⇒ **不记 flush 行** ⇒ 同一份摘要
            #   每 30 分钟重投一次（既是重复投递，又让队列只进不出：实测 56 条永远待投）。
            #   正解：判 `sent`，不判 `woke` —— 送达是本工具的职责，醒来是收件方的事。
            try:
                _p = json.loads((sr.stdout or "").strip().splitlines()[-1])
                ok = bool(_p.get("sent"))
                why = None if ok else ("seat-send sent=false rc=%d %s" % (
                    sr.returncode, (sr.stdout or sr.stderr)[:160]))
                if ok and not _p.get("woke"):
                    why = "sent=true woke=false（已入队，对方未醒）"
            except Exception:
                ok = sr.returncode == 0
                why = None if ok else ("seat-send rc=%d %s" % (
                    sr.returncode, (sr.stdout or sr.stderr)[:160]))
        except BaseException as e:                                   # noqa: BLE001
            ok, why = False, ("%s: %s" % (type(e).__name__, e))[:160]
        finally:
            # ② 非成功出口**一律**记账（含异常、超时、KeyboardInterrupt）：
            #    没有这条 finally，"重试了几次/为什么没投出去"就永远查不到（陈方弦本次实测的缺口）。
            if not ok:
                _release(rows, to, sid, _ids, why or "unknown", attempt=_att)
        results.append({"to": to, "n": len(items), "ok": ok, "why": why,
                        "chat_ids": _ids, "attempt": _att})
        if not ok:
            failed += 1
            continue
        sent += 1
        _cursor_write()          # ★ 投成功即推进游标：下一轮的「新增」从这一刻算起
        try:
            with open(DIGEST, "a", encoding="utf-8") as f:
                fcntl.flock(f.fileno(), fcntl.LOCK_EX)
                f.write(json.dumps({"type": "receipt_flush", "ts": ts(), "to": to, "session": sid,
                                    "n": len(items), "chat_ids": [r.get("chat_id") for r in items],
                                    "composed_head": text[:200]}, ensure_ascii=False) + "\n")
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        except OSError as e:
            failed += 1
            results.append({"to": to, "ok": False, "why": "flush 行写不进（会重复投）：%s" % e})

    payload = {"measured_at": ts(), "pending_n": len(todo), "groups": len(groups),
               "sent": sent, "failed": failed, "dry_run": bool(a.dry_run), "results": results}
    if a.json:
        print(json.dumps(payload, ensure_ascii=False, indent=1))
    else:
        print("待投回执 %d 条 → %d 组｜投出 %d｜失败 %d｜measured_at=%s"
              % (len(todo), len(groups), sent, failed, payload["measured_at"]))
        for r in results:
            mark = "✅" if r.get("ok") else ("○" if r.get("dry_run") else "❌")
            print("  %s %s %d 条%s" % (mark, r["to"], r["n"], "" if not r.get("why") else "｜" + str(r["why"])[:120]))
    return 3 if failed else (0 if sent else 2)


if __name__ == "__main__":
    sys.exit(main())
