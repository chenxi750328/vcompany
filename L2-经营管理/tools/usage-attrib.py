#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用量归因（v3，source.kind 权威版）· 2026-11-26

## 为什么改成 v3
v2 用文本关键词猜「这一轮是谁触发的」，把注入型消息（时刻戳/规则/技能清单）也算进人类指令，
结果"人类指令"占比虚高到 15%~23%——总裁直接指出"我打不出这么多字"。
实际每条 `user/message` 都带 `data.source.kind`（实测 24 种），这是权威触发源，不需要猜。

## 口径
- **请求（request）** = 一条 `assistant/message` = 一次模型调用，与官网 request_count 同口径。
- **轮（turn）** = 同 `data.turn` 归并；一轮里可以有多条请求（多步工具循环）。
- **触发源** = 该轮所有 `user/message` 的 kind 集合，优先级：
  user(真人/派单) > session-mail > schedule > goal > compact-checkpoint > AG内部 > 系统注入
- **TASK 归属** = 该轮文本里出现 `TSK-...` 才记 TASK，否则按触发源归类。

用法：
  python3 tools/usage-attrib.py --from 2026-11-22 --to 2026-11-26            # 汇总
  python3 tools/usage-attrib.py --from 2026-11-22 --to 2026-11-26 --by-day   # 按天
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOBS = ["/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd", "/home/cx/.dsh/sessions/**/session*.jsonl.zstd"]
TASK_RE = re.compile(r"TSK-[A-Z]+-[0-9]{3,}")
PRIORITY = [
    ("user:rpc", "[会话发起(rpc)]"),
    ("user:auto", "[自动续跑(无rpc)]"),
    ("session-mail", "[会话间消息]"),
    ("schedule", "[调度唤醒]"),
    ("goal", "[goal 续轮]"),
    ("tool-goal", "[goal 续轮]"),
    ("compact-checkpoint", "[压缩检查点]"),
    ("agent-message", "[AG 内部动作]"),
    ("team-message", "[AG 内部动作]"),
    ("subagent-settled", "[子代理回执]"),
    ("subagent-report", "[子代理回执]"),
    ("tool-jobs", "[后台作业回执]"),
    ("repeat-tool-reminder", "[重复调用提醒]"),
]
INJECT = "[系统注入(时刻戳/规则/技能清单)]"


ACTION_FIRST = os.environ.get("ATTRIB_ORDER") == "action"
NO_TASK = os.environ.get("ATTRIB_NO_TASK") == "1"   # 只看触发方式轴，不认 TASK 号


def classify(kinds, texts):
    """kinds 里 user 按 rpcId 细分：带 rpcId=会话被发起（人/派单），不带=自动续跑注入"""
    joined = "\n".join(texts)
    m = TASK_RE.search(joined)
    ks = set(kinds)
    if m and not ACTION_FIRST and not NO_TASK:
        return m.group(0)
    if ACTION_FIRST:
        for k, label in PRIORITY:
            if k in ks:
                return label
        if m:
            return m.group(0)
        return INJECT
    if "user:rpc" in ks:
        return "[会话发起(rpc)]"
    if "user:auto" in ks:
        return "[自动续跑(无rpc)]"
    for k, label in PRIORITY:
        if k in ks:
            return label
    return INJECT


def clones():
    d = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))
    return {(c.get("sid_current") or ""): (c.get("seat") or "?", c.get("clone_id") or "?")
            for c in (d.get("clones") or []) if c.get("sid_current")}


def day_of(ts):
    return datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def scan_turns(dfrom, dto, cmap):
    """逐轮明细（总裁 2026-11-30 批 L1 后新增）：一轮 = 一个 turn。

    返回 list[dict]：day/seat/clone/sid/turn/req/calls/turn_tok/hit/miss/out/tools
      tools = [(tool_name, sig)]，sig = 参数 sha1 前 12 位（用于查"同轮重复读"）。
    **本函数是同一份解析器的第二个出口**——不要在别处再写一份 zstd 解析。
    """
    rows = []
    for g in GLOBS:
        for p in sorted(glob.glob(g, recursive=True)):
            if ".bak" in os.path.basename(p):
                continue
            sid = os.path.basename(os.path.dirname(p))
            seat, clone = cmap.get(sid, ("(未登记)", "?"))
            try:
                raw = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=300).stdout
            except Exception:
                continue
            cur_turn, cur = None, None

            def flush():
                nonlocal cur
                if cur:
                    rows.append(cur)
                cur = None

            for line in raw.splitlines():
                if b"/message" not in line and b'"tool/call"' not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t, d = o.get("type"), (o.get("data") or {})
                ts = o.get("time") or 0
                if isinstance(ts, str):
                    try:
                        ts = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
                    except Exception:
                        ts = 0
                inwin = bool(ts) and (dfrom <= day_of(ts) <= dto)
                if not inwin:
                    continue
                if t == "tool/call":
                    if cur is None:
                        continue
                    cur["calls"] += 1
                    name = d.get("name") or d.get("toolName") or "?"
                    args = d.get("arguments") or d.get("args") or d.get("input") or {}
                    sig = hashlib.sha1(json.dumps(args, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]
                    cur["tools"].append((name, sig))
                    continue
                if t != "assistant/message":
                    continue
                turn = d.get("turn")
                if turn != cur_turn:
                    flush()
                    cur_turn = turn
                    cur = {"day": day_of(ts), "seat": seat, "clone": clone, "sid": sid, "turn": turn,
                           "req": 0, "calls": 0, "hit": 0, "miss": 0, "out": 0, "tools": []}
                u = d.get("usage") or {}
                cur["req"] += 1
                cur["hit"] += int(u.get("cacheReadTokens") or 0)
                cur["miss"] += int(u.get("inputTokens") or 0)
                cur["out"] += int(u.get("outputTokens") or 0)
            flush()
    return rows


def scan(dfrom, dto, cmap, byday):
    # ★ 2026-11-30T10:4x（总裁：成本按「输入 / 输入命中 / 输出」加权，本地也计 token）
    #   在这里**加三个累计量**，不动既有字段 ⇒ 老读者（读 tokens）零影响。
    stat = collections.defaultdict(lambda: {"tokens": 0, "calls": 0, "turns": 0, "req": 0,
                                            "hit": 0, "miss": 0, "out": 0})
    for g in GLOBS:
        for p in sorted(glob.glob(g, recursive=True)):
            if ".bak" in os.path.basename(p):
                continue
            sid = os.path.basename(os.path.dirname(p))
            seat, clone = cmap.get(sid, ("(未登记)", "?"))
            raw = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=300).stdout
            buf, cur_turn, cur = [], None, None

            def flush():
                nonlocal cur
                if not cur:
                    return
                cat = classify(cur["kinds"], cur["texts"])
                key = (cur["day"], seat, clone, cat) if byday else (seat, clone, cat)
                v = stat[key]
                v["tokens"] += cur["tok"]; v["calls"] += cur["calls"]; v["req"] += cur["req"]; v["turns"] += 1
                v["hit"] += cur.get("hit", 0); v["miss"] += cur.get("miss", 0); v["out"] += cur.get("out", 0)
                cur = None

            for line in raw.splitlines():
                if b"/message" not in line and b'"tool/call"' not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t, d = o.get("type"), (o.get("data") or {})
                ts = o.get("time") or 0
                if isinstance(ts, str):
                    try:
                        ts = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
                    except Exception:
                        ts = 0
                inwin = bool(ts) and (dfrom <= day_of(ts) <= dto)
                if t == "user/message":
                    if inwin:
                        _src = d.get("source") or {}
                        _k = _src.get("kind") or "?"
                        if _k == "user":
                            _k = "user:rpc" if _src.get("rpcId") else "user:auto"
                        buf.append((_k, json.dumps(d, ensure_ascii=False)[:3000]))
                    continue
                if not inwin:
                    continue
                if t == "tool/call":
                    if cur:
                        cur["calls"] += 1
                    continue
                if t != "assistant/message":
                    continue
                turn = d.get("turn")
                if turn != cur_turn:
                    flush()
                    cur_turn = turn
                    cur = {"kinds": [k for k, _ in buf], "texts": [x for _, x in buf],
                           "tok": 0, "calls": 0, "req": 0, "day": day_of(ts),
                           "hit": 0, "miss": 0, "out": 0}
                    buf = []
                u = d.get("usage") or {}
                cur["req"] += 1
                _h, _m, _o = (int(u.get("cacheReadTokens") or 0), int(u.get("inputTokens") or 0),
                              int(u.get("outputTokens") or 0))
                cur["hit"] += _h; cur["miss"] += _m; cur["out"] += _o
                cur["tok"] += _h + _m + _o
            flush()
    return stat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom", required=True)
    ap.add_argument("--to", dest="dto", required=True)
    ap.add_argument("--by-day", action="store_true")
    ap.add_argument("--md", default=None)
    a = ap.parse_args()
    st = scan(a.dfrom, a.dto, clones(), a.by_day)
    tot = sum(v["tokens"] for v in st.values()) or 1
    req = sum(v["req"] for v in st.values())
    L = ["# 用量归因 v3（source.kind 权威口径）· %s ~ %s" % (a.dfrom, a.dto), "",
         "> 请求=一次 assistant/message=一次模型调用（与官网 request_count 同口径）；轮=同 turn 归并。", ""]
    if a.by_day:
        days = sorted({k[0] for k in st})
        L += ["| 天 | 请求 | 轮 | tokens | 人类/派单 | 会话间消息 | 调度唤醒 | goal续轮 | 压缩检查点 | TASK级 | 系统注入 |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
        for d in days:
            agg = collections.Counter()
            dreq = dturn = 0
            dtok = 0
            for k, v in st.items():
                if k[0] != d:
                    continue
                agg["TASK" if not k[3].startswith("[") else k[3]] += v["tokens"]
                dreq += v["req"]; dturn += v["turns"]; dtok += v["tokens"]
            t = dtok or 1
            pc = lambda x: "%.1f%%" % (agg[x] / t * 100)
            L.append("| %s | %d | %d | %.1fM | %s | %s | %s | %s | %s | %s | %s |" % (
                d, dreq, dturn, dtok / 1e6, pc("[会话发起(rpc)]"), pc("[会话间消息]"), pc("[调度唤醒]"),
                pc("[goal 续轮]"), pc("[压缩检查点]"), pc("TASK"), pc(INJECT)))
        L += ["", "## 每席按天（tokens）", "", "| 天 | main | DP | QWFN2 | 其他席 |", "|---|---|---|---|---|"]
        for d in days:
            per = collections.Counter()
            for k, v in st.items():
                if k[0] == d:
                    per[k[2]] += v["tokens"]
            other = sum(v for c, v in per.items() if c not in ("main", "DP", "QWFN2")) / 1e6
            L.append("| %s | %.1fM | %.1fM | %.1fM | %.1fM |" % (d, per["main"] / 1e6, per["DP"] / 1e6,
                                                                 per["QWFN2"] / 1e6, other))
        L += ["", "## 每天 TOP3 TASK", "", "| 天 | # | TASK | 席/分身 | tokens | 请求 |", "|---|---|---|---|---|---|"]
        for d in days:
            sub = sorted([(k[3], k[1], k[2], v) for k, v in st.items() if k[0] == d and not k[3].startswith("[")],
                         key=lambda x: -x[3]["tokens"])[:3]
            for i, (tk, seat, cl, v) in enumerate(sub, 1):
                L.append("| %s | %d | %s | %s/%s | %.1fM | %d |" % (d, i, tk, seat, cl, v["tokens"] / 1e6, v["req"]))
    else:
        agg = collections.Counter(); aggq = collections.Counter(); aggt = collections.Counter()
        for k, v in st.items():
            key = "TASK" if not k[2].startswith("[") else k[2]
            agg[key] += v["tokens"]; aggq[key] += v["req"]; aggt[key] += v["turns"]
        L += ["合计 **%d 次请求 / %d 轮 / %.2fB tokens**" % (req, sum(v["turns"] for v in st.values()), tot / 1e9), "",
              "| 触发源 | tokens | 占比 | 请求 | 轮 | 每轮请求 |", "|---|---|---|---|---|---|"]
        for k, v in agg.most_common(15):
            L.append("| %s | %.1fM | %.1f%% | %d | %d | %.1f |" % (
                k, v / 1e6, v / tot * 100, aggq[k], aggt[k], aggq[k] / aggt[k] if aggt[k] else 0))
    md = "\n".join(L) + "\n"
    print(md)
    out = a.md or os.path.join(ROOT, "reports/usage/report-%s-%s.md" % (
        "byday-v3" if a.by_day else "attrib-v3", a.dfrom[:10] + "-" + a.dto[:10]))
    open(out, "w", encoding="utf-8").write(md)
    json.dump({"range": [a.dfrom, a.dto],
               "rows": [{"seat": (k[1] if len(k) > 3 else k[0]), "clone": (k[2] if len(k) > 3 else k[1]),
                         "day": (k[0] if len(k) > 3 else None), "key": (k[3] if len(k) > 3 else k[2]), **v}
                        for k, v in st.items()]},
              open(os.environ.get("ATTRIB_JSON") or os.path.join(ROOT, "reports/usage/attrib-v3.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print(">> 已写 %s" % out)


if __name__ == "__main__":
    main()
