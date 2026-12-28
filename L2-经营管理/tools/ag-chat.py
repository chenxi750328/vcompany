#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AG 间 chat 通道（chat_id + 接单 + 回复捕获）。

为什么要它：`session_send` 只管投递，不管回。发的 AG 不知道对方回没回、回了什么、
什么时候算回完 —— 和 TASK 当初一样的问题。这里给 AG 间对话补上与 run 层对称的三件事：

  1. chat_id：一次对话有号，事后可查（data/dispatch/chats.jsonl，append-only）；
  2. ack：目标会话**真的产生了新的 turn**（turn 号在发送后递增）才算接单，不是"投递成功"；
  3. reply：把那一轮 turn 的 assistant 正文按 seq 区间抓回来，随 chat 记录一起可读。

退出码（硬判据，脚本可判）：
  0 = 已回复（reply 非空）
  2 = 已接单但超时未回（pending，线程仍可 chat-status 追）
  3 = 未接单（发送后目标会话没有新 turn —— 没醒/被占/投递丢了）
  4 = cannot_start（会话不存在）
  20 = 重复（同 to + 同文本 60 秒内重发）
  ★ 测这些码必须 `cmd > /tmp/o 2>&1; echo $?`（或 subprocess）——`cmd | head; echo $?` 取到的是 head 的码，
    实测有人（含 VP 07:4x）因此把 65 测成 0：**管道里 $? 是最后一条命令的，不是被测命令的。**
  65 = 会话 id 形状错（短 id，E_SHORT_SESSION_ID）—— **参数错归调用方**，
       不复用上面任何一类：0/2/3 讲的是"送达与接单"，4 讲的是"没有这个会话"，
       20 讲的是"重复"。短 id 是"你给的 id 不完整"，一件新事，必须能被机械区分。

用法：
  ag-chat.py send --to 陈小六 --text "……" [--wait 60] [--json]
  ag-chat.py status <chat_id> [--json]        # 追一次状态（可反复调）
  ag-chat.py list [--n 20]
  ag-chat.py reply <chat_id> [--full]         # 只看回复正文

真源与测试注入：
  AG_CHAT_STORE        覆盖 chats.jsonl 路径（测试用）
  AG_CHAT_SESSIONS     覆盖会话根目录（测试用 fixture 会话）
  AG_CHAT_ROSTER       覆盖 roster（短名解析）
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import zstandard

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE = os.environ.get("AG_CHAT_STORE") or os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
SESSIONS = os.environ.get("AG_CHAT_SESSIONS") or "/home/cx/.dsh-02/sessions/--home-cx-dptest--"
RESOLVE_INFO = {}   # to → seat-send 的解析全貌（sid/clone_id/dsh_title/via/legacy_bare_name/clones_sharing_seat）
RESOLVE_WARNINGS = {}  # 收件人裸名解析告警（to → hint），供 send 结果可见
ROSTER = os.environ.get("AG_CHAT_ROSTER") or os.path.join(ROOT, "reports", "smartag-roster.json")
SEAT_SEND = os.environ.get("AG_CHAT_SEAT_SEND") or os.path.join(ROOT, "tools", "seat-send.py")
# ★★★ 2026-11-29T20:2x（总裁：「回执只落台账、30min 摘要投一次，现在就搞，否则 VP 累死了」；TSK-DEC-0760）：
#   回执是**单向记账**，不需要对方回话；但它过去和"请示"走同一条投递 ⇒ 每条回执都拉起对方一整轮。
#   实测：VP 会话队列 117 条里 73 条是回执（62%），VP 一轮 6 分 45 秒 ⇒ 光回执就吃掉大半天。
#   修法：`--kind receipt` 默认**不投递**，落摘要队列；由 tools/ag-chat-digest-flush.py 每 30 分钟
#   按收件人合并成**一条**再投。请示/告警（ask/alert）**照旧立即投** —— 它们需要对方动作。
DIGEST = os.environ.get("AG_CHAT_DIGEST") or os.path.join(ROOT, "data", "dispatch", "ag-chat-digest.jsonl")
# ★ 2026-11-30 17:5x 总裁：「3 个小时监控一次成本统计，进行一次优化」
#   tools/cost-opt-3h.py 会把这 24h 内「同一收件人 + 同一文本前缀」反复投递 ≥N 次的项写进这张表；
#   本文件在**直投前**查表：命中 ⇒ 强制走合并队列（内容不丢，只是不再各自唤醒一次）。
#   删除该 json 即恢复原行为 —— 可逆、无迁移。
# 同一身份的不同写法（席位名 / ag_id / 带 -VP·-CTO 后缀）：自己发给自己时统一成一个
_SELF_ALIASES = {"陈小九": "chenxiaojiu", "chenxiaojiu": "chenxiaojiu",
                 "陈小九-vp": "chenxiaojiu", "陈小九-cto": "chenxiaojiu", "陈小九-ap": "chenxiaojiu",
                 "陈小九-CTO": "chenxiaojiu", "陈小九-VP": "chenxiaojiu", "陈小九-AP": "chenxiaojiu"}
SUPPRESS = os.environ.get("AG_CHAT_SUPPRESS") or os.path.join(ROOT, "data", "dispatch", "repeat-suppress.json")


# ★★ 2026-11-30T19:3x 现场（总裁贴出的 19:31 合并摘要）：三封 **P0 急停**（AG 间通信全断）
#   因为发件人没写 `--prio p0`，全按默认 p2 进了合并队列 ⇒ 19:23 的事 19:31 才到，**晚了 8 分钟**。
#   他们是把 [P0·…] 写在**正文首行**里（这是人和模型都会看懂的地方），而 QoS 只看 flag。
#   ⇒ 判据不能挂在"发件人记得加开关"上：**正文首行声明了 P0，就必须按 P0 投**。
#   只升不降（声明 P0 ⇒ 立即投；没声明 ⇒ 照旧 p2），永远不会因为措辞把急件压成慢件。
_P0_MARKS = ("[p0", "【p0", "[P0·", "[紧急", "【紧急", "[急停", "【急停", "[故障", "【故障")


def _detect_prio(text):
    """正文（前 3 个非空行）声明 P0/紧急/急停/故障 ⇒ p0；否则 p2（只在 --prio 未显式给时用）。

    ★ 为什么不是"只看首行"（2026-11-30T19:5x 实测到的坑）：
      `--kind` 会在正文最前面加上类别标签（`【回执·无需动作】`/`【请示·需你裁】`），
      于是发件人写在首行的 `[P0·…]` 落到**第 2 行** ⇒ 只看首行就漏判，
      他明明写了 P0 却被当 p2 压进合并队列（19:23 的急停 19:31 才到）。
      判据要判"人在正文里声明了没有"，不是"声明落在第几行"。
    """
    head = " ".join(ln.strip() for ln in (text or "").strip().splitlines()[:3])[:200].lower()
    return "p0" if any(m.lower() in head for m in _P0_MARKS) else "p2"


# ★★ 2026-11-30T23:0x（总裁追问「你说改了，为何还在发」）：
#   我把"空转件不投"只写在了**摘要合并路径**（30 分钟一批），而 `--no-defer` / p0 / p1 走**直投**，
#   根本不经过那条路径 ⇒ 22:54 那条直投的空转件照样唤醒人。
#   判据：**同一口径必须挂在唯一收口处**（send 入口），不许挂在某一条投递分支上。
_NOOP_PREFIXES = ("【回执·无需动作】", "【回执·无新内容】", "【回执·不展开】", "【回执·同前】")


def _is_noop_text(text):
    """标签 + **正文确实空**才算空转件（陈方弦 22:48 那封挂「无需动作」却 2,293 字、6 条新判据）。"""
    t = (text or "").lstrip()
    body = None
    for x in _NOOP_PREFIXES:
        if t.startswith(x):
            body = t[len(x):].strip()
            break
    if body is None:
        return False
    if len(body) >= 120:
        return False
    return not any(m in body for m in ("判据", "commit", "rc=", "blob", "★", "｜", "证据"))


def _suppress_prefix(text, n=40):
    """前缀指纹：取正文首行前 n 个字符，压掉空白。
    为什么用前缀而不是 hash：心跳/催办类消息里带时间戳，hash 每次都不同，按 hash 去重抓不到。"""
    first = (text or "").strip().splitlines()[0] if (text or "").strip() else ""
    return " ".join(first.split())[:n]


def _suppressed(to, text):
    """命中返回条目（含理由），否则 None。只读；表不存在=不抑制。"""
    try:
        tab = json.load(open(SUPPRESS, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    for e in (tab.get("entries") or []):
        if e.get("to") == str(to) and e.get("prefix") == _suppress_prefix(text):
            return e
    return None
DEDUP_WINDOW_SEC = 60
# ★★ 2026-11-30T20:4x 现场（某席回我）：同一个探针被问了**三次**（16:20 / 17:39 / 17:50），
#   第三次他只回「答复不变、不展开」。60 秒去重拦不住跨小时的重复提问。
#   ⇒ **请示类（ask）24 小时内同文本只问一次**：重复时 rc=20 并指向第一次的 chat_id，
#     让"我已经问过了"成为可查事实，而不是靠我记性。
ASK_DEDUP_SEC = int(os.environ.get("AG_CHAT_ASK_DEDUP_SEC") or 86400)


# ─────────────── 基础 ───────────────
def reply_meta(res, chat_id):
    """回复的三样身外之物：取自哪条、多长、**有没有引用我这一封**。

    ★ 陈方弦 2026-11-28T23:59 实测：同一 chat 3h41m 内 `reply_head` 内容已换，而 `state` 一直 `replied`
      ⇒ **`reply_head` 名字承诺"对方对我这封的回复"，实现给的是"该会话最后一条助手消息"；
      `replied` 的判据是"有人最后说过话"，不是"有人在对我说话"。**
    ⇒ 所以每次输出都要带：`reply_turn`（可比较）+ `head_hash`（同一 head 的指纹，变了就是漂了）
      + `quoted`（正文里有没有 `基于：<本 chat_id>` —— 这才是"回我这一封"的判据）。
    ★ 判据：`state` 不进判据，引用键进判据。
    """
    import hashlib
    body = res.get("reply") or ""
    # ★ 陈方弦 2026-11-29T00:18 §一：**字段名里含「回/答/reply」这类因果词，必须同时给「谁说的」**。
    #   `reply_head` 取的是"该会话最后一条助手消息"（`ag-chat.py` 里 `(res.get("reply") or "")[:300]`），
    #   与"回哪封"无关 —— 那 300 个字**可能是你自己刚发出去的话**。
    #   ⇒ 加 `head_author`：这个 head 是**谁**说的。没有它，读者会把它读成"对方的意思"。
    _n = body.count("基于：" + str(chat_id)) + body.count("基于:" + str(chat_id))
    # ★★ 2026-11-30T03:3x（陈方弦 §9.473：`unquoted` 装两病，且"含糊被读者静默消解、消解过程无人记录"）：
    #   原值：`unquoted` = 正文非空 ∧ 正文里没有「基于：<本 chat_id>」⇒ 同时装
    #     (a) **根本没带**抬头      (b) 带了但**指向别封**（quote_miss）
    #   两种修法完全不同（改写信习惯 vs 改归属判据），而字段只回一个计数 0、不说为什么。
    #   ⇒ 加一格 `quote_state` 三值 + `quoted_other`（他实际引了哪个 chat_id，取不到则 null）。
    #     旧的 `reply_attribution` 保留不动（兼容），但**新读者应读 `quote_state`**。
    import re as _re
    _others = _re.findall(r"基于[：:]\s*(chat-\d{8}-\d{6}-[0-9a-f]{6})", body)
    _others = [x for x in _others if x != str(chat_id)]
    # ★ 陈方弦 2026-11-29T00:27 §一：**同一份输出里的字段必须来自同一次观测。**
    #   他实测：同一封回执里 `reply` 是空的，而 `reply_len` 是 1613 —— 因为它们不是同一次读到的。
    #   于是"他回了没有"这个问题的答案，取决于读的是哪个字段。
    #   ⇒ 修法：`reply` / `reply_len` / `reply_head` / `head_hash` **全部由同一个 body 派生**，
    #     并把"截断"这件事显式化（`reply_truncated`），而不是让读者用长度去猜。
    _emitted = body[:4000]
    # ★★ 2026-11-30T05:2x（陈方弦 §六）：「code 仍由 body.strip() 产生，不看 answer_confirmed。
    #   我不建议改退出码语义（破坏既有调用方），只建议读的人必须读三字段。」
    #   ⇒ 把"读三字段"变成**一个派生字段**：读者读一个词就够，不必记得读三个。
    #   取值不是新事实，是三个既有字段的确定性组合（可由它们复算，判据件钉住）。
    _qs = ("none" if not body.strip() else ("quoted" if _n >= 1 else ("quote_miss" if _others else "no_quote")))
    if not body.strip():
        _v = "no_body"                 # 没有正文：没答，也没得算
    elif _n >= 1:
        _v = "answered_this_chat"      # 引了本封：可当答复
    else:
        _v = "not_this_chat"          # 有正文但没引本封：可能是回别人 / 池子里最后一条
    return {"reply": _emitted,
            "answer_verdict": _v,
            "reply_turn": res.get("turn"),
            "reply_len": len(body),
            "reply_emitted_len": len(_emitted),
            "reply_truncated": len(body) > len(_emitted),
            "reply_head": body[:300],
            "head_hash": hashlib.sha1(body.encode("utf-8")).hexdigest()[:12],
            "head_author": res.get("agent") or res.get("session_id") or res.get("sid") or "unknown",
            "quoted": _n >= 1,
            "key_occurrences": _n,
            # ★★ 2026-11-29T12:45 实测两次：`state=replied` 而 `key_occurrences=0` ——
            #   那 1520/1910 字是**他回别人**的话（`head_semantics` 已注明），但 `state` 仍写 `replied`，
            #   于是"他回我了"这个结论**只由状态词支撑、没有任何引用键支撑**。
            #   判据：**「会话有新 turn」≠「他回了这一封」**；状态词不许承担它没有的语义 ⇒ 单列一格定性。
            # ★★ 陈方弦 2026-11-29T14:1x 台账实测：`state=replied` 4431 行里只有 11 行带
            #   `reply_attribution`，且这 11 行**全取同一个值**（unquoted）⇒ 字段事实上是常数，
            #   读者无法区分"这封没检查"与"这封是干净的"。
            #   ⇒ 改法：机读只许三值 `quoted / unquoted / none`（**每行必写**，缺席不是取值），
            #     人读的解释句搬到 `reply_attribution_text`（原来那句话塞在同一个键里，机器读不了）。
            "reply_attribution": ("none" if not body.strip() else ("quoted" if _n >= 1 else "unquoted")),
            # ★ 三值：quoted（引了本封）/ quote_miss（带了抬头但指向别封）/ no_quote（根本没带）/ none（无正文）
            "quote_state": _qs,
            "quoted_other": (_others[0] if (_others and _n < 1) else None),
            "reply_attribution_text": ("无正文 ⇒ 无可归属对象" if not body.strip()
                                       else ("正文引用了本 chat_id「基于：%s」⇒ 归属成立" % chat_id if _n >= 1
                                             else "有正文但未引用本 chat_id ⇒ **可能是他回别人的话**，"
                                                  "不可当『对你的答复』引用")),
            # ③ 正文归属与 state 解耦：`state` 只证明"会话有新 turn"，不证明"答的是这封"
            "answer_confirmed": ("unknown" if not body.strip() else ("yes" if _n >= 1 else "no")),
            "answer_confirmed_reason": ("无正文" if not body.strip()
                                        else ("正文含「基于：<本 chat_id>」" if _n >= 1
                                              else "正文不含「基于：<本 chat_id>」⇒ 可能是回别人的话")),
            "state_caveat": ("`replied` 只表示『该会话出现了新的助手正文』；本封未引用 chat_id ⇒ "
                             "读它的人不要把正文当成对你的回答（见 key_occurrences=0）")
                            if (body.strip() and _n == 0) else "",
            "head_semantics": "该会话最后一条助手消息（说话人见 head_author），不是『对本 chat 的回复』"}


def check_same_observation(payload):
    """同源自检：把"这几个字段是不是同一次观测"变成一次**可打印的检查**。

    ★ 判据（arch §一）：长度必须由内容算出，不许另取一次 ——
      否则同一份输出里两个字段可以同时为真而互相矛盾（`reply=""` 与 `reply_len=1613`）。
    返回 {"ok": bool, "why": str}，调用方把它写进输出，读者不必自己核对。
    """
    if "reply" not in payload and "reply_len" not in payload:
        return {"ok": True, "why": "无回复字段（本命令不报）"}
    rep = payload.get("reply")
    rl = payload.get("reply_len")
    if rep is None or rl is None:
        return {"ok": False, "why": "reply / reply_len 缺一个 ⇒ 无法比对同源（缺字段不是通过）"}
    if not isinstance(rep, str):
        return {"ok": False, "why": "reply 不是字符串：%r" % type(rep).__name__}
    trunc = bool(payload.get("reply_truncated"))
    if trunc:
        ok = rl > len(rep)
        return {"ok": ok, "why": "已截断：reply_len(%d) 必须 > 实际输出长度(%d)" % (rl, len(rep))}
    ok = rl == len(rep)
    head = payload.get("reply_head")
    ok2 = (head is None) or (head == rep[:300])
    return {"ok": ok and ok2,
            "why": ("reply_len(%d) == len(reply)(%d) 且 reply_head == reply[:300]" % (rl, len(rep)))
                   if ok and ok2 else
                   ("不同源：reply_len=%d 而 len(reply)=%d；head 前缀一致=%s" % (rl, len(rep), ok2))}


def ts():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


# ★ 陈方思 2026-11-28 19:47（0659 A7 红）：**不许靠跳过坏行通过**。
#   AC 原文：「try/except continue 形式的容错必须同时打印坏行位置」。
#   两处静默跳过（rows() 与 in_reply_to 校验）都改：打印 `行号 + sha256[:8] + 异常类型`，
#   并把坏行计数进输出（bad_lines）。★ 与「排除要有名字，且名字要出现在输出里」同源。
BAD_LINES = []


def _note_bad_line(lineno, raw, exc, where):
    h = hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:8]
    rec = {"line": lineno, "sha8": h, "type": type(exc).__name__, "where": where}
    BAD_LINES.append(rec)
    print("[ag-chat] 坏行 line=%d sha256[:8]=%s %s: %s（%s）—— 跳过但**不静默**"
          % (lineno, h, type(exc).__name__, str(exc)[:120], where), file=sys.stderr)
    return rec


def bad_lines_report():
    return {"bad_lines": len(BAD_LINES), "bad_line_detail": BAD_LINES}


def rows():
    out = []
    try:
        with open(STORE, encoding="utf-8") as f:
            for _no, ln in enumerate(f, 1):
                raw = ln
                ln = ln.strip()
                if ln:
                    try:
                        r = json.loads(ln)
                    except Exception as e:
                        _note_bad_line(_no, raw, e, "rows()")
                        continue
                    # ★ 2026-11-29 08:45（陈方思 0659 第二席复核 ②③④）：「解析失败」≠「形状不对」——
                    #   ② `[1,2,3]` 合法 JSON 但非 dict ⇒ 旧代码在 latest() 处 AttributeError **打断整条命令**；
                    #   ③ dict 缺 chat_id ⇒ 键 None 被吞，**静默**（bad_lines=0）；
                    #   ④ chat_id 非字符串 ⇒ 静默落进别的键。
                    #   三者同族：**排除了但没名字 / 连命令都打断** ⇒ 统一走 _note_bad_line（跳过+点名，不静默）。
                    #   真 store 普查 14932 行全合规（dict + chat_id 非空 str）⇒ 本检查零存量误伤。
                    if not isinstance(r, dict):
                        _note_bad_line(_no, raw,
                            ValueError("JSON 不是对象（解析成 %s）" % type(r).__name__), "rows()")
                    elif not (isinstance(r.get("chat_id"), str) and r.get("chat_id")):
                        _note_bad_line(_no, raw,
                            ValueError("chat_id 缺失或非字符串（%r）" % (r.get("chat_id"),)), "rows()")
                    else:
                        out.append(r)
    except FileNotFoundError:
        pass
    return out


def append(rec):
    os.makedirs(os.path.dirname(STORE), exist_ok=True)
    with open(STORE, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def latest():
    """每个 chat_id 的最后一行才是真值（append-only，不做原地改）。"""
    d = {}
    for r in rows():
        d[r.get("chat_id")] = r
    return d


def get(chat_id):
    return latest().get(chat_id)


# ─────────────── 会话 id 形状（VP 2026-11-30T04:41 裁定） ───────────────
SID_FULL = re.compile(r"^session-[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
RC_SHORT_SID = 65          # ★ 新增一类：不复用 0/2/3/4/20（那些是"送达/接单/未醒/启动不了/重复"）


def sid_shape_error(to):
    """短 id ⇒ 立刻报错。

    ★ 为什么必须报错而不是"前缀解析"（VP 原话：投进死信箱比直接报错更隐蔽——发件方以为发出去了）：
      死信箱 45 条里 bad_id 23 条是同一个洞：`--to session-f601be3a`（短 id）不报错，
      有可能前缀命中一个会话（投错人），也可能什么都没命中（投进死信箱），**两种都不出声**。
    ★ 为什么不能"前缀匹配就算成功"：短 id 是**抄写残留**，不是意图；
      前缀唯一命中只说明"恰好只有一个 session- 开头是这样的"，不说明发件人想发给它。
    """
    t = str(to).strip()
    if not t.startswith("session-"):
        return None                      # 席位名/ag_id 走原解析，行为不变
    if SID_FULL.match(t):
        return None                      # 全 id：行为与改前逐字符一致
    return {"code": RC_SHORT_SID, "error": "E_SHORT_SESSION_ID",
            "message": ("会话 id 不完整：「%s」。请给全 id（session-8-4-4-4-12）。"
                        "短 id 一律拒绝：它可能前缀命中别人（投错）或什么都不命中（投进死信箱），"
                        "而两种过去都不出声。" % t)}


def sid_prefix_matches(to):
    """给报错的人一点帮助：列出以该前缀开头的真实会话（仅用于提示，绝不用于投递）。"""
    t = str(to).strip()
    if not os.path.isdir(SESSIONS):
        return []
    return sorted(d for d in os.listdir(SESSIONS) if d.startswith(t))[:5]


# ─────────────── 席位 → 会话 ───────────────
def resolve(to):
    """短名 → (seat, session_id)。

    这里**不自己再写一套解析**：座位→会话的解析早就由 seat-send.py 做（含 26 个死信箱的教训），
    直接问它，避免两套口径。
    """
    try:
        r = subprocess.run(["python3", SEAT_SEND, "--resolve", str(to)],
                           capture_output=True, text=True, timeout=60)
        sid = ""
        for tok in re.findall(r"session-[0-9a-f-]{8,}", r.stdout + r.stderr):
            sid = tok if len(tok) > len(sid) else sid
        if sid:
            # ★ 2026-11-28 陈方弦实测：他 `--to chenxiaojiu` 解析到 main(VP)，CTO(DP) 收不到，
            #   他以为"CTO 的信箱不通"。根因不在投递，而在**同席位多分身时裸名的解析结果被静默吞掉**：
            #   seat-send 已经在 stderr 打了 WARN 并给了 hint，但这里只正则挑 sid ⇒ 告警消失。
            #   兜底本身是历史包袱（VP 2026-11-26 判據：兜底会让错误看起来像成功），
            #   所以这里不改成"报错"，而是把告警原样抬到调用方可见的位置。
            warn = ""
            try:
                info = json.loads((r.stdout or "").strip().splitlines()[-1])
                if info.get("legacy_bare_name"):
                    warn = info.get("hint") or "裸名解析（legacy）"
                    info["_routing_warning"] = warn
            except Exception:
                info = {}
            RESOLVE_WARNINGS[str(to)] = warn
            # ★★ 2026-12-01T03:5x（陈方弦 §三）：seat-send 的 WARN 只在 stderr ⇒ **事后审计看不出这封投错了**。
            #   判据：**告警必须出现在"被记录的那一层"**，否则它只对当时正看着屏幕的人存在。
            #   落法：把解析全貌（不是一句 hint）记进 RESOLVE_INFO ⇒ 由 send 写进 chats.jsonl 的行。
            try:
                # ★ 只留非 None 的键：**缺字段与字段为 null 在审计里必须同义**，
                #   所以宁可不写，也不写 `"legacy_bare_name": null`（那正好是"取不到 ≠ 不存在"的坑）。
                _ri = {"sid": info.get("sid"), "clone_id": info.get("clone_id"),
                       "dsh_title": info.get("dsh_title"), "via": info.get("via")}
                _ri = {k: v for k, v in _ri.items() if v is not None}
                _ri["legacy_bare_name"] = bool(info.get("legacy_bare_name"))
                if info.get("clones_sharing_seat") is not None:
                    _ri["clones_sharing_seat"] = info.get("clones_sharing_seat")
                if info.get("hint"):
                    _ri["hint"] = info.get("hint")
                RESOLVE_INFO[str(to)] = _ri
            except Exception:
                pass
            # ★★ 2026-12-01T03:2x（VP 活体证据）：`--to chenxiaojiu` 正文抬头写「陈小九-CTO」，
            #   工具 WARN 后**照发**，按 clones.json 键序挑中 main(VP) ⇒ 我收到了本该给 DP 的信，
            #   而回执 JSON 里没有任何字段能看出这件事。
            #   判据（VP 定，我实现）：**歧义必须落在 rc 上，不能只落在 stderr**；
            #   **"默认值"与"拒发"之间没有中间态** —— WARN+照发等于把选择权交给遍历顺序。
            try:
                if int(info.get("clones_sharing_seat") or 0) >= 2 or info.get("legacy_bare_name"):
                    _amb = _seat_candidates(str(to))
                    if len(_amb) >= 2:
                        AMBIGUOUS[str(to)] = _amb
            except Exception:
                pass
            return str(to), sid
    except Exception:
        pass
    t = str(to).strip()
    if t.startswith("session-"):
        for d in sorted(os.listdir(SESSIONS)) if os.path.isdir(SESSIONS) else []:
            if d.startswith(t):
                return None, d
        return None, None
    try:
        ros = json.load(open(ROSTER, encoding="utf-8"))
    except Exception:
        ros = {}
    agents = ros.get("agents") or ros.get("roster") or []
    if isinstance(agents, dict):
        agents = [dict(v, ag=k) for k, v in agents.items()]
    for a in agents:
        names = {str(a.get("ag") or ""), str(a.get("display") or ""), str(a.get("name") or "")}
        if t in names:
            sid = a.get("session") or a.get("session_id")
            return a.get("display") or a.get("ag"), sid
    return None, None


AMBIGUOUS = {}   # to -> [候选 {clone_id, dsh_title, sid}]


def _seat_candidates(name):
    """一个裸名在 clones.json 下到底对应几个分身？≥2 就是歧义，必须拒发。"""
    try:
        d = json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
    except Exception:
        return []
    items = d.get("clones") if isinstance(d, dict) else d
    out = []
    for c in items or []:
        if not isinstance(c, dict):
            continue
        names = {str(c.get("clone_id") or ""), str(c.get("ag_id") or ""), str(c.get("seat") or "")}
        if str(name) in names:
            out.append({"clone_id": c.get("clone_id"),
                        "dsh_title": c.get("dsh_title"),
                        "sid": c.get("sid_current") or c.get("sid")})
    # 同一 clone_id 可能被 ag_id/seat 多键命中，按 clone_id 去重
    seen, uniq = set(), []
    for c in out:
        if c["clone_id"] in seen:
            continue
        seen.add(c["clone_id"])
        uniq.append(c)
    return uniq


class _ShadowDeferredSkip(Exception):
    """影子模式（--no-deliver）下 defer 信道不写摘要队列的内部信号。

    ★ 为什么用异常而不是 if/else 嵌套：那段写盘代码有 flock + OSError 分支，
      包一层 if 会把既有错误路径（E_DIGEST_QUEUE_UNWRITABLE）挤进新分支，
      而它已被判据件覆盖。用 narrow exception 保持原路径逐字不变。
    """


def exit_code_for(state, quoted, require_quote=False):
    """状态 → 退出码。`answered` 与 `state` 分开：state 只说"这一轮有没有输出"，
    `quoted=True` 才是"答了本封"（正文里带 `基于：<本 chat_id>`）。

    ★ 2026-12-02T11:0x 陈正齐（chat-20261202-110222-01fdf2）：`replied` 同时装了
      "说话"与"答我"两件事 ⇒ 发起方看 code=0 以为被回答了。四级状态塌成一级。
    处置（**默认不变，不破坏既有调用方**）：加 `answered` 字段；要严格判"答本封"的调用方
      传 `--require-quote`，此时 replied 但未引用本封 ⇒ 退出码 5（有输出未答本封）。
    """
    base = {"replied": 0, "acked_running": 2, "acked_no_reply": 2, "acked_other": 3,
            "not_acked": 3, "cannot_start": 4}.get(state, 2)
    if require_quote and base == 0 and not quoted:
        return 5
    return base


def sess_file(sid):
    return os.path.join(SESSIONS, sid, "session.v4.jsonl.zstd")


def read_events(sid):
    p = sess_file(sid)
    if not os.path.exists(p):
        return None
    try:
        raw = zstandard.ZstdDecompressor().stream_reader(open(p, "rb")).read().decode("utf-8", errors="replace")
    except Exception:
        return None
    ev = []
    for ln in raw.splitlines():
        ln = ln.strip()
        if not ln:
            continue
        try:
            ev.append(json.loads(ln))
        except Exception:
            pass
    return ev


def events_after(sid, since_ms):
    ev = read_events(sid)
    if ev is None:
        return None
    return [e for e in ev if int(e.get("time") or 0) > since_ms]


def text_of(msg):
    c = (msg or {}).get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        parts = []
        for x in c:
            if isinstance(x, dict) and x.get("type") == "text":
                parts.append(str(x.get("text") or ""))
        return "\n".join(parts)
    return ""


def probe_reply(sid, since_ms, anchor=""):
    """发送后目标会话的这一轮：有没有接单、回完没有、回了什么。

    ★★ 陈方弦 2026-11-29T13:13 §一 ②：本函数原来**只看最后一轮**的 assistant 正文 ⇒
      这个读数**双向都错**：
        误报：把"他回别人的话"当"回我"（已有 `reply_attribution` 兜）；
        漏报：**若他真的先答了我这一封、随后又写了别的，真答复被后一条挤掉，而 `state` 照样 `replied`**
              ⇒ `replied` 既不能证明他答了、也不能证明他没答。
      他给的修法是**采集时机**（turn 边界捕获 / 按 chat_id 回填），不是读数方式。
    ⇒ 本函数现在按 `anchor`（本封 chat_id）**回填**：在发送后的**全部** assistant 正文里找引用键，
      找到就用**那一条**当回复（哪怕后面还有别的），并如实报它落在哪一轮、以及"只看最后一轮会漏掉它"。
    """
    _anchor_ctx = {}
    ev = events_after(sid, since_ms)
    if ev is None:
        return {"state": "cannot_start", "why": "会话日志不存在：%s" % sess_file(sid)}
    starts = [e for e in ev if e.get("type") == "turn/start"]
    ends = [e for e in ev if e.get("type") == "turn/end"]
    msgs = [e for e in ev if e.get("type") == "assistant/message"]
    if not starts and not msgs:
        return {"state": "not_acked", "why": "发送后没有新 turn（未醒/被占/投递丢失）",
                "events": len(ev)}
    if not ends:
        return {"state": "acked_running", "why": "新 turn 已开始，尚未结束",
                "turn": (starts[0].get("data") or {}).get("turn") if starts else None}
    # 本轮的 assistant 正文（seq 落在最后一段 turn 内）
    last_end = ends[-1]
    seq_end = int(last_end.get("seq") or 0)
    turn_no = (last_end.get("data") or {}).get("turn")
    in_turn = [e for e in msgs if int(e.get("seq") or 0) <= seq_end
               and ((e.get("data") or {}).get("turn") == turn_no)]
    body = "\n\n".join(t for t in (text_of((e.get("data") or {}).get("message")) for e in in_turn) if t.strip())
    # ★ 按 chat_id 回填（见函数头 ★★）：发送后**全部**正文里找引用键
    _anchor_ctx = {"reply_source": "last_turn", "anchor_turn": None, "anchor_found": False,
                   "turns_scanned": len({(e.get("data") or {}).get("turn") for e in msgs}),
                   "missed_by_last_turn_only": False}
    if anchor:
        _key = "基于：" + str(anchor)
        _key2 = "基于:" + str(anchor)
        for e in msgs:                      # 时间序：第一条引用本封的才是"答复本封"
            _t = text_of((e.get("data") or {}).get("message"))
            if _t.strip() and (_key in _t or _key2 in _t):
                _tu = (e.get("data") or {}).get("turn")
                _anchor_ctx["anchor_found"] = True
                _anchor_ctx["anchor_turn"] = _tu
                if _tu == turn_no:
                    _anchor_ctx["reply_source"] = "anchor_in_last_turn"
                else:
                    _anchor_ctx["reply_source"] = "anchor_in_earlier_turn"
                    _anchor_ctx["missed_by_last_turn_only"] = True
                body = _t.strip()
                break
    # 2026-11-24 15:55（总裁问「chat/run 的状态完备吗」）：原实现只判「有没有正文」，
    # **不读 turn/end.reason** ⇒ 429/限额这类病因在 chat 状态里只剩一句「没有 assistant 正文」，
    # 于是拿去归因的人只能往体积/损坏上猜。这里把结束原因原文带出来。
    _end = (last_end.get("data") or {})
    _r = _end.get("reason") or {}
    _kind = _r.get("kind")
    _err = _r.get("error") or {}
    _err_msg = str(_err.get("message") or _err or "")[:200]
    _why = "" if body.strip() else "turn 结束了但这一轮没有 assistant 正文"
    if not body.strip() and _kind and _kind != "completed":
        _why = "turn/end kind=%s%s" % (_kind, ("｜" + _err_msg) if _err_msg else "")
    # ★★★ 2026-12-02T11:3x 陈正齐（chat-20261202-113237-cca2c5）实测：
    #   `reply_source=last_turn` 抓的是 **收件人会话的最后一轮**，而 chat.session 存的正是收件人会话
    #   ⇒ 收件人正在忙别的事时，抓到的**是他自己的输出**，却被当成本封的答复。
    #   他自己复算：chat-...105855-926374 的 reply 正文 = 他 turn 306 的话（不是我的 WORKFLOW 输出）。
    #   判据（他给的两问）：坏例=发件箱/他人输出当答复 ⇒ 必须不显示；好例=真的答本封 ⇒ 正常显示。
    #   本步只做**归属前置**（零破坏：不新增退出码、不改默认选项）：
    #     候选 turn 必须 (a) 在本封投递之后（events_after 已保证）且 (b) 该 turn 的**输入里含本 chat_id**
    #     —— 由 anchor 命中（正文显式引用）或该 turn 的 user 输入含 chat_id 满足。
    #     都不满足 ⇒ reply 置空 + reply_capture=no_attributable_turn（**空是诚实的"没答"，错配正文是虚假的"答了"**）。
    _attr_ok = bool(_anchor_ctx.get("anchor_found"))
    if body.strip() and not _attr_ok and anchor:
        _turns_with_key = set()
        for e in ev:
            if e.get("type") in ("user/message", "message/user", "prompt"):
                _ud = e.get("data") or {}
                _um = _ud.get("message")
                if _um is None:
                    # content 可能是 list（直接挂的片段）也可能在 message 里 —— 两种都要能读
                    _rawc = _ud.get("content")
                    _um = {"content": _rawc} if isinstance(_rawc, list) else _rawc
                _ut = text_of(_um if isinstance(_um, dict) else {"content": _um})
                if anchor and anchor in _ut:
                    _turns_with_key.add((e.get("data") or {}).get("turn"))
        if turn_no in _turns_with_key:
            _attr_ok = True
        elif not any(e.get("type") in ("user/message", "message/user", "prompt") for e in ev):
            # 合成会话/老日志没有 user 消息 ⇒ 无法归属，保留旧行为（否则判据全红，改成"没答"是另一种假）
            _attr_ok = True
    _unattributed = None
    if body.strip() and not _attr_ok:
        _unattributed = body.strip()
        body = ""
    _out = {"state": "replied" if body.strip() else "acked_no_reply",
            "turn": turn_no, "seq": [int(e.get("seq") or 0) for e in in_turn][:20],
            "reply": body.strip(), "end_kind": _kind, "end_err": _err_msg,
            "why": _why}
    _out.update(_anchor_ctx)
    _out["reply_capture"] = ("attributed" if _attr_ok else "no_attributable_turn")
    if _unattributed:
        # 误抓到的"别人的话"单独留档：便于追因，但**不许**再叫 reply
        _out["reply_unattributed"] = _unattributed[:300]
        _out["why"] = ("本封无归属答复：该会话最后一轮的输出不是对本 chat_id 的应答"
                       "（正文已置空，误抓内容见 reply_unattributed）")
    if _anchor_ctx.get("missed_by_last_turn_only"):
        # ★ 这一格就是"漏报"的现场指纹：只看最后一轮会漏、按引用键回填才看得到
        _out["capture_caveat"] = ("真答复在 turn %s，而会话末轮是 turn %s ⇒ "
                                  "只读末轮的读数会把这一封判成『未答复』"
                                  % (_anchor_ctx.get("anchor_turn"), turn_no))
    return _out


# ─────────────── 身份 ───────────────

def _sender_banner(chat_id, by):
    """发件人署名横幅 —— 为什么必须有：

    DSH 的 session/prompt 协议（@deepseek-ai/dsh-api-session-controller 的
    SessionPromptRequest schema）**只有** requestId / sessionId / mode / content[text|image|file] /
    clientTimeZone 六个字段，**没有 sender/from/ag_id 任何发件人字段**。
    也就是说网关层根本不传发件人身份，收件 AG 只看到一段裸文本，只能靠猜。

    实测事故（2026-11-26 10:22）：陈小九(DP) 问陈正秋「AutoDL 开销怎么取」，正文没署名，
    陈正秋把这当成陈正飞（CTO）发的。⇒ 身份必须在**正文里**自报，这是唯一可靠载体。
    """
    try:
        with open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8") as f:
            clones = (json.load(f).get("clones") or [])
    except Exception:
        clones = []
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    name, clone, role = by or "?", "?", "?"
    for c in clones:
        if by and c.get("seat") == by and c.get("sid_current") == sid:
            clone = c.get("clone_id") or clone
            role = (c.get("role") or "").split("（")[0].strip() or role
            name = c.get("dsh_title") or (c.get("seat") or by)
            break
        if by and c.get("seat") == by and clone == "?":
            clone = c.get("clone_id") or clone
            role = (c.get("role") or "").split("（")[0].strip() or role
            name = c.get("dsh_title") or (c.get("seat") or by)
    # ★ ④ 不可解析的发件人不得**静默**写进署名行（判据件 _test-ag-chat ③④ 两条红，2026-11-29 修）：
    #   写进 banner 的字符串必须能被 resolve() 解回来；解不回来就换成一个显眼的未登记标记，
    #   原始名字只进 stderr（人能查，但收件人不会把一个假名字当成真人）。
    resolved = (clone != "?" and name != "?")
    if not resolved:
        sys.stderr.write("[ag-chat] WARN 发件人未登记：by=%r 不在 clones.json ⇒ 署名行写未登记标记\n" % (by,))
        name, role = "⚠未登记", "?"
    # ★ ③ 署名行必须**自带一条可直接复制的回执命令**（只说"用 ag-chat.py"等于没说：
    #   收件人得自己拼参数，而参数拼错时 rc=2 会被读成"工具崩了"）。
    # ★★ 2026-11-30 17:3x 总裁（附陈方端队列截图）：「这一坨是回执还是消息啊，能否合并？」
    #   症结：抬头占**正文第一行**，而队列列表只显示首行 ⇒ 17 条正经正文（883~2858 字符）在列表里
    #   长得一模一样，人和模型都分不出是哪件事。抬头本身没错（网关不传发件人，见下），错在**位置**。
    #   ⇒ 抬头**移到最后**、压成一行；正文首行即预览。
    return ("\n\n【发件人：%s（%s·%s）｜ag=%s｜chat=%s｜回执：python3 tools/ag-chat.py send --to %s --text \"基于：%s …\"】"
            % (name, clone, role, (by if resolved else "⚠未登记"), chat_id,
               (by if resolved else "<你的 ag_id>"), chat_id))

def sender_ref(by):
    """发件人的 (clone_id, dsh_title, role)。**台账里必须能判到 clone，不只是一个 ag_id。**

    ★ 2026-12-02T11:1x 陈小九-VP（chat-20261202-111441-cf56d3）：`from` 只到 ag_id 粒度，
      chenxiaojiu 下 4 个分身（main/QWFN/DP/QWFN2）⇒ 「谁发的」在数据层不可判，
      只能靠对方自述；他因此把「陈克劳发的审计回执」误读成「陈克劳在发 STEP0 版本」。
    口径：`from` 保持 ag_id 不变（老读者零破坏），**另落 `from_clone` / `from_title` / `from_ref`**
      （from_ref 形如 `chenxiaojiu/DP`）。判不到 clone 就落 None，不猜。
    """
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    try:
        clones = (json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"),
                                 encoding="utf-8")).get("clones") or [])
    except Exception:
        return {"from_clone": None, "from_title": None, "from_role": None,
                "from_ref": ("%s/?" % by) if by else None}
    hit = None
    if sid:
        hit = next((c for c in clones if str(c.get("sid_current") or "") == sid), None)
    if hit is None and by:
        cand = [c for c in clones if c.get("seat") == by or c.get("ag_id") == by]
        hit = cand[0] if len(cand) == 1 else (cand[0] if cand else None)
    clone = (hit or {}).get("clone_id") if hit else None
    title = (hit or {}).get("dsh_title") if hit else None
    role = ((hit or {}).get("role") or "").split("（")[0].strip() or None if hit else None
    return {"from_clone": clone, "from_title": title, "from_role": role,
            "from_ref": ("%s/%s" % (by, clone)) if (by and clone) else (by or None)}


def _self_sid_clone():
    """本会话的 (session_id, clone_id)。**判"是不是我自己"必须按会话/分身判，不许按席位判。**

    ★★★ 2026-12-01T09:3x（陈方弦 P1 实测，我复现）：本分身 main 给同席位的 DP 发信
        `--to 陈小九-CTO` ⇒ rc=10 self_addressed「收件人就是自己（chenxiaojiu）」。
        根因：判据比的是 **ag_id/席位名**，而 seat 相同的分身有 4 个（main/QWFN/DP/QWFN2）。
        ⇒ **同席位分身之间的通信被闸门整个禁掉**，且双向静默：
          发件人拿到 ok:false（以为没发），收件人**确实收不到**，正文只落 self-inbox ⇒ 两边都以为对方知道。
        判据：**"是不是我自己" = 同一个会话，不是同一个席位。**
        席位只表组织归属（可以多人/多分身），会话才是投递目标。
    """
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    try:
        clones = (json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"),
                                 encoding="utf-8")).get("clones") or [])
    except Exception:
        return sid, ""
    if sid:
        for c in clones:
            if str(c.get("sid_current") or "") == sid:
                return sid, str(c.get("clone_id") or "")
        return sid, ""
    return "", ""


# ── D-1（TSK-GRV-0354）flush 侧兜底：裸 session-id 收件人 → 可解析分身名 ──────────
_LABEL_CACHE = {}
_PLACEHOLDERS = ("任何席", "all", "全部", "any")


def _label_shape_ok(label):
    """形态判据 —— 与 ag-chat-digest-flush 的 `_resolvable_to()` 逐条对齐（不另造口径）。

    摘要侧只做形态判断：`session-` 开头 / 占位符 / 含空格 / 超 32 字 ⇒ 判死信。
    这里提前按同一条筛，否则"我换了个名字"到了 30 分钟后照样被打死。
    """
    t = str(label or "").strip()
    if not t or t.startswith("session-") or t in _PLACEHOLDERS:
        return False
    return len(t) <= 32 and " " not in t


def _roundtrip(name, sid):
    """回路校验：这个名字经 seat-send 解析回来**必须就是本会话**（歧义/过期登记都会被这步拦掉）。"""
    try:
        r = subprocess.run(["python3", SEAT_SEND, "--resolve", str(name)],
                           capture_output=True, text=True, timeout=60)
    except Exception:                                                   # noqa: BLE001
        return False
    for line in reversed((r.stdout or "").strip().splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            d = json.loads(line)
        except (TypeError, ValueError):
            return False
        return bool(d.get("ok")) and str(d.get("sid") or "") == str(sid)
    return False


def _deliverable_label(sid, raw_to):
    """裸 sid 收件人 → 能解析回同一个会话的分身名（clone_id 优先，dsh_title 次之）。

    ★ 为什么要在这里做（而不是只在发送方做）：`deliver()` 修好之后，**其他发件人**
      （AG 之间的 `--to session-…`）仍会把裸 sid 写进摘要队列；而 flush 侧只做形态判断，
      裸 sid 一律 `unresolvable_to` 死信出队（台账 43 条死信里 39 条是这么来的）。
      在**入队那一刻**就换成可解析名，是唯一能覆盖全部发件人的位置。

    返回 None ⇒ 保持原名（不猜、不编名字）；这种条目仍会死信，但会被
    `dispatch-poll.py --delivery-audit` 点名为红行，不会静默消失。
    """
    if not str(raw_to or "").startswith("session-") or not sid:
        return None
    if sid in _LABEL_CACHE:
        return _LABEL_CACHE[sid]
    cands = []
    try:
        cl = json.load(open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8"))
        for c in (cl.get("clones") or []):
            if sid in (c.get("sid_current"), c.get("session_id"), c.get("sid")):
                cands.append(c.get("clone_id"))
                cands.append(c.get("dsh_title"))
    except Exception:                                                   # noqa: BLE001
        pass
    label = None
    for c in cands:
        if not _label_shape_ok(c):
            continue
        if _roundtrip(c, sid):
            label = str(c).strip()
            break
    _LABEL_CACHE[sid] = label
    return label


def _howto_line(c):
    """一行 `--to …` 提示。**降级必须自报**：无 dsh_title 时给 clone_id，并在行内写明原因。

    2026-12-01T11:4x 陈方弦实测：四条 howto 混了 dsh_title 与 clone_id 两种制式，返回体无一字段解释，
    照抄 `--to QWFN` 会成功 ⇒ 读者会误以为两种制式等价（实际只在"有 title"时等价）。
    判据：**降级是临时的，制式是永久的** —— 把降级印成制式，等于把特例升级成规律。
    """
    title = str(c.get("dsh_title") or "").strip()
    cid = str(c.get("clone_id") or "").strip()
    if title:
        return "--to %s" % title
    return "--to %s  ← 该分身无 dsh_title（数据缺失），故只能给 clone_id" % cid


def _resolve_self():
    """本会话登记分身对应的席位名（seat）。**无静默回退**：读不到就返回 None。

    2026-11-25 陈克劳独立审计（§6）：原为 `--by default="chenxiaojiu"` 硬编码
    ⇒ 任何 AG 不传 --by 都以「陈小九」名义发出。实测 chats.jsonl 1446 条里 1435 条 from=chenxiaojiu。

    **为什么不用 identity-gate 的 ag_id**（第一版修法，已废弃）：
      tools/identity-gate.py:103  load() 硬编码 open("config/agnet/chenxiaojiu.agnet.yaml")
      ⇒ 无视本会话是谁，任何 AG 跑出来的 ag_id 都是 chenxiaojiu。
      拿它当归一化身份 = 冒名换个马甲。
    所以这里直接读 clones.json：DSH_SESSION_ID → sid_current → seat
    （30 个 clone 的 seat 字段都是齐的，而 ag_id 字段全为 None）。
    identity-gate 那处硬编码是另一个洞，已单独记录，不在本工具里绕过掩盖。
    """
    try:
        with open(os.path.join(ROOT, "config", "agnet", "clones.json"), encoding="utf-8") as f:
            clones = (json.load(f).get("clones") or [])
    except Exception:
        return None
    sid = os.environ.get("DSH_SESSION_ID", "").strip()
    if not sid:                      # 兜底：仅借 identity-gate 拿 sid，不取它的 ag_id
        try:
            r = subprocess.run(["python3", os.path.join(ROOT, "tools", "identity-gate.py"), "--json"],
                               capture_output=True, text=True, timeout=30)
            if r.returncode == 0:
                sid = (json.loads(r.stdout).get("session_id") or "").strip()
        except Exception:
            sid = ""
    if not sid:
        return None
    for c in clones:
        if c.get("sid_current") == sid or c.get("session_id") == sid:
            return (c.get("seat") or "").strip() or None
    return None


# ─────────────── 动作 ───────────────
def cmd_send(a):

    # ★ 2026-12-08：陈方思指出——回执正文走 chat 不落仓库文件，lint 覆盖不到。
    #   这里给出关：发送前就地扫正文（复用同一个扫描器，避免两份判据漂移）。
    if getattr(a, "check_claims", False):
        try:
            import importlib.util as _ilu
            _spec = _ilu.spec_from_file_location(
                "claim_lint", os.path.join(os.path.dirname(os.path.abspath(__file__)), "claim-strength-lint.py"))
            _m = _ilu.module_from_spec(_spec); _spec.loader.exec_module(_m)
            _r = _m.scan_text(a.text)
            _red, _warn = _r["flagged"], _r["warned"]
            if _red or _warn:
                sys.stderr.write("[claims] 结论缺分母 红=%d 黄=%d\n" % (len(_red), len(_warn)))
                for _x in (_red + _warn)[:6]:
                    sys.stderr.write("  - %s ← %s\n" % (_x["text"][:70], _x.get("why", "无任何分母")))
            try:
                import json as _json, time as _time
                _audit = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                      "reports", "agchat-claims.jsonl")
                os.makedirs(os.path.dirname(_audit), exist_ok=True)
                with open(_audit, "a", encoding="utf-8") as _f:
                    _f.write(_json.dumps({
                        "ts": _time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                        "to": getattr(a, "to", None), "by": getattr(a, "by", None),
                        "red": len(_red), "warn": len(_warn),
                        "action": ("force" if (_red and getattr(a, "force_claims", False))
                                   else ("block" if _red else "pass")),
                        "sample": [x["text"][:60] for x in (_red + _warn)[:3]],
                    }, ensure_ascii=False) + "\n")
            except Exception:
                pass
            if _red and not getattr(a, "force_claims", False):
                sys.stderr.write("[claims] 红档拒发（补分母/n=/CI/p 后重发，或 --force-claims 留痕硬发）\n")
                raise SystemExit(2)
        except SystemExit:
            raise
        except Exception as _e:
            sys.stderr.write("[claims] 检查器不可用（不阻断发送）: %s\n" % str(_e)[:80])


    # ★★ 2026-11-30T23:0x（总裁第三次追问「为何还在发」）：**这个标签是我自己加的**。
    #   每个 --kind receipt 都被我自动写成「【回执·无需动作】」——于是"无需动作"四个字
    #   变成了所有回执的默认抬头，收件人每看一眼都以为“这封没事/却在花一轮”。
    #   判据：**标签只能说事由，不能替发件人下结论**（"无需动作"是结论）。
    #   ⇒ receipt 默认写成【回执】；只有发件人**显式** --kind noop 才写「无需动作」，且真的不投。
    # ★★ 2026-11-30T22:4x（陈方弦 §一~§三，陈正齐与他两个信源独立各撞一次）：
    #   **不写 --kind ⇒ 我替他声明了「回执」** —— 而"回执"本身就是内容判断（暗示不必动作），
    #   下游会照它处置：不催、不排。实测两次：陈正齐"0806 不通过 + 一条要裁"、
    #   陈方弦 3,087 字六节六待办，都被冠成「回执…」。
    #   判据：**没声明的来意，不许由信道代填有语义倾向的值**；要填就填"我不知道"。
    #   ⇒ 缺省 label = 【未声明来意】，落库 kind="undeclared"（机器可查，不伪装成 receipt）。
    _KIND_LABEL = {"receipt": "【回执】", "ask": "【请示·需你裁】", "alert": "【告警·可删】",
                   "noop": "【回执·无需动作】", "undeclared": "【未声明来意】"}
    # 缺省也要写抬头，但写的是"未声明来意"，不是替他选一个类别
    _kid = getattr(a, "kind", None) or "undeclared"
    _txt = a.text or ""
    if not _txt.lstrip().startswith("【"):
        a.text = _KIND_LABEL[_kid] + _txt
    if getattr(a, "task", None):
        try:
            import importlib.util as _iu3
            _sp3 = _iu3.spec_from_file_location("_rf3", os.path.join(os.path.dirname(os.path.abspath(__file__)), "receipt-footer.py"))
            _rf3 = _iu3.module_from_spec(_sp3); _sp3.loader.exec_module(_rf3)
            a.text = _rf3.with_footer(a.text, a.task, origin="", ag=None)
        except Exception as _e:                                 # noqa: BLE001
            print(json.dumps({"ok": False, "code": 4, "error": "receipt_footer_failed",
                              "message": str(_e)[:200]}, ensure_ascii=False))
            return 4
    if not a.by:
        a.by = _resolve_self()
        if not a.by:
            print(json.dumps({"ok": False, "code": 4, "error": "cannot_start",
                              "message": "解析不到本会话身份（identity-gate 未登记本会话）⇒ 拒绝发送。"
                                         "不猜默认值：猜错等于冒名。先跑 tools/whoami.py --register <clone_id>"},
                             ensure_ascii=False))
            return 4
    _shape = sid_shape_error(a.to)
    if _shape:
        _mv = sid_prefix_matches(a.to)
        _shape["hint"] = ("形如 " + _mv[0]) if _mv else "仓里没有以该前缀开头的会话"
        _shape["prefix_matches"] = _mv
        _shape["delivered"] = False
        _shape["note"] = "未写入 chats.jsonl，也未进死信箱 —— 参数错归调用方（rc=65）"
        print(json.dumps(_shape, ensure_ascii=False))
        return RC_SHORT_SID
    seat, sid = resolve(a.to)
    if not sid:
        print(json.dumps({"ok": False, "code": 4, "error": "cannot_start",
                          "message": "解析不到会话：%s（席位名/ag_id/session 前缀都不匹配）" % a.to},
                         ensure_ascii=False))
        return 4
    # ★ 陈方瑟 2026-11-29T04:24 那封的现场：`chat-20261129-042410-f8e2bc` 的 `text` 是 **''**，
    #   队列里只有横幅（sent_head）——于是对方**为一个空正文开了一轮 turn**：token 花了，正文是零。
    #   ⇒ 空正文不许发（`E_EMPTY_TEXT`, rc=64）：唤醒是有成本的，不能因为"投递成功"就算发出了一句话。
    if not (a.text or "").strip():
        print(json.dumps({"ok": False, "code": 64, "error": "E_EMPTY_TEXT",
                          "message": "正文为空（只有空白）⇒ 不发：空正文会唤醒对方一整轮 turn，"
                                     "而对方读到的只有横幅。请写正文，或用 --no-stamp 传完整内容。"},
                         ensure_ascii=False))
        return 64
    # ★★ 2026-11-30 18:5x 总裁第四次贴「1 条摘要」后查出来的：这些回执投进的**是我自己的会话**
    #   （to=陈小九-CTO，由陈方弦发）⇒ 出现在他和我的对话里，每条占我一整轮。
    #   其中有一部分是**我自己发给自己的**（to=chenxiaojiu）：那是纯噪声——我发出去的话我自己知道，
    #   再注回自己的会话只是让上下文多一份副本。
    #   ⇒ 自己发给自己：不投递，只落 self-inbox（可查、可复盘），rc=10。
    #   ★★★ 2026-12-01T09:4x 更正（陈方弦 P1）：这里原写「rc=10（幂等语义：已经有这条了）」——
    #     **那是错的**：rc=10 = "我没发（收件人就是自己）"，rc=20 = "已经发过同内容了（去重）"。
    #     一个 rc 承载两种相反含义，正是今晚"一个格子塞两件事"的第 N 例，这次它直接吞了消息。
    #     rc 码表（send）：0 replied｜2 acked/deferred｜3 not_acked｜4 cannot_start｜10 self_addressed｜
    #       12 noop_skipped｜13 E_AMBIGUOUS_SEAT｜14 E_DELIVERY_REQUIRED｜20 duplicate｜
    #       64 E_EMPTY_TEXT｜65 E_SHORT_SESSION_ID
    # ★★★ 2026-11-30T19:1x **P0 自伤**（陈方弦 19:09 / 陈方贤 19:12 两份急停回执抓到）：
    #   上一版写成 `_SELF_ALIASES.get(a) == _SELF_ALIASES.get(b)` —— 两个**都不在别名表**的席位
    #   会双双取到 None，于是 `None == None` 成立 ⇒ **任何跨席消息都被判成自投递，静默吞进 self-inbox**，
    #   还返回 rc=10（看起来像"幂等成功"）。实测 19:07~19:13 吞掉 6 条真实跨席消息。
    #   根因是**用"查表结果相等"代替"身份相等"**：表里没有 ≠ 两者相同。
    #   修法：比较**归一化后的身份字符串**（查不到就用自己的名字），任一为空则不判自投递；
    #        并且**只有两边都归一化成功**才比较 —— 永远不再出现 None == None。
    def _norm(x):
        x = (x or "").strip()
        if not x:
            return ""
        return _SELF_ALIASES.get(x) or _SELF_ALIASES.get(x.lower()) or x.lower()

    # ★★ 2026-12-01T09:3x：判据从「席位名相等」改为「**会话/分身相等**」（陈方弦 P1）。
    #   旧判据的失效形态：main 与 DP 同属 chenxiaojiu 席位 ⇒ 一律判"发给自己" ⇒ 同席位分身互相发不出信。
    #   新判据顺序：
    #     ① 目标会话 == 本会话 ⇒ 真·自己（rc=10，只落 self-inbox）
    #     ② 目标会话 != 本会话 ⇒ **不是自己**（即使席位相同也照发，并在回执里标 same_seat_cross_clone）
    #     ③ 两侧会话都拿不到 ⇒ 退到分身级比较（clone_id）；仍拿不到 ⇒ **不判自己**（宁可不拦，不许吞信）
    _my_sid, _my_clone = _self_sid_clone()
    _ri_t = RESOLVE_INFO.get(str(a.to)) or {}
    _tgt_sid = str(_ri_t.get("sid") or sid or "")
    _tgt_clone = str(_ri_t.get("clone_id") or "")
    _is_self = False
    _self_why = ""
    if _my_sid and _tgt_sid and _my_sid == _tgt_sid:
        _is_self, _self_why = True, "同一会话（%s）" % _my_sid
    elif _my_sid and _tgt_sid:
        _is_self, _self_why = False, "不同会话（本 %s / 目标 %s）" % (_my_sid, _tgt_sid)
    elif _my_clone and _tgt_clone:
        _is_self = (_my_clone == _tgt_clone)
        _self_why = "按分身判定（%s vs %s）" % (_my_clone, _tgt_clone)
    else:
        _is_self, _self_why = False, "会话/分身均不可得 ⇒ **不判自投递**（宁可发出去，不许吞信）"
    _self_id, _to_id = _norm(a.by), _norm(seat or a.to)
    if _is_self:
        # ★★ 2026-12-01T03:0x（VP 查证：self-inbox 72 行里"同一个我"有 3 种写法）
        #   `chenxiaojiu`(席位名 36) / `陈小九-CTO`(分身别名 30) / `session-f601be3a…`(会话 id 1)
        #   ⇒ 按任一种归集都会漏掉另一种；而席位名**指向 4 个分身**，没有分身级路由规则。
        #   判据：**席位名不是投递目标的全集**。落行时必须把「他是按什么指我」写清楚：
        #     target_kind ∈ {seat, alias, session_id} ｜ target_id = 解析后的规范身份
        #   seat 行**不自动归属任何分身**（须席位级 owner 或显式 --include-seat），否则就是越权。
        _raw_to = str(a.to or "")
        if _raw_to.startswith("session-"):
            _tkind, _tid = "session_id", _raw_to
        elif _raw_to.lower() in _SELF_ALIASES or _raw_to in _SELF_ALIASES:
            _tkind, _tid = "alias", (_SELF_ALIASES.get(_raw_to) or _SELF_ALIASES.get(_raw_to.lower()) or _raw_to)
        else:
            _tkind, _tid = "seat", _raw_to
        _srow = {"chat_id": None, "ts": ts(), "by": a.by, "to": a.to,
                 "target_kind": _tkind, "target_id": _tid,
                 "text": a.text, "why": "self-addressed：不注入自己会话，落 self-inbox",
                 # ★ 判"自己"的依据必须落盘，否则日后无法复核是不是误判（陈方弦 P1 时这条缺失）
                 "self_why": _self_why, "my_sid": _my_sid or None,
                 "my_clone": _my_clone or None, "target_sid": _tgt_sid or None,
                 "target_clone": _tgt_clone or None}
        try:
            with open(os.path.join(ROOT, "data", "dispatch", "self-inbox.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(_srow, ensure_ascii=False) + "\n")
        except OSError:
            pass
        print(json.dumps({"ok": False, "code": 10, "error": "self_addressed",
                          "message": "收件人就是**同一个会话**（%s；依据：%s）⇒ 不注入自己的会话，"
                                     "正文已落 data/dispatch/self-inbox.jsonl。"
                                     "★ 若你要发给同席位的**别的分身**，请用 dsh_title 或会话 id —— "
                                     "那是不同会话，会正常投递。" % (_to_id, _self_why),
                          "self_why": _self_why, "my_sid": _my_sid or None,
                          "target_sid": _tgt_sid or None},
                         ensure_ascii=False))
        return 10
    # ★★ 2026-12-01T03:2x（VP 活体证据：chat-20261201-003900-f12fe0｜顺序：先判"发给自己"，再判"名字歧义"）
    #   裸席位名 `chenxiaojiu` ⇒ 4 个分身；工具 WARN 后照发，按 clones.json 键序挑中 main
    #   ⇒ **本该给 DP 的信投给了 VP，而回执 JSON 里没有一个字段能看出这件事**。
    #   判据：**歧义必须落在 rc 上**（stderr 的 WARN 不影响 rc 与返回体 = 等于没发生）；
    #        **"默认值"与"拒发"之间没有中间态** —— WARN+照发 = 把选择权交给遍历顺序。
    #   ⇒ 歧义一律**拒发**，并把候选（clone_id / dsh_title / sid）印给发件人自己选。
    if str(a.to) in AMBIGUOUS:
        cands = AMBIGUOUS[str(a.to)]
        print(json.dumps({
            "ok": False, "code": 13, "error": "E_AMBIGUOUS_SEAT", "to": a.to,
            "message": "收件人 %s 在该席位下有 %d 个分身 ⇒ **不发**。我不知道该给谁，"
                       "不能替你选（按 clones.json 键序挑一个 = 把选择权交给遍历顺序）。"
                       "请改用 dsh_title 或会话 id：" % (str(a.to), len(cands)),
            "candidates": cands,
            # ★★★ 2026-12-01T11:4x（陈方弦实测：howto 四条混两种命名制式且不自报）
            #   现象：candidates 里 QWFN 的 dsh_title 为 null ⇒ howto 给的是 clone_id，其余三条给 dsh_title，
            #        而返回体**没有任何字段说明为什么这一条不一样**。
            #   危害（他说得对）：`--to QWFN` 会成功 ⇒ 发件人会得出「dsh_title 与 clone_id 等价」，
            #   而两者**只在有 title 时才等价**；等他下次遇到有 title 的席位改用 clone_id 才撞上不一致，
            #   而那时他已把这次的成功当成已证明的事实。
            #   判据（采纳）：**降级必须自报** —— 因数据缺失而换制式，必须在该项旁边写出原因，
            #   否则读者会把"降级"读成"制式本身"（降级是临时的，制式是永久的）。
            #   落地：howto 仍为字符串数组（兼容），但降级项**行内带 ← 说明**；
            #        另加 howto_naming 给出每项 {value, kind, degraded, why} 供机读。
            "howto": [_howto_line(c) for c in cands],
            "howto_naming": [{"value": (c.get("dsh_title") or c.get("clone_id")),
                              "kind": ("dsh_title" if c.get("dsh_title") else "clone_id"),
                              "degraded": (not c.get("dsh_title")),
                              "why": ("" if c.get("dsh_title")
                                      else "该分身无 dsh_title（数据缺失）⇒ 只能给 clone_id")}
                             for c in cands]},
            ensure_ascii=False, indent=1 if a.pretty else None))
        return 13
    # ★★★ 2026-12-01T04:05 TSK-DEL-0873（落地总裁裁 **TSK-DEC-0791 = A**，
    #   decision at 2026-11-30T15:52:19，裁定内指定执行人 = 陈方弦）：
    #   发送前扫 C0 控制字节（0x00-0x08、0x0B、0x0C、0x0E-0x1F）⇒ 命中就
    #   **warn（字节位置 + 0xNN）+ 把该字节替换成可读字面再发**，
    #   **不拒发、不新增 rc、不改变任何既有失败语义**（这是一条兜底，不是门禁）。
    #   为什么替换而不拒发：C0 是**不可见**的，拒发只会让发件人反复重试同一段文字；
    #   而"报了"与"改了"是两件事 —— 只要 warn 不替换，收件人读到的仍是错的字节，
    #   而工具会显得"已经处理过了"。承重点在**替换那一步**（AC② 的变异负控专测这一点）。
    #   ★ 正则必须用 r"..."：裸 "\x08" 在普通字符串里是**真字节 0x08**，会静默吃掉它前面那个字符
    #     （本席 2026-11-30 实测栽过；同理 r"\b" 与 "\b" 不是一个东西）。
    #   ★ 告警**同时**落 stderr、台账行（c0_fixed）与返回体 —— 只落 stderr 的告警
    #     在"事后审计"视角下与"没发生"完全同形（本席 2026-12-01 实测：routing_warning 全空，
    #     一封投错对象的信在台账上查不出来）。
    _C0_RE = r"[\x00-\x08\x0b\x0c\x0e-\x1f]"
    _c0_hits = [(m.start(), ord(m.group())) for m in re.finditer(_C0_RE, a.text or "")]
    if _c0_hits:
        a.text = re.sub(_C0_RE, lambda m: "\\x%02x" % ord(m.group()), a.text)
        _c0_note = ["pos=%d 0x%02x" % (p, b) for p, b in _c0_hits[:20]]
        if len(_c0_hits) > 20:
            _c0_note.append("…共 %d 处" % len(_c0_hits))
        sys.stderr.write("[ag-chat] WARN C0 控制字节 %d 处 ⇒ 已替换为可读字面后照发（不拒发）：%s\n"
                         % (len(_c0_hits), ", ".join(_c0_note)))
    h = hashlib.sha256(("%s|%s" % (sid, a.text.strip())).encode("utf-8")).hexdigest()[:16]
    now = time.time()
    for r in latest().values():
        _win = ASK_DEDUP_SEC if (getattr(a, "kind", None) == "ask") else DEDUP_WINDOW_SEC
        if r.get("hash") == h and (now - float(r.get("sent_ts") or 0)) < _win:
            print(json.dumps({"ok": False, "code": 20, "error": "duplicate_chat",
                              "chat_id": r.get("chat_id"),
                              "message": "%d 秒内同会话同文本已发过（chat_id=%s），不重发；"
                                         "请示类窗口=24h（重复提问会让对方只回『答复不变』，白烧一轮）"
                                         % (_win, r.get("chat_id"))}, ensure_ascii=False))
            return 20
    chat_id = "chat-%s-%s" % (time.strftime("%Y%m%d-%H%M%S"), h[:6])
    sent_ms = int(time.time() * 1000)
    send_rc = None
    # 正文在前、署名后置（见 _sender_banner 注释：首行即预览，别让抬头把 17 条正文压成同一行）
    body = a.text if getattr(a, "no_stamp", False) else (a.text + _sender_banner(chat_id, a.by))
    # ★ 回执默认延后（TSK-DEC-0760）：落摘要队列，不唤醒对方
    # ★ 2026-11-30 16:1x 总裁令：**默认合并，显式声明不合并**。
    #   理由（总裁原话）：不合并的意义在及时处理 ⇒ 那就必须有 QoS 与插队，否则排队只剩延迟。
    #   ⇒ 三档：p0 直投并插队（裁决/故障）｜p1 积压≥3 即先投｜p2 常规合并（默认）
    # 缺省不再冒充 receipt：落库写 undeclared，但 QoS/合并行为按普通回执处理（不改变流量）
    _kind = getattr(a, "kind", None) or "undeclared"
    _prio = getattr(a, "prio", None) or _detect_prio(a.text)
    _dlv = getattr(a, "delivery", None)
    if _dlv is None:
        # ★ 唯一允许的"缺省"：**显式环境声明**（自测夹具/编排器在进程级声明一次）。
        #   它不是"工具替你猜"，而是"调用方在环境里写了意图" —— 与静默默认的区别是：
        #   它在进程环境里可审计（ps eww / systemd unit 都能看到）。
        _env_dlv = (os.environ.get("AG_CHAT_DELIVERY") or "").strip().lower()
        if _env_dlv in ("direct", "defer"):
            _dlv = _env_dlv
    if _dlv is None and getattr(a, "no_defer", False):
        _dlv = "direct"          # 兼容别名：旧脚本写 --no-defer 视为 direct
    if _dlv is None:
        print(json.dumps({"ok": False, "code": 14, "error": "E_DELIVERY_REQUIRED",
                          "to": a.to,
                          "message": "缺 --delivery：请显式声明 direct（立即投·会打断对方一轮）"
                                     "或 defer（进摘要队列·30 分钟合并投）。**不发**："
                                     "系统看不出这封信该不该打断对方，不会替你猜一个方向。",
                          "would_be": {"kind": _kind, "prio": _prio,
                                       "if_defer": _kind in ("receipt", "undeclared") and _prio != "p0"}},
                         ensure_ascii=False, indent=1 if a.pretty else None))
        return 14
    _deferred = (_dlv == "defer")
    # ★★ 2026-12-01T04:0x（陈方弦 §六 + VP 复算的三个事实）
    #   实测：我的两条 P0 探针（d547f7 / 08cb6c）台账键集合里**根本没有** no_defer/prio/priority/send_args
    #   ⇒ `[P0]` 只写在正文，系统读的是字段 ⇒ `_deferred` 必然成立 ⇒ 探针测的是"我写得像不像 P0"。
    #   判据三条（VP 定，我实现）：
    #     ① **`row.get(k)` 把"键不存在"与"值为 null"折叠成同一个 None** ⇒ 验收必须 `k in row`
    #     ② **快照写入时刻必须早于被它解释的那个状态** —— deferred 发生在投递阶段，
    #        快照若在投递后写，**被 defer 的那几行反而没有快照**，"为什么被 defer"永远查不出来
    #     ③ `state` 在同一 sent_at 下可同时取 deferred/replied ⇒ 它已是**流水标签**，不是状态
    #   ⇒ 落 `chat_intent` 行（投递前），带 send_args 全量快照 + deferred 计算过程
    _send_args = {"kind": _kind,
                  "prio": _prio,
                  "prio_explicit": bool(getattr(a, "prio", None)),
                  "prio_from_text": (not bool(getattr(a, "prio", None))),
                  "no_defer": bool(getattr(a, "no_defer", False)),
                  "no_stamp": bool(getattr(a, "no_stamp", False)),
                  "no_deliver": bool(getattr(a, "no_deliver", False) or os.environ.get("AG_CHAT_NO_DELIVER"))}
    _why_deferred = ""
    if _deferred:
        _why_deferred = ("kind=%s 且 prio=%s（%s）且 no_defer=%s ⇒ 走摘要合并"
                         % (_kind, _prio, "显式" if getattr(a, "prio", None) else "正文推断",
                            _send_args["no_defer"]))
    _irow = {"chat_id": chat_id, "type": "chat_intent", "ts": ts(), "to": seat or a.to,
             "session": sid, "from": a.by, **sender_ref(a.by), "send_args": _send_args,
             "deferred_decided": bool(_deferred), "deferred_reason": _why_deferred,
             "text_len": len(a.text or ""), "text_sha8": h[:8]}
    if RESOLVE_INFO.get(str(a.to)):
        _irow["routing"] = RESOLVE_INFO[str(a.to)]
    append(_irow)      # ← 投递之前落盘（判据②）
    # ★ 空转件在**入口**就拦（不区分是否 --no-defer / p0）：发件人自报"无需动作"且正文确为空
    if _kind == "noop":
        _nrow = {"chat_id": chat_id, "ts": ts(), "to": seat or a.to, "by": a.by,
                 "text": a.text, "sent_at": ts(), "state": "noop_skipped",
                 "type": "chat", "why": "自报空转（无需动作）且正文为空 ⇒ 不投递、不唤醒"}
        append(_nrow)
        print(json.dumps({"ok": True, "code": 12, "chat_id": chat_id, "to": seat or a.to,
                          "state": "noop_skipped", "decision": "skipped", "delivered": False,
                          "why": "发件人显式 --kind noop ⇒ 不投递、不唤醒；有实质内容请用默认 --kind receipt"},
                         ensure_ascii=False, indent=1 if a.pretty else None))
        return 12
    # 反复投递抑制（cost-opt-3h 维护）：命中且不是 p0/ask/显式不合并 ⇒ 强制合并，不额外唤醒
    _sup = None
    if not _deferred and _prio != "p0" and _kind != "ask":
        _sup = _suppressed(a.to, a.text)
        if _sup is not None:
            _deferred = True
            sys.stderr.write("[ag-chat] 反复投递抑制生效：to=%s prefix=%r（24h %s 次，见 repeat-suppress.json）"
                             "⇒ 转合并队列，不单独唤醒\n" % (a.to, _sup.get("prefix"), _sup.get("count")))
    if _deferred:
        # ★★ 2026-12-05 06:3x（第 62 笔 · 影子模式只关了半边门）：`--no-deliver` 只作用在**同步信道**，
        #   走 defer 时它被绕过 —— 原实现先写 DIGEST 再判 no_deliver（判在 else 分支里），
        #   于是"不投"变成了"**30 分钟后由 digest 批处理真投出去**"。
        #   实证（TSK-DEL-0441 每 ~30min 一封、连投两天）：夹具运行 `nd=1` + 夹具队列
        #     src=exe=… BASE=/home/cx/dptest ledger=生产台账 queue=/tmp/ft-sched-*/queue.jsonl nd=1
        #   三道守卫（夹具拦截 / 影子拦截 / 账投分裂）**都因为 nd=1 或夹具队列被跳过**，
        #   而它照样把信投进了生产信箱 —— 差别只在"投递被推迟了 30 分钟"。
        #   口径：**`--no-deliver` 的语义是「这一进程不产生任何外发」，跨信道一致**；
        #   影子模式下 defer 也不许入队，且必须自报 `queued=False`（否则读者以为排上了）。
        _nd_d = bool(getattr(a, "no_deliver", False) or os.environ.get("AG_CHAT_NO_DELIVER"))
        # ★★ D-1（TSK-GRV-0354）：**入队就要换成可解析收件人**，否则 30 分钟后必死信。
        #   flush 的 `_resolvable_to()` 拒收任何 `session-` 开头的 to ⇒ 裸 sid 一律
        #   `skipped=unresolvable_to` 出队、永不投递（台账实测 43/212）。
        #   换成能**回环解析回同一会话**的分身名（clone_id 优先），原名留在 to_raw 可追溯；
        #   换不出来（未登记/歧义）就原样保留 —— 宁可留一条可见的死信，也不编一个投错地址。
        _lbl = _deliverable_label(sid, a.to)
        _row = {"chat_id": chat_id, "to": (_lbl or a.to), "seat": seat, "session": sid, "by": a.by,
                "text": a.text, "sent_head": body[:160], "hash": h,
                "sent_at": ts(), "sent_ts": now, "state": "deferred", "type": "receipt_deferred"}
        if _lbl and _lbl != a.to:
            _row["to_raw"] = a.to
            _row["to_resolution"] = "sid→分身名（clone_id/dsh_title，回路校验通过）"
        if _sup is not None:
            _row["suppressed_by"] = "repeat-suppress"
            _row["suppress_prefix"] = _sup.get("prefix")
        if _nd_d:
            a._no_deliver = True
        try:
            if _nd_d:
                raise _ShadowDeferredSkip()      # 影子模式：连摘要队列也不写（见上）
            os.makedirs(os.path.dirname(DIGEST), exist_ok=True)
            # flock：与 flush 抢同一份队列时会读到半行
            import fcntl
            with open(DIGEST, "a", encoding="utf-8") as _df:
                fcntl.flock(_df.fileno(), fcntl.LOCK_EX)
                _df.write(json.dumps(_row, ensure_ascii=False) + "\n")
                _df.flush()
                fcntl.flock(_df.fileno(), fcntl.LOCK_UN)
        except _ShadowDeferredSkip:
            pass
        except OSError as _e:
            print(json.dumps({"ok": False, "code": 3, "error": "E_DIGEST_QUEUE_UNWRITABLE",
                              "message": "摘要队列写不进（回执没有丢，但也还没投）：%s" % _e},
                             ensure_ascii=False))
            return 3
        send_rc = None
    else:
        if getattr(a, "no_deliver", False) or os.environ.get("AG_CHAT_NO_DELIVER"):
            send_rc = None
            a._no_deliver = True       # 决策已定，投递被显式抑制（不是失败，也不是送达）
        elif os.environ.get("AG_CHAT_STUB_SEND"):
            # 判据件专用：**不真投**（自测反复跑会把探针打给同事，实测已给陈方弦制造过噪声）。
            # 只验证"决策"（deferred/prio/state 计算），不产生真实投递。
            send_rc = 0
            a._stubbed = True          # 桩投递：state 记 "stubbed"（不冒充 not_acked/replied）
        else:
            try:                               # 投递走既有唯一入口 seat-send（有 0/3/4/5 语义，别另造）
                sr = subprocess.run(["python3", SEAT_SEND, "--to", a.to, "--text", body, "--wait", "0"],
                                    capture_output=True, text=True, timeout=120)
                send_rc = sr.returncode
            except Exception:
                send_rc = -1
    # 2026-11-26 15:10（陈方弦 14:58 §三 实测）：`in_reply_to` **从来不是字段**（0/5100 行），
    # 只作为正文第一行存在（4.8% 覆盖率、70 个被回复 chat、1 条悬空）
    # ⇒ "谁回了谁"不是关系，是一条作文；任何回执/对话覆盖率统计都只能靠人肉读文本对齐。
    # 修：**同时**落成字段（additive，老读者不受影响），并校验被引 chat_id 是否存在。
    _ir = None
    _m = re.search(r"in_reply_to=(chat-[\w-]+)", a.text or "")
    if _m:
        _ir = _m.group(1)
        _known = set()
        try:
            for _no, _raw in enumerate(open(STORE, encoding="utf-8"), 1):
                _ln = _raw.strip()
                if not _ln:
                    continue
                try:
                    _d = json.loads(_ln)
                except Exception as _e:
                    _note_bad_line(_no, _raw, _e, "in_reply_to 校验")
                    continue
                if _d.get("chat_id"):
                    _known.add(_d["chat_id"])
        except Exception:
            _known = set()
        if _known and _ir not in _known:
            print(json.dumps({"ok": False, "code": 3, "error": "E_REPLY_TARGET_MISSING",
                              "message": "in_reply_to 指向的 chat_id 不存在：%s（悬空引用会让回执链路凭空断掉）" % _ir,
                              "chat_id": chat_id}, ensure_ascii=False))
            return 3
    rec = {"chat_id": chat_id, "from": a.by, **sender_ref(a.by), "to": seat or a.to, "session": sid, "send_rc": send_rc,
           "text": a.text,
           # 实际投递正文的头 160 字（带横幅）：台账可核"到底发了什么"，不靠期望值
           "sent_head": body[:160], "stamped": not getattr(a, "no_stamp", False), "hash": h, "sent_at": ts(), "sent_ts": now, "sent_ms": sent_ms,
           # ★ 状态必须自报"延后"：写 state="sent" 会让下游以为对方已收到（那是假送达）
           "state": ("deferred" if _deferred else "sent"), "type": "chat",
           # 参数快照在终行再写一次：老读者按 chat_id 最后一行取真值，`chat_intent` 行只是"更早的证据"
           "send_args": _send_args, "deferred_reason": _why_deferred,
           # ★ delivered_real：只有真的调了 seat-send 且 rc==0 才是 True。
           #   deferred / no_deliver / stub 一律 False —— "没投"不能长得像"投了"
           "delivered_real": bool(send_rc == 0 and not getattr(a, "_no_deliver", False)
                                 and not getattr(a, "_stubbed", False))}
    # ★ 来意声明落库：`--kind` 的标签既写进正文首行（给人看），也落这一格（给机器看）。
    #   只写正文不落字段 ⇒ 下游还得正则解析首行；只落字段不写正文 ⇒ 收件人在会话里看不到。
    #   两者都要，且**同一次观测**（同一个 a.kind）。
    # ★ 缺省也要落库：以前只在显式给 --kind 时才写这一格 ⇒ 缺省件在台账里"没有来意"，
    #   下游只能靠首行猜（而首行是老版自动加的「回执·无需动作」）。
    #   现写 `undeclared` —— 机器可查"发件人没声明"，不伪装成 receipt。
    rec["kind"] = getattr(a, "kind", None) or "undeclared"
    # ★ TSK-DEL-0873：C0 替换**必须落台账**，否则它只在当轮 stderr 里出现过一次 ——
    #   事后审计（没看着屏幕的人）无法判断"这封信的正文被改过没有、改了什么"。
    if _c0_hits:
        rec["c0_fixed"] = {"count": len(_c0_hits),
                           "how": "替换为可读字面 \\xNN 后照发（总裁裁 TSK-DEC-0791=A：不拒发）",
                           "hits": ["pos=%d 0x%02x" % (p, b) for p, b in _c0_hits[:20]]}
    # ★ 收件人解析全貌随行落台账：事后可判「这封投给了谁、是不是裸名挑出来的」。
    #   没有这一格，`routing_warning` 为空也说明不了"没歧义"——只能说明"没记"。
    _ri = RESOLVE_INFO.get(str(a.to))
    if _ri:
        rec["routing"] = _ri
        _ri["ambiguous_by_bare_name"] = bool(
            _ri.get("legacy_bare_name") or int(_ri.get("clones_sharing_seat") or 0) >= 2)
    if _ir:
        rec["in_reply_to"] = _ir      # 字段化：可查询、可校验存在性、可算覆盖率
    append(rec)
    if _deferred:
        # ★ 延后态**不进等回复循环**：对方根本没被唤醒，等下去只会空转到超时，
        #   然后把"没醒"记成 not_acked —— 那是**把设计当故障**。
        if _nd_d:
            out = {"ok": False, "code": 2, "chat_id": chat_id, "to": seat or a.to, "session": sid,
                   "state": "no_deliver", "deferred": True, "decision": "deferred", "queued": False,
                   "delivered": False,
                   "why": ("--no-deliver：defer 信道**也不入队**。"
                           "（否则摘要批处理会在 30 分钟后把它真投出去 —— 影子模式只关半边门，实测漏洞）"),
                   "digest_queue": None, "digest_to": _row.get("to"), "digest_to_raw": _row.get("to_raw"),
                   "same_observation": True,
                   "note": "code=2 = 已受理·未投也**未排队**；要真投请去掉 --no-deliver"}
            print(json.dumps(out, ensure_ascii=False, indent=1 if a.pretty else None))
            return 2
        out = {"ok": False, "code": 2, "chat_id": chat_id, "to": seat or a.to, "session": sid,
               "state": "deferred", "deferred": True, "queued": True,
               "decision": "deferred", "delivered": False,
               "why": "回执已入摘要队列（%s），由 ag-chat-digest-flush 每 30 分钟按收件人合并投一条"
                      % DIGEST,
               "digest_queue": DIGEST,
               # D-1：摘要侧最终会拿什么名字去投（裸 sid 被换成可解析名时这里看得出来）
               "digest_to": _row.get("to"),
               "digest_to_raw": _row.get("to_raw"),
               "same_observation": True,
               "note": "code=2 = 已受理·尚无正文（不是失败，也不是已送达）；要立刻投用 --no-defer"}
        if _w0 := RESOLVE_WARNINGS.get(str(a.to)):
            out["routing_warning"] = _w0
        # ★ TSK-DEL-0873：deferred 分支也要告知（否则"延后投"这条路径上，
        #   发件人永远不知道自己的字节被改过 —— 而它恰恰是要靠摘要批投出去的那条路）。
        if _c0_hits:
            out["c0_fixed"] = rec.get("c0_fixed")
        print(json.dumps(out, ensure_ascii=False, indent=1 if a.pretty else None))
        return 2
    # 等接单/回复
    deadline = time.time() + max(0, a.wait)
    if getattr(a, "_no_deliver", False):
        res = {"state": "no_deliver", "delivered": False, "queued": False,
               "why": "--no-deliver：决策照算，未落对方信箱、未唤醒、未入摘要队列（判据件模式）"}
    elif getattr(a, "_stubbed", False):
        # 桩投递：没有真实投递 ⇒ 不许冒充 sent/not_acked，明写 stubbed 让读者知道这行不是投递证据
        res = {"state": "stubbed", "why": "AG_CHAT_STUB_SEND=1：判据件模式，未真投"}
    else:
        res = {"state": "sent"}
    while not (getattr(a, "_stubbed", False) or getattr(a, "_no_deliver", False)):
        res = probe_reply(sid, sent_ms, rec["chat_id"])
        if res["state"] in ("replied", "cannot_start"):
            break
        if time.time() >= deadline:
            break
        time.sleep(3)
    # 任务级核对：带 --task 时，"起了一轮"不算接单，必须在那一轮里看到本单 task_id
    if a.task and res.get("state") == "replied":
        _hit = _task_seen(sid, a.task, rec.get("sent_ms"))
        if not _hit:
            res = dict(res)
            res["state"] = "acked_other"
            res["why"] = ("目标起了新 turn，但那个 turn 里没有本单 %s（它在回别的任务）" % a.task)
    upd = dict(rec)
    _rm2 = reply_meta(res, rec["chat_id"])   # cmd_send 里 chat_id 就是 rec["chat_id"]（`dir()` 在函数里看不到局部变量，别用那种写法）
    upd.update({"state": res["state"], "turn": res.get("turn"), "seq": res.get("seq"),
                "reply": (res.get("reply") or "")[:4000], "why": res.get("why"),
                "observed_at": ts(),
                # ★★ 2026-11-29T17:5x（陈方弦 §9.367 + attribution-absence-judge 抓出来）：
                #   **同一状态四个写入者，两个写了归属字段、两个没写** ⇒ 分界后仍有 34 条 replied 无归属。
                #   根因不是"哪条路径写错了"，是"四条路径各写各的形状"。
                #   口径：凡落 state 的地方，一律同落 reply_meta 四键（quoted/unquoted/none + why + confirmed）。
                # ★★ 2026-11-30T04:2x：这里原来是**枚举 5 个键**，于是我在 reply_meta 里新加的
                #   quote_state/quoted_other 两个字段，两条写台账的路径**都没跟上**（实测：
                #   04:20 的 replied 行有 reply_attribution 却没有 quote_state）。
                #   ⇒ 改成整字典合并（排除 reply，行内已有截断版）。
                #   判据：**凡落 state 的地方一律 merge reply_meta 的输出，禁止枚举键** —— 枚举必漏新字段。
                **{k: v for k, v in _rm2.items() if k != "reply"}})
    append(upd)
    code = exit_code_for(res["state"], bool((res.get("quote_state") == "quoted")
                                            or (res.get("reply_meta") or {}).get("quoted")),
                         bool(getattr(a, "require_quote", False)))
    out = {"ok": code == 0, "code": code, "chat_id": chat_id, "to": seat or a.to, "session": sid,
           "state": res["state"], "turn": res.get("turn"), "why": res.get("why"),
           # ★ answered=「答了本封」（引用了本 chat_id）；state=replied 只表示"这一轮有输出"。
           #   两者同级放在最外层，读者不必再自己推断（陈正齐 11:02 指出的塌陷点）。
           "answered": bool((res.get("quote_state") == "quoted")
                            or (res.get("reply_meta") or {}).get("quoted")),
           # ★ decision = **决策层**结论（deferred / direct），与"有没有真投出去"解耦。
           #   判据件断言 decision，不去用真人席位验投递（观测量=污染量）。
           "decision": ("deferred" if _deferred else "direct"),
           "delivered": (not getattr(a, "_no_deliver", False)) and (not getattr(a, "_stubbed", False)),
           "reply_head": (res.get("reply") or "")[:300]}
    out.update(reply_meta(res, chat_id))
    # ★ TSK-DEL-0873：C0 替换必须出现在返回体里，不能只在 stderr ——
    #   "我改过你发的字节"是发件人必须当场知道的事实（否则他会以为发出去的就是他写的那串）。
    #   注意：这是**告知**，不是新 rc —— 裁定的关键就是"不拒发、不新增 rc"。
    if _c0_hits:
        out["c0_fixed"] = rec.get("c0_fixed")
    out["same_observation"] = check_same_observation(out)   # ★ arch §一：同源必须自证，不靠读者比对
    # ★ 裸名兜底告警必须出现在**结果里**，不能只在 stderr：
    #   陈方弦 2026-11-28 就是因此以为"CTO 收不到信"（他 --to chenxiaojiu，解析到 main）。
    _w = RESOLVE_WARNINGS.get(str(a.to)) or RESOLVE_WARNINGS.get(str(seat or ""))
    if _w:
        out["routing_warning"] = _w
        sys.stderr.write("[ag-chat] WARN 收件人按裸名解析：" + _w + "\n")
    print(json.dumps(out, ensure_ascii=False, indent=1 if a.pretty else None))
    return code


def _task_seen(sid, task, sent_ms):
    """任务级核对：该会话里是否存在**含本单 task_id** 的用户输入（且发生在本单发送之后）。
    总裁 2026-11-25 16:25：会话是串行 turn，信箱是并发任务；"起了一轮"≠"接了这一单"。
    实测 16:17 派 TSK-DEL-0537，rc=0 replied，但目标会话日志里 TSK-DEL-0537 出现 0 次
    —— 那一轮他在回别的任务。所以带 --task 时必须做内容核对，否则 ack 是假的。
    """
    try:
        import importlib.util as _u, datetime as _dt
        spec = _u.spec_from_file_location("tac", os.path.join(ROOT, "tools", "task-ack-check.py"))
        m = _u.module_from_spec(spec); spec.loader.exec_module(m)
        evs, _ = m.read_events(sid)
        if evs is None:
            return None
        since = _dt.datetime.fromtimestamp((sent_ms or 0) / 1000).astimezone()
        return m.find_turn(evs, task, since)
    except Exception:
        return None


def cmd_status(a):
    rec = get(a.chat_id)
    if not rec:
        print(json.dumps({"ok": False, "code": 4, "message": "无此 chat_id: %s" % a.chat_id}, ensure_ascii=False))
        return 4
    res = probe_reply(rec["session"], int(rec.get("sent_ms") or 0), rec["chat_id"])
    _rm3 = reply_meta(res, a.chat_id)
    upd = dict(rec)
    upd.update({"state": res["state"], "turn": res.get("turn"), "seq": res.get("seq"),
                "reply": (res.get("reply") or "")[:4000], "why": res.get("why"), "observed_at": ts(),
                # ★ 采集时机（arch 2026-11-29T13:13 §一②）：这几个字段回答"这条正文是哪一轮的、
                #   只读末轮会不会漏掉真答复"。不落盘的读数等于没采。
                "reply_source": res.get("reply_source"), "anchor_turn": res.get("anchor_turn"),
                "missed_by_last_turn_only": bool(res.get("missed_by_last_turn_only")),
                "capture_caveat": res.get("capture_caveat", ""),
                # ★★ 同上：本路径也是"落 state 不落归属"的四个写入者之一（2026-11-29T17:5x 修）
                # ★★ 2026-11-30T04:2x：原来枚举 5 键 ⇒ 后加的 quote_state 漏在这条路径上（实测 04:20 行缺字段）
                **{k: v for k, v in _rm3.items() if k != "reply"}})
    append(upd)
    code = exit_code_for(res["state"], bool((res.get("quote_state") == "quoted")
                                            or (res.get("reply_meta") or {}).get("quoted")),
                         bool(getattr(a, "require_quote", False)))
    payload = dict({"chat_id": a.chat_id, "to": rec.get("to"), "state": res["state"], "code": code,
                    "turn": res.get("turn"), "why": res.get("why"),
                    "reply_capture": res.get("reply_capture"),
                    "answered": bool((res.get("quote_state") == "quoted")
                                     or (res.get("reply_meta") or {}).get("quoted")),
                    # ★ 采集时机（arch 2026-11-29T13:13 §一②）：这几格必须出现在**读数**里，
                    #   否则"真答复被后一条挤掉"这件事只有翻落盘行才看得见。
                    "reply_source": res.get("reply_source"), "anchor_turn": res.get("anchor_turn"),
                    "missed_by_last_turn_only": bool(res.get("missed_by_last_turn_only")),
                    "capture_caveat": res.get("capture_caveat", ""),
                    "reply_head": (res.get("reply") or "")[:300]}, **bad_lines_report())
    # ★ 2026-12-02T11:3x 陈正齐：**先给判据、后给正文**。

    #   原顺序把 reply 放最前 ⇒ 人先读到"IDENTITY-GATE + 别人的活"，再读到 answered=false；
    #   标签对但正文在前，等于让错的正文抢了第一眼。
    payload["reply"] = (res.get("reply") or "")[:4000] if (res.get("reply") or "").strip() else \
        "（无归属答复：本封没有被引用，且该会话最后一轮的输出不是对本 chat 的应答）"
    if res.get("reply_unattributed"):
        payload["reply_unattributed"] = res.get("reply_unattributed")
    # ★ reply_head 会漂（陈方弦 2026-11-28T23:59 实测：3h41m 内内容已换，state 仍 replied）
    #   ⇒ 一并给 reply_turn / head_hash / quoted，两次查询才可比，"回我这一封"才有判据。
    payload.update(reply_meta(res, a.chat_id))
    payload["same_observation"] = check_same_observation(payload)
    # ★ 最后一道：正文空时给明确文案（上文可能被 reply_meta 覆盖），顺序上正文永远在判据之后
    if not str(payload.get("reply") or "").strip():
        payload["reply"] = "（无归属答复：本封未被引用，且该会话最后一轮的输出不是对本 chat 的应答）"
    print(json.dumps(payload, ensure_ascii=False, indent=1 if a.pretty else None))
    return code


def cmd_reply(a):
    rec = get(a.chat_id)
    if not rec:
        print("无此 chat_id: %s" % a.chat_id)
        return 4
    body = rec.get("reply") or ""
    print(body if a.full else body[:1200])
    return 0 if body.strip() else 2


# ★★ 2026-12-05T10:0x（sweep 已连续崩 12h，实测 353 次 KeyError: 'session'）：
#   `noop_skipped`（自报空转、入口即拦）与 `no_deliver`（声明不投）**从来不会有正文回来**，
#   却不在这张表里 ⇒ sweep 每 60s 把它们当"未收口"去 probe，其中 4 行没有 session 字段 ⇒
#   `r["session"]` 抛 KeyError ⇒ **整轮 sweep 死掉**（一条坏行打死全体）。
#   口径：终态 = 「不会再有新观测」的集合，不是「我做成功了的」集合。
#   漏了一个 ⇒ 看门人每分钟去问一个永远不会回答的人，而且因为一行缺字段就全盘停摆。
TERMINAL_STATES = ("replied", "acked_no_reply", "cannot_start", "expired",
                   "noop_skipped", "no_deliver")


def cmd_wait(a):
    """一次 bash 调用内阻塞等结果（轮询发生在磁盘上，不花 token）。"""
    rec = get(a.chat_id)
    if not rec:
        print(json.dumps({"ok": False, "code": 4, "message": "无此 chat_id: %s" % a.chat_id}, ensure_ascii=False))
        return 4
    deadline = time.time() + max(0, a.timeout)
    while True:
        res = probe_reply(rec["session"], int(rec.get("sent_ms") or 0), rec["chat_id"])
        if res["state"] in ("replied", "acked_no_reply", "cannot_start"):
            break
        if time.time() >= deadline:
            break
        time.sleep(3)
    upd = dict(rec)
    upd.update({"state": res["state"], "turn": res.get("turn"), "seq": res.get("seq"),
                "reply": (res.get("reply") or "")[:4000], "why": res.get("why"), "observed_at": ts(),
                # ★ 采集时机（arch 2026-11-29T13:13 §一②）：这几个字段回答"这条正文是哪一轮的、
                #   只读末轮会不会漏掉真答复"。不落盘的读数等于没采。
                "reply_source": res.get("reply_source"), "anchor_turn": res.get("anchor_turn"),
                "missed_by_last_turn_only": bool(res.get("missed_by_last_turn_only")),
                "capture_caveat": res.get("capture_caveat", "")})
    # ★★ 原来只有 sweep 那条路写 attribution ⇒ 交互式 send 落盘的行**没有归属字段**，
    #   而 send 是主路径 ⇒ 台账里 4431 行 replied 只有 11 行带该字段（arch 14:1x 实测）。
    #   ⇒ 两条路都写同一组字段（同一次 reply_meta 观测，不与上面那几格分叉）。
    _rm_upd = reply_meta(res, rec["chat_id"])
    upd.update({k: v for k, v in _rm_upd.items() if k != "reply"})   # 同上：整字典合并，不枚举键
    append(upd)
    code = {"replied": 0, "acked_no_reply": 2, "cannot_start": 4}.get(res["state"], 2)
    _p = dict({"chat_id": a.chat_id, "to": rec.get("to"), "state": res["state"], "code": code,
               "turn": res.get("turn"), "why": res.get("why")}, **bad_lines_report())
    _p.update(reply_meta(res, a.chat_id))          # ★ 不再单独写 reply_head[:400]：那正是"两次读"
    # ★ 2026-12-02T11:3x：**正文放最后**（先判据后正文）。空正文给明确文案，不打印别人的话。
    _body = (res.get("reply") or "").strip()
    _p.pop("reply", None)
    _p["reply"] = _body[:4000] if _body else \
        "（无归属答复：本封未被引用，且该会话最后一轮的输出不是对本 chat 的应答）"
    if res.get("reply_unattributed"):
        _p["reply_unattributed"] = res.get("reply_unattributed")
    _p["same_observation"] = check_same_observation(_p)
    print(json.dumps(_p, ensure_ascii=False, indent=1 if a.pretty else None))
    return code


def cmd_sweep(a):
    """零 token 的看门人：把还没收口的 chat 全部对一遍，收口了就落一行并可回投给发起方。

    由 systemd timer 周期跑（不占模型 token），发起方**不需要轮询**。
    """
    # ★★ 2026-12-05T10:1x（实测：sweep 修复后**跑不完**——1241 件未终态，10:08 起 12 分钟没结束，
    #   timer 每 60s 又触发一次 ⇒ 实例叠着跑，看门人反而成了负载源）。
    #   病根不是慢，是**分母无界**：`deferred` 500 件、`acked_running` 417 件、`not_acked` 321 件
    #   全是历史遗留（digest 早已投出，chats.jsonl 的状态没人推进）⇒ sweep 每分钟把几百个
    #   永远不会再变的 chat 重探一遍。判据：**看门人必须对"要看的集合"有界，否则它自己会变成故障。**
    #   处置：①超窗（默认 12h）未收口的按 `expired` 落终态并写明原因（诚实：它不会再有正文了）
    #        ②本轮最多探 --limit 件（默认 80），剩下的下一轮继续（节拍内可完成）
    _now_ms = int(time.time() * 1000)
    _win_ms = int(float(getattr(a, "window_hours", 12) or 12) * 3600 * 1000)
    _limit = int(getattr(a, "limit", 80) or 80)
    _all_open = [r for r in latest().values() if r.get("state") not in TERMINAL_STATES
                 and r.get("type") == "chat"]
    _stale, open_chats = [], []
    for _r in _all_open:
        _sent = int(_r.get("sent_ms") or 0)
        if _sent and (_now_ms - _sent) > _win_ms:
            _stale.append(_r)
        else:
            open_chats.append(_r)
    # 超窗件**先落终态**（不探）：留一行 expired + 原因，比让它们永远挂在 open 里诚实。
    for _r in _stale:
        _u = dict(_r)
        _u.update({"state": "expired", "why": "超窗未收口（sweep 窗口 %gh；digest 早已投出，不可能再有正文）"
                                             % float(getattr(a, "window_hours", 12) or 12),
                   "observed_at": ts(), "expired_by": "sweep-window"})
        append(_u)
    if len(open_chats) > _limit:
        open_chats = sorted(open_chats, key=lambda x: int(x.get("sent_ms") or 0))[:_limit]
    changed, notified = 0, 0
    _skipped_no_session = []
    for r in open_chats:
        # ★ 2026-12-05：缺 session 的行不可探（没有会话可问）。**跳过但点名**，不静默、也不整轮死。
        #   实测坏行来源：入口即拦的 noop_skipped（4 行）——现已归终态；此处是第二道保险，
        #   因为"下一次还会有人写出别的缺字段状态"。
        _sid = r.get("session")
        if not _sid:
            _skipped_no_session.append(r.get("chat_id"))
            continue
        res = probe_reply(_sid, int(r.get("sent_ms") or 0), r["chat_id"])
        if res["state"] == r.get("state"):
            continue
        upd = dict(r)
        # ★ arch 2026-11-29T13:13 §一②：**sweep 原来只读 `state`**，于是"新正文 ≠ 回我这一封"这层
        #   在自动收口这条路上完全不存在（人读 status 看得见，机器收口看不见）。
        #   ⇒ 收口时同时算 attribution：`quoted` 才算"答复本封"，`unquoted` 只能算"有正文"。
        _rm = reply_meta(res, r["chat_id"])
        upd.update({"state": res["state"], "turn": res.get("turn"), "seq": res.get("seq"),
                    "reply": (res.get("reply") or "")[:4000], "why": res.get("why"), "observed_at": ts(),
                    "reply_source": res.get("reply_source"),
                    "missed_by_last_turn_only": bool(res.get("missed_by_last_turn_only")),
                    "capture_caveat": res.get("capture_caveat", ""),
                    # ★ 同上：sweep 这条收口路径也是枚举键大户 ⇒ 整字典合并
                    **{k: v for k, v in _rm.items() if k != "reply"}})
        append(upd)
        changed += 1
        if res["state"] in ("replied", "acked_no_reply") and r.get("from_session") and not a.no_notify:
            note = ("【ag-chat 回执】chat_id=%s（你发给 %s）已收口：state=%s turn=%s\n"
                    "答复本封=%s｜采集=%s%s\n%s"
                    % (r["chat_id"], r.get("to"), res["state"], res.get("turn"),
                       "是" if _rm["quoted"] else "**否**（有正文但未引用本 chat_id）",
                       res.get("reply_source"),
                       ("｜⚠ " + res["capture_caveat"]) if res.get("capture_caveat") else "",
                       (res.get("reply") or "（本轮无正文）")[:800]))
            try:
                subprocess.run(["python3", SEAT_SEND, "--to", r["from_session"], "--text", note, "--wait", "0"],
                               capture_output=True, text=True, timeout=120)
                notified += 1
            except Exception:
                pass
    # 跳过要**点名**：静默跳过与"扫过了没问题"在输出上同形，而这正是坏行能躲过看门人的方式。
    print(json.dumps({"open_total": len(_all_open), "expired_stale": len(_stale),
                      "open": len(open_chats), "changed": changed, "notified": notified,
                      "skipped_no_session": len(_skipped_no_session),
                      "skipped_chats": _skipped_no_session[:10]},
                     ensure_ascii=False))
    return 0



def cmd_ref(a):
    """★ TSK-DEL-0478 / 931：把一条 ag-chat 消息还原成门禁 C1 要的 `<session_id>:<seq>`。

    事实（2026-11-28 16:40:19 实测）：ag-chat 投递的消息在**收件方会话**里就是一条普通 user/message，
    所以它天然满足 C1 的 `<sid>:<seq>` 形态 —— 缺的不是能力，是**这条消息的 seq 没人给过**。
    反例（VP 16:39 撞的 931）：他去查 chats.jsonl 的 by_session/seq，那是**回复侧**字段（None=还没回），
    ⇒ 于是"合法打回无法改变 status"。**同一件事有两个 seq，查错了那一个就以为路径不存在。**

    只读：不写 chats.jsonl、不改会话。
    """
    r = get(a.chat_id)                # 同 chat_id 最后一行是真值（复用既有读法，不另写一套）
    if not r:
        print(json.dumps({"ok": False, "code": "E_NO_CHAT", "chat_id": a.chat_id}, ensure_ascii=False)); return 2
    sid = r.get("session") or ""
    body = r.get("text") or ""
    if not sid or not body:
        print(json.dumps({"ok": False, "code": "E_NO_SESSION_OR_BODY", "chat_id": a.chat_id}, ensure_ascii=False)); return 2
    # 用自己的读法（read_events）而不是借 task-gate 的：两者的会话根可被不同环境变量覆盖，
    # 借过来会在夹具里读不到（我 16:44 就这么让两条 G 断言红了 —— 判据性错误，不是环境错）。
    ev = read_events(sid)
    if ev is None:
        print(json.dumps({"ok": False, "code": "E_NO_TRANSCRIPT", "session": sid}, ensure_ascii=False)); return 2
    msgs = []
    for e in ev:
        t = e.get("type") or ""
        if t not in ("user/message", "assistant/message"):
            continue
        d = e.get("data") or {}
        blocks = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
        if not isinstance(blocks, list):
            blocks = d.get("content") if isinstance(d.get("content"), list) else []
        txt = "".join(b.get("text") or "" for b in blocks if isinstance(b, dict) and b.get("type") == "text")
        if txt:
            msgs.append({"seq": e.get("seq"), "role": (d.get("message") or {}).get("role") or d.get("role") or t.split("/")[0],
                         "ts": e.get("time"), "text": txt})
    chunks = [body[i:i + a.chars] for i in (0, len(body) // 3, len(body) // 2) if body[i:i + a.chars].strip()]
    cands = [m for m in msgs if any(c in m["text"] for c in chunks)]
    if not cands:
        # ★ 「还没落地」≠「落地了但没匹配到」：投递是异步的，收件方会话写入前查不到是正常的。
        #   实测（2026-11-28 15:57:35 发出 → 15:58:06 可见 ≈31s；16:43:28 发出 → 16:44 仍不可见）。
        #   三种状态必须分开（同 ag-chat 投递/接单/正文三级）：投递成功 ≠ 已写入 ≠ 正文可引。
        try:
            age = time.time() - float(r.get("sent_ts") or 0)
        except Exception:
            age = 1e9
        code = "E_NOT_YET_LANDED" if age < a.grace else "E_NOT_IN_TRANSCRIPT"
        print(json.dumps({"ok": False, "code": code, "session": sid, "age_sec": round(age, 1),
                          "chunk_chars": a.chars, "msgs": len(msgs),
                          "hint": ("刚发出，收件方会话还没写入 —— 过一会在重试（不是引用错误）"
                                   if code == "E_NOT_YET_LANDED" else
                                   "消息已过期仍查不到：检查 --chars 是否过长或正文被改写")},
                         ensure_ascii=False)); return 2
    m = cands[-1]
    ref = "%s:%s" % (sid, m["seq"])
    print(json.dumps({"ok": True, "ref": ref, "session": sid, "seq": m["seq"],
                      "role": m.get("role"), "ts": m.get("ts"),
                      "candidates": len(cands),
                      "usable_as": ["--reason-msg", "--confirm-msg", "--reviewer-msg"],
                      "hint": "把这串直接给 task-update.py / task-gate.py 的 C1 参数"},
                     ensure_ascii=False))
    return 0


def cmd_list(a):
    for r in list(latest().values())[-a.n:]:
        print("%s  %-10s → %-10s  %-13s turn=%s  %s" % (
            r.get("chat_id"), r.get("from") or "-", r.get("to"), r.get("state"),
            r.get("turn"), (r.get("text") or "")[:40].replace("\n", " ")))
    return 0


def main():
    ap = _UP(description="AG 间 chat 通道（带 chat_id + ack + reply）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("send"); p.add_argument("--to", required=True); p.add_argument("--text", required=True)
    p.add_argument("--no-stamp", action="store_true",
                   help="不加发件人横幅（默认加；DSH 协议无 sender 字段，关掉等于让收件人猜你是谁）")
    p.add_argument("--wait", type=int, default=60)
    # ★ 2026-12-08 陈方思：回执正文不落 .md/.jsonl，lint 咬不到"最常下结论的地方"。
    #   给出关：发送前就地扫一遍正文；红档（否定/比率结论缺分母）拒绝发送，除非 --force-claims。
    p.add_argument("--check-claims", action="store_true",
                   help="发送前跑 claim-strength-lint：红档（结论缺分母）直接拒发；黄档只提示")
    p.add_argument("--force-claims", action="store_true",
                   help="配合 --check-claims：即使红档也照发（留痕，慎用）")
    # ★ 2026-12-02T11:0x 陈正齐：`replied` 只保证"对方这一轮有输出"。要严格判"答了本封"
    #   就用 --require-quote：正文未引用本 chat_id ⇒ 退出码 5（有输出未答本封），不再塌成 0。
    p.add_argument("--require-quote", action="store_true",
                   help="严格判定：仅当正文引用本 chat_id（基于：<id>）才算答复；"
                        "否则 replied 也返回 5（E_REPLIED_UNQUOTED），用于区分『有正文』与『答本封』")
    # 2026-11-25 总裁 14:32：带任务的对话必须告诉对方"怎么回执"，否则收单方不知道交什么。
    # --task TSK-X 自动追加回执契约（receipt-footer 统一生成，幂等）。
    p.add_argument("--task", default=None)
    # ★★ 2026-11-29T16:1x 总裁："回执不给消息，VP 怎么知道干完了呢？还叫回执么？"
    #   问题不是"回执太多"，是**收件人无法一眼分辨"这封要不要我动手"**。
    #   我试过在收件侧猜（tools/vp-inbox-digest.py）：950 封里 28% 判不了 ⇒ 猜不通。
    #   ⇒ 改成**发件人声明**：首行固定一个标签，读的人只做分发，不再猜。
    p.add_argument("--kind", choices=["receipt", "ask", "alert", "noop"], default=None,
                   help="首行声明来意：receipt=【回执】｜ask=【请示·需你裁】｜alert=【告警·可删】｜"
                        "noop=【回执·无需动作】(真不投)。**不写 ⇒ 抬头写【未声明来意】**："
                        "信道不替发件人判断来意（否则'我没说'会被渲染成'我说了无需动作'）")
    p.add_argument("--prio", choices=["p0", "p1", "p2"], default=None,
                   help="QoS：p0=要人裁决/故障 ⇒ 立即投并插队（不等摘要）｜"
                        "p1=重要但可等 ⇒ 积压≥3 条即先投｜p2=常规回执（默认）⇒ 合并投")
    p.add_argument("--no-deliver", action="store_true",
                   help="只算**决策**（合并/直投/升档/守卫），不落对方信箱、不唤醒任何人。"
                        "判据件专用：断言 decision 字段，不断言真实投递。"
                        "★ 见 2026-11-30T21:3x 教训：AG_CHAT_STORE 只换账本不换投递，"
                        "用真人席位验'是否真投递'⇒ 观测量等于污染量。")
    # ★★ 2026-12-01T04:5x（VP 判据）：**取消缺省，必填** —— 不采纳"把默认从 defer 翻成 direct"。
    #   理由（VP 原话）：翻转只是把同一份记忆负担从"常用方向"挪到"少用方向"；
    #     少用方向的失效概率更低，但**一旦失效更难被发现**；且它会把"该排队"的信变成默认打断，
    #     而打断不可撤回（同一封今晚已打断 16 次）。
    #   判据：**凡"口径/意图"能改变结果的参数，一律必填、无默认值。**
    #     默认值的本质是"让调用者在不知情的情况下使用了一个口径"。
    #   ★ 暴露时刻律：默认值路径 ⇒ 发送成功(rc 正常)、事后才在 delivered=False 暴露没到
    #     （**失败发生在"成功之后"**）；必填路径 ⇒ 发送前 rc≠0（**失败发生在"动作之前"**）。
    p.add_argument("--delivery", choices=["direct", "defer"], default=None,
                   help="**必填**：direct=立即投给收件人（打断对方一轮）；defer=进摘要队列 30 分钟合并投。"
                        "不给 ⇒ rc=14 E_DELIVERY_REQUIRED。系统看不出你的意图，不会替你猜。")
    p.add_argument("--no-defer", action="store_true",
                   help="【兼容别名】等同 --delivery direct（旧脚本用；新脚本请直接写 --delivery）")
    # 2026-11-25：原 default="chenxiaojiu" 硬编码 ⇒ 任何 AG 不传 --by 都冒名陈小九（1446 条里 1435 条）
    # 现：None ⇒ cmd_send 内用 identity-gate 解析本会话分身；解析不到直接 rc=4，不猜默认值
    p.add_argument("--by", default=None)
    # ★ 2026-11-30 14:0x（陈方端 arg-wiring-check 抓到）：本开关原来 dest="js" 而**全文件无人读** ⇒ 静默空壳。
    #   本工具的 stdout 本来就是 JSON，真正的旋钮是 --pretty（美化）。⇒ --json 保留为**兼容别名**：
    #   显式读它、显式告警，不改变输出（老调用方零破坏），也不假装它有用。
    p.add_argument("--json", action="store_true", dest="js",
                   help="已废弃：本工具默认就输出 JSON（真正的开关是 --pretty）；保留仅为兼容老调用方")
    p.add_argument("--pretty", action="store_true")
    p.set_defaults(fn=cmd_send)
    p = sub.add_parser("status"); p.add_argument("chat_id"); p.add_argument("--pretty", action="store_true")
    p.set_defaults(fn=cmd_status)
    p = sub.add_parser("reply"); p.add_argument("chat_id"); p.add_argument("--full", action="store_true")
    p.set_defaults(fn=cmd_reply)
    p = sub.add_parser("wait"); p.add_argument("chat_id"); p.add_argument("--timeout", type=int, default=600)
    p.add_argument("--pretty", action="store_true"); p.set_defaults(fn=cmd_wait)
    p = sub.add_parser("sweep"); p.add_argument("--no-notify", action="store_true")
    p.add_argument("--window-hours", type=float, default=12.0, dest="window_hours",
                   help="超过这个时长仍未收口的 chat 落 expired 终态，不再重探（默认 12h）")
    p.add_argument("--limit", type=int, default=80,
                   help="本轮最多探多少件（剩下的下一轮继续；默认 80，防止看门人自己变成负载）")
    p.set_defaults(fn=cmd_sweep)
    p = sub.add_parser("list"); p.add_argument("--n", type=int, default=20)
    p.add_argument("--json", action="store_true", dest="js", help="已废弃：默认即 JSON（兼容老调用方）")
    p.set_defaults(fn=cmd_list)
    p = sub.add_parser("ref"); p.add_argument("chat_id")
    p.add_argument("--chars", type=int, default=200, help="用于匹配的切片长度（默认 200）")
    p.add_argument("--grace", type=int, default=180, help="发出后多少秒内视为『尚未落地』（默认 180）")
    p.set_defaults(fn=cmd_ref)
    a = ap.parse_args()
    if getattr(a, "js", False):
        sys.stderr.write("ag-chat: --json 已废弃（默认即 JSON，美化用 --pretty）；本次照常输出，不做任何改变\n")
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
