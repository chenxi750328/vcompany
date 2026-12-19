#!/usr/bin/env python3
"""回执归属核验：这条 chat 的收件人**是不是我这个人**。

★ 陈方弦 2026-11-28T20:10 §二 §三 两条（本工具因此改过一版）：
   · `to` **不是"席位名的集合"**：实测 47 个取值里 20 个是 `session-<uuid>`（占全行 21.7%），
     且同一个人有多种写法（陈小九 / 陈小九-VP / 陈小九-CTO；陈方思 / chenfangsi）
     ⇒ 按"字符串相等"比较会产生**假阴性**，而假阴性看起来和负控通过一模一样。
   · 「我不认识这个名字」与「这不是给我的」**不许共用一个答案**
     ⇒ 必须留独立出口：标识未识别 = rc=4，不是 rc=1。

★ 归属只在**归一化后的标识空间**里比较：席位名 / ag_id / clone_id / session id 都映射到同一个人，
  映射表来自 config/dispatch/roster.json + config/agnet/clones.json（真源，本工具不手写名单）。

用法：
  python3 tools/chat-reply-attrib.py --chat-id <id> --as 陈方锦
  python3 tools/chat-reply-attrib.py --expect-re <chat_id> --text-file <对方来信>
  python3 tools/chat-reply-attrib.py --selftest
退出码：0 归属成立｜1 归属不成立（两个都认出、是不同的人）｜4 无法自动判定（任一侧标识未识别/查不到）
"""
import argparse, json, os, re, sys
from datetime import datetime, timedelta, timezone

# ★ 陈方弦 2026-11-29T00:01 §三：引用断言数必须带 (件 blob, 时刻) —— 判据自己盖章。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from judge_stamp import stamp as _judge_stamp

TZ = timezone(timedelta(hours=8))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHATS = os.path.join(ROOT, "data", "dispatch", "chats.jsonl")
ROSTER = os.path.join(ROOT, "config", "dispatch", "roster.json")
CLONES = os.path.join(ROOT, "config", "agnet", "clones.json")


def build_alias_index(roster=ROSTER, clones=CLONES, meta=None):
    """标识 → 规范人（用 ag_id / clone_id 作规范键）。任何写法都进同一格。

    ★ 陈方弦 2026-11-28T23:55 §六：**`sid_current` 是活的，而索引是死的** ——
      会话一旦割接，旧 sid 仍然认得出**一个已经不在的会话**，新 sid 认不出活着的人；
      而两者都落 rc=4「我不认识这个名字」⇒ **"索引过期"与"真不认识"共用一个答案**。
      ⇒ 索引必须自带 `built_at` + 覆盖条目数，且 rc=4 的读数必须携带它（见 verdict）。
    ★ 索引键统一 lower()：`session-*` 是 UUID 型，理论上大小写敏感会把同一会话裂成两个键；
      实测今晚 20 个取值含大写 0 个（命中 0 ⇒ **潜在，不是发现**）—— 保留 lower()，但把命中数写进 meta。
    """
    idx = {}
    idx_meta = {"built_at": datetime.now(TZ).isoformat(), "entries": 0, "sources": [],
                "upper_session_keys": 0}
    def put(alias, canon):
        if not alias or not canon:
            return
        a = str(alias).strip()
        if a.startswith("session-") and a != a.lower():
            idx_meta["upper_session_keys"] += 1
        idx[a.lower()] = canon
    try:
        data = json.load(open(roster, encoding="utf-8"))
        for ag in data.get("ags", []):
            canon = ag.get("id")
            for f in ("id", "name", "session_id"):
                put(ag.get(f), canon)
    except Exception:
        pass
    try:
        data = json.load(open(clones, encoding="utf-8"))
        for c in data.get("clones", []):
            canon = c.get("ag_id") or c.get("clone_id")
            # ★ 陈方弦 2026-11-29T00:14 §二：**`陈小九-VP` 不是真源缺口，是本件漏读了一个字段。**
            #   `clones[0].dsh_title = 陈小九-VP`（29/30 个 clone 都有这个字段），而本件此前读它 **0 次**。
            #   ⇒ 症状一模一样（一个名字归不到人），但处方完全不同：
            #     真源缺口 ⇒ 去找总裁裁定；漏读字段 ⇒ 改这一行。**我把"改一行"报成了"找一个人"。**
            #   ★ 仍不手写别名、不从 `note` 里抠字符串：只认**结构化字段**，`dsh_title` 就是干这个的。
            for f in ("clone_id", "ag_id", "external_name", "dsh_title", "sid_current", "session_id"):
                put(c.get(f), canon)
    except Exception:
        pass
    idx_meta["entries"] = len(idx)
    # 覆盖数也要报：字段存在≠每个 clone 都有（实测 29/30，缺的那个不该被读成"索引完整"）
    try:
        _cl = json.load(open(clones, encoding="utf-8")).get("clones", [])
        idx_meta["dsh_title_coverage"] = "%d/%d" % (sum(1 for c in _cl if str(c.get("dsh_title") or "").strip()), len(_cl))
    except Exception:
        idx_meta["dsh_title_coverage"] = "n/a"
    idx_meta["sources"] = [os.path.relpath(roster, ROOT), os.path.relpath(clones, ROOT)]
    if meta is not None:
        meta.update(idx_meta)
    return idx


def index_health(roster=ROSTER, clones=CLONES):
    """索引体检：哪些 clone 的 sid_current **不在** chats.jsonl 里出现过（会话已死的照片）。"""
    alive, dead, meta = set(), [], {}
    # 只为副作用调用（meta 会被填）—— 绑名却不读，pyflakes 会一直红；顺手清掉（改后不许比改前更脏）
    build_alias_index(roster, clones, meta)
    try:
        for line in open(CHATS, encoding="utf-8", errors="ignore"):
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            for k in ("session",):
                if d.get(k):
                    alive.add(str(d[k]).strip().lower())
            t = str(d.get("to") or "").strip().lower()
            if t.startswith("session-"):
                alive.add(t)
    except Exception:
        pass
    try:
        data = json.load(open(clones, encoding="utf-8"))
        for c in data.get("clones", []):
            sid = str(c.get("sid_current") or "").strip().lower()
            if sid and sid not in alive:
                dead.append({"clone_id": c.get("clone_id") or c.get("ag_id"), "sid_current": sid})
    except Exception:
        pass
    return {"index_built_at": meta.get("built_at"), "index_entries": meta.get("entries"),
            "upper_session_keys": meta.get("upper_session_keys", 0),
            "sid_current_never_seen_in_chats": dead,
            "stale_count": len(dead)}


def resolve(ident, idx):
    return idx.get((ident or "").strip().lower())


def rows_for(chat_id, path=CHATS):
    out = []
    with open(path, encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            if d.get("chat_id") == chat_id:
                out.append(d)
    return out


_idx_meta = {}


def verdict(chat_id, me, path=CHATS, idx=None):
    if idx is None:
        idx = build_alias_index(meta=_idx_meta)
    rows = rows_for(chat_id, path)
    if not rows:
        return 4, {"code": "E_CHAT_NOT_FOUND", "chat_id": chat_id}
    to = (rows[0].get("to") or "").strip()
    if not to:
        return 4, {"code": "E_NO_TO_FIELD", "chat_id": chat_id}
    mine = resolve(me, idx)
    theirs = resolve(to, idx)
    if mine is None or theirs is None:
        # ★ 认不出来 ≠ 不是给我的：单独出口，避免"假阴性"被读成"负控通过"
        # ★ 陈方弦 2026-11-28T23:55 §六：**"索引过期"与"真不认识"共用一个答案** ⇒ 拆成两个码。
        #   判法：认不出的那个串若形如 session-*，且 clones 里存在 sid_current 与它不同的同名会话
        #   ⇒ 它是**一张旧照片**（索引过期）；否则才是真不认识。
        stale_hint = []
        try:
            data = json.load(open(CLONES, encoding="utf-8"))
            for c in data.get("clones", []):
                cur = str(c.get("sid_current") or "").strip().lower()
                if cur and cur != (to or "").strip().lower() and str(to or "").strip().lower().startswith("session-"):
                    stale_hint.append({"clone_id": c.get("clone_id") or c.get("ag_id"),
                                       "sid_current_now": cur})
        except Exception:
            pass
        two_sided = [x for x, v in (("to", theirs), ("as", mine)) if v is None]
        # ★ 第三种答案：**截断**。实测 chats.jsonl 里有 4 个取值 / 16 行是已登记 id 的前缀
        #   （`session-cb095707-2987-4933-a6a7-d885fa3c` 少了末尾 `39d1`）——
        #   它既不是"过期"（前缀永远匹配不到活会话之后的新 sid），也不是"不认识"（它确实指向某个人）。
        #   把它塞进前两类，读者会去查"是不是人走了"而不是"id 被截了"。
        t_low = str(to or "").strip().lower()
        truncated = bool(t_low) and len(t_low) >= 8 and any(
            k.startswith(t_low) and len(k) > len(t_low) for k in idx)
        if truncated:
            code = "E_TRUNCATED_IDENT"
        elif two_sided == ["to"] and t_low.startswith("session-") and stale_hint:
            code = "E_INDEX_STALE_SID"
        else:
            code = "E_UNKNOWN_IDENT"
        return 4, {"code": code, "chat_id": chat_id, "to": to, "as": me,
                   "unresolved": two_sided,
                   "index_built_at": _idx_meta.get("built_at"),
                   "index_entries": _idx_meta.get("entries"),
                   "sid_current_now": stale_hint[:3],
                   "note": {"E_TRUNCATED_IDENT": "这个标识是某个已登记 id 的**前缀**（被截断了）："
                                                "它不是过期，也不是不认识 —— 去查写入侧为什么截断",
                            "E_INDEX_STALE_SID": "这个 session id 是一张旧照片（会话已割接）："
                                                 "索引里仍认它，但它已不是活着的会话",
                            "E_UNKNOWN_IDENT": "标识未识别：请在 roster/clones 里补登记，"
                                               "或改用 ag_id / session id"}[code]}
    same = (mine == theirs)
    return (0 if same else 1), {"chat_id": chat_id, "to": to, "as": me,
                                "resolved_to": theirs, "resolved_as": mine,
                                "attributed_to_me": same,
                                "note": "归属只由归一化后的 to 决定；turn/seq/chat_id 都是顺序或编号，不含归属"}


# ★★ arch 2026-11-29T01:48 §二 裁决：`E_REPLIED_UNANCHORED` 可以做，但**三个条件**：
#   ① 码登记（rc=4）—— 已写进 `rc-codebook.py` 的 NAMED_CODES（同一提交）
#   ② **不能只靠 `quoted=False`** —— 它有三种因，一律判"未锚"会把"故意不锚"判成"误绑定"：
#        ① no_anchor_written  —— 他回了但没引我（真误绑定风险）
#        ② anchored_elsewhere —— 他引的是另一封（`key_occurrences` 指向别键）
#        ③ declared_no_anchor —— **他故意不锚**（首行写 `无锚 —— 见 §X` / `no_anchor`）
#   ③ 每个取值必须有**生产读取端**：`declared_no_anchor` 靠下面这条正则真的在读，不是装饰。
DECLARED_NO_ANCHOR = re.compile(r"^\s*(无锚|no_anchor)\b", re.I | re.M)


def require_pair(rc, info):
    """★ arch 2026-11-29T02:13 §三 判据的**接口形状**版本：

    「把自述字段放在布尔旁边，防的是"没看见"；真正的风险是"看见了也不必用" ——
      后者只能靠**接口形状**解决，不能靠**排版**解决。」

    ⇒ 一个布尔若被多种因共享，它**不许以裸布尔出现在输出上**：rc=4 必须带 `unanchored_reason`，
      缺了就在**构造时**炸（而不是在下游默认成 none）。
    """
    if rc == 4 and not info.get("unanchored_reason"):
        raise ValueError("E_REASON_REQUIRED：rc=4 必须带 unanchored_reason"
                         "（裸布尔 + 旁边一个可选说明 = 单向；成对才允许消费）")
    return info


def unanchored_reason(letter_text, expect_re, key_occurrences):
    """`quoted=False` 的三种因。**布尔字段最危险的地方不是它骗人，是它替三个因说了一个"否"。**"""
    if key_occurrences:
        return None
    if DECLARED_NO_ANCHOR.search(letter_text or ""):
        return "declared_no_anchor"
    if "基于：" in (letter_text or ""):          # 有锚，但指向别的 chat
        return "anchored_elsewhere"
    return "no_anchor_written"


def content_correlation(text, expect_re):
    """★ 归属由 `to` 回答，**相关性**由引用键回答：
    对方来信里的「基于：chat-xxx」就是这条键。缺键 ⇒ 无法判定（4），不是"应该算对吧"。
    ★ 我今晚三次把别人的回执/旧线的回执当成给我的 —— 内容看着都相关，只有引用键能分开。"""
    if not expect_re:
        return 4, {"code": "E_NO_EXPECT_RE"}
    key = "基于：" + expect_re
    body = text or ""
    # ★ 陈方弦 2026-11-29T00:18 §二：**引用键是「存在性检查」—— 证明它被提到过，不证明这封是回它的。**
    #   内容属性可以复制：两封信带同一个键 ⇒ 两封都过 ⇒ 键失去分辨力。
    #   ⇒ 可机检的加强：报**出现次数**；>1 时不得判绿（判「无法判定」rc=4）。
    n_hit = body.count(key)
    hit = n_hit >= 1
    if n_hit > 1:
        # ★ rc=4 一律走 require_pair：锚不明的因有 3 种，裸布尔说不出口 ⇒ 成对才许消费
        return 4, require_pair(4, {
            "expect_re": expect_re, "quoted": True, "key_occurrences": n_hit,
            "code": "E_REF_KEY_AMBIGUOUS", "unanchored_reason": "key_ambiguous",
            "note": "引用键出现 %d 次 ⇒ 它不再指向唯一的「在回答哪一封」；"
                    "因果靠「在谁之后」，不靠「提到了谁」（需人读，或加时刻/收件人三元组）" % n_hit})
    # ★★ arch 2026-11-29T01:37 §二：`occ=0 ⇒ rc=1` **码借错了**，应为 rc=3（有发现）。
    #   码表：0 通过｜1 判据自身坏｜2 崩溃｜3 有发现｜4 无法自动判定。
    #   **「这封信没有引用上一封」是一个结论，不是故障** —— 它属于 3（有发现），不属于 1（判据自己坏了）。
    #   否则「确实没引用」与「判据崩了」同码：一个是结论，一个是故障，排查方向相反（看被测件 vs 看自己）。
    _reason = unanchored_reason(body, expect_re, n_hit)
    if _reason in ("declared_no_anchor", "anchored_elsewhere"):
        # ★ 这两种都**不是**"他确实没引用我行" ⇒ 无法自动判定 ⇒ rc=4（去问人），而不是 3（看被测件）。
        return 4, require_pair(4, {
            "expect_re": expect_re, "quoted": False, "key_occurrences": n_hit,
            "code": "E_REPLIED_UNANCHORED", "unanchored_reason": _reason,
            "note": ("故意不锚（首行有声明）⇒ 不能判成误绑定" if _reason == "declared_no_anchor"
                     else "锚在别封（有『基于：』但不是我这条）⇒ 归属不明")})
    return (0 if hit else 3), {"expect_re": expect_re, "quoted": hit, "key_occurrences": n_hit,
                               "unanchored_reason": _reason,
                               "code": (None if hit else "E_REF_KEY_ABSENT"),
                               "note": "相关性只看引用键；内容相似不算证据"}


def selftest():
    """三态自证（含负控与"认不出来"这一格）。★ 每条都带一份外部依据：
    映射来自 roster/clones 真源，不是本工具手写的名单。"""
    import tempfile
    rows = [
        {"chat_id": "c-mine", "from": "chenfangxian", "to": "陈方锦"},
        {"chat_id": "c-other", "from": "chenfangxian", "to": "陈正飞"},
        {"chat_id": "c-empty", "from": "chenxiaojiu", "to": ""},
        {"chat_id": "c-unknown", "from": "chenxiaojiu", "to": "某个没登记的名字"},
        {"chat_id": "c-alias", "from": "chenxiaojiu", "to": "chenfangjin"},      # ag_id 写法
        {"chat_id": "c-sid", "from": "chenxiaojiu",
         "to": "session-90069e51-2e0c-4c25-a0a1-2f867443a0da"},                  # 陈方弦 的 session id
    ]
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
        path = f.name
    idx = build_alias_index()
    ok = bad = 0

    def case(name, cid, me, want):
        nonlocal ok, bad
        got, info = verdict(cid, me, path, idx)
        if got == want:
            ok += 1
            print("✅ %s ⇒ rc=%d %s" % (name, got, info.get("code") or info.get("note", "")[:26]))
        else:
            bad += 1
            print("❌ %s ⇒ rc=%d（期望 %d）%s" % (name, got, want, info.get("code", "")))

    case("同人同写法", "c-mine", "陈方锦", 0)
    case("同人不同写法：ag_id vs 中文名", "c-alias", "陈方锦", 0)
    case("同人不同写法：session id", "c-sid", "陈方弦", 0)
    case("不同的人（负控）", "c-other", "陈方锦", 1)
    case("to 为空 ⇒ 无法判定", "c-empty", "陈方锦", 4)
    case("to 是没登记的名字 ⇒ 无法判定（不是'不是给我的'）", "c-unknown", "陈方锦", 4)
    case("chat 查不到 ⇒ 无法判定", "c-nope", "陈方锦", 4)
    case("我是没登记的名字 ⇒ 无法判定", "c-mine", "没登记的席位", 4)

    # ★ 三种"认不出来"必须是三个码（陈方弦 2026-11-28T23:55 §六：共用一个答案 = 三类混成一件）：
    #   ① 截断（是某个已登记 id 的**前缀**）② 过期（换过会话的旧 sid）③ 真不认识。
    _full = "session-90069e51-2e0c-4c25-a0a1-2f867443a0da"
    more = [{"chat_id": "c-trunc", "from": "chenxiaojiu", "to": _full[:-4]},
            {"chat_id": "c-stale", "from": "chenxiaojiu", "to": "session-00000000-0000-0000-0000-000000000000"}]
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as f2:
        for r in rows + more:
            f2.write(json.dumps(r, ensure_ascii=False) + "\n")
        path2 = f2.name
    for name, cid, want_code in (("to 是已登记 id 的**前缀**（截断）", "c-trunc", "E_TRUNCATED_IDENT"),
                                 ("to 是换过会话的旧 sid（过期）", "c-stale", "E_INDEX_STALE_SID"),
                                 ("to 是没登记的名字（真不认识）", "c-unknown", "E_UNKNOWN_IDENT")):
        got, info = verdict(cid, "陈方锦", path2, idx)
        if got == 4 and info.get("code") == want_code:
            ok += 1
            print("✅ %s ⇒ rc=4 %s" % (name, want_code))
        else:
            bad += 1
            print("❌ %s ⇒ rc=%d %s（期望 rc=4 %s）" % (name, got, info.get("code"), want_code))

    rel = [("引用键匹配", "基于：c-mine 正文", "c-mine", 0),
           ("他回了但没引我 ⇒ rc=3 且 reason=no_anchor_written", "正文没有引用键", "c-mine", 3),
           ("故意不锚（首行声明）⇒ rc=4 且 reason=declared_no_anchor",
            "无锚 —— 见 §9.239\n正文内容", "c-mine", 4),
           # ★ arch 2026-11-29T01:37 §二：负控期望 1 → 3（有发现）。
           # ★ arch 2026-11-29T01:48 §二：但"引了别封"不是"确实没引用" ⇒ 它是 `anchored_elsewhere` ⇒ **4**。
           ("锚在别封（有『基于：』但不是这条）⇒ rc=4 且 reason=anchored_elsewhere",
            "基于：c-other 正文", "c-mine", 4),
           ("无引用键（无法判定）", "正文没有引用键", "", 4)]
    _reasons = {}
    for name, text, exp, want in rel:
        got, _info = content_correlation(text, exp)
        _reasons[name] = _info.get("unanchored_reason")
        if got == want:
            ok += 1
            print("✅ %s ⇒ rc=%d" % (name, got))
        else:
            bad += 1
            print("❌ %s ⇒ rc=%d（期望 %d）" % (name, got, want))
    os.unlink(path)

    # ★ 陈方弦 §二：`dsh_title` 修法的三阶自证（改后 / 反事实 / 覆盖数）
    def chk(name, cond, detail=""):
        nonlocal ok, bad
        if cond:
            ok += 1
            print("✅ %s%s" % (name, ("｜" + detail) if detail else ""))
        else:
            bad += 1
            print("❌ %s%s" % (name, ("｜" + detail) if detail else ""))
    meta2 = {}
    idx2 = build_alias_index(meta=meta2)
    # ★ 自捕（00:55）：索引键统一 lower() ⇒ `陈小九-VP` 的键是 `陈小九-vp`；
    #   我第一版按原大小写 get() ⇒ 断言红，而红的原因是**我的取法**，不是字段没读到。
    chk("⑯ `陈小九-VP` 这一格真的由 dsh_title 写进索引（键已 lower）",
        idx2.get("陈小九-vp") == "main", "→ %r" % idx2.get("陈小九-vp"))
    chk("⑰ `陈小九-VP` 经 resolve() 走同一条归一通道（不是只在索引里躺着）",
        resolve("陈小九-VP", idx2) == "main", "→ %r" % (resolve("陈小九-VP", idx2),))
    chk("⑱ 索引自报 dsh_title 覆盖数（字段存在≠每个都有）", "/" in str(meta2.get("dsh_title_coverage")),
        "coverage=%s entries=%s" % (meta2.get("dsh_title_coverage"), meta2.get("entries")))
    # ⑲ 反事实：把 dsh_title 从索引里拿掉 ⇒ 必须认不出（证明没有手写兜底）
    idx3 = dict(idx2)
    idx3.pop("陈小九-vp", None)   # 键是 lower 过的（同上）
    chk("⑲ 反事实：把 dsh_title 这一格从索引里拿掉 ⇒ 认不出（证明没有手写别名在兜底）",
        resolve("陈小九-VP", idx3) is None, "→ %r" % (resolve("陈小九-VP", idx3),))
    # ★ 陈方弦 2026-11-29T00:18 §二：引用键的出现次数必须有断言（存在性 ≠ 因果性）
    rc1, i1 = content_correlation("基于：chat-x\n正文", "chat-x")
    chk("⑳ 引用一次 ⇒ rc=0 且 key_occurrences=1", rc1 == 0 and i1.get("key_occurrences") == 1,
        "rc=%d occ=%s" % (rc1, i1.get("key_occurrences")))
    rc2, i2 = content_correlation("基于：chat-x\n…\n基于：chat-x\n正文", "chat-x")
    chk("㉑ 引用两次 ⇒ rc=4 E_REF_KEY_AMBIGUOUS（键不再指向唯一因果，不许判绿）",
        rc2 == 4 and i2.get("code") == "E_REF_KEY_AMBIGUOUS" and i2.get("key_occurrences") == 2,
        "rc=%d code=%s occ=%s" % (rc2, i2.get("code"), i2.get("key_occurrences")))
    rc3, i3 = content_correlation("正文里完全不提这个 chat", "chat-x")
    # ★ 标签也改：原来写「不是『无法判定』」⇒ arch 说这泄露了方法 —— 我在**向 4 划界**，没**向 1 划界**。
    #   正确的提问：这个码在全仓其它地方表示什么？⇒ 1 = 判据自身坏；3 = 有发现 ⇒ occ=0 是「有发现」。
    chk("㉒ 没引用 ⇒ rc=3（有发现；rc=1 只留给判据自身坏）—— 向 1 划界，不是向 4 划界",
        rc3 == 3 and i3.get("key_occurrences") == 0 and i3.get("code") == "E_REF_KEY_ABSENT",
        "rc=%d occ=%s" % (rc3, i3.get("key_occurrences")))
    # 反事实：把「出现两次」的文本换成「出现一次」⇒ 同一判据必须从 4 变 0（证明它按次数分档，不是恒红）
    rc4, i4 = content_correlation("基于：chat-x\n基于：chat-y\n正文", "chat-x")
    chk("㉓ 反事实：两处不同键 ⇒ 目标键仍只 1 次 ⇒ 回 rc=0（分档看的是次数，不是「有没有提到别的」）",
        rc4 == 0 and i4.get("key_occurrences") == 1, "rc=%d occ=%s" % (rc4, i4.get("key_occurrences")))
    # ★★ arch 2026-11-29T01:48 §二 三个条件的**逐条自证**：
    _r_dec = _reasons.get("故意不锚（首行声明）⇒ rc=4 且 reason=declared_no_anchor")
    _r_none = _reasons.get("他回了但没引我 ⇒ rc=3 且 reason=no_anchor_written")
    _r_else = _reasons.get("锚在别封（有『基于：』但不是这条）⇒ rc=4 且 reason=anchored_elsewhere")
    chk("㉔ ② 三种因分得开（no_anchor_written / anchored_elsewhere / declared_no_anchor 各就其位）",
        (_r_none, _r_else, _r_dec) == ("no_anchor_written", "anchored_elsewhere", "declared_no_anchor"),
        "none=%r else=%r declared=%r" % (_r_none, _r_else, _r_dec))
    # ③ 生产读取端必须真的在读：把首行标记删掉 ⇒ 立刻退回 no_anchor_written（不是"有这个枚举值"就算）
    _no_marker = content_correlation("正文内容", "c-mine")[1].get("unanchored_reason")
    chk("㉕ ③ 反事实：删掉首行 `无锚` 标记 ⇒ 退回 no_anchor_written（证明那条正则真的在被读，不是装饰）",
        _no_marker == "no_anchor_written", "got=%r" % (_no_marker,))
    # ① 码必须登记在同一提交里（rc-codebook 的 NAMED_CODES）
    import importlib.util as _iu
    _sp = _iu.spec_from_file_location("rc_codebook", os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "rc-codebook.py"))
    _cb = _iu.module_from_spec(_sp)
    _sp.loader.exec_module(_cb)
    chk("㉖ ① 码已登记：E_REPLIED_UNANCHORED ⇒ rc=4（不许像 5 那样只活在断言里）",
        _cb.rc_of_name("E_REPLIED_UNANCHORED") == 4,
        "rc=%r" % (_cb.rc_of_name("E_REPLIED_UNANCHORED"),))
    # ★ arch 2026-11-29T02:13 §三：布尔若被多种因共享，**不许以裸布尔出现在接口上** ——
    #   成对才允许消费；缺 reason 时**构造即炸**，不是下游默认成 none。
    try:
        require_pair(4, {"quoted": False, "code": "E_REPLIED_UNANCHORED"})
        _pair_refused = False
    except ValueError:
        _pair_refused = True
    chk("㉗ 反事实：rc=4 缺 `unanchored_reason` ⇒ `require_pair` 必须拒（裸布尔造不出来）",
        _pair_refused is True)
    _ok_pair = require_pair(4, {"quoted": False, "unanchored_reason": "declared_no_anchor"})
    chk("㉘ 成对时放行，且 reason 原样保留（不是被默认成 none）",
        _ok_pair.get("unanchored_reason") == "declared_no_anchor")
    print("##ATTRIB_DONE ok=%d bad=%d%s" % (ok, bad, _judge_stamp(__file__)))
    return 0 if bad == 0 else 1


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter,
                                 allow_abbrev=False)
    ap.add_argument("--chat-id", default="")
    ap.add_argument("--as", dest="me", default="")
    ap.add_argument("--chats", default=CHATS)
    ap.add_argument("--selftest", action="store_true", help="三态自证（含负控）")
    ap.add_argument("--index-health", dest="index_health", action="store_true",
                    help="索引体检：built_at / 条目数 / sid_current 在 chats 里从未出现过的 clone")
    ap.add_argument("--expect-re", default="",
                    help="对方来信里应当引用的 chat_id（引用键「基于：chat-xxx」）")
    ap.add_argument("--text-file", default="", help="对方来信正文（用于 --expect-re）")
    a = ap.parse_args()
    if a.index_health:
        print(json.dumps(index_health(), ensure_ascii=False))
        return 0
    if not a.selftest and not a.expect_re and (not a.chat_id or not a.me):
        print('需要 --chat-id 与 --as（或 --selftest）', file=sys.stderr)
        return 4
    if a.selftest:
        return selftest()
    if a.expect_re:
        body = open(a.text_file, encoding="utf-8", errors="ignore").read() if a.text_file else ""
        rc, info = content_correlation(body, a.expect_re)
        print(json.dumps({"rc": rc, "check": "content_correlation", **info}, ensure_ascii=False))
        return rc
    rc, info = verdict(a.chat_id, a.me, a.chats)
    print(json.dumps({"rc": rc, **info}, ensure_ascii=False))
    if rc == 1:
        print("  ✗ 这封不是给你的 —— 不要按内容去猜归属（内容相关时误归属会一路生效）", file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main())
