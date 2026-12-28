// test-client.mjs —— vcompany-dashboards 客户端半体冒烟测试
// 语法过 / apply 抛错 / 组件渲染炸，这三种在 HTTP 层都看不出来（2026-10-26 事故教训）。
// 用法：node test-client.mjs
//
// 覆盖（WO-FOLLOWUP-L1-BOARD 件2）：
//   1. exports.apply / exports.inject（必须含 "slots"）
//   2. apply 期间 6 个槽位注册（3 panel + 3 sidebar 图标；需求看板已并入事务看板「需求」tab，不单列）
//   3. 三个 panel 都能渲染不抛错（含真实 payload 的二遍渲染）
//   4. 2026-12-04 起：面板一律 iframe 壳（页面只在 8300 实现），断言壳指向哪张页 + embed=1
//   5. 事务看板带「来源」行（source 四类中文映射，WO-DEV-DASH-PROC-01）
//   6. 需求看板（WO-DEV-03）：OR/FEATURE/SR/AR 树节点带 id+标题+状态徽章、提单五要素+CCB 接纳+IPD 路径
import assert from "node:assert";

const noop = () => {};
globalThis.location = globalThis.location || {
  hostname: "127.0.0.1", origin: "http://127.0.0.1:3081", href: "http://127.0.0.1:3081/",
  protocol: "http:", search: "", pathname: "/",
};
globalThis.document = globalThis.document || {
  querySelector: () => null, querySelectorAll: () => [],
  createElement: () => ({ dataset: {}, style: {}, setAttribute: noop, appendChild: noop, addEventListener: noop }),
  head: { appendChild: noop }, addEventListener: noop, removeEventListener: noop, readyState: "complete",
};

// ─── 数据桩：三次看板 API 的真实形状（含件2 的 3 个新字段）───────────────
const STATUSBOARD = {
  ts: 1793116193592,
  projects: [
    {
      id: "smartag", name: "SmartAG", owner: "陈小九（PM）", goal: "AG 编排平台",
      plan: "TR1 批注闭环 → TR2 评审 → DSH 侧边栏上线",
      progress: 70, progress_note: "TR1 完成·TR2 进行中", resources: ["陈小九(VP)"], risks: [],
      blockers: ["总裁未裁 16 项"], updated_at: "2026-10-26T15:50:00+08:00",
      milestones: [{ name: "TR1 评审完成", status: "done", date: "2026-10-18" }],
      governance: { rules_total: 8, pass: 5, fail: 3, fail_rules: ["G-001", "G-004", "G-007"], scope: "global" },
      ipd_compliance: { status: "FAIL", pass: false, failed: 4, standards_total: 8,
                        failed_ids: ["STD-01", "STD-02", "STD-05", "STD-07"],
                        checked_project: "SmartAG-V100R002", scope: "project" },
      violations: { count_7d: 328, scope: "global" },
    },
    {
      id: "dsh-infra", name: "DSH 基础设施", owner: "陈小九（VP）", progress: 40,
      governance: { rules_total: 8, pass: 5, fail: 3, fail_rules: ["G-001"], scope: "global" },
      ipd_compliance: { status: "未执行", pass: null, failed: null, failed_ids: [], scope: "project" },
      violations: { count_7d: 328, scope: "global" },
    },
  ],
  governance: {
    rules_total: 8, pass: 5, fail: 3, fail_rules: ["G-001", "G-004", "G-007"], scope: "global",
    // WO-DEV-DASH-PROC-01：8 规则 × 2 层（prevention/detection）
    rules: [
      { id: "G-001", name: "审计结果必须处理", prevention: "已存在", detection: "已存在" },
      { id: "G-002", name: "IPD 流程必须执行", prevention: "已实现", detection: "已存在" },
      { id: "G-003", name: "DSH 变更必须走闸门", prevention: "已存在且有效", detection: "已存在" },
      { id: "G-004", name: "总裁裁决必须走上台机制", prevention: "部分存在（物理拦截无）", detection: "已存在" },
      { id: "G-005", name: "已裁事项必须执行", prevention: "已存在", detection: "已存在" },
      { id: "G-006", name: "角色分离", prevention: "已实现", detection: "已存在" },
      { id: "G-007", name: "测试≠QA", prevention: "部分实现", detection: "已存在（人工）" },
      { id: "G-008", name: "资源看板同源", prevention: "已实现", detection: "已存在" },
    ],
    recent_violations: [
      { rule: "G-001", severity: "high", ag: "chenxiaojiu (VP)", detail: "审计 AUDIT-X.md 已 44h 未处理", ts: "2026-10-28T18:25:04+08:00" },
    ],
  }, task_queue: {}, ipd_checks: [],
};
const TASKBOARD = { total: 2, categories: {}, tasks: [
  { id: "T-1", title: "示例问题单", category: "GRV", status: "open", owner: "陈小九",
    source: "pending-rulings", seq: 5, board_entry_id: "BE-1", board_op: "update" },
  { id: "T-2", title: "示例需求", category: "DEL", status: "active", owner: "陈方思" },
] };
const RESOURCEBOARD = { seats: [{ id: "chenxiaojiu", name: "陈小九", l2_role: "VP", capability: "orchestration", status: "active" }] };
// VP 2026-10-29：资源看板 token 用量/成本统计（/api/usage + /api/routes 实际格式桩）
const USAGE = {
  sessions: 413,
  tokens: { local_in: 5270000000, local_out: 266000000, remote_in: 2510000000, remote_out: 227000000, total_in: 7780000000, total_out: 494000000 },
  by_provider: [
    ["ollama", { sessions: 300, requests: 1200, in: 5270000000, out: 266000000, kind: "local" }],
    ["cursor-sdk", { sessions: 60, requests: 400, in: 2510000000, out: 227000000, kind: "remote" }],
  ],
  generated: "2026-10-29T15:00:00+08:00",
};
const ROUTES = [
  { sessionId: "s12345678", provider: "ollama", model: "qwen3.8:27b-128k", requests: 120, inputTokens: 900000000, outputTokens: 80000000 },
  { sessionId: "s87654321", provider: "cursor-sdk", model: "gpt-x", requests: 40, inputTokens: 700000000, outputTokens: 60000000 },
];
// WO-DEV-DASH-PROC-01：签字缺口来自既有端点 /api/summary（closes/annotations 台账）
const SUMMARY = {
  docs: [{ doc: "A", signed: true }, { doc: "B", signed: false }, { doc: "C", signed: false }],
  gates_live: {
    rc: 1, fail: 2, total: 15,
    fail_list: [
      "CHECKLIST:   FAIL RR-05 | FAIL 签字缺口: last-closed=52 issues=4",
      "CLOSURE: FAIL 签字缺口: 高severity 未闭环（缺提出人/总裁确认或独立复核席）: [13]",
    ],
    ts: "2026-10-28T18:27:25+08:00",
  },
};

// 组件用 setInterval 做 30s 自动刷新；测试里必须桩掉，否则进程不退出（CI 会挂）
const realSetTimeout = globalThis.setTimeout;
globalThis.setInterval = () => 0;
globalThis.clearInterval = () => {};

// WO-DEV-03：需求看板桩（形状对齐 reviews-site/data/requirement-board.json）
const REQBOARD = {
  board: "需求看板", version: "1.0", updated: "2026-10-29T01:00:00+08:00",
  board_rev: "b370943fa9d29127",
  flow: { statuses: ["proposed", "ccb_review", "accepted", "rejected", "in_progress", "delivered", "canceled"] },
  tree: {
    or: [{ node: "OR", id: "OR-COG-001", title: "非日记式、实时共享记忆", status: "proposed" }],
    ir: [],
    feature: [{ node: "FEATURE", id: "F-COG-01", title: "自动认知沉淀", status: "delivered", or_refs: ["OR-COG-001"] }],
    sr: [{ node: "SR", id: "SR-01", title: "步末自动抽取式沉淀", status: "delivered", feature: "F-COG-01" }],
    ar: [{ node: "AR", id: "AR-01", title: "零手动成本", status: "delivered", feature: "F-COG-01" }],
  },
  tree_notes: { ir: "本仓无 IR 层真源" },
  internal_tasks: [{ node: "OR", id: "OR-COG-012", title: "内部任务-独立复跑", status: "proposed" }],
  requirements: [
  {
    id: "REQ-001", title: "需求看板", proposer: "总裁（陈菩提）",
    scenario: "看不到全局", value: "单一状态面", usercase: "打开面板看树",
    due: "2026-10-29", status: "ccb_review", ipd_track: "simplified",
    rev: "b370943fa9d29127",
    ccb_review: { accepted: null, accepted_version: "", note: "待 CCB 评审" },
    traceability: {
      analysis: [{ path: "docs/ipd/TR1/02-需求分析.md", anchor: "#R-COG-02", version: "V1.2", status: "delivered", owner_seat: "syseng", note: "n" }],
      architecture: [{ path: "docs/ipd/TR1/03-领域架构.md", anchor: "#C5", version: "V1.0", status: "delivered", owner_seat: "arch", note: "n" }],
      sysdesign: [{ path: "docs/03-ipd/TR2/C13交付物设计_V1_架构席.md", anchor: "§2", status: "delivered", owner_seat: "arch", note: "n" }],
      devdesign: [{ path: "reports/wo/WO-DEV-03.json", status: "delivered", owner_seat: "dev", note: "n" }],
      code: [{ path: "dptest:tools/dsh-plugins/vcompany-dashboards/lib/client.js", status: "delivered", owner_seat: "dev", note: "n" }],
      test: [{ path: "reports/cog-acceptance-result.json", status: "delivered", owner_seat: "test", note: "n" }],
      issues: [{ path: "reviews-site/data/annotations.jsonl#seq=12", status: "open", owner_seat: "qa", note: "n" }],
    },
  },
  {
    id: "REQ-002", title: "多AG并发看板系统", proposer: "VP（陈小九）",
    scenario: "多AG并行工作看不到单面状态", value: "并发统一状态面", usercase: "总裁/VP 打开看板看各AG进度",
    due: "2026-11-07", status: "accepted", ipd_track: "full", owner: "陈正飞",
    target_version: "V100R001C14", target_date: "2026-11-07",
    spec: "TR2 架构设计 V0.2",
    ccb_review: { verdict: "accepted", version: "V100R001C14", by: "陈小七（CCB）", at: "2026-11-01", note: "新形态 verdict" },
  },
  {
    id: "REQ-003", title: "需求看板（旧）", proposer: "陈正飞",
    scenario: "旧需求回归", value: "兼容", usercase: "旧需求回归验证",
    due: "2026-10-29", status: "delivered", ipd_track: "simplified",
    ccb_review: { accepted: true, accepted_version: "V100R001C13", by: "陈小七（CCB）", at: "2026-10-29", note: "旧形态 accepted" },
  }],
};

// REQ-014：需求树 4 层接口桩（OR → FEATURE → SR → AR，含空态与 orphans）
const TREE_RESP = {
  req: { id: "REQ-001" },
  roots: [
    {
      id: "OR-COG-001", title: "非日记式、实时共享记忆", status: "proposed",
      children: [
        {
          id: "F-COG-01", title: "自动认知沉淀", status: "delivered",
          children: [
            { id: "SR-01", title: "步末自动抽取式沉淀", status: "delivered", children: [
              { id: "AR-01", title: "零手动成本", status: "delivered", children: [] }
            ] },
            { id: "SR-02", title: "未分解SR", status: "proposed", children: [] }
          ]
        },
        { id: "F-COG-02", title: "未分解FEATURE", status: "proposed", children: [] }
      ]
    },
    { id: "OR-COG-002", title: "未分解OR", status: "proposed", children: [] }
  ],
  orphans: [{ id: "SR-99", title: "未锚定SR", status: "proposed", children: [] }],
  updated: "2026-10-31T00:00:00+08:00",
  rev: "a1b2c3d4e5f60718",
};
// REQ-014 ⑥：总裁待办桩（PresidentConsole 用）
const PRESIDENT_TODO = {
  items: [{ id: "ANN-12", title: "高严重度批注未闭环", status: "pending_president", severity: "high", owner: "陈克劳", note: "示例待裁决" }],
  updated: "2026-10-31T00:00:00+08:00",
};

globalThis.fetch = async (url) => {
  const path = String(url).replace("http://127.0.0.1:8300", "");
  if (path.startsWith("/api/requirement-tree")) {
    const m = path.match(/req=([^&]+)/);
    const rid = m ? decodeURIComponent(m[1]) : "";
    const body = rid === "REQ-003"
      ? { req: { id: "REQ-003" }, roots: [], orphans: [], updated: "2026-10-31T00:00:00+08:00", rev: "0000000000000000" }
      : TREE_RESP;
    return { ok: true, status: 200, json: async () => body };
  }
  const body = path.startsWith("/api/statusboard") ? STATUSBOARD
    : path.startsWith("/api/taskboard") ? TASKBOARD
    : path.startsWith("/api/resourceboard") ? RESOURCEBOARD
    : path.startsWith("/api/summary") ? SUMMARY
    : path.startsWith("/api/requirement-board") ? REQBOARD
    : path.startsWith("/api/usage") ? USAGE
    : path.startsWith("/api/routes") ? ROUTES
    : path.startsWith("/api/identity") ? (globalThis.__IDENTITY || { seat: "president", president: true, source: "default" })
    : path.startsWith("/api/president-todo") ? PRESIDENT_TODO : {};
  return { ok: true, status: 200, json: async () => body };
};

// ─── 极简 hooks 运行时（支持二遍渲染，让 useEffect 里的 fetch 结果进到渲染）──
let hookStore = { cells: [], cursor: 0, effects: [], timers: [] };
const elements = [];
const react = {
  createElement(type, props, ...children) {
    const el = { type, props: props || {}, children };
    elements.push(el);
    return el;
  },
  useState(init) {
    const i = hookStore.cursor++;
    if (!hookStore.cells[i]) hookStore.cells[i] = { v: init };
    const cell = hookStore.cells[i];
    const set = (nv) => { cell.v = typeof nv === "function" ? nv(cell.v) : nv; };
    return [cell.v, set];
  },
  useEffect(fn) { hookStore.cursor++; hookStore.effects.push(fn); },
  useCallback(fn) { hookStore.cursor++; return fn; },
  useMemo(fn) { hookStore.cursor++; return fn(); },
  useRef(v) { hookStore.cursor++; return { current: v }; },
  Fragment: "Fragment",
};

const jsx = (type, props) => {
  const el = { type, props: props || {}, children: [].concat((props || {}).children ?? []) };
  elements.push(el);
  return el;
};
const jsxRuntime = { jsx, jsxs: jsx, jsxDEV: jsx, Fragment: "Fragment" };
const prim = { Button: "Button", Badge: "Badge", Spinner: "Spinner", Input: "Input" };
const layout = { Stack: "Stack", Panel: "Panel", Scroll: "Scroll" };

const REQUIRABLE = {
  "react": react,
  "react/jsx-runtime": jsxRuntime,
  "@deepseek-ai/dsh-client-ui-primitives": prim,
  "@deepseek-ai/dsh-client-ui-layout": layout,
};

let factory = null;
globalThis.window = { __ModuleLoader__: { load: (m) => { factory = m.factory; } } };

await import("./lib/client.js");
assert.ok(factory, "client.js 没有调用 __ModuleLoader__.load —— 文件结构不对");

const mod = factory((name) => {
  if (REQUIRABLE[name]) return REQUIRABLE[name];
  throw new Error(`client.js require("${name}") —— 浏览器里没有这个模块`);
});

// ─── 1. 导出契约 ─────────────────────────────────────────────────
assert.strictEqual(typeof mod.apply, "function", "没有导出 apply");
assert.ok(Array.isArray(mod.inject), "没有导出 inject 数组");
assert.ok(mod.inject.includes("slots"), `inject 必须含 "slots"（当前: ${JSON.stringify(mod.inject)}）`);

// ─── 2. apply 注册 ───────────────────────────────────────────────
const registrations = [];
const ctx = {
  locale: { bind: () => {}, t: (k) => k },
  on: () => () => {},
  slots: {
    inject: (slot, fn) => {
      // 宿主语义：inject 只是「在 slot 就绪时执行 fn」，注册本身由 register 记账
      const r = typeof fn === "function" ? fn() : fn;
      if (r && typeof r.next === "function") r.next();   // generator 形式
    },
    register: (def, comp) => {
      registrations.push({ slot: def?.name ?? "unknown", item: { def, comp } });
      return { def, comp };
    },
  },
};
mod.apply(ctx);
// 2026-12-03 P2a：4 层重组 → 11 main（含 3 张合并页）+ 4 侧栏 = 15
assert.strictEqual(registrations.length, 15, `应注册 15 个槽位（11 panel + 4 sidebar），实际 ${registrations.length}`);
assert.ok(!registrations.some((r) => r.item?.def?.id === "CTX"), "侧栏不应再有 CTX（已并入资源能力页）");
// 规则看板必须在册（2026-11-04 总裁令：规则要在侧边栏可见）
assert.ok(registrations.some((r) => r.item?.def?.key === "RULE"), "应有规则面板 RB");
// P2a：侧栏 4 项固定（决策台/经营台/事务看板/资源能力），规则并入决策台当页签
const sideIds = registrations.filter((r) => r.item?.def?.name === "sidebar.panellist").map((r) => r.item.def.id);
assert.deepStrictEqual(sideIds.sort(), ["DECIDE", "OPS", "vcompany-resourceboard", "vcompany-taskboard"],
  `侧栏项不符（应 4 项）：${JSON.stringify(sideIds)}`);
const mainKeys = registrations.filter((r) => r.item?.def?.name === "main").map((r) => r.item.def.key);
for (const k of ["DECIDE", "OPS", "RULE", "vcompany-statusboard", "RB", "KB"]) {
  assert.ok(mainKeys.includes(k), `缺少 main 面板: ${k}`);
}

const panels = {};
for (const r of registrations) {
  const key = r.item?.def?.key ?? r.item?.key ?? r.item?.name;
  if (key && typeof r.item?.comp === "function") panels[key] = r.item.comp;
}
for (const k of ["vcompany-taskboard", "vcompany-statusboard", "vcompany-resourceboard", "RB", "PT", "AL"]) {
  assert.ok(panels[k], `缺少 panel 注册: ${k}`);
}
console.log(`apply OK · 注册 ${registrations.length} 槽位 · panels=${Object.keys(panels).join(",")}`);

// ─── 3+4. 渲染（两遍：首遍 loading，二遍带真实 payload）──────────────
function textOf(node) {
  if (node === null || node === undefined || node === false) return "";
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(textOf).join(" ");
  // 组件的可见文本既可能走 children，也可能走 label/value 这类字符串 prop（FormRow）
  const props = node.props || {};
  const bits = [node.type, props.children, props.label, props.value, props.title];
  return bits.map(textOf).join(" ");
}

// 2026-12-03：资源页 = 上下文段 + 产能段（两个子组件），textOf 不下钻函数组件 ⇒ 显式补渲染
async function renderTree(Component) {
  const base = await renderTwice(Component);
  const kids = elements.filter((e) => e && typeof e.type === "function").map((e) => e.type);
  let extra = "";
  for (const k of kids) {
    if (k === Component) continue;
    const r = await renderTwice(k);
    extra += " " + r.second.text;
  }
  return { text: base.second.text + " " + extra };
}

async function renderTwice(Component) {
  hookStore = { cells: [], cursor: 0, effects: [], timers: [] };
  const render = () => {
    hookStore.cursor = 0;
    hookStore.effects = [];
    elements.length = 0;
    const el = Component({ sessionId: "s-test", props: {}, open: true });
    return { el, text: textOf(el), effects: hookStore.effects.slice() };
  };
  const first = render();                                  // loading 态
  const firstHooks = hookStore.cursor;
  for (const fn of first.effects) { const r = fn(); if (r && r.then) await r; }
  await new Promise((r) => realSetTimeout(r, 0));           // 让 .then/.finally 落地
  const second = render();                                 // 带数据
  const secondHooks = hookStore.cursor;
  // 2026-12-03 加：hook 数必须跨渲染稳定——不然真实 React 抛 #310
  // （"Rendered more hooks than during the previous render"），表现为整页空白。
  // 事故：PresidentConsole 的 cardState 写在 early-return 之后，首帧 5 个 hook、次帧 6 个。
  assert.strictEqual(secondHooks, firstHooks,
    `${Component.name || "组件"} hook 数跨渲染不稳定（loading=${firstHooks} → data=${secondHooks}）：`
    + "有 useState/useEffect 写在 early-return 之后，真实运行会抛 React #310");
  return { first, second };
}

// ─── REQ-014：交互渲染（点击按钮 → 后续渲染），naive 运行时支持 ────────────
async function renderInteract(Component, clicks) {
  hookStore = { cells: [], cursor: 0, effects: [], timers: [] };
  const pass = () => {
    hookStore.cursor = 0;
    hookStore.effects = [];
    elements.length = 0;
    return Component({ sessionId: "s-test", props: {}, open: true });
  };
  pass();
  for (const fn of hookStore.effects) { const r = fn(); if (r && r.then) await r; }
  await new Promise((r) => realSetTimeout(r, 0));
  let el = pass();                                   // 二遍：带数据
  for (const label of (clicks || [])) {
    const btn = elements.find((e) => e && e.type === "button" && String((e.props && e.props.children) || "").includes(label));
    assert.ok(btn, `找不到按钮: ${label}`);
    if (btn.props && typeof btn.props.onClick === "function") btn.props.onClick();
    await new Promise((r) => realSetTimeout(r, 0));
    el = pass();                                     // 点击后重渲染
  }
  return textOf(el);
}

// ─── 6. 需求看板（WO-DEV-03）专项断言 ───────────────────────────
{
  // 需求看板组件（嵌在事务看板「需求」tab 内）单独渲染验证
  // 深链 #req=REQ-001 ⇒ 首屏自动展开追溯链（§4 渲染契约），据此断言七环 label
  globalThis.location.hash = "#req=REQ-001";
  const rb = await renderTwice(mod.__panels.ReqBoard);
  const t = rb.second.text;
  for (const must of ["需求看板", "OR-COG-001", "F-COG-01", "SR-01", "AR-01",
                      "REQ-001", "总裁（陈菩提）", "CCB 接纳"]) {
    assert.ok(t.includes(must), `需求看板缺内容: ${must}`);
  }
  // ① 五要素按列：表头必须出现
  for (const col of ["ID", "标题", "提出者", "场景", "价值", "用例", "截止", "状态", "CCB 接纳", "IPD 路径", "追溯链"]) {
    assert.ok(t.includes(col), `提单表缺列头: ${col}`);
  }
  // ② 树层级缩进标记（▸ / └ / ·）
  for (const mark of ["▸", "└", "·"]) {
    assert.ok(t.includes(mark), `需求树缺层级标记: ${mark}`);
  }
  // ③ internal_tasks 不进需求树，单独区域
  assert.ok(t.includes("内部任务（非需求"), "缺内部任务独立区域");
  assert.ok(t.includes("OR-COG-012"), "内部任务未渲染");
  assert.ok(t.includes("delivered") && t.includes("ccb_review"), "需求看板缺状态徽章（delivered/ccb_review）");
  for (const must of ["追溯链", "7/7 环", "交付件 7"]) {
    assert.ok(t.includes(must), `需求看板缺追溯链摘要: ${must}`);
  }
  for (const ring of ["需求分析", "架构设计", "系统设计", "开发设计", "代码", "测试", "问题单"]) {
    assert.ok(t.includes(ring), `追溯链缺环 label: ${ring}`);
  }
  assert.ok(t.includes("收起") || t.includes("展开"), "追溯链缺展开/收起按钮");
  console.log(`  ✓ 需求看板：树节点+提单+状态徽章+追溯链 7 环（深链展开）渲染 OK（${t.length} 字）`);
  globalThis.location.hash = "";
}

for (const [key, Comp] of Object.entries(panels)) {
  const r = await renderTwice(Comp);
  assert.ok(r.second.text.length > 0, `${key} 渲染为空`);
  console.log(`  ✓ 渲染 ${key}（二遍文本 ${r.second.text.length} 字）`);
}

// 2026-12-04 总裁：「怎么又不一致呢，必须一致啊」——所有面板统一为 8300 页面 iframe 壳，
// 插件里不再保留第二套渲染。这里逐个断言「壳指向哪张 8300 页」，页内内容由 8300 自己的判据管。
{
  const shells = [
    ["vcompany-taskboard", "taskboard.html"],
    ["vcompany-statusboard", "statusboard.html"],
    ["RB", "reqboard.html"],
    ["PT", "todo.html"],
    ["CTX", "resource.html?embed=1#ctx"],
    ["AL", "annotation.html"],
  ];
  for (const [k, file] of shells) {
    await renderTwice(panels[k]);
    const frames = elements.filter((e) => e && e.type === "iframe");
    assert.strictEqual(frames.length, 1, `${k} 应为单个 iframe 壳（实际 ${frames.length} 个）`);
    const src = String(frames[0].props.src || "");
    assert.ok(src.includes("127.0.0.1:8300/" + file), `${k} 壳未指向 8300/${file}：${src}`);
    assert.ok(src.includes("embed=1"), `${k} 壳未带 embed=1`);
  }
  console.log("  ✓ 事务看板/项目状态/需求看板/总裁台 = 8300 iframe 壳（页面只在 8300 实现）");
  // 知识库(8767) / 规则(8768) 是独立服务，同样是壳
  for (const [k, port] of [["KB", "8767"], ["RULE", "8768"]]) {
    await renderTwice(panels[k]);
    const frames = elements.filter((e) => e && e.type === "iframe");
    assert.strictEqual(frames.length, 1, `${k} 应为单个 iframe 壳`);
    assert.ok(String(frames[0].props.src || "").includes("127.0.0.1:" + port), `${k} 壳未指向 ${port}`);
  }
  console.log("  ✓ 知识库(8767)/规则(8768) = iframe 壳");
}

// 2026-12-03 总裁 16:19 口径：三张合并页只在 8300 实现，3081 只挂 iframe 壳
// ⇒ 这里断言「壳指向哪个 8300 页面」，不再断言页内内容（内容由 8300 自己的判据管）
{
  const cases = [
    ["DECIDE", "decide.html"],
    ["OPS", "ops.html"],
    ["vcompany-resourceboard", "resource.html"],
  ];
  for (const [k, file] of cases) {
    await renderTwice(panels[k]);
    const frames = elements.filter((e) => e && e.type === "iframe");
    assert.strictEqual(frames.length, 1, `${k} 应为单个 iframe 壳（实际 ${frames.length} 个；页面实现只在 8300）`);
    const src = String(frames[0].props.src || "");
    assert.ok(src.includes("127.0.0.1:8300/" + file), `${k} 壳未指向 8300/${file}：${src}`);
    assert.ok(src.includes("embed=1"), `${k} 壳未带 embed=1（8300 页会渲染成整页带批注浮层）`);
  }
  console.log("  ✓ 三张合并页为 8300 iframe 壳（decide/ops/resource · 均带 embed=1）");
}

// ─── 7. RequirementBoard12（REQ-014 TR2）专项断言 ──────────────────
{
  globalThis.__IDENTITY = { seat: "president", president: true, source: "default" };
  globalThis.location.hash = "#req=REQ-001,REQ-003";
  const t = await renderInteract(mod.__panels.RequirementBoard12, []);
  // ② 12 列列名（总裁原话，第 10 列 = 计划交付版本+时间）
  for (const col of ["ID", "标题", "状态", "价值", "场景", "usercase", "提出人", "提出时间", "责任人", "计划交付版本+时间", "规格", "CCB"]) {
    assert.ok(t.includes(col), `12 列缺列头: ${col}`);
  }
  assert.ok(t.includes("3 条需求"), "需求计数不符（应为 3 条）");
  // ⑧ board_rev + 更新时间
  assert.ok(t.includes("board_rev b370943f"), "header 缺 board_rev");
  assert.ok(t.includes("更新 2026-10-29 01:00"), "header 缺更新时间");
  // ① CCB 双形态（新 verdict / 旧 accepted / null+note）
  assert.ok(t.includes("已接纳 · V100R001C14"), "CCB 新形态（verdict）渲染错");
  assert.ok(t.includes("已接纳 · V100R001C13"), "CCB 旧形态（accepted）渲染错");
  assert.ok(t.includes("待评审"), "CCB null+note 形态渲染错");
  // 计划交付版本+时间合并列（REQ-002: target_version+target_date）
  assert.ok(t.includes("V100R001C14 / 2026-11-07"), "计划交付版本+时间列未合并 target_version/target_date");
  // ⑤ 4 层树（OR → FEATURE → SR → AR）+ 空态 + orphans（深链展开 REQ-001）
  assert.ok(t.includes("需求树（OR → FEATURE → SR → AR）"), "树区标题缺失");
  assert.ok(t.includes("OR-COG-001 · 非日记式、实时共享记忆"), "OR 层节点缺失");
  assert.ok(t.includes("F-COG-01 · 自动认知沉淀"), "FEATURE 层节点缺失");
  assert.ok(t.includes("SR-01 · 步末自动抽取式沉淀"), "SR 层节点缺失");
  assert.ok(t.includes("AR-01 · 零手动成本"), "AR 层节点缺失");
  assert.ok(t.includes("未分解（可 + SR/AR）"), "OR 空态提示缺失");
  assert.ok(t.includes("未分解（可 + AR）"), "FEATURE 空态提示缺失");
  assert.ok(t.includes("未锚定节点（orphans）： SR-99"), "orphans 区缺失");
  // REQ-003 空 roots → 「未挂 OR（先 attach）」
  assert.ok(t.includes("未挂 OR（先 attach）"), "REQ-003 空 roots 空态缺失");
  // ③ 五要素表单工具条（按钮）
  assert.ok(t.includes("＋ 新需求（五要素）"), "五要素表单入口缺失");
  // ④ 行内编辑入口 + base_rev 提示
  assert.ok(t.includes("行内编辑（9 字段）"), "行内编辑入口缺失");
  assert.ok(t.includes("base_rev=b370943fa9d29127"), "行内编辑缺 base_rev（取自 GET）提示");
  console.log("  ✓ 12 列看板：列名+CCB 双形态+board_rev+4 层树+空态+orphans+表单入口 OK");
  // 交互：展开表单 + 行内编辑
  const t2 = await renderInteract(mod.__panels.RequirementBoard12, ["新需求", "行内编辑"]);
  for (const f of ["标题", "提出人", "需求场景", "需求价值", "usercase", "希望交付时间", "提交"]) {
    assert.ok(t2.includes(f), `五要素表单缺字段: ${f}`);
  }
  assert.ok(t2.includes("保存") && t2.includes("取消"), "行内编辑缺保存/取消");
  globalThis.location.hash = "";
  delete globalThis.__IDENTITY;
}

// ─── 8. PresidentConsole /api/identity 门控（REQ-014 ⑥）──────────────
{
  globalThis.__IDENTITY = { seat: "president", president: true, source: "default" };
  const p1 = (await renderTwice(mod.__panels.PresidentConsole)).second.text;
  assert.ok(p1.includes("裁决："), "总裁身份应显示裁决选项");
  assert.ok(p1.includes("同意"), "总裁身份应显示同意按钮");
  assert.ok(p1.includes("驳回"), "总裁身份应显示驳回按钮");
  assert.ok(p1.includes("ANN-12"), "待办卡片未渲染");
  globalThis.__IDENTITY = { seat: "chenzhengfei", president: false, source: "header" };
  const p2 = (await renderTwice(mod.__panels.PresidentConsole)).second.text;
  assert.ok(!p2.includes("裁决："), "非总裁身份不得显示裁决选项");
  assert.ok(!p2.includes("同意"), "非总裁身份不得显示同意按钮");
  assert.ok(p2.includes("chenzhengfei"), "非总裁应展示当前身份");
  assert.ok(p2.includes("门控"), "非总裁应展示门控提示");
  delete globalThis.__IDENTITY;
  console.log("  ✓ PresidentConsole：/api/identity 门控 OK（president→按钮 / 非总裁→隐藏）");
}

console.log("✅ 客户端半体冒烟测试通过");
