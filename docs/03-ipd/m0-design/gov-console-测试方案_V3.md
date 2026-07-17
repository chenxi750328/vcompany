# gov-console · 测试方案 V3（JS 分层增补）

> **取代**：[gov-console-测试方案_V2.md](./gov-console-测试方案_V2.md)（V2 保留 OR/FT/SR 基线；**V3 增补前端 JS 静态+动态分层**）  
> **配套用例真源**：[gov-console-测试用例_V2.md](./gov-console-测试用例_V2.md)（V3 规划 TC-GC-05~08；用例正文由 `vc-test-case-author` 同步增补）  
> **关联工单**：WO-TEST-PRESIDENT-CONSOLE-JS-01 · WO-DEV-PRESIDENT-CONSOLE-JS-01  
> **设计真源**：`docs/03-ipd/VC-V1-需求分析和系统设计.md` §SR-HMI-EXEC-DASHBOARD-001（dialectAlias `SR-EXEC-DASHBOARD`）· `dashboard/president-console.html`  
> **canonicalRefs**：OR-VP-ROUTINE-001 · OR-HMI-001 · FT-VP-ROUTINE-001 · FT-HMI-EXECUTIVE-001 · SR-HMI-EXEC-DASHBOARD-001 · AR-COMP-DASHBOARD-001  

> **E2E 交付**：`data/human-vp/inbox/chenkelao-PlaywrightE2E交付+第二JS语法错-20260713.json`  
> **作者**：陈正齐（ag-chenzhengqi）  
> **日期**：2026-07-13  
> **CHECKLIST**：`data/role-standards/checklists/test-v1.json`

---

## 1. 文档信息

| 项 | 内容 |
|----|------|
| 测试对象 | FT-VP-ROUTINE-001 / FT-HMI-EXECUTIVE-001（alias FT-EXEC-02/03）· SR-HMI-EXEC-DASHBOARD-001（alias SR-EXEC-DASHBOARD）· AR-COMP-DASHBOARD-001 |
| 版本 | V3（JS 分层增补；V2 非废弃，本版叠加 L0~L2 前端门禁） |
| 作者 | 陈正齐（ag-chenzhengqi / TE） |
| 关联工单 | WO-TEST-PRESIDENT-CONSOLE-FULL-01 · WO-DEV-PRESIDENT-CONSOLE-JS-01 · WO-DEV-PRESIDENT-CONSOLE-BOOT-01 |
| 关联 OR | OR-VP-ROUTINE-001 · OR-HMI-001（总裁人机接口） |
| 开发设计引用 | `dashboard/president-console.html` · `scripts/president_console_lib.py` · `scripts/president_todos_lib.py` |
| 运行时绑定 | integration：`/home/cx/.cursor/worktrees/integration-m0-runtime` · 18766 `vp-dashboard.service` |
| 盘证 inbox | `data/human-vp/inbox/chenkelao-PlaywrightE2E交付+第二JS语法错-20260713.json` |

---

## 2. 业界测试规范 CHECKLIST（必填）

| 规范 ID | 处置 | 证据章节 | 理由 | 评审确认 |
|---------|------|----------|------|----------|
| TST-SCOPE-01 | follow | §3 | V3 范围 = V2 基线 + JS 四层；与 `president-console.html` public 行为对齐 | 待 REV |
| TST-TRACE-01 | follow | §9 + 用例 TC-GC-05~08 | §9 每行 ≥1 TC；TC-GC-05~08 绑定 OR/FT/SR | 待 REV |
| TST-LAYER-01 | follow | §4 · §4.1 | 显式 L0-S/L0-D/L1/L2 + OR/FT/SR/AR 映射 | 待 REV |
| TST-FAIL-01 | follow | §4.1 L0-S · §6.2 | 重复声明/语法错 = FAIL；apiV2 未就绪不得静默 PASS | 待 REV |
| TST-LIVE-01 | follow | §4.2 · §6.1 | live gate 命令一字不差；Playwright 不替代 `m0-test-exec-gate` | 待 checker |
| Q-TST-001 | 适用 | 本文件 §1~§9 | 方案落盘交付 | 待 REV |
| Q-TST-002 | 适用 | 配套用例 V2+V3 增补 | TC-GC-05~08 状态机（untested→automated） | 待 REV |
| Q-TST-003 | follow | §4.2 · §6.1 | 机械 exec：pytest + Playwright + gate 脚本 | 待 checker |

---

## 3. 测试范围与目标

### 3.1 在范围内

| 范围 ID | 说明 | V3 新增/强化 |
|---------|------|--------------|
| president-console.html | 总裁台单页应用（内联 JS + `/api/president/*`） | **L0~L2 全分层** |
| `/api/president/todos` | 待办分组 primary/secondary/orders | L1 待办渲染 + 批示按钮 |
| `/api/president/agents` · `/api/health` | apiV2 探测与 AG 列表 | boot 时序（apiV2 先于 refresh） |
| `/api/president/messages` · `/api/president/orders` | 聊天区与总裁令 | L1 骨架（V2 延续） |
| dashboard 九页 JS 健康 | 见 `tests/e2e/spec/00-health.spec.ts` DASHBOARD_PAGES | **L0-D pageerror 九页** |
| Playwright E2E 套件 | `tests/e2e/spec/{00,01,02}-*.spec.ts` | 陈克劳 2026-07-13 交付 |
| pytest 静态 JS | `tests/unit/test_president_console_js.py` | **L0-S 顶层 const/let** |
| INT-GC-03 | 集成层复用 unit 逻辑 | 映射 TC-GC-05 |
| live exec gate | `m0-test-exec-gate.py` · `president-single-chat-gate.py` | V2 延续，不删 |

#### 3.1.1 盘证缺陷（写入范围，驱动 TC-GC-06~08）

| 缺陷 ID | 现象 | 机制（代码/运行） | 盘证 |
|---------|------|-------------------|------|
| B-BOOT-TODOS-LATE | 待办 API 有数据，UI 长时间「加载中…」 | `bootConsole()` 先 `await refresh()`（L1286），`loadAgents()` 并行未 await；`refresh()` 内 `renderTodos` 仅在 `apiV2===true`（L1206）执行；`apiV2` 由 `loadAgents()` 读 `/api/health` 设置（L855）。首次 refresh 时 `apiV2` 仍为 false → `#todos` 保持初始 HTML「加载中…」。下一次 `refreshSafe` 由 `setInterval(..., 15000)`（L1319）触发 → **约 15~16s 才 renderTodos** | 总裁台实测 + `president-console.html` L1283~1319 |
| B-FRONTEND-DOUBLE-DECLARE-01 | `dispatchProgressEl` 重复 const → SyntaxError | 同 script 块重复顶层声明 | inbox 陈克劳 R1 回归 |
| B-FRONTEND-DOUBLE-DECLARE-02 | `meetingCandidates` 重复 let → SyntaxError | 同类病，肉眼 grep 漏检 | `data/human-vp/inbox/chenkelao-PlaywrightE2E交付+第二JS语法错-20260713.json` |
| B-ROOT-DIR-LISTING | 根路径显示目录列表 | SimpleHTTP 默认行为 | `02-regression.spec.ts` R2 |

### 3.2 在范围外

| 排除项 | 理由 |
|--------|------|
| 修改 `president-console.html` 生产代码 | 本 WO 为测试方案；修复归 WO-DEV-PRESIDENT-CONSOLE-JS-01 |
| 后端 `president_todos_lib` 业务逻辑单测 | AR 归 DEV；TE 仅验 API 契约 + UI 绑定 |
| 全站 404 静态资源清零 | L0-D 记录 annotation，当前不 BLOCK（陈克劳 inbox 约定） |
| IPv6 双栈监听 | R3 约束为「仅 IPv4」已知项，非本版修复目标 |
| 总裁单聊 LLM 回复质量 | `president-single-chat-gate` 验通路，不验模型措辞 |

### 3.3 测试目标（可衡量）

| 目标 ID | 目标 | PASS 信号 |
|---------|------|-----------|
| GOV-COV-001 | §9 追溯行 + registry debt EXEC-02/03 均有 TC | TC-GC-05~08 ≥4 条 automated 规划；§9 8 行全覆盖 |
| GOV-COV-002 | publicApi 4 端点各 ≥1 正常路径 | `/api/health` · `/api/president/agents` · `/api/president/todos` · `/api/president/orders`（`00-health.spec.ts`） |
| GOV-EXEC-001 | live exec 探针 exit 0 | `python3 scripts/m0-test-exec-gate.py --gate` · `president-single-chat-gate.py --gate` |
| GOV-JS-L0S-001 | 静态：顶层 const/let 无重复 | `pytest tests/unit/test_president_console_js.py -q` exit 0 |
| GOV-JS-L0S-002 | 静态：内联 script 可 parse（规划 CI） | `node --check` 或 acorn parse 抽 script；失败 = SyntaxError 类拦截 |
| GOV-JS-L0D-001 | 动态：九页 pageerror 零 SyntaxError/运行时错 | `cd tests/e2e && npx playwright test spec/00-health.spec.ts` 九页全绿 |
| GOV-JS-L1-001 | 功能：boot 后 **3s 内** `#todos` 非「加载中…」且有待办条目 | 新增 `01-president-console` 待办用例（TC-GC-07） |
| GOV-JS-L1-002 | 功能：待办批示按钮可点击（approve/reject/reply） | Playwright 断言 `.todo-actions button` 存在且 pageerror 空 |
| GOV-JS-L2-001 | 回归：B-FRONTEND-DOUBLE-DECLARE-01/02 不复发 | `02-regression.spec.ts` R1 + unit 命名回归用例 exit 0 |

**完备度公式**（Q-TST-001 规划门禁）：

```text
覆盖率 = 已规划 TC 且绑定 OR/FT/SR/AR 的条目数
        / (§9 数据行 8 + publicApi 4 + forbidden 负路径 2 + registry debt EXEC-02/03)
≥ 100% 方可 Q-TST-001 PASS
```

当前规划分子：TC-GC-05~08（4）+ V2 既有 TC-GC-01~04（4）= 8 TC 下限。

---

## 4. 测试策略

### 4.0 JS 测试分层总览（V3 核心增补）

| 层 | 类型 | 工具 / 命令 | 覆盖 | 对应用例 |
|----|------|-------------|------|----------|
| **L0-S** | 静态 | `pytest tests/unit/test_president_console_js.py`（顶层 const/let 去重 + 命名回归）+ 可选 `president-console-js-lint.py --gate` | SyntaxError 类：重复声明、parse 失败 | **TC-GC-05** · INT-GC-03 · PCFULL-TST-01 |
| **L0-D** | 动态探针 | Playwright `00-health.spec.ts` · `pageerror` 监听 · **九页** DASHBOARD_PAGES | 浏览器 parse/runtime；抓 integration 与 primary 差异 | **TC-GC-06** · PCFULL-TST-03 |
| **L1** | 功能 E2E | Playwright `01-president-console.spec.ts` + `03-todos.spec.ts` | EXEC-02 列表 · EXEC-03 批示 · boot **≤3s** 内渲染 | **TC-GC-07** · PCFULL-TST-03 |
| **L2** | 回归 | Playwright `02-regression.spec.ts` + unit 交叉 | 已知 bug（重复声明、根路径、301、IPv4）不复发 | **TC-GC-08** · PCFULL-TST-01/03 |

```text
  提交/CI                    部署后 smoke                 功能验收
     │                            │                          │
     ▼                            ▼                          ▼
  L0-S pytest              L0-D pageerror×9            L1 待办+批示
  (+ node --check 规划)         │                          │
     │                            └──────────┬───────────────┘
     │                                       ▼
     └──────────────────────────────► L2 回归 (02-regression)
```

### 4.1 四层策略（OR / FT / SR / AR）

| 层级 | 策略 | 工具/环境 | 负责人 | TC 前缀 |
|------|------|-----------|--------|---------|
| **OR** | 总裁打开控制台 → 3s 内看到待办 → 点击批示 | Playwright L1 + live gate | 陈正齐 | TC-GC-07 |
| **OR** | VP 例行巡检可见 QA/健康页无 JS 红错 | Playwright L0-D + `qa-routines.html` | 陈正齐 | TC-GC-06 |
| **FT · EXEC-02** | 待办清单显示 awaiting_review 条目 | API mock/真数据 + UI 断言 | Playwright L1 | TC-GC-07 |
| **FT · EXEC-03** | 总裁批示 approve/reject/reply | Playwright 按钮存在 + POST 契约（可选 mock） | Playwright L1 | TC-GC-07 |
| **SR · SR-HMI-EXEC-DASHBOARD-001**（alias SR-EXEC-DASHBOARD） | GET `/api/president/todos` + 页面绑定 | `00-health` API 探针 + L1 渲染 | Playwright + pytest | TC-GC-06/07 |
| **AR** | 内联 JS 无重复顶层声明 | pytest L0-S | 陈正齐 | TC-GC-05 |
| **INT** | INT-GC-03 = HTML fetch + const 计数 | `tests/integration/test_m0_gov_int.py::TestIntGc03`（规划） | 陈正齐 | TC-GC-05 |
| **live** | 18766 运行时 exec 层 | gate 脚本（§4.2） | checker | PCJS-TST-04 等 |

**负路径（TST-FAIL-01）**：

- 注入重复 `const dispatchProgressEl` → L0-S pytest **必须 FAIL**
- 模拟 `apiVersion<2` → L1 待办用例应 FAIL（banner 显示或 alert，不得静默 PASS）
- 故意 SyntaxError → L0-D pageerror **非空 = FAIL**

### 4.2 live gate 与 E2E 命令（checker 真源 · WO-TEST-PRESIDENT-CONSOLE-FULL-01）

| 门禁 | verifyId | 命令 | 失败语义 |
|------|----------|------|----------|
| L0-S unit | PCFULL-TST-01 | `python3 -m pytest tests/unit/test_president_console_js.py -q --tb=short` | 重复声明或回归名失败 |
| L0-S CI（可选） | PCFULL-TST-05 | `python3 scripts/president-console-js-lint.py --gate` | 内联 script SyntaxError |
| INT-GC-03 | PCFULL-TST-02 | `python3 -m pytest tests/integration/test_m0_gov_int.py::TestIntGc03 -q --tb=short` | HTML JS 不可 parse / 重复 const |
| L0-D 九页 | PCFULL-TST-03 | `cd tests/e2e && npx playwright test spec/00-health.spec.ts` | 任一 pageerror 非空 |
| L1 总裁台 | PCFULL-TST-03 | `cd tests/e2e && npx playwright test spec/01-president-console.spec.ts spec/03-todos.spec.ts` | 骨架/待办 boot≤3s/批示失败 |
| L2 回归 | PCFULL-TST-03 | `cd tests/e2e && npx playwright test spec/02-regression.spec.ts` | R1~R4 任一失败 |
| E2E 全量 | PCFULL-TST-03 | `cd tests/e2e && npx playwright test` | 目标 31 pass / 0 fail（md-viewer 偶发 load 超时记红） |
| 用例状态机读 | PCFULL-TST-04 | TC-GC-05~08 `| 状态 | automated` grep | 状态列未标 automated |
| exec 探针 | PCFULL-TST-06 | `python3 scripts/m0-test-exec-gate.py --gate` | `ok=false` |
| 单聊 live | — | `VCOMPANY_PROFILE=... python3 scripts/president-single-chat-gate.py --gate --http` | dashboard/proxy 不可用 |

**环境前置**：`vp-dashboard.service` 监听 `127.0.0.1:18766`；Playwright `baseURL` 见 `tests/e2e/playwright.config.js`。

### 4.3 与 V2 / 栈对齐声明

- **模块 TC 真源**：`gov-console-测试用例_V2.md` + 本方案规划的 TC-GC-05~08
- V2 已覆盖的 curl/gate 项**不删除**；V3 叠加 JS 分层，禁止「pytest 替代 live gate」
- INT-GC-03 步骤须与 TC-GC-05 **1:1**，不得另写矛盾 HTTP 断言

---

## 5. 测试环境与数据

| 环境 | 用途 | 依赖 | 真源 |
|------|------|------|------|
| WSL2 · Python 3 | pytest L0-S / INT | `dashboard/president-console.html` primary + integration worktree | `tests/unit/test_president_console_js.py` |
| Node 18+ · Playwright | L0-D / L1 / L2 | chromium-browser `/usr/bin/chromium-browser` | `tests/e2e/` |
| integration 18766 | live API + 浏览器同源 | `vp-dashboard.service` · `profile.integration-local.json` | `m0-runtime-checkout-resolve.py --role integration` |
| 待办种子数据 | EXEC-02 有列表可渲染 | `data/president-todos-manifest.json` · ipd-gate awaiting_review | `/api/president/todos` 响应 `groups.primary` |
| 缺陷盘证 | 回归基线 | inbox 陈克劳 2026-07-13 | `data/human-vp/inbox/chenkelao-PlaywrightE2E交付+第二JS语法错-20260713.json` |
| 报告输出 | E2E HTML/JSON | playwright reporter | `tests/reports/e2e-report` · `e2e-results.json` |

**数据准备（L1 待办）**：

1. 确认 `GET /api/president/todos` 返回 `ok:true` 且 `groups.primary.length >= 1`（或 secondary/orders 非空）
2. 若空，以 manifest/门径种子写入 awaiting_review（DEV 数据面，TE 只读验收）
3. 用例断言：`#todos` 在 `page.goto` 后 **≤3000ms** 内文本不含「加载中…」，且含 `.todo-block` 或 `.section-title`

---

## 6. 进入/退出准则

| 阶段 | 进入条件 | 退出条件 |
|------|----------|----------|
| 方案评审 V3 | V2 方案存在 · inbox 盘证已登记 | 本文件 §1~§9 落盘 · REV 登记 |
| 用例增补 | V3 §4 策略评审通过 | `gov-console-测试用例_V2.md` 增 TC-GC-06~08 · TC-GC-05=automated |
| L0 执行 | DEV 修复 WO 可并行 | L0-S + L0-D exit 0 |
| L1 执行 | `apiVersion>=2` · todos 种子就绪 | TC-GC-07 Playwright exit 0 |
| L2 执行 | L0/L1 已绿 | `02-regression` exit 0 |
| WO 验收 | checker 派发 | `PCJS-TST-01~04` 证据落 `data/ops/wo-verify/` |
| 报告 | 执行完成 | test report JSON · **Agent 不得自判 PASS** |

### 6.1 WO verification 映射（WO-TEST-PRESIDENT-CONSOLE-FULL-01）

| verifyId | 分层 | command | expect |
|----------|------|---------|--------|
| PCFULL-TST-01 | L0-S | `python3 -m pytest tests/unit/test_president_console_js.py -q --tb=short` | exit 0 |
| PCFULL-TST-02 | INT-GC-03 | `python3 -m pytest tests/integration/test_m0_gov_int.py::TestIntGc03 -q --tb=short` | exit 0 |
| PCFULL-TST-03 | L0-D+L1+L2 | `cd tests/e2e && npx playwright test` | exit 0 |
| PCFULL-TST-04 | 文档 | TC-GC-05~08 状态=automated（机读 grep） | exit 0 |
| PCFULL-TST-05 | L0-S CI（可选） | `python3 scripts/president-console-js-lint.py --gate` | exit 0 |
| PCFULL-TST-06 | live exec | `python3 scripts/m0-test-exec-gate.py --gate` | exit 0 · ok=true |

### 6.2 红线（禁止 PASS 依据）

- ❌ 仅肉眼 grep 替代 L0-S/L0-D
- ❌ 待办仍「加载中…」>3s 却标 PASS（B-BOOT-TODOS-LATE 未修复）
- ❌ `pageerror` 含 SyntaxError 仍绿
- ❌ 聊天转述「20 pass」而无 `npx playwright test` 证据文件
- ❌ TE/Agent 手写 PASS（须 checker `wo-verify`）

---

## 7. 风险与应对

| 风险 | 影响 | 应对 |
|------|------|------|
| primary 与 integration HTML 分叉 | L0-S 只测 primary 则 18766 仍红 | pytest 参数化 **两路径**（已落地） |
| `node --check` 未入 CI | 第二个重复声明漏检 | V3 规划 GOV-JS-L0S-002；L0-D 兜底 |
| boot 时序竞态难稳定复现 | L1 flaky | 用 `waitForFunction` 绑 `#todos` 文本；失败附 HAR/trace |
| todos 种子为空 | EXEC-02 假绿 | 前置 API 断言 `groups.*.length`；空则 **FAIL 并注 data 缺口** |
| Playwright 依赖 18766 | CI 无服务则全红 | 文档注明 integration profile；本地 checker 跑 |
| V2 用例文件未同步 TC-GC-06~08 | 追溯断裂 | 本方案 §9 先占位；`vc-test-case-author` 跟进 |

---

## 8. 进度与资源

| 里程碑 | 日期 | 交付 |
|--------|------|------|
| V3 方案落盘 | 2026-07-13 | 本文件 |
| 陈克劳 E2E 就位 | 2026-07-13 | `tests/e2e/` · inbox 盘证 |
| L0-S unit 强化 | 2026-07-13 | `test_president_console_js.py` meetingCandidates 回归 |
| TC-GC-05 automated | 待 DEV 修复后 | PCJS-TST-01~03 |
| TC-GC-06~08 用例正文 | 下一拍 | `gov-console-测试用例_V2` 增补 |
| L1 待办用例 | 下一拍 | `01-president-console.spec.ts` 新增 describe |
| node --check CI | 规划 | 编排器 WO 接入 |
| checker verify | 待派发 | `data/ops/wo-verify/WO-TEST-PRESIDENT-CONSOLE-JS-01-*` |

---

## 9. 追溯

| OR | FT | SR | AR | 测试方案章节 | 用例 ID |
|----|----|----|-----|--------------|---------|
| OR-VP-ROUTINE-001 | FT-VP-ROUTINE-001 | SR-HMI-EXEC-DASHBOARD-001 | `qa-routines.html` | §4.0 L0-D · §5 | TC-GC-06 |
| OR-HMI-001 | EXEC-01 | SR-HMI-EXEC-DASHBOARD-001 | `president-console.html` | §4.1 OR · §4.2 L1 | TC-GC-07 |
| — | EXEC-02 | SR-HMI-EXEC-DASHBOARD-001 | `/api/president/todos` · `#todos` | §3.1.1 B-BOOT · §4.0 L1 | **TC-GC-07** |
| — | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | `todoAction()` · 批示按钮 | §4.1 FT · §4.0 L1 | **TC-GC-07** |
| — | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | 内联 `<script>` 顶层声明 | §4.0 L0-S · §6.1 PCJS-TST-02 | **TC-GC-05** |
| — | — | SR-HMI-EXEC-DASHBOARD-001 | 九页 dashboard JS | §4.0 L0-D | **TC-GC-06** |
| ISSUE-20260713 | EXEC-03 | SR-HMI-EXEC-DASHBOARD-001 | 重复 const/let 回归 | §3.1.1 · §4.0 L2 | **TC-GC-08** |
| WO-TEST-PRESIDENT-CONSOLE-JS-01 | EXEC-03 | INT-GC-03 | `test_m0_gov_int.py` | §4.1 INT · §6.1 | **TC-GC-05** |

**TC-GC-05~08 摘要（V3 规划，用例正文待同步）**：

| 用例 ID | 分层 | 验证点 | 命令 |
|---------|------|--------|------|
| TC-GC-05 | L0-S | 顶层 const/let 无重复；dispatchProgressEl/meetingCandidates 回归 | `pytest tests/unit/test_president_console_js.py` |
| TC-GC-06 | L0-D | 九页 `pageerror` 为空 | `npx playwright test spec/00-health.spec.ts` |
| TC-GC-07 | L1 | boot ≤3s 待办渲染；列表字段；批示按钮可见 | `npx playwright test spec/01-president-console.spec.ts`（含新增待办） |
| TC-GC-08 | L2 | R1 无 SyntaxError；R2~R4 回归 | `npx playwright test spec/02-regression.spec.ts` |

---

*2026-07-13 · 陈正齐 · gov-console 测试方案 V3 · JS 分层增补*
