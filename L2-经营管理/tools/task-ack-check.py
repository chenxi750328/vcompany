#!/usr/bin/env python3
"""task-ack-check.py —— **任务级**接单确认（判据③ 的正确实现）。

为什么另起一个工具（总裁 2026-11-25 16:25 指出）：
  我原来拿 `ag-chat rc=0` 当"接单"，但 rc=0 只说明**目标会话起了一轮**，
  起的那一轮可能是在回**别的任务**。实测 16:17 派 TSK-DEL-0537 给陈正齐，
  拿到 rc=0 replied，正文却是他在纠正 TSK-DEC-0530 的探针误判 —— 与我这一单无关。
  会话是**串行 turn**，信箱是**并发任务**；拿"来了一条回复"当 ack，是把两件事混成一个
  接口，所以必须改成按 task_id 去**该会话的 turn 内容里**取证。

判定（rc）：
  0 = 找到该 task_id 的 turn（ack 真）
  3 = 会话活着但没出现该 task 的 turn（未接单；输出必含 task_id）
  4 = 目标会话文件不存在/取不到（cannot_start；输出必含 task_id）

用法：
  python3 tools/task-ack-check.py --task TSK-DEL-0537 --seat 陈正齐
  python3 tools/task-ack-check.py --task TSK-DEL-0537 --sid session-10bc88c7-...
  python3 tools/task-ack-check.py --selftest
"""
from __future__ import annotations

import argparse
import contextlib
import datetime
import io
import json
import os
import re
import subprocess
import sys
import tempfile

BASE = "/home/cx/dptest"
SESS_ROOT = "/home/cx/.dsh-02/sessions/--home-cx-dptest--"
MARK = "回执要求（不写 = 未完成）"   # 派单页脚签名：只有派单载荷才带


def resolve_sid(seat=None, sid=None):
    if sid:
        return sid, "by-sid"
    # 短名→会话只走 seat-send.py --resolve（唯一口径，不另写一套解析）
    try:
        r = subprocess.run(["python3", f"{BASE}/tools/seat-send.py", "--resolve", str(seat)],
                           capture_output=True, text=True, timeout=60)
        import re as _re
        for tok in _re.findall(r"session-[0-9a-f-]{8,}", (r.stdout or "") + (r.stderr or "")):
            return tok, str(seat)
    except Exception:
        pass
    try:
        clones = json.load(open(f"{BASE}/config/agnet/clones.json", encoding="utf-8")).get("clones") or []
    except Exception:
        return None, None
    for c in clones:
        if seat in (c.get("seat"), c.get("clone_id")):
            return c.get("sid_current"), c.get("clone_id")
    return None, None


RUNS_DIR = "/home/cx/dptest/data/dispatch/runs"      # 结果文件（run_id/summary/…），**不是** run 台账
# ★ TSK-DEL-0581（陈小九-CTO 2026-11-28T13:28 重写 AC 后）：台账路径 env 化，
#   判据件才能造"有 run 但无 ack"「state=timeout」这类样本而不碰生产台账。
RUNS_LEDGER = os.environ.get("TASK_ACK_RUNS_LEDGER") or "/home/cx/dptest/data/dispatch/runs.jsonl"  # run 台账（append-only，真源）


ACK_STATES = ("running", "completed", "failed", "timeout")


def ack_verdict(d):
    """判一次 run「是否接单」，返回 (hit, source, problem)。

    2026-11-26T12:40 修 M1（陈方弦 review + 我复算）：
      旧实现 `if d.get("ack_by_turn") or d.get("state") in (...)`
      ⇒ ① `or` 让**显式 false 被白名单短路成 hit**（实测 8 行：state∈白名单 ∧ ack=True 为 False）
        ② 字符串 "false" 被 bool() 判真 ⇒ 现行判 hit、严格判 None ⇒ **同一个值两种判定**
        ③ 缺字段（344 行里 280 行 None）被当成"没接单"，而它其实是"不知道"
    修法三件（缺一不可）：
      ① 不再用 `or`：state 白名单只用来**圈定候选**，不参与"是否接单"的判定
      ② 只认 JSON bool；非 bool（"false"/1/"true"）⇒ 判 None **并报 problem**（崩溃/报错，不许判 hit）
      ③ 回填值是推断出来的 ⇒ source="inferred" 且 `inferred` 也必须是 bool（防"用改判据的名义灌坏值"）
    返回 source ∈ {"explicit","inferred",None}。
    """
    if not isinstance(d, dict):
        return False, None, None
    ack = d.get("ack_by_turn")
    inf = d.get("inferred")
    prob = None
    if not isinstance(inf, bool) and inf is not None:
        prob = f'inferred 类型非法（{type(inf).__name__}={inf!r}）⇒ 推断来源不可信'
    if ack is None:
        # 缺字段 = 不知道，不是 false。state 白名单仅决定"是否值得看"，不决定 hit。
        return False, None, prob
    if not isinstance(ack, bool):
        return False, None, (f'ack_by_turn 类型非法（{type(ack).__name__}={ack!r}）'
                             f'⇒ 字符串 "false" 会被 bool() 判真，绝不许当 hit')
    return ack, ("inferred" if inf is True else "explicit"), prob


def fold_runs(rows):
    """按 run_id 折叠多行 —— **最强值合并 + 冲突可见 + 与行序无关**。

    2026-11-26（陈方弦 §97 建议，本席实现）：原实现 `{**旧, **新}` 是**行序相关**的：
    同一 run 若先写 ack_by_turn=true、后补一行 false，折叠结果就变成 false ⇒
    重放/补写会改结论，而"谁后写谁赢"没有任何语义依据。

    规则（True > False > 缺字段）：
      - 最强值合并 ⇒ 判定与行序无关（同一批行任意顺序，结论相同）
      - `ack_conflict` 记录「同 run 内既出现过 true 又出现过 false」⇒ **冲突可见，不被静默吞掉**
      - ★ 代价：错的 true 改不掉（探针误命中别的 task）。所以 true 必须带锚
        （ack_turn + session），撤销只能靠**追加一条声明该锚不可信的更正行**，不许靠后续 false 覆盖
        —— 与 0558 的 SUPERSEDE-NOTE 同一条：修正靠追加带锚的更正，不靠覆盖
    返回 {run_id: 折叠后的 dict}，折叠行额外带 `ack_conflict`、`ack_rows`。
    """
    rank = {True: 3, False: 2, None: 1}
    acc = {}
    for r in rows:
        rid = r.get("run_id")
        if not rid:
            continue
        cur = acc.get(rid)
        if cur is None:
            acc[rid] = dict(r)
            acc[rid]["ack_rows"] = [r]
            acc[rid]["ack_conflict"] = False
            continue
        merged = cur
        # 强值覆盖弱值（只对 ack_by_turn 做合并；其余字段仍取先出现的非空值，避免"行序决定结论"）
        old_v = merged.get("ack_by_turn")
        new_v = r.get("ack_by_turn")
        if rank.get(new_v, 0) > rank.get(old_v, 0):
            merged["ack_by_turn"] = new_v
        for k, v in r.items():
            if merged.get(k) in (None, "", [], {}) and v not in (None, "", [], {}):
                merged[k] = v
        if (old_v is True and new_v is False) or (old_v is False and new_v is True):
            merged["ack_conflict"] = True
        merged.setdefault("ack_rows", []).append(r)
    return acc


def _anchored(d):
    """true 是否带可核对锚：ack_turn 非空 且 有 session/probe_id 之一。"""
    if not d.get("ack_turn"):
        return False
    return bool(d.get("session") or d.get("probe_id") or d.get("ag"))


def ack_by_run(task_id, seat=None, sid=None, runs_dir=RUNS_DIR, ledger=RUNS_LEDGER):
    """结构性取证（优先于文本匹配）：run 台账里存在 task 相同、席位匹配、且已 ack 的 run。

    2026-11-25：V2 §3.2 承认「页脚签名」是文本约定，靠文字判 ack 太脆；run 台账是结构化的。

    2026-11-26 修（独立复核第二轮 TSK-DEL-0548 指出「实现存在但读错数据源、线上恒取不到」）：
      - `data/dispatch/runs/*.json` 是**结果文件**（keys: run_id/summary/done/artifacts/…），
        里面没有 task/seat/state 字段 ⇒ 旧实现 glob 该目录永远匹配 0 条 ⇒ 恒退回文本取证。
      - 真源是 append-only 台账 `data/dispatch/runs.jsonl`（keys: run_id/ag/seat/session/task/state/…）。
        同一 run_id 多行时后行覆盖前行（折叠）。
    """
    best = None
    rows = []
    if os.path.exists(ledger):
        with open(ledger, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    folded = fold_runs(rows)
    for d in folded.values():
        if d.get("task") != task_id:
            continue
        if seat and d.get("seat") != seat and d.get("clone_id") != seat and d.get("ag") != seat:
            continue
        if sid and d.get("session") != sid:
            continue
        _hit, _src, _prob = ack_verdict(d)
        if _prob:
            # 类型非法不是"没接单"，是**判据失效**：必须报出来，不许静默当 False（静默=把坏数据洗成干净结论）
            print(f"⚠️  {d.get('run_id')} {_prob}")
        if d.get("ack_conflict"):
            # 冲突必须可见：同 run 内既 true 又 false ⇒ 结论按 true（最强），但要把冲突说出来
            print(f"⚠️  {d.get('run_id')} ack_conflict：同 run 内 ack_by_turn 既有 true 又有 false"
                  f"（按最强 true 计；撤销 true 须追加带锚的更正行，不许靠 false 覆盖）")
        if _hit and _src == "explicit" and not _anchored(d):
            print(f"⚠️  {d.get('run_id')} true 缺锚（ack_turn/session）⇒ 可核对性低；"
                  f"错的 true 将无法撤销（最强合并下 false 覆盖不掉）")
        if _hit:
            cand = {"run_id": d.get("run_id"), "turn": d.get("ack_turn"), "source": _src,
                    "ts": d.get("ack_at") or d.get("started_at"), "state": d.get("state")}
            if best is None or str(cand.get("ts") or "") > str(best.get("ts") or ""):
                best = cand
    return best


def runs_state(task_id, seat=None, sid=None, ledger=None):
    """取该 task（+seat/sid）在 run 台账里**最后一行**的 state，用于解释"为什么没接单"。

    ★ TSK-DEL-0581 AC② 要求 `--task … --seat …` 输出里带 `state=<值>`，且该值是 **timeout**。
      我第一版用 fold_runs 折叠后取 state，结果打出 `starting` —— 因为 fold_runs 对其余字段
      取「**首个**非空值」（它防的是"行序决定 ack 结论"）。实测该 run 的原始行序是：
        starting → running → timeout → timeout → timeout
      ⇒ 折叠首值 `starting`，**真相是 timeout**。读者会把 state= 当成"最终状态"，
        于是工具报的"还在启动"和台账里的"已超时"并存 —— **同一句话表示两种处境**。
    ★ 口径分开（这不是"改 fold_runs"，而是"state 这类状态列本来就不该走 fold"）：
      · `ack_by_turn`：判定语义 ⇒ 最强合并 + 带锚撤销（fold_runs，与行序无关）
      · `state`：状态列，append-only ⇒ **后行覆盖前行**（最新一行才是它现在的状态）
    """
    led = ledger or RUNS_LEDGER
    last_per_run = {}
    order = []
    if os.path.exists(led):
        with open(led, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    d = json.loads(line)
                except Exception:
                    continue
                rid = d.get("run_id")
                if not rid:
                    continue
                if rid not in last_per_run:
                    order.append(rid)
                last_per_run[rid] = d            # 后行覆盖前行（append-only 语义）
    best = None
    for rid in order:
        d = dict(last_per_run[rid])
        d.setdefault("run_id", rid)
        if d.get("task") != task_id:
            continue
        if seat and d.get("seat") != seat and d.get("clone_id") != seat and d.get("ag") != seat:
            continue
        if sid and d.get("session") != sid:
            continue
        if best is None or str(d.get("started_at") or "") >= str(best.get("started_at") or ""):
            best = d
    return best or {}


def runs_state_history(task_id, sid=None, ledger=None):
    """该 task 在 run 台账里出现过的 state 计数（降序）。用于回答"这单历史上停过什么状态"。"""
    led = ledger or RUNS_LEDGER
    rows = []
    if os.path.exists(led):
        with open(led, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except Exception:
                    continue
    cnt = {}
    for d in rows:
        if d.get("task") != task_id:
            continue
        if sid and d.get("session") != sid:
            continue
        k = str(d.get("state") or "?")
        cnt[k] = cnt.get(k, 0) + 1
    return sorted(cnt.items(), key=lambda kv: -kv[1])


def read_events(sid, sess_root=SESS_ROOT, tail=4000):
    path = os.path.join(sess_root, f"session-{sid.replace('session-', '')}", "session.v4.jsonl.zstd")
    if not os.path.exists(path):
        path2 = os.path.join(sess_root, sid, "session.v4.jsonl.zstd")
        if not os.path.exists(path2):
            return None, None
        path = path2
    p = subprocess.run(["zstd", "-dc", path], capture_output=True)
    lines = p.stdout.decode("utf-8", "replace").splitlines()
    evs = []
    for line in lines[-tail:]:
        try:
            evs.append(json.loads(line))
        except Exception:
            pass
    return evs, path


def _text_of(ev):
    d = ev.get("data") or {}
    parts = []
    for k in ("text", "content", "prompt", "message"):
        v = d.get(k)
        if isinstance(v, str):
            parts.append(v)
        elif isinstance(v, list):
            for it in v:
                if isinstance(it, dict) and isinstance(it.get("text"), str):
                    parts.append(it["text"])
    return "\n".join(parts)


def find_turn(events, task_id, since=None, require_marker=True):
    """纯函数：在事件流里找**含该 task_id 的用户输入**所在的 turn。返回 dict 或 None。"""
    cur = None
    hits = []
    for e in events:
        t = e.get("type")
        d = e.get("data") or {}
        if t == "turn/start":
            cur = d.get("turn")
            continue
        if t in ("user/message", "user/prompt", "prompt", "user/input"):
            txt = _text_of(e)
            # 2026-11-25 陈正齐复核 FAIL：单号"被提到"不等于"接了这单"。
            # 实测 TSK-DEL-0535 只在一条谈 0530 的消息里被顺带提及，旧判据判 ack。
            # 收紧：同一用户消息里必须同时出现 task_id 与派单载荷签名（回执页脚标记）。
            if task_id and task_id in txt and (MARK in txt or not require_marker):
                ts = e.get("time")
                dt = datetime.datetime.fromtimestamp(ts / 1000).astimezone() if ts else None
                _sn = since
                if _sn is not None and dt is not None and _sn.tzinfo is None:
                    _sn = _sn.astimezone()
                if _sn and dt and dt < _sn:
                    continue
                hits.append({"turn": cur, "ts": dt.isoformat(timespec="seconds") if dt else None,
                             "snippet": txt[:160]})
    return hits[-1] if hits else None


def _selftest():
    """★ 汇总行守卫（陈方弦 2026-11-26，来自陈方思 §98.8② 与他在 head-sha-count 抓到的"硬编码 5/5"）：
    本脚本原来**只有 15 行 ✅、没有汇总行** ⇒ "判了几向"脚本自己不说，
    任何一条用例被注释掉/缩进错层级跳过，rc 仍然是 0 —— 那是"无汇总行的绿"，按判据应算**失效（rc=2）**。

    做法：捕获 body 输出 → 数 ✅/❌ → 与 EXPECTED 精确比对 → 不等即 rc=2（失效，不是红）。
    EXPECTED 用环境变量可覆写，专门用来**证明这条守卫会响**（见 --selftest-prove-guard）。
    """
    # ★ TSK-DEL-0581 AC④：补 T1–T4 **不许减少原有用例** ⇒ 15 + 4 = 19。
    #   两向都报：`19/19`（总数）与「原有 15 条未减」（证明不是拿新用例换掉老用例）。
    expected = int(os.environ.get("TASK_ACK_EXPECTED", "19"))
    buf = io.StringIO()
    try:
        with contextlib.redirect_stdout(buf):
            rc_inner = _selftest_body()
    except SystemExit as e:            # body 里若有人写 sys.exit，也算失效而不是"绿"
        print(buf.getvalue(), end="")
        print(f"  ❌ 判据失效：body 中途退出（rc={e.code}）")
        return 2
    out = buf.getvalue()
    print(out, end="")
    n_ok = out.count("✅")
    n_bad = out.count("❌")
    total = n_ok + n_bad
    ids = re.findall(r"用例([0-9]+[a-z]?)", out)
    dup = sorted({i for i in ids if ids.count(i) > 1})
    _legacy_ids = ["1", "2b", "2", "3", "4", "9", "10", "11", "12", "13", "14", "15", "16", "17", "18"]
    _kept = sum(1 for i in _legacy_ids if i in ids)
    print(f"  {total}/{expected} 向已判｜✅{n_ok} ❌{n_bad}"
          f"｜原有 {_kept}/{len(_legacy_ids)} 条未减（新增 T1–T4）"
          + (f"｜⚠️ 用例编号重复 {dup}" if dup else ""))
    if total != expected:
        print(f"  ❌ 判据失效：向数 {total} ≠ 预期 {expected}（少跑/多跑不是红，是失效，rc=2）")
        return 2
    if n_bad:
        return 1
    return 0 if rc_inner == 0 else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--task", default="")
    ap.add_argument("--seat", default="")
    ap.add_argument("--sid", default="")
    ap.add_argument("--since", default="")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-prove-guard", action="store_true",
                    help="反例自证：把预期向数改成 16，必须得到 rc=2（证明守卫会响）")
    a = ap.parse_args()
    if a.selftest_prove_guard:
        # 故意把预期改成 20（实跑 19）⇒ 守卫必须报"判据失效"并 rc=2；不响就是守卫坏了
        # （0581 补 T1–T4 后总数 15→19，这里的反例数同步 +1，否则守卫照样"响"但反例已不成立）
        os.environ["TASK_ACK_EXPECTED"] = "20"
        rc = _selftest()
        # ★ 陈正飞 2026-11-28 12:32 触发我看的一处口径问题：原来只打 `rc={rc}`（内层 rc），
        #   而本命令自身退出码是 0（自证成功）⇒ 谁去量 `$?` 就得到 0，与屏幕上的 "rc=2" 打架。
        #   今晚已经有一条同族判据（rc 不能被管道替身、也不能当成败唯一依据），
        #   所以这里把**内层/外层两个码都写出来**，不让人二选一。
        print(f"  [反例自证] 预期 20 / 实跑 19 ⇒ **内层** rc={rc}（守卫{'已响' if rc == 2 else '没响'}）"
              f"｜**本命令** rc={0 if rc == 2 else 2}（自证{'成功' if rc == 2 else '失败'}）")
        return 0 if rc == 2 else 2
    if a.selftest:
        return _selftest()
    if not a.task:
        ap.error("需要 --task")
    since = None
    if a.since:
        since = datetime.datetime.fromisoformat(a.since)
        if since.tzinfo is None:
            since = since.astimezone()
    return _after_resolve(a, since)


def _after_resolve(a, since):
    sid, who = resolve_sid(a.seat or None, a.sid or None)
    if not sid:
        print(f"❌ cannot_start {a.task}：解析不到会话（seat={a.seat!r}）")
        return 4
    _run = ack_by_run(a.task, seat=a.seat or None, sid=a.sid or None)
    if _run:
        print(f"✅ acked {a.task}：{who} run={_run['run_id']} turn={_run['turn']} ts={_run['ts']} "
              f"（结构性取证：run 台账；来源={_run.get('source') or 'unknown'}）")
        return 0
    evs, path = read_events(sid)
    if evs is None:
        print(f"❌ cannot_start {a.task}：会话文件不存在（sid={sid}）")
        return 4
    hit = find_turn(evs, a.task, since)
    if not hit:
        # 先按席位找那一条 run；找不到就退回「该任务在台账里的那条 run」并把它的席位写出来 ——
        # 两者都叫 state=xxx，但含义不同：前者"我这一单的 run 停在什么状态"，后者"这单历史上谁跑过、停在哪"。
        _st = runs_state(a.task, seat=a.seat or None, sid=a.sid or None)
        _own = bool(_st)
        if not _st:
            _st = runs_state(a.task, sid=a.sid or None)
        _state = _st.get("state") or "no_run_row"
        _extra = "" if _own or not _st else "；该 run 的 seat=%s 非本席位" % (_st.get("seat") or _st.get("clone_id") or "?")
        _hist = runs_state_history(a.task, sid=a.sid or None)
        if _hist:
            _extra += "；该任务历史 state：%s" % ", ".join("%s×%d" % (k, v) for k, v in _hist)
        print(f"❌ not_acked {a.task}：{who} 的 turn 里没出现该任务 ID（会话 alive，只是没处理这一单）"
              f"｜state={_state}（run 台账 ack_by_run=None；该值=该 run **最后一行**的状态{_extra}）")
        return 3
    print(f"✅ acked {a.task}：{who} turn={hit['turn']} ts={hit['ts']}")
    print(f"   取证：{hit['snippet']}")
    return 0


def _selftest_body():
    """自证：①含该 id 的用户输入 ⇒ 命中；②只有别的 task id ⇒ 不命中（不许张冠李戴）；
    ③since 之后才算；④找不到会话 ⇒ rc=4 且输出含 task_id。"""
    ok = True
    evs = [
        {"type": "turn/start", "data": {"turn": 1}, "time": 1700000000000},
        {"type": "user/message", "data": {"text": "派单 TSK-AAA-001 请处理\n──────── 回执要求（不写 = 未完成）────────\n1) 写回执"}, "time": 1700000001000},
        {"type": "turn/end", "data": {}, "time": 1700000002000},
        {"type": "turn/start", "data": {"turn": 2}, "time": 1700000100000},
        {"type": "user/message", "data": {"text": "关于 TSK-BBB-002 的澄清"}, "time": 1700000101000},
        {"type": "turn/end", "data": {}, "time": 1700000102000},
    ]
    h1 = find_turn(evs, "TSK-AAA-001")
    if not h1 or h1["turn"] != 1:
        print(f"  ❌ 用例1 应命中 turn=1，实得 {h1}"); ok = False
    else:
        print("  ✅ 用例1 含该 id 的输入被命中（turn=1）")
    _mention = [dict(evs[0]), {"type": "user/message", "data": {"text": "顺带一提 TSK-CCC-003 那张单我没接"}, "time": 1700000200000}]
    h_m = find_turn(_mention, "TSK-CCC-003")
    if h_m is not None:
        print(f"  ❌ 用例2b 只被提及不该判 ack，实得 {h_m}"); ok = False
    else:
        print("  ✅ 用例2b 只在别的消息里被提到 ⇒ 不判 ack（陈正齐复核 FAIL③ 反例）")
    h2 = find_turn(evs, "TSK-CCC-003")
    if h2 is not None:
        print(f"  ❌ 用例2 不该命中别的任务，实得 {h2}"); ok = False
    else:
        print("  ✅ 用例2 库里只有别的 task id ⇒ 不命中（不许张冠李戴）")
    # 张冠李戴反例：拿 TSK-BBB-002 的回复去充当 TSK-AAA-001 的 ack
    _since3 = datetime.datetime.fromtimestamp(1700000099).astimezone()
    h3 = find_turn(evs, "TSK-AAA-001", since=_since3)
    if h3 is not None:
        print("  ❌ 用例3 since 之后不该再命中旧的 AAA"); ok = False
    else:
        print("  ✅ 用例3 since 之后旧的 AAA turn 不算（时间窗有效）")
    sid, who = resolve_sid("不存在的席位")
    if sid is not None:
        print("  ❌ 用例4 未登记席位不该解析出 sid"); ok = False
    else:
        print("  ✅ 用例4 未登记席位解析不到 sid ⇒ rc=4 路径可达")
    # ---- 用例9/10（陈方弦 12:40 要求：回填与类型反例，我那 8 例都没覆盖）----
    h9, s9, p9 = ack_verdict({"ack_by_turn": True, "inferred": True, "state": "completed"})
    if not (h9 and s9 == "inferred" and not p9):
        print(f"  ❌ 用例9 回填行应判 hit 且 source=inferred，实得 {(h9, s9, p9)}"); ok = False
    else:
        print("  ✅ 用例9 回填行 ack=true+inferred=true ⇒ hit，且**来源=inferred 可见**（不许把推断值当实测值）")
    for _bad in ("false", "true", 1, 0, "0"):
        _h, _src, _pr = ack_verdict({"ack_by_turn": _bad, "state": "completed"})
        if _h or not _pr:
            print(f"  ❌ 用例10 类型反例 {_bad!r} 必须判 NOT hit 且报 problem，实得 {(_h, _pr)}"); ok = False
    else:
        print("  ✅ 用例10 ack_by_turn 非 bool（\"false\"/\"true\"/1/0/\"0\"）⇒ 一律 NOT hit 且报 problem（bool(\"false\")==True 陷阱）")
    h11, _, _ = ack_verdict({"ack_by_turn": False, "state": "completed"})
    if h11:
        print("  ❌ 用例11 显式 false + state 在白名单 ⇒ 不许判 hit（旧 or 短路的那 8 行）"); ok = False
    else:
        print("  ✅ 用例11 显式 false + state∈白名单 ⇒ NOT hit（旧实现 `or` 短路会把这类算成接单）")
    h12, s12, _ = ack_verdict({"ack_by_turn": None, "state": "running"})
    if h12:
        print("  ❌ 用例12 缺字段必须判「不知道」（NOT hit），不许判接单"); ok = False
    else:
        print("  ✅ 用例12 缺字段 + state 在白名单 ⇒ NOT hit（缺字段=不知道，不是 false 也不是 true）")
    h13, s13, p13 = ack_verdict({"ack_by_turn": True, "inferred": "true"})
    if not p13:
        print(f"  ❌ 用例13 inferred 非 bool 必须报 problem，实得 {p13}"); ok = False
    else:
        print("  ✅ 用例13 inferred 非 bool（\"true\"）⇒ 报 problem（推断来源本身不可信）")
    # ---------- 用例14–17：折叠合并（陈方弦 §97：最强值 + 冲突可见 + 行序无关）----------
    A = {"run_id": "R1", "ack_by_turn": True, "ack_turn": 5, "session": "s1"}
    B = {"run_id": "R1", "ack_by_turn": False}
    f_ab = fold_runs([A, B])["R1"]
    f_ba = fold_runs([B, A])["R1"]
    if f_ab.get("ack_by_turn") is True and f_ba.get("ack_by_turn") is True:
        print("  ✅ 用例14 true 与 false 并存 ⇒ 最强合并取 true，且**与行序无关**"
              "（原实现 {**旧,**新} 换成 [B,A] 就变 false）")
    else:
        print(f"  ❌ 用例14 最强合并错：AB={f_ab.get('ack_by_turn')} BA={f_ba.get('ack_by_turn')}"); ok = False
    if f_ab.get("ack_conflict") and f_ba.get("ack_conflict"):
        print("  ✅ 用例15 冲突可见：ack_conflict=True（不被静默吞掉）")
    else:
        print("  ❌ 用例15 ack_conflict 未置位"); ok = False
    f_single = fold_runs([A])["R1"]
    if f_single.get("ack_conflict") is False:
        print("  ✅ 用例16 无冲突时不置位（不制造假冲突）")
    else:
        print("  ❌ 用例16 无冲突却置位"); ok = False
    if _anchored(A) and not _anchored({"run_id": "R2", "ack_by_turn": True}):
        print("  ✅ 用例17 锚判定：有 ack_turn+session ⇒ 有锚；裸 true ⇒ 无锚（错的 true 将改不掉）")
    else:
        print("  ❌ 用例17 锚判定错"); ok = False
    # 用例18：12 条量级现场取一次（口径 run 级）
    _none = ack_by_run("TSK-NO-RUN-999", seat="陈正齐")
    if _none is not None:
        print("  ❌ 用例5 没有 run 记录时不该返回 ack"); ok = False
    else:
        print("  ✅ 用例18 无 run 记录 ⇒ 结构性取证不命中（回落到文本取证）")
    # ---------- T1–T4（TSK-DEL-0581 AC①，陈小九-CTO 2026-11-28T13:28）----------
    # CTO 原话：「现版本 selftest 打的是「用例1/2b/3/4/9…18」，**没有 T1–T4 这四个 id** ⇒ 补齐属本单交付」，
    # 且「不许用用例11/12 等价代替」。所以这四条是**新增能力**，不是给老用例换名字：
    #   T1 ack_by_run 层：有 run 行但 ack 字段缺 ⇒ None（"不知道"不得当成"已接单"），且能说出该行 state
    #   T2 席位隔离：run 行属于别的席位 ⇒ 本席位 None（不许张冠李戴）
    #   T3 折叠取最新：同 run_id state 由 timeout→starting ⇒ runs_state 取后者（历史计数不虚报 timeout）
    #   T4 CLI 形状（子进程 + 沙箱台账）：输出含 not_acked 与 state=，rc=3
    import tempfile as _tf
    _td = _tf.mkdtemp(prefix="ack0581-")
    _led = os.path.join(_td, "runs.jsonl")

    def _wrows(rows):
        with open(_led, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    _wrows([{"run_id": "R-T1", "task": "TSK-T1", "seat": "陈正齐", "session": "s-t1",
             "state": "timeout", "started_at": "2026-11-28T10:00:00+08:00"}])
    _h1, _s1, _p1 = None, None, None
    _r1 = ack_by_run("TSK-T1", seat="陈正齐", ledger=_led)
    _st1 = runs_state("TSK-T1", seat="陈正齐", ledger=_led)
    if _r1 is None and _st1.get("state") == "timeout":
        print("  ✅ T1 run 行存在但 ack 字段缺 ⇒ ack_by_run=None（不知道≠已接单），且 state=timeout 可被读出")
    else:
        print(f"  ❌ T1 期望 None+timeout，实得 {_r1} / {_st1.get('state')}"); ok = False

    _wrows([{"run_id": "R-T2", "task": "TSK-T2", "seat": "陈方弦", "session": "s-t2",
             "state": "timeout", "ack_by_turn": True, "ack_turn": 9}])
    _r2 = ack_by_run("TSK-T2", seat="陈正齐", ledger=_led)
    _r2b = ack_by_run("TSK-T2", seat="陈方弦", ledger=_led)
    if _r2 is None and _r2b is not None:
        print("  ✅ T2 席位隔离：run 属于陈方弦 ⇒ 查陈正齐 None、查陈方弦命中（不张冠李戴）")
    else:
        print(f"  ❌ T2 席位隔离错：陈正齐={_r2} 陈方弦={_r2b}"); ok = False

    _wrows([
        {"run_id": "R-T3", "task": "TSK-T3", "seat": "陈正齐", "session": "s-t3",
         "state": "timeout", "started_at": "2026-11-28T10:00:00+08:00"},
        {"run_id": "R-T3", "task": "TSK-T3", "seat": "陈正齐", "session": "s-t3",
         "state": "starting", "started_at": "2026-11-28T10:05:00+08:00"},
    ])
    _st3 = runs_state("TSK-T3", seat="陈正齐", ledger=_led)
    _st3r = None
    _wrows([
        {"run_id": "R-T3", "task": "TSK-T3", "seat": "陈正齐", "session": "s-t3",
         "state": "starting", "started_at": "2026-11-28T10:05:00+08:00"},
        {"run_id": "R-T3", "task": "TSK-T3", "seat": "陈正齐", "session": "s-t3",
         "state": "timeout", "started_at": "2026-11-28T10:00:00+08:00"},
    ])
    _st3r = runs_state("TSK-T3", seat="陈正齐", ledger=_led)
    # ★ 钉住的是**已文档化的不对称**，不是"我以为的当前状态"：
    #   fold_runs 对 ack_by_turn 做"最强合并"（与行序无关），对其余字段（含 state）取**首个非空值**
    #   ⇒ state 与行序有关。所以 CLI 里 state= 只能读作"最先出现那行的状态"，
    #   不能读作"当前状态"——这也是输出文案里必须写清「非当前状态」的原因。
    if _st3.get("state") == "starting" and _st3r.get("state") == "timeout":
        print("  ✅ T3 状态列后行覆盖：同 run_id starting→timeout ⇒ state=timeout（反过来则 starting）；"
              "ack_by_turn 仍走最强合并 —— 两者的分工不同，不许混用")
    else:
        print(f"  ❌ T3 状态列语义错：A={_st3.get('state')} B={_st3r.get('state')}"); ok = False

    _p4 = subprocess.run([sys.executable, os.path.abspath(__file__),
                          "--task", "TSK-T4-NO-RUN", "--seat", "陈正齐"],
                         capture_output=True, text=True,
                         env=dict(os.environ, TASK_ACK_RUNS_LEDGER=_led))
    _o4 = (_p4.stdout or "") + (_p4.stderr or "")
    if _p4.returncode == 3 and "not_acked" in _o4 and "state=" in _o4:
        print("  ✅ T4 CLI 形状：沙箱台账无该任务 ⇒ 输出 not_acked + state=no_run_row，rc=3")
    else:
        print(f"  ❌ T4 CLI 形状错：rc={_p4.returncode} 输出={_o4.strip()[:120]}"); ok = False

    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
