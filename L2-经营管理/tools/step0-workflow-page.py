#!/usr/bin/env python3
"""step0-workflow-page.py —— STEP0 工作流状态页（静态 HTML，8300 直接可看）

★ 为什么要有这个件（总裁 2026-11-29 原话）：
  「STEP0的任务你搞了WORKFLOW，怎么没有自动推进完成呢，没看懂，你搞个页面展示一个这个WORKFLOW的状态。」
  所以本页要回答的不是"进度百分比"，而是三件事：
    ① **闸门在哪一格**（S0-1…S0-5b 逐条：绿/红/未实现，带判据与证据）
    ② **卡在谁手里、停了多久**（每张卡的时间戳与停滞小时数，现算，不读别人的结论）
    ③ **哪个自动件本该推进它、为什么不推进**（自动件清单 + 它们各自"不做"什么）
  判据：页面上的每个数字都必须能由 `--json` 复算；不能复算的数字不许上页。

★ 三条纪律（与我今晚其它判据件一致）：
  ① 文档声称 vs 台账实测 **并排**（文档是快照，台账是现状；两者不一致本身就是信息，不许只显示一个）
  ② 每个数带时刻；「多久没动」按 `updated_ts` 现算，不用手写
  ③ 判据缺字段就说缺（如 S0-5b 未实现 ⇒ 显示 ❌未实现，不显示"进行中"）

用法：
  python3 tools/step0-workflow-page.py                 # 生成并写 reviews-site/STEP0-WORKFLOW.html
  python3 tools/step0-workflow-page.py --json          # 只输出机读数据（同一份计算）
  python3 tools/step0-workflow-page.py --check         # 只校验：文件存在且比台账新、关键段齐全
退出码：0 正常 / 3 有红（闸门红或页面比台账旧）/ 20 写失败
"""
import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.environ.get("TASK_REGISTRY") or os.path.join(ROOT, "data/task-registry.jsonl")
PLAN = os.path.join(ROOT, "docs/05-design/STEP0_项目计划_V1.md")
OUT = os.path.join(ROOT, "reviews-site/STEP0-WORKFLOW.html")
QUEUE = os.path.join(ROOT, "data/dispatch/queue.jsonl")

UNITS = [
    ("dptest-dispatch-poll.timer", "投递唤醒（dispatch-poll --once）", "只投递/唤醒；不改卡状态、不替人做评审"),
    ("dptest-dispatch-shadow.timer", "门禁影子模式（dispatch-gate --shadow）", "只影子判定；不拦、不写台账"),
    ("dsh-config-guard.timer", "DSH 配置守卫", "只管 DSH 配置/进程，与 STEP0 卡无关"),
    ("dsh-rules-guard.timer", "规则守卫", "只管规则注入件，与 STEP0 卡无关"),
]


def load_cards(path):
    cards = {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            cid = r.get("id")
            if cid:
                cards[str(cid)] = r
    return cards


def ts(s):
    import datetime
    if not s:
        return None
    try:
        return datetime.datetime.fromisoformat(str(s))
    except ValueError:
        return None


def age_h(ts_str, now):
    d = ts(ts_str)
    if d is None or now is None:
        return None
    return round((now - d).total_seconds() / 3600, 1)


def parse_plan():
    """从计划文档抽 S0 阶梯、里程碑、五域，原文照录（不改写）。"""
    s0, miles, domains = [], [], []
    if not os.path.exists(PLAN):
        return s0, miles, domains
    with open(PLAN, encoding="utf-8") as f:
        for line in f:
            s = line.rstrip("\n")
            m = re.match(r"\|\s*(S0-[0-9][a-z]?)\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*(.*?)\s*\|\s*$", s)
            if m:
                s0.append({"id": m.group(1), "criteria": m.group(2).strip(),
                           "evidence": m.group(3).strip(), "status": m.group(4).strip()})
                continue
            m = re.match(r"\|\s*\**(M[0-3] [^*|]+)\**\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*$", s)
            if m:
                miles.append({"id": m.group(1).strip(), "need": m.group(2).strip(),
                              "stuck": m.group(3).strip()})
                continue
            m = re.match(r"\|\s*\**([A-E]) ([^|*]+)\**\s*\|\s*(\d+)\s*\|\s*([^|]+)\|\s*([^|]+)\|\s*(.*?)\s*\|\s*$", s)
            if m:
                domains.append({"key": m.group(1), "name": m.group(2).strip(),
                                "n_doc": int(m.group(3)), "dist_doc": m.group(4).strip(),
                                "owner": m.group(5).strip(), "desc": m.group(6).strip()})
    return s0, miles, domains


def ids_in(text, cards):
    """从一段文档文本里认出卡号：完整 id 或 4 位数字（在台账里唯一命中才算，不猜）。"""
    out = []
    for m in re.finditer(r"TSK-[A-Z]+-[0-9]{4,}", text):
        if m.group(0) in cards:
            out.append(m.group(0))
    for m in re.finditer(r"(?<![0-9A-Za-z-])(\d{4})(?![0-9A-Za-z])", text):
        cand = "TSK-DEL-" + m.group(1)
        if cand in cards:
            out.append(cand)
    seen, res = set(), []
    for x in out:
        if x not in seen:
            seen.add(x)
            res.append(x)
    return res


def unit_state(unit):
    try:
        r = subprocess.run(["systemctl", "--user", "show", unit, "-p", "ActiveState", "-p", "NextElapseUSecRealtime"],
                           capture_output=True, text=True, timeout=10)
        d = {}
        for line in r.stdout.splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                d[k] = v
        return d.get("ActiveState", "unknown"), d.get("NextElapseUSecRealtime", "")
    except Exception as e:  # 查不到不是缺陷，但要显示"查不到"
        return "query_failed(%s)" % type(e).__name__, ""


def queue_stats():
    st = {"rows": 0, "queued": 0, "delivered": 0, "abandoned": 0, "dead": 0, "step0_events": 0,
          "step0_delivered": 0, "step0_abandoned": 0}
    if not os.path.exists(QUEUE):
        return st
    last = {}
    with open(QUEUE, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                r = json.loads(line)
            except json.JSONDecodeError:
                continue
            st["rows"] += 1
            ev = r.get("ev")
            if ev == "enqueue":
                st["queued"] += 1
            elif ev == "delivered":
                st["delivered"] += 1
            elif ev == "abandoned":
                st["abandoned"] += 1
            elif ev == "dead":
                st["dead"] += 1
            tid = str(r.get("task_id") or "")
            if tid.startswith("STEP0"):
                st["step0_events"] += 1
                if ev == "delivered":
                    st["step0_delivered"] += 1
                elif ev == "abandoned":
                    st["step0_abandoned"] += 1
            last[tid] = ev
    st["tasks_last_enqueue"] = sum(1 for v in last.values() if v == "enqueue")
    return st


def build():
    import datetime
    now = datetime.datetime.now().astimezone()
    cards = load_cards(LEDGER)
    s0, miles, domains = parse_plan()

    # 五域：文档声称 vs 台账实测
    for d in domains:
        ids = ids_in(d["desc"], cards)
        d["ids"] = ids
        live = {}
        stalest = None
        for i in ids:
            v = cards.get(i) or {}
            live[str(v.get("status"))] = live.get(str(v.get("status")), 0) + 1
            a = age_h(v.get("updated_ts"), now)
            if a is not None and (stalest is None or a > stalest[1]):
                stalest = (i, a, v.get("status"), v.get("owner_seat"))
        d["live"] = live
        d["n_live"] = len(ids)
        d["stalest"] = stalest

    # 主链卡（硬编码但每条都写 why：这些是计划文档第 4/5 节点名的主链）
    MAIN = ["TSK-DEL-0443", "TSK-DEL-0440", "TSK-DEL-0441", "TSK-DEL-0442",
            "TSK-DEL-0641", "TSK-DEL-0642", "TSK-DEL-0558", "TSK-DEL-0536"]
    main_rows = []
    for i in MAIN:
        v = cards.get(i) or {}
        main_rows.append({"id": i, "status": v.get("status"), "owner": v.get("owner_seat"),
                          "updated": v.get("updated_ts"), "age_h": age_h(v.get("updated_ts"), now),
                          "title": str(v.get("title") or "")[:60]})

    # 0558 的 8 张子单（按计划文档 W0–W7 的名字，用台账 parent 字段或标题命中）
    subs = []
    for k, v in cards.items():
        if str(v.get("parent_id") or v.get("parent")) == "TSK-DEL-0558":
            subs.append({"id": k, "status": v.get("status"), "owner": v.get("owner_seat"),
                         "age_h": age_h(v.get("updated_ts"), now), "title": str(v.get("title") or "")[:40]})
    subs.sort(key=lambda x: x["id"])

    # 停滞榜：open/in_progress/blocked 里最久未动的 8 张（域：计划文档提到的卡）
    pool = set()
    for d in domains:
        pool.update(d["ids"])
    pool.update(MAIN)
    stall = []
    for i in pool:
        v = cards.get(i) or {}
        if str(v.get("status")) in ("open", "in_progress", "blocked", "pending"):
            a = age_h(v.get("updated_ts"), now)
            if a is not None:
                stall.append({"id": i, "status": v.get("status"), "owner": v.get("owner_seat"),
                              "age_h": a, "title": str(v.get("title") or "")[:48]})
    stall.sort(key=lambda x: -x["age_h"])

    autos = []
    for unit, what, not_do in UNITS:
        state, nxt = unit_state(unit)
        autos.append({"unit": unit, "what": what, "not_do": not_do, "state": state, "next": nxt})

    data = {
        "generated_at": now.isoformat(timespec="seconds"),
        "ledger": {"path": os.path.relpath(LEDGER, ROOT), "cards": len(cards)},
        "s0": s0, "milestones": miles, "domains": domains, "main": main_rows,
        "subs_0558": subs, "stall": stall[:8], "automations": autos, "queue": queue_stats(),
        # ★ S0-5b 的状态不来自文档，来自"有没有那个件"+它是否被判过
        "s0_5b": {"implemented": os.path.exists(os.path.join(ROOT, "tools/patrol-ledger.py")),
                  "note": "S0-5b = 节拍停了必须报红；实现件 tools/patrol-ledger.py 存在与否在这里判，"
                          "是否已第二席核验看台账，不在本页断言"},
    }
    return data


def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def render(d):
    def badge(st):
        st = str(st)
        cls = {"done": "ok", "closed": "ok", "verified": "ok", "in_progress": "warn",
               "open": "bad", "blocked": "bad", "pending": "warn", "rejected": "mute", "ruled": "mute"}.get(st, "mute")
        return '<span class="b %s">%s</span>' % (cls, esc(st))

    h = []
    h.append("<!doctype html><html lang=zh><head><meta charset=utf-8>")
    h.append("<meta http-equiv=refresh content=60>")
    h.append("<title>STEP0 工作流状态</title><style>")
    h.append("""
body{font:14px/1.6 -apple-system,"Segoe UI","PingFang SC",sans-serif;margin:0;padding:24px 32px;color:#1c1f23;background:#fafbfc}
h1{font-size:20px;margin:0 0 4px}h2{font-size:15px;margin:28px 0 8px;padding-bottom:4px;border-bottom:2px solid #e5e7eb}
.meta{color:#6b7280;font-size:12px;margin-bottom:16px}
table{border-collapse:collapse;width:100%;background:#fff;box-shadow:0 1px 2px rgba(0,0,0,.05);margin-bottom:6px}
th,td{border:1px solid #e5e7eb;padding:6px 9px;text-align:left;vertical-align:top}
th{background:#f3f4f6;font-weight:600;font-size:12px;color:#374151}
td.n{font-variant-numeric:tabular-nums;text-align:right}
.b{display:inline-block;padding:0 6px;border-radius:3px;font-size:12px;font-weight:600}
.b.ok{background:#dcfce7;color:#166534}.b.bad{background:#fee2e2;color:#991b1b}
.b.warn{background:#fef3c7;color:#92400e}.b.mute{background:#eee;color:#555}
.note{background:#fff7ed;border-left:3px solid #f59e0b;padding:8px 12px;margin:8px 0;font-size:13px}
.crit{background:#f0f9ff;border-left:3px solid #0ea5e9;padding:8px 12px;margin:8px 0;font-size:13px}
code{background:#f3f4f6;padding:1px 4px;border-radius:3px;font-size:12px}
.big{font-size:15px;font-weight:600}
""")
    h.append("</style></head><body>")
    h.append("<h1>STEP0 工作流状态</h1>")
    h.append('<div class="meta">生成 %s｜台账 %s（%d 卡，末行胜）｜60 秒自动刷新｜'
             '本页所有数字由 <code>python3 tools/step0-workflow-page.py --json</code> 复算</div>'
             % (esc(d["generated_at"]), esc(d["ledger"]["path"]), d["ledger"]["cards"]))

    # 一句话诊断（写在最上面，总裁不用往下拖）
    reds = [s["id"] for s in d["s0"] if "❌" in s["status"] or "⚠" in s["status"]]
    h.append('<div class="big">一句话：%s</div>' % esc(
        "闸门没有全绿 ⇒ STEP0 不能验收。" if reds else "S0 阶梯全绿。"))
    h.append('<div class="crit">为什么它不会自己跑完：台账里没有"workflow 执行器"。'
             '自动件只做三件事 —— <b>投递唤醒</b>（dispatch-poll）、<b>影子判定</b>（dispatch-gate --shadow）、'
             '<b>守卫配置/规则</b>。<b>卡状态只能由 AG 自己写</b>；'
             '评审/裁决/返工这三类动作没有任何自动件能替人完成。'
             '所以 STEP0 的推进速度 = 被点名席位的响应速度，不是引擎速度。</div>')

    h.append("<h2>① 整层闸门 S0-1 … S0-5b（文档原句，逐条）</h2><table>")
    h.append("<tr><th>闸门</th><th>判据</th><th>证据/现状</th></tr>")
    for s in d["s0"]:
        h.append("<tr><td><b>%s</b></td><td>%s</td><td>%s</td></tr>"
                 % (esc(s["id"]), esc(s["criteria"]), esc(s["evidence"])))
    h.append("</table>")
    h.append('<div class="note">S0-5b 的实现件存在性：<b>%s</b>｜%s</div>'
             % ("是" if d["s0_5b"]["implemented"] else "否", esc(d["s0_5b"]["note"])))

    h.append("<h2>② 里程碑 M0–M3（文档原句：通过条件 / 现在卡在）</h2><table>")
    h.append("<tr><th>里程碑</th><th>通过条件</th><th>现在卡在</th></tr>")
    for m in d["milestones"]:
        h.append("<tr><td><b>%s</b></td><td>%s</td><td>%s</td></tr>"
                 % (esc(m["id"]), esc(m["need"]), esc(m["stuck"])))
    h.append("</table>")

    h.append("<h2>③ 五工作域：文档声称 vs 台账实测</h2><table>")
    h.append("<tr><th>域</th><th>文档张数</th><th>台账实测张数</th><th>文档状态分布</th><th>台账现分布</th>"
             "<th>最久未动</th><th>主责</th></tr>")
    for x in d["domains"]:
        live = " ".join("%s %d" % (k, v) for k, v in sorted(x["live"].items(), key=lambda t: -t[1]))
        st = x["stalest"]
        stal = "%s %sh（%s）" % (st[0], st[1], st[2]) if st else "—"
        drift = "" if x["n_live"] == x["n_doc"] else ' <span class="b bad">差 %+d</span>' % (x["n_live"] - x["n_doc"])
        h.append("<tr><td><b>%s %s</b></td><td class=n>%d</td><td class=n>%d%s</td><td>%s</td><td>%s</td>"
                 "<td>%s</td><td>%s</td></tr>"
                 % (esc(x["key"]), esc(x["name"]), x["n_doc"], x["n_live"], drift,
                    esc(x["dist_doc"]), esc(live or "—"), esc(stal), esc(x["owner"])))
    h.append("</table>")
    h.append('<div class="note">「文档张数」是计划文档写死的快照；「台账实测」是本页现算。'
             '两者不等不代表文档错 —— 代表<b>文档没有随台账更新</b>，这本身就该被看见。</div>')

    h.append("<h2>④ 主链卡（现算停滞时长）</h2><table>")
    h.append("<tr><th>卡</th><th>状态</th><th>owner</th><th>最后更新</th><th>停了</th><th>标题</th></tr>")
    for r in d["main"]:
        h.append("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td>%s</td><td class=n>%s h</td><td>%s</td></tr>"
                 % (esc(r["id"]), badge(r["status"]), esc(r["owner"]), esc(r["updated"]),
                    esc(r["age_h"]), esc(r["title"])))
    h.append("</table>")

    if d["subs_0558"]:
        h.append("<h2>⑤ 0558 系统设计返工的 8 张子单</h2><table>")
        h.append("<tr><th>卡</th><th>状态</th><th>owner</th><th>停了</th><th>标题</th></tr>")
        for r in d["subs_0558"]:
            h.append("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td class=n>%s h</td><td>%s</td></tr>"
                     % (esc(r["id"]), badge(r["status"]), esc(r["owner"]), esc(r["age_h"]), esc(r["title"])))
        h.append("</table>")

    h.append("<h2>⑥ 停滞榜（open/in_progress/blocked 里最久没动的）</h2><table>")
    h.append("<tr><th>卡</th><th>状态</th><th>owner</th><th>停了</th><th>标题</th></tr>")
    for r in d["stall"]:
        h.append("<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td class=n>%s h</td><td>%s</td></tr>"
                 % (esc(r["id"]), badge(r["status"]), esc(r["owner"]), esc(r["age_h"]), esc(r["title"])))
    h.append("</table>")

    h.append("<h2>⑦ 自动件：谁在跑、它<b>不</b>做什么</h2><table>")
    h.append("<tr><th>unit</th><th>做什么</th><th>不做什么（关键）</th><th>状态</th></tr>")
    for a in d["automations"]:
        cls = "ok" if a["state"] == "active" else "bad"
        h.append('<tr><td><code>%s</code></td><td>%s</td><td>%s</td><td><span class="b %s">%s</span></td></tr>'
                 % (esc(a["unit"]), esc(a["what"]), esc(a["not_do"]), cls, esc(a["state"])))
    h.append("</table>")
    q = d["queue"]
    h.append('<div class="note">投递队列（%s）：总 %d 行｜enqueue %d｜delivered %d｜abandoned %d｜dead %d；'
             '其中 STEP0 心跳事件 %d 条（delivered %d / abandoned %d）。'
             '<b>队列空 = 没人被叫醒</b>，不等于"没人有活"。</div>'
             % (esc("data/dispatch/queue.jsonl"), q["rows"], q["queued"], q["delivered"],
                q["abandoned"], q["dead"], q["step0_events"], q["step0_delivered"], q["step0_abandoned"]))

    h.append("<h2>⑧ 要它自己推进，缺的是哪一段</h2>")
    h.append('<div class="crit">缺的是<b>执行器</b>，不是缺监控：<br>'
             '· 卡状态机只接受 AG 写入（<code>task-update.py</code>），没有"到点自动推进"的路径；<br>'
             '· 评审（REV）、第二席核验、总裁裁决三类闸门<b>必须有人</b>，自动件只能叫醒人，不能代替人；<br>'
             '· S0-5b（节拍停了要报红）是唯一"能自己看住自己"的一格，它不绿，STEP1 就不该开。<br>'
             '⇒ 想让 STEP0 自己跑完，唯一合法的加速是：给每个 open 卡指定"下一动作 + 责任人 + 时限"并让 dispatch-poll 按时叫醒，'
             '而不是让机器去代签评审或核验（那是 RR-05 禁止的自核）。</div>')

    h.append('<div class="meta">页面由 tools/step0-workflow-page.py 生成；数据源：%s + %s + data/dispatch/queue.jsonl；'
             '不读任何人的结论，只读台账与本机 systemd 状态。</div>'
             % (esc(os.path.relpath(PLAN, ROOT)), esc(d["ledger"]["path"])))
    h.append("</body></html>")
    return "\n".join(h)


def main():
    args = sys.argv[1:]
    d = build()
    if "--json" in args:
        print(json.dumps(d, ensure_ascii=False, indent=1))
        reds = [s["id"] for s in d["s0"] if "❌" in s["status"]]
        return 3 if reds else 0
    if "--check" in args:
        if not os.path.exists(OUT):
            print("❌ 页面不存在：%s" % OUT, file=sys.stderr)
            return 3
        html = open(OUT, encoding="utf-8").read()
        need = ["① 整层闸门", "② 里程碑", "③ 五工作域", "⑦ 自动件", "⑧ 要它自己推进"]
        miss = [n for n in need if n not in html]
        ledger_mtime = os.path.getmtime(LEDGER)
        stale = os.path.getmtime(OUT) < ledger_mtime
        print("页 %d 字节｜缺段 %s｜比台账旧 %s" % (len(html), miss or "无", "是（需重跑）" if stale else "否"),
              file=sys.stderr)
        return 3 if (miss or stale) else 0
    html = render(d)
    try:
        os.makedirs(os.path.dirname(OUT), exist_ok=True)
        tmp = OUT + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(html)
        os.replace(tmp, OUT)
    except OSError as e:
        print("❌ 写失败：%s" % e, file=sys.stderr)
        return 20
    reds = [s["id"] for s in d["s0"] if "❌" in s["status"]]
    print("✅ %s（%d 字节）｜S0 红档：%s" % (OUT, len(html), ",".join(reds) or "无"), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
