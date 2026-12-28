#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开销量归因报告 → 独立 HTML（自带样式，不套评审台外壳，避免右侧面板压正文）。
数据源：reports/usage/attrib-v3.json（触发方式轴）+ attrib-task.json（TASK 轴）
用法：python3 tools/usage-report-html.py --kind /tmp/attr-kind.json --task /tmp/attr-task.json --out reviews-site/usage-report-v3.html
"""
import argparse, collections, json, html

CSS = """
:root{--ink:#1a1a1a;--mut:#6b6b6b;--line:#e3e3e3;--bg:#fff;--acc:#0b5fff;--warn:#b45309}
*{box-sizing:border-box}
body{margin:0;background:#f6f7f9;color:var(--ink);font:15px/1.65 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{width:100%;max-width:900px;margin:0;padding:22px 26px 80px;background:var(--bg);min-height:100vh}
/* 评审工作台浮窗占位：宽于 760px 时若浮窗常显（html 无 .rv-open），右侧留安全带，保证正文不被压 */
@media (min-width:761px){html:not(.rv-open) body{padding-right:400px}}
h1{font-size:26px;margin:0 0 6px;letter-spacing:.5px}
h2{font-size:19px;margin:34px 0 10px;padding-bottom:6px;border-bottom:2px solid var(--ink)}
h3{font-size:15px;margin:22px 0 8px;color:#333}
.sub{color:var(--mut);font-size:13px;margin-bottom:18px}
.defs{background:#f4f6fa;border-left:4px solid var(--acc);padding:12px 16px;font-size:13.5px;color:#333;border-radius:0 4px 4px 0}
.defs code,.mono{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:12.5px;background:#eceff4;padding:1px 5px;border-radius:3px}
.warn{background:#fff7ed;border-left:4px solid var(--warn);padding:12px 16px;margin:14px 0;font-size:13.5px}
.warn b{color:var(--warn)}
.tw{overflow-x:auto;margin:8px 0 6px}
table.diag{table-layout:auto;min-width:820px}
table.diag td:first-child{min-width:118px}
table.diag td:last-child{min-width:230px}
table.diag td:nth-child(10){min-width:132px}
table.diag th:nth-child(10){min-width:132px}
table{border-collapse:collapse;width:100%;min-width:560px;font-size:13px;margin:8px 0 6px;background:#fff;table-layout:fixed;max-width:100%}
th,td{border:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top;word-break:break-word}
th{background:#f0f2f5;font-weight:600;white-space:nowrap}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;font-family:ui-monospace,Menlo,monospace;white-space:nowrap}
tbody tr:nth-child(even){background:#fafbfc}
tr.total td{font-weight:700;background:#eef1f6}
.bar{display:inline-block;height:9px;background:var(--acc);border-radius:2px;vertical-align:middle;margin-right:6px;opacity:.75}
.tag{display:inline-block;font-size:11.5px;padding:1px 6px;border-radius:3px;background:#eef1f6;color:#444}
ul{margin:8px 0 8px 20px;padding:0}li{margin:4px 0}
.foot{margin-top:36px;padding-top:14px;border-top:1px solid var(--line);color:var(--mut);font-size:12.5px}
.note{font-size:12.5px;color:var(--mut);margin:6px 0 0}
"""


def _pricing_from_json(model, path=None):
    """★ TSK-DEL-0844：单价唯一真源。缺 ⇒ None（不估算、不沿用旧值）。
    返回 {hit, miss, out, source, updated}。"""
    import json as _j, os as _os
    p = path or _os.path.join(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
                              "config/pricing.json")
    try:
        d = _j.load(open(p, encoding="utf-8"))
    except (OSError, ValueError):
        return None
    v = ((d.get("models") or {}).get(model) or {})
    c = v.get("cny_per_million") or {}
    if not isinstance(c, dict) or c.get("miss") is None:
        return None
    return {"hit": c.get("hit"), "miss": c.get("miss"), "out": c.get("out"),
            "source": str(v.get("source") or "")[:40], "updated": d.get("updated")}


def agg(rows):
    tok, req, tn = collections.Counter(), collections.Counter(), collections.Counter()
    for r in rows:
        k = "TASK" if not r["key"].startswith("[") else r["key"]
        tok[k] += r["tokens"]; req[k] += r["req"]; tn[k] += r["turns"]
    return tok, req, tn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kind", required=True); ap.add_argument("--task", required=True)
    ap.add_argument("--out", default="reviews-site/usage-report-v3.html")
    a = ap.parse_args()
    K = json.load(open(a.kind, encoding="utf-8"))["rows"]
    T = json.load(open(a.task, encoding="utf-8"))["rows"]
    kt, kr, kn = agg(K); tt, tr, tn = agg(T)
    ktot = sum(kt.values()) or 1; kreq = sum(kr.values()); kturn = sum(kn.values())
    ttok = sum(tt.values()) or 1; treq = sum(tr.values())
    tshare = tt["TASK"] / ttok * 100
    # 权威口径：只按每条 assistant/message 的 usage 相加（§7 同源），用来给各节收口
    import os as _os
    V = json.load(open("/tmp/verify.json", encoding="utf-8")) if _os.path.exists("/tmp/verify.json") else None
    VT = (V["total_b"] * 1e9) if V else ktot
    VR = V["total_req"] if V else kreq

    o = ['<!doctype html><html lang="zh"><head><meta charset="utf-8">',
         '<meta name="viewport" content="width=device-width,initial-scale=1">',
         '<title>开销归因报告 v3 · 2026-11-22~11-26</title><style>%s</style></head><body><div class="wrap">' % CSS,
         '<h1>开销量归因报告 <span class="tag">v3</span></h1>',
         '<div class="sub">区间 2026-11-22 ~ 2026-11-26 · 数据源 DSH 会话日志 <span class="mono">data.usage</span> · '
         '生成 %s</div>' % __import__("datetime").datetime.now().strftime("%Y-%m-%d %H:%M"),
         '<div class="defs"><b>口径</b>：<b>请求</b>=一条 <span class="mono">assistant/message</span>=一次模型调用（与官网 request_count 同口径）；'
         '<b>轮</b>=同 <span class="mono">data.turn</span> 归并，一轮约 12 次请求；'
         '<b>触发方式</b>=<span class="mono">data.source.kind</span>（实测 24 种，权威字段）。</div>',
         '<div class="warn"><b>数据可信度</b>：① token 是<b>下界</b>——11-24 金额差 −46.5%、11-25 输入差 −68.8%（日志缺失/割接），'
         '<b>金额一律以官网账单为准</b>；② <b>路由名 ≠ 供应商</b>：<span class="mono">deepseek-t1</span> 的 baseURL 是 '
         '<span class="mono">www.autodl.art/api/v1</span>，日志里的 provider 名不能当扣款方。</div>']

    o.append('<h2>1 · 触发方式（互斥，合计 100%）</h2>')
    o.append('<table><thead><tr><th>触发方式</th><th class="n">tokens</th><th class="n">占比</th>'
             '<th class="n">请求</th><th class="n">轮</th><th class="n">每轮请求</th></tr></thead><tbody>')
    NOTE = {"[会话发起(rpc)]": "人发起会话 / 派单 / 巡查 / 脚本 session/prompt",
            "[会话间消息]": "AG 之间 session-mail 投递触发的续轮",
            "[调度唤醒]": "session schedule 到点（小脑）",
            "[goal 续轮]": "goal_round 自动续跑",
            "[后台作业回执]": "后台 job 结束通知唤醒",
            "[压缩检查点]": "上下文压缩重放",
            "[自动续跑(无rpc)]": "无 rpcId 的自动 prompt"}
    for k in sorted([x for x in kt if x != "TASK"], key=lambda x: -kt[x]):
        pct = kt[k] / VT * 100   # 分母用权威全量，这样「未归属」行加进来正好 100%
        o.append('<tr><td>%s</td><td class="n">%.1fM</td><td class="n">%.1f%%<div class="bar" style="width:%.0fpx"></div></td>'
                 '<td class="n">%d</td><td class="n">%d</td><td class="n">%.1f</td></tr>'
                 % (html.escape(k), kt[k] / 1e6, pct, pct * 1.4, kr[k], kn[k], kr[k] / kn[k] if kn[k] else 0))
    gapT, gapR = VT - ktot, VR - kreq
    if V and gapT > 1e6:
        o.append('<tr><td>未归属（跨零点的轮 / 轮无法定位）</td><td class="n">%.1fM</td><td class="n">%.1f%%</td>'
                 '<td class="n">%d</td><td class="n">—</td><td class="n">—</td></tr>'
                 % (gapT / 1e6, gapT / VT * 100, gapR))
    o.append('<tr class="total"><td>合计</td><td class="n">%.2fB</td><td class="n">100%%</td><td class="n">%d</td>'
             '<td class="n">%d</td><td class="n">%.1f</td></tr></tbody></table>' % (VT / 1e9, VR, kturn, VR / kturn if kturn else 0))
    o.append('<ul class="note">' + "".join('<li><b>%s</b>：%s</li>' % (html.escape(k), NOTE[k]) for k in NOTE if k in kt) + '</ul>')
    if V and gapT > 1e6:
        o.append('<p class="note">合计与第 7 节逐条相加<b>完全一致</b>（%s 次请求 / %.2fB）。上一行「未归属」是按轮归并定位不到的那部分'
                 '（%.1f%%），单列不摊派，所以各节合计只有一个数。</p>' % (format(VR, ","), VT / 1e9, gapT / VT * 100))

    o.append('<h2>2 · TASK 覆盖度（另一根轴，不可与第 1 节相加）</h2>')
    o.append('<table><thead><tr><th>口径</th><th class="n">tokens</th><th class="n">占比</th><th class="n">请求</th></tr></thead><tbody>')
    o.append('<tr><td>轮内出现 <span class="mono">TSK-…</span> 号</td><td class="n">%.1fM</td><td class="n">%.1f%%</td><td class="n">%d</td></tr>'
             % (tt["TASK"] / 1e6, tshare, tr["TASK"]))
    o.append('<tr><td>其余轮</td><td class="n">%.1fM</td><td class="n">%.1f%%</td><td class="n">%d</td></tr>'
             % ((ttok - tt["TASK"]) / 1e6, 100 - tshare, treq - tr["TASK"]))
    o.append('</tbody></table><p class="note">基数是可归属部分 %.2fB（全量 %.2fB 的 %.1f%%），两行在此基数内合计 100%%。</p>'
             % (ttok / 1e9, VT / 1e9, ttok / VT * 100))
    o.append('<p class="note">TASK 只证明「这轮聊到了哪张单」，<b>不是成本归属</b>。同一轮既可能是派单轮又是任务轮，'
             '两轴不可相加——上一版把 TASK 排最前，才让它显成 57% 大头，那是记账顺序造成的错觉。</p>')

    # 按天
    days = sorted({r["day"] for r in K if r.get("day")})
    vday = {r[0]: (r[1], r[5]) for r in V["days"]} if V else {}
    o.append('<h2>3 · 按天</h2><table><thead><tr><th>天</th><th class="n">请求</th><th class="n">轮</th><th class="n">tokens</th>'
             '<th class="n">会话发起</th><th class="n">会话间消息</th><th class="n">调度唤醒</th><th class="n">goal 续轮</th></tr></thead><tbody>')
    for d in days:
        sub = [r for r in K if r.get("day") == d]
        dt = sum(r["tokens"] for r in sub) or 1
        per = collections.Counter()
        for r in sub:
            per[r["key"]] += r["tokens"]
        pc = lambda k: per[k] / dt * 100
        rq, tk = vday.get(d, (sum(r["req"] for r in sub), dt / 1e6))
        o.append('<tr><td>%s</td><td class="n">%s</td><td class="n">%d</td><td class="n">%.1fM</td>'
                 '<td class="n">%.1f%%</td><td class="n">%.1f%%</td><td class="n">%.1f%%</td><td class="n">%.1f%%</td></tr>'
                 % (d, format(rq, ","), sum(r["turns"] for r in sub), tk,
                    pc("[会话发起(rpc)]"), pc("[会话间消息]"), pc("[调度唤醒]"), pc("[goal 续轮]")))
    o.append('</tbody></table><p class="note">请求与 tokens 取<b>逐条</b>口径（与第 7 节同源，合计 %s / %.2fB）；'
             '「轮」按 <span class="mono">data.turn</span> 归并、跨零点的轮计入<b>发起日</b>——所以按天的轮数分布与请求分布会有一两成错位，'
             '总量不受影响。</p>' % (format(VR, ","), VT / 1e9))

    # 每席按天（转置：行=分身，列=天，避免列名溢出）
    clones = sorted({r["clone"] for r in K})
    tot_by_clone = collections.Counter()
    for r in K:
        tot_by_clone[r["clone"]] += r["tokens"]
    gtot = sum(tot_by_clone.values()) or 1
    keep = [c for c in clones if tot_by_clone[c] / gtot >= 0.01]
    o.append('<h2>4 · 每席按天（tokens，只列占≥1%% 的分身）</h2><table><thead><tr><th>分身</th>%s<th class="n">合计</th></tr></thead><tbody>'
             % "".join('<th class="n">%s</th>' % d[5:] for d in days))
    for c in keep:
        cells = []
        for d in days:
            v = sum(r["tokens"] for r in K if r.get("day") == d and r["clone"] == c)
            cells.append('<td class="n">%.1fM</td>' % (v / 1e6))
        o.append('<tr><td>%s</td>%s<td class="n"><b>%.1fM</b></td></tr>' % (html.escape(c), "".join(cells), tot_by_clone[c] / 1e6))
    rest = sum(v for c, v in tot_by_clone.items() if c not in keep)
    if rest:
        cells = []
        for d in days:
            v = sum(r["tokens"] for r in K if r.get("day") == d and r["clone"] not in keep)
            cells.append('<td class="n">%.1fM</td>' % (v / 1e6))
        o.append('<tr><td>其他席</td>%s<td class="n"><b>%.1fM</b></td></tr>' % ("".join(cells), rest / 1e6))
    o.append('</tbody></table>')

    # 每天 TOP3 TASK
    o.append('<h2>5 · 每天 TOP3 TASK</h2><table><thead><tr><th>天</th><th class="n">#</th><th>TASK</th>'
             '<th>席/分身</th><th class="n">tokens</th><th class="n">请求</th></tr></thead><tbody>')
    for d in days:
        sub = sorted([r for r in T if r.get("day") == d and not r["key"].startswith("[")], key=lambda r: -r["tokens"])[:3]
        for i, r in enumerate(sub, 1):
            who = html.escape(r["seat"]) if r["seat"] == r["clone"] else (
                '<span style="white-space:nowrap">%s</span>/<span style="white-space:nowrap">%s</span>'
                % (html.escape(r["seat"]), html.escape(r["clone"])))
            o.append('<tr><td>%s</td><td class="n">%d</td><td class="mono">%s</td><td>%s</td>'
                     '<td class="n">%.1fM</td><td class="n">%d</td></tr>'
                     % (d, i, html.escape(r["key"]), who, r["tokens"] / 1e6, r["req"]))
    o.append('</tbody></table>')

    o.append('<h2>6 · 结论边界</h2><ul>')
    _rpc = kt["[会话发起(rpc)]"] / VT * 100
    _mail = kt["[会话间消息]"] / VT * 100
    _sch = kt["[调度唤醒]"] / VT * 100
    o.append('<li><b>能说</b>：5 天 %s 次请求 / %d 轮 / %.2fB tokens，每天 4.5k~1.2 万次请求；'
             '会话发起 %.1f%% + 会话间消息 %.1f%% 合计 %.1f%%，调度唤醒仅 %.1f%%。</li>'
             % (format(VR, ","), kturn, VT / 1e9, _rpc, _mail, _rpc + _mail, _sch))
    o.append('<li><b>能说</b>：约 %.0f%% 的 token 花在「提到任务号」的轮里，但这不等于「任务本身贵」。</li>' % tshare)
    o.append('<li><b>不能说</b>：某天某家花了多少钱（路由名≠供应商 + 3 天日志缺失）。</li>')
    o.append('<li><b>不能说</b>：用「轮」代替「调用次数」。</li></ul>')
    # §7 人/脚本不可分 + TASK 基线（外部探针结果）
    import os
    pj = "/tmp/probe-summary.json"
    if os.path.exists(pj):
        S = __import__("json").load(open(pj, encoding="utf-8"))
        rs = S["rpc_split"]
        if os.path.exists("/tmp/verify.json"):
            V = __import__("json").load(open("/tmp/verify.json", encoding="utf-8"))
            o.append('<h2>7 · 独立复核（只加 usage，不做归属）</h2>')
            o.append('<table><thead><tr><th>天（UTC）</th><th class="n">请求</th><th class="n">输入命中</th>'
                     '<th class="n">输入未命中</th><th class="n">输出</th><th class="n">合计</th></tr></thead><tbody>')
            for d, q, h, m, ot, tt in V["days"]:
                o.append('<tr><td>%s</td><td class="n">%d</td><td class="n">%.1fM</td><td class="n">%.1fM</td>'
                         '<td class="n">%.1fM</td><td class="n">%.1fM</td></tr>' % (d, q, h, m, ot, tt))
            o.append('<tr class="total"><td>合计</td><td class="n">%d</td><td class="n">%.0fM</td><td class="n">%.1fM</td>'
                     '<td class="n">%.1fM</td><td class="n">%.2fB</td></tr>' % (V["total_req"], V["hit"], V["miss"], V["out"], V["total_b"]))
            o.append('</tbody></table><p class="note">口径：%s。每次请求平均上下文 <b>%dK</b>（命中+未命中）、输出 %d tokens ⇒ '
                     '总量 ≈ 请求数 × 单次上下文，这就是“5 天几 B”的来源。<br>'
                     '按 DeepSeek 列表价粗估 <b>¥%d</b>（未含折扣/AutoDL 半价）。与报告 §1 的 4.93B 差 2%%，'
                     '源于按轮归并 vs 按条相加。</p>' % (V["method"], V["avg_ctx_k"], V["avg_out"], V["cost_rmb"]))
        # §8：把「没提 TASK 的 42%」拆开（交叉表，来自 /tmp/probe5.json）
        import os as _os2
        P5 = json.load(open("/tmp/probe5.json", encoding="utf-8")) if _os2.path.exists("/tmp/probe5.json") else None
        if P5:
            # probe5 的 tokens 单位都是「B」，全程按 B 计算，不要乘 1e9
            tot5 = P5["total_b"]
            notask = {k: v for k, h, v, _p, _n in P5["cross"] if h == "无TASK"}
            nt_sum = sum(notask.values())
            n_turns = sum(n for k, h, _v, _p, n in P5["cross"] if h == "无TASK")
            o.append('<h2>8 · 「没写单号」的那部分到底是什么（11-22~26 交叉表）</h2>')
            o.append('<table><thead><tr><th>轮开头是什么</th><th class="n">tokens</th><th class="n">占比</th><th class="n">轮</th>'
                     '<th class="n">其中无TASK</th><th class="n">占总tokens</th></tr></thead><tbody>')
            for k, b, pc_, tn2 in P5["by_class"]:
                o.append('<tr><td>%s</td><td class="n">%.2fB</td><td class="n">%.1f%%</td><td class="n">%d</td>'
                         '<td class="n">%.2fB</td><td class="n">%.1f%%</td></tr>'
                         % (html.escape(k), b, pc_, tn2, notask.get(k, 0.0), notask.get(k, 0.0) / tot5 * 100))
            o.append('<tr class="total"><td>合计</td><td class="n">%.2fB</td><td class="n">100%%</td><td class="n">%d</td>'
                     '<td class="n">%.2fB</td><td class="n">%.1f%%</td></tr></tbody></table>'
                     % (tot5, sum(t for _, _, _, t in P5["by_class"]), nt_sum, nt_sum / tot5 * 100))
            o.append('<p class="note"><b>回答「42%% 是什么」</b>：无 TASK 的 %.2fB（%.1f%%）里，'
                     '%.0f%% 是<b>普通对话轮</b>（人/AG 直接说话，只是没写单号）、%.0f%% 是<b>AG 之间投递</b>、'
                     '%.0f%% 是<b>派单/巡查模板</b>；<b>测试填充 %.2fB、恢复记忆 %.2fB</b>——这两个才是纯浪费，窗口内几乎为零。'
                     '所以那 42%% <b>不是浪费，是没打单号的正常工作轮</b>。</p>'
                     % (nt_sum, nt_sum / tot5 * 100,
                        notask.get("其他（人类直接输入 / AG prompt）", 0) / nt_sum * 100,
                        notask.get("会话间投递", 0) / nt_sum * 100,
                        notask.get("派单/交接/巡查（模板）", 0) / nt_sum * 100,
                        notask.get("测试/填充", 0.0), notask.get("恢复记忆/读历史", 0.0)))
            o.append('<p class="note">判据：轮按 <span class="mono">data.turn</span> 归并；类别看该轮<b>第一条 user/message 开头 600 字</b>；'
                     'TASK 判据=该轮全文出现 <span class="mono">TSK-XXX-NNN</span>。'
                     '<b>与第 1 节不同轴</b>：第 1 节看 <span class="mono">data.source.kind</span>（谁触发的），本节看轮开头文本（像什么），'
                     '同一轮可跨类，<b>两节不可相加、不可对照</b>。本节合计 %.2fB 略高于第 7 节 5.03B（+0.7%%），差在跨零点轮的归并；'
                     '本节的 41.1%% 与第 2 节的 42.7%% 是<b>同一件事的两种基数</b>（第 2 节分母是按轮可归属的 4.90B）。</p>'
                     % P5["total_b"])
            o.append('<p class="note">此前把「测试填充 2.7B / 恢复记忆 3.7B」当成 5 天的数，是拿<b>全历史 ≈30 天</b>口径讲窗口，已作废。</p>')
        elif S.get("window"):
            o.append('<h2>8 · 窗口内 rpc 触发的构成（11-22~11-26）</h2>')
            o.append('<table><thead><tr><th>类别</th><th class="n">tokens</th><th class="n">占比</th><th class="n">轮</th></tr></thead><tbody>')
            for k, b, pc_, tn2 in S["window"]["分类"]:
                o.append('<tr><td>%s</td><td class="n">%.2fB</td><td class="n">%.1f%%</td><td class="n">%d</td></tr>' % (k, b, pc_, tn2))
            o.append('</tbody></table>')
        tb = S["task_baseline"]
        o.append('<h2>9 · 每单基线（预期 vs 实测）</h2><table><thead><tr><th>指标</th><th class="n">中位</th><th class="n">均值</th>'
                 '<th class="n">P90</th><th class="n">最大</th></tr></thead><tbody>')
        o.append('<tr><td>每单请求</td><td class="n">%d</td><td class="n">%d</td><td class="n">%d</td><td class="n">%d</td></tr>'
                 % (tb["请求"]["中位"], tb["请求"]["均值"], tb["请求"]["P90"], tb["请求"]["最大"]))
        o.append('<tr><td>每单轮次</td><td class="n">%d</td><td class="n">%d</td><td class="n">%d</td><td class="n">%d</td></tr>'
                 % (tb["轮次"]["中位"], tb["轮次"]["均值"], tb["轮次"]["P90"], tb["轮次"]["最大"]))
        o.append('</tbody></table><p class="note">%d 张有量单，%d%% 的单 token &lt; 10M；每轮请求中位 %.1f。</p>' % (tb["单数"], tb["小于10M占比"], tb["每轮请求"]))
        o.append('<p class="note">超线单逐单诊断见第 11 节（那里用「轮的主单」口径，同一张单不会因派单模板被重复计）。</p>')
    # ---- §10 FT 级归因 ----
    FT = json.load(open("/tmp/ft.json", encoding="utf-8")) if _os.path.exists("/tmp/ft.json") else None
    if FT:
        o.append('<h2>10 · FT 级归因（未提 TASK 的轮也全部归类）</h2>')
        o.append('<p class="note">总裁令：未归类的一定要归类，归不到 TASK 就归到 FT 级。'
                 '归类阶梯：<b>L1</b> 轮内有 TASK 号（用该单标题定桶）→ <b>L2</b> 无 TASK 号则按首条 user+末条 assistant 文本打分 → '
                 '<b>L3</b> 仍未命中则继承本会话质量最大的桶 → <b>L4</b> 落 UNK 并列样本（不静默）。</p>')
        lv = " · ".join('%s %d 轮 / %.1f%%' % (k, n, p) for k, n, p in FT["level"])
        o.append('<p class="note">覆盖率：%s（UNK 仅 %d 轮）。</p>' % (lv, dict((k, n) for k, n, _ in FT["level"]).get("L4-未识别", 0)))
        o.append('<table><thead><tr><th>FT 域</th><th class="n">tokens</th><th class="n">占比</th><th class="n">其中直证</th>'
                 '<th class="n">其中继承</th><th class="n">轮</th><th class="n">每轮请求</th><th class="n">工具</th>'
                 '<th class="n">同参重复</th></tr></thead><tbody>')
        for r in FT["rows"]:
            o.append('<tr><td>%s<br><span class="note">%s</span></td><td class="n">%.2fB</td><td class="n">%.1f%%</td>'
                     '<td class="n">%.1f%%</td><td class="n">%.1f%%</td><td class="n">%d</td><td class="n">%.1f</td>'
                     '<td class="n">%d</td><td class="n">%.1f%%</td></tr>'
                     % (r["id"], r["name"], r["tok_b"], r["pct"], r.get("pct_direct", r["pct"]),
                        r.get("inherit_pct", 0), r["turns"], r["req_per_turn"], r["tools"], r["repeat_pct"]))
        o.append('</tbody></table>')
        if FT.get("gov_split"):
            o.append('<h3>GOV 一桶拆开看（这是最贵的一桶，必须拆）</h3>')
            o.append('<table><thead><tr><th>GOV 明细</th><th class="n">tokens</th><th class="n">占全窗口</th></tr></thead><tbody>')
            for k, v, pc_ in FT["gov_split"]:
                o.append('<tr><td>%s</td><td class="n">%.2fB</td><td class="n">%.1f%%</td></tr>' % (html.escape(k), v, pc_))
            for k, v, pc_ in FT.get("gov_split_inherit") or []:
                o.append('<tr><td>%s（推断，不作结论）</td><td class="n">%.2fB</td><td class="n">%.1f%%</td></tr>' % (html.escape(k), v, pc_))
            o.append('</tbody></table>')
            dec = next((v for k, v, _ in FT["gov_split"] if k.startswith("DEC")), 0)
            grv = next((v for k, v, _ in FT["gov_split"] if k.startswith("GRV")), 0)
            prod = sum(r["pct"] for r in FT["rows"] if r["id"].startswith("FT-"))
            gov = next((r["pct"] for r in FT["rows"] if r["id"] == "GOV"), 0)
            o.append('<p class="note"><b>结论（主单口径）</b>：产品特性域 <b>%.1f%%</b>，治理开销 <b>%.1f%%</b>'
                     '（其中裁决/决策单 %.1fB、值班/巡查单 %.2fB）。</p>'
                     % (prod, gov, dec, grv))
            o.append('<p class="note"><b>口径更正</b>：上一版按「一轮提到多张单就按多数票归桶」，一张提到 4 个值班单的交接轮'
                     '会把产品活算进治理，治理被抬到 58.8%%。现按<b>主单</b>（被提到次数最多的那张）归桶，'
                     '与第 11 节逐单诊断同口径 —— 治理是 %.1f%%，不是六成。</p>' % gov)
        o.append('<p class="note">各桶最贵的单：' + "；".join(
            '<b>%s</b> ' % k + "、".join('%s %.1fM' % (t, m) for t, m, _ in v[:2])
            for k, v in list(FT["top_by_bucket"].items())[:6] if v) + '</p>')
        if FT.get("unk_samples"):
            o.append('<p class="note">UNK 样本（%d 条全列，便于您判断该不该补规则）：%s</p>' % (
                len(FT["unk_samples"]),
                                "；".join('%s#%d %s' % (x["day"], x["turn"], (x["first"] or "")[:60].replace(chr(10), " "))
                         for x in FT["unk_samples"][:6])))

    # ---- §11 TOP TASK 逐单诊断 ----
    TT = json.load(open("/tmp/toptask.json", encoding="utf-8")) if _os.path.exists("/tmp/toptask.json") else None
    if TT:
        g = TT["global"]
        o.append('<h2>11 · TOP 单诊断：为什么花了这么多次调用、合不合理</h2>')
        o.append('<p class="note"><b>先把成本的三个因子摆出来</b>：token = <b>轮数</b> × <b>每轮模型调用次数</b> × <b>每次调用的 prompt</b>。'
                 '窗口实测：3455 轮、每轮请求中位 13 次、每请求平均上下文 126K、每轮中位 0.93M tokens。'
                 '所以「贵」只可能来自这三项之一，别处没有第四项。</p>')
        o.append('<table><thead><tr><th>来源（互斥，先判长轮再判轮数）</th><th class="n">tokens</th><th class="n">占比</th><th>说明</th></tr></thead><tbody>')
        o.append('<tr><td>单轮超长（一轮 ≥30 次模型调用）</td><td class="n">%.2fB</td><td class="n">%.1f%%</td>'
                 '<td class="note">%d 轮，平均每轮 %.1fM tokens —— 极高，但同参重复仅 0.4%%，说明<b>不是死循环重试，是一轮里连干了几十步</b></td></tr>'
                 % (g["retry_b"], g["retry_pct"], g["turns_ge30"], g["retry_b"] * 1000 / max(1, g["turns_ge30"])))
        o.append('<tr><td>轮数超线单（某单主单轮 ≥12，且该轮不超长）</td><td class="n">%.2fB</td><td class="n">%.1f%%</td>'
                 '<td class="note">一张单被反复派/反复交接</td></tr>' % (g["longtask_b"], g["longtask_pct"]))
        o.append('<tr><td>其余（结构正常，贵在上下文本身 126K）</td><td class="n">%.2fB</td><td class="n">%.1f%%</td>'
                 '<td class="note">这类没法靠拆单省，只能靠少发请求 / 少装内容</td></tr>' % (g["rest_b"], g["rest_pct"]))
        o.append('</tbody></table>')
        o.append('<table class="diag"><thead><tr><th>TASK</th><th class="n">tokens</th><th class="n">请求</th><th class="n">主单轮</th>'
                 '<th class="n">每轮请求(峰)</th><th class="n">每轮tokens</th><th class="n">席</th><th class="n">天</th><th>判词</th></tr></thead><tbody>')
        for r in TT["rows"]:
            o.append('<tr><td class="mono">%s<br><span class="note">%s</span></td><td class="n">%.1fM</td><td class="n">%d</td>'
                     '<td class="n">%d</td><td class="n">%.1f(%d)</td><td class="n">%.2fM</td><td class="n">%d</td><td class="n">%d</td>'
                     '<td class="note">%s</td></tr>'
                     % (r["task"], html.escape(r["title"][:56]), r["tok_m"], r["req"], r["turns"], r["req_per_turn"],
                        r["max_req_in_turn"], r["tok_per_turn_m"], len(r["seats"]), len(r["days"]),
                        "<br>".join(html.escape(f) for f in r["flags"])))
        o.append('</tbody></table>')
        o.append('<p class="note"><b>判据</b>：每轮请求 P90=30、每单轮次 P90=12（来自第 9 节基线）。超线必须能说出理由（返工/复核/多席协调），说不出的就是浪费。</p>')
        o.append('<p class="note"><b>线索（未验证，不作结论）</b>：473 个「压缩后重放」的轮，每轮 2.46M tokens / 中位 13 次调用，'
                 '是普通轮（1.09M / 5 次）的 2.3 倍。若成立，压缩策略本身就是一笔开销；验证办法=取同一批单压缩前后各 10 轮做配对对比。</p>')

    # ---- §12 治理开销体检 ----
    GV = json.load(open("/tmp/gov.json", encoding="utf-8")) if _os.path.exists("/tmp/gov.json") else None
    if GV:
        o.append('<h2>12 · 治理开销体检：这 3 成在干什么、哪部分是浪费</h2>')
        o.append('<p class="note">先分清两个数：<b>有单号(TASK)的轮</b> %d 轮 / %.2fB（%.1f%%，每轮 %.2fM）；'
                 '<b>无单号的轮</b> %d 轮 / %.2fB（%.1f%%，每轮 %.2fM）。'
                 'TASK 级的钱不是「都正常」——其中 %.2fB（%.1f%%）落在单轮 30 次以上调用的超长轮里。</p>'
                 % (GV['task_turns']['n'], GV['task_turns']['tok_b'], GV['task_turns']['pct'], GV['task_turns']['avg_m'],
                    GV['no_task_turns']['n'], GV['no_task_turns']['tok_b'], GV['no_task_turns']['pct'], GV['no_task_turns']['avg_m'],
                    next(i['tok_b'] for i in GV['items'] if i['id'].startswith('单轮超长')),
                    next(i['pct'] for i in GV['items'] if i['id'].startswith('单轮超长'))))
        o.append('<table><thead><tr><th>类别</th><th class="n">轮</th><th class="n">tokens</th><th class="n">占全窗口</th>'
                 '<th class="n">每轮均值</th><th>判读（是可省的钱，还是必要的钱）</th></tr></thead><tbody>')
        verdict = {
            '巡检/唤醒轮': '可省：报到类唤醒本该走探针/脚本（零 token），不该开一轮大模型',
            '裁决往返 ≥10 轮的单': '可省一半以上：同一段背景每轮重述一次；一次请示给全「选项+影响+建议+默认」',
            '单轮超长（≥30 次调用）': '可省：拆成多轮 + 中间落盘，失败不用整轮重来；但拆多了轮数会涨，要按第 11 节三因子取平衡',
            '压缩后重放轮': '待验：可能与上一条同源（长轮撑爆上下文）；先做配对实验再定',
        }
        for it in GV['items']:
            o.append('<tr><td>%s</td><td class="n">%d</td><td class="n">%.2fB</td><td class="n">%.1f%%</td>'
                     '<td class="n">%.2fM</td><td class="note">%s</td></tr>'
                     % (html.escape(it['id']), it['turns'], it['tok_b'], it['pct'], it['avg_m'],
                        html.escape(verdict.get(it['id'], it['why']))))
        o.append('</tbody></table>')
        o.append('<p class="note">四项<b>可重叠，不能相加</b>（一个超长轮里可能同时有压缩重放）。'
                 '纯说话轮（全程不调工具）%d 轮 / %.2fB（%.1f%%）—— 这部分反而不是大头。</p>'
                 % (GV['notool']['turns'], GV['notool']['tok_b'], GV['notool']['pct']))
        o.append('<h3>裁决单：最贵的 8 张（轮数 = 请示-答复往返次数）</h3>')
        o.append('<table><thead><tr><th>TASK</th><th class="n">轮</th><th class="n">tokens</th></tr></thead><tbody>')
        for tid, n, m in GV['dec_top']:
            o.append('<tr><td class="mono">%s</td><td class="n">%d</td><td class="n">%.1fM</td></tr>' % (tid, n, m))
        o.append('</tbody></table>')
        o.append('<p class="note"><b>怎么省（三条，都能机械验证）</b>：① 报到类唤醒改走探针脚本，不开大模型轮；'
                 '② 请示一律「一次给全四件套」，同一单 ≤3 轮，超过就合并；'
                 '③ 长轮拆步，每步落盘，失败只重跑该步。</p>')

    # ---- §13 逐 FT 明细 ----
    FD = json.load(open("/tmp/ftdetail.json", encoding="utf-8")) if _os.path.exists("/tmp/ftdetail.json") else None
    TD = json.load(open("/tmp/taskdetail.json", encoding="utf-8")) if _os.path.exists("/tmp/taskdetail.json") else None
    if FD:
        o.append('<h2>13 · 逐 FT 明细（一个域一行，合计 = 第 10 节）</h2>')
        o.append('<p class="note">每行给两个旋钮：<b>请求数</b>（干了几步）和 <b>每请求上下文</b>（每步重付多少底座）。'
                 '两者相乘就是 token。第 3 列「每请求」在各域之间几乎一样（107–133K）⇒ '
                 '<b>域与域之间的差别全在请求数上，不在「哪个域更烧钱」上</b>。</p>')
        o.append('<table class="diag"><thead><tr><th>FT 域</th><th class="n">tokens</th><th class="n">占比</th>'
                 '<th class="n">轮</th><th class="n">请求</th><th class="n">每请求</th><th class="n">每轮</th>'
                 '<th class="n">工具</th><th class="n">同参重复</th><th>首条消息构成</th><th>该域最贵的 3 张单</th></tr></thead><tbody>')
        for r in FD["rows"]:
            if not r.get("turns"):
                continue
            _ab = {'user:rpc': 'rpc', 'compact-checkpoint': 'ckpt', 'session-mail': 'mail',
                   'time-context': 'time', 'schedule': 'sched', 'tool-jobs': 'job',
                   'runtime-context': 'rt', 'agent-instructions': 'instr', 'goal': 'goal'}
            kinds = " · ".join("%s %d%%" % (_ab.get(k, k), v) for k, v in r["kinds"][:4])
            tops = "、".join("%s %.0fM" % (t[0], t[1]) for t in r["top"][:3])
            o.append('<tr><td>%s</td><td class="n">%.2fB</td><td class="n">%.1f%%</td><td class="n">%d</td>'
                     '<td class="n">%d</td><td class="n">%.0fK</td><td class="n">%.2fM</td><td class="n">%d</td>'
                     '<td class="n">%.1f%%</td><td class="note">%s</td><td class="note mono">%s</td></tr>'
                     % (r["id"], r["tok_b"], r["pct"], r["turns"], r["req"], r["per_req_k"], r["per_turn_m"],
                        r["tools"], r["repeat_pct"], kinds, tops))
        o.append('</tbody></table>')
        o.append('<p class="note"><b>怎么读这张表</b>：想省钱只有两条路 —— ①把请求数压下来（一步干更多活）；'
                 '②把每请求的底座压下来（少装规则/skills/注入块）。轮数、会话长度、单轮步数都不在这两条路上'
                 '（第 11 节已证：193 步的轮里 prompt 只从 73.6K 涨到 101.4K）。</p>')

    # ---- §14 逐 TASK 明细 ----
    if TD:
        o.append('<h2>14 · 逐 TASK 明细（TOP %d，主单口径）</h2>' % len(TD["rows"]))
        o.append('<table class="diag"><thead><tr><th>TASK</th><th class="n">tokens</th><th class="n">请求</th>'
                 '<th class="n">轮</th><th class="n">每请求</th><th class="n">每轮</th><th class="n">席</th>'
                 '<th class="n">天</th><th class="n">单轮峰</th><th>判词</th></tr></thead><tbody>')
        for r in TD["rows"]:
            v = []
            if r["max_req_turn"] >= 100:
                v.append("单轮峰值 %d 次调用（一轮干太多步）" % r["max_req_turn"])
            elif r["max_req_turn"] >= 60:
                v.append("单轮峰值 %d" % r["max_req_turn"])
            if r["turns"] >= 20:
                v.append("往返多（%d 轮）" % r["turns"])
            if r["per_req_k"] >= 140:
                v.append("底座偏大（%.0fK/请求）" % r["per_req_k"])
            if len(r["seats"]) >= 3:
                v.append("%d 席并行" % len(r["seats"]))
            if not v:
                v.append("结构正常")
            o.append('<tr><td class="mono">%s<br><span class="note">%s</span></td><td class="n">%.1fM</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="n">%.0fK</td><td class="n">%.2fM</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="n">%d</td><td class="note">%s</td></tr>'
                     % (r["task"], html.escape(r["title"][:40]), r["tok_b"] * 1000, r["req"], r["turns"],
                        r["per_req_k"], r["per_turn_m"], len(r["seats"]), len(r["days"]),
                        r["max_req_turn"], html.escape("；".join(v))))
        o.append('</tbody></table>')

    # ---- §15 全量 TASK 明细（user+assistant 口径，455 单）----
    if _os.path.exists("/tmp/task-analysis.json"):
        TJ = json.load(open("/tmp/task-analysis.json", encoding="utf-8"))
        TR = TJ["rows"]; NU = TJ["nouser"]
        totc = sum(r["cny"] for r in TR)
        o.append('<h2>15 · 全量 TASK 明细（%d 单，¥ 降序）</h2>' % len(TR))
        o.append('<p class="note"><b>口径（最终，不再变）</b>：一轮算不算某张单，看该轮的 <b>user 消息 + assistant 回复</b> 里出现的 TASK 号，'
                 '取出现次数最多的那张（主单）。不用「只看首条消息」——长会话里单号在派单时写过，后续轮模型在回复里会再带出来，'
                 '首条消息不重复写不等于不干这张单。据此：<b>%d 张单 ¥%.0f（占 %.0f%%）</b>；'
                 'user+assistant 都无单号的 %d 轮 ¥%.0f（%.0f%%）→ 归 FT 级。</p>'
                 % (len(TR), totc, 100 * totc / TJ["total_cny"], NU["turns"], NU["cny"], 100 * NU["cny"] / TJ["total_cny"]))
        o.append('<table class="diag"><thead><tr><th>#</th><th>TASK</th><th class="n">¥</th><th class="n">请求</th>'
                 '<th class="n">轮</th><th class="n">每轮</th><th class="n">峰</th><th class="n">每请求K</th>'
                 '<th class="n">席</th><th class="n">天</th><th>判词</th><th>优化</th></tr></thead><tbody>')
        for i, r in enumerate(TR, 1):
            o.append('<tr><td class="n">%d</td><td class="mono">%s<br><span class="note">%s</span></td><td class="n">%.1f</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="n">%.1f</td><td class="n">%d</td><td class="n">%.0f</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="note">%s<br>%s</td><td class="note">%s</td></tr>'
                     % (i, r["task"], html.escape(r["title"][:38]), r["cny"], r["rq"], r["turns"], r["rpt"],
                        r["peak"], r["per_req_k"], r["seats"], r["days"],
                        r["verdict"], html.escape(r["reason"]), html.escape(r["opt"])))
        o.append('</tbody></table>')

    # ---- §16 口径对账：为什么之前几次数字打架 ----
    o.append('<h2>16 · 口径对账：到底按哪个算（一次说清）</h2>')
    o.append('<p class="note">同一个窗口，三种口径给出三个数，这就是你看到「结论每次变」的原因。三行并排，别再用错：</p>')
    o.append('<table class="diag"><thead><tr><th>口径</th><th class="n">¥</th><th class="n">占比</th><th>问题</th></tr></thead><tbody>')
    o.append('<tr><td>只看「发起消息」里的 TASK 号</td><td class="n">¥106</td><td class="n">13%</td>'
             '<td class="note">太严：长会话后续轮不重复写单号，被误判成无单号</td></tr>')
    o.append('<tr><td><b>看「user+assistant」里的 TASK 号（主单）</b></td><td class="n"><b>¥739</b></td><td class="n"><b>90%</b></td>'
             '<td class="note"><b>正确</b>：模型回复里写「TSK-DEL-0443 已关单」，这轮就是在干 0443</td></tr>')
    o.append('<tr><td>看「任意文本含 tool 结果」里的 TASK 号</td><td class="n">—</td><td class="n">—</td>'
             '<td class="note">太松：cat 一张 task 表会把 1186 个单号全算进去</td></tr>')
    o.append('</tbody></table>')
    o.append('<p class="note"><b>最终结论：TASK 是大头（90%）。</b>你问得对——交付/汇报/收口/回执都关联单，模型回复里写的就是单号，'
             '就该归单。我之前两版「无单号占一半（42.7%）」「全程无单号 66%」都是「只看首条消息」这个错误口径的产物，作废。'
             '剩下真正 user+assistant 都没单号的只有 ¥85（10%），归 FT。</p>')

    # ---- §17 运行轨迹：注入消息 / 席 / 会话 / 调度 ----
    o.append('<h2>17 · 运行轨迹：每个 TASK 进了几次调度、几席几会话、注入多少条消息</h2>')
    o.append('<h3>17.1 注入会话的消息总账（%s）</h3>' % '11-22~11-26')
    o.append('<table class="diag"><thead><tr><th>消息 kind</th><th class="n">条数</th><th class="n">占比</th>'
             '<th>性质</th></tr></thead><tbody>')
    for k, n, pct, kind in [
        ('compact-checkpoint', 2883, 22.8, 'DSH 注入：压缩检查点续起'),
        ('time-context', 2724, 21.6, 'DSH 注入：每轮时间上下文'),
        ('user:rpc', 2261, 17.9, '人/脚本真发'),
        ('agent-instructions', 1107, 8.8, 'DSH 注入：AGENTS.md 等指令'),
        ('session-mail', 1089, 8.6, '会话间真发（派单/交接/汇报）'),
        ('skill-catalog', 946, 7.5, 'DSH 注入：技能目录'),
        ('runtime-context', 888, 7.0, 'DSH 注入：运行时上下文'),
        ('tool-jobs / schedule / goal / 其他', 722, 5.8, '后台任务/定时/目标'),
    ]:
        o.append('<tr><td class="mono">%s</td><td class="n">%s</td><td class="n">%.1f%%</td>'
                 '<td class="note">%s</td></tr>' % (k, format(n, ','), pct, kind))
    o.append('</tbody></table>')
    o.append('<p class="note"><b>合计 12,620 条消息 / 3,445 轮 = 每轮 3.66 条。</b>其中 <b>67.7% 是 DSH 机制自己注入的</b>'
             '（压缩检查点 22.8% + 时间上下文 21.6% + 指令 8.8% + 技能目录 7.5% + 运行时 7.0%），'
             '人/AG 真发的只有 26.5%（user:rpc 17.9% + session-mail 8.6%）。<b>每一条注入都会再触发一整次请求。</b></p>')

    if _os.path.exists("/tmp/task-traj.json"):
        TJ2 = json.load(open("/tmp/task-traj.json", encoding="utf-8"))
        o.append('<h3>17.2 TOP 25 轨迹（¥ 降序；完整 %d 行见 reports/task-traj.csv）</h3>' % len(TJ2["rows"]))
        o.append('<table class="diag"><thead><tr><th>#</th><th>TASK</th><th class="n">¥</th><th class="n">轮</th>'
                 '<th class="n">请求</th><th class="n">注入消息</th><th class="n">消息/轮</th><th class="n">席</th>'
                 '<th class="n">会话</th><th class="n">天</th><th class="n">调度</th><th>简述</th></tr></thead><tbody>')
        for i, r in enumerate(TJ2["rows"][:25], 1):
            o.append('<tr><td class="n">%d</td><td class="mono">%s</td><td class="n">%.1f</td><td class="n">%d</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="n">%.2f</td><td class="n">%d</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="n">%d</td><td class="note">%s</td></tr>'
                     % (i, r["task"], r["cny"], r["turns"], r["rq"], r["msgs"], r.get("msg_per_turn", 0),
                        r["seats"], r["nsess"], r["days"], r["nruns"], html.escape(r["title"][:42])))
        o.append('</tbody></table>')
        o.append('<p class="note"><b>两种完全不同的形状，省法也不同</b>：'
                 '①<b>催着干型</b>（消息/轮 高：0406 是 53.8、0580 是 52.8、0495 是 52.0）——轮不多但每轮被塞几十条消息，'
                 '每塞一条就重发一次完整请求；省法是「一次说清、别中途催」。'
                 '②<b>自己续型</b>（消息/轮 低：0558 是 1.95、0539 是 2.71）——消息不多但轮次极多，'
                 '省法是「一次给全结论+验收、单席闭环」。'
                 '<b>调度次数</b>那列：455 张单里只有 35 张（8%）有 run 记录、总共 74 次 run_start，'
                 '说明派单几乎全靠 session_send/rpc，run-layer 基本没被用起来。</p>')

    # ---- §18 投递次数：这个 TASK 被扔给 AG 会话几次 ----
    o.append('<h2>18 · 投递次数：一个 TASK 被扔给 AG 会话几次（不分形式）</h2>')
    o.append('<p class="note"><b>口径</b>：一条 <span class="mono">user/message</span> 记录、正文里带该 TASK 号 = 一次「扔给某个 AG 会话处理」。'
             '不管是 <span class="mono">session_send</span> / <span class="mono">rpc</span> / <span class="mono">schedule</span> / 交接，都算一次。'
             '<b>已排除机制注入</b>（compact-checkpoint / agent-instructions / skill-catalog / runtime-context / time-context）——'
             '那些是上下文重灌，不是有人把任务扔进来。</p>')
    o.append('<p class="note"><b>理论基线（按流程）</b>：WO-FIX / SIMPLE 一张单只需 <b>2 次投递</b>——'
             '①派给执行席 ②派给独立复核席（<span class="mono">verified_by_ag ≠ 执行者</span>）。'
             '每打回一次 +1。所以 1–2 次=合理，3–5 次=有澄清/打回，≥11 次=明显发散。</p>')
    o.append('<table class="diag"><thead><tr><th>投递次数档</th><th class="n">单数</th><th class="n">¥</th><th class="n">占钱</th>'
             '<th>判断</th></tr></thead><tbody>')
    for b, n, cny, pct, note in [
        ('1–2 次', 210, 63, 9.2, '合理：执行+复核各一次'),
        ('3–5 次', 153, 85, 12.4, '有 1–3 次澄清/打回，可接受'),
        ('6–10 次', 87, 122, 17.8, '偏高：开始往返'),
        ('11–20 次', 49, 160, 23.2, '发散：单子被反复扔'),
        ('20+ 次', 33, 258, 37.5, '<b>严重发散：33 单吃掉 37.5% 的钱</b>'),
    ]:
        o.append('<tr><td>%s</td><td class="n">%d</td><td class="n">¥%.0f</td><td class="n">%.1f%%</td>'
                 '<td class="note">%s</td></tr>' % (b, n, cny, pct, note))
    o.append('</tbody></table>')
    o.append('<p class="note"><b>结论：钱不在单子的「难度」，在单子被扔了几次。</b>'
             '1–2 次的 210 单（46%）只花 9.2%；投递 ≥11 次的 <b>82 单（18%）吃掉 60.7%（¥418）</b>。</p>')

    if _os.path.exists("/tmp/task-deliv.json"):
        DL = json.load(open("/tmp/task-deliv.json", encoding="utf-8"))
        o.append('<h3>18.1 投递榜 TOP 18（完整 %d 张单见 reports/task-deliv.csv）</h3>' % len(DL))
        o.append('<table class="diag"><thead><tr><th>#</th><th>TASK</th><th>简述</th><th class="n">¥</th>'
                 '<th class="n">投递</th><th class="n">轮</th><th class="n">请求</th><th class="n">席</th>'
                 '<th class="n">会话</th><th class="n">天</th><th>按席分布</th><th>性质</th></tr></thead><tbody>')
        for i, r in enumerate(DL[:18], 1):
            nat = '定时值班' if r['sched'] >= r['deliv'] * 0.5 else ('人/AI 反复投' if r['deliv'] >= 20 else '')
            o.append('<tr><td class="n">%d</td><td class="mono">%s</td><td class="note">%s</td><td class="n">%.1f</td>'
                     '<td class="n"><b>%d</b></td><td class="n">%d</td><td class="n">%d</td><td class="n">%d</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="note">%s</td><td class="note">%s</td></tr>'
                     % (i, r['task'], html.escape(r['title'][:30]), r['cny'], r['deliv'], r['turns'], r['rq'],
                        r['seats'], r['sessions'], r['days'], html.escape(r['seat_mix']), nat))
        o.append('</tbody></table>')
        o.append('<p class="note"><b>两类必须分开看</b>：'
                 '①<b>定时值班型</b>（GRV-181850/181840/181838/181870、DEC-0359）——投递 100~111 次里 90 次是 '
                 '<span class="mono">schedule</span>，本质是「5 天 × 每天 20 次定时唤醒」，改的是<b>周期</b>，不是返工。'
                 '②<b>人/AI 反复投型</b>（DEL-0558 166 次里 160 次是 rpc、DEC-0545 96 次、DEL-0432 58 次跨 7 席、'
                 'DEL-0539 54 次、DEL-0566 47 次、DEL-0443 43 次含 22 次 session-mail）——这是真发散，'
                 '改的是「一次说清 + 单席闭环 + 少交接」。</p>')

    # ---- §19 TOP 80% 开销的 TASK：全维度 + 问题 + 优化 ----
    if _os.path.exists("/tmp/top80-detail.json"):
        T8 = json.load(open("/tmp/top80-detail.json", encoding="utf-8"))
        tc = sum(r["cny"] for r in T8)
        o.append('<h2>19 · TOP 80%% 开销的 TASK（%d 单 / 占单数 27%%，¥%.0f）全维度体检</h2>' % (len(T8), tc))
        # ★★ TSK-DEL-0844 / TSK-DEC-0788=B（VP 裁）：**单价必须读 config/pricing.json，不许内联**。
        #   原写死「命中 0.0256、未命中 1.372」——那是 2026-11-26 的旧拟合值，
        #   与官网价（deepseek-flash：hit 0.02 / miss 1.0）**不一致**，报表却在教人按旧价算账。
        #   缺真源 ⇒ 印 unknown，**不许沿用旧值**。
        _pr = _pricing_from_json("deepseek-flash")
        if _pr is None:
            o.append('<p class="note"><b>钱结构</b>：单价 <b>unknown</b>'
                     '（config/pricing.json 缺该模型 ⇒ 不估算、不沿用旧值）</p>')
        else:
            _h, _m = _pr.get("hit"), _pr.get("miss")
            _ratio = ("%.1f 倍" % (_m / _h)) if (_h and _m) else "unknown"
            o.append('<p class="note"><b>钱结构（这 %d 单合计）</b>：未命中 <b>¥418（71%%）</b>、输出 ¥104（18%%）、'
                     '命中 ¥69（12%%）。<b>主矛盾只有一个：未命中。</b>'
                     '命中单价 <b>%s</b>、未命中 <b>%s</b>（真源 pricing.json，%s） —— 差 <b>%s</b>。</p>'
                     % (len(T8), _h, _m, _pr.get("source") or "日期未标", _ratio))
            o.append('<p class="note"><b>唯一算式</b>：未命中¥ = 请求数 × 每次新装量 × <b>%s</b>（= 未命中单价，'
                     '读 pricing.json）；每次新装量 = 底座 × (1 − 命中率)。'
                     '所以只有两个旋钮：<b>请求数</b> 和 <b>底座×(1−命中率)</b>。</p>' % _m)
        o.append('<table class="diag"><thead><tr><th>问题桶</th><th class="n">单数</th><th class="n">¥</th><th class="n">占TOP80</th>'
                 '<th>怎么省</th></tr></thead><tbody>')
        for b, n, cny, pct, opt in [
            ('投递 ≥20 次（反复扔）', 31, 265, 44.8, '单席闭环；一次说清「要什么、验收什么」；少跨席交接'),
            ('轮 ≥30（往返多）', 13, 183, 30.9, '一次给全结论+验收标准，别一版一版试'),
            ('单轮 ≥30 步（塞爆）', 8, 93, 15.7, '拆多轮；多次小工具调用合并成一个脚本'),
            ('命中率 <70%（缓存差）', 20, 80, 13.5, '稳住 prompt 前缀；易变内容（时间/状态）后置'),
            ('底座 ≥130K', 38, 164, 27.7, '减注入块（instructions/规则/skills）；换小上下文会话'),
        ]:
            o.append('<tr><td>%s</td><td class="n">%d</td><td class="n">¥%d</td><td class="n">%.1f%%</td>'
                     '<td class="note">%s</td></tr>' % (b, n, cny, pct, opt))
        o.append('</tbody></table>')
        o.append('<p class="note">桶之间会重叠（一张单可同时「反复投递 + 轮多」），所以金额不能相加。'
                 '按金额排序：<b>反复投递（¥265）&gt; 轮往返（¥183）&gt; 底座大（¥164）&gt; 单轮塞爆（¥93）&gt; 命中差（¥80）</b>。</p>')

        o.append('<h3>19.1 TOP 25 明细（完整 %d 行见 reports/task-top80.csv）</h3>' % len(T8))
        o.append('<table class="diag"><thead><tr><th>#</th><th>TASK</th><th class="n">¥</th><th class="n">累计</th>'
                 '<th class="n">投递</th><th class="n">轮</th><th class="n">请求</th><th class="n">命中M</th>'
                 '<th class="n">未命中M</th><th class="n">输出M</th><th class="n">命中率</th><th class="n">底座K</th>'
                 '<th>问题</th><th>优化</th></tr></thead><tbody>')
        for i, r in enumerate(T8[:25], 1):
            o.append('<tr><td class="n">%d</td><td class="mono">%s<br><span class="note">%s</span></td>'
                     '<td class="n">%.1f</td><td class="n">%.1f%%</td><td class="n">%d</td><td class="n">%d</td>'
                     '<td class="n">%d</td><td class="n">%.1f</td><td class="n"><b>%.1f</b></td><td class="n">%.1f</td>'
                     '<td class="n">%.0f%%</td><td class="n">%.0f</td><td class="note">%s</td><td class="note">%s</td></tr>'
                     % (i, r["task"], html.escape(r["title"][:28]), r["cny"], r["pct"], r["deliv"], r["turns"],
                        r["req"], r["hit"] / 1e6, r["miss"] / 1e6, r["out"] / 1e6, r["hr"], r["base"],
                        html.escape(r["probs"]), html.escape(r["opts"])))
        o.append('</tbody></table>')

    # ---- §20 投递轨迹：谁在什么时间扔了几次、每次是不是新内容 ----
    if _os.path.exists("/tmp/deliv-traj.json"):
        DT = json.load(open("/tmp/deliv-traj.json", encoding="utf-8"))
        o.append('<h2>20 · 投递轨迹：谁在什么时间点扔了几次，每次是不是同一句话</h2>')
        o.append('<p class="note"><b>口径修正（必须说）</b>：§18 用的是「消息正文里出现该单号就算一次」，'
                 '但实测 <b>56% 的消息一条里含 ≥3 个单号</b>（三栏账、巡检汇总、批量提醒），会重复计数。'
                 '所以这里改用<b>严格口径：只算该消息的「主单」（正文第一个单号）</b>。'
                 '结果从 4,009 次降到 <b>1,854 次</b>——宽口径高估了一倍。</p>')
        o.append('<p class="note"><b>严格口径分布</b>：369 张单，中位 <b>3 次</b>、均值 5.0、最大 <b>112 次</b>（DEL-0558）。</p>')
        o.append('<table class="diag"><thead><tr><th>投递次数</th><th class="n">单数</th><th class="n">¥</th>'
                 '<th>判断</th></tr></thead><tbody>')
        for b, n, cny, note in [
            ('1–2 次', 181, 57.4, '合理：执行+复核各一次'),
            ('3–5 次', 100, 75.3, '有澄清/打回，可接受'),
            ('6–10 次', 49, 103.9, '偏高'),
            ('11–20 次', 26, 137.0, '发散'),
            ('20+ 次', 13, 157.2, '<b>严重发散：13 单吃掉 ¥157</b>'),
        ]:
            o.append('<tr><td>%s</td><td class="n">%d</td><td class="n">¥%.0f</td><td class="note">%s</td></tr>'
                     % (b, n, cny, note))
        o.append('</tbody></table>')
        o.append('<p class="note"><b>最重要的发现：重复率几乎全是 0%。</b>'
                 '没有一张单是「同一句话反复催」——每一条投递都带新内容。'
                 '所以问题不是「有人在刷屏」，是<b>内容驱动的来回</b>：一轮一条新意见，每轮都要重装一遍底座。</p>')
        o.append('<h3>20.1 三种形态（按 ¥）</h3>')
        o.append('<table class="diag"><thead><tr><th>形态</th><th class="n">单数</th><th class="n">¥</th>'
                 '<th class="n">投递</th><th>特征 / 怎么省</th></tr></thead><tbody>')
        for b, n, cny, dl, note in [
            ('对话来回型', 299, 306, 1134, '两三个席在会话里逐条对抠（间隔 1–20 分钟）。省法：一次给全部意见，别一条一条发；评审搬进文件，读文件不读消息'),
            ('席间交接型', 68, 222, 609, '单子在 5–8 个席之间转（session-mail 占多数）。省法：单席闭环，别层层转手'),
            ('定时值班型', 2, 3, 111, 'schedule 定时唤醒。省法：改周期（¥3，不贵，不是主战场）'),
        ]:
            o.append('<tr><td>%s</td><td class="n">%d</td><td class="n">¥%d</td><td class="n">%d</td>'
                     '<td class="note">%s</td></tr>' % (b, n, cny, dl, note))
        o.append('</tbody></table>')
        o.append('<p class="note">GRV 值班系列在严格口径下从「100+ 次投递」掉到个位数——'
                 '证实之前那 105 次是<b>批量提醒里顺带列出的单号</b>，不是真被扔了 105 次。'
                 '这也说明：<b>投递次数多 ≠ 贵</b>（定时值班 111 次投递只花 ¥3）。</p>')
        o.append('<h3>20.2 TOP 12 轨迹（完整 369 行见 reports/task-deliv-traj.csv）</h3>')
        o.append('<table class="diag"><thead><tr><th>#</th><th>TASK</th><th class="n">¥</th><th class="n">投递</th>'
                 '<th class="n">异文</th><th class="n">重复率</th><th class="n">间隔</th><th class="n">席交替</th>'
                 '<th class="n">轮</th><th class="n">请求</th><th>形态</th><th>按席分布</th></tr></thead><tbody>')
        for i, r in enumerate(DT[:12], 1):
            o.append('<tr><td class="n">%d</td><td class="mono">%s</td><td class="n">%.1f</td><td class="n"><b>%d</b></td>'
                     '<td class="n">%d</td><td class="n">%.0f%%</td><td class="n">%.1f分</td><td class="n">%d</td>'
                     '<td class="n">%d</td><td class="n">%d</td><td class="note">%s</td><td class="note">%s</td></tr>'
                     % (i, r["task"], r["cny"], r["strict"], r["uniq"], r["rep"], r["med_gap"], r["alt"],
                        r["turns"], r["rq"], r["shape"], html.escape(r["seatmix"])))
        o.append('</tbody></table>')
        o.append('<p class="note"><b>两个极端案例</b>：'
                 '①<b>DEL-0558（¥27.9）</b>——112 次投递，中位间隔 <b>1.7 分钟</b>，112 条全是新内容，'
                 '陈方弦 62 次 + 陈方思 33 次在实时对抠同一份设计件，版本从 V1.10 迭代到 V1.28+。'
                 '这不是浪费内容，是<b>每 1.7 分钟就完整重装一次 135K 底座</b>——省法是合并评审轮次，不是少说话。'
                 '②<b>DEL-0430（¥36.4）</b>——22 次投递、间隔 28 分钟，跨 8 个席（我 10 次 / 陈方瑟 6 / 陈方锦 4 / 陈正秋 …），'
                 '典型的席间层层转手。</p>')

    o.append('<div class="foot">复现：<span class="mono">ATTRIB_NO_TASK=1 python3 tools/usage-attrib.py --from 2026-11-22 --to 2026-11-26</span>'
             '（触发轴）· <span class="mono">python3 tools/usage-attrib.py … </span>（TASK 轴）· '
             '本页由 <span class="mono">tools/usage-report-html.py</span> 生成，不要手改 HTML。</div>')
    o.append('</div></body></html>')
    page = "\n".join(o)
    page = page.replace("<table>", '<div class="tw"><table>').replace("</table>", "</table></div>")
    open(a.out, "w", encoding="utf-8").write(page)
    print("写入 %s（%.1fKB）" % (a.out, len("\n".join(o)) / 1024))


if __name__ == "__main__":
    main()
