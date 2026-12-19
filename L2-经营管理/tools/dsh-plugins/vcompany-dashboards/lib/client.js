window.__ModuleLoader__.load({
	id: "@deepseek-ai/vcompany-dashboards",
	factory: (require) => {
		var module = { exports: {} };
		var exports = module.exports;
		Object.defineProperty(exports, Symbol.toStringTag, { value: "Module" });
		let react_jsx_runtime = require("react/jsx-runtime");
		let react = require("react");
		let prim = require("@deepseek-ai/dsh-client-ui-primitives");
		let layout = require("@deepseek-ai/dsh-client-ui-layout");

		const { useState, useEffect, useCallback } = react;
		const { jsx, jsxs } = react_jsx_runtime;

		const API_BASE = "http://127.0.0.1:8300";

		// TSK-DEL-0387：/api/identity 必须带总裁令牌（与 8300 写型鉴权同一凭据）。
		// 只从 localStorage['cog_token'] 读；不打印、不写日志、不进 URL。
		const cogAuthHeaders = function() {
			try {
				var t = (typeof window !== "undefined" && window.localStorage)
					? window.localStorage.getItem("cog_token") : "";
				return t ? { "X-Cog-Token": t } : {};
			} catch (e) { return {}; }
		};
		// TSK-DEC-0401 配套（2026-11-21）：总裁身份自助激活。
		// 由来：president 只来自 X-Cog-Token，而 token 从来没进过总裁浏览器 localStorage
		// ⇒ 工作台永远渲染「仅总裁可裁决（只读）」= 机制纸面通过、总裁手里不能用。
		// 这里向本机 8300 领取凭据（服务端只认 Origin=本机 DSH GUI），写进 localStorage 后重载。
		const activatePresident = function(cb) {
			fetch(API_BASE + "/api/cog-token", { method: "POST" })
				.then(function(r) { return r.json().then(function(d) { return { s: r.status, d: d }; }); })
				.then(function(x) {
					if (x.s === 200 && x.d && x.d.token) {
						try { window.localStorage.setItem("cog_token", x.d.token); } catch (e) {}
						if (cb) cb(true, null);
						return;
					}
					if (cb) cb(false, (x.d && x.d.error && x.d.error.message) || ("HTTP " + x.s));
				})
				.catch(function(e) { if (cb) cb(false, String(e)); });
		};
		const NS = "vcompany.dashboards";
		const EMDASH = "—";
		const BY = "看板";  // 操作署名（看板入口）

		// ─── CSS ──────────────────────────────────────────────────
		const css = ".vc-root{width:100%;height:100%;min-height:0;color:var(--dsw-alias-label-primary);background:var(--dsw-alias-bg-base);font-size:14px;line-height:1.6;display:flex;flex-direction:column;overflow:hidden}"
			+ ".vc-header{flex:none;justify-content:space-between;align-items:center;gap:16px;padding:24px 32px 12px;display:flex}"
			+ ".vc-header h1{flex:1;min-width:0;margin:0;font-size:20px;font-weight:500;line-height:28px}"
			+ ".vc-count{color:var(--dsw-alias-label-tertiary);font-size:13px}"
			+ ".vc-body{flex:1;min-height:0;overflow:auto;padding:0 32px 32px}"
			+ ".vc-card{border:.5px solid var(--dsw-alias-border-l3);border-radius:12px;margin-bottom:8px;padding:12px 16px}"
			+ ".vc-card:hover{background:var(--dsw-alias-interactive-bg-hover)}"
			+ ".vc-card-title{font-weight:500;line-height:22px;margin-bottom:8px}"
			+ ".vc-card-meta{color:var(--dsw-alias-label-tertiary);margin-top:4px;font-size:12px;line-height:18px;display:flex;flex-wrap:wrap;gap:4px 12px}"
			+ ".vc-badge{border-radius:4px;padding:1px 6px;font-size:11px;line-height:16px}"
			+ ".vc-badge-open{background:var(--dsw-alias-fill-l2);color:var(--dsw-alias-label-secondary)}"
			+ ".vc-badge-block{background:color-mix(in srgb, var(--dsw-alias-state-error-primary) 12%, transparent);color:var(--dsw-alias-state-error-primary)}"
			+ ".vc-badge-active{background:color-mix(in srgb, var(--dsw-alias-state-business-primary) 12%, transparent);color:var(--dsw-alias-state-business-primary)}"
			+ ".vc-section{margin-top:20px}"
			+ ".vc-section h2{margin:0 0 8px;font-size:15px;font-weight:500}"
			+ ".vc-empty{text-align:center;color:var(--dsw-alias-label-tertiary);padding:48px 20px;font-size:14px}"
			+ ".vc-loading{text-align:center;color:var(--dsw-alias-label-tertiary);padding:48px;font-size:14px}"
			+ ".vc-error{background:color-mix(in srgb, var(--dsw-alias-state-error-primary) 8%, transparent);border-radius:10px;color:var(--dsw-alias-label-primary);padding:12px 16px;font-size:13px;margin-bottom:16px}"
			+ ".vc-owner{color:var(--dsw-alias-label-secondary);font-size:12px}"
			+ ".vc-risk{color:var(--dsw-alias-state-error-primary);font-size:12px;font-weight:500}"
			+ ".vc-progress{height:4px;border-radius:2px;background:var(--dsw-alias-fill-l2);margin-top:8px;overflow:hidden}"
			+ ".vc-progress-bar{height:100%;border-radius:2px;background:var(--dsw-alias-state-business-primary);transition:width .3s}"
			// 规则页（2026-11-22 总裁：颜色和排版人眼看不清 ⇒ 全部改用宿主主题变量 + 提字号/行距/对比）
			+ ".vc-rl-list{display:flex;flex-direction:column;gap:10px}"
			+ ".vc-rl-row{border:.5px solid var(--dsw-alias-border-l3);border-radius:12px;padding:14px 16px;background:var(--dsw-alias-bg-base)}"
			+ ".vc-rl-row:hover{background:var(--dsw-alias-interactive-bg-hover)}"
			+ ".vc-rl-head{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;font-size:13px;color:var(--dsw-alias-label-secondary)}"
			+ ".vc-rl-id{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:13.5px;font-weight:600;color:var(--dsw-alias-label-primary);letter-spacing:.02em}"
			+ ".vc-rl-pill{display:inline-flex;align-items:center;border-radius:999px;padding:2px 10px;font-size:12px;font-weight:600;line-height:18px;white-space:nowrap}"
			+ ".vc-rl-pill-ok{background:#15803d;color:#fff}"
			+ ".vc-rl-pill-pending{background:#b45309;color:#fff}"
			+ ".vc-rl-pill-rej{background:#b91c1c;color:#fff}"
			+ ".vc-rl-pill-off{background:var(--dsw-alias-fill-l2);color:var(--dsw-alias-label-secondary)}"
			+ ".vc-rl-meta{font-size:12.5px;color:var(--dsw-alias-label-tertiary);font-variant-numeric:tabular-nums}"
			+ ".vc-rl-sep{color:var(--dsw-alias-label-dimmed)}"
			+ ".vc-rl-text{margin-top:10px;font-size:15px;line-height:1.8;color:var(--dsw-alias-label-primary);max-width:76ch;letter-spacing:.01em;word-break:break-word}"
			+ ".vc-rl-sub{color:var(--dsw-alias-label-tertiary);font-size:12.5px;line-height:18px;margin-top:4px}"
			+ ".vc-rl-kind{border-radius:4px;padding:1px 6px;font-size:11.5px;line-height:17px;font-weight:600;white-space:nowrap}"
			+ ".vc-rl-kind-must{background:color-mix(in srgb,var(--dsw-alias-state-business-primary) 16%,transparent);color:color-mix(in srgb,var(--dsw-alias-state-business-primary) 35%,var(--dsw-alias-label-primary))}"
			+ ".vc-rl-kind-forbid{background:color-mix(in srgb,var(--dsw-alias-state-error-primary) 14%,transparent);color:color-mix(in srgb,var(--dsw-alias-state-error-primary) 40%,var(--dsw-alias-label-primary))}"
			+ ".vc-rl-kind-fact{background:var(--dsw-alias-fill-l2);color:var(--dsw-alias-label-secondary)}"
			+ ".vc-rl-actions{display:flex;gap:8px;margin-left:auto}"
			+ ".vc-rl-btn{border-radius:8px;padding:3px 14px;font-size:13px;cursor:pointer;border:.5px solid var(--dsw-alias-border-l3);background:transparent;color:var(--dsw-alias-label-primary);line-height:20px}"
			+ ".vc-rl-btn:hover{background:var(--dsw-alias-interactive-bg-hover)}"
			+ ".vc-rl-btn-ok{border-color:transparent;background:var(--dsw-alias-state-success-primary);color:var(--dsw-alias-bg-base);font-weight:600}"
			+ ".vc-rl-btn-danger{border-color:transparent;background:var(--dsw-alias-state-error-primary);color:var(--dsw-alias-bg-base);font-weight:600}"
			+ ".vc-rl-input{flex:1;padding:6px 10px;font-size:13px;border-radius:8px;border:.5px solid var(--dsw-alias-border-l3);background:var(--dsw-alias-bg-base);color:var(--dsw-alias-label-primary)}"
			// 3 TAB
			+ ".vc-tabs{flex:none;display:flex;gap:4px;padding:0 32px 12px}"
			+ ".vc-tab{border:.5px solid var(--dsw-alias-border-l3);border-radius:8px;background:transparent;color:var(--dsw-alias-label-secondary);cursor:pointer;font:inherit;font-size:13px;line-height:20px;padding:4px 14px}"
			+ ".vc-tab:hover{background:var(--dsw-alias-interactive-bg-hover)}"
			+ ".vc-tab-active{border-color:var(--dsw-alias-state-business-primary);background:color-mix(in srgb, var(--dsw-alias-state-business-primary) 12%, transparent);color:var(--dsw-alias-state-business-primary);font-weight:500}"
			// 表单行
			+ ".vc-form-row{display:flex;gap:8px;padding:1px 0}"
			+ ".vc-form-label{width:72px;flex:none;color:var(--dsw-alias-label-tertiary);font-size:12px;line-height:20px}"
			+ ".vc-form-value{flex:1;min-width:0;font-size:12px;line-height:20px;color:var(--dsw-alias-label-primary);word-break:break-all}"
			// 流程规范维度（WO-DEV-DASH-PROC-01）：8 规则 × 2 层
			+ ".vc-rule-grid{margin-top:4px;display:flex;flex-direction:column;gap:2px}"
			+ ".vc-rule-line{display:flex;flex-wrap:wrap;gap:4px 10px;font-size:12px;line-height:18px;color:var(--dsw-alias-label-secondary)}"
			+ ".vc-rule-line .vc-rule-id{color:var(--dsw-alias-label-primary);font-weight:500}"
			+ ".vc-rule-gap{color:var(--dsw-alias-state-error-primary)}"
			+ ".vc-sub{font-size:12px;line-height:18px;color:var(--dsw-alias-label-tertiary);word-break:break-all}"
			+ ".vc-milestone{font-size:12px;line-height:18px;color:var(--dsw-alias-label-secondary)}"
			// 操作（WO-TASKBOARD-CRUD-IPD）
			+ ".vc-tabbar{flex:none;display:flex;align-items:center;gap:8px;padding:0 32px 12px}"
			+ ".vc-tabs{flex:1;display:flex;gap:4px}"
			+ ".vc-btn{border:.5px solid var(--dsw-alias-border-l3);border-radius:8px;background:transparent;color:var(--dsw-alias-label-primary);cursor:pointer;font:inherit;font-size:12px;line-height:18px;padding:2px 10px}"
			+ ".vc-btn:hover{background:var(--dsw-alias-interactive-bg-hover)}"
			+ ".vc-btn-primary{border-color:var(--dsw-alias-state-business-primary);color:var(--dsw-alias-state-business-primary)}"
			+ ".vc-btn-danger{color:var(--dsw-alias-state-error-primary)}"
			+ ".vc-actions{display:flex;gap:8px;margin-top:8px}"
			+ ".vc-input{border:.5px solid var(--dsw-alias-border-l3);border-radius:8px;background:var(--dsw-alias-bg-base);color:var(--dsw-alias-label-primary);font:inherit;font-size:12px;line-height:20px;padding:2px 8px;flex:1;min-width:0}"
			+ ".vc-form-box{border:.5px dashed var(--dsw-alias-border-l3);border-radius:10px;padding:12px 16px;margin:0 32px 12px;display:flex;flex-direction:column;gap:6px}"
			+ ".vc-form-note{color:var(--dsw-alias-state-business-primary);font-size:12px}"
			+ ".vc-msg{color:var(--dsw-alias-state-error-primary);font-size:12px;margin:0 32px 8px}"
			+ ".vc-table{width:100%;border-collapse:collapse;font-size:12px;margin-top:8px}"
			+ ".vc-table th,.vc-table td{border-bottom:.5px solid var(--dsw-alias-border-l3);padding:6px 8px;text-align:left;vertical-align:top}"
			+ ".vc-table th{color:var(--dsw-alias-label-secondary);font-weight:500;white-space:nowrap}"
			+ ".vc-table td{max-width:280px}";

		if (typeof document !== "undefined" && !document.querySelector('style[data-vc-dash]')) {
			var s = document.createElement("style");
			s.dataset.vcDash = "1";
			s.textContent = css;
			document.head.appendChild(s);
		}

		// ─── Hook: fetch data with auto-refresh ───────────────────
		function useDashboardData(path) {
			const [data, setData] = useState(null);
			const [error, setError] = useState(null);
			const [loading, setLoading] = useState(true);

			const load = useCallback(() => {
				setLoading(true);
				fetch(API_BASE + path)
					.then(function(r) { if (!r.ok) throw new Error(r.status + " " + r.statusText); return r.json(); })
					.then(function(d) { setData(d); setError(null); })
					.catch(function(e) { setError(e.message); })
					.finally(function() { setLoading(false); });
			}, [path]);

			useEffect(function() {
				load();
				var iv = setInterval(load, 30000);
				return function() { clearInterval(iv); };
			}, [load]);

			return { data: data, error: error, loading: loading, reload: load };
		}

		// ─── 表单行组件：标签: 值（缺省 —） ───────────────────────
		// value 可为字符串/数字，也可由调用方传 children（如状态徽标）
		function FormRow(props) {
			var v = props.value;
			var shown = (v !== undefined && v !== null && String(v).trim() !== "") ? String(v) : EMDASH;
			// 防 React #62：children 若是普通对象/数组（非 React element）则降级为字符串
			var kid = props.children;
			if (kid !== undefined && kid !== null && typeof kid === "object" && !kid.$$typeof && !Array.isArray(kid)) {
				kid = String(kid);
			}
			return jsxs("div", { className: "vc-form-row", children: [
				jsx("div", { className: "vc-form-label", children: props.label }),
				jsx("div", { className: "vc-form-value", children: kid !== undefined ? kid : shown })
			]});
		}

		function statusBadge(status) {
			var st = String(status || "").toLowerCase();
			var cls = "vc-badge-open";
			if (st === "blocked" || st === "fail" || st === "failed" || st === "rejected" || st === "canceled") cls = "vc-badge-block";
			else if (st === "active" || st === "done" || st === "closed" || st === "in_progress" || st === "running"
				|| st === "delivered" || st === "accepted") cls = "vc-badge-active";
			return jsx("span", { className: "vc-badge " + cls, children: status || EMDASH });
		}

		// ─── 看板操作 API（WO-TASKBOARD-CRUD-IPD）──────────────
		// 用 XHR 而非 fetch：宿主对 window.fetch 有包装，跨端口 POST 会被静默吞掉（实测）
		function boardCall(method, path, body, onDone, onErr) {
			function fail(msg) { onErr(String(msg)); }
			try {
				var xhr = new XMLHttpRequest();
				xhr.open(method, API_BASE + path, true);
				xhr.setRequestHeader("Content-Type", "application/json");
				xhr.timeout = 30000;
				xhr.onload = function() {
					var j = {};
					try { j = JSON.parse(xhr.responseText || "{}"); } catch (e) {}
					if (xhr.status >= 200 && xhr.status < 300 && j.ok !== false) { onDone(j); }
					else { fail(j.error || ("HTTP " + xhr.status)); }
				};
				xhr.onerror = function() { fail("网络错误（8300 不可达或被拦截）"); };
				xhr.ontimeout = function() { fail("超时"); };
				xhr.send(body ? JSON.stringify(body) : null);
			} catch (e) { fail(e && e.message ? e.message : e); }
		}

		// 上游行 → ref（看板原生条目不需要 ref）
		function refOf(t) {
			return (t && t.source && t.source !== "board") ? { source: t.source, key: t.id } : null;
		}

		// ─── 流程规范维度（WO-DEV-DASH-PROC-01）──────────────────
		// 数据来自 /api/statusboard：projects[].governance / data.governance.rules[8×2] /
		// .ipd_compliance / .violations + governance.recent_violations
		// 签字缺口来自既有端点 /api/summary：gates_live.fail_list（closes/annotations 台账）+ docs[].signed
		function ruleLayer(s) {
			var t = String(s || "?");
			return { text: t, gap: /部分|待|缺|未|无/.test(t) };
		}

		function governanceCell(g, rules) {
			if (!g && !rules) return undefined;
			var fail = (g && g.fail) || 0;
			var total = (g && g.rules_total) || (rules ? rules.length : 0);
			var head = "PASS " + ((g && g.pass) || 0) + " / FAIL " + fail
				+ "（共 " + total + " 条规则）"
				+ (fail > 0 && (g.fail_rules || []).length ? " · " + g.fail_rules.join("、") : "")
				+ (g && g.scope === "global" ? " · 全局口径" : "");
			var headEl = jsx("span", { className: fail > 0 ? "vc-risk" : "", children: head });
			if (!rules || !rules.length) return headEl;
			var failed = (g && g.fail_rules) || [];
			var lines = rules.map(function(r) {
				var p = ruleLayer(r.prevention), d = ruleLayer(r.detection);
				var bad = p.gap || d.gap || failed.indexOf(r.id) >= 0;
				return jsxs("div", {
					key: "rule-" + r.id,
					className: "vc-rule-line" + (bad ? " vc-rule-gap" : ""),
					children: [
						jsx("span", { className: "vc-rule-id", children: r.id }),
						jsx("span", { children: r.name }),
						jsx("span", { children: "预防：" + p.text }),
						jsx("span", { children: "检测：" + d.text })
					]
				});
			});
			return jsxs("div", { children: [headEl, jsx("div", { className: "vc-rule-grid", children: lines })] });
		}

		function ipdCell(ic) {
			if (!ic) return undefined;
			if (!ic.status || ic.status === "未执行") return jsx("span", { children: "未执行（无该项目的检查记录）" });
			var bad = (ic.failed || 0) > 0;
			return jsx("span", {
				className: bad ? "vc-risk" : "vc-badge-active",
				children: ic.status + " · 未达标 " + (ic.failed || 0) + " 条"
					+ (ic.standards_total ? " / " + ic.standards_total + " 条标准" : "")
					+ ((ic.failed_ids || []).length ? " · " + ic.failed_ids.join("、") : "")
					+ (ic.checked_project ? " · " + ic.checked_project : "")
			});
		}

		function violationsCell(v, recent) {
			if (!v) return undefined;
			var n = (v.count_7d === undefined ? null : v.count_7d);
			if (n === null) return undefined;
			var by = v.by_rule_7d || {};
			var byTxt = Object.keys(by).map(function(k) { return k + " " + by[k]; }).join("、");
			var head = n + " 条" + (v.scope === "global" ? "（全局口径）" : "")
				+ (byTxt ? " · 按规则：" + byTxt : "");
			var items = (recent || []).slice(-3).reverse().map(function(x, i) {
				return jsx("div", {
					key: "v" + i, className: "vc-sub",
					children: "· " + (x.rule || "?") + " [" + (x.severity || "-") + "] "
						+ (x.ag || "") + "｜" + String(x.detail || "").slice(0, 80)
				});
			});
			return jsxs("div", { children: [
				jsx("span", { className: n > 0 ? "vc-risk" : "", children: head }),
				items.length ? jsx("div", { children: items }) : null
			]});
		}

		function signGapCell(sum) {
			if (!sum) return undefined;
			var live = sum.gates_live || {};
			var all = live.fail_list || [];
			var fails = all.filter(function(s) {
				return /签字缺口|RR-05|CLOSURE|ARCH-08/.test(String(s));
			});
			var unsigned = (sum.docs || []).filter(function(d) { return !d.signed; }).length;
			var head = "签字缺口 " + fails.length + " 项 · 未签篇目 " + unsigned + " 篇（closes/annotations 台账）";
			var items = fails.slice(0, 3).map(function(s, i) {
				return jsx("div", { key: "sg" + i, className: "vc-sub", children: "· " + String(s).slice(0, 110) });
			});
			return jsxs("div", { children: [
				jsx("span", { className: fails.length || unsigned ? "vc-risk" : "", children: head }),
				items.length ? jsx("div", { children: items }) : null
			]});
		}

		// 任务来源（WO-DEV-DASH-PROC-01）：/api/taskboard tasks[].source 四类
		function sourceCell(t) {
			var map = {
				"pending-rulings": "总裁待办台卡",
				"task-assignments": "派单台账",
				"closes": "闭环/重开台账",
				"board": "看板条目"
			};
			var s = map[t.source] || t.source || "";
			if (!s) return undefined;
			var extra = t.board_entry_id
				? "｜看板条目 " + t.board_entry_id + (t.board_op ? "（" + t.board_op + "）" : "")
				: "";
			var seqTxt = (t.seq === null || t.seq === undefined) ? "" : "｜seq " + t.seq;
			return s + extra + seqTxt;
		}

		// ─── Task Card（表单格式 + 行内操作）──────────────────────
		function TaskCard(props) {
			var t = props.t;
			var edit = props.edit, onEdit = props.onEdit, proc = props.proc, onProc = props.onProc;
			var onDelete = props.onDelete, onSaveEdit = props.onSaveEdit, onDoProc = props.onDoProc;
			var editing = !!edit && edit.id === t.id;
			var processing = !!proc && proc.id === t.id;
			// 非受控输入 + ref（同 addForm 原因）
			var refE = { title: react.useRef(null), owner: react.useRef(null), prio: react.useRef(null) };
			var refP = { status: react.useRef(null), note: react.useRef(null) };

			var rows = [];
			rows.push(jsx(FormRow, { key: "id", label: "编号", value: t.id }));
			rows.push(jsx(FormRow, { key: "src", label: "来源", value: sourceCell(t) }));
			rows.push(jsx(FormRow, { key: "title", label: "标题", value: t.title }));
			rows.push(jsx(FormRow, { key: "type", label: "类型", value: t.type }));
			rows.push(jsx(FormRow, { key: "status", label: "状态", children: statusBadge(t.status) }));
			rows.push(jsx(FormRow, { key: "owner", label: "负责人", value: t.owner }));
			rows.push(jsx(FormRow, { key: "assigned", label: "提出/分派", value: t.assigned_by }));
			rows.push(jsx(FormRow, { key: "doc", label: "关联文档", value: t.doc }));
			rows.push(jsx(FormRow, { key: "priority", label: "优先级", value: t.priority }));
			rows.push(jsx(FormRow, { key: "created", label: "创建时间", value: t.created_at }));
			rows.push(jsx(FormRow, { key: "risk", label: "风险", children: t.blocked_reason
				? jsx("span", { className: "vc-risk", children: "⚠ " + t.blocked_reason })
				: undefined }));
			rows.push(jsx(FormRow, { key: "plan", label: "进展", value: t.plan }));

			if (editing) {
				rows.push(jsxs("div", { key: "edit", className: "vc-form-box", children: [
					jsx("div", { className: "vc-form-note", children: "修改：" }),
					jsx("input", { className: "vc-input", ref: refE.title, defaultValue: t.title, placeholder: "标题" }),
					jsx("input", { className: "vc-input", ref: refE.owner, defaultValue: t.owner, placeholder: "负责人" }),
					jsxs("select", { className: "vc-input", ref: refE.prio, defaultValue: t.priority,
						children: [jsx("option", { value: "normal", children: "normal" }), jsx("option", { value: "high", children: "high" })] }),
					jsxs("div", { className: "vc-actions", children: [
						jsx("button", { className: "vc-btn vc-btn-primary", onClick: function() { onSaveEdit(t, {
							title: (refE.title.current && refE.title.current.value) || "",
							owner: (refE.owner.current && refE.owner.current.value) || "",
							priority: (refE.prio.current && refE.prio.current.value) || "normal"
						}); }, children: "保存" }),
						jsx("button", { className: "vc-btn", onClick: function() { onEdit(null); }, children: "取消" })
					]})
				]}));
			} else if (processing) {
				rows.push(jsxs("div", { key: "proc", className: "vc-form-box", children: [
					jsx("div", { className: "vc-form-note", children: "处理：" }),
					jsxs("select", { className: "vc-input", ref: refP.status, defaultValue: (String(t.status || "pending") === "in_progress" || String(t.status || "pending") === "done") ? t.status : "pending",
						children: [
							jsx("option", { value: "pending", children: "pending（待启动）" }),
							jsx("option", { value: "in_progress", children: "in_progress（进行中）" }),
							jsx("option", { value: "done", children: "done（完成）" })
						] }),
					jsx("input", { className: "vc-input", ref: refP.note, defaultValue: "", placeholder: "处理备注" }),
					jsxs("div", { className: "vc-actions", children: [
						jsx("button", { className: "vc-btn vc-btn-primary", onClick: function() { onDoProc(t, {
							status: (refP.status.current && refP.status.current.value) || "pending",
							note: (refP.note.current && refP.note.current.value) || ""
						}); }, children: "提交处理" }),
						jsx("button", { className: "vc-btn", onClick: function() { onProc(null); }, children: "取消" })
					]})
				]}));
			} else if (props.confirming && props.confirming.id === t.id) {
				rows.push(jsxs("div", { key: "confirm", className: "vc-form-box", children: [
					jsx("div", { className: "vc-form-note", children: "确认删除「" + (t.title || t.id) + "」？软删除：行保留在台账，视图隐藏。" }),
					jsxs("div", { className: "vc-actions", children: [
						jsx("button", { className: "vc-btn vc-btn-danger", onClick: function() { onDelete(t); }, children: "确认删除" }),
						jsx("button", { className: "vc-btn", onClick: function() { props.onConfirm(null); }, children: "取消" })
					]})
				]}));
			} else {
				rows.push(jsxs("div", { key: "acts", className: "vc-actions", children: [
					jsx("button", { className: "vc-btn", onClick: function() { onProc({ id: t.id, status: t.status, note: "" }); }, children: "处理" }),
					jsx("button", { className: "vc-btn", onClick: function() { onEdit({ id: t.id, title: t.title, owner: t.owner, priority: t.priority }); }, children: "修改" }),
					jsx("button", { className: "vc-btn vc-btn-danger", onClick: function() { props.onConfirm({ id: t.id }); }, children: "删除" })
				]}));
			}
			return jsx("div", { className: "vc-card", children: rows });
		}

		// ─── Panel 1: 事务看板（3 TAB + 表单）────────────────────
		const TASK_TABS = ["交付", "治理", "决策"];
		const TAB_CATEGORY = { "交付": "DEL", "治理": "GRV", "决策": "DEC" };

		function TaskBoard() {
			var hook = useDashboardData("/api/taskboard");
			var data = hook.data, error = hook.error, loading = hook.loading, reload = hook.reload;
			var tabState = useState("治理"); // 默认停在「治理」（含问题单）
			var tab = tabState[0], setTab = tabState[1];
			var addState = useState(false);
			var adding = addState[0], setAdding = addState[1];
			var formState = useState({ title: "", desc: "", owner: "", priority: "normal" });
			var form = formState[0], setForm = formState[1];
			var editState = useState(null);
			var edit = editState[0], setEdit = editState[1];
			var procState = useState(null);
			var proc = procState[0], setProc = procState[1];
			var msgState = useState("");
			var msg = msgState[0], setMsg = msgState[1];
			// 非受控输入 + ref（宿主 react 实现下 fill 不触发受控 onChange，用 ref 读值最稳）
			var refTitle = react.useRef(null), refDesc = react.useRef(null);
			var refOwner = react.useRef(null), refPrio = react.useRef(null);
			function readForm() {
				return {
					title: ((refTitle.current && refTitle.current.value) || "").trim(),
					desc: (refDesc.current && refDesc.current.value) || "",
					owner: (refOwner.current && refOwner.current.value) || "",
					priority: (refPrio.current && refPrio.current.value) || "normal"
				};
			}
			var confirmState = useState(null);
			var confirming = confirmState[0], setConfirming = confirmState[1];

			if (loading && !data) return jsx("div", { className: "vc-loading", children: "加载事务看板…" });
			if (error && !data) return jsxs("div", { className: "vc-root", children: [
				jsx("h1", { className: "vc-header", children: "事务看板" }),
				jsx("div", { className: "vc-error", children: "数据源不可达: " + error })
			]});

			var tasks = (data && data.tasks) || [];
			var counts = {};
			TASK_TABS.forEach(function(k) {
				counts[k] = tasks.filter(function(t) { return (t.category || "") === (TAB_CATEGORY[k] || k); }).length;
			});
			var current = tasks.filter(function(t) { return (t.category || "") === (TAB_CATEGORY[tab] || tab); });

			function submitAdd() {
				var f = readForm();
				if (!f.title) { setMsg("标题必填"); return; }
				boardCall("POST", "/api/board/entries", {
					category: tab, title: f.title, desc: f.desc, owner: f.owner,
					priority: f.priority, by: BY
				}, function(j) {
					setAdding(false);
					setMsg(j.or_id ? ("已新增需求 → OR=" + j.or_id + "，需求分析任务=" + (j.analysis_task_id || "—")) : "");
					reload();
				}, function(e) { setMsg("增加失败: " + e); });
			}
			function saveEdit(t, e) {
				boardCall("PUT", "/api/board/entries/" + encodeURIComponent(t.id), {
					title: e.title, owner: e.owner, priority: e.priority, by: BY,
					ref: refOf(t), category: t.category
				}, function() { setEdit(null); reload(); }, function(err) { setMsg("修改失败: " + err); });
			}
			function doProc(t, p) {
				boardCall("POST", "/api/board/entries/" + encodeURIComponent(t.id) + "/process", {
					status: p.status, note: p.note, by: BY, ref: refOf(t), category: t.category
				}, function() { setProc(null); reload(); }, function(err) { setMsg("处理失败: " + err); });
			}
			function doDelete(t) {
				boardCall("DELETE", "/api/board/entries/" + encodeURIComponent(t.id), {
					by: BY, ref: refOf(t), category: t.category
				}, function() { setConfirming(null); setMsg("已软删除（台账保留）"); reload(); }, function(err) { setMsg("删除失败: " + err); });
			}

			var tabButtons = TASK_TABS.map(function(k) {
				return jsx("button", {
					key: k,
					className: "vc-tab" + (k === tab ? " vc-tab-active" : ""),
					onClick: function() { setTab(k); },
					children: k + " (" + counts[k] + ")"
				});
			});
			// 2026-12-04 总裁：「事务看板的工作流 TAB 和 WORKFLOW 是不是重复的？」——是。
			//   两处都是同一个 8300/WORKFLOW.html 的 iframe；侧栏 WORKFLOW（order 4）那份带
			//   ?embed=1&dshurl= 与铺满高度，TAB 这份两者都缺（待裁项直达链接退化、下方留白）。
			//   总裁裁定：删 TAB，事务看板回到 交付/治理/决策；工作流只从侧栏进。

			var addForm = adding ? jsxs("div", { className: "vc-form-box", children: [
				jsx("div", { className: "vc-form-note", children: tab === "交付"
					? "新增需求将自动走 IPD：OR 登记 → 系统工程师需求分析 → 开发 → 测试 → VP 验收"
					: "新增" + tab }),
				jsx("input", { className: "vc-input", placeholder: "标题（必填）", ref: refTitle, defaultValue: "" }),
				jsx("input", { className: "vc-input", placeholder: "描述", ref: refDesc, defaultValue: "" }),
				jsx("input", { className: "vc-input", placeholder: "负责人", ref: refOwner, defaultValue: "" }),
				jsxs("select", { className: "vc-input", ref: refPrio, defaultValue: "normal",
					children: [jsx("option", { value: "normal", children: "normal" }), jsx("option", { value: "high", children: "high" })] }),
				jsxs("div", { className: "vc-actions", children: [
					jsx("button", { className: "vc-btn vc-btn-primary", onClick: submitAdd, children: "提交" }),
					jsx("button", { className: "vc-btn", onClick: function() { setAdding(false); }, children: "取消" })
				]})
			]}) : null;

			// 2026-11-01 总裁要求：按子类（sub_type）分组展示
			var typeGroups = {};
			var typeOrder = [];
			current.forEach(function(t) {
				var ty = t.type || "其他";
				if (!typeGroups[ty]) { typeGroups[ty] = []; typeOrder.push(ty); }
				typeGroups[ty].push(t);
			});
			var cards = [];
			typeOrder.forEach(function(ty) {
				cards.push(jsx("div", { key: "hdr-" + ty, style: { fontWeight: 600, fontSize: 13, margin: "12px 0 6px", padding: "4px 8px", background: "var(--dsw-alias-interactive-bg-hover)", borderRadius: 6 }, children: String(ty) + "（" + typeGroups[ty].length + " 条）" }));
				typeGroups[ty].forEach(function(t, i) {
					cards.push(jsx(TaskCard, {
						key: (t.id || "task") + "#" + ty + "#" + i, t: t,
						edit: edit, onEdit: setEdit, proc: proc, onProc: setProc,
						onDelete: doDelete, onSaveEdit: saveEdit, onDoProc: doProc,
						confirming: confirming, onConfirm: setConfirming
					}));
				});
			});

			return jsxs("div", { className: "vc-root", children: [
				jsxs("div", { className: "vc-header", children: [
					jsx("h1", { children: "📋 事务看板" }),
					jsx("span", { className: "vc-count", children: "共 " + tasks.length + " 条" })
				]}),
				jsxs("div", { className: "vc-tabbar", children: [
					jsx("div", { className: "vc-tabs", children: tabButtons }),
					jsx("button", { className: "vc-btn vc-btn-primary", onClick: function() { setAdding(!adding); }, children: adding ? "关闭" : "＋ 增加" })
				]}),
				msg ? jsx("div", { className: "vc-msg", children: msg }) : null,
				addForm,
				// 2026-11-01：交付 tab 按子类分组展示（DEL-REQ / DEL-WO / DEL-VER）
				cards.length > 0 ? jsxs("div", { className: "vc-body", children: cards }) : jsx("div", { className: "vc-empty", children: "该分类暂无数据" })
			]});
		}

		// ─── Panel 2: 状态看板（表单）────────────────────────────
		function StatusBoard() {
			var hook = useDashboardData("/api/statusboard");
			// 签字缺口（closes/annotations 相关）取自既有端点 /api/summary，不新增端点
			var sumHook = useDashboardData("/api/summary");
			// VP 2026-10-29：状态看板加 OR 节点状态 + FEATURE 状态（读 requirement-board.json，走既有端点 /api/requirement-board，不改 serve.py）
			var boardHook = useDashboardData("/api/requirement-board");
			var data = hook.data, error = hook.error, loading = hook.loading;
			var summary = sumHook.data;
			var boardData = boardHook.data;

			if (loading && !data) return jsx("div", { className: "vc-loading", children: "加载状态看板…" });
			if (error && !data) return jsx("div", { className: "vc-error", children: "数据源不可达: " + error });

			var projects = (data && data.projects) || [];
			var govRules = (data && data.governance && data.governance.rules) || [];
			var recentViol = (data && data.governance && data.governance.recent_violations) || [];
			var cards = projects.map(function(p) {
				var rows = [];
				rows.push(jsx(FormRow, { key: "name", label: "名称", value: p.name || p.id }));
				// projects.json 无 status 字段（实测）⇒ 不臆造：显式标注数据源未提供
				rows.push(jsx(FormRow, { key: "status", label: "状态", children: p.status !== undefined
					? statusBadge(p.status)
					: jsx("span", { className: "vc-sub", children: "—（数据源 projects.json 未提供 status 字段）" }) }));
				rows.push(jsx(FormRow, { key: "owner", label: "负责人", value: p.owner }));
				rows.push(jsx(FormRow, { key: "goal", label: "目标", value: p.goal }));
				rows.push(jsx(FormRow, { key: "plan", label: "计划", value: p.plan }));
				rows.push(jsx(FormRow, { key: "resources", label: "资源", value: Array.isArray(p.resources) ? p.resources.join("、") : p.resources }));
				rows.push(jsx(FormRow, { key: "progress", label: "进度", value: p.progress != null ? p.progress + "%" : undefined }));
				rows.push(jsx(FormRow, { key: "progress_note", label: "进度说明", value: p.progress_note }));
				// P12（TSK-GRV-20261204，总裁点名 2026-11-16：人话状态报告，写到看得懂为止）
				rows.push(jsx(FormRow, { key: "status_report", label: "状态报告", value: p.status_report }));
				rows.push(jsx(FormRow, { key: "risk", label: "风险", children: Array.isArray(p.risks) && p.risks.length
					? jsx("span", { className: "vc-risk", children: "⚠ " + p.risks.join("；") })
					: (p.risk ? jsx("span", { className: "vc-risk", children: "⚠ " + p.risk }) : undefined) }));
				rows.push(jsx(FormRow, { key: "blockers", label: "阻塞", children: Array.isArray(p.blockers) && p.blockers.length
					? jsx("span", { className: "vc-risk", children: "⛔ " + p.blockers.join("；") })
					: undefined }));
				rows.push(jsx(FormRow, { key: "milestones", label: "里程碑", children: Array.isArray(p.milestones) && p.milestones.length
					? jsx("div", { children: p.milestones.map(function(m, i) {
						return jsx("div", { key: "ms" + i, className: "vc-milestone",
							children: "· " + (m.name || "?") + "（" + (m.status || "-") + (m.date ? " · " + m.date : "") + "）" });
					}) })
					: undefined }));
				rows.push(jsx(FormRow, { key: "updated", label: "更新时间", value: p.updated_at }));
				// 流程规范维度（WO-DEV-DASH-PROC-01）：8 规则 × 2 层 + IPD 合规 + 违规记录 + 签字缺口
				rows.push(jsx(FormRow, { key: "governance", label: "流程规范", children: governanceCell(p.governance, govRules) }));
				rows.push(jsx(FormRow, { key: "ipd", label: "IPD 合规", children: ipdCell(p.ipd_compliance) }));
				rows.push(jsx(FormRow, { key: "violations", label: "近7天违规", children: violationsCell(p.violations, recentViol) }));
				rows.push(jsx(FormRow, { key: "signgap", label: "签字缺口", children: signGapCell(summary) }));
				return jsx("div", { className: "vc-card", children: rows });
			});

			// ── OR 节点状态 / FEATURE 状态（requirement-board.json · 只读）──
			var tree = (boardData && boardData.tree) || {};
			var orNodes = tree.or || [];
			var featNodes = tree.feature || [];
			function reqRefOf(n) {
				if (Array.isArray(n.req_refs) && n.req_refs.length) return n.req_refs.join(" / ");
				return n.req_ref || "";
			}
			var orFeatSection = (orNodes.length || featNodes.length) ? jsxs("div", { className: "vc-card", children: [
				jsx("div", { className: "vc-card-title", children: "OR 节点状态 / FEATURE 状态（requirement-board.json · " + (boardData && boardData.updated ? "更新 " + boardData.updated : "只读") + "）" }),
				jsxs("table", { className: "vc-table", children: [
					jsx("thead", { children: jsx("tr", { children: ["层级", "节点", "状态", "关联需求"].map(function(h) {
						return jsx("th", { key: h, children: h });
					}) }) }),
					jsx("tbody", { children: [
						orNodes.map(function(n) {
							return jsx("tr", { key: n.id, children: [
								jsx("td", { children: "OR" }),
								jsx("td", { children: n.id }),
								jsx("td", { children: statusBadge(n.status) }),
								jsx("td", { children: reqRefOf(n) || EMDASH })
							] });
						}),
						featNodes.map(function(n) {
							return jsx("tr", { key: n.id, children: [
								jsx("td", { children: "FEATURE" }),
								jsx("td", { children: n.id }),
								jsx("td", { children: statusBadge(n.status) }),
								jsx("td", { children: EMDASH })
							] });
						})
					] })
				] })
			]}) : null;

			// ── 全局瓶颈段（P12 TSK-GRV-20261204，总裁点名 2026-11-16：当前卡在哪、卡谁、等什么）──
			// 数据源=projects.json 既有字段（status/blockers），客户端汇总；不新造端点、不改 serve.py
			var bottleneckProjects = projects.filter(function(p){
				return (Array.isArray(p.blockers) && p.blockers.length) ||
					(p.status && String(p.status).toLowerCase().indexOf("block") >= 0);
			});
			var bottleneckSection = jsx("div", { className: "vc-card", children: [
				jsx("div", { className: "vc-card-title", children: "⛔ 全局瓶颈（当前卡在哪 / 卡谁 / 等什么）" }),
				bottleneckProjects.length
					? bottleneckProjects.map(function(p){
						var bns = (Array.isArray(p.blockers) && p.blockers.length) ? p.blockers.join("；") : "状态为阻塞，明细见该项目状态报告";
						return jsx("div", { key: "bn" + (p.id || p.name), className: "vc-sub", children: "· " + (p.name || p.id) + "（" + (p.status || "状态未提供") + "）: " + bns });
					})
					: jsx("div", { className: "vc-sub", children: "当前无项目级瓶颈（各项目正常推进）" })
			]});

			return jsxs("div", { className: "vc-root", children: [
				jsxs("div", { className: "vc-header", children: [
					jsx("h1", { children: "📊 状态看板" }),
					jsx("span", { className: "vc-count", children: projects.length + " 个项目" + (orNodes.length ? " · OR " + orNodes.length + " 节点" : "") })
				]}),
				jsxs("div", { className: "vc-body", children: [
					bottleneckSection,
					orFeatSection,
					cards.length > 0 ? cards : jsx("div", { className: "vc-empty", children: "暂无项目数据" })
				] })
			]});
		}

		// ─── Panel 3: 资源看板（表单）────────────────────────────
		function ResourceBoard() {
			var hook = useDashboardData("/api/resourceboard");
			// VP 2026-10-29：资源看板加 token 用量/成本统计（读 usage-lights/subagent-routes，走既有端点 /api/usage + /api/routes，不改 serve.py）
			var usageHook = useDashboardData("/api/usage");
			// 总裁 2026-11-26 六项要求：按 AG / 按后端 / 命中-未命中-输出三档单价与总价 / 日粒度+筛选 / AG 开销排序
			var agState = useState(function () {
				var t = new Date();
				var to = t.toISOString().slice(0, 10);
				var f = new Date(t.getTime() - 3 * 864e5);
				return { from: f.toISOString().slice(0, 10), to: to, by: "ag", data: null, err: null };
			});
			var ag = agState[0], setAg = agState[1];
			var loadAg = useCallback(function (from, to, by) {
				fetch(API_BASE + "/api/usage/per-ag?by=" + by + "&from=" + from + "&to=" + to)
					.then(function (r) {
						var ct = r.headers.get("content-type") || "";
						if (!r.ok || ct.indexOf("json") < 0) {
							return r.text().then(function (t) {
								throw new Error("接口 " + r.status + "（" + (ct || "无 content-type") + "）：" + String(t).slice(0, 80));
							});
						}
						return r.json();
					})
					.then(function (j) { setAg({ from: from, to: to, by: by, data: j, err: null }); })
					.catch(function (e) { setAg({ from: from, to: to, by: by, data: null, err: String(e) }); });
			}, []);
			useEffect(function () { loadAg(ag.from, ag.to, ag.by); }, []);
			// 汇总卡（对账/TOP3/浪费）：hook 必须在早退之前调用，否则 hook 数量随渲染变化 → React #310
			var agSumHook = useDashboardData("/api/usage/per-ag-summary");
			var fmt = function (n) {
				if (n == null) return "—";
				if (n >= 1e9) return (n / 1e9).toFixed(2) + "B";
				if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
				if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
				return String(n);
			};
			var routesHook = useDashboardData("/api/routes");
			// TSK-DEL-0384：健康/性能/成本单一真源 = 8300 /api/infra-health（读 data/health/snapshot.json）
			var infraHook = useDashboardData("/api/infra-health");
			// 总裁 2026-11-30 批：各 provider 性能/延迟上资源看板，小时滚动 + 日滚动都要
			var provHook = useDashboardData("/api/provider-perf");
			var data = hook.data, error = hook.error, loading = hook.loading;

			if (loading && !data) return jsx("div", { className: "vc-loading", children: "加载资源看板…" });
			if (error && !data) return jsx("div", { className: "vc-error", children: "数据源不可达: " + error });

			var seats = (data && data.seats) || [];
			var cards = seats.map(function(s) {
				var rows = [];
				rows.push(jsx(FormRow, { key: "name", label: "名称", value: s.name || s.id }));
				rows.push(jsx(FormRow, { key: "role", label: "角色", value: s.l2_role || s.capability }));
				rows.push(jsx(FormRow, { key: "status", label: "状态", children: s.status !== undefined ? statusBadge(s.status) : undefined }));
				rows.push(jsx(FormRow, { key: "backend", label: "后端", value: s.route || s.l1_backends }));
				rows.push(jsx(FormRow, { key: "tasks", label: "当前任务", value: s.l4_tasks }));
				rows.push(jsx(FormRow, { key: "active", label: "最近活跃", value: s.last_active }));
				return jsx("div", { className: "vc-card", children: rows });
			});

			// ── 基础设施健康 / 性能 / 成本（单一真源快照；stale 时整块变灰并声明过期分钟数）──
			function fmtCny(c) {
				// 口径：null = 无真源（不许渲染成 0 或 "-"）；0 必须由 reason 说明
				if (c === null || c === undefined) return "无真源";
				if (typeof c === "number") return "¥" + c.toFixed(2);
				return String(c);
			}
			var infraSection = (function() {
				var inf = infraHook.data;
				if (infraHook.error) return jsx("div", { className: "vc-card", children:
					jsx("div", { className: "vc-sub", children: "基础设施快照不可达: " + infraHook.error }) });
				if (!inf) return null;
				var stale = inf.stale === true;
				var ageMin = (inf.age_s != null) ? Math.round(inf.age_s / 60) : null;
				var res = inf.resources || {};
				var names = Object.keys(res);
				var blockStyle = stale ? { opacity: 0.55, filter: "grayscale(1)" } : {};
				var rows = names.map(function(n) {
					var v = res[n] || {};
					var perf = v.performance || {};
					var cost = v.cost || {};
					var lat = (v.latency_ms != null) ? v.latency_ms : perf.latency_ms;
					return jsx("tr", { key: n, children: [
						jsx("td", { children: n }),
						jsx("td", { children: v.health === "up" ? "✅ up" : (v.health === "degraded" ? "⚠ degraded" : (v.health || "unknown")) }),
						jsx("td", { children: lat != null ? (lat + " ms") : EMDASH }),
						jsx("td", { children: fmtCny(cost.cny_day) }),
						jsx("td", { style: { fontSize: "11px", color: "#667" }, children: cost.reason || "" })
					] });
				});
				var perf27 = inf.perf || {};
				var infTs = String(inf.ts || "");
				return jsxs("div", { className: "vc-card", style: blockStyle, children: [
					jsx("div", { className: "vc-card-title", children: "基础设施健康 / 性能 / 成本（单一真源 snapshot · " + infTs + "）" }),
					jsx("div", { className: "vc-card-meta", children: [
						"age " + (inf.age_s != null ? inf.age_s + "s" : EMDASH) + (ageMin != null ? "（约 " + ageMin + " 分钟）" : ""),
						stale ? ("⚠ 数据过期 " + (ageMin != null ? ageMin : "?") + " 分钟") : "数据新鲜",
						"27B decode p50 " + (perf27.tokPerSec != null ? perf27.tokPerSec + " tok/s" : EMDASH),
						"资源 " + names.length + " 个 · down " + ((inf.summary && (inf.summary.down || []).length) || 0)
					] }),
					jsx("div", { className: "vc-sub", children: "口径：本块数字全部来自 data/health/snapshot.json（infra-snapshot.timer 每 2 分钟写入；周期经 VP 批准由 60s 调整为 2min）；null=无真源，0=自托管无直接账单（见 reason）" }),
					jsxs("table", { className: "vc-table", children: [
						jsx("thead", { children: jsx("tr", { children: ["资源", "健康", "时延", "成本/日", "成本口径"].map(function(h) {
							return jsx("th", { key: h, children: h });
						}) }) }),
						jsx("tbody", { children: rows })
					] })
				] });
			})();

			// ── Token 用量 / 成本统计（/api/usage + /api/routes · 实际计数）──
			var usage = usageHook.data;
			var routes = Array.isArray(routesHook.data) ? routesHook.data : [];
			function fmtTok(n) {
				if (n === undefined || n === null || isNaN(n)) return EMDASH;
				if (n >= 1e9) return (n / 1e9).toFixed(1) + "B";
				if (n >= 1e6) return (n / 1e6).toFixed(1) + "M";
				if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
				return String(n);
			}
			var costSection = usage ? (function() {
				var tk = usage.tokens || {};
				var byProv = usage.by_provider || [];
				var top = routes.slice().sort(function(a, b) {
					return ((b.inputTokens || 0) + (b.outputTokens || 0)) - ((a.inputTokens || 0) + (a.outputTokens || 0));
				}).slice(0, 5);
				return jsxs("div", { className: "vc-card", children: [
					jsx("div", { className: "vc-card-title", children: "Token 用量 / 成本统计（subagent-routes 实际计数 · " + (usage.generated || "") + "）" }),
					jsxs("div", { className: "vc-card-meta", children: [
						"会话 " + (usage.sessions != null ? usage.sessions : EMDASH) + " 个",
						"总输入 " + fmtTok(tk.total_in) + " · 总输出 " + fmtTok(tk.total_out),
						"本地 in/out " + fmtTok(tk.local_in) + " / " + fmtTok(tk.local_out),
						"远程 in/out " + fmtTok(tk.remote_in) + " / " + fmtTok(tk.remote_out)
					] }),
					jsx("div", { className: "vc-sub", children: "成本口径：数据源无单价，以 token 量呈现（本地=自托管，无直接账单；远程=按量计费席位）" }),
					jsxs("table", { className: "vc-table", children: [
						jsx("thead", { children: jsx("tr", { children: ["provider", "会话", "请求", "输入", "输出", "类型"].map(function(h) {
							return jsx("th", { key: h, children: h });
						}) }) }),
						jsx("tbody", { children: byProv.map(function(p, i) {
							var name = Array.isArray(p) ? p[0] : (p.provider || ("#" + i));
							var pv = Array.isArray(p) ? p[1] : p;
							pv = pv || {};
							return jsx("tr", { key: name, children: [
								jsx("td", { children: name }),
								jsx("td", { children: pv.sessions != null ? pv.sessions : EMDASH }),
								jsx("td", { children: pv.requests != null ? pv.requests : EMDASH }),
								jsx("td", { children: fmtTok(pv.in) }),
								jsx("td", { children: fmtTok(pv.out) }),
								jsx("td", { children: pv.kind === "local" ? "本地" : "远程" })
							] });
						}) })
					] }),
					(usage.official && usage.official.buckets) ? jsxs("table", { className: "vc-table", children: [
						jsx("thead", { children: jsx("tr", { children: ["钱花在哪（官方账单 " + usage.official.day + "）", "token", "占量", "单价", "金额", "占钱"].map(function(h) {
							return jsx("th", { key: h, children: h });
						}) }) }),
						jsx("tbody", { children: usage.official.buckets.map(function(b) {
							return jsx("tr", { key: b.k, children: [
								jsx("td", { children: b.label }),
								jsx("td", { children: fmtTok(b.tok) }),
								jsx("td", { children: (b.share_tok != null ? b.share_tok + "%" : EMDASH) }),
								jsx("td", { children: "¥" + b.price_per_m + "/M" }),
								jsx("td", { children: fmtCny(b.cny) }),
								jsx("td", { children: (b.share_cny != null ? b.share_cny + "%" : EMDASH) })
							] });
						}) }),
						jsx("tfoot", { children: jsx("tr", { children: [
							jsx("td", { children: "合计" }),
							jsx("td", { children: EMDASH }),
							jsx("td", { children: EMDASH }),
							jsx("td", { children: EMDASH }),
							jsx("td", { children: fmtCny(usage.official.cost) }),
							jsx("td", { children: "100%" })
						] }) })
					] }) : null,
					(usage.official && usage.official.unsettled) ? jsx("div", { className: "vc-sub", style: { color: "#c0392b", fontWeight: 600 }, children: "⚠ 官方账单 " + usage.official.day + " 未结算：当日 " + usage.official.unsettled.cur_tok.toLocaleString() + " tokens 仅为前一日（" + usage.official.unsettled.latest_full_day + "，" + usage.official.unsettled.prev_tok.toLocaleString() + "）的 " + usage.official.unsettled.ratio_pct + "% —— 最新完整日请按 " + usage.official.unsettled.latest_full_day + " 看" }) : null,
					(usage.official && usage.official.note) ? jsx("div", { className: "vc-sub", children: usage.official.note }) : null,
					top.length ? jsxs("table", { className: "vc-table", children: [
						jsx("thead", { children: jsx("tr", { children: ["会话", "provider", "model", "请求", "输入", "输出"].map(function(h) {
							return jsx("th", { key: h, children: h });
						}) }) }),
						jsx("tbody", { children: top.map(function(r, i) {
							return jsx("tr", { key: r.sessionId || i, children: [
								jsx("td", { children: (r.sessionId || "").slice(0, 8) }),
								jsx("td", { children: r.provider || EMDASH }),
								jsx("td", { children: r.model || EMDASH }),
								jsx("td", { children: r.requests != null ? r.requests : EMDASH }),
								jsx("td", { children: fmtTok(r.inputTokens) }),
								jsx("td", { children: fmtTok(r.outputTokens) })
							] });
						}) })
					] }) : null
				] });
			})() : (usageHook.error ? jsx("div", { className: "vc-card", children:
				jsx("div", { className: "vc-sub", children: "用量数据不可达: " + usageHook.error }) }) : null);

			// ── 设备层（陈正秋 llmops 2026-11-25 总裁令）：GPU / 主机 / 磁盘 / 本地模型 / 实验设备 ──
			// 数据来自 /api/resourceboard.device（生成器 tools/resourceboard-runtime.py 现场采集）
			// 红线：取不到就显“不可达”，不许省略该行。
			var deviceSection = (function() {
				var dev = data && data.device;
				if (data && !dev) return jsx("div", { className: "vc-card", children:
					jsx("div", { className: "vc-sub", children: "设备层缺失：生成器未产出 device 段（跑 tools/resourceboard-runtime.py）" }) });
				if (!dev) return null;
				var rows = [];
				var gb = function(v) { return (Number(v || 0) / 1024).toFixed(1); };
				(dev.gpu || []).forEach(function(g, i) {
					if (g.ok === false || !g.name) {
						rows.push(jsx(FormRow, { key: "gpu" + i, label: "GPU", children:
							jsx("span", { style: { color: "#ef4444", fontWeight: 600 }, children: "不可达" }) }));
						return;
					}
					var pct = g.mem_total_mb ? Math.round(100 * g.mem_used_mb / g.mem_total_mb) : null;
					rows.push(jsx(FormRow, { key: "gpu" + i, label: g.name, children:
						jsx("span", { children: "显存 " + gb(g.mem_used_mb) + "/" + gb(g.mem_total_mb) + " GB (" + pct + "%)"
							+ " · 利用率 " + (g.util_pct == null ? EMDASH : g.util_pct + "%")
							+ " · 温度 " + (g.temp_c == null ? EMDASH : g.temp_c + "°C") }) }));
				});
				var h = dev.host || {}, c = h.cpu || {}, m = h.mem || {};
				rows.push(jsx(FormRow, { key: "cpu", label: "CPU", value:
					(c.cores || EMDASH) + " 核 · load " + (c.load1 == null ? EMDASH : c.load1) + " · 占用 " + (c.pct == null ? EMDASH : c.pct + "%") }));
				rows.push(jsx(FormRow, { key: "mem", label: "内存", value:
					"已用 " + gb(m.used_mb) + " / " + gb(m.total_mb) + " GB (" + (m.pct == null ? EMDASH : m.pct + "%") + ")" }));
				(h.disk || []).forEach(function(k, i) {
					rows.push(jsx(FormRow, { key: "disk" + i, label: "磁盘 " + k.path, value:
						k.error ? "不可读" : ("已用 " + k.used_gb + " / " + k.total_gb + " GB (" + k.pct + "%)") }));
				});
				var om = (dev.models || {}).ollama || [];
				var loaded = om.filter(function(x) { return x.loaded; }).map(function(x) { return x.name; }).join(", ") || "无";
				rows.push(jsx(FormRow, { key: "models", label: "本地模型",
					value: ((dev.models || {}).provider_up ? "" : "ollama 不可达 · ") + om.length + " 个 · 已加载 " + loaded }));
				(dev.device_lab || []).forEach(function(x, i) {
					rows.push(jsx(FormRow, { key: "lab" + i, label: x.name, children:
						jsx("span", { children: [
							jsx("span", { style: x.reachable ? { color: "#22c55e", fontWeight: 600 } : { color: "#ef4444", fontWeight: 600 },
								children: x.reachable ? ("可达 " + x.ms + "ms") : "不可达" }),
							jsx("span", { style: { marginLeft: "6px", fontSize: "11px", color: "#889" }, children: x.target || "" })
						] }) }));
				});
				rows.push(jsx(FormRow, { key: "at", label: "采集时刻", value: dev.collected_at || EMDASH }));
				return jsxs("div", { className: "vc-card", children: [
					jsx("div", { className: "vc-sub", children: "🧰 设备层（GPU / 主机 / 磁盘 / 本地模型 / 实验设备 · 现场采集）" })
				].concat(rows) });
			})();

			// ── Token 统计：按 AG / 按后端（总裁 2026-11-26 六项要求）──────────

			var sumSection = (function () {
				var d = agSumHook.data;
				if (!d || d.ok === false) return jsx("div", { className: "vc-card", children:
					jsx("div", { className: "vc-sub", children: "汇总（对账/TOP3/浪费）数据源未就绪：" + ((d && d.error) || "per-ag-summary.json") }) });
				// ── 统一对账：一天三行（DeepSeek / AutoDL / 合计），两个官网并列在同一张表 ──────────
				var uni = d.unified || [];
				var col = function (v) { return v == null ? "—" : jsx("span", { style: { color: v > 10 ? "#c0392b" : "#1e8e3e", fontWeight: v > 10 ? 600 : 400 }, children: v + "%" }); };
				var recTable = uni.length
					? jsxs("table", { className: "vc-table", children: [
						jsx("thead", { children: jsx("tr", { children: ["天", "官网", "我们输入", "官网输入", "输入误差", "我们金额", "官网金额", "金额误差", "说明"].map(function (h) { return jsx("th", { key: h, children: h }); }) }) }),
						jsx("tbody", { children: uni.map(function (r) {
							var isSum = r.source === "合计";
							var trStyle = isSum ? { fontWeight: 600, borderTop: "1px solid #ddd" } : null;
							var note = (r.source === "AutoDL")
								? jsx("div", { className: "vc-sub", style: { fontSize: 11 }, children: "账单无 token 数（实例/小时计费）⇒ 只并列金额，不算误差" })
								: null;
							return jsxs("tr", { style: trStyle, children: [
								jsx("td", { children: r.day }),
								jsx("td", { children: r.source }),
								jsx("td", { children: r.ours_in == null ? "—" : fmt(r.ours_in) }),
								jsx("td", { children: r.off_in == null ? (r.source === "AutoDL" ? "账单无 token" : "—") : fmt(r.off_in) }),
								jsx("td", { children: col(r.err_in) }),
								jsx("td", { children: r.ours_cost == null
									? (r.implied_per_m ? "无单价（账单反推 ¥" + r.implied_per_m + "/M tokens）" : "无单价")
									: "¥" + r.ours_cost }),
								jsx("td", { children: r.off_cost == null ? "—" : "¥" + r.off_cost }),
								jsx("td", { children: col(r.err_cost) }),
								jsx("td", { className: "vc-sub", style: { fontSize: 11 }, children: r.note || "" })
							] });
						}) })
					] })
					: jsx("div", { className: "vc-empty", children: "该区间无对账数据" });
				var t3 = (d.top3 || []).map(function (t) {
					return jsxs("div", { key: t.day, style: { margin: "4px 0" }, children: [
						jsx("b", { children: t.day }),
						jsx("span", { className: "vc-sub", children: "　" + t.items.map(function (i) {
							return i.clone + "(" + i.role + ") ¥" + i.cost + " 命中" + (i.hit_ratio == null ? "—" : Math.round(i.hit_ratio * 100) + "%") + " 均入" + fmt(i.in_per_call) + "/次";
						}).join("　|　") })
					] });
				});
				var ws = (d.waste || []).map(function (w, i) {
					return jsxs("div", { key: i, style: { margin: "3px 0" }, children: [
						jsx("span", { style: { color: "#c0392b", fontWeight: 600 }, children: "[" + w.kind + "] " }),
						jsx("span", { children: w.day + " " + w.clone + "(" + w.role + ")：" + w.evidence }),
						jsx("div", { className: "vc-sub", children: "→ " + w.advice })
					] });
				});
				return jsxs("div", { className: "vc-card", children: [
					jsx("div", { className: "vc-card-title", children: "本地 vs 官网 对账（逐日 · 双官网：DeepSeek + AutoDL）" }),
					jsx("div", { className: "vc-sub", children: "区间 " + (d.range || []).join(" ~ ") + "｜AutoDL 账单源头：" + ((d.autodl && d.autodl.ready) ? "data/autodl/bill-daily.json（自动抓取）" : "未取到（凭证失效），见 /api/usage/per-ag-summary.autodl") + "｜单价 命中 " + (d.prices && d.prices["deepseek-official"] ? d.prices["deepseek-official"].hit : "—") + " / 未命中 " + (d.prices && d.prices["deepseek-official"] ? d.prices["deepseek-official"].miss : "—") + " / 输出 " + (d.prices && d.prices["deepseek-official"] ? d.prices["deepseek-official"].out : "—") + " 元每百万｜本地后端无账单，误差行只对 deepseek-*" }),
					recTable,
					jsx("div", { className: "vc-card-title", style: { marginTop: 12 }, children: "每天本地 TOP3 开销" }),
					t3,
					jsx("div", { className: "vc-card-title", style: { marginTop: 12 }, children: "瓶颈 / 浪费点（自动判据：命中率<90%、均入>120K/次、产出比<0.1%）" }),
					ws.length ? ws : jsx("div", { className: "vc-empty", children: "该区间未触发判据" }),
									]});
			})();

			var agSection = (function () {
				var d = ag.data || {};
				var items = d.items || [];
				var head = (ag.by === "provider")
					? ["后端", "命中", "未命中", "输出", "调用数", "金额(¥)"]
					: (ag.by === "role"
						? ["分身(职务)", "命中", "未命中", "输出", "调用数", "金额(¥)"]
						: ["本地 AG", "命中", "未命中", "输出", "调用数", "金额(¥)"]);
				var filter = jsxs("div", { style: { display: "flex", gap: 8, alignItems: "center", margin: "6px 0" }, children: [
					jsx("span", { className: "vc-sub", children: "时间筛选" }),
					jsx("input", { type: "date", value: ag.from, onChange: function (e) { loadAg(e.target.value, ag.to, ag.by); } }),
					jsx("span", { children: "→" }),
					jsx("input", { type: "date", value: ag.to, onChange: function (e) { loadAg(ag.from, e.target.value, ag.by); } }),
					jsx("button", { onClick: function () { loadAg(ag.from, ag.to, "ag"); }, children: "按 AG" }),
					jsx("button", { onClick: function () { loadAg(ag.from, ag.to, "role"); }, children: "按分身/职务" }),
					jsx("button", { onClick: function () { loadAg(ag.from, ag.to, "provider"); }, children: "按后端" }),
					jsx("span", { className: "vc-sub", children: ag.by === "ag" ? "（按本地 AG 开销降序）" : "（按后端开销降序）" })
				]});
				if (ag.err) return jsxs("div", { className: "vc-card", children: [
					jsx("div", { className: "vc-card-title", children: "Token 统计（按 AG / 按后端）" }),
					filter,
					jsx("div", { className: "vc-error", children: "读取失败: " + ag.err })
				]});
				return jsxs("div", { className: "vc-card", children: [
					jsx("div", { className: "vc-card-title", children: "Token 统计（按 AG / 按后端 · 三档：命中/未命中/输出）" }),
					filter,
					jsx("div", { className: "vc-sub", children: "真源：" + (d.source || "会话日志 message.usage") + "｜行数 " + (d.rows || 0) }),
					items.length ? jsxs("table", { className: "vc-table", children: [
						jsx("thead", { children: jsx("tr", { children: head.map(function (h) { return jsx("th", { key: h, children: h }); }) }) }),
						jsx("tbody", { children: items.slice(0, 40).map(function (it) {
							return jsxs("tr", { key: it.key, children: [
								jsx("td", { children: it.key }),
								jsx("td", { children: fmt(it.hit) }),
								jsx("td", { children: fmt(it.miss) }),
								jsx("td", { children: fmt(it.out) }),
								jsx("td", { children: it.calls }),
								jsx("td", { children: (it.cost || 0).toFixed(2) })
							] });
						}) })
					] }) : jsx("div", { className: "vc-empty", children: "该区间无数据（先跑 tools/usage-per-ag.py --from … --to …）" })
				]});
			})();

			// ── Provider 性能：TTFT / 总延迟 / TPS / 缓存命中（总裁 2026-11-30 批，小时滚动 + 日滚动）──
			var provSection = (function() {
				var pp = provHook.data;
				if (provHook.error) return jsx("div", { className: "vc-card", children:
					jsx("div", { className: "vc-sub", children: "Provider 性能接口不可达：" + provHook.error }) });
				if (!pp) return null;
				var stale = pp.stale === true;
				function tsOf(ms) {
					if (!ms) return EMDASH;
					var d = new Date(ms);
					function p(n) { return (n < 10 ? "0" : "") + n; }
					return p(d.getMonth() + 1) + "-" + p(d.getDate()) + " " + p(d.getHours()) + ":" + p(d.getMinutes());
				}
				function fmtMs(v) {
					if (v == null) return EMDASH;
					if (v >= 60000) return (v / 60000).toFixed(1) + " min";
					if (v >= 1000) return (v / 1000).toFixed(1) + " s";
					return Math.round(v) + " ms";
				}
				function winTable(w, title) {
					var rows = (w && w.providers) || [];
					var head = ["provider", "模型", "请求", "TTFT p50", "TTFT p95", "总延迟 p50", "总延迟 p95", "TPS", "缓存"];
					var body = rows.length === 0
						? jsx("tr", { children: jsx("td", { colSpan: head.length, style: { color: "#889" }, children: "该窗口无请求" }) })
						: rows.map(function(r, i) {
							return jsx("tr", { key: (r.provider || "") + "/" + (r.model || String(i)), children: [
								jsx("td", { children: r.provider || EMDASH }),
								jsx("td", { style: { fontSize: "11px", color: "#667" }, children: r.model || EMDASH }),
								jsx("td", { children: r.requests != null ? r.requests : EMDASH }),
								jsx("td", { children: fmtMs(r.ttft_p50_ms) }),
								jsx("td", { children: fmtMs(r.ttft_p95_ms) }),
								jsx("td", { children: fmtMs(r.lat_p50_ms) }),
								jsx("td", { children: fmtMs(r.lat_p95_ms) }),
								jsx("td", { children: r.tps_p50 != null ? r.tps_p50 : EMDASH }),
								jsx("td", { children: r.cache_hit_pct != null ? r.cache_hit_pct + "%" : EMDASH })
							] });
						});
					return jsxs("div", { style: { marginTop: "8px" }, children: [
						jsx("div", { className: "vc-card-meta", children: title + " · 起点 " + tsOf(w && w.since) + " · " + rows.length + " 个后端" }),
						jsxs("table", { className: "vc-table", children: [
							jsx("thead", { children: jsx("tr", { children: head.map(function(h) { return jsx("th", { key: h, children: h }); }) }) }),
							jsx("tbody", { children: body })
						] })
					]});
				}
				var wins = pp.windows || {};
				return jsxs("div", { className: "vc-card", style: stale ? { opacity: 0.55, filter: "grayscale(1)" } : null, children: [
					jsx("div", { className: "vc-card-title", children: "Provider 性能（TTFT / 总延迟 / TPS / 缓存命中）" }),
					jsx("div", { className: "vc-card-meta", children: "age " + (pp.age_s != null ? pp.age_s + "s" : EMDASH) + " · " + (stale ? "⚠ 数据过期（>300s）" : "数据新鲜") + " · 扫描会话 " + (pp.sessions_scanned != null ? pp.sessions_scanned : EMDASH) + " 个（增量重解析 " + (pp.sessions_reparsed != null ? pp.sessions_reparsed : EMDASH) + "）· 生成 " + tsOf(pp.generated_at) }),
					jsx("div", { className: "vc-sub", children: "口径：数据源＝DSH 会话日志（step/start + assistant/message.usage，与 GUI「会话统计」同源，非代理插桩）；TTFT＝step 开始→首块；总延迟＝step 开始→assistant/message；TPS＝生成窗口内输出 token/秒；缓存＝inputTokens 命中占比。采集 tools/provider-perf.py，provider-perf.timer 每 2 分钟" }),
					winTable(wins.last_1h, "近 1 小时滚动"),
					winTable(wins.today, "今日累计（按天滚动）")
				] });
			})();

			return jsxs("div", { className: "vc-root", children: [
				jsxs("div", { className: "vc-header", children: [
					jsx("h1", { children: "👥 资源看板" }),
					jsx("span", { className: "vc-count", children: seats.length + " 个席位" })
				]}),
				jsxs("div", { className: "vc-body", children: [
					deviceSection,
					infraSection,
					provSection,
					costSection,
					agSection,
					sumSection,
					cards.length > 0 ? cards : jsx("div", { className: "vc-empty", children: "暂无席位数据" })
				] })
			]});
		}

		// 追溯链七环（§4 渲染契约，顺序固定）+ 缺环默认责任席
		var RING_ORDER = [
			["analysis", "需求分析"], ["architecture", "架构设计"], ["sysdesign", "系统设计"],
			["devdesign", "开发设计"], ["code", "代码"], ["test", "测试"], ["issues", "问题单"]
		];
		var RING_SEAT = { analysis: "syseng", architecture: "arch", sysdesign: "arch",
			devdesign: "dev", code: "dev", test: "test", issues: "qa" };
		var RING_ICON = { analysis: "📄", architecture: "📐", sysdesign: "🧩", devdesign: "🛠",
			code: "💻", test: "🧪", issues: "🐞" };

		function ringState(items) {
			// 全 delivered=ok（绿）/ 含 open·in_progress=warn（黄）/ 空=missing（红缺环）
			if (!Array.isArray(items) || items.length === 0) return "missing";
			var sts = items.map(function(x) { return String((x && x.status) || "").toLowerCase(); });
			if (sts.every(function(x) { return x === "delivered" || x === "closed" || x === "done"; })) return "ok";
			return "warn";
		}

		// ─── Panel 4: 需求看板（OR/IR/FEATURE/SR/AR 树 + 提单）──────
		// 数据源：GET /api/requirement-board（serve.py 新端点；静态 /data/*.json 无 CORS 头，浏览器会拦截）
		// 口径：规范看板 R-22（五要素）/ R-23（CCB 接纳门禁）/ R-24（看板=唯一状态面）/ P-10（总裁官方流程）
		function ReqBoard(props) {
			var embedded = !!(props && props.embedded);
			var hook = useDashboardData("/api/requirement-board");
			// 深链 #req=REQ-xxx 自动展开（§4）
			var hashReq = "";
			try {
				var m = String((typeof location !== "undefined" && location.hash) || "").match(/req=(REQ-[0-9A-Za-z-]+)/);
				if (m) hashReq = m[1];
			} catch (e) {}
			var openState = useState(hashReq || null);
			var openId = openState[0], setOpenId = openState[1];

			var data = hook.data, error = hook.error, loading = hook.loading;
			if (loading && !data) return jsx("div", { className: "vc-loading", children: "加载需求看板…" });
			if (error && !data) return jsx("div", { className: "vc-error", children: "数据源不可达: " + error });

			var flow = (data && data.flow) || {};
			var tree = (data && data.tree) || {};
			var notes = (data && data.tree_notes) || {};
			var reqs = (data && data.requirements) || [];
			var internal = (data && data.internal_tasks) || [];
			var statuses = flow.statuses || [];

			// 状态条：各态节点计数（只统计需求树，不含 internal_tasks）
			var counts = {};
			["or", "ir", "feature", "sr", "ar"].forEach(function(g) {
				(tree[g] || []).forEach(function(n) { counts[n.status] = (counts[n.status] || 0) + 1; });
			});
			var strip = jsx("div", { className: "vc-tabs", children: statuses.map(function(st) {
				return jsx("span", { key: st, className: "vc-badge vc-badge-open",
					children: st + (counts[st] ? " · " + counts[st] : " · 0") });
			}) });

			// ── 提单表：五要素按列展示（ID | 标题 | 场景 | 价值 | 用例 | 截止 | 状态 | 追溯链）──
			function cell(txt, key) {
				return jsx("td", { key: key, children: (txt === undefined || txt === null || String(txt).trim() === "") ? EMDASH : String(txt) });
			}
			var head = jsx("tr", { children: ["ID", "标题", "提出者", "场景", "价值", "用例", "截止", "状态", "CCB 接纳", "IPD 路径", "追溯链"].map(function(h) {
				return jsx("th", { key: h, children: h });
			}) });
			var activeReqs = reqs.filter(function(r) { return r.status !== "canceled" && r.status !== "cancelled"; });
			var cancelledCount = reqs.length - activeReqs.length;
			var bodyRows = [];
			activeReqs.forEach(function(r) {
				var tr = r.traceability || {};
				var hasTr = Object.keys(tr).length > 0;
				var ringN = RING_ORDER.filter(function(x) { return ringState(tr[x[0]]) !== "missing"; }).length;
				var itemN = RING_ORDER.reduce(function(n, x) { return n + (Array.isArray(tr[x[0]]) ? tr[x[0]].length : 0); }, 0);
				var isOpen = openId === r.id;
				var dots = "";
				for (var di = 0; di < 7; di++) dots += (di < ringN ? "●" : "○");
				bodyRows.push(jsxs("tr", { key: r.id, children: [
					cell(r.id, "id"),
					cell(r.title, "title"),
					cell(r.proposer, "proposer"),
					cell(r.scenario, "scenario"),
					cell(r.value, "value"),
					cell(r.usercase, "usercase"),
					cell(r.due, "due"),
					jsx("td", { key: "st", children: statusBadge(r.status) }),
					jsx("td", { key: "ccb", children: (function() {
						var c = r.ccb_review || {};
						// 双形态：新 {verdict,version} / 旧 {accepted,accepted_version}（TR2 §1.3）
						if (c.accepted === true || c.verdict === "accepted") return jsxs("span", { children: [statusBadge("accepted"), " " + (c.accepted_version || c.version || "")] });
						if (c.accepted === false || c.verdict === "rejected") return statusBadge("rejected");
						return jsxs("span", { children: [statusBadge("ccb_review"), " 待评审" + (c.note ? "（" + c.note + "）" : "")] });
					})() }),
					jsx("td", { key: "track", children: (r.ipd_track === "full" ? "全流程(full)" : (r.ipd_track === "simplified" ? "简化流程(simplified)" : EMDASH)) }),
					jsx("td", { key: "tr", children: hasTr ? jsxs("span", { children: [
						dots + " " + ringN + "/7 环 · 交付件 " + itemN + " ",
						jsx("button", { className: "vc-btn", onClick: function() { setOpenId(isOpen ? null : r.id); },
							children: isOpen ? "收起 ▴" : "展开 ▾" })
					]}) : "未填（待 syseng 落表）" })
				]}));
				if (hasTr && isOpen) {
					bodyRows.push(jsx("tr", { key: r.id + "-detail", children: jsx("td", { colSpan: 11, children:
						jsx("div", { className: "vc-form-box", children: RING_ORDER.map(function(x) {
							var key = x[0], label = x[1], items = Array.isArray(tr[key]) ? tr[key] : [];
							var st = ringState(items);
							return jsxs("div", { key: key, children: [
								jsxs("div", { className: "vc-form-row", children: [
									jsx("div", { className: "vc-form-label", children: RING_ICON[key] + " " + label }),
									jsxs("div", { className: "vc-form-value", children: [
										statusBadge(st === "ok" ? "delivered" : (st === "warn" ? "in_progress" : "缺环")),
										" " + items.length + " 项" + (st === "missing" ? "（缺环，责任席 " + (RING_SEAT[key] || "—") + "）" : "")
									]})
								]}),
								items.map(function(it, ii) {
									return jsx("div", { className: "vc-sub", key: key + ii, children:
										"📄 " + (it.path || "—") + (it.anchor ? " " + it.anchor : "")
										+ (it.version ? " · " + it.version : "") + " [" + (it.status || "—") + "] "
										+ (it.owner_seat || "—") + (it.note ? " — " + it.note : "") });
								})
							]});
						})})
					}) }));
				}
			});
			var reqTable = jsxs("table", { className: "vc-table", children: [
				jsx("thead", { children: head }), jsx("tbody", { children: bodyRows })
			]});

			// ── 需求树：OR → FEATURE → SR/AR 层级缩进（不平铺）──
			var orNodes = tree.or || [], feats = tree.feature || [], srs = tree.sr || [], ars = tree.ar || [];
			var treeRows = [];
			function lvl(n, depth, key) {
				var pad = (depth * 22) + "px";
				var mark = depth === 0 ? "▸ " : (depth === 1 ? "└ " : "· ");
				// VP 2026-10-29：OR 树渲染时显示关联需求（REQ-005/006/008 → OR-COG-014/015/016）
				var reqRefs = (Array.isArray(n.req_refs) && n.req_refs.length) ? n.req_refs : (n.req_ref ? [n.req_ref] : []);
				return jsxs("div", { className: "vc-form-row", key: key, style: { paddingLeft: pad }, children: [
					jsx("div", { className: "vc-form-label", children: mark + (n.id || "?") }),
					jsxs("div", { className: "vc-form-value", children: [
						statusBadge(n.status), " " + (n.title || ""),
						reqRefs.length ? jsx("span", { className: "vc-sub", children: " · 关联需求 " + reqRefs.join(" / ") }) : null
					] })
				]});
			}
			orNodes.forEach(function(o) {
				treeRows.push(lvl(o, 0, o.id));
				feats.filter(function(f) { return (f.or_refs || []).indexOf(o.id) >= 0; }).forEach(function(f) {
					treeRows.push(lvl(f, 1, f.id));
					srs.filter(function(x) { return x.feature === f.id; }).forEach(function(x) { treeRows.push(lvl(x, 2, x.id)); });
					ars.filter(function(x) { return x.feature === f.id; }).forEach(function(x) { treeRows.push(lvl(x, 2, x.id)); });
				});
			});
			// 未挂到 OR 的 FEATURE 兜底显示（避免漏节点）
			feats.forEach(function(f) {
				if (!(f.or_refs || []).length) {
					treeRows.push(lvl(f, 1, f.id + "-orphan"));
					srs.filter(function(x) { return x.feature === f.id; }).forEach(function(x) { treeRows.push(lvl(x, 2, x.id)); });
				}
			});
			var irNote = jsx("div", { className: "vc-sub", children: "IR 初始需求：" + ((tree.ir || []).length) + " 个节点（" + (notes.ir || "无 IR 层") + "）" });

			// ── 内部任务（非需求）：单独区域，不进需求树 ──
			var internalBox = internal.length ? jsxs("div", { className: "vc-card", children: [
				jsx("div", { className: "vc-form-row", children: jsx("div", { className: "vc-form-value", children: "内部任务（非需求，不计入需求树）" }) }),
				internal.map(function(t, i) {
					return jsx("div", { className: "vc-sub", key: (t.id || "it") + i,
						children: (t.id || "?") + " [" + (t.status || "-") + "] " + (t.title || "") });
				})
			]}) : null;

			var content = [
				jsxs("div", { className: "vc-card", key: "strip", children: [
					jsx("div", { className: "vc-form-row", children: jsx("div", { className: "vc-form-value", children: "需求状态（flow.statuses · 各态节点数）" }) }),
					strip
				]}),
				jsxs("div", { className: "vc-card", key: "tree", children: [
					jsx("div", { className: "vc-form-row", children: jsx("div", { className: "vc-form-value", children: "需求树（OR → FEATURE → SR / AR · 层级缩进 · 每节点 id+标题+状态徽章）" }) }),
					irNote,
					treeRows.length ? treeRows : jsx("div", { className: "vc-sub", children: "树为空" })
				]}),
				jsxs("div", { className: "vc-card", key: "reqs", children: [
					jsx("div", { className: "vc-form-row", children: jsx("div", { className: "vc-form-value", children: "提单（五要素按列 + CCB 接纳 + IPD 路径 + 追溯链）" + (cancelledCount ? " · 已隐藏 " + cancelledCount + " 条已取消" : "") }) }),
					activeReqs.length ? reqTable : jsx("div", { className: "vc-sub", children: "暂无有效提单" + (cancelledCount ? "（" + cancelledCount + " 条已取消已隐藏）" : "（空状态）") })
				]}),
				internalBox
			];
			if (embedded) return jsx("div", { className: "vc-body", children: content });
			return jsxs("div", { className: "vc-root", children: [
				jsxs("div", { className: "vc-header", children: [
					jsx("h1", { children: "📝 需求看板" }),
					jsx("span", { className: "vc-count", children: activeReqs.length + " 条有效提单" + (cancelledCount ? "（" + cancelledCount + " 条已取消）" : "") })
				]})
			].concat(content)});
		}

		// ─── Register panels ──────────────────────────────────────
		var TP = "vcompany-taskboard", SP = "vcompany-statusboard", RP = "vcompany-resourceboard";

		// 测试钩子：需求看板组件不单独注册槽位（总裁 2026-10-29：它属于事务看板「需求」tab 的内容）
		// ─── REQ-014 新组件 ─────────────────────────────────────────
		// ─── REQ-014 新组件（TR2 §1.3 / §1.6 / §2.5 / §4.2）──────────────────────
		// ① CCB 列双形态渲染（TR2 §1.2 ⑫；新形态 {verdict,version,by,at,note} / 旧形态 {accepted,accepted_version,by,at,note}）
		// accepted / verdict=accepted →「已接纳」+版本；rejected / accepted===false →「已驳回」；否则「待评审」
		// note → tooltip（title 属性，非内联）
		function ccbCell(c) {
			var label = "待评审", version = "", note = "";
			if (c && typeof c === "object") {
				if (typeof c.note === "string" && c.note.trim()) note = c.note.trim();
				if (c.verdict) {
					var v = String(c.verdict);
					if (v === "accepted") { label = "已接纳"; version = String(c.version || "").trim(); }
					else if (v === "rejected") label = "已驳回";
					// 其余 verdict 值按 TR2 §1.2 归「待评审」
				} else if (c.accepted === true) { label = "已接纳"; version = String(c.accepted_version || "").trim(); }
				else if (c.accepted === false || c.rejected === true) label = "已驳回";   // 旧形态 accepted===false → 已驳回
				// accepted===null/undefined →「待评审」（默认）
			} else if (typeof c === "string" && c.trim()) {
				if (c === "accepted") label = "已接纳";
				else if (c === "rejected") label = "已驳回";
			}
			var text = label + (version ? " · " + version : "");
			if (note) return jsx("span", { title: note, style: { cursor: "help" }, children: text });
			return text;
		}

		// ②④⑤⑥⑪ 截断 + tooltip 全文（TR2 §1.2：标题 40 字；价值/场景/usercase/规格 60 字 + tooltip 全文）
		function clipCell(text, max, key) {
			var s = String(text === null || text === undefined ? "" : text);
			if (!s) return EMDASH;
			if (s.length <= max) return s;
			return jsx("span", { key: key, title: s, style: { cursor: "help" }, children: s.substring(0, max) + "…" });
		}

		// ⑧ 提出时间：proposed_at → history[0].at/.ts 日期（YYYY-MM-DD）→ —（TR2 §1.2 ⑧；真源数据 history 用 .at）
		function proposedDate(r) {
			var s = String(r.proposed_at || "").trim().substring(0, 10);
			if (s) return s;
			var h = r.history;
			if (h && h.length && h[0]) {
				var a = String(h[0].at || h[0].ts || "").trim().substring(0, 10);
				if (a) return a;
			}
			return EMDASH;
		}

		// ⑩ 计划交付版本+时间：「版本 / 日期」；缺一显示已有一项（TR2 §1.2 ⑩）
		function planCell(r) {
			var parts = [];
			if (String(r.target_version || "").trim()) parts.push(String(r.target_version).trim());
			if (String(r.target_date || "").trim()) parts.push(String(r.target_date).trim());
			return parts.length ? parts.join(" / ") : EMDASH;
		}

		// ③ 状态徽章（TR2 §1.2 ③：flow.statuses 七值）
		function statusBadge(s) {
			var v = String(s || "").trim();
			var cls = "vc-badge-open";
			if (v === "blocked" || v === "fail" || v === "failed" || v === "rejected" || v === "canceled") cls = "vc-badge-block";
			else if (v === "accepted" || v === "delivered" || v === "in_progress") cls = "vc-badge-active";
			return jsx("span", { className: "vc-badge " + cls, children: v || EMDASH });
		}

		// ⑧ 头部更新时间：board.updated → 本地时间格式
		function fmtLocal(ts) {
			var s = String(ts === null || ts === undefined ? "" : ts).trim();
			if (!s) return EMDASH;
			try {
				var dte = new Date(s);
				if (isNaN(dte.getTime())) return s;
				var p = function(n) { return (n < 10 ? "0" : "") + n; };
				return dte.getFullYear() + "-" + p(dte.getMonth() + 1) + "-" + p(dte.getDate()) + " " + p(dte.getHours()) + ":" + p(dte.getMinutes());
			} catch (e) { return s; }
		}

		// ⑨ 公共轮询：30s 自动刷新；document.hidden → 跳过（暂停）；回前台（visible）→ 立即 load 一次
		function startPolling(load) {
			var t = setInterval(function() {
				try { if (typeof document !== "undefined" && document.hidden) return; } catch (e) {}
				load();
			}, 30000);
			var onVis = function() { try { if (typeof document !== "undefined" && !document.hidden) load(); } catch (e) {} };
			try { if (typeof document !== "undefined" && document.addEventListener) document.addEventListener("visibilitychange", onVis); } catch (e) {}
			return function() {
				clearInterval(t);
				try { if (typeof document !== "undefined" && document.removeEventListener) document.removeEventListener("visibilitychange", onVis); } catch (e) {}
			};
		}

		// ⑤ 需求树 4 层渲染：OR → FEATURE → SR → AR（TR2 §1.6），递归 + 空态提示
		// 展开/收起：默认展开（前 2 层及以上可见）；每个节点 id + 标题 + 状态
		// SR 显示 performance/spec 摘要；AR 显示 arch_element/spec 摘要（TR2 SR/AR 属性）
		var TREE_COLLAPSED = {};   // key → true（用户收起态）；默认全展开
		function treeNode(node, depth, key, onToggle) {
			var pad = depth * 18 + "px";
			var kids = node.children || [];
			var collapsed = !!(onToggle && TREE_COLLAPSED[key]);
			var label = (node.id || EMDASH) + " · " + (node.title || EMDASH) + "  [" + (node.status || EMDASH) + "]";
			var extra = "";
			if (node.node === "SR" || node.node === "AR") {
				var bits = [];
				if (String(node.performance || "").trim()) bits.push("性能 " + String(node.performance).trim());
				if (String(node.arch_element || "").trim()) bits.push("架构 " + String(node.arch_element).trim());
				if (String(node.spec || "").trim()) bits.push("规格 " + String(node.spec).trim().substring(0, 60));
				if (bits.length) extra = "（" + bits.join("；") + "）";
			}
			var parts = [
				jsx("div", { key: key, style: { paddingLeft: pad, lineHeight: 1.7, wordBreak: "break-all" }, children: [
					kids.length ? jsx("span", { key: "m", style: { cursor: "pointer", marginRight: 6, color: "var(--dsw-alias-label-secondary)", userSelect: "none" }, onClick: function(ev) { if (ev && ev.stopPropagation) ev.stopPropagation(); onToggle(key); }, children: collapsed ? "[+]" : "[−]" }) : "",
					label + extra
				] })
			];
			if (!kids.length) {
				var hint = (depth === 0) ? "未分解（可 + SR/AR）" : (depth === 1 ? "未分解（可 + AR）" : "");
				if (hint) parts.push(jsx("div", { key: key + "-e", style: { paddingLeft: pad + 18, color: "var(--dsw-alias-label-tertiary)", fontSize: 12 }, children: hint }));
			}
			if (!collapsed) {
				for (var i = 0; i < kids.length; i++) parts.push(treeNode(kids[i], depth + 1, key + "-" + i, onToggle));
			}
			return parts;
		}

		// REQ-014 ③④ 写路径：XHR（宿主 fetch 包装会静默吞跨端口 POST，见 boardCall 注释）
		// cb(status, json)：2xx 成功；409 体带 current_rev/current_item（⑦ 友好化）
		function boardWrite(method, path, body, cb) {
			function done(status, j) { try { cb(status, j || {}); } catch (e) { cb(0, { error: String(e) }); } }
			try {
				var xhr = new XMLHttpRequest();
				xhr.open(method, API_BASE + path, true);
				xhr.setRequestHeader("Content-Type", "application/json");
				xhr.timeout = 30000;
				xhr.onload = function() { var j = null; try { j = JSON.parse(xhr.responseText || "null"); } catch (e) {} done(xhr.status, j); };
				xhr.onerror = function() { done(0, { error: "网络错误（8300 不可达或被拦截）" }); };
				xhr.ontimeout = function() { done(0, { error: "超时" }); };
				xhr.send(body ? JSON.stringify(body) : null);
			} catch (e) { done(0, { error: (e && e.message) ? e.message : String(e) }); }
		}

		// RequirementBoard12：12 列（总裁原话列名）+ 4 层树 + 五要素表单 + 行内 PATCH
		const RequirementBoard12 = function() {
			const [data, setData] = useState(null);
			const [error, setError] = useState(null);
			// 深链 #req=REQ-001,REQ-002（逗号可多）→ 初始展开
			var hashIds = [];
			try {
				hashIds = String((typeof location !== "undefined" && location.hash) || "").replace(/^#req=/, "").split(",").map(function(s) { return s.trim(); }).filter(Boolean);
			} catch (e) { hashIds = []; }
			var initExp = {};
			hashIds.forEach(function(id) { initExp[id] = true; });
			const [expanded, setExpanded] = useState(initExp);
			const [treeCache, setTreeCache] = useState({});
			const [identity, setIdentity] = useState(null);
			const [showForm, setShowForm] = useState(false);
			const [form, setForm] = useState({});
			const [formErr, setFormErr] = useState(null);
			const [formOk, setFormOk] = useState(null);
			const [edit, setEdit] = useState(null);
			const [editMsg, setEditMsg] = useState(null);
			const [busy, setBusy] = useState(false);
			const [treeTick, setTreeTick] = useState(0);   // ⑤ 树展开/收起重渲染触发器（收起态存模块级 TREE_COLLAPSED）

			const load = useCallback(function() {
				fetch(API_BASE + "/api/requirement-board")
					.then(function(r) { return r.json(); })
					.then(function(d) { setData(d); setError(null); })
					.catch(function(e) { setError(String(e)); });
			}, []);

			const loadTree = useCallback(function(reqId) {
				fetch(API_BASE + "/api/requirement-tree?req=" + encodeURIComponent(reqId))
					.then(function(r) { return r.json(); })
					.then(function(d) { setTreeCache(function(prev) { return Object.assign({}, prev, { [reqId]: d }); }); })
					.catch(function() {});
			}, []);

			const setFormValue = function(key, e) {
				var v = (e && e.target && e.target.value !== undefined) ? e.target.value : (typeof e === "string" ? e : "");
				setForm(function(prev) { var n = Object.assign({}, prev || {}); n[key] = v; return n; });
			};

			useEffect(function() {
				load();
				fetch(API_BASE + "/api/identity", { headers: cogAuthHeaders() }).then(function(r) { return r.json(); })
					.then(function(d) { setIdentity(d); }).catch(function() {});
				Object.keys(expanded).forEach(function(k) { if (expanded[k]) loadTree(k); });
				return startPolling(load);   // ⑨ hidden → 暂停轮询；visible → 立即拉一次再恢复
			}, [load]);

			// ③ 提交提单（R-22 五要素：提出者/场景/价值/usercase/交付时间；可选透传：owner/target_version/target_date/spec）
			// 审计主体 by = 提出人（serve.py 真源：POST 的 actor 取 proposer）；400/422 缺要素 → 指明缺哪个
			const submitForm = function(f) {
				setBusy(true); setFormErr(null); setFormOk(null);
				var body = {
					title: String(f.title || "").trim(),
					proposer: String(f.proposer || "").trim(),
					scenario: String(f.scenario || "").trim(),
					value: String(f.value || "").trim(),
					usercase: String(f.usercase || "").trim(),
					due: String(f.due || "").trim()
				};
				["owner", "target_version", "target_date", "spec"].forEach(function(k) {
					var v = String(f[k] === undefined || f[k] === null ? "" : f[k]).trim();
					if (v) body[k] = v;   // 可选字段：非空才发（TR2 §1.3 提交样例透传）
				});
				boardWrite("POST", "/api/requirement-board/requirements", body, function(status, d) {
					setBusy(false);
					if (status >= 200 && status < 300 && d.ok !== false) {
						setFormOk("已提交 " + (d.id || "") + "（rev " + (d.rev || EMDASH) + "）");
						load();   // ⑩ 写后回读
					} else {
						setFormErr((d.error || "HTTP " + status) + (d.missing && d.missing.length ? "（缺：" + d.missing.join("、") + "）" : ""));
					}
				});
			};

			// ④ 行内 PATCH（TR2 §1.3 白名单 9 字段：title/value/scenario/usercase/due/owner/target_version/target_date/spec）
			// id/proposer/proposed_at 只读（服务端 422 拦截）；base_rev 用 GET 的 rev；⑦ 409 友好（展示 current_item）；⑩ 写后回读
			const saveEdit = function(req) {
				var patch = {};
				["title", "value", "scenario", "usercase", "due", "owner", "target_version", "target_date", "spec"].forEach(function(f) {
					if (edit[f] !== undefined && String(edit[f]).trim() !== "") patch[f] = String(edit[f]).trim();
				});
				if (!Object.keys(patch).length) { setEditMsg("无改动（可编辑 9 字段：标题/价值/场景/usercase/due/责任人/计划交付版本·日期/规格；id·提出人·提出时间只读；状态变更走 /status 端点）"); return; }
				setBusy(true); setEditMsg(null);
				var by = (identity && identity.seat) || "president";   // by=当前席（/api/identity 身份真源；服务端校验）
				boardWrite("PATCH", "/api/requirement-board/requirements/" + encodeURIComponent(req.id),
					{ by: by, base_rev: req.rev || "", patch: patch, note: "DSH 需求看板行内编辑" }, function(status, d) {
						setBusy(false);
						if (status >= 200 && status < 300 && d.ok !== false) {
							setEditMsg("已保存（rev " + (d.rev || EMDASH) + (d.changed && d.changed.length ? " · 变更 " + d.changed.join(",") : "") + "）");
							setEdit(null);
							load();   // ⑩ 写后回读
						} else if (status === 409 || d.code === "STALE_REV") {
							var ci = (d && d.current_item) || {};
							setEditMsg("409 冲突：数据已被他人更新（当前 rev " + (d.current_rev || EMDASH) +
								(ci.title ? " · 最新标题：" + String(ci.title).substring(0, 40) : "") +
								(ci.status ? " · 最新状态：" + ci.status : "") +
								"），已刷新为最新，请重新编辑");
							setEdit(null);   // 重置为最新 GET 值，避免基于旧快照再编辑
							load();
						} else {
							setEditMsg((d.error || "HTTP " + status) + "（422 = 字段不可变或不在白名单；id/proposer/proposed_at 只读）");
						}
					});
			};

			if (error) return jsx("div", { className: "vc-error", children: "加载失败：" + error });
			if (!data) return jsx("div", { className: "vc-loading", children: "加载中…" });

			var reqs = data.requirements || [];
			var cancelledCount = reqs.filter(function(r) { return r.status === "canceled" || r.status === "cancelled"; }).length;
			reqs = reqs.filter(function(r) { return r.status !== "canceled" && r.status !== "cancelled"; });
			// ② 12 列列名（总裁原话，不可改）
			var cols = ["ID", "标题", "状态", "价值", "场景", "usercase", "提出人", "提出时间", "责任人", "计划交付版本+时间", "规格", "CCB"];

			var formField = function(key, label, ph, multiline) {
				var inp = multiline
					? jsx("textarea", { className: "vc-input", rows: 2, placeholder: ph, value: form[key] || "", onChange: function(e) { setFormValue(key, e); } })
					: jsx("input", { className: "vc-input", placeholder: ph, value: form[key] || "", onChange: function(e) { setFormValue(key, e); } });
				return jsx("div", { key: key, className: "vc-form-row", style: { alignItems: "flex-start" }, children: [
					jsx("div", { className: "vc-form-label", children: label }), inp
				] });
			};

			return jsx("div", { className: "vc-root", children: [
				jsx("div", { key: "h", className: "vc-header", children: [
					jsx("h1", { children: "需求看板（12 列）" }),
					jsx("span", { className: "vc-count", children: [
						reqs.length + " 条需求" + (cancelledCount ? "（" + cancelledCount + " 条已取消已隐藏）" : ""),
						" · 更新 " + fmtLocal(data.updated),   // ⑧ board.updated → 本地时间格式
						" · board_rev " + (String(data.board_rev || "").substring(0, 8) || EMDASH),   // ⑧ board_rev 前 8 位
						identity ? " · 身份 " + (identity.seat || EMDASH) + (identity.president ? "（总裁）" : "") : ""
					] })
				] }),
				jsx("div", { key: "bar", className: "vc-tabbar", children: [
					jsx("button", { className: "vc-btn" + (showForm ? " vc-btn-primary" : ""), onClick: function() { setShowForm(!showForm); setFormErr(null); setFormOk(null); }, children: showForm ? "收起表单" : "＋ 新需求（五要素）" }),
					formOk ? jsx("span", { className: "vc-form-note", children: formOk }) : null
				] }),
				showForm ? jsx("div", { key: "form", className: "vc-form-box", children: [
					formField("title", "标题", "需求标题（必填）"),
					formField("proposer", "提出人", "如：总裁（陈菩提）"),
					formField("scenario", "需求场景", "为什么需要（必填）", true),
					formField("value", "需求价值", "带来什么价值（必填）", true),
					formField("usercase", "usercase", "谁在什么情况下怎么用（必填）", true),
					formField("due", "希望交付时间", "如 2026-11-07 或 V100R001C14"),
					jsx("div", { key: "opt", style: { margin: "6px 0 2px", fontSize: 12, color: "var(--dsw-alias-label-tertiary)" }, children: "以下为可选透传字段（TR2 §1.3 提交样例；留空不提交）" }),
					formField("owner", "责任人（可选）", "如：陈正飞（开发）"),
					formField("target_version", "计划交付版本（可选）", "如：V100R001C14"),
					formField("target_date", "计划交付日期（可选）", "如：2026-11-07"),
					formField("spec", "规格（可选）", "一句话规格（TR2 ⑪ = spec 字段）"),
					jsx("div", { key: "sub", className: "vc-actions", children: [
						jsx("button", { className: "vc-btn vc-btn-primary", onClick: function() { submitForm(form); }, children: busy ? "提交中…" : "提交" }),
						formErr ? jsx("span", { style: { color: "var(--dsw-alias-state-error-primary)", fontSize: 12 }, children: formErr }) : null
					] })
				] }) : null,
				jsx("div", { key: "b", className: "vc-body", children: [
					jsx("table", { className: "vc-table", children: [
						jsx("thead", { children: jsx("tr", { children: cols.map(function(c, i) {
							return jsx("th", { key: i, children: c });
						}) }) }),
						jsx("tbody", { children: reqs.map(function(r) {
							var cells = [
								r.id || EMDASH,                        // ① ID
								clipCell(r.title, 40, "t"),            // ② 标题：40 字 + tooltip 全文
								statusBadge(r.status),                 // ③ 状态徽章
								clipCell(r.value, 60, "v"),            // ④ 价值：60 字 + tooltip
								clipCell(r.scenario, 60, "s"),         // ⑤ 场景：60 字 + tooltip
								clipCell(r.usercase, 60, "u"),         // ⑥ usercase：60 字 + tooltip
								r.proposer || EMDASH,                  // ⑦ 提出人：原文
								proposedDate(r),                       // ⑧ 提出时间：proposed_at → history[0].at → —
								r.owner || EMDASH,                     // ⑨ 责任人：原文
								planCell(r),                           // ⑩ 版本 / 日期（缺一显示已有）
								clipCell(r.spec, 60, "sp"),            // ⑪ 规格：60 字 + tooltip
								ccbCell(r.ccb_review)                  // ⑫ CCB 双形态 + note tooltip
							];
							var isExpanded = !!expanded[r.id];
							var treeData = treeCache[r.id];
							var editState = (edit && edit.reqId === r.id) ? edit : null;
							var out = [
								jsx("tr", { key: r.id, style: { cursor: "pointer" }, onClick: function() {
									setExpanded(function(prev) { var next = Object.assign({}, prev); if (next[r.id]) delete next[r.id]; else { next[r.id] = true; loadTree(r.id); } return next; });
								}, children: cells.map(function(c, i) {
									return jsx("td", { key: i, children: c });
								}) })
							];
							if (isExpanded) {
								var roots = (treeData && treeData.roots) || [];
								var orphans = (treeData && treeData.orphans) || [];
								out.push(jsx("tr", { key: r.id + "-exp", children: jsx("td", { colSpan: 12, style: { padding: "10px 16px", background: "var(--dsw-alias-bg-secondary, #f9f9f9)" }, children: [
									jsx("div", { key: "th", style: { fontWeight: 500, marginBottom: 6 }, children: "需求树（OR → FEATURE → SR → AR）：" }),
									treeData ? [
										roots.length ? roots.map(function(root, ri) {
											return treeNode(root, 0, "r" + ri, function(k) {
												TREE_COLLAPSED[k] = !TREE_COLLAPSED[k];
												setTreeTick(function(x) { return (x || 0) + 1; });   // ⑤ 展开/收起 → 重渲染
											});
										})
											: jsx("div", { key: "e-or", style: { color: "var(--dsw-alias-label-tertiary)", paddingLeft: 12 }, children: "未挂 OR（先 attach）" }),
										orphans.length ? jsx("div", { key: "orph", style: { marginTop: 6, fontSize: 12, color: "var(--dsw-alias-label-secondary)", wordBreak: "break-all" }, children:
											"未锚定节点（orphans）：" + orphans.map(function(o) { return " " + (o.id || "?") + (o.title ? " " + o.title : "") + " [" + (o.status || EMDASH) + "]"; }).join("") }) : null
									] : jsx("div", { key: "tl", style: { color: "var(--dsw-alias-label-tertiary)" }, children: "加载中…" }),
									jsx("div", { key: "ed", style: { marginTop: 10, borderTop: ".5px solid var(--dsw-alias-border-l3)", paddingTop: 10 }, children: [
										editState ? [
											["title", "标题"], ["value", "价值"], ["scenario", "场景"], ["usercase", "usercase"], ["due", "希望交付时间"],
											["owner", "责任人"], ["target_version", "计划交付版本"], ["target_date", "计划交付日期"], ["spec", "规格"]
										].map(function(kv) {
											return jsx("div", { key: kv[0], className: "vc-form-row", style: { alignItems: "flex-start" }, children: [
												jsx("div", { className: "vc-form-label", children: kv[1] }),
												jsx("input", { className: "vc-input", value: edit[kv[0]] || "", onChange: function(e) {
													var v = (e && e.target && e.target.value !== undefined) ? e.target.value : "";
													setEdit(function(prev) { if (!prev) return prev; var n = Object.assign({}, prev); n[kv[0]] = v; return n; });
												} })
											] });
										}) : [
											jsx("button", { key: "edbtn", className: "vc-btn", onClick: function(ev) { if (ev && ev.stopPropagation) ev.stopPropagation(); setEdit({ reqId: r.id, title: r.title || "", value: r.value || "", scenario: r.scenario || "", usercase: r.usercase || "", due: r.due || "", owner: r.owner || "", target_version: r.target_version || "", target_date: r.target_date || "", spec: r.spec || "" }); setEditMsg(null); }, children: "行内编辑（9 字段）" }),
											jsx("span", { key: "edro", style: { marginLeft: 6, fontSize: 12, color: "var(--dsw-alias-label-tertiary)" }, children: "（id/提出人/提出时间只读）" }),
											jsx("span", { key: "edhint", style: { marginLeft: 8, fontSize: 12, color: "var(--dsw-alias-label-tertiary)" }, children: "base_rev=" + (r.rev || EMDASH) + "（取自 GET）· 保存走 PATCH 乐观锁" })
										],
										jsx("div", { key: "eds", className: "vc-actions", children: [
											editState ? jsx("button", { className: "vc-btn vc-btn-primary", onClick: function(ev) { if (ev && ev.stopPropagation) ev.stopPropagation(); saveEdit(r); }, children: busy ? "保存中…" : "保存" }) : null,
											editState ? jsx("button", { className: "vc-btn", onClick: function(ev) { if (ev && ev.stopPropagation) ev.stopPropagation(); setEdit(null); setEditMsg(null); }, children: "取消" }) : null,
											editMsg ? jsx("span", { style: { fontSize: 12, color: "var(--dsw-alias-label-secondary)" }, children: editMsg }) : null
										] })
									] })
								] }) }) );
							}
							return out;
						}) })
					] })
				] })
			] });
		};


		// PresidentConsole：总裁台卡片 + 一键裁决 + 总裁关注栏（评审意见闭环）
		const PresidentConsole = function() {
			const [data, setData] = useState(null);
			const [error, setError] = useState(null);
			const [identity, setIdentity] = useState(null);
			const [msg, setMsg] = useState(null);
			const [annData, setAnnData] = useState(null);   // 总裁关注栏：评审意见闭环

			const load = useCallback(function() {
				fetch(API_BASE + "/api/president-todo")
					.then(function(r) { return r.json(); })
					.then(function(d) { setData(d); setError(null); })
					.catch(function(e) { setError(String(e)); });
				// 总裁关注栏：拉总裁批注闭环状态
				fetch(API_BASE + "/api/annotations")
					.then(function(r) { return r.json(); })
					.then(function(d) { setAnnData(d); })
					.catch(function() {});
			}, []);

			useEffect(function() {
				load();
				fetch(API_BASE + "/api/identity", { headers: cogAuthHeaders() }).then(function(r) { return r.json(); })
					.then(function(d) { setIdentity(d); }).catch(function() {});
				return startPolling(load);   // ⑨ hidden → 暂停轮询；visible → 立即拉一次再恢复
			}, [load]);

			// ⚠ hooks 必须在任何 early-return 之前（2026-12-03 修 React #310：
			// cardState 原来写在 return 之后，首帧 5 个 hook、次帧 6 个 ⇒ "Rendered more hooks than
			// during the previous render" ⇒ slot entry crashed in 'main'，页面直接空白。
			// 之前没人点开「总裁台」所以一直没暴露，P2a 把它放进决策台首页签就炸了。）
			const [cardState, setCardState] = useState({});   // { itemId: { selected: "A", note: "" } }

			if (error) return jsx("div", { className: "vc-error", children: "加载失败：" + error });
			if (!data) return jsx("div", { className: "vc-loading", children: "加载中…" });

			var items = data.items || data;
			if (!Array.isArray(items)) items = [items];

			// 总裁格式（2026-11-02 总裁令）：选项 + 同意 / 批注 + 驳回

			const updateCard = function(itemId, patch) {
				setCardState(function(prev) {
					var cur = prev[itemId] || {};
					var next = Object.assign({}, cur, patch);
					return Object.assign({}, prev, (function(){ var o={}; o[itemId]=next; return o; })());
				});
			};

			const doRuling = function(itemId, choice, noteText, cb) {
				boardWrite("POST", "/api/rulings/choice",
					{ id: itemId, choice: choice, by: "总裁", note: noteText || "DSH 侧栏裁决（PresidentConsole）" },
					function(status, d) {
						if (status >= 200 && status < 300 && d.ok !== false) {
							setMsg("裁决已提交：" + itemId + " → " + choice);
							load();
							if (cb) cb(true, null);
						} else {
							if (cb) cb(false, ((d && d.error) || (d && d.code)) || "HTTP " + status);
						}
					});
			};

			var letters = ["A","B","C"];
			var cards = items.map(function(it, i) {
				var cs = cardState[it.id] || {};
				var selected = cs.selected || null;
				var note = cs.note || "";
				return jsx("div", {
					key: it.id,
					className: "vc-card",
					children: [
						jsx("div", { className: "vc-card-title", children: (it.title || it.kind || "") + " " + (it.id ? "(" + it.id + ")" : "") }),
						jsx("div", { className: "vc-card-meta", children: [
							jsx("span", { children: "状态: " + (it.status || "—") }),
							jsx("span", { children: "等级: " + (it.severity || "—") }),
							it.owner ? jsx("span", { children: "责任: " + it.owner }) : null
						] }),
						it.note ? jsx("div", { style: { marginTop: 6, fontSize: 12, color: "var(--dsw-alias-label-secondary)" }, children: it.note }) : null,
						(identity && identity.president === true) ?
						jsx("div", { style: { marginTop: 10, padding: 10, background: "var(--dsw-alias-surface-subtle)", borderRadius: 8, border: "1px solid var(--dsw-alias-border)" }, children: [
							// 第一行：选项 + 同意
							jsx("div", { style: { display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }, children: [
								jsx("span", { style: { fontSize: 13, fontWeight: 600, color: "var(--dsw-alias-label-primary)" }, children: "裁决：" }),
								letters.map(function(L) {
									var isSel = selected === L;
									return jsx("button", {
										key: L,
										style: {
											padding: "5px 18px", fontSize: 13, cursor: "pointer", borderRadius: 6,
											border: isSel ? "2px solid var(--dsw-alias-state-success-primary)" : "2px solid var(--dsw-alias-border)",
											background: isSel ? "var(--dsw-alias-surface-accent)" : "transparent",
											color: isSel ? "var(--dsw-alias-state-success-primary)" : "var(--dsw-alias-label-primary)",
											fontWeight: isSel ? 700 : 400
										},
										onClick: function() { updateCard(it.id, { selected: L, note: "" }); },
										children: L
									});
								}),
								jsx("button", {
									style: {
										padding: "5px 16px", fontSize: 13, cursor: "pointer", borderRadius: 6,
										border: "none", background: selected ? "var(--dsw-alias-state-success-primary)" : "var(--dsw-alias-border)",
										color: "#fff", fontWeight: 700, opacity: selected ? 1 : 0.5
									},
									disabled: !selected,
									onClick: function() { if (selected) doRuling(it.id, selected, ""); },
									children: "同意"
								})
							] }),
							// 第二行：批注 + 驳回
							jsx("div", { style: { display: "flex", gap: 8, alignItems: "center", marginTop: 8, flexWrap: "wrap" }, children: [
								jsx("span", { style: { fontSize: 13, fontWeight: 600, color: "var(--dsw-alias-label-primary)" }, children: "或驳回：" }),
								jsx("input", {
									style: {
										flex: "1 1 200px", fontSize: 12, padding: "5px 8px",
										border: "1px solid var(--dsw-alias-border)", borderRadius: 6,
										background: "var(--dsw-alias-surface-default)"
									},
									placeholder: "批注驳回（写原因）",
									value: note,
									onChange: function(e) { updateCard(it.id, { note: e.target.value, selected: null }); }
								}),
								jsx("button", {
									style: {
										padding: "5px 16px", fontSize: 13, cursor: "pointer", borderRadius: 6,
										border: "none", background: "var(--dsw-alias-state-error-primary)",
										color: "#fff", fontWeight: 700
									},
									disabled: !note.trim(),
									onClick: function() { if (note.trim()) doRuling(it.id, "驳回", note.trim()); },
									children: "驳回"
								})
							] })
						] }) :
						// ⑥ /api/identity 门控：president!==true → 不渲染裁决按钮，但给出自助激活入口
						// （2026-11-21 总裁：「跟你说了不能用」—— 只读态必须可自救，不能静默躺平）
						jsx("div", { style: { marginTop: 8, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }, children: [
							jsx("span", { style: { fontSize: 12, color: "var(--dsw-alias-label-tertiary)" }, children:
								"当前身份 " + ((identity && identity.seat) || "未知") + "（非总裁，门控只读：未带凭据）· " }),
							jsx("button", {
								style: { padding: "4px 12px", fontSize: 12, cursor: "pointer", borderRadius: 6,
									border: "1px solid var(--dsw-alias-border)", background: "var(--dsw-alias-brand-primary)", color: "#fff", fontWeight: 600 },
								onClick: function() {
									activatePresident(function(ok, err) {
										if (ok) { setMsg("已激活总裁身份，正在重载…"); setTimeout(function() { try { window.location.reload(); } catch (e) {} }, 400); }
										else { setMsg("激活失败：" + err); }
									});
								},
								children: "激活总裁身份（本机）"
							}),
							jsx("span", { style: { fontSize: 11, color: "var(--dsw-alias-label-tertiary)" }, children:
								"仅本机 DSH 页面可领取凭据；写路径鉴权不变" })
						] })
					]
				});
			});

			// 总裁关注栏：评审意见闭环（2026-11-02 总裁令）
			var presAnn = null;
			if (annData && Array.isArray(annData)) {
				presAnn = annData.filter(function(a) {
					var p = (a.proposer || a.author || "");
					return p.indexOf("总裁") !== -1 || p.indexOf("陈菩提") !== -1;
				});
			}
			var presAnnClosed = presAnn ? presAnn.filter(function(a) { return a.closed; }) : [];
			var presAnnOpen = presAnn ? presAnn.filter(function(a) { return !a.closed; }) : [];

			return jsx("div", {
				className: "vc-root",
				children: [
					jsx("div", { key: "h", className: "vc-header", children: [
						jsx("h1", { children: "总裁台" }),
						jsx("span", { className: "vc-count", children: items.length + " 项待处理" })
					] }),
					msg ? jsx("div", { key: "msg", style: { margin: "0 16px 8px", fontSize: 12, color: "var(--dsw-alias-label-secondary)" }, children: msg }) : null,
					jsx("div", { key: "b", className: "vc-body", children: cards }),
					// 总裁关注栏
					(presAnn && presAnn.length > 0) ? jsx("div", { key: "pa", style: { marginTop: 16, padding: "12px 16px", borderTop: "2px solid var(--dsw-alias-border)" }, children: [
						jsx("div", { style: { fontSize: 14, fontWeight: 700, marginBottom: 8, color: "var(--dsw-alias-label-primary)" }, children:
							"总裁关注栏 · 评审意见闭环（已闭环 " + presAnnClosed.length + " / 未闭环 " + presAnnOpen.length + "）" }),
						(presAnnOpen.length > 0) ? jsx("div", { style: { marginBottom: 8 }, children: [
							jsx("div", { style: { fontSize: 12, fontWeight: 600, marginBottom: 4, color: "var(--dsw-alias-state-error-primary)" }, children: "未闭环（" + presAnnOpen.length + "）" }),
							presAnnOpen.slice(0, 10).map(function(a, i) {
								return jsx("div", { key: i, style: { fontSize: 12, padding: "4px 0", borderBottom: "1px solid var(--dsw-alias-border)" }, children: [
									jsx("span", { style: { color: "var(--dsw-alias-label-secondary)" }, children: "seq=" + (a.seq || "?") + " | " + (a.doc || "?") + " | " }),
									jsx("span", { children: (a.text || "").slice(0, 80) + ((a.text || "").length > 80 ? "…" : "") })
								] });
							})
						] }) : null,
						(presAnnClosed.length > 0) ? jsx("div", { children: [
							jsx("div", { style: { fontSize: 12, fontWeight: 600, marginBottom: 4, color: "var(--dsw-alias-state-success-primary)" }, children: "已闭环（" + presAnnClosed.length + "）" }),
							presAnnClosed.slice(0, 10).map(function(a, i) {
								return jsx("div", { key: i, style: { fontSize: 12, padding: "4px 0", borderBottom: "1px solid var(--dsw-alias-border)" }, children: [
									jsx("span", { style: { color: "var(--dsw-alias-label-secondary)" }, children: "seq=" + (a.seq || "?") + " | " + (a.doc || "?") + " | " }),
									jsx("span", { children: (a.text || "").slice(0, 80) + ((a.text || "").length > 80 ? "…" : "") }),
									a.reply ? jsx("span", { style: { color: "var(--dsw-alias-state-success-primary)", marginLeft: 8 }, children: "✓ 闭环" }) : null
								] });
							})
						] }) : null,
						(presAnnOpen.length > 10) ? jsx("div", { style: { fontSize: 11, color: "var(--dsw-alias-label-tertiary)", marginTop: 4 }, children: "… 还有 " + (presAnnOpen.length - 10) + " 条未闭环" }) : null
					] }) : null
				]
			});
		};

		// AnnotationLoop：批注闭环三态
		const AnnotationLoop = function() {
			const [data, setData] = useState(null);
			const [error, setError] = useState(null);

			const load = useCallback(function() {
				fetch(API_BASE + "/api/annotation-loop")
					.then(function(r) { return r.json(); })
					.then(function(d) { setData(d); setError(null); })
					.catch(function(e) { setError(String(e)); });
			}, []);

			useEffect(function() {
				load();
				return startPolling(load);   // ⑨ hidden → 暂停轮询；visible → 立即拉一次再恢复
			}, [load]);

			if (error) return jsx("div", { className: "vc-error", children: "加载失败：" + error });
			if (!data) return jsx("div", { className: "vc-loading", children: "加载中…" });

			var rows = data.rows || [];
			var counts = data.counts || {};

			var cards = rows.map(function(r, i) {
				var stateClass = r.state === "closed" ? "vc-badge-active" : "vc-badge-open";
				return jsx("div", {
					key: i,
					className: "vc-card",
					children: [
						jsx("div", { className: "vc-card-title", children: [
							jsx("span", { className: "vc-badge " + stateClass, style: { marginRight: 8 }, children: r.state === "closed" ? "已闭环" : "未闭环" }),
							"#" + r.seq + " " + (r.text || "")
						] }),
						jsx("div", { className: "vc-card-meta", children: [
							jsx("span", { children: "文档: " + (r.doc || "—") }),
							jsx("span", { children: "等级: " + (r.severity || "—") }),
							jsx("span", { children: "提出: " + (r.proposer || "—") }),
							jsx("span", { children: "回复: " + (r.reply_count || 0) + " 条" })
						] })
					]
				});
			});

			return jsx("div", {
				className: "vc-root",
				children: [
					jsx("div", { key: "h", className: "vc-header", children: [
						jsx("h1", { children: "批注闭环" }),
						jsx("span", { className: "vc-count", children: (counts.open || 0) + " 未闭环 / " + (counts.closed || 0) + " 已闭环" })
					] }),
					jsx("div", { key: "b", className: "vc-body", children: cards })
				]
			});
		};


		// ── 上下文构成面板（2026-11-02 总裁令：把 3 档粗估换成 8 档明细）──
		// 数据源：reviews-site /api/context（读 reports/context-stats.jsonl，由
		// dsh-context-monitor.timer 每 15 分钟采集；不在请求里解压会话日志）
		const CTX_ROWS = [
			{ key: "system", label: "系统提示", color: "#9ca3af" },
			{ key: "tools", label: "工具定义", color: "#a78bfa" },
			{ key: "rules", label: "规则", color: "#34d399" },
			{ key: "skills", label: "技能", color: "var(--dsw-alias-state-warn-primary)" },
			{ key: "conversation", label: "对话历史", color: "var(--dsw-alias-state-error-primary)" }
		];

		function fmtTok(n) {
			if (n === undefined || n === null || isNaN(n)) return EMDASH;
			if (n >= 1e6) return (n / 1e6).toFixed(2) + "M";
			if (n >= 1e3) return (n / 1e3).toFixed(1) + "K";
			return String(n);
		}

		function ContextBar(props) {
			var total = props.total || 1;
			var segs = CTX_ROWS.map(function(r) {
				var v = props.row[r.key] || 0;
				var pct = (v / total) * 100;
				return jsx("div", {
					key: r.key,
					title: r.label + " " + fmtTok(v) + " (" + pct.toFixed(1) + "%)",
					style: { width: Math.max(pct, 0) + "%", background: r.color, height: "8px" }
				});
			});
			return jsx("div", {
				style: { display: "flex", width: "220px", borderRadius: "4px", overflow: "hidden", background: "var(--dsw-alias-fill-l2)" },
				children: segs
			});
		}

		function ContextPanel() {
			var hook = useDashboardData("/api/context");
			var data = hook.data, error = hook.error, loading = hook.loading;
			if (loading && !data) return jsx("div", { className: "vc-loading", children: "加载上下文统计…" });
			if (error && !data) return jsx("div", { className: "vc-error", children: "数据源不可达: " + error });
			var sessions = (data && data.sessions) || [];
			if (!sessions.length) return jsx("div", { className: "vc-empty", children: "暂无采集数据（定时器每 15 分钟采集一次）" });

			var head = jsx("div", {
				key: "head",
				style: { display: "flex", gap: "12px", fontSize: "12px", color: "var(--dsw-alias-label-tertiary)", padding: "8px 12px" },
				children: [
					jsx("span", { key: "h1", style: { width: "150px" }, children: "会话" }),
					jsx("span", { key: "h2", style: { width: "70px", textAlign: "right" }, children: "prompt" }),
					jsx("span", { key: "h3", style: { width: "220px" }, children: "构成" }),
					CTX_ROWS.map(function(r) {
						return jsx("span", { key: r.key, style: { width: "64px", textAlign: "right" }, children: r.label });
					})
				]
			});

			var rows = sessions.map(function(s) {
				var total = s.prompt_tokens || 1;
				return jsx("div", {
					key: s.session,
					className: "vc-card",
					style: { display: "flex", gap: "12px", alignItems: "center", fontSize: "13px" },
					children: [
						jsx("span", { key: "n", style: { width: "150px", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" },
							children: s.name || s.session.slice(0, 18) }),
						jsx("span", { key: "t", style: { width: "70px", textAlign: "right" }, children: fmtTok(s.prompt_tokens) }),
						jsx("div", { key: "b", style: { width: "220px" }, children: jsx(ContextBar, { row: s, total: total }) }),
						CTX_ROWS.map(function(r) {
							var v = s[r.key] || 0;
							return jsx("span", {
								key: r.key,
								style: { width: "64px", textAlign: "right", color: "var(--dsw-alias-label-secondary)" },
								children: fmtTok(v)
							});
						})
					]
				});
			});

			return jsx("div", { className: "vc-root", children: [
				jsx("div", { key: "h", className: "vc-header", children: [
					jsx("h1", { key: "t", children: "上下文构成" }),
					jsx("span", { key: "c", className: "vc-count", children: "采集于 " + (data.updatedAt || "—") + "｜阈值 " + fmtTok(data.window) })
				]}),
				jsx("div", { key: "b", className: "vc-body", children: [head].concat(rows) })
			]});
		}


		// ── 知识库（2026-11-02 总裁令：入口放 DSH 侧边栏）──
		// 直接内嵌本机知识库界面 :8767（mem0-ui），避免重复实现一份 UI
		function KnowledgeBase() {
			return jsx("div", { className: "vc-root", children: [
				jsx("div", { key: "h", className: "vc-header", children: [
					jsx("h1", { key: "t", children: "知识库" }),
					jsx("span", { key: "c", className: "vc-count", children: "来源：127.0.0.1:8767" })
				]}),
				jsx("div", { key: "b", style: { flex: "1", minHeight: "0", padding: "0 12px 12px" }, children:
					jsx("iframe", {
						src: "http://127.0.0.1:8767/",
						title: "知识库",
						style: { width: "100%", height: "100%", border: "0", borderRadius: "10px", background: "var(--dsw-alias-bg-base)" }
					})
				})
			]});
		}


		// ── 规则看板（2026-11-04 总裁令：规则变更须经批准，侧边栏可看/可审）──
		// 数据源：cog-api GET /rules；审批：POST /rules/decision（同意 / 批注+驳回）
		function RulesBoard() {
			const [data, setData] = useState(null);
			const [err, setErr] = useState("");
			const [rejectId, setRejectId] = useState("");
			const [rejectText, setRejectText] = useState("");
			const reload = function() {
				fetch("http://127.0.0.1:8768/rules").then(function(r) { return r.json(); })
					.then(setData).catch(function(e) { setErr(String(e)); });
			};
			useEffect(reload, []);
			const send = function(id, decision, evidence) {
				fetch("http://127.0.0.1:8768/rules/decision", {
					method: "POST",
					headers: { "content-type": "application/json", "x-ag-id": "dsh-ui" },
					body: JSON.stringify({ id: id, decision: decision, by: "总裁", evidence: evidence })
				}).then(function(r) { return r.json(); }).then(function(r) {
					if (!r.ok) { setErr(r.error || "操作失败"); return; }
					setRejectId(""); setRejectText(""); setErr(""); reload();
				}).catch(function(e) { setErr(String(e)); });
			};
			// 归档/停用条目不再上守则看板（2026-11-22：GOV-20261180 一次性动作、R-017 测试残留已归档）
			const rows = ((data && data.rules) || []).filter(function(r) {
				return r.status !== "archived" && r.status !== "deprecated";
			});
			// 三类口径（总裁 2026-11-22）：必须 must / 禁止 forbid / 事实 fact；参数 config 单列
			const kindOf = function(r) {
				const k = r.kind;
				if (k === "rule") return { t: "必须", cls: "vc-rl-kind vc-rl-kind-must" };
				if (k === "process") return { t: "参数", cls: "vc-rl-kind" };
				if (k === "ban") return { t: "禁止", cls: "vc-rl-kind vc-rl-kind-forbid" };
				if (k === "must") return { t: "必须", cls: "vc-rl-kind vc-rl-kind-must" };
				if (k === "forbid") return { t: "禁止", cls: "vc-rl-kind vc-rl-kind-forbid" };
				if (k === "fact") return { t: "事实", cls: "vc-rl-kind vc-rl-kind-fact" };
				if (k === "config") return { t: "参数", cls: "vc-rl-kind" };
				return { t: "未分类", cls: "vc-rl-kind" };
			};
			// 日期统一成 YYYY-MM-DD（registry 里有 "2026-11-18T23:1x:00+08:00" 这种脏值，
			// 直接铺出来既难看又误导；只取日期部分，脏的时间片段不进界面）
			const fmtDate = function(v) {
				if (!v) return "";
				const m = String(v).match(/^(\d{4}-\d{2}-\d{2})/);
				return m ? m[1] : String(v);
			};
			// 状态文案统一中文（原来 effective 之类英文原样漏到界面，总裁看板看到 "effective"）
			const badge = function(st) {
				if (st === "approved" || st === "effective") return { t: "已生效", cls: "vc-rl-pill vc-rl-pill-ok" };
				if (st === "proposed" || st === "proposed_reject") return { t: "待审", cls: "vc-rl-pill vc-rl-pill-pending" };
				if (st === "rejected") return { t: "已驳回", cls: "vc-rl-pill vc-rl-pill-rej" };
				if (st === "deprecated" || st === "archived") return { t: "已停用", cls: "vc-rl-pill vc-rl-pill-off" };
				if (st === "draft") return { t: "草稿", cls: "vc-rl-pill vc-rl-pill-off" };
				return { t: st, cls: "vc-rl-pill vc-rl-pill-off" };
			};
			return jsx("div", { className: "vc-root", children: [
				jsx("div", { key: "h", className: "vc-header", style: { alignItems: "flex-start" }, children: [
					jsx("div", { key: "t2", style: { flex: "1", minWidth: "0" }, children: [
						jsx("h1", { key: "t", style: { margin: 0 }, children: "AG 守则" }),
						jsx("div", { key: "sub", className: "vc-rl-sub", children: "每轮注入 AG 上下文 · 必须 / 禁止 / 事实 · 只有已批准的才生效" }),
						(function() {
							const e = (data && data.effectiveness_summary) || null;
							const M = (data && data.measured_summary) || {};
							if (!e || e.error) return null;
							return jsx("div", { key: "eff", style: { marginTop: "4px", fontFamily: "ui-monospace,Menlo,monospace", fontSize: "11px", lineHeight: "1.5", opacity: 0.9 }, children: [
								jsx("span", { key: "a", style: { color: (e.approved_prompt_in === e.approved) ? "#34d399" : "#f87171" }, children: "注入件里 " + e.approved_prompt_in + "/" + (e.approved || e.total) + " 条（" + e.inject_block_chars + "/" + e.inject_cap + " 字）" }),
								jsx("span", { key: "b1", style: { margin: "0 8px", opacity: 0.5 }, children: "｜" }),
								jsx("span", { key: "b", style: { color: (e.approved_no_carrier === 0) ? "#60a5fa" : "#f87171" }, children: "载体齐全 " + e.approved_carrier_ok + "/" + (e.approved || e.total) + " 条" }),
								jsx("span", { key: "c1", style: { margin: "0 8px", opacity: 0.5 }, children: "｜" }),
								jsx("span", { key: "c", style: { color: (M.with_40 || 0) >= 1 ? "#f59e0b" : "#f87171" }, children: "实测各会话最后一次 prompt：40 条 " + (M.with_40 || 0) + " 席｜27 条 " + (M.with_27 || 0) + " 席｜0 条 " + (M.with_0 || 0) + " 席" })
							]});
						})(),
					]}),
					jsx("span", { key: "c", className: "vc-count", children: data ?
						(function() {
							var ok = rows.filter(function(r) { return r.status === "approved" || r.status === "effective"; }).length;
							var wait = rows.filter(function(r) { return r.status === "proposed" || r.status === "proposed_reject"; }).length;
							var no = rows.filter(function(r) { return r.status === "rejected"; }).length;
							return ok + " 条生效 ｜ 待审 " + wait + (no ? (" ｜ 被驳 " + no) : "");
						})() :
						(err ? ("读取失败：" + err) : "加载中…") })
				]}),
				jsx("div", { key: "b", className: "vc-rl-list", style: { flex: "1", minHeight: "0", overflow: "auto", padding: "4px 12px 16px" }, children:
					rows.map(function(r) {
						const b = badge(r.status);
						const isPending = r.status === "proposed" || r.status === "proposed_reject";
						const rejecting = rejectId === r.id;
						return jsx("div", { key: r.id, className: "vc-rl-row", children: [
							jsx("div", { key: "l1", className: "vc-rl-head", children: [
								(function() { const k = kindOf(r); return k ? jsx("span", { key: "k", className: k.cls, children: k.t }) : null; })(),
								jsx("span", { key: "en", className: "vc-rl-meta", children: r.enforcement || "未配置载体" }),
								jsx("code", { key: "id", className: "vc-rl-id", children: r.id }),
								jsx("span", { key: "st", className: b.cls, children: b.t }),
								jsx("span", { key: "s1", className: "vc-rl-sep", children: "·" }),
								jsx("span", { key: "sc", className: "vc-rl-meta", children: r.scope || "全员" }),
								r.effective_from ? jsx("span", { key: "s2", className: "vc-rl-sep", children: "·" }) : null,
								r.effective_from ? jsx("span", { key: "d", className: "vc-rl-meta", children: "生效 " + fmtDate(r.effective_from) }) : null,
								jsx("div", { key: "act", className: "vc-rl-actions", children: [
									isPending ? jsx("button", { key: "ok", onClick: function() { send(r.id, "approve", "工作台同意"); },
										className: "vc-rl-btn vc-rl-btn-ok", children: "同意" }) : null,
									r.status !== "rejected" ? jsx("button", { key: "no", onClick: function() { setRejectId(rejecting ? "" : r.id); setRejectText(""); },
										className: "vc-rl-btn", children: "批注+驳回" }) : null
								]})
							]}),
							jsx("div", { key: "l2", className: "vc-rl-text", children: r.text }),
							// 落地生效三问（总裁 2026-11-24）：prompt 里放了什么 / 手册里放了什么 / 实际 AG context 检查结果
							(function() {
								const L = r.landing || null;
								if (!L) return jsx("div", { key: "l3x", className: "vc-rl-meta", style: { marginTop: "4px", opacity: 0.7 }, children: "落地情况：未采集" });
								const p = L.prompt || {};
								const m = L.manual || {};
								const c = L.context || {};
								const ps = p.in ? ("✓ 注入：" + (p.line || "")) : ("✗ 未注入：" + (p.reason || ""));
								const ms = m.in ? ("✓ 手册 RULES.md L" + m.line + "（全文 " + m.text_chars + " 字）") : "✗ 手册无全文";
								// 2026-11-24 15:25：改「实测」口径 —— 只有从各会话日志 system/message 里掏出来的才算实测；
								// 之前的 c.proved 是问 AG 自述（只有 2 席），不能代表全员。
								const mi = r.measured_in || [];   // 2026-11-24 15:28 修：此作用域内是 r，不是 rule（写成 rule 会 ReferenceError ⇒ 整个守则板渲染不出来）
								const cs = mi.length ? ("✓ " + mi.length + " 席 prompt 里真有：" + mi.slice(0, 4).join("、") + (mi.length > 4 ? " 等" : "")) : ("✗ 0 席实测（该会话最后一次 prompt 里没有这条）");
								return jsx("div", { key: "l3", style: { marginTop: "6px", paddingTop: "6px", borderTop: "1px dashed rgba(128,128,128,.35)", display: "flex", flexDirection: "column", gap: "2px", fontFamily: "ui-monospace,Menlo,monospace", fontSize: "11px", lineHeight: "1.5" }, children: [
									jsx("div", { key: "p", style: { color: p.in ? "#34d399" : "#f59e0b" }, children: "prompt ｜ " + ps }),
									jsx("div", { key: "m", style: { color: m.in ? "#60a5fa" : "#f59e0b" }, children: "手册 ｜ " + ms }),
									jsx("div", { key: "c", style: { color: mi.length ? "#34d399" : "#f87171" }, children: "实测 ｜ " + cs })
								]});
							})(),
							rejecting ? jsx("div", { key: "rj", style: { marginTop: "6px", display: "flex", gap: "8px" }, children: [
								jsx("input", { key: "in", value: rejectText, placeholder: "驳回必须写批注（会记入审批记录）",
									onChange: function(e) { setRejectText(e.target.value); },
									className: "vc-rl-input" }),
								jsx("button", { key: "conf", onClick: function() {
										if (!rejectText.trim()) { setErr("驳回必须写批注"); return; }
										send(r.id, "reject", rejectText.trim());
									}, className: "vc-rl-btn vc-rl-btn-danger", children: "确认驳回" })
							]}) : null
						]});
					})
				})
			]});
		}

		// 半体冒烟 test-client.mjs 需要直接渲染它 ⇒ 以只读引用导出，不参与 apply/注册
		exports.__panels = { ContextPanel: ContextPanel, KnowledgeBase: KnowledgeBase, RulesBoard: RulesBoard, ReqBoard: ReqBoard, RequirementBoard12: RequirementBoard12, PresidentConsole: PresidentConsole, AnnotationLoop: AnnotationLoop };

		// 必备：声明本模块依赖的宿主服务。缺了它，fiber 不会注入 ctx.slots ⇒
		// apply() 里 ctx.slots.inject(...) 抛 "Cannot read properties of undefined"
		// ⇒ 前端表现为 web boot: 1 entry did not activate（2026-10-26 事故）
		const inject = ["slots"];
		exports.inject = inject;

		// 2026-12-03 总裁 16:19 口径：页面只维护 8300 一份，3081 只做容器。
		// 三张合并页在 8300 实现（/decide.html /ops.html /resource.html），这里只挂 iframe 壳。
		function pageFrame(url, title) {
			var base = String(url || "");
			return jsx("iframe", {
				src: base + (base.indexOf("?") >= 0 ? "&" : "?") + "embed=1",
				title: title,
				style: { width: "100%", height: "calc(100vh - 96px)", border: "0", display: "block", background: "#f7f8fa" }
			});
		}
		function DecisionPage() { return pageFrame("http://127.0.0.1:8300/decide.html", "决策台"); }
		// ── 2026-12-04 总裁：「怎么又不一致呢，必须一致啊」──────────────
		// 口径：**页面只在 8300 实现一份**，DSH 侧栏只挂 iframe 壳。
		// 这些面板原先在插件里各写一套 React 渲染（同一批 API、第二份 UI）——数据同源但
		// 样式/字段会漂（改一边另一边不动）。现全部改为 iframe 同一张 8300 页。
		// 端点同源已逐条核对：事务看板 /api/taskboard ✓ 项目状态 /api/statusboard ✓
		// 需求看板 /api/requirement-board ✓ 总裁台 /api/president-todo ✓ 规则 8768 ✓
		function TaskBoardPage() { return pageFrame("http://127.0.0.1:8300/taskboard.html", "事务看板"); }
		function StatusBoardPage() { return pageFrame("http://127.0.0.1:8300/statusboard.html", "项目状态"); }
		function RequirementBoardPage() { return pageFrame("http://127.0.0.1:8300/reqboard.html", "需求看板"); }
		function PresidentConsolePage() { return pageFrame("http://127.0.0.1:8300/todo.html", "总裁台"); }
		function KnowledgeBasePage() { return pageFrame("http://127.0.0.1:8767/", "知识库"); }
		function RulesBoardPage() { return pageFrame("http://127.0.0.1:8768/", "规则"); }
		// 上下文（CTX）：8300 资源能力页的「上下文档位」tab 就是同一个 /api/context（同一实现）
		function ContextPage() { return pageFrame("http://127.0.0.1:8300/resource.html?embed=1#ctx", "上下文"); }
		// 批注闭环（AL）：8300 新建 annotation.html（同一 /api/annotation-loop），插件只挂壳
		function AnnotationPage() { return pageFrame("http://127.0.0.1:8300/annotation.html", "批注闭环"); }
		function OperationsPage() { return pageFrame("http://127.0.0.1:8300/ops.html", "经营台"); }
		function ResourceCapabilityPage() { return pageFrame("http://127.0.0.1:8300/resource.html", "资源能力"); }

		exports.apply = function(ctx) {
			// ── main 面板：3 张合并页 + 保留旧 key（深链不断）───────────────
			const mains = [
				["DECIDE", "决策台", DecisionPage],
				["OPS", "经营台", OperationsPage],
				[TP, "事务看板", TaskBoardPage],
				[SP, "项目状态", StatusBoardPage],
				[RP, "资源能力", ResourceCapabilityPage],
				["RB", "需求看板", RequirementBoardPage],
				["PT", "总裁台", PresidentConsolePage],
				["CTX", "上下文", ContextPage],
				["KB", "知识库", KnowledgeBasePage],
				["AL", "批注闭环", AnnotationPage],
				["RULE", "规则", RulesBoardPage]
			];
			mains.forEach(function(m) {
				ctx.slots.inject("main", function() {
					return ctx.slots.register(
						{ name: "main", key: m[0], locale: NS, label: function() { return m[1]; } },
						m[2]
					);
				});
			});

			// ── 侧栏 4 项（2026-12-03 总裁裁定：4 层 → 决策/经营/执行/资源）─────────
			// 注意：这里必须逐条显式注册（不要用循环）——tools/gui-ia-gate.py 的 A2 判据
			// 靠正则读 "sidebar.panellist, id: X, order: N" 比对登记表；循环会让它读不到而假红。
			ctx.slots.inject("sidebar.panellist", function() {
				return ctx.slots.register(
					{ name: "sidebar.panellist", id: "DECIDE", order: 1, locale: NS, label: function() { return "决策台"; } },
					function() { return jsx("span", { children: "\u2696" }); }
				);
			});
			ctx.slots.inject("sidebar.panellist", function() {
				return ctx.slots.register(
					{ name: "sidebar.panellist", id: "OPS", order: 2, locale: NS, label: function() { return "经营台"; } },
					function() { return jsx("span", { children: "\u25a6" }); }
				);
			});
			ctx.slots.inject("sidebar.panellist", function() {
				return ctx.slots.register(
					{ name: "sidebar.panellist", id: TP, order: 3, locale: NS, label: function() { return "事务看板"; } },
					function() { return jsx("span", { children: "\ud83d\udccb" }); }
				);
			});
			ctx.slots.inject("sidebar.panellist", function() {
				return ctx.slots.register(
					{ name: "sidebar.panellist", id: RP, order: 9, locale: NS, label: function() { return "资源能力"; } },
					function() { return jsx("span", { children: "\ud83d\udc65" }); }
				);
			});
		};

		return module.exports;
	}
});
