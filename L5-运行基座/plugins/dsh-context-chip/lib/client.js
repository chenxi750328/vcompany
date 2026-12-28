window.__ModuleLoader__.load({
	id: "@vcompany/dsh-context-chip",
	factory: (require) => {
		var module = { exports: {} };
		var exports = module.exports;
		Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
		let react = require("react");
		let jsx = require("react/jsx-runtime").jsx;
		let jsxs = require("react/jsx-runtime").jsxs;

		const { useState, useEffect } = react;
		const API = "http://127.0.0.1:8300/api/context";

		const ROWS = [
			{ key: "systemTokens", label: "系统提示词", color: "#9ca3af" },
			{ key: "toolsTokens", label: "工具定义", color: "#a78bfa" },
			{ key: "subagentTokens", label: "子代理定义", color: "#c084fc" },
			{ key: "rulesTokens", label: "规则", color: "#34d399" },
			{ key: "skillsTokens", label: "技能", color: "#fbbf24" },
			{ key: "messageTokens", label: "对话消息", color: "#60a5fa" }
		];

		function fmt(n) {
			if (n === undefined || n === null || isNaN(n)) return "—";
			if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
			if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
			return String(Math.round(n));
		}

		const CSS = `
.cchip-root{position:relative;display:inline-flex;align-items:center}
.cchip-btn{display:inline-flex;align-items:center;gap:6px;height:28px;padding:0 8px;border-radius:6px;
  border:.5px solid var(--dsw-alias-border-l3);background:transparent;color:var(--dsw-alias-label-secondary);
  font-size:12px;cursor:pointer}
.cchip-btn:hover{background:var(--dsw-alias-interactive-bg-hover)}
.cchip-dot{width:6px;height:6px;border-radius:50%;background:var(--dsw-alias-state-business-primary)}
.cchip-pop{position:absolute;bottom:36px;right:0;z-index:60;width:300px;padding:12px 14px;border-radius:12px;
  border:.5px solid var(--dsw-alias-border-l3);background:var(--dsw-alias-bg-base);
  box-shadow:0 8px 28px rgba(0,0,0,.18);font-size:12px}
.cchip-head{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:8px}
.cchip-title{font-size:13px;font-weight:500;color:var(--dsw-alias-label-primary)}
.cchip-sub{color:var(--dsw-alias-label-tertiary)}
.cchip-bar{display:flex;height:6px;border-radius:3px;overflow:hidden;background:var(--dsw-alias-fill-l2);margin-bottom:10px}
.cchip-row{display:flex;align-items:center;gap:8px;padding:2px 0}
.cchip-sw{width:10px;height:10px;border-radius:2px;flex:none}
.cchip-label{flex:1;color:var(--dsw-alias-label-secondary)}
.cchip-val{color:var(--dsw-alias-label-primary);font-variant-numeric:tabular-nums}
.cchip-tip{margin-top:8px;color:var(--dsw-alias-label-tertiary);font-size:11px;line-height:1.4}
`;

		function ContextChip(props) {
			const [open, setOpen] = useState(false);
			const [data, setData] = useState(null);
			const [err, setErr] = useState(null);
			const useSession = props && props.useSession;

			// 当前会话 id：尝试从会话 store 里取；取不到就退化为"全部会话合计"
			let sid = null;
			try {
				if (typeof useSession === "function") {
					sid = useSession((s) => (s && (s.sessionId || (s.session && s.session.id))) || null);
				}
			} catch (e) {
				sid = null;
			}

			useEffect(() => {
				if (!open) return undefined;
				let alive = true;
				const url = sid ? `${API}?session=${encodeURIComponent(sid)}` : API;
				fetch(url)
					.then((r) => r.json())
					.then((j) => {
						if (!alive) return;
						const list = (j && j.sessions) || [];
						const row = sid
							? list.find((x) => x.session === sid) || list[0]
							: list.slice().sort((a, b) => (b.prompt_tokens || 0) - (a.prompt_tokens || 0))[0];
						setData(row || null);
						setErr(null);
					})
					.catch((e) => alive && setErr(String(e)));
				return () => { alive = false; };
			}, [open, sid]);

			const total = data
				? (data.system || 0) + (data.tools || 0) + (data.subagent || 0) + (data.rules || 0) + (data.skills || 0) + (data.conversation || 0)
				: 0;
			const values = data
				? {
					systemTokens: data.system,
					toolsTokens: data.tools,
					subagentTokens: data.subagent,
					rulesTokens: data.rules,
					skillsTokens: data.skills,
					messageTokens: data.conversation
				}
				: {};

			const label = data ? `上下文 ${fmt(total)}` : "上下文";

			return jsx("span", { className: "cchip-root", children: [
				jsx("button", {
					key: "btn",
					type: "button",
					className: "cchip-btn",
					onClick: () => setOpen(!open),
					children: [jsx("span", { key: "d", className: "cchip-dot" }), label]
				}),
				open ? jsx("div", { key: "pop", className: "cchip-pop", children: [
					jsx("div", { key: "h", className: "cchip-head", children: [
						jsx("span", { key: "t", className: "cchip-title", children: data ? (data.name || data.session || "") : "上下文构成" }),
						jsx("span", { key: "s", className: "cchip-sub", children: err ? "取数失败" : fmt(total) })
					] }),
					jsx("div", { key: "bar", className: "cchip-bar", children: ROWS.map((r) => {
						const v = values[r.key] || 0;
						const w = total ? (v / total) * 100 : 0;
						return jsx("div", { key: r.key, style: { width: w + "%", background: r.color }, title: `${r.label} ${fmt(v)}` });
					}) }),
					ROWS.map((r) => jsx("div", { key: r.key, className: "cchip-row", children: [
						jsx("span", { key: "sw", className: "cchip-sw", style: { background: r.color } }),
						jsx("span", { key: "l", className: "cchip-label", children: r.label }),
						jsx("span", { key: "v", className: "cchip-val", children: fmt(values[r.key] || 0) })
					] })),
					jsx("div", { key: "tip", className: "cchip-tip", children: err
						? "接口不可达：" + err
						: "数据来自 reports/context-stats.jsonl（每 15 分钟采集）；技能目录若未单独标注则计入对话消息" })
				] }) : null
			] });
		}


		// ───────── 输出 token 上限提示：按「为什么撞 cap」给不同文案（VP 2026-11-22 09:5x 批）─────────
		// 背景：pi-ai 的 isContextOverflow Case 3 判据是 usage.output === 0，而实测失败回合是 1 个 token，
		// 于是「上下文满」被当成「答案太长」，界面劝人点「继续」（对上下文满无效，因为模型一开始推理就被截断）。
		// 分类数据来自 tools/fake-busy-patrol.py 每 15 分钟写的 reports/turn-classify.json，
		// 本插件只读 /api/turn-classify，**不在浏览器里解压会话日志**。
		const TURNCAP_API = "http://127.0.0.1:8300/api/turn-classify";
		const turnCapCache = { sessionId: null, promise: null };

		function fetchTurnClassify(sessionId) {
			if (!sessionId) return Promise.resolve(null);
			if (turnCapCache.sessionId === sessionId && turnCapCache.promise) return turnCapCache.promise;
			const p = fetch(TURNCAP_API)
				.then((r) => r.json())
				.then((j) => (j && j.sessions && j.sessions[sessionId] && j.sessions[sessionId].turns) || {})
				.catch(() => null);
			turnCapCache.sessionId = sessionId;
			turnCapCache.promise = p;
			return p;
		}

		// 文案：context_full 时**不得**出现"继续"字样（那对上下文满是错误建议）
		const CAP_TEXT = {
			title: "已达到输出 token 上限",
			contextFull: "本轮在开始输出前就被截断：上下文已满（输入已贴近窗口上限），接着输出不会再产生新内容。请开新会话或做会话割接，把在场工作接过去；本会话里已有的结论仍可查阅。",
			maxTokens: "回答被截断，已有输出保留在对话中。发送“继续”可让模型接着输出。",
			unknown: "回答被截断，已有输出保留在对话中。发送“继续”可让模型接着输出。"
		};

		/** 纯函数：分类 → 文案（便于桩冒烟逐条断言，不依赖 React 渲染） */
		function capNoticeText(kind) {
			if (kind === "context_full") return CAP_TEXT.contextFull;
			if (kind === "max_tokens") return CAP_TEXT.maxTokens;
			return CAP_TEXT.unknown;
		}
		/** 纯函数：从分类表里取某个回合的分类（取不到返回 null） */
		function turnCapKind(turns, turn) {
			if (!turns || turn === null || turn === undefined) return null;
			const k = turns[String(turn)];
			return k === "context_full" || k === "max_tokens" ? k : null;
		}
		function TurnCapNotice(props) {
			const sessionId = props && props.sessionId;
			const node = props && props.node;
			const turn = node && node.location && node.location.turn && node.location.turn.turn !== undefined
				? String(node.location.turn.turn)
				: (node && node.data && node.data.turn !== undefined ? String(node.data.turn) : null);
			const [turns, setTurns] = useState(null);
			useEffect(() => {
				let alive = true;
				if (!sessionId) return undefined;
				fetchTurnClassify(sessionId).then((m) => { if (alive) setTurns(m); });
				return () => { alive = false; };
			}, [sessionId]);
			const kind = turnCapKind(turns, turn);
			const body = capNoticeText(kind);
			const color = kind === "context_full" ? "#b91c1c" : "#b45309";
			return jsxs("div", {
				style: { display: "flex", gap: "8px", alignItems: "flex-start", fontSize: "13px", lineHeight: "20px",
					padding: "6px 2px", borderTop: "0.5px solid rgba(0,0,0,.08)" },
				"data-turn-cap-kind": kind || "unknown",
				children: [
					jsx("span", { style: { color: color, fontWeight: 600, flex: "none" }, children: "⚠" }),
					jsxs("div", { style: { minWidth: 0 }, children: [
						jsx("div", { style: { fontWeight: 600, color: color }, children: CAP_TEXT.title }),
						jsx("div", { style: { color: "var(--dsw-alias-label-secondary)" }, children: body })
					] })
				]
			});
		}

		// 必备：声明宿主服务，缺了 apply 里 ctx.slots 为 undefined（2026-10-26 事故）
		const inject = ["slots"];
		exports.inject = inject;
		exports.__panels = { ContextChip, TurnCapNotice, capNoticeText, turnCapKind };

		exports.apply = function (ctx) {
			const style = document.createElement("style");
			style.setAttribute("data-context-chip", "1");
			style.textContent = CSS;
			document.head.appendChild(style);

			// 影子注册：priority -1 覆盖宿主对 turn-max-tokens 的渲染（slots：同 key 下最低优先级渲染）
			try {
				ctx.slots.inject("conversation.chat.node", function () {
					return ctx.slots.register(
						{ name: "conversation.chat.node", key: "turn-max-tokens", priority: -1, locale: "vcompany.contextchip" },
						TurnCapNotice
					);
				});
			} catch (e) {
				console.warn("context-chip: turn-max-tokens shadow registration failed", e);
			}

			ctx.slots.inject("conversation.input.right", function () {
				return ctx.slots.register(
					{ name: "conversation.input.right", id: "CTXCHIP", order: 40, locale: "vcompany.contextchip" },
					ContextChip
				);
			});
		};

		return module.exports;
	}
});
