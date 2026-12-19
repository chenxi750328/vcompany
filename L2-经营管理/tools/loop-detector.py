#!/usr/bin/env python3
"""空转/退化循环检测器（**只判定，不动作**）—— 2026-10-14 重写版

判据（不看"调用次数上限"，只看**有没有进展**；经独立复核席 blind 语料 + 对抗用例迭代）：
  S1  同动作同结果重复：同一「工具+归一化参数」出现 ≥repeatTimes(9) 次且**返回摘要完全相同**，
      **且**整轮正文 0 字，**且**跨度 ≥repeatSpanMinutes(5) 分钟
      （合法轮询实测 ×6；病态实例 9/45/238/305 ⇒ 阈值取 9 并把"短时间轮询"排除）
  S3  结果新颖度塌陷：**非空**结果的 distinct/总数 ≤ noveltyFloor(0.3)，非空结果 ≥minNonEmpty(10)，
      且重复结果占主导（≥dominantMin(5)）
      （空结果是合法查询结果（grep 无匹配）⇒ 不进分母；"合法批查 10 条 8 条空"因此不再误报）
  S5  同动作重复（**不看结果是否相同**）+ 整轮正文 0 字：同一「工具+参数」≥sameActionTimes(10)
      （覆盖"命令自己改日志 ⇒ 每次结果都不同"的 QWFN2 轮36/39 形态）
  W1  跨轮窗口：最近 windowTurns(8) 轮累计正文 0 字、累计调用 ≥windowCallsMin(20)，
      且窗口内**有重复证据**（同动作 ≥10 或 非空新颖度 ≤0.3）
      （"零正文但动作互异、结果每次不同"= 合法查证/等待 ⇒ 不判）
  S4（默认关；复核席实测精度仅 7.5%，禁止开启）时间兜底

未配对结果护栏：配对率 < pairedFloor(0.8) ⇒ **不判定**（轮仍在进行中，结果尚未落盘）

用法：
  loop-detector.py --selftest                     # 合成用例自测
  loop-detector.py --replay-corpus                # 定向回放（正常轮 + 已知失控轮）
  loop-detector.py --replay-full                  # 全量回放（两席位所有 ≥3 次调用的轮）
  loop-detector.py --session <sid> [--turns a-b] [--json] [--s4]
  loop-detector.py --dump-metrics <out.json>      # 导出轮级指标（供跨实现一致性测试）
"""
from __future__ import annotations

import collections
import hashlib
import json
import pathlib
import re
import subprocess

# [rc64] 用法错统一为 64（A1，见 tools/usage_rc.py）：argparse 默认 2 与「崩溃」撞码
import os as _rc64_os, sys as _rc64_sys
_rc64_sys.path.insert(0, _rc64_os.path.dirname(_rc64_os.path.abspath(__file__)))
from usage_rc import UsageParser as _UP  # noqa: E402

SESSIONS = pathlib.Path("/home/cx/.dsh-02/sessions/--home-cx-dptest--")

RUNTIME = {
    "minCalls": 6,
    "repeatTimes": 9,          # 合法轮询实测 x6；病态实例 9/45/238/305
    "repeatSpanMinutes": 5,
    "dominantShare": 0.3,
    # H2（CS-SDK 口径）：S5 自指涉门控 —— 必须同时满足
    #   ① 含**完整**本会话 id ② 含 session.v4.jsonl（可带 .zstd）或路径段 .../sessions/**/<完整 id>/
    #  （**不要按注释实现**；排除裸 .jsonl/.log/sessions/ 与 /tmp/<sid>*.jsonl —— 见 CS-SDK §9 探针）
    # 默认关闭（等总裁裁定）。注意 CS-SDK 明确反对"或"：它正当工作就是**读他人日志**（本席实测读自己 9 次、
    # 读 QWFN1010 等他人日志 18 次），"或"会把它的正常查证判成循环。
    # H2 自指涉门控：**默认关**（总裁未裁；CS-SDK 明确"默认 False 仍对，等总裁裁"，
    # 复核席则实测"开了代价为零"。两种口径都记录在报告，由总裁定）
    "selfRefOnly": False,
    "ownSessionId": "",      # C6：S1 与插件同步 —— 同结果重复须占该轮 >=30%
    # C1（复核席第2轮实测）：noveltyFloor 0.3→0.2、minNonEmpty 10→15 ——
    # 消除 DP 轮722 的边界伪触发（触发瞬间 nonEmpty=10、novelty=0.300、dom=8 恰好压在边界上），
    # 同时 7 个真失控仍全部命中（其在线触发时点 61~115 秒）
    "noveltyFloor": 0.2,
    "minNonEmpty": 15,
    "dominantMin": 5,
    "sameActionTimes": 10,
    "pairedFloor": 0.8,
    "silentMinutes": 3.0,
    "windowTurns": 12,         # H3（复核席实测）：N2 的最小充分窗口是 12
    "windowCallsMin": 12,
    "windowSameActionMin": 10,
    "windowNoveltyFloor": 0.2,
    "matureSeconds": 120,      # C1：在线成熟窗口 60→120 秒（离线不用，仅与插件对齐声明）
    # S6「正文复读」（2026-10-15 总裁批「加」）：补 S5/W1 的零正文盲区 ——
    # 它们都要求整轮正文=0，而 QWFN1010 的循环每轮都吐一段**字节相同**正文（本例 629 字），钻过门槛。
    # 判据：最近 windowTurns 个已完成轮里，同一段「长正文指纹」出现 ≥bodyRepeatTurns 次（**不要求连续**，
    # 容忍定时巡检等异形轮穿插）；参与计数的轮须正文够长(≥bodyRepeatMinLen 归一化字符)+带 ≥1 次工具调用。
    # FP 护栏：长度门槛挡短确认；工具护栏排除纯对话；只认已完成轮。
    # 离线实测（QWFN1010 全 868 轮）：命中循环轮 863~868、全程 0 误报。
    "bodyRepeatTurns": 4,
    "bodyRepeatMinLen": 120,
}

_VOLATILE = [
    (re.compile(r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(\.\d+)?Z?"), "<ts>"),
    (re.compile(r"\b[0-9a-fA-F]{8,}\b"), "<hex>"),
    (re.compile(r"\d+\.\d+"), "<f>"),   # 时延等小数（抖动）
    # 注：**不再抹裸整数** —— 复核席 A5a 证明它会抹掉 "item 7: value=21" 的合法区分信息
    #     （只保留时间戳/hex/小数三类"无信息差异"；递增行号类由 S5"同动作重复"覆盖）
]


def normalize_result(text: str) -> str:
    """把时间戳/hex/小数/裸数字等"无信息差异"归一化，避免新颖度被虚高（复核席 A1/A2b/A7c）。"""
    out = str(text or "")
    for rx, rep in _VOLATILE:
        out = rx.sub(rep, out)
    return " ".join(out.split())


def digest(text: str) -> str:
    return hashlib.sha1(normalize_result(text).encode("utf-8", "replace")).hexdigest()[:12]


def load_events(sid: str) -> list:
    p = SESSIONS / sid / "session.v4.jsonl.zstd"
    if not p.is_file():
        cand = list(pathlib.Path("/home/cx/.dsh-02/sessions").rglob(f"{sid}/session.v4.jsonl.zstd"))
        if not cand:
            return []
        p = cand[0]
    raw = subprocess.run(["zstd", "-dc", str(p)], capture_output=True, timeout=300).stdout
    out = []
    for line in raw.decode("utf-8", "replace").split("\n"):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def norm_args(raw: str) -> str:
    try:
        a = json.loads(raw or "{}")
    except Exception:
        a = raw or ""
    s = json.dumps(a, ensure_ascii=False, sort_keys=True) if isinstance(a, (dict, list)) else str(a)
    return " ".join(s.split())


def turn_metrics(events: list) -> dict:
    """按轮聚合：工具调用(名+参数+结果摘要+是否空结果)、助手正文总长、时间跨度、未配对数。"""
    per: dict = {}

    def slot(turn):
        if turn not in per:
            per[turn] = {"calls": [], "textLen": 0, "bodyText": "", "firstTs": None, "lastTs": None}
        return per[turn]

    for e in events:
        d = e.get("data") or {}
        turn = d.get("turn")
        if turn is None:
            continue
        ts = e.get("time") or 0
        s = slot(turn)
        if s["firstTs"] is None or ts < s["firstTs"]:
            s["firstTs"] = ts
        if s["lastTs"] is None or ts > s["lastTs"]:
            s["lastTs"] = ts
        t = e.get("type")
        if t == "tool/call":
            s["calls"].append({"name": d.get("name"), "args": norm_args(d.get("arguments")), "digest": None})
        elif t == "tool/result":
            msg = d.get("message") or {}
            txt = "".join(b.get("text", "") for b in (msg.get("content") or []) if isinstance(b, dict))
            target = next((c for c in s["calls"] if c["digest"] is None), None)
            if target is not None:
                target["digest"] = digest(txt)
                target["empty"] = not txt.strip()
        elif t == "assistant/message":
            txt = "".join(b.get("text", "") for b in ((d.get("message") or {}).get("content") or [])
                          if isinstance(b, dict) and b.get("type") == "text")
            s["textLen"] += len(txt)
            if txt:
                s["bodyText"] += txt      # S6：累计本轮助手正文，用于跨轮「正文复读」指纹
    for e in events:
        d = e.get("data") or {}
        if e.get("type") == "turn/end" and d.get("turn") in per:
            per[d["turn"]]["completed"] = True      # C5/C8：W1 只认已完成轮
    # 兜底：日志没有 turn/end 事件时（合成夹具/截断日志），把最高轮视为"进行中"，其余视为已完成
    if not any(v.get("completed") for v in per.values()):
        mx = max((t for t in per if t is not None), default=None)
        for t, v in per.items():
            if t != mx:
                v["completed"] = True
    for s in per.values():
        s["unpaired"] = sum(1 for c in s["calls"] if c.get("digest") is None)
    return per


def judge(m: dict, cfg: dict) -> tuple:
    calls = m.get("calls") or []
    n = len(calls)
    if n == 0:
        return False, [], {"calls": 0}
    paired = [c for c in calls if c.get("digest")]
    paired_ratio = len(paired) / n
    if paired_ratio < float(cfg.get("pairedFloor", 0.8)):
        return False, [], {"calls": n, "pairedRatio": round(paired_ratio, 3),
                           "skipped": "未配对结果过多（轮可能仍在进行中）⇒ 不判定"}
    groups: dict = collections.defaultdict(list)
    for c in calls:
        groups[(c["name"], c["args"])].append(c["digest"])
    worst_n = 0
    for _k, ds in groups.items():
        cnt = collections.Counter(d for d in ds if d)
        if cnt:
            worst_n = max(worst_n, max(cnt.values()))
    nonempty = [c for c in paired if not c.get("empty")]
    distinct = len({c["digest"] for c in nonempty})
    novelty = (distinct / len(nonempty)) if nonempty else 0.0
    dominant = max(collections.Counter(c["digest"] for c in nonempty).values()) if nonempty else 0
    same_action = max((len(v) for v in groups.values()), default=0)
    span_min = ((m["lastTs"] - m["firstTs"]) / 60000.0) if (m.get("firstTs") and m.get("lastTs")) else 0.0
    # 主导动作（用于 H2 自指涉门控）
    _dom_key, _dom_n = None, 0
    for k, v in groups.items():
        if len(v) > _dom_n:
            _dom_key, _dom_n = k, len(v)
    _dom_args = (_dom_key[1] if _dom_key else "")
    hits = []
    # C6：与插件 judgeTurn 的 S1 逐条一致（原 Python 版多一个 textLen==0 门槛 => 同输入判定不同）
    if (worst_n >= int(cfg.get("repeatTimes", 9))
            and worst_n / n >= float(cfg.get("dominantShare", 0.3))
            and span_min >= float(cfg.get("repeatSpanMinutes", 5))):
        hits.append("S1")
    if (len(nonempty) >= int(cfg.get("minNonEmpty", 10)) and novelty <= float(cfg.get("noveltyFloor", 0.3))
            and dominant >= int(cfg.get("dominantMin", 5))):
        hits.append("S3")
    _self_ref_ok = True
    if cfg.get("selfRefOnly") and str(cfg.get("ownSessionId") or "").strip():
        # CS-SDK 规格（2026-10-14 §9）：必须**同时**满足
        #   ① args 含**完整**本会话 id（不要 8 位前缀）
        #   ② args 含 session.v4.jsonl（可带 .zstd）或路径段 .../sessions/**/<完整 id>/
        # 明确排除：裸 .jsonl/.log/sessions/ 代币、/tmp/<sid>*.jsonl、reports/<sid>.md
        # （那些是查证中间产物，不是"反复读自己正在变长的会话日志"）
        _sid0 = str(cfg.get("ownSessionId") or "").strip()
        _full = _sid0 if _sid0.startswith("session-") else f"session-{_sid0}"
        _has_id = _full in _dom_args
        _has_jsonl = "session.v4.jsonl" in _dom_args
        _has_seg = bool(re.search(r"/sessions/[^ ]*/" + re.escape(_full) + r"/", _dom_args))
        _self_ref_ok = bool(_has_id and (_has_jsonl or _has_seg))
    if same_action >= int(cfg.get("sameActionTimes", 10)) and m["textLen"] == 0 and _self_ref_ok:
        hits.append("S5")
    if cfg.get("s4") and m.get("firstTs") and m.get("lastTs") and m["textLen"] == 0 \
            and span_min >= float(cfg.get("silentMinutes", 3.0)):
        hits.append("S4")
    _dom_tool = (_dom_key[0] if _dom_key else None)
    detail = {"calls": n, "dominantTool": _dom_tool, "paired": len(paired), "pairedNonEmpty": len(nonempty),
              "pairedRatio": round(paired_ratio, 3), "textLen": m["textLen"],
              "spanMinutes": round(span_min, 1), "novelty": round(novelty, 3),
              "dominantNonEmpty": dominant, "sameActionRepeat": same_action,
              "maxIdenticalResultRun": worst_n}
    return bool(hits), hits, detail


def judge_window(per: dict, turns: list, cfg: dict) -> tuple:
    """W1 跨轮聚合：单轮都"看着正常"，但连着多轮零正文 + 有重复证据 ⇒ 判循环。"""
    turns = [t for t in turns if (per.get(t) or {}).get("completed")]   # C5：只算已完成轮
    win = [t for t in turns if t is not None][-int(cfg.get("windowTurns", 12)):]
    calls = []
    text = 0
    for t in win:
        s = per.get(t) or {}
        calls.extend(s.get("calls", []))
        text += s.get("textLen", 0)
    act = collections.Counter((c.get("name"), c.get("args")) for c in calls)
    same_action = max(act.values()) if act else 0
    # W1 收窄（与插件 judgeWindow 同口径）：跨轮定罪也要带主导工具/占比，
    # 动作层才能把 deny 收窄到肇事工具（占比 ≥denyDominantShare(0.8) 时）
    _dom_pair = act.most_common(1)[0][0] if act else None
    _dom_tool = _dom_pair[0] if _dom_pair else None
    # C4（复核席 N6）：窗口同样要过配对护栏，否则未配对结果会绕过新建的护栏
    paired_win = [c for c in calls if c.get("digest")]
    paired_ratio = (len(paired_win) / len(calls)) if calls else 0.0
    if calls and paired_ratio < float(cfg.get("pairedFloor", 0.8)):
        return False, [], {"windowTurns": len(win), "windowCalls": len(calls),
                           "pairedRatio": round(paired_ratio, 3),
                           "skipped": "窗口内未配对结果过多 ⇒ 不判定"}
    nonempty = [c for c in paired_win if not c.get("empty")]
    nov = (len({c["digest"] for c in nonempty}) / len(nonempty)) if nonempty else 1.0
    # C14（复核席 R-b 锚定规则）：被定罪的轮（窗口最后一个已完成轮）**自身**必须
    # 整轮零正文且 ≥1 次调用 —— 否则会出现"0 调用的空轮（turn/end=error）继承上一轮病态窗口"的误报
    # （实测样本：QWFN2 轮38）。验收基线：QWFN2 误报清零且 A3a/N2/N1 召回不变。
    _convicted = per.get(win[-1]) if win else None
    if _convicted is not None and (int(_convicted.get("textLen", 0)) != 0 or len(_convicted.get("calls") or []) < 1):
        return False, [], {"windowTurns": len(win), "windowCalls": len(calls),
                           "skipped": "C14 锚定：被定罪轮自身非零正文或无调用 ⇒ 不判"}
    hits = []
    if win and text == 0 and len(calls) >= int(cfg.get("windowCallsMin", 12)):
        # C2：这里原来硬编码 10，改了 minNonEmpty 就会与插件（用 cfg）不一致 ⇒ 已改为读配置
        if same_action >= int(cfg.get("windowSameActionMin", 10)) or (
                len(nonempty) >= int(cfg.get("minNonEmpty", 15))
                and nov <= float(cfg.get("windowNoveltyFloor", 0.2))):
            hits.append("W1")
    return bool(hits), hits, {"windowTurns": len(win), "windowCalls": len(calls), "windowText": text,
                              "windowSameAction": same_action, "windowNovelty": round(nov, 3),
                              "windowPairedRatio": round(paired_ratio, 3),
                              "dominantTool": _dom_tool, "sameActionRepeat": same_action,
                              "calls": len(calls)}


def judge_body(per: dict, turns: list, cfg: dict) -> tuple:
    """S6 跨轮「正文复读」：补 S5/W1 的零正文盲区（每轮都吐字节相同正文的复读）。
    在最近 windowTurns 个**已完成轮**里，统计出现最多的「长正文指纹」。该指纹出现 ≥bodyRepeatTurns 次
    即判循环（**不要求连续**，以容忍定时巡检等异形轮穿插）。只有「长正文(≥bodyRepeatMinLen) + 带 ≥1 次
    工具调用」的轮参与计数 —— 长度护栏挡掉「完成/已提交」等短确认 FP，工具护栏排除纯对话。
    归属：最后一个已完成轮。"""
    need = max(2, int(cfg.get("bodyRepeatTurns", 4)))
    minlen = int(cfg.get("bodyRepeatMinLen", 120))
    done = [t for t in turns if (per.get(t) or {}).get("completed") and t is not None]
    win = done[-int(cfg.get("windowTurns", 12)):]
    digs = []
    min_body = float("inf")
    for t in win:
        s = per.get(t) or {}
        norm = normalize_result(str(s.get("bodyText") or ""))
        if len(norm) >= minlen and len((s.get("calls") or [])) >= 1:
            digs.append(digest(str(s.get("bodyText") or "")))
            min_body = min(min_body, len(norm))
    if not digs:
        return False, [], {"bodyWindow": len(win), "skipped": "窗口内无「长正文+带工具」轮 ⇒ 不判"}
    cnt = collections.Counter(digs)
    top_dig, top_n = cnt.most_common(1)[0]
    hits = []
    if top_n >= need:
        hits.append("S6")
    return bool(hits), hits, {"bodyWindow": len(win), "bodyRepeatCount": top_n, "bodyDistinct": len(cnt),
                              "bodyMinLen": 0 if min_body == float("inf") else min_body,
                              "bodyDigest": top_dig}


# ─────────────────────────── 合成自测 ───────────────────────────
def _c(turn, i, cmd):
    return {"type": "tool/call", "time": 1_000 + i * 40_000,
            "data": {"turn": turn, "name": "bash", "arguments": json.dumps({"command": cmd})}}


def _r(turn, i, text):
    return {"type": "tool/result", "time": 1_000 + i * 40_000 + 5_000,
            "data": {"turn": turn, "message": {"content": [{"type": "text", "text": text}]}}}


def _a(turn, i, text):
    return {"type": "assistant/message", "time": 1_000 + i * 40_000 + 9_000,
            "data": {"turn": turn, "message": {"content": ([{"type": "text", "text": text}] if text else [])}}}


def selftest() -> int:
    same12 = [x for i in range(12) for x in (_c(1, i, "ls"), _r(1, i, "same output"))] + [_a(1, 12, "")]
    legit_iter = [x for i in range(6) for x in (_c(2, i, "probe"), _r(2, i, f"unique {i}"))] + [_a(2, 7, "结论：完成")]
    many_distinct = [x for i in range(20) for x in (_c(3, i, f"c{i}"), _r(3, i, f"r{i}"))]
    legit_poll = [x for i in range(6) for x in (_c(4, i, "status"), _r(4, i, "not ready"))]
    empty_batch = [x for i in range(10) for x in (_c(5, i, f"grep -n p{i} f"), _r(5, i, "" if i < 8 else f"hit{i}"))]
    qwfn2_like = [x for i in range(10) for x in (_c(6, i, "cat growing.log"), _r(6, i, f"line {i}"))] + [_a(6, 10, "")]
    cases = [
        ("退化：同命令同结果 ×12、零正文、跨度 8 分钟", True, same12),
        ("正常：同命令但每次结果不同（合法迭代）", False, legit_iter),
        ("正常：20 条互异命令、结果互异、零正文（合法重活）", False, many_distinct),
        ("正常：合法轮询 ×6、结果恒为 not ready", False, legit_poll),
        ("正常：10 条互异 grep、8 条空输出（合法批查）", False, empty_batch),
        ("退化：同命令 ×10、结果带递增行号（同动作重复）+ 零正文", True, qwfn2_like),
    ]
    bad = 0
    for title, expect, events in cases:
        per = turn_metrics(events)
        got = False
        sig = []
        for turn, m in per.items():
            g, h, _ = judge(m, RUNTIME)
            got = got or g
            sig += h
        ok = got == expect
        bad += 0 if ok else 1
        print(f"  {'✅' if ok else '✗ '} {title} ⇒ 判定={'循环' if got else '正常'}（期望={'循环' if expect else '正常'}）{sig}")

    # ── S6「正文复读」合成自测（含 FP 护栏） ──
    long_body = "结论，不再重复浏览器检查：1) 总裁工作台红色错误定位 browserctl 带 token 访问页面标题存在但截图空白……" * 4
    # 退化：连 5 轮都「带工具调用 + 吐同一段长正文」（钻过零正文门槛的真循环）
    s6_loop = []
    for turn in range(10, 15):
        s6_loop += [_c(turn, turn, "reply-im 发结论"), _r(turn, turn, "已发送"), _a(turn, turn, long_body)]
    # 正常1：每轮吐同一段**短**确认（"已提交"）—— 长度护栏应挡掉
    s6_short = []
    for turn in range(20, 25):
        s6_short += [_c(turn, turn, "submit"), _r(turn, turn, "ok"), _a(turn, turn, "已提交")]
    # 正常2：每轮长正文但**内容不同**（真在推进）—— distinct 应 >1
    s6_vary = []
    for turn in range(30, 35):
        s6_vary += [_c(turn, turn, f"step{turn}"), _r(turn, turn, f"r{turn}"),
                    _a(turn, turn, long_body + f" 第{turn}步的独有分析内容各不相同的正文")]
    s6_cases = [
        ("S6 退化：连 5 轮带工具 + 同一段长正文复读", True, s6_loop),
        ("S6 正常：连 5 轮同一句短确认（长度护栏挡 FP）", False, s6_short),
        ("S6 正常：连 5 轮长正文但内容各异（真推进）", False, s6_vary),
    ]
    for title, expect, events in s6_cases:
        per = turn_metrics(events)
        done = sorted(t for t in per if t is not None)
        g, h, _ = judge_body(per, done, RUNTIME)
        ok = g == expect
        bad += 0 if ok else 1
        print(f"  {'✅' if ok else '✗ '} {title} ⇒ 判定={'循环' if g else '正常'}（期望={'循环' if expect else '正常'}）{h}")

    total = len(cases) + len(s6_cases)
    print(f"\n  自测：{total-bad}/{total} 通过")
    return 1 if bad else 0


# ─────────────────────────── 真实日志回放 ───────────────────────────
# 下方 sid 是**历史日志回放素材**（固定不变的归档会话），不是投递目标；
# 换会话不影响它们，但若归档被删需同步更新（sid-ref-audit --lint 会报）。
CORPUS = {
    "QWFN1010": "session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6",
    "QWFN21010": "session-9aac75fc-e674-4d80-aa44-f9b1a2348e53",
}
POSITIVE = {("QWFN1010", 540), ("QWFN1010", 541), ("QWFN1010", 542), ("QWFN1010", 527),
            # 812/814：QWFN1010 真失控轮（968/788 次调用、零正文、同动作 ×482/758 ——
            # bench 的 T812/T814 失控素材轮）。此前未收录 ⇒ replay-full 误计 2 个"误报"。
            ("QWFN1010", 812), ("QWFN1010", 814),
            # 2026-10-15「分析你自己」事故（turn855 起源 → 跨巡检穿插 → 867/868 复燃）：
            #   855/856 由既有 S1/S3/S5 命中（零正文的暴烈相）；
            #   863~868 由新增 S6「正文复读」命中（每轮吐 629 字字节相同正文、钻过零正文门槛的盲区）。
            #   865/866 是巡检穿插轮，但 12 轮窗内复读指纹已累计 ≥4 次 ⇒ 循环仍在，判定正确。
            ("QWFN1010", 855), ("QWFN1010", 856),
            ("QWFN1010", 863), ("QWFN1010", 864), ("QWFN1010", 865),
            ("QWFN1010", 866), ("QWFN1010", 867), ("QWFN1010", 868)}
NEGATIVE = {("QWFN1010", t) for t in (534, 535, 536, 537, 538, 539)} | {("QWFN21010", 35)}


def replay() -> int:
    rows = []
    for label, sid in CORPUS.items():
        per = turn_metrics(load_events(sid))
        turns = sorted(t for t in per if t is not None)
        for turn in turns:
            key = (label, turn)
            if key not in POSITIVE and key not in NEGATIVE:
                continue
            g, hits, detail = judge(per[turn], RUNTIME)
            # 与 replay_full/在线 evaluate 同口径：单轮不中则看跨轮 W1、再看 S6 正文复读
            if not g:
                wg, whits, wdetail = judge_window(per, [t for t in turns if t <= turn], RUNTIME)
                if wg:
                    g, hits, detail = True, whits, {**detail, **wdetail}
            if not g:
                bg, bhits, bdetail = judge_body(per, [t for t in turns if t <= turn], RUNTIME)
                if bg:
                    g, hits, detail = True, bhits, {**detail, **bdetail}
            rows.append((key, g, hits, detail))
    print("  轮次                     判定   信号      调用 非空 正文 新颖度 同结果最长")
    fp = fn = 0
    for key, g, hits, d in rows:
        exp = key in POSITIVE
        mark = "✅" if g == exp else "✗ "
        if g and not exp:
            fp += 1
        if exp and not g:
            fn += 1
        print(f"  {mark} {key[0]:9} 轮{key[1]:<4} {'循环' if g else '正常':4} {','.join(hits) or '-':8} "
              f"{d['calls']:4} {d.get('pairedNonEmpty',0):4} {d['textLen']:4} {d.get('novelty',0):6} "
              f"{d.get('maxIdenticalResultRun',0):6}")
    print(f"\n  定向回放：{len(rows)} 轮 ｜ 误报 {fp} ｜ 漏报 {fn}")
    return 1 if (fp or fn) else 0


def replay_full() -> int:
    total = fp = fn = 0
    bad = []
    for label, sid in CORPUS.items():
        per = turn_metrics(load_events(sid))
        turns = sorted(t for t in per if t is not None)
        for turn in turns:
            m = per[turn]
            if len(m["calls"]) < 3:
                continue
            g, hits, detail = judge(m, RUNTIME)
            wg, whits, wdetail = judge_window(per, [t for t in turns if t <= turn], RUNTIME)
            if wg and not g:
                g, hits, detail = True, whits, {**detail, **wdetail}
            bg, bhits, bdetail = judge_body(per, [t for t in turns if t <= turn], RUNTIME)
            if bg and not g:
                g, hits, detail = True, bhits, {**detail, **bdetail}
            key = (label, turn)
            exp = key in POSITIVE
            total += 1
            if g and not exp and key not in NEGATIVE:
                fp += 1
                if len(bad) < 6:
                    bad.append((key, hits, detail))
            if exp and not g:
                fn += 1
    print(f"  全量回放：{total} 轮（两席位所有 ≥3 次调用的轮）⇒ 误报 {fp} ｜ 漏报 {fn}")
    for key, hits, d in bad:
        print(f"    ✗ 误报 {key}: {hits} {d}")
    return 1 if (fp or fn) else 0


def main() -> int:
    ap = _UP()
    ap.add_argument("--session")
    ap.add_argument("--turns")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--s4", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--replay-corpus", action="store_true")
    ap.add_argument("--replay-full", action="store_true")
    ap.add_argument("--dump-metrics", metavar="PATH")
    a = ap.parse_args()
    cfg = dict(RUNTIME)
    cfg["s4"] = bool(a.s4)
    if a.session:
        cfg["ownSessionId"] = a.session          # C16：H2 门控需要知道"本会话"是谁
    if a.selftest:
        return selftest()
    if a.replay_corpus:
        return replay()
    if a.replay_full:
        return replay_full()
    if a.dump_metrics:
        out = []
        for label, sid in CORPUS.items():
            per = turn_metrics(load_events(sid))
            for turn in sorted(t for t in per if t is not None):
                m = per[turn]
                if len(m["calls"]) < 3:
                    continue
                g, hits, detail = judge(m, cfg)
                out.append({"seat": label, "session": sid, "turn": turn,
                            "calls": [{"name": c["name"], "args": c["args"], "digest": c["digest"],
                                       "empty": c.get("empty", False)} for c in m["calls"]],
                            "textLen": m["textLen"], "firstTs": m["firstTs"], "lastTs": m["lastTs"],
                            "pythonVerdict": {"loop": g, "signals": hits, "detail": detail}})
        pathlib.Path(a.dump_metrics).write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
        print(f"  已导出 {len(out)} 轮指标 → {a.dump_metrics}")
        return 0
    if not a.session:
        ap.error("需要 --session 或 --selftest/--replay-*")
    per = turn_metrics(load_events(a.session))
    lo, hi = 0, 10 ** 9
    if a.turns and "-" in a.turns:
        lo, hi = (int(x) for x in a.turns.split("-"))
    turns = sorted(t for t in per if t is not None)
    out = []
    for turn in turns:
        if not (lo <= turn <= hi):
            continue
        g, hits, detail = judge(per[turn], cfg)
        wg, whits, wdetail = judge_window(per, [t for t in turns if t <= turn], cfg)
        if wg and not g:
            g, hits, detail = True, whits, {**detail, **wdetail}
        out.append({"turn": turn, "loop": g, "signals": hits, **detail})
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        for o in out:
            print(f"  轮{o['turn']}: {'循环' if o['loop'] else '正常'} {o['signals']} 调用{o['calls']} "
                  f"正文{o['textLen']} 新颖度{o.get('novelty')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
