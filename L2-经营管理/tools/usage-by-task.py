#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按 TASK 追 AG 的调用/上下文/唤醒，做 TOP3 对照分析（总裁 2026-11-26 12:0x 要求）。

口径（全部有原始记录可回溯，禁猜）：
  归属     = 该轮 user/assistant 文本里出现 TSK-xxx（或 task 的 dedup_key）；无则落 (未归属)
  调用次数 = assistant 发出的 tool-call 数
  上下文长度 = 单次调用的输入量 = cacheRead + inputNew（即每次真实喂进去多少）
             记录 max / 中位 / >200K 的超长次数
  唤醒     = 该轮首条 user 消息是【小脑】/schedule/定时巡检
  交流     = 该轮首条 user 消息带 ag-chat 发件人横幅
  返工     = 同会话内「同工具 + 同参数」出现 ≥3 次的冗余份数（参数长度 >20 才算，防空参误判）
  失败     = 工具结果带 error / isError

用法：
  python3 tools/usage-by-task.py --from 2026-11-24 --to 2026-11-26            # 打表
  python3 tools/usage-by-task.py --from 2026-11-24 --to 2026-11-26 --json      # 机器读
  python3 tools/usage-by-task.py --daily                                        # 昨天→今天，出日报 md
"""
import argparse, collections, datetime, glob, hashlib, json, os, re, statistics, subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GLOBS = ["/home/cx/.dsh-02/sessions/**/session*.jsonl.zstd", "/home/cx/.dsh/sessions/**/session*.jsonl.zstd"]
TASK_RE = re.compile(r"TSK-[A-Z]+-[0-9]{3,}")
CHAT_RE = re.compile(r"【发件人：|chat-\d{8}-\d{6}")
WAKE_RE = re.compile(r"【小脑】|SCHEDULE REMINDER|reminder_prompt|定时巡检|任务到期")
LONG_CTX = 200_000


def clones():
    d = json.load(open(os.path.join(ROOT, "config/agnet/clones.json"), encoding="utf-8"))
    return {((c.get("sid_current") or "").replace("session-", "")): (c.get("seat") or "?", c.get("clone_id") or "?")
            for c in (d.get("clones") or []) if c.get("sid_current")}


def day_of(ts):
    return datetime.datetime.fromtimestamp(ts / 1000, datetime.timezone.utc).strftime("%Y-%m-%d")


def tasks():
    out = {}
    # 主真源：看板导出的 task-board.json（DEL/GRV/DEC 三个 tab）
    tb = os.path.join(ROOT, "reviews-site/data/task-board.json")
    if os.path.exists(tb):
        try:
            d = json.load(open(tb, encoding="utf-8"))
            for tab in (d.get("tabs") or {}).values():
                _rows = tab if isinstance(tab, list) else (tab.get("items") or tab.get("rows") or [])
                for r in _rows:
                    if r.get("id"):
                        out.setdefault(r["id"], r)
        except Exception:
            pass
    p = os.path.join(ROOT, "reports/task-registry.jsonl")
    if not os.path.exists(p):
        return out
    for line in open(p, encoding="utf-8"):
        try:
            r = json.loads(line)
        except Exception:
            continue
        tid = r.get("task_id")
        if tid:
            out[tid] = r
    return out


def scan(cmap, dfrom, dto):
    """{(task, seat, clone): stats}"""
    st = collections.defaultdict(lambda: {
        "tokens": 0, "hit": 0, "miss": 0, "out": 0, "calls": 0, "turns": 0,
        "wake": 0, "chat": 0, "ctx_max": 0, "ctx_list": [], "long_ctx": 0,
        "repeat": 0, "errors": 0})
    for g in GLOBS:
        for p in sorted(glob.glob(g, recursive=True)):
            if ".bak" in os.path.basename(p):
                continue
            sid = os.path.basename(os.path.dirname(p)).replace("session-", "")
            seat, clone = cmap.get(sid, ("(未登记)", "?"))
            try:
                raw = subprocess.run(["zstd", "-dc", p], capture_output=True, timeout=180).stdout
            except Exception:
                continue
            cur = "(未归属)"          # 当前轮归属的任务
            seen = collections.Counter()
            for line in raw.splitlines():
                if b"TSK-" not in line and b"assistant" not in line and b"user/message" not in line \
                   and b"tool/" not in line:
                    continue
                try:
                    o = json.loads(line)
                except Exception:
                    continue
                t = o.get("type")
                d = o.get("data") or {}
                ts = o.get("time") or 0
                if isinstance(ts, str):
                    try:
                        ts = datetime.datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp() * 1000
                    except Exception:
                        ts = 0
                day = day_of(ts) if ts else ""
                inrange = dfrom <= day <= dto
                if t == "user/message":
                    _tn = (d.get("turn") or 0)
                    txt = json.dumps(d, ensure_ascii=False)[:6000]
                    m = TASK_RE.search(txt)
                    cur = m.group(0) if m else "(未归属)"   # 每轮重置：不粘上一次的 TASK 号
                    k = st[(cur, seat, clone)]
                    if not inrange:
                        continue
                    k["turns"] += 1
                    if WAKE_RE.search(txt):
                        k["wake"] += 1
                    if CHAT_RE.search(txt):
                        k["chat"] += 1
                    continue
                if not inrange:
                    continue
                if t == "tool/call":
                    nm = d.get("name") or "?"
                    args = str(d.get("arguments") or "")
                    k = st[(cur, seat, clone)]
                    k["calls"] += 1
                    if len(args) > 20:
                        seen[(nm, hashlib.md5(args.encode()).hexdigest())] += 1
                    continue
                if t == "assistant/message":
                    u = d.get("usage") or {}
                    hit = int(u.get("cacheReadTokens") or 0)
                    miss = int(u.get("inputTokens") or 0)
                    out = int(u.get("outputTokens") or 0)
                    k = st[(cur, seat, clone)]
                    k["hit"] += hit; k["miss"] += miss; k["out"] += out
                    k["tokens"] += hit + miss + out
                    ctx = hit + miss
                    if ctx:
                        k["ctx_list"].append(ctx)
                        k["ctx_max"] = max(k["ctx_max"], ctx)
                        if ctx > LONG_CTX:
                            k["long_ctx"] += 1
                    _ = None
                elif t in ("tool/result", "tool/error"):
                    msg = d.get("message") or {}
                    txt = json.dumps(msg, ensure_ascii=False)[:2000].lower()
                    if t == "tool/error" or msg.get("isError") is True or '"iserror": true' in txt \
                       or 'permission denied' in txt or 'traceback (most recent call last)' in txt:
                        st[(cur, seat, clone)]["errors"] += 1
            for (nm, h), n in seen.items():
                if n >= 3:
                    # 冗余份数记到该会话最后归属的任务上
                    st[(cur, seat, clone)]["repeat"] += n - 1
    return st


def build(dfrom, dto):
    cmap = clones(); st = scan(cmap, dfrom, dto); tk = tasks()
    rows = []
    for (task, seat, clone), k in st.items():
        ctx = k["ctx_list"]
        rows.append({
            "task": task, "ag": seat, "clone": clone,
            "title": (tk.get(task) or {}).get("title", "")[:60],
            "status": (tk.get(task) or {}).get("status", ""),
            "tokens": k["tokens"], "calls": k["calls"], "turns": k["turns"],
            "hit": k["hit"], "miss": k["miss"], "out": k["out"],
            "wake": k["wake"], "chat": k["chat"],
            "ctx_max": k["ctx_max"], "ctx_med": int(statistics.median(ctx)) if ctx else 0,
            "long_ctx": k["long_ctx"], "repeat": k["repeat"], "errors": k["errors"],
            "tok_per_call": int(k["tokens"] / k["calls"]) if k["calls"] else 0,
            "calls_per_turn": round(k["calls"] / k["turns"], 1) if k["turns"] else 0,
        })
    rows.sort(key=lambda r: -r["tokens"])
    return {"range": [dfrom, dto], "rows": rows}


def kpi_section(dfrom, dto):
    """把无效调用率（K1/K2，目标 5%）并进日报"""
    try:
        out = subprocess.run([__import__("sys").executable, os.path.join(ROOT, "tools/ineffective-rate.py"),
                              "--from", dfrom, "--to", dto, "--json"],
                             capture_output=True, text=True, timeout=600).stdout
        k = json.loads(out)
    except Exception as e:
        return ["", "## 5 无效调用率（取数失败：%s）" % e]
    L = ["", "## 5 无效调用率（目标 ≤%.0f%%）" % k["target"], "",
         "| AG/分身 | K1 无效调用 | K2 无效轮次 | 调用 | 轮次 | 失败 | 空转+守夜 | 判定 |",
         "|---|---|---|---|---|---|---|---|"]
    for r in k["rows"][:10]:
        L.append("| %s/%s | %.1f%% | %.1f%% | %d | %d | %d | %d | %s |" % (
            r["ag"], r["clone"], r["k1"], r["k2"], r["calls"], r["turns"], r["errors"],
            r["idle"] + r["wake_nop"], "✅" if r["pass"] else "❌"))
    bad = [r for r in k["rows"] if not r["pass"]]
    L += ["", "超标 %d 席 ⇒ 当日红项：先查失败调用是盲改还是真错，再查守夜轮是否在等裁定。" % len(bad)]
    return L


def report_md(d, top=3):
    lines = ["# 每日 TASK×AG 用量 TOP%d 分析（%s ~ %s）" % (top, d["range"][0], d["range"][1]), ""]
    rows = [r for r in d["rows"] if r["task"] != "(未归属)"]
    lines.append("## 1 全量 TASK 排行（按 token）")
    lines += ["| TASK | AG/分身 | tokens | 调用 | 单次token | 上下文max | 唤醒 | 交流 | 返工 | 失败 |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows[:12]:
        lines.append("| %s | %s/%s | %.1fM | %d | %d | %.0fK | %d | %d | %d | %d |" % (
            r["task"], r["ag"], r["clone"], r["tokens"] / 1e6, r["calls"], r["tok_per_call"],
            r["ctx_max"] / 1000, r["wake"], r["chat"], r["repeat"], r["errors"]))
    na = sum(r["tokens"] for r in d["rows"] if r["task"] == "(未归属)")
    tot = sum(r["tokens"] for r in d["rows"])
    lines += ["", "未归属 token：%.1fM / %.1fM（%.1f%%）—— 归不上的部分说明这些轮次没有任何 TASK 号可追"
              % (na / 1e6, tot / 1e6, na / tot * 100 if tot else 0), ""]

    lines.append("## 2 TOP%d 逐单拆解" % top)
    for r in rows[:top]:
        fail_pct = r["errors"] / r["calls"] * 100 if r["calls"] else 0
        rep_pct = r["repeat"] / r["calls"] * 100 if r["calls"] else 0
        eff = "出工不出力嫌疑" if (r["wake"] > r["turns"] * 0.3 or fail_pct > 10 or rep_pct > 20) else "正常"
        lines += ["", "### %s · %s/%s — %s" % (r["task"], r["ag"], r["clone"], r["title"] or "(无标题)"),
                  "- 消耗：%.1fM tokens（命中 %.1fM / 未命中 %.1fM / 输出 %.2fM），%d 次调用，%d 轮"
                  % (r["tokens"] / 1e6, r["hit"] / 1e6, r["miss"] / 1e6, r["out"] / 1e6, r["calls"], r["turns"]),
                  "- 上下文：单次最大 %.0fK，中位 %.0fK，超 200K 次数 %d" % (r["ctx_max"] / 1000, r["ctx_med"] / 1000, r["long_ctx"]),
                  "- 结构：定时唤醒 %d 轮（%.0f%%）、AG 交流 %d 轮、返工冗余 %d 次（%.1f%%）、失败调用 %d 次（%.1f%%）"
                  % (r["wake"], r["wake"] / r["turns"] * 100 if r["turns"] else 0, r["chat"], r["repeat"], rep_pct, r["errors"], fail_pct),
                  "- 判读：**%s**（判据：唤醒占比>30%% / 返工>20%% / 失败>10%% 任一命中）" % eff]

    lines.append("")
    lines.append("## 3 AG 维度对照（同区间跨分身）")
    by_ag = collections.defaultdict(lambda: collections.Counter())
    for r in d["rows"]:
        k = (r["ag"], r["clone"])
        for f in ("tokens", "calls", "turns", "wake", "chat", "repeat", "errors"):
            by_ag[k][f] += r[f]
        by_ag[k]["ctxmax"] = max(by_ag[k]["ctxmax"], r["ctx_max"])
    lines += ["| AG/分身 | tokens | 调用 | 唤醒% | 交流% | 返工% | 失败% | 上下文max |", "|---|---|---|---|---|---|---|---|"]
    for (ag, cl), v in sorted(by_ag.items(), key=lambda x: -x[1]["tokens"])[:8]:
        t = v["turns"] or 1
        lines.append("| %s/%s | %.1fM | %d | %.0f%% | %.0f%% | %.0f%% | %.0f%% | %.0fK |" % (
            ag, cl, v["tokens"] / 1e6, v["calls"], v["wake"] / t * 100, v["chat"] / t * 100,
            v["repeat"] / (v["calls"] or 1) * 100, v["errors"] / (v["calls"] or 1) * 100, v["ctxmax"] / 1000))
    lines += ["", "## 4 结论（自动生成，需人复核）",
              "- 唤醒与返工是「出工不出力」的两个主抓手，两者都高 = 上下文在自我循环。",
              "- 归不上的 token 占比超过 20% ⇒ 派单时未带 TASK 号，先修流程再谈降本。"]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="dfrom")
    ap.add_argument("--to", dest="dto")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--daily", action="store_true")
    ap.add_argument("--top", type=int, default=3)
    a = ap.parse_args()
    if a.daily or not a.dfrom:
        today = datetime.datetime.now().strftime("%Y-%m-%d")
        y = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        a.dfrom, a.dto = (a.dfrom or y), (a.dto or today)
    d = build(a.dfrom, a.dto)
    out_dir = os.path.join(ROOT, "reports/usage")
    os.makedirs(out_dir, exist_ok=True)
    json.dump(d, open(os.path.join(out_dir, "by-task.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    md_txt = report_md(d, a.top)
    md = md_txt + "\n".join(kpi_section(a.dfrom, a.dto)) + "\n"
    if a.daily:
        os.makedirs(os.path.join(out_dir, "daily"), exist_ok=True)
        p = os.path.join(out_dir, "daily", "top3-task-%s.md" % a.dto)
        open(p, "w", encoding="utf-8").write(md)
        print("  日报已写 %s" % p)
    if a.json:
        print(json.dumps(d, ensure_ascii=False))
    else:
        print(md)


if __name__ == "__main__":
    main()
