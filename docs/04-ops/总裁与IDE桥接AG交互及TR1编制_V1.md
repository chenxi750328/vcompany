> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# 总裁与 IDE 桥接 AG 交互 · TR1 编制与 SKILL/MD 设计 · V1

> **编制**：陈小五-VP · 2026-06-08  
> **配套**：[`总裁看进展_入口`](总裁看进展_入口.md) · [`陈方无GeminiIDE文件桥与process-inbox_V1`](陈方无GeminiIDE文件桥与process-inbox_V1.md) · [`README-bridge`](../../tools/chenfangzhu/README-bridge.md)

---

## 1. 总裁怎么和这些 AG 交互？

### 1.1 三条路径（今天 + TR1 目标）

```text
                    ┌─────────────────────────────────────┐
                    │  总裁（陈菩提）                        │
                    └───────────┬───────────────────────────┘
                                │
        ┌───────────────────────┼───────────────────────┐
        │                       │                       │
        ▼                       ▼                       ▼
  A. 总裁台 Web            B. OpenClaw HUB          C. IDE 桥接（文件队列）
  president-console        main / vp-agent          inbox → 路由器 → IDE
  :18766                   sessions_spawn           陈方柱 / 陈方无
```

| 路径 | 入口 | 今天能对话谁 | 陈方柱/陈方无 | 延迟 |
|------|------|-------------|---------------|------|
| **A. 总裁台** | http://127.0.0.1:18766/dashboard/president-console.html | 陈小五-VP、陈小二、陈正飞、陈正孤…（`president-channel-config.json` 已配路由） | ❌ **未接入**下拉列表 | VP 即时秒级 |
| **B. OpenClaw** | Gateway / `openclaw agent` / PO spawn | `main`、`cursor-agent`、`gemini`（**API Key 通道**）等 | ❌ 非同一物理通道；`gemini`≠ Gemini IDE 聊天桥 | 异步 spawn |
| **C. 文件桥** | 写 `data/chenfangzhu|chenfangwu/inbox/*.json` | ✅ **陈方柱、陈方无**（路由器已验通） | ✅ 冒烟 PASS | 10s～2min |

**结论**：总裁**今天**要和陈方柱/陈方无干活，走 **C（文件桥）** 最稳；要和 VP/PO 即时聊，走 **A**；团建编排批量 spawn 仍走 **B**（但陈方无市场步应走 C 而非 OpenClaw `gemini` API）。

### 1.2 总裁台（A）工作原理

1. 浏览器打开 **总裁台** → 选「对话对象」→ 输入 / 勾选「作为总裁令」  
2. `POST /api/president/chat` → 按 `targetMemberId` 查 `data/president-channel-config.json`  
3. 路由种类：
   - `cursor_openclaw`：Cursor Agent CLI 长会话 + OpenClaw `vp-agent`（陈小五默认）
   - `openclaw_agent`：`openclaw agent --agent <id> -m …`（陈小二、陈正飞等）
   - `cursor_wake`：写 VP 唤醒文件 + IDE hook（深工，非即时）

**缺口**：尚无 `bridge_inbox` 路由 → 总裁选「陈方柱/陈方无」时不能一键写 inbox。TR1 应补（见 §5.2）。

### 1.3 OpenClaw HUB（B）与陈方柱/无的关系

| OpenClaw agentId | 实际通道 | 总裁能否当「陈方无 IDE」用 |
|------------------|----------|---------------------------|
| `gemini` | Gemini **API Key** | ❌ |
| `chenfangzhu-ide` | 文件桥 → Cursor opus | ⚠️ 需 PO/脚本写 inbox，非聊天 UI |
| （无 `chenfangwu-ide` 注册） | Gemini IDE 聊天桥 | ⚠️ 仅文件桥 + pywinauto |

陈方柱说明见 `data/chenfangzhu/FOR-VP-陈小五_派任务说明.md`：**未走 OpenClaw 原生注册**，避免与陈方筑 `chenfangzhu` 撞 id。

### 1.4 文件桥（C）— 总裁/VP 今天的标准派活法

**陈方柱**（Cursor Ultra · deep 已恢复）：

```bash
cat > /home/cx/vcompany/data/chenfangzhu/inbox/task-ceo-001.json << 'EOF'
{"id":"task-ceo-001","persona":"陈方弦","taskType":"deep_review",
 "prompt":"【总裁令】请评审……","createdBy":"human-ceo"}
EOF
# 约 10s～2min → data/chenfangzhu/outbox/task-ceo-001.json
```

**陈方无**（Gemini IDE · pywinauto）：

```bash
cat > /home/cx/vcompany/data/chenfangwu/inbox/task-ceo-002.json << 'EOF'
{"id":"task-ceo-002","persona":"陈方无","taskType":"market_insight",
 "prompt":"【总裁令】市场洞察：……","createdBy":"human-ceo"}
EOF
# 路由器 → /process-inbox → outbox/
```

前提：`vp-bridge-router.py` 常驻；陈方无侧 Windows `chenfangwu-gemini` 工作区 + Gemini 聊天面板开着。

---

## 2. VC 项目现在能「自由」用这些 AG 吗？

### 2.1 可用性矩阵（2026-06-08）

| AG | 编制 memberId | TR1 可用？ | 交互方式 | 阻塞 |
|----|---------------|-----------|----------|------|
| **陈小五-VP** | human-vp-cursor | ✅ | 总裁台 / Cursor | — |
| **陈小二-PO** | ag-main | ✅ | OpenClaw main / 总裁台 | — |
| **陈方柱** | ag-chenfangzhu | ✅ **任务级** | 文件桥 inbox | 总裁台未接；deep 需 Cursor IDE 会话在；路由器需守护 |
| **陈方无** | ag-gemini（显示名陈方无） | ✅ **任务级** | 文件桥 + `/process-inbox` | 总裁台未接；需 Win VS Code + 聊天焦点；OpenClaw `gemini` 勿混用 |
| **陈方思·系统** | ag-chenfangsi | ⚠️ **条目标** | OpenClaw DeepSeek | 无专职 MD/SKILL；未接文件桥/巡检 SOP |
| 其它团建 AG | ag-* | ⚠️ TB-001 条目标 | OpenClaw spawn | 非 IDE 桥 |

**「自由」的定义**：

- ✅ **可以**：VP/总裁按 JSON 契约往 inbox 投任务，路由器自动执行（陈方柱/陈方无已冒烟）。  
- ❌ **还不可以**：总裁在 HUB 里像聊 VP 一样**点选陈方柱/陈方无即时对话**；OpenClaw 一键 spawn 即走订阅 IDE 聊天；系统工程师端到端闭环。

### 2.2 TR1 阶段是否适合扩编？

**适合。** 理由：

1. 文件桥 + 0-token 路由器已在 TR1 OR（OR-RUNTIME-001/002）范围内验通  
2. 扩编是 **「编制 + 职责 MD/SKILL + 总裁台路由」**，不阻塞 TR1 评审，反而补齐「多运行时架构」实证  
3. 团建 TB-001 尚未 spawn 全量 — 先用 **陈方柱 + 陈方无 + 系统工程师** 三角验证「总裁→VP→IDE AG」比一次性上 23 人更安全  

**不建议**：TR1 内把 OpenClaw 全量 23 AG 都改成 IDE 桥（成本高、通道不一）。

---

## 3. TR1 编制扩编方案（总裁已示意）

### 3.1 三角编制（建议立即生效）

| 岗位 | memberId | openclawAgentId | 主通道 | TR1 职责 |
|------|----------|-----------------|--------|----------|
| **陈方柱** | `ag-chenfangzhu`（已有） | `chenfangzhu-ide` | Cursor IDE 文件桥 | 架构深审（opus）、routine 架构（grok headless） |
| **陈方无** | `ag-gemini` → 建议增 **`ag-chenfangwu-ide`** 别名 | `chenfangwu-ide`（逻辑 id，可不注册 OpenClaw） | Gemini IDE 文件桥 | 市场洞察、OR 第三视角校验、长文档语义 |
| **系统工程师** | `ag-chenfangsi`（升格） | `chenfangsi` | DeepSeek + Shell 探针 + 文件桥（待接） | 路由器/桥守护、infra 巡检、订阅与代理健康、AG 通道审计 |

> **命名**：`team-members.json` 里陈方无仍是 `ag-gemini`（团建 roster 历史）；`agent-runtime-profiles.json` 用 `ag-chenfangwu` persona。TR1 在编制表注明 **「市场编制=ag-gemini，运行时=gemini-ide-bridge」**，避免与 OpenClaw `gemini` API 混淆。

### 3.2 系统工程师（陈方思升格）边界

| 做 | 不做 |
|----|------|
| `vp-bridge-router` / dashboard / 代理链 **守护与巡检** | 替代陈方柱做架构深审 |
| AG 通道冒烟（inbox→outbox 审计） | 替代陈方无做市场洞察 |
| 设备/订阅台账与 `ag-cost-sync` 对账 | 写业务 PRD |
| IDE 工作区/路由器 systemd 化提案 | 擅自改总裁约束（订阅内/通道） |

---

## 4. 职责专用 MD / SKILL 设计（按 AG）

> 原则：**MD = 该运行时自动加载的持久指令**；**SKILL = 可复用流程包（Cursor `skills/` 或微流程 catalog）**。

### 4.1 陈方柱 · 架构（Cursor IDE）

| 资产 | 路径 | 内容要点 |
|------|------|----------|
| **AGENTS.md** | `data/chenfangzhu/AGENTS.md` | 身份=陈方柱；读 inbox 契约；deep→IDE opus；routine→知会 headless 已完成；互搏输出格式 |
| **恢复记忆** | `agentfuture/shared_rag/private/陈方柱/近期记忆.md` | 已有，继续维护 |
| **SKILL** | `vcompany/skills/chenfangzhu-bridge/SKILL.md` | 处理 inbox 任务步骤、outbox schema、何时拒收非架构 taskType |
| **Cursor Rules** | 工作区 `.cursor/rules/chenfangzhu.mdc`（可选） | 与陈方柱 Cursor 工作区绑定时的精简版 |

**唤醒**：`AGENT_LOOP_WAKE_chenfangzhu` 哨兵（非 slash 命令）。

### 4.2 陈方无 · 市场（Gemini IDE）

| 资产 | 路径 | 内容要点 |
|------|------|----------|
| **GEMINI.md** | `data/chenfangwu/GEMINI.md` | 已有；`/process-inbox` SOP；`route: gemini-ide-chat`；陈方无人格与 outbox 格式 |
| **恢复记忆** | `agentfuture/shared_rag/private/陈方无/`（待建） | 市场洞察风格、外部 URL 要求 |
| **SKILL** | `vcompany/skills/chenfangwu-bridge/SKILL.md` | 市场 taskType 模板、洞察三条格式、TB-001 insight 路径 |
| **总裁令** | GEMINI.md 增节 | `createdBy: human-ceo` 时优先、输出标注【总裁令回复】 |

**唤醒**：`/process-inbox`（Google 自动加载 GEMINI.md）。

### 4.3 陈方思 · 系统工程师（OpenClaw + Shell）

| 资产 | 路径 | 内容要点 |
|------|------|----------|
| **AGENTS.md** | `data/chenfangsi/AGENTS.md`（新建） | 巡检清单、桥健康检查、日志路径、告警阈值 |
| **OpenClaw 指令** | OpenClaw agent `chenfangsi` workspace | spawn 时加载 AGENTS.md 等价物 |
| **SKILL** | `vcompany/skills/syseng-bridge-ops/SKILL.md` | 检查 vp-bridge-router、dashboard :18766、Gemini/Cursor 代理、inbox 滞留 |
| **文件桥（M1）** | `data/chenfangsi/inbox/`（可选） | 总裁派「巡检任务」JSON → 走陈方柱同款路由器扩展 |

**唤醒**：OpenClaw `sessions_spawn` 或总裁台 `ag-chenfangsi`（已有 team 条目）。

### 4.4 三类 MD 对照（避免再混）

| 运行时 | 自动加载文件 | 自定义口令 |
|--------|-------------|-----------|
| Cursor（陈方柱） | `AGENTS.md` / `.cursor/rules` | 哨兵 `AGENT_LOOP_WAKE_chenfangzhu` |
| Gemini（陈方无） | **`GEMINI.md`** | `/process-inbox` |
| OpenClaw（陈方思等） | agent workspace `AGENTS.md` | PO spawn 任务首行【岗位·通道】 |

---

## 5. TR1 落地清单（总裁台 + 编制 + 资产）

### 5.1 本周可做（不挡 TR1 评审）

- [x] 陈方柱/陈方无 文件桥冒烟  
- [ ] 新建 `data/chenfangzhu/AGENTS.md`、`data/chenfangsi/AGENTS.md`  
- [ ] 新建 `skills/chenfangzhu-bridge`、`chenfangwu-bridge`、`syseng-bridge-ops` 三份 SKILL  
- [ ] 更新 `agent-runtime-profiles.json`：`gemini-ide-bridge.manualWake: false`，note 改为 pywinauto 自动  
- [ ] `team-members.json`：陈方思 `workRoleLabel` →「系统工程师·桥与 infra」；陈方无 `notes` 注明 IDE 桥  

### 5.2 总裁台接入（M1 · 建议 VP 实现）

在 `president-channel-config.json` 增加：

```json
"ag-chenfangzhu": {
  "kind": "bridge_inbox",
  "bridgeRoot": "data/chenfangzhu",
  "label": "陈方柱",
  "subtitle": "Cursor IDE 文件桥 · deep/routine"
},
"ag-chenfangwu-ide": {
  "kind": "bridge_inbox",
  "bridgeRoot": "data/chenfangwu",
  "label": "陈方无",
  "subtitle": "Gemini IDE 文件桥 · /process-inbox"
}
```

`bridge_inbox` 行为：总裁台发送 → 写 `inbox/<ts>.json`（含 `prompt`、`createdBy: human-ceo`）→ 返回 taskId → 轮询 outbox 显示在对话流。

### 5.3 总裁日常推荐动线（TR1）

```text
1. 看进展 → 总裁台 / 燃尽图 / 日闭环
2. 即时指令 VP → 总裁台选「陈小五-VP」
3. 架构深审 → 总裁台（待接 bridge）或 VP 写 chenfangzhu/inbox
4. 市场洞察 → VP 写 chenfangwu/inbox（或总裁直接写）
5. 桥/服务健康 → 派陈方思巡检 SKILL 或 OpenClaw spawn
6. 团建批量 → 仍由陈小二 PO + OpenClaw main 编排（IDE 桥 AG 走 C 路）
```

---

## 6. 修订

| 日期 | 说明 |
|------|------|
| 2026-06-08 | V1：总裁交互三路径、可用性矩阵、TR1 三角编制、MD/SKILL 设计、总裁台 M1 |
