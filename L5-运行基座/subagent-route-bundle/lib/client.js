/**
 * @vcompany/dsh-subagent-route — 浏览器端（R2，总裁 2026-10-04 纠正）
 *
 * 总裁裁定：后端信息要**直接出现在会话界面**，不是另开一个页面。
 *   ① 会话头部动作区（conversation.session.header.actions）→ 一枚 chip：
 *      provider · model · contextWindow · maxTokens（子代理带「子代理」前缀）
 *   ② 侧栏「AGENT list」面板：总裁 2026-11-15 裁定与「资源看板」功能重复 → 已撤入口
 *      （资源看板由 @deepseek-ai/vcompany-dashboards 保留；本插件只留会话内 chip/strip）
 *
 * 数据源：8300 /api/routes（带 CORS）。静态 /data/ 路径不走 _send，无 CORS 头，
 * 浏览器跨端口 fetch 会被拦 —— 这就是 R1 面板 "Failed to fetch" 的根因。
 *
 * 回滚：dsh plugin --profile web remove @vcompany/dsh-subagent-route
 */
window.__ModuleLoader__.load({
  id: "@vcompany/dsh-subagent-route",
  factory: (require) => {
    var module = { exports: {} };
    var exports = module.exports;
    Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
    const react = require("react");
    const { useState, useEffect } = react;

    const NS = "subagentRoute";
    const PANEL_ID = "subagent-route-panel";
    const API = "http://127.0.0.1:8300/api/routes";
    const API_AGG = "http://127.0.0.1:8300/api/routes/agg";
    const API_CONC = "http://127.0.0.1:8300/api/concurrency";
    const API_BUDGET = "http://127.0.0.1:8300/api/concurrency-budget";
    const API_SESSIONS = "http://127.0.0.1:8300/api/sessions";
    const API_TREE = "http://127.0.0.1:8300/api/sessions/tree";
    const PANEL_BUILD = "v9 · 2026-10-08 14:45";

    function fmt(n) {
      if (n == null) return "—";
      if (n < 1000) return String(n);
      if (n < 1000000) return (n / 1000).toFixed(1) + "K";
      return (n / 1000000).toFixed(2) + "M";
    }

    /* ---------- AGNET 资源列表：按后端分组，默认折叠 ---------- */
    function AgnetPanel({ agents, openG, setOpenG, th, td, fmt }) {
      const groups = groupBy(agents.agents || []);
      const rows = [];
      for (const [prov, list] of groups) {
        const req = list.reduce((s, x) => s + (x.requests || 0), 0);
        const tin = list.reduce((s, x) => s + (x.inputTokens || 0), 0);
        const tout = list.reduce((s, x) => s + (x.outputTokens || 0), 0);
        const avgCtx = list.reduce((s, x) => s + (x.contextPct || 0), 0) / list.length;
        const hasCost = list.some((x) => x.cost != null);
        const cost = list.reduce((s, x) => s + (x.cost || 0), 0);
        rows.push(react.createElement("div", { key: prov, style: { margin: "6px 0", border: "1px solid #d8e2ee", borderRadius: "8px", background: "#f7fafc" } },
          react.createElement("div", { style: { display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "center", padding: "8px 10px", fontSize: "12px" } },
            react.createElement("button", {
              onClick: () => setOpenG((s) => ({ ...s, [prov]: !s[prov] })),
              style: { padding: "4px 10px", border: "1px solid #c9d6e2", borderRadius: "6px", background: openG[prov] ? "#e8f2fb" : "#fff", font: "12px" }
            }, openG[prov] ? "收起" : "展开"),
            react.createElement("b", {}, prov),
            react.createElement("span", { style: { color: "#667" } }, list.length + " agent"),
            react.createElement("span", { style: { color: "#667" } }, "请求 " + req.toLocaleString()),
            react.createElement("span", { style: { color: "#667" } }, "输入 " + fmt(tin) + " tok"),
            react.createElement("span", { style: { color: "#667" } }, "输出 " + fmt(tout) + " tok"),
            react.createElement("span", { style: { color: "#667" } }, "平均上下文占用 " + avgCtx.toFixed(1) + "%"),
            react.createElement("span", { style: { color: "#8a6100" } }, hasCost ? "成本 ¥" + cost.toFixed(2) : "成本：单价未落格")
          ),
          openG[prov] ? react.createElement("div", { style: { padding: "0 10px 8px" } },
            react.createElement("table", { style: { width: "100%", borderCollapse: "collapse", minWidth: "760px" } },
              react.createElement("thead", {}, react.createElement("tr", {},
                ["AGENT", "类型", "model", "请求", "输入 tok", "输出 tok", "成本 ¥", "上下文占用", "turns", "steps", "压缩", "吞吐 tok/s"]
                  .map((h) => react.createElement("th", { key: h, style: th }, h)))),
              react.createElement("tbody", {}, list.slice(0, 25).map((x) =>
                react.createElement("tr", { key: x.agentId, style: { background: x.kind === "local" ? "#eef7ef" : "#fff" } },
                  react.createElement("td", { style: td, title: x.agentId }, x.name),
                  react.createElement("td", { style: td }, x.type),
                  react.createElement("td", { style: td }, x.model),
                  react.createElement("td", { style: td }, (x.requests || 0).toLocaleString()),
                  react.createElement("td", { style: td }, fmt(x.inputTokens)),
                  react.createElement("td", { style: td }, fmt(x.outputTokens)),
                  react.createElement("td", { style: td }, x.cost == null ? "—" : "¥" + x.cost.toFixed(2)),
                  react.createElement("td", { style: td, color: (x.contextPct || 0) > 100 ? "#b02020" : "#333" }, x.contextPct != null ? x.contextPct + "%" : "—"),
                  react.createElement("td", { style: td }, x.turns != null ? x.turns : "—"),
                  react.createElement("td", { style: td }, x.steps != null ? x.steps : "—"),
                  react.createElement("td", { style: td }, x.compactions != null ? x.compactions : "—"),
                  react.createElement("td", { style: td }, x.throughputTokPerSec ? x.throughputTokPerSec.toFixed(1) : "—")
                ))
              )
            ),
            list.length > 25 ? react.createElement("p", { style: { color: "#889", fontSize: "11px" } }, "仅显示前 25 条，其余 " + (list.length - 25) + " 条见 /api/agents") : null
          ) : null
        ));
      }
      return react.createElement("div", { style: { margin: "0 0 10px" } },
        react.createElement("b", { style: { fontSize: "13px" } },
          "AGNET 按后端分组（会话 " + (agents.sessions || agents.total) +
          " · 子代理会话 " + (agents.subagent_sessions || 0) +
          " · 近 60 分钟活跃 " + (agents.active_within_60min || 0) +
          " · 编制席位 " + (agents["编制席位"] || 0) + "，" + groups.length + " 个后端）"),
        react.createElement("p", { style: { color: "#889", fontSize: "11px", margin: "4px 0 8px" } },
          "口径复算：「会话」是账本条目——每次子代理调用开一个新会话，同一席位可产生多条；编制席位才是 AG 人数。"),
        react.createElement("p", { style: { color: "#889", fontSize: "11px", margin: "4px 0 8px" } },
          "默认折叠：先看后端分组，点开才展开逐条。逐条含 后端 / 性能 / 成本 / 开销。开销列来自 usage-ledger；吞吐来自实测 concurrency-overlap-result.json。"),
        ...rows
      );
    }

    function groupBy(list) {
      const g = {};
      for (const x of list) {
        const k = x.provider || "unknown";
        (g[k] = g[k] || []).push(x);
      }
      for (const k in g) g[k].sort((a, b) => (b.requests || 0) - (a.requests || 0));
      return Object.entries(g).sort((a, b) => b[1].reduce((s, x) => s + (x.requests || 0), 0) - a[1].reduce((s, x) => s + (x.requests || 0), 0));
    }

    function timeAgo(ts) {
      if (!ts) return "—";
      const s = Math.max(0, Math.floor((Date.now() - ts) / 1000));
      if (s < 60) return s + "s 前";
      if (s < 3600) return Math.floor(s / 60) + "min 前";
      return Math.floor(s / 3600) + "h 前";
    }

    function routeText(r) {
      if (!r) return "后端：未采集";
      const bits = [];
      if (r.provider) bits.push(r.provider);
      if (r.model) bits.push(r.model);
      if (r.contextWindow) bits.push(fmt(r.contextWindow) + " ctx");
      if (r.contextInUse) bits.push(fmt(r.contextInUse) + " ctx 占用");
      if (r.maxTokens) bits.push(fmt(r.maxTokens) + " out");
      return (r.isSubagent ? "子代理 · " : "") + bits.join(" · ");
    }

    /* ---------- ① 会话头部 chip（子代理界面内直接可见） ---------- */
    function RouteChip({ sessionId }) {
      const [info, setInfo] = useState(null);
      const [err, setErr] = useState(null);
      useEffect(() => {
        let alive = true;
        async function load() {
          try {
            const r = await fetch(API, { cache: "no-store" });
            if (!r.ok) throw new Error("HTTP " + r.status);
            const data = await r.json();
            const want = String(sessionId || "").replace(/^session-/, "");
            const row = (data || []).find((x) => x.sessionId === want);
            if (alive) { setInfo(row || null); setErr(null); }
          } catch (e) {
            if (alive) setErr(e.message);
          }
        }
        load();
        const iv = setInterval(load, 15000);
        return () => { alive = false; clearInterval(iv); };
      }, [sessionId]);

      const text = err ? "后端：不可达(" + err + ")" : routeText(info);
      return react.createElement("div", {
        title: info ? JSON.stringify(info) : text,
        style: {
          fontSize: "11px",
          color: "#445",
          background: "#f4f7fb",
          border: "1px solid #d8e2ee",
          borderRadius: "6px",
          padding: "4px 8px",
          whiteSpace: "nowrap",
          maxWidth: "360px",
          overflow: "hidden",
          textOverflow: "ellipsis"
        }
      }, text);
    }

    /* ---------- ② 侧栏总览面板 ---------- */
    function RouteIcon() {
      return react.createElement("span", { style: { fontSize: "12px" } }, "◉");
    }

    function RoutePage() {
      const [rows, setRows] = useState([]);
      const [agg, setAgg] = useState(null);
      const [conc, setConc] = useState(null);
      const [budget, setBudget] = useState(null);
      const [res, setRes] = useState(null);
      const [sess, setSess] = useState(null);
      const [tree, setTree] = useState(null);
      const [usage, setUsage] = useState(null);
      const [agents, setAgents] = useState(null);
      const [roster, setRoster] = useState(null);
      const [openG, setOpenG] = useState({});
      const [err, setErr] = useState(null);
      const [onlySub, setOnlySub] = useState(false);

      async function load() {
        try {
          const r = await fetch(API, { cache: "no-store" });
          if (!r.ok) throw new Error("HTTP " + r.status);
          const data = await r.json();
          setRows(Array.isArray(data) ? data : []);
          setErr(null);
        } catch (e) {
          setErr("账本不可达：" + e.message + "（确认 cog-reviews 服务在 8300）");
        }
        try {
          const a = await fetch(API_AGG, { cache: "no-store" });
          if (a.ok) setAgg(await a.json());
        } catch (e) { /* 聚合不可达不影响主表 */ }
        try {
          const c = await fetch(API_CONC, { cache: "no-store" });
          if (c.ok) setConc(await c.json());
        } catch (e) { /* 并发实测不可达不影响主表 */ }
        try {
          const b = await fetch(API_BUDGET, { cache: "no-store" });
          if (b.ok) setBudget(await b.json());
        } catch (e) { /* 预算不可达不影响主表 */ }
        try {
          const rr = await fetch("http://127.0.0.1:8300/api/resources", { cache: "no-store" });
          if (rr.ok) setRes(await rr.json());
        } catch (e) { /* 资源不可达不影响主表 */ }
        try {
          const u = await fetch("http://127.0.0.1:8300/api/usage", { cache: "no-store" });
          if (u.ok) setUsage(await u.json());
        } catch (e) { /* 用量不可达不影响主表 */ }
        try {
          const sm = await fetch("http://127.0.0.1:8300/api/agents", { cache: "no-store" });
          if (sm.ok) setAgents(await sm.json());
        } catch (e) { /* AGNET 列表不可达不影响主表 */ }
        try {
          const rt = await fetch("http://127.0.0.1:8300/api/smartag-roster", { cache: "no-store" });
          if (rt.ok) setRoster(await rt.json());
        } catch (e) { /* 编制表不可达不影响主表 */ }
        try {
          const s = await fetch(API_SESSIONS, { cache: "no-store" });
          if (s.ok) setSess(await s.json());
        } catch (e) { /* 会话聚合不可达不影响主表 */ }
        try {
          const t = await fetch(API_TREE, { cache: "no-store" });
          if (t.ok) setTree(await t.json());
        } catch (e) { /* 主会话树不可达不影响主表 */ }
      }

      useEffect(() => {
        load();
        const t = setInterval(load, 10000);
        return () => clearInterval(t);
      }, []);

      const list = rows.filter((r) => (onlySub ? r.isSubagent : true))
        .sort((a, b) => (b.updatedAt || 0) - (a.updatedAt || 0));

      const th = { padding: "6px 8px", fontSize: "11px", color: "#556", borderBottom: "1px solid #dcdcdc", textAlign: "left", position: "sticky", top: 0, background: "#f2f6fa" };
      const td = { padding: "6px 8px", fontSize: "12px", borderBottom: "1px solid #eee" };
      const scroll = { maxHeight: "420px", overflowY: "auto", overflowX: "auto", border: "1px solid #d8e2ee", borderRadius: "8px" };

      return react.createElement("div", { style: { padding: "14px 16px", maxWidth: "980px", overflowY: "auto", overflowX: "auto", maxHeight: "calc(100vh - 90px)" } },
        react.createElement("h2", { style: { margin: "0 0 6px", fontSize: "16px" } }, "AGENT list"),
        react.createElement("p", { style: { color: "#889", fontSize: "12px", margin: "0 0 10px" } },
          "SmartAG 编制（真源 smartag/data/ag-capability-registry.json，只读） · 格式参照 OpenClaw agent 表 / VC 团队看板。每个 AGENT 一行：后端 / 性能 / 成本 / 开销。数据来自会话事件账本（request/header + request/context）+ usage-ledger + pricing.json，每 10 秒刷新。评审内容不在这里——评审在「评审工作台」。"),
        roster && roster.rows ? react.createElement("div", { style: scroll },
          react.createElement("table", { style: { width: "100%", borderCollapse: "collapse", minWidth: "760px" } },
            react.createElement("thead", {}, react.createElement("tr", {},
              ["#", "AG ID", "江湖名", "能力域", "档位", "通道", "实测", "状态"].map((h) => react.createElement("th", { key: h, style: th }, h)))),
            react.createElement("tbody", {}, roster.rows.map((x) =>
              react.createElement("tr", { key: x.no },
                react.createElement("td", { style: td }, x.no),
                react.createElement("td", { style: td }, x.ag_id),
                react.createElement("td", { style: td }, x.name),
                react.createElement("td", { style: td }, x.capability),
                react.createElement("td", { style: td }, x.tier),
                react.createElement("td", { style: td }, x.channel),
                react.createElement("td", { style: td, color: x.verified === "未实测" ? "#b02020" : "#1c7a43" }, x.verified),
                react.createElement("td", { style: td }, x.status))))
        )) : null,
        react.createElement("p", { style: { color: "#667", fontSize: "11px", margin: "0 0 10px" } },
          "面板构建 " + PANEL_BUILD + "（若看不到「按主会话聚合」与「本机资源」两块，说明浏览器仍在用旧 bundle：硬刷新 Ctrl+Shift+R，或重启 dsh-02-web.service）"),

        agg ? react.createElement("div", { style: { display: "flex", gap: "10px", flexWrap: "wrap", margin: "0 0 10px", fontSize: "12px" } },
          react.createElement("span", { style: { background: "#f2f6fa", border: "1px solid #d8e2ee", borderRadius: "6px", padding: "5px 9px" } }, "会话 " + agg.totals.sessions),
          react.createElement("span", { style: { background: "#f2f6fa", border: "1px solid #d8e2ee", borderRadius: "6px", padding: "5px 9px" } }, "请求 " + agg.totals.requests.toLocaleString()),
          react.createElement("span", { style: { background: "#f2f6fa", border: "1px solid #d8e2ee", borderRadius: "6px", padding: "5px 9px" } }, "输入 " + fmt(agg.totals.inputTokens) + " tok"),
          react.createElement("span", { style: { background: "#f2f6fa", border: "1px solid #d8e2ee", borderRadius: "6px", padding: "5px 9px" } }, "输出 " + fmt(agg.totals.outputTokens) + " tok"),
          react.createElement("span", { style: { background: "#eef6ff", border: "1px solid #c8d8ea", borderRadius: "6px", padding: "5px 9px" } },
            "本地占比 " + (agg.totals.requests ? (Object.entries(agg.byProvider).filter(([k]) => k === "ollama" || k === "strata").reduce((s, [, v]) => s + v.requests, 0) / agg.totals.requests * 100).toFixed(1) + "%" : "—")),
          react.createElement("span", { style: { background: "#fff6f0", border: "1px solid #e6d3c2", borderRadius: "6px", padding: "5px 9px", color: "#8a6100" } },
            usage && usage.cost && usage.cost.unit_price_set
              ? "总成本 " + usage.cost.currency + " " + usage.cost.total + "（本地按 0 计）"
              : "成本：单价未落格（pricing.json），无法算 ¥；本地按 0 计")) : null,

        agents ? AgnetPanel({ agents, openG, setOpenG, th, td, fmt }) : null,

        usage ? react.createElement("div", { style: { margin: "0 0 10px", padding: "10px 12px", background: "#f7fafc", border: "1px solid #d8e2ee", borderRadius: "8px", fontSize: "12px" } },
          react.createElement("b", {}, "Token 用量与成本"),
          react.createElement("div", { style: { color: "#667", margin: "4px 0 6px" } }, usage.source + " · AG 交互占比来自 transcript 复算"),
          react.createElement("div", {},
            "远端 " + fmt(usage.tokens.remote_in) + " in / " + fmt(usage.tokens.remote_out) + " out tok　" +
            "本地 " + fmt(usage.tokens.local_in) + " in / " + fmt(usage.tokens.local_out) + " out tok（按 0 计）"),
          react.createElement("div", { style: { marginTop: "4px" } },
            usage.cost.unit_price_set
              ? react.createElement("b", {}, "总成本 " + (usage.cost.currency || "") + " " + usage.cost.total)
              : react.createElement("span", { style: { color: "#8a6100" } }, "单价未落格 → 无法算 ¥。填 data/pricing.json 的 models.remote.input_per_m / output_per_m 后自动生效")),
          react.createElement("div", { style: { color: "#667", marginTop: "4px" } },
            "AG 交互占 assistant 输出 " + usage.ag_interaction.share_pct + "%（" + fmt(usage.ag_interaction.chars) + " chars）")) : null,

        react.createElement("div", { style: { margin: "0 0 10px" } },
          react.createElement("button", {
            onClick: () => setOnlySub((v) => !v),
            style: { fontSize: "12px", padding: "5px 10px", border: "1px solid #ccc", borderRadius: "6px", background: onlySub ? "#eef6ff" : "#fff" }
          }, onlySub ? "只看子代理 ✓" : "只看子代理")),

        err ? react.createElement("p", { style: { color: "#b33", fontSize: "12px" } }, err) : null,

        react.createElement("div", { style: scroll },
          react.createElement("table", { style: { width: "100%", borderCollapse: "collapse" } },
            react.createElement("thead", {}, react.createElement("tr", {},
              ["会话", "类型", "主会话", "provider", "model", "contextWindow", "maxTokens", "请求", "in / out", "运行时间", "账本刷新"].map((h) =>
                react.createElement("th", { key: h, style: th }, h)))),
            react.createElement("tbody", {}, list.map((r) =>
              react.createElement("tr", { key: r.sessionId },
                react.createElement("td", { style: td }, r.label || r.sessionId.slice(0, 18)),
                react.createElement("td", { style: td }, r.isSubagent ? "子代理" : "主会话"),
                react.createElement("td", { style: td }, r.parent ? r.parent.slice(0, 12) : "—"),
                react.createElement("td", { style: td }, r.provider || "—"),
                react.createElement("td", { style: td }, r.model || "—"),
                react.createElement("td", { style: td }, fmt(r.contextWindow)),
                react.createElement("td", { style: td }, fmt(r.maxTokens)),
                react.createElement("td", { style: td }, r.requests || 0),
                react.createElement("td", { style: td }, fmt(r.inputTokens) + " / " + fmt(r.outputTokens)),
                react.createElement("td", { style: td }, r.lastActivity ? timeAgo(r.lastActivity) : "—"),
                react.createElement("td", { style: td }, timeAgo(r.updatedAt))))))),

        sess && sess.length ? react.createElement("div", { style: { marginTop: "12px" } },
          react.createElement("h3", { style: { fontSize: "13px", margin: "0 0 6px" } }, "按会话聚合（按请求数排序）"),
          react.createElement("div", { style: scroll },
            react.createElement("table", { style: { width: "100%", borderCollapse: "collapse" } },
              react.createElement("thead", {}, react.createElement("tr", {},
                ["会话名", "类型", "后端", "model", "请求", "输入 tok", "输出 tok", "上下文占用", "运行时长", "最近活动"].map((h) =>
                  react.createElement("th", { key: h, style: th }, h)))),
              react.createElement("tbody", {}, sess.map((x) =>
                react.createElement("tr", { key: x.sessionId },
                  react.createElement("td", { style: td, title: x.sessionId },
                    react.createElement("span", {}, x.name || x.shortId),
                    react.createElement("span", { style: { color: "#889", fontSize: "10px", marginLeft: "6px" } }, x.shortId)),
                  react.createElement("td", { style: td }, x.isSubagent ? "子代理" : "主会话"),
                  react.createElement("td", { style: td, color: (x.provider === "ollama" || x.provider === "strata") ? "#1c7a43" : "#8a6100" }, x.provider),
                  react.createElement("td", { style: td }, x.model),
                  react.createElement("td", { style: td }, x.requests.toLocaleString()),
                  react.createElement("td", { style: td }, fmt(x.inputTokens)),
                  react.createElement("td", { style: td }, fmt(x.outputTokens)),
                  react.createElement("td", { style: td, color: x.contextPct > 100 ? "#b02020" : "#445" },
                    x.contextWindow ? fmt(x.contextInUse) + " / " + fmt(x.contextWindow) + " (" + x.contextPct + "%)" : "—"),
                  react.createElement("td", { style: td }, x.spanSec > 0 ? Math.round(x.spanSec / 60) + " min" : "—"),
                  react.createElement("td", { style: td }, timeAgo(x.lastActivity))))))) ) : null,

        tree && tree.length ? react.createElement("div", { style: { marginTop: "12px" } },
          react.createElement("h3", { style: { fontSize: "13px", margin: "0 0 6px" } }, "按主会话聚合（主会话 → 它派生的子代理）"),
          react.createElement("div", { style: scroll },
            react.createElement("table", { style: { width: "100%", borderCollapse: "collapse" } },
              react.createElement("thead", {}, react.createElement("tr", {},
                ["主会话", "子代理数", "后端分布", "总请求", "输入 tok", "输出 tok"].map((h) =>
                  react.createElement("th", { key: h, style: th }, h)))),
              react.createElement("tbody", {}, tree.map((g) =>
                react.createElement("tr", { key: g.rootSessionId },
                  react.createElement("td", { style: td, title: g.rootSessionId },
                    react.createElement("span", {}, g.rootName || g.rootShortId),
                    react.createElement("span", { style: { color: "#889", fontSize: "10px", marginLeft: "6px" } }, g.rootShortId)),
                  react.createElement("td", { style: td }, g.subagentCount),
                  react.createElement("td", { style: td }, g.providers.map((p) => p.provider + "×" + p.sessions).join(" · ")),
                  react.createElement("td", { style: td }, g.requests.toLocaleString()),
                  react.createElement("td", { style: td }, fmt(g.inputTokens)),
                  react.createElement("td", { style: td }, fmt(g.outputTokens)))))),
          react.createElement("div", { style: { color: "#667", fontSize: "11px", marginTop: "6px" } },
            "父子关系来自会话首行的 parentSession；账本本身不存 parent，需从会话日志解析（91 条中 26 条有 parent，其余为顶层会话）。")) ) : null,

        agg && agg.rows ? react.createElement("div", { style: { marginTop: "12px" } },
          react.createElement("h3", { style: { fontSize: "13px", margin: "0 0 6px" } }, "按后端聚合"),
          react.createElement("div", { style: scroll },
            react.createElement("table", { style: { width: "100%", borderCollapse: "collapse" } },
              react.createElement("thead", {}, react.createElement("tr", {},
                ["provider", "model", "会话", "请求", "输入 tok", "输出 tok", "上下文窗口", "本地/远端", "成本"].map((h) =>
                  react.createElement("th", { key: h, style: th }, h)))),
              react.createElement("tbody", {}, agg.rows.map((x) =>
                react.createElement("tr", { key: x.provider + x.model },
                  react.createElement("td", { style: td }, x.provider),
                  react.createElement("td", { style: td }, x.model),
                  react.createElement("td", { style: td }, x.sessions),
                  react.createElement("td", { style: td }, x.requests.toLocaleString()),
                  react.createElement("td", { style: td }, fmt(x.inputTokens)),
                  react.createElement("td", { style: td }, fmt(x.outputTokens)),
                  react.createElement("td", { style: td }, x.maxContextWindow || "—"),
                  react.createElement("td", { style: td, color: x.local ? "#1c7a43" : "#8a6100" }, x.local ? "本地" : "远端"),
                  react.createElement("td", { style: td, color: "#8a6100" }, "单价未落格")))))) ) : null,

        conc && conc.length ? react.createElement("div", { style: { marginTop: "12px" } },
          react.createElement("h3", { style: { fontSize: "13px", margin: "0 0 6px" } }, "本地并发实测（重叠因子口径：Σ每请求延迟 / 墙钟）"),
          react.createElement("div", { style: scroll },
            react.createElement("table", { style: { width: "100%", borderCollapse: "collapse" } },
              react.createElement("thead", {}, react.createElement("tr", {},
                ["后端实例", "并发1 聚合 tok/s", "并发N 聚合 tok/s", "重叠因子", "每会话有效 tok/s", "失败", "结论"].map((h) =>
                  react.createElement("th", { key: h, style: th }, h)))),
              react.createElement("tbody", {}, conc.map((x) =>
                react.createElement("tr", { key: x.backend + x.model },
                  react.createElement("td", { style: td }, x.backend + " · " + x.model),
                  react.createElement("td", { style: td }, x.n1_agg),
                  react.createElement("td", { style: td }, x.nN + " → " + x.nN_agg),
                  react.createElement("td", { style: td }, x.overlap),
                  react.createElement("td", { style: td, color: (x.perSessionTokPerSec || 0) < 25 ? "#b02020" : "#1c7a43" }, x.perSessionTokPerSec),
                  react.createElement("td", { style: td }, x.failures),
                  react.createElement("td", { style: td, color: x.verdict === "parallel" ? "#1c7a43" : "#b02020" },
                    x.verdict === "parallel" ? "真并行（容量被分摊）" : "串行排队")))))) ) : null,

        budget && budget.instances && budget.instances.length ? react.createElement("div", { style: { marginTop: "12px" } },
          react.createElement("h3", { style: { fontSize: "13px", margin: "0 0 6px" } }, "并发预算（近 30 分钟活跃会话 / 实测天花板）"),
          react.createElement("div", { style: scroll },
            react.createElement("table", { style: { width: "100%", borderCollapse: "collapse" } },
              react.createElement("thead", {}, react.createElement("tr", {},
                ["后端实例", "活跃会话", "实测天花板 tok/s", "每会话有效 tok/s", "天花板来源"].map((h) =>
                  react.createElement("th", { key: h, style: th }, h)))),
              react.createElement("tbody", {}, budget.instances.map((x) =>
                react.createElement("tr", { key: x.backend + x.model },
                  react.createElement("td", { style: td }, x.backend + " · " + x.model),
                  react.createElement("td", { style: td }, x.activeSessions),
                  react.createElement("td", { style: td }, x.measuredCeilingTokPerSec != null ? x.measuredCeilingTokPerSec : "—"),
                  react.createElement("td", { style: td, color: (x.effectiveTokPerSec || 0) < 25 ? "#b02020" : "#1c7a43" }, x.effectiveTokPerSec != null ? x.effectiveTokPerSec : "—"),
                  react.createElement("td", { style: td }, x.ceilingSource)))))),
          react.createElement("div", { style: { color: "#667", fontSize: "11px", marginTop: "6px" } },
            "N_max = floor(实测天花板 / 每会话下限)。每会话下限是 VP 裁决项，本面板不自行设定。")) : null,

        res && res.gpu ? react.createElement("div", { style: { marginTop: "12px" } },
          react.createElement("h3", { style: { fontSize: "13px", margin: "0 0 6px" } }, "本机资源与互斥规则"),
          react.createElement("div", { style: { display: "flex", gap: "10px", flexWrap: "wrap", fontSize: "12px" } },
            react.createElement("span", {}, "GPU 已用 " + res.gpu.usedMiB + " / " + res.gpu.totalMiB + " MiB（free " + res.gpu.freeMiB + "）"),
            react.createElement("span", {}, "MemAvailable " + (res.mem.MemAvailable || 0) + " MiB"),
            (res.processes || []).map((p) => react.createElement("span", { key: p.pid }, p.name + " RSS " + p.rssMiB + " MiB"))),
          react.createElement("div", { style: { color: "#667", fontSize: "11px", marginTop: "6px" } },
            res.rule ? res.rule.decision + " · 裁决人 " + res.rule.decidedBy + " · " + res.rule.evidence
              + " · 默认并发：strata " + res.rule.defaultConcurrency.strata + "，ollama-27b " + res.rule.defaultConcurrency["ollama-27b"] : "")) : null);
    }

    /* ---------- ①b 父会话头部：列出所有子代理的后端 ---------- */
    function RouteChildrenAction({ sessionId }) {
      const [rows, setRows] = useState([]);
      const [open, setOpen] = useState(false);
      const want = String(sessionId || "").replace(/^session-/, "");
      useEffect(() => {
        let alive = true;
        async function load() {
          try {
            const r = await fetch(API, { cache: "no-store" });
            if (!r.ok) throw new Error("HTTP " + r.status);
            const data = await r.json();
            if (alive) setRows(data || []);
          } catch (e) { if (alive) setRows([]); }
        }
        load();
        const iv = setInterval(load, 15000);
        return () => { alive = false; clearInterval(iv); };
      }, [sessionId]);
      const kids = rows.filter((r) => r.parent === want && r.isSubagent);
      if (!kids.length) return null;
      return react.createElement("div", { style: { display: "flex", gap: "6px", alignItems: "center" } },
        react.createElement("button", {
          onClick: () => setOpen((v) => !v),
          style: { fontSize: "11px", padding: "4px 8px", border: "1px solid #d8e2ee", borderRadius: "6px", background: open ? "#eef6ff" : "#f4f7fb", color: "#445" }
        }, "子代理后端 " + kids.length + (open ? " ▾" : " ▸")),
        open ? react.createElement("div", {
          style: { fontSize: "11px", color: "#445", background: "#fff", border: "1px solid #d8e2ee", borderRadius: "6px", padding: "6px 8px", maxWidth: "420px" }
        }, kids.map((k) => react.createElement("div", { key: k.sessionId, style: { margin: "2px 0" } },
          (k.label || k.sessionId.slice(0, 12)) + " → " + (k.provider || "—") + " · " + (k.model || "—") + " · " + fmt(k.contextWindow) + " ctx · " + fmt(k.maxTokens) + " out · " + (k.requests || 0) + " req · 运行 " + (k.lastActivity ? timeAgo(k.lastActivity) : "—")))) : null);
    }

    /* ---------- ①c 子代理面板内：composer 链上的路由条 ---------- */
    function RouteStrip({ matched }) {
      const sid = matched && matched.sessionId;
      const [info, setInfo] = useState(null);
      useEffect(() => {
        if (!sid) return;
        let alive = true;
        async function load() {
          try {
            const r = await fetch(API, { cache: "no-store" });
            if (!r.ok) throw new Error("HTTP " + r.status);
            const data = await r.json();
            const row = (data || []).find((x) => x.sessionId === sid);
            if (alive) setInfo(row || null);
          } catch (e) { if (alive) setInfo(null); }
        }
        load();
        const iv = setInterval(load, 15000);
        return () => { alive = false; clearInterval(iv); };
      }, [sid]);
      return react.createElement("div", {
        style: {
          font: "11px/18px system-ui",
          color: "#445",
          background: "#f6f8fb",
          border: "1px solid #d8e2ee",
          borderRadius: "6px",
          padding: "6px 10px",
          margin: "0 16px 8px"
        }
      },
        react.createElement("strong", { style: { color: "#223" } }, "后端路由"),
        "  ",
        info ? routeText(info) : "未采集（会话未活跃且磁盘回种失败）",
        info && info.contextInUse ? "  · 上下文占用 " + fmt(info.contextInUse) : "",
        info && info.lastActivity ? "  · 运行 " + timeAgo(info.lastActivity) : "",
        info && info.parent ? "  · 主会话 " + info.parent.slice(0, 12) : "");
    }

    function apply(ctx) {
      ctx.locale.bind(NS);
      ctx.slots.inject("conversation.session.header.actions", () => ctx.slots.register({
        name: "conversation.session.header.actions",
        id: "subagent-route-chip",
        order: 25,
        locale: NS
      }, RouteChip));
      ctx.slots.inject("conversation.session.header.actions", () => ctx.slots.register({
        name: "conversation.session.header.actions",
        id: "subagent-route-children",
        order: 26,
        locale: NS
      }, RouteChildrenAction));
      /* ①c 子代理面板内：conversation.composer 是 chain 槽，追加不替换 */
      ctx.slots.inject("conversation.composer", () => ctx.slots.register({
        name: "conversation.composer",
        id: "subagent-route-strip",
        order: -5,
        locale: NS,
        select: (owner) => (owner && owner.session && owner.session.subagent)
          ? { sessionId: String(owner.session.id || "").replace(/^session-/, "") }
          : null
      }, RouteStrip));
      /* 总裁 2026-11-15：删除侧栏 AGENT LIST（与资源看板重复）。
       * 不再注册 sidebar.panellist / main；RouteIcon/RoutePage 保留但未挂载，便于回滚。
       * 资源看板入口仍在 vcompany-dashboards（id=vcompany-resourceboard）。 */
    }

    const inject = ["slots", "locale"];
    exports.NS = NS;
    exports.PANEL_ID = PANEL_ID;
    exports.apply = apply;
    exports.inject = inject;
    return module.exports;
  }
});
