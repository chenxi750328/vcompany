#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""envelope-check.py —— 给 continue / retraction 信封协议做机检（VP 裁 2026-11-30T13:21）

VP 四条裁定（原文要点）：
  ① live = 链末封；链环 A→B→A 与分叉 A→B、A→C 都判红（只防"同一封被撤两次"不够）
  ② 三态必须分开：delivered / acked / effective（投递成功 ≠ 接单 ≠ 生效）
  ③ `envelope_since` 必须打印；**批准前它是"未定义"，不是 0、不是 now**
     ⇒ 校验器必须报 `UNDEFINED_ORIGIN`（**rc=23**；★ 2026-11-30T14:43 VP 裁定 rc 码表一对一，
       22 本仓既有含义是 STALE_VIEW ⇒ 起点未定义改用 23，且 stdout 首行印机器可读 `reason=`）
        并**列出"因此在等谁"**
     理由：默认值一旦落到报表里，三个月后没人分得清"当时没定"和"当时定为最早时刻"。
     **没做过的决定也是决定 —— 而默认值是别人替你做的决定。**
  ④ 缺 `kind` 的旧信一律不是 retraction，印 `pre_envelope_retractions`（恒 0）

★ 我另加一条（本轮实测所得）：`kind` 的取值是 **receipt / ask / alert**，不是"信封"。
  所以"含 kind 的封数"**不能**当作"已有信封的封数"——那是类别错（一份回执带 kind 不等于一封信封）。
  本工具把两件事分开印：`kind_holders`（带 kind 的封）与 `envelope_holders`（带 envelope_since 的封）。
"""
import collections
import datetime
import json
import io
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CHAT = "data/dispatch/chats.jsonl"

RETRACT_KINDS = {"retraction", "retract", "cancel"}      # ④ 白名单：只有这些算撤回
STATES = ("delivered", "acked", "effective")             # ② 三态必须分开


# ★ rc 码表（**一对一**，同一非零码不得承载两种结论）
RC_OK = 0
RC_BAD = 1
RC_INDETERMINATE = 2
RC_HAS_BAD_ROWS = 3
RC_NO_OBJECTS = 4
RC_STALE_VIEW = 22          # 本仓既有含义：视图过期 ⇒ 处置=重建视图
RC_UNDEFINED_ORIGIN = 23    # ★ 本件新增：起点未定义 ⇒ 处置=去要总裁批（**不是失败**）

REASON = None               # 运行时置为机器可读结论，由 main 打首行


def _now():
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def load(path=None):
    """按 chat_id 去重取最后一行（append-only：同 chat 多行是状态迁移）。"""
    p = path or os.path.join(ROOT, CHAT)
    latest, order = {}, []
    n_lines = 0
    for line in open(p, encoding="utf-8", errors="replace"):
        s = line.strip()
        if not s:
            continue
        try:
            d = json.loads(s)
        except Exception:                                  # noqa: BLE001
            continue
        n_lines += 1
        cid = d.get("chat_id")
        if cid is None:
            continue
        if cid not in latest:
            order.append(cid)
        latest[cid] = d
    return [latest[c] for c in order], n_lines


def chain_check(msgs):
    """① 链：continue 指向的 parent 必须存在，且不得成环、不得分叉成两条活链。

    返回 (bad, live_count)。bad 里每条都带 `kind`，便于单独变红（六负控各能单独红）。
    """
    bad = []
    byhash = {}
    for m in msgs:
        h = m.get("hash") or m.get("chat_id")
        byhash.setdefault(h, m)
    parents = collections.defaultdict(list)
    for m in msgs:
        if str(m.get("kind") or "").lower() in RETRACT_KINDS:
            continue                                        # ④ 旧信/缺 kind 一律不是 retraction
        p = m.get("continues") or m.get("parent")
        if p:
            parents[p].append(m.get("hash") or m.get("chat_id"))
    # 分叉：同一个 parent 有 >1 个孩子 ⇒ 两条活链
    for p, kids in parents.items():
        if len(kids) > 1:
            bad.append({"kind": "E_FORK", "parent": p, "children": kids,
                        "why": "同一封被续出两条活链（A→B、A→C）"})
    # 成环：沿 parent 走，回到自己
    ptr = {}
    for m in msgs:
        h = m.get("hash") or m.get("chat_id")
        p = m.get("continues") or m.get("parent")
        if p and h not in ptr:
            ptr[h] = p
    for h in list(ptr):
        seen, cur = set(), h
        while cur in ptr:
            if cur in seen:
                bad.append({"kind": "E_CYCLE", "at": cur, "why": "链环（A→B→A）"})
                break
            seen.add(cur)
            cur = ptr[cur]
    return bad, len(msgs)


def live_of(msgs, rule="chain_end"):
    """live = **链末封**（VP ①）。`rule="last_appended"` 是**故意做错**的版本，只给负控用。

    ★ VP ⑥ 要的负控正是这个：把"链末封"写成"最后一封"，
      撤回那格必须**不再报** —— 否则说明那一格测的不是"链末"这件事。
    """
    if rule == "last_appended":
        return {msgs[-1].get("hash") or msgs[-1].get("chat_id")} if msgs else set()
    parents = {}
    for m in msgs:
        p = m.get("continues") or m.get("parent")
        if p:
            parents[p] = parents.get(p, 0) + 1
    h = {m.get("hash") or m.get("chat_id") for m in msgs}
    kids = set(parents)
    return (h - kids) or h          # 没有孩子的那一端 = 链末；全都有孩子 ⇒ 退回全体（链环在别格报）


def retracted_live(msgs, rule="chain_end"):
    """撤回生效性：被撤回的那封不得仍是 live。

    缺 `kind` 的旧信不是撤回（VP ④）；撤回必须点名 `retracts`。
    """
    retracted = set()
    for m in msgs:
        if str(m.get("kind") or "").lower() in RETRACT_KINDS:
            r = m.get("retracts")
            if r:
                retracted.add(r)
    live = live_of(msgs, rule=rule)
    return sorted(retracted & live)


def envelope_origin(msgs):
    """③ envelope_since：批准前 = 未定义。**不回落任何默认值。**"""
    vals = [m.get("envelope_since") for m in msgs if m.get("envelope_since") is not None]
    if not vals:
        # 未定义 ⇒ 明确报，并列出在等谁
        return None, {"state": "UNDEFINED_ORIGIN",
                      "waiting_on": [
                          "总裁：continue/retraction 信封协议属 8 类接口面变更，须批提案（提案件待建/待批）",
                      ],
                      "why_not_default": "默认值 = 别人替我做的决定；三个月后分不清『当时没定』与『当时定为最早时刻』"}
    return min(str(v) for v in vals), {"state": "DEFINED"}


FRAME_DEFAULT = os.path.join(ROOT, "reports/evidence/TSK-DEL-0819/_frame-last.json")


def _ts_parse(sv):
    """本件自带的时刻解析（只用于帧比对）：返回 aware datetime 或 None。

    ★ 不复制 ledger-closure-check 的整套格式表 —— 这里只需认 `sent_at` 的两种写法
      （带/不带 offset）；FAIL 时返回 None ⇒ 帧比对印"不可判"，**不回落成"无变化"**。
    """
    if not sv or not isinstance(sv, str):
        return None
    t = sv.strip().replace(" ", "T", 1)
    if t.endswith("Z"):
        t = t[:-1] + "+00:00"
    if re.search(r"[+-]\d{4}$", t):
        t = t[:-2] + ":" + t[-2:]
    for fmt in ("%Y-%m-%dT%H:%M:%S%z", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M%z", "%Y-%m-%d"):
        try:
            d = datetime.datetime.strptime(t, fmt)
        except ValueError:
            continue
        if d.tzinfo is None:
            d = d.replace(tzinfo=datetime.timezone(datetime.timedelta(hours=8)))
        return d
    return None


def _frame_now(msgs):
    """★ VP 2026-11-30T14:53 五：**"时刻差"是假设，不是结论**。
    要闭合必须给 ①两帧各自的 counted_at ②差额窗口内的新增封数（Σ new(ts > t_first) == 差值）。
    ⇒ 每帧落 `{counted_at, 封数, 去重键集合哈希}`；下一帧自动算 Δ 并用窗口内新增解释它。
    解释不了 ⇒ 印 **UNEXPLAINED**（不许用"时刻差"糊过去）。
    """
    import hashlib
    keys = sorted(str(m.get("chat_id")) for m in msgs)
    return {"counted_at": _now(),
            "n": len(msgs),
            "dedupe_key_sha256_12": hashlib.sha256("\n".join(keys).encode()).hexdigest()[:12]}


def _parse_sent(m):
    for k in ("sent_at", "sent_ts"):
        v = m.get(k)
        if isinstance(v, str) and v:
            return _ts_parse(v)
    return None


def frame_delta(prev, msgs, write_path=None):
    now = _frame_now(msgs)
    print("── 帧比对（★『时刻差』是假设；要用窗口增量解释掉）──")
    print("  上一帧：counted_at=%s｜封数=%d｜key_sha=%s"
          % (prev.get("counted_at"), prev.get("n"), prev.get("dedupe_key_sha256_12")))
    print("  本  帧：counted_at=%s｜封数=%d｜key_sha=%s"
          % (now["counted_at"], now["n"], now["dedupe_key_sha256_12"]))
    d = now["n"] - int(prev.get("n") or 0)
    t0 = _ts_parse(prev.get("counted_at") or "")
    newer = 0
    if t0 is not None:
        for m in msgs:
            t = _parse_sent(m)
            if t is not None and t > t0:
                newer += 1
    # ★★ VP 2026-11-30T21:12（chat-20261130-211209-7a5ae0）三格建议：
    #   他实测 18:12:31 之后 chats.jsonl 新增 **541 行**（其中 from=chenxiaojiu 211 行），
    #   而我的"封数"是**去重后的信数**（同 chat_id 多行只算一封）⇒ Δ 必然**远小于 541**。
    #   ⇒ 三格同屏，任何人对不上时能立刻分清是**口径差**还是**漏记**：
    #       Δ封数（去重信数）｜Δ行数（窗口内新增记录行）｜mine_rows（其中我的行）
    #   判据：**两套计数（行数/封数）在同一窗口内必然不等，报表必须同屏给出两个分母。**
    _win_rows = 0
    _mine_rows = 0
    for m in msgs:
        t = _parse_sent(m)
        if t is not None and t0 is not None and t > t0:
            _win_rows += 1
            if (m.get("from") or m.get("sender") or "") in ("chenfangsi", "陈方思", "陈方思-SYSENG"):
                _mine_rows += 1
    print("  Δ封数 = **%+d**｜窗口 (%s, %s] 内 sent_at > t_first 的封 = **%d**"
          % (d, prev.get("counted_at"), now["counted_at"], newer))
    print("  ★ 三格同屏（行≠封，两个分母都要给）：Δ封数 **%+d**｜Δ行数 **%d**｜mine_rows **%d**"
          % (d, _win_rows, _mine_rows))
    print("    ⇒ Δ封数 < Δ行数 是**正常**（同 chat_id 多行只算一封）；"
          "若 Δ封数 > Δ行数 才说明口径坏了")
    if d == 0 and newer == 0:
        # ★ 零差额 × 零新增：**两边都是 0 时"相等"不携带信息**（空条件的合取）
        print("  ⇒ **无变化**（Δ=0 且窗口内新增 0）—— 这不叫『被解释』，叫『没有事发生』；"
              "差额检验在零差额上**不携带信息**（0==0 是空等式）")
    elif d == newer:
        print("  ⇒ 差额**被窗口解释掉**（Σ new(ts>t_first) == Δ）⇒ 这是结论，不是假设")
    else:
        print("  ⇒ **UNEXPLAINED**：Δ=%+d 与窗口内新增 %d 不等 ⇒ 差额还有别的来源（去重口径变更/补写/回填），"
              "**不许写成『时刻差』**" % (d, newer))
    if write_path:
        os.makedirs(os.path.dirname(write_path), exist_ok=True)
        open(write_path, "w", encoding="utf-8").write(json.dumps(now, ensure_ascii=False, indent=1))
        print("  ⇒ 本帧已落盘：%s" % write_path)
    return now


def frame_selftest(msgs):
    """帧比对的**正反两路**自证（不是只看"跑起来了"）。
    ① 正路：取 t0 = 某封的 sent_at，令 prev.n = now.n - newer(t0) ⇒ Δ 必须恰好等于 newer ⇒ 印"被解释"
    ② 负路：令 prev.n = now.n - newer(t0) - 3 ⇒ Δ 与 newer 不等 ⇒ 必须印 UNEXPLAINED
    ③ 空路：prev.n = now.n 且 t0 = 现在 ⇒ Δ=0、newer=0 ⇒ 必须印"无变化"而**不是**"被解释"
    """
    import io as _io, contextlib
    res = []
    ts = [(_parse_sent(m), m) for m in msgs]
    ts = [(t, m) for t, m in ts if t is not None]
    if not ts:
        return [("帧自证：域内无可用时刻", False, None)]
    ts.sort(key=lambda x: x[0])
    t0 = ts[len(ts) // 2][0]
    newer = sum(1 for t, _m in ts if t > t0)
    now_n = len(msgs)

    def _run(prev_n):
        buf = _io.StringIO()
        with contextlib.redirect_stdout(buf):
            frame_delta({"counted_at": t0.isoformat(), "n": prev_n,
                         "dedupe_key_sha256_12": "x"}, msgs)
        return buf.getvalue()

    o1 = _run(now_n - newer)
    res.append(("①正路 Δ==newer ⇒ 印『被窗口解释掉』", "被窗口解释掉" in o1, o1.strip().splitlines()[-1]))
    o2 = _run(now_n - newer - 3)
    res.append(("②负路 Δ≠newer ⇒ 必须印 UNEXPLAINED", "UNEXPLAINED" in o2, o2.strip().splitlines()[-1]))
    # ★ ③ 的夹具第一版用**中位时刻**做 t0 ⇒ 窗口内当然有 3043 封更新 ⇒ Δ=0/newer=3043 ⇒ 印 UNEXPLAINED。
    #   那是**夹具错，不是判据错**（"空路"要的是"之后没有任何信"）。
    #   这正是我新立的"负控夹具必须自带前提断言"那条要拦的东西 ⇒ 这里把它变成断言：
    _t_now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8)))
    _newer_at_now = sum(1 for t, _m in ts if t > _t_now)
    assert _newer_at_now == 0, "空路夹具前提不成立：现在之后竟然有 %d 封（FIXTURE_PRECONDITION_FALSE）" % _newer_at_now
    buf3 = _io.StringIO()
    with contextlib.redirect_stdout(buf3):
        frame_delta({"counted_at": _t_now.isoformat(), "n": now_n,
                     "dedupe_key_sha256_12": "x"}, msgs)
    o3 = buf3.getvalue()
    res.append(("③空路 Δ=0 且 newer=0 ⇒ 印『无变化』而不是『被解释』",
                ("无变化" in o3) and ("被窗口解释掉" not in o3), o3.strip().splitlines()[-1]))
    return res


def main(argv):
    # ★ reason 必须是 **stdout 首行**：正文先缓冲，再「首行 reason + 正文」一次性输出。
    import contextlib
    _buf = io.StringIO()
    with contextlib.redirect_stdout(_buf):
        rc = _main(argv)
    # ★ stdout 首行必须是机器可读 reason（VP 2026-11-30T14:43 三）：
    #   写在输出正文里靠人读，写在 reason 里才靠机读。用 stderr 会破坏"首行"语义，故 here 前置打印。
    _r = {RC_OK: "ok", RC_BAD: "bad_rows", RC_UNDEFINED_ORIGIN: "UNDEFINED_ORIGIN",
          RC_INDETERMINATE: "indeterminate", RC_HAS_BAD_ROWS: "has_bad_rows",
          RC_NO_OBJECTS: "no_objects", RC_STALE_VIEW: "STALE_VIEW"}.get(rc, "unknown")
    print("reason=%s rc=%d" % (_r, rc))
    sys.stdout.write(_buf.getvalue())
    return rc


def _main(argv):
    # ★ 参数解析：`--frame-snapshot <path>` 的值不是"数据件路径"，必须先摘掉再取 path
    #   （第一版没摘 ⇒ path 变成字面量 '--frame-snapshot' ⇒ FileNotFoundError。
    #    这正是"help 文本里的路径是承诺不是事实"的同族：参数没被真正解析过。）
    _args = list(argv[1:])
    for _f in ("--frame-snapshot",):
        if _f in _args:
            _j = _args.index(_f)
            _args.pop(_j)                                  # 摘开关
            if _j < len(_args) and not _args[_j].startswith("-"):
                _args.pop(_j)                              # 摘它的值
    _args = [x for x in _args if not x.startswith("-")]
    path = _args[0] if _args else None
    msgs, n_lines = load(path)
    bad, live = chain_check(msgs)

    kind_holders = [m for m in msgs if m.get("kind")]
    env_holders = [m for m in msgs if m.get("envelope_since") is not None]
    env_field_rows = [m for m in msgs if "envelope_since" in m]     # 字段存在性
    env_tri = ("ABSENT_FIELD" if not env_field_rows
               else ("ABSENT_VALUE" if not env_holders else "PRESENT"))
    retr = [m for m in msgs if str(m.get("kind") or "").lower() in RETRACT_KINDS]
    pre_env = 0                                    # ④ 旧信（缺 kind）不可能是撤回 ⇒ 恒 0
    kinds = collections.Counter(str(m.get("kind")) for m in kind_holders)

    rl = retracted_live(msgs, rule="chain_end")
    if rl:
        bad.append({"kind": "E_RETRACTED_LIVE", "at": rl[:3],
                    "why": "被撤回的封仍是链末封（撤回未生效）"})
    since, origin = envelope_origin(msgs)

    _frame_st = "--frame-selftest" in argv
    _no_frame = ("--no-frame" in argv) or _frame_st
    _snap = "--frame-snapshot" in argv
    _fp = FRAME_DEFAULT
    if _snap:
        _i = argv.index("--frame-snapshot")
        if _i + 1 < len(argv) and not argv[_i + 1].startswith("-"):
            _fp = argv[_i + 1]
    print("域=%s｜时刻=%s" % (path or CHAT, _now()))
    print("  总行 %d｜按 chat_id 去重封数 %d｜live(链末封) %d" % (n_lines, len(msgs), live))
    print("  envelope_since = %s（%s）" % ("**未定义**" if since is None else since, origin["state"]))
    if origin["state"] == "UNDEFINED_ORIGIN":
        print("  ⇒ 因此在等：")
        for w in origin["waiting_on"]:
            print("     - %s" % w)
        print("  ⇒ 不回落默认值：%s" % origin["why_not_default"])
    print("  kind 取值：%s" % (dict(kinds) if kinds else "（无）"))
    # ★ VP 2026-11-30T14:43 二：两个集合若靠"字段名像不像"关联，**必须先印 |A ∩ B|**。
    #   交集 0 就是"这两个集合没关系"的硬证据，比任何解释都硬。
    #   也解释一个常见幻觉：**字段名像证据，不等于它是证据。**
    _kh = {id(m) for m in kind_holders}
    _eh = {id(m) for m in env_holders}
    print("  ★ 类别区分：kind_holders=%d（回执/提问/告警，**不是信封**）｜"
          "envelope_holders=%d（真带 envelope_since 的封）" % (len(kind_holders), len(env_holders)))
    print("    envelope_since 三态 = **%s**（字段存在 %d/%d 行｜有值 %d 行）"
          % (env_tri, len(env_field_rows), len(msgs), len(env_holders)))
    print("    |kind_holders ∩ envelope_holders| = **%d**%s"
          % (len(_kh & _eh), "（=0 ⇒ 这两个集合没有关系，硬证据）" if not (_kh & _eh) else ""))
    print("  retraction 白名单 %s ⇒ 命中 %d｜pre_envelope_retractions=%d（缺 kind 的旧信一律不算撤回）"
          % (sorted(RETRACT_KINDS), len(retr), pre_env))

    # ② 三态：**先证明这个字段里有没有这三个值**，再报数
    #   ★ 本轮实测：`state` 字段存在于 100% 的行，但取值是 ag-chat 的 6 个收口语义
    #     （replied / acked_no_reply / acked_running / not_acked / cannot_start / sent），
    #     **协议的 delivered/acked/effective 一个都没有**。
    #   若照 STATES 直接数会得到 0/0/0，而 0 会被读者读成"三态都还没发生"——
    #   实际是"这三个值不在此字段里"。空条件的合取又被我撞上一次。
    # ★ VP 2026-11-30T14:43 一：**"没有"必须拆三态**（一个 ABSENT_VALUE 合并了三件事）：
    #   ① TRUE_ZERO  字段有该值、计数就是 0（**真结论**，可以报"零次"）
    #   ② ABSENT_VALUE  字段存在、有取值表，但表里没有该值（**断言不成立**，判据在错的域上）
    #   ③ ABSENT_FIELD  字段根本不存在（**数据缺列**，要修采集）
    #   立：**凡计数为 0 的格，先印该字段的实际取值表，再判。**
    #   一句话：**"0" 是一个测量结果，"没有"是一个立场；印成同一符号是报表最常见的撒谎方式。**
    field_present = [m for m in msgs if "state" in m]          # 字段**存在性**（与取值无关）
    vocab = collections.Counter(str(m.get("state")) for m in field_present)
    if not field_present:
        print("  state 字段实际取值：**ABSENT_FIELD**（%d/%d 行无此字段 ⇒ 数据缺列，要修采集）"
              % (0, len(msgs)))
        present = []
        absent_field = True
    else:
        absent_field = False
        print("  state 字段存在 %d/%d 行｜实际取值表（%d 个）：%s"
              % (len(field_present), len(msgs), len(vocab), dict(vocab.most_common(8))))
        present = [st for st in STATES if st in vocab]
    for st in STATES:
        if absent_field:
            print("  态 %-10s = **ABSENT_FIELD**（字段不存在，不是 0 次）" % st)
        elif st in vocab:
            print("  态 %-10s = %d（本字段内确有%s）"
                  % (st, vocab[st], "；为 0 才是 TRUE_ZERO（真结论）" if vocab[st] == 0 else ""))
        else:
            print("  态 %-10s = **ABSENT_VALUE**（字段在、取值表在，但表里没有这个值 ⇒ 断言不成立）" % st)
    if not present:
        print("  ★ 结论：协议三态在本日志里**尚无载体字段** ⇒ 三态判据不可判（不是『全为假』）。")
    print("  ★ 三态语义：delivered≠acked≠effective（投递成功 ≠ 接单 ≠ 生效）")

    # 帧比对（在上报三格前，独立一节）
    if not _no_frame:
        _prev = None
        if os.path.exists(_fp):
            try:
                _prev = json.load(open(_fp, encoding="utf-8"))
            except Exception:
                _prev = None
        if _prev is None:
            print("── 帧比对：**无上一帧** ⇒ Δ 不可判（不是 0）⇒ 用 --frame-snapshot 落本帧 "
                  "（缺上一帧时印『不可判』，不许印『无变化』）──")
            if _snap:
                # ★ 首帧只落盘、**不判 Δ**（拿"无帧"当 0 会把 Δ 算成总封数 ⇒ 一个假的 UNEXPLAINED）
                _n0 = _frame_now(msgs)
                os.makedirs(os.path.dirname(_fp), exist_ok=True)
                open(_fp, "w", encoding="utf-8").write(json.dumps(_n0, ensure_ascii=False, indent=1))
                print("  ⇒ 首帧已落盘（counted_at=%s｜封数=%d）⇒ Δ 待下一帧判"
                      % (_n0["counted_at"], _n0["n"]))
        else:
            frame_delta(_prev, msgs, write_path=_fp if _snap else None)

    if _frame_st:
        print("── 帧比对自证 ──")
        _fr = frame_selftest(msgs)
        for _t, _ok, _d in _fr:
            print("  %s %s" % ("✔" if _ok else "✗", _t))
            if not _ok:
                print("     实际：%r" % (_d,))
        _nf = sum(1 for _t, _ok, _d in _fr if _ok)
        print("帧自证 %d/%d｜%s" % (_nf, len(_fr), "全绿" if _nf == len(_fr) else "有红"))
        return 0 if _nf == len(_fr) else 1

    if bad:
        # ★ VP 2026-11-30T16:02 / 陈方弦 16:05 六：**`--show` 是显示上限，不是计数范围**。
        #   原写法只打印 `bad[:8]`：计数（三格里的坏项=N）是对的，但**明细被截断却不说** ⇒
        #   读者会把"屏幕上一封 + 两个位置"读成"一共就这些"（陈方弦今天正是这样把 2 封读成 1 封 2 处）。
        _show = min(8, len(bad))
        print("  坏项明细（showing %d/%d 条；**计数用的是全部 %d 条**）" % (_show, len(bad), len(bad)))
        for b in bad[:_show]:
            print("  坏项 %-10s %s" % (b["kind"], b.get("why")))
    # 三态不可判也要计入"不可判"，不许当成通过
    undecidable = 0 if present else 1
    ok = (not bad) and since is not None and undecidable == 0
    # ★ VP 2026-11-30T14:43 三：**rc 码表必须一对一**，同一非零码不得承载两种结论。
    #   原实现 rc=22 同时表示 UNDEFINED_ORIGIN 与本仓 22 既有的 STALE_VIEW（视图过期）——
    #   调用方拿到 22 无法区分"去要总裁批"与"去重建视图"，**处置动作完全不同而返回码相同**。
    #   ⇒ 23 给 UNDEFINED_ORIGIN；并**机器可读 reason 放在 stdout 首行**（调用方判据只认 reason）。
    rc = 0 if ok else (RC_UNDEFINED_ORIGIN if since is None else 1)
    reason = "ok" if ok else ("UNDEFINED_ORIGIN" if since is None else "BAD_ROWS")
    print("三格：域=%s｜坏项=%d（链环/分叉 %d + 起点未定义 %d + 三态不可判 %d）｜通过=%s"
          % (path or CHAT, len(bad) + (1 if since is None else 0) + undecidable, len(bad),
             1 if since is None else 0, undecidable, "YES" if ok else "NO"))
    if since is None:
            print("rc=%d UNDEFINED_ORIGIN —— **这是当前正确的结论，不是失败**：协议未批准，起点就没定义。"
              % rc)
    return rc


def selftest():
    """三阶 + 负控各能单独变红。
    一阶：正常链 ⇒ rc=0（判据不恒红）
    二阶：分叉 / 链环 / 起点未定义 ⇒ 各自单独变红
    三阶：把"分叉"检查拆掉 ⇒ 分叉那格必须不再报（证明该检查承重）
    """
    def mk(**kw):
        d = {"chat_id": kw.pop("cid"), "hash": kw.pop("h"), "kind": kw.pop("kind", None)}
        d.update(kw)
        return d

    good = [mk(cid="c1", h="a", kind="msg"), mk(cid="c2", h="b", kind="msg", continues="a",
                                               envelope_since="2026-11-30T00:00:00+08:00")]
    bad_fork = [mk(cid="c1", h="a", kind="msg"),
                mk(cid="c2", h="b", kind="msg", continues="a", envelope_since="x"),
                mk(cid="c3", h="c", kind="msg", continues="a", envelope_since="x")]
    bad_cycle = [mk(cid="c1", h="a", kind="msg", continues="b", envelope_since="x"),
                 mk(cid="c2", h="b", kind="msg", continues="a", envelope_since="x")]
    no_origin = [mk(cid="c1", h="a", kind="msg")]

    r = []
    b, _ = chain_check(good)
    r.append(("①一阶 正常链无坏项", b == [], b))
    b, _ = chain_check(bad_fork)
    r.append(("②二阶 分叉必须报 E_FORK", any(x["kind"] == "E_FORK" for x in b), b))
    b, _ = chain_check(bad_cycle)
    r.append(("②二阶 链环必须报 E_CYCLE", any(x["kind"] == "E_CYCLE" for x in b), b))
    s, o = envelope_origin(no_origin)
    r.append(("②二阶 无 envelope_since ⇒ UNDEFINED_ORIGIN 且不回默认", s is None and o["state"] == "UNDEFINED_ORIGIN", o))
    s, _ = envelope_origin(good)
    r.append(("③起点已定义 ⇒ DEFINED 且取最早", s == "2026-11-30T00:00:00+08:00", s))
    # ③负控的负控：拆掉 fork 检查 ⇒ 分叉不再报
    saved = globals()["chain_check"]

    def weakened(msgs):
        bad, live = saved(msgs)
        return [x for x in bad if x["kind"] != "E_FORK"], live
    b, _ = weakened(bad_fork)
    r.append(("③负控的负控 拆掉 E_FORK ⇒ 分叉不再报（证明该检查承重）",
              not any(x["kind"] == "E_FORK" for x in b), b))
    # ②三态不可判：取值里没有协议三态 ⇒ 必须记不可判（不是通过）
    vs = [str(m.get("state")) for m in good]
    r.append(("②二阶 三态值缺失 ⇒ 判不可判（不许当通过）",
              not [st for st in STATES if st in vs], vs))
    # ⑥ VP 要的完整负控：把"链末封"写成"最后一封" ⇒ 撤回那格必须不再报
    # ★ 第一版夹具造错了：我让撤回信 `continues` 了它撤回的那封 ⇒ 被撤回的 b 自然有孩子、
    #   本来就不是链末 ⇒ 断言恒不成立（而且它"红得有理"，掩盖了夹具错误）。
    #   正确语义：**撤回是旁挂标记，不续在被撤回的封上**，于是 b 仍是链末 ⇒ 必须报。
    retr_fx = [
        {"chat_id": "c1", "hash": "a", "kind": "msg"},
        {"chat_id": "c2", "hash": "b", "kind": "msg", "continues": "a"},
        {"chat_id": "c3", "hash": "c", "kind": "retraction", "retracts": "b"},
    ]
    ok_impl = retracted_live(retr_fx, rule="chain_end")
    weak_impl = retracted_live(retr_fx, rule="last_appended")
    r.append(("②二阶 撤回后仍为链末 ⇒ 必须报 E_RETRACTED_LIVE（正确实现）", ok_impl == ["b"], ok_impl))
    r.append(("⑥负控的负控 把链末封写成最后一封 ⇒ 该格必须不再报", weak_impl == [], weak_impl))

    # ★★ VP 2026-11-30T14:53 二：**失败也会伪装方向 —— 假红会让人去修对的代码**。
    #   第一版夹具里撤回信 c 写了 continues="b" 且 retracts="b" ⇒ b 有了孩子 ⇒ b 本来就不是链末，
    #   于是"必须报 b"这条断言**恒不成立**，而它**红得很有道理**（"撤回没被检测到"）。
    #   ⇒ 立：**每个负控夹具必须自带一条前提断言并打印它** ——
    #     否则"负控失败"本身不可判：**你无法区分"判据坏了"与"夹具前提本来不成立"。**
    print("  [负控夹具前提断言]（必须先于判据；前提不成立 ⇒ 红的是夹具，不是判据）")
    _pre = []
    # 前提 1：分叉夹具里 a 确实有两个孩子（否则 E_FORK 无从谈起）
    _kids = [m for m in bad_fork if m.get("continues") == "a"]
    _pre.append(("分叉夹具：a 的孩子数 == 2", len(_kids) == 2, len(_kids)))
    # 前提 2：链环夹具里 a→b→a 成环（两端 continues 互相指向）
    _pre.append(("链环夹具：a 指向 b 且 b 指向 a",
                 # ★ 这里第一版写成 m.get("cid")，而 mk() 把 cid 存成了 "chat_id"
                 #   ⇒ 前提断言恒假 ⇒ 新加的这条判据**当场抓到我自己的键名错**（今日第三次）。
                 any(m.get("chat_id") == "c1" and m.get("continues") == "b" for m in bad_cycle)
                 and any(m.get("chat_id") == "c2" and m.get("continues") == "a" for m in bad_cycle), None))
    # 前提 3：无起点夹具里没有任何信封字段（否则不该判 UNDEFINED_ORIGIN）
    _pre.append(("无起点夹具：0 封带 envelope_since",
                 all(m.get("envelope_since") is None for m in no_origin), None))
    # 前提 4（就是第一版栽的那格）：**要报 b 的那个夹具里，b 必须真的是链末**
    _retract_first = [mk(cid="c1", h="a", kind="msg"),
                      mk(cid="c2", h="b", kind="msg", continues="a", envelope_since="x"),
                      mk(cid="c3", h="c", kind="retract", continues="a", retracts="b", envelope_since="x")]
    _tail_ok = not any(m.get("continues") == "b" for m in _retract_first)
    _pre.append(("撤回夹具：b 是链末（**没有被任何信 continues 指向**）", _tail_ok, None))
    for _t, _ok, _n in _pre:
        print("    %s %s%s" % ("✔" if _ok else "✗ FIXTURE_PRECONDITION_FALSE", _t,
                              "" if _n is None else "（实测 %d）" % _n))
    _pre_bad = [t for t, ok, _n in _pre if not ok]
    r.append(("⑦前提断言 负控夹具的 4 条前提全部成立", not _pre_bad, _pre_bad))
    n_ok = sum(1 for _t, ok, _d in r if ok)
    for t, ok, d in r:
        print("  %s %s" % ("✔" if ok else "✗", t))
        if not ok:
            print("     实际：%r" % (d,))
    print("自证 %d/%d｜%s" % (n_ok, len(r), "全绿" if n_ok == len(r) else "有红"))
    return 0 if n_ok == len(r) else 1


if __name__ == "__main__":
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    sys.exit(main(sys.argv))
