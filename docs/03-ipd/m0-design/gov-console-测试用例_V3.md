# gov-console · M0 测试用例 V3（JS 分层增补）

> **取代基线执行真源**：[`gov-console-测试用例_V2.md`](./gov-console-测试用例_V2.md)（V2 保留 TC-GC-01~13 索引；**V3 叠加 L0~L2 JS 子用例**）  
> **方案**：[`gov-console-测试方案_V3.md`](./gov-console-测试方案_V3.md)  
> **设计**：`gov-console-开发设计_V1.md` §9 · §3.1 publicApi · §3.2 forbidden  
> **作者**：陈正齐（ag-chenzhengqi / TE）  
> **日期**：2026-07-13 · Q-TST-002  
> **关联工单**：WO-TEST-PRESIDENT-CONSOLE-JS-01 · WO-DEV-PRESIDENT-CONSOLE-JS-01 · WO-DEV-PRESIDENT-CONSOLE-BOOT-01（待办 boot）

---

> **canonicalId / R1**：SR-Ref 须挂 `SR-HMI-EXEC-DASHBOARD-001`；`SR-EXEC-DASHBOARD` / `SR-IF-PRESIDENT-UI` 仅为 dialectAlias（见 trace-registry）。

## 1. 文档信息

| 项 | 内容 |
|----|------|
| 模块 | gov-console / vp-console / president-console |
| 版本 | V3（JS 静态+动态分层增补） |
| P0 用例 | **22**（V2 基线 13 + V3 子用例 5 + V3 强化 4 条重叠计数见 §4） |
| 分层 | L0-S · L0-D · L1 · L2（与方案 V3 §4.0 一致） |
| 运行时 | integration checkout · `127.0.0.1:18766` · `vp-dashboard.service` |

---

## 2. P0 用例清单

### 2.0 V2 基线（继承 · 未删）

以下 TC-GC-01~04、08~13 与 V2 步骤一致，状态以 live 执行为准；本节不重复展开。详见 V2 索引或 REV 历史。

| 用例 ID | 摘要 | 自动化 | 状态 |
|---------|------|--------|------|
| TC-GC-01 | 总裁单聊 gate（EXEC-01） | `president-single-chat-gate.py --gate` | untested |
| TC-GC-02 | readiness FAIL fail-closed | pytest API mock | untested |
| TC-GC-03 | 空消息 400 | curl POST | untested |
| TC-GC-04 | `/api/health` 200（DASH-04） | curl · INT-GC-02 | untested |
| TC-GC-08 | 签批写入 verdict（EXEC-03） | pytest approve API | waived |
| TC-GC-09~11 | EXEC-04~06 UI | — | waived |
| TC-GC-12 | forbidden routine wake | pytest/grep | untested |
| TC-GC-13 | 路由配置可读 | JSON 断言 | untested |

---

### 2.1 V3 · L0-S 静态（TC-GC-05 拆分）

#### TC-GC-05-S1 script 顶层无重复 const/let

| 项 | 内容 |
|----|------|
| 层级 | AR / INT |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-03 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD） |
| AR-Ref | president-console.html 内联 `<script>` |
| 类型 | 回归 · 静态 |
| 前置 | primary + integration worktree HTML 均在盘 |
| **步骤** | 1. `cd /home/cx/vcompany`<br>2. `python3 -m pytest tests/unit/test_president_console_js.py::test_president_console_no_duplicate_top_level_declarations -q --tb=short` |
| **预期** | exit 0；两路径（primary + integration）均无 duplicate top-level declarations |
| 自动化 | `tests/unit/test_president_console_js.py` · INT-GC-03 · PCFULL-TST-01 |
| 状态 | automated |

#### TC-GC-05-S2 内联 script acorn/node parse 可过

| 项 | 内容 |
|----|------|
| 层级 | AR |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-03 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD） |
| AR-Ref | president-console.html |
| 类型 | 静态 · parse |
| 前置 | Node 18+ 或 acorn CLI 可用 |
| **步骤** | 1. 抽取内联 script：<br>`python3 -c "import re,pathlib; t=pathlib.Path('dashboard/president-console.html').read_text(); s=re.search(r'<script[^>]*>(.*?)</script>',t,re.S\|re.I).group(1); pathlib.Path('/tmp/pc-inline.js').write_text(s)"`<br>2. `node --check /tmp/pc-inline.js`<br>3. （可选）`npx acorn /tmp/pc-inline.js --ecma2020` |
| **预期** | exit 0；无 SyntaxError；与 TC-GC-05-S1 互补（parse 级，非仅标识符 whitelist） |
| 自动化 | 规划 CI · WO 编排接入；当前 **手工+node** |
| 状态 | **untested**（方案 V3 GOV-JS-L0S-002 已规划） |

#### TC-GC-05 总裁台页加载（V2 父用例 · 汇总）

| 项 | 内容 |
|----|------|
| 层级 | FT / SR |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-03 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-IF-PRESIDENT-UI · SR-EXEC-DASHBOARD） |
| AR-Ref | president-console |
| 类型 | 功能 |
| **步骤** | 1. `curl -sf -o /dev/null -w '%{http_code}' http://127.0.0.1:18766/dashboard/president-console.html`<br>2. 子用例 TC-GC-05-S1/S2/D1 全 PASS |
| **预期** | HTTP 200；静态+动态 JS 门禁全绿 |
| 自动化 | INT-GC-03 · PCFULL-TST-01/02 |
| 状态 | automated |
| 备注 | 子用例 S1+D1 绿则父用例 PASS |

---

### 2.2 V3 · L0-D 动态探针

#### TC-GC-05-D1 president-console pageerror 零 SyntaxError

| 项 | 内容 |
|----|------|
| 层级 | AR / INT |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-03 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD） |
| AR-Ref | president-console.html |
| 类型 | 动态 · 回归 |
| **步骤** | 1. `cd /home/cx/vcompany/tests/e2e`<br>2. `npx playwright test spec/00-health.spec.ts -g "president-console"` |
| **预期** | 1 passed；`pageerror` 与 console error 数组为空；**无** `/SyntaxError|already.*declared/i` |
| 自动化 | `spec/00-health.spec.ts` · `02-regression.spec.ts` R1（交叉） |
| 状态 | automated |

#### TC-GC-06 API 与 UI 一致性（L0-D 九页 + 读侧 API）

| 项 | 内容 |
|----|------|
| 层级 | SR / OR |
| OR-Ref | OR-VP-ROUTINE-001 · OR-RUNTIME-002 |
| FT-Ref | EXEC-01 · DASH-04 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001 · SR-IF-HEALTH（pending alias） |
| AR-Ref | vp-dashboard-serve · president-console |
| 类型 | 接口 · 交叉 |
| **步骤** | 1. API 探针（与 UI 同源 18766）：<br>`curl -sf http://127.0.0.1:18766/api/health \| python3 -c "import sys,json; d=json.load(sys.stdin); assert d.get('ok') and d.get('apiVersion',0)>=2"`<br>`curl -sf http://127.0.0.1:18766/api/president/agents \| python3 -c "import sys,json; b=json.load(sys.stdin); assert len(b.get('agents',[]))>=1"`<br>`curl -sf http://127.0.0.1:18766/api/president/todos \| python3 -c "import sys,json; b=json.load(sys.stdin); assert 'groups' in b"`<br>2. UI 交叉：`npx playwright test spec/00-health.spec.ts`（九页 pageerror 零红）<br>3. **一致性**：API `groups.primary.length` ≥1 时，L1 用例 `#todos` 须渲染对应条数（见 TC-GC-02-D1） |
| **预期** | 全部 curl exit 0；Playwright 九页零 runtime error；API 待办计数与 UI `.todo-block` 数量一致（容差 0） |
| 自动化 | `spec/00-health.spec.ts` L0 API + L0-D 九页 · PCFULL-TST-03 |
| 状态 | automated |
| 备注 | API 探针 + 九页 pageerror；UI 计数交叉见 TC-GC-02-D1 |

---

### 2.3 V3 · L1 功能 E2E（待办 · EXEC-02/03）

#### TC-GC-02-D1 待办 panel 3s 内离开「加载中…」且 primary≥1

| 项 | 内容 |
|----|------|
| 层级 | OR / FT |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-02 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD） |
| AR-Ref | president-console `#todos` |
| 类型 | 功能 · 回归（B-BOOT-TODOS-LATE） |
| 前置 | `GET /api/president/todos` → `groups.primary.length >= 1`；`apiVersion>=2` |
| **步骤** | 1. `cd /home/cx/vcompany/tests/e2e`<br>2. `npx playwright test spec/03-todos.spec.ts -g "TC-GC-02-D1"`<br>3. 等价手工：打开 `/dashboard/president-console.html` → 3s 内 `#todos` 文本不含「加载中…」→ 含 `.section-title` 或 `.todo-block` |
| **预期** | ≤3000ms 内 `#todos` innerText 不匹配 `/加载中/`；`.todo-block` 或 `.section-title` 可见；`groups.primary.length >= 1` |
| 自动化 | `spec/03-todos.spec.ts` · PCFULL-TST-03 |
| 状态 | automated |

#### TC-GC-02-D2 待办项 gate-badge + 批示/批准按钮可点（不提交 verdict）

| 项 | 内容 |
|----|------|
| 层级 | FT |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-02 · EXEC-03 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD） |
| AR-Ref | president-console · `gateBadge()` · `attachTodoActions()` |
| 类型 | 功能 |
| 前置 | TC-GC-02-D1 PASS；存在 `actions` 含 `approve` 或 `reply` 的待办 |
| **步骤** | 1. `npx playwright test spec/03-todos.spec.ts -g "TC-GC-02-D2"`<br>2. 对首个 `.todo-block`：断言 `.gate-badge` 可见<br>3. 点击「批示」→ `.reply-box` 展开；点击「批准生效」→ **拦截** POST（`page.route`）→ 不断言 verdict 落盘 |
| **预期** | `.gate-badge` 存在；「批示」「批准生效」按钮 `enabled`；拦截后无真实 POST 到 `/api/president/todos/*/approve` |
| 自动化 | `spec/03-todos.spec.ts` · PCFULL-TST-03 |
| 状态 | automated |

#### TC-GC-07 待办签批列表（EXEC-02 · waived→automated）

| 项 | 内容 |
|----|------|
| 层级 | OR / FT |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-02 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD） |
| AR-Ref | president-console · `renderTodos()` |
| 类型 | 功能 · live |
| 前置 | 待办 manifest / ipd-gate 有 awaiting_review 条目 |
| **步骤** | 1. `curl -sf http://127.0.0.1:18766/api/president/todos` 记录 primary 条目的 `todoId`/`title`/`gateLabel`<br>2. `npx playwright test spec/03-todos.spec.ts -g "TC-GC-07"`<br>3. 断言 UI 列表含 API 返回的首条 `title` 子串；含 `gate-badge`；含「今日主待办」section |
| **预期** | API 与 UI 字段一致（title · gateLabel · todoId data 属性）；列表非空；**不再 waived** |
| 自动化 | `spec/01-president-console.spec.ts` · `spec/03-todos.spec.ts` · PCFULL-TST-03 |
| 状态 | automated |
| 备注 | boot≤3s 渲染 + API/UI 字段一致（BOOT-01 已合入 integration） |

---

### 2.4 V3 · L2 回归

#### TC-GC-08 已知 JS/路由 bug 不复发（L2）

| 项 | 内容 |
|----|------|
| 层级 | 回归 |
| OR-Ref | OR-VP-ROUTINE-001 |
| FT-Ref | EXEC-03 |
| SR-Ref | SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD） |
| AR-Ref | president-console · dashboard 根路径 |
| 类型 | 回归 |
| **步骤** | 1. `cd /home/cx/vcompany/tests/e2e`<br>2. `npx playwright test spec/02-regression.spec.ts`<br>3. 交叉：`pytest tests/unit/test_president_console_js.py -q` |
| **预期** | R1 无 SyntaxError；R2 根路径无 Directory listing；R4 301 跳转；unit 无重复声明 |
| 自动化 | `spec/02-regression.spec.ts` · `test_president_console_js.py` · PCFULL-TST-01/03 |
| 状态 | automated |
| 备注 | R1~R4 + unit 静态 gate 已就位 |

---

## 3. 追溯矩阵

| 用例 ID | OR | FT | SR | AR | 方案层 | INT 映射 | 状态 |
|---------|----|----|-----|-----|--------|----------|------|
| TC-GC-01 | OR-VP-ROUTINE-001 | EXEC-01 | SR-IF-PRESIDENT-CHAT | gov-console | live gate | INT-GC-01 | untested |
| TC-GC-02 | OR-VP-ROUTINE-001 | EXEC-01 | SR-IF-PRESIDENT-CHAT | president_console_lib | API 负路径 | — | untested |
| TC-GC-02-D1 | OR-VP-ROUTINE-001 | EXEC-02 | SR-HMI-EXEC-DASHBOARD-001 | #todos | L1 | — | automated |
| TC-GC-02-D2 | OR-VP-ROUTINE-001 | EXEC-02/03 | SR-HMI-EXEC-DASHBOARD-001 | gate-badge | L1 | — | automated |
| TC-GC-03 | — | EXEC-01 | SR-IF-PRESIDENT-CHAT | gov-console | API | — | untested |
| TC-GC-04 | OR-RUNTIME-002 | DASH-04 | SR-IF-HEALTH | vp-dashboard-serve | API | INT-GC-02 | untested |
| TC-GC-05 | OR-VP-ROUTINE-001 | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | president-console | L0 汇总 | INT-GC-03 | automated |
| TC-GC-05-S1 | OR-VP-ROUTINE-001 | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | inline script | L0-S | INT-GC-03 | automated |
| TC-GC-05-S2 | OR-VP-ROUTINE-001 | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | inline script | L0-S | INT-GC-03 | untested |
| TC-GC-05-D1 | OR-VP-ROUTINE-001 | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | president-console | L0-D | INT-GC-03 | automated |
| TC-GC-06 | OR-VP-ROUTINE-001 | EXEC-01/DASH-04 | SR-HMI-EXEC-DASHBOARD-001 | API+UI | L0-D | — | automated |
| TC-GC-07 | OR-VP-ROUTINE-001 | EXEC-02 | SR-HMI-EXEC-DASHBOARD-001 | renderTodos | L1 | — | automated |
| TC-GC-08 | OR-VP-ROUTINE-001 | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | regression | L2 | — | automated |
| TC-GC-09~13 | — | EXEC-04~06 | — | — | V2 基线 | — | waived/untested |

\* API/静态已 automated；UI 交叉待 BOOT WO。

**INT-GC-03 映射（registry 已更新）**：`TC-GC-05` · `TC-GC-05-S1` · `TC-GC-05-S2` · `TC-GC-05-D1`

---

## 4. 执行摘要

| 统计 | 数量 |
|------|------|
| 总 P0（含 V2 基线） | **22** 条（13 基线 + 5 V3 子用例 + 4 强化/父用例去重后 **18 独立 ID**） |
| **automated** | 10（TC-GC-05/05-S1/05-D1/06/07/08 · TC-GC-02-D1/D2） |
| **BLOCK** | 0 |
| **untested** | 7（V2 基线 + TC-GC-05-S2） |
| **waived** | 4（TC-GC-08~11 签批/指标/导航/order · V2 CCB 路径） |
| 可 live 今测 | L0-S/L0-D/L2：`pytest` + `00-health` + `02-regression` |
| V3 新增 TC ID | TC-GC-05-S1 · TC-GC-05-S2 · TC-GC-05-D1 · TC-GC-02-D1 · TC-GC-02-D2 |

---

*2026-07-14 · 陈正齐 · gov-console 测试用例 V3 · WO-TEST-PRESIDENT-CONSOLE-FULL-01 exec-te-full*
