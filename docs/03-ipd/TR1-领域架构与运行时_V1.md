# TR1 · 领域架构与运行时（含 Adapter 层）· V1

> **用途**：TR1 必过 — 回答 AG **怎么被调用**、**同步还是异步**、**Adapter 在哪一层**；为 PDCP 成本估算提供技术依据。  
> **实现代码**：M1+ / **TR2～TR3**；**本 TR1 只冻结设计与接口契约**。  
> **配套**：[TR1-方案备选与成本估算_V1](TR1-方案备选与成本估算_V1.md) · [DFX与TOKEN接口解耦_V1](../05-arch/DFX与TOKEN接口解耦_V1.md)  
> **编制**：陈小五-VP · 陈小二（PO）方案共创 · 2026-05-26  
> **状态**：CDCP Go 后 **TR1 定稿中**  
> **教训门禁**：[TR1-Workflow教训与反模式清单_V1](TR1-Workflow教训与反模式清单_V1.md)（防 Workflow #001 无数据流）

---

## 1. 领域架构（4+1 精简 · TR1 级）

```text
┌──────────────────────────────────────────────────────────────┐
│ 场景：PO 完成 TB-001 编排；VP 按 taskId 验收成本与交付物      │
└────────────────────────────┬─────────────────────────────────┘
┌────────────────────────────▼─────────────────────────────────┐
│ L1 域（稳定）                                                 │
│  OR · Charter · BA/CAP · benchmark · roster · score · matrix  │
└────────────────────────────┬─────────────────────────────────┘
┌────────────────────────────▼─────────────────────────────────┐
│ L2 编排（M0 人工 → M1 Flow）                                  │
│  ManualPO（陈小二） │ DeclarativeFlowRunner（M1）               │
└────────────────────────────┬─────────────────────────────────┘
┌────────────────────────────▼─────────────────────────────────┐
│ L3 运行时 Adapter  ◄── 本 TR1 重点                            │
│  IRuntimeAdapter → OpenClawSpawnAdapter (v1) │ Mock │ Future    │
└────────────────────────────┬─────────────────────────────────┘
┌────────────────────────────▼─────────────────────────────────┐
│ L4 观测 DFX（与后端解耦）                                       │
│  UsageEvent · IDfxCollector · IDfxQuery → dashboard           │
└────────────────────────────┬────────────────────────────────────┘
┌────────────────────────────▼────────────────────────────────────┐
│ L5 能力演进（总裁架构目标）                                      │
│  Skill / Perf / Cost · IEvolutionPolicy · VP 批后 apply        │
└──────────────────────────────────────────────────────────────┘
         OpenClaw Gateway / 各供应商 API（实现细节，不写入域层）
```

| 视图 | TR1 交付 |
|------|----------|
| 逻辑 | L1–L4 如上；编排 **不** 直连供应商 |
| 进程 | spawn **异步**；PO **yield/轮询** 收束；见 §3 |
| 开发 | `data/schemas/runtime-invoke-v1.schema.json` |
| 物理 | HOME1 PO + OpenClaw；Gemini 市场步 Windows |
| 场景 | TB-001：23 benchmark、Hub、无横向；团建产出 **演进证据** |
| **演进** | [AG能力自我演进架构_V1](../05-arch/AG能力自我演进架构_V1.md) |
| **规范执行** | [TR1-规范注册与执行落地_V1](TR1-规范注册与执行落地_V1.md) · `spec-run.py` |

---

## 1.1 端到端数据流（TR1 强制 · 对标 Workflow LESSONS #001）

> Workflow 覆辙：只有控制流（谁 spawn 谁）、**没有** stage 间 **输入/输出契约**，导致下游 AG 拿不到上游产出。  
> vcompany：**编排传递的是 artifact 路径 + 业务上下文**，不是长聊天历史。

```text
  [benchmark.json]     [PO 生成 traceId + business]
         │                        │
         ▼                        ▼
    ┌─────────┐   invoke    ┌──────────────┐   spawn    ┌─────────┐
    │ L2  PO  │────────────►│ L3 Adapter   │───────────►│ OpenClaw│
    └────┬────┘             └──────┬───────┘            └────┬────┘
         │                         │                         │
         │                         │◄──── runId / 终态 ────────┘
         │                         │
         │    artifactRefs[]       │ UsageEvent (L4)
         ▼                         ▼
  ┌──────────────────────────────────────────────┐
  │ 固定路径产出（覆盖写，幂等）                  │
  │ 例：docs/01-market/tb-001-insight.md        │
  │     roster 行：artifactOk, status, score    │
  └──────────────────────────────────────────────┘
         │
         ▼
  [tb-001-benchmark-check.py] ──► PASS/FAIL ──► 允许 billable / 禁止重跑 green
         │
         ▼
  [ag-capability-gap.py] / EvolutionProposal ──► VP 批 ──► matrix 技能/性能/成本演进
```

| 步骤 | 输入 | 输出 | 验收 |
|------|------|------|------|
| PO 派发 | `benchmarkId`, `prompt`, `acceptance` | `InvokeRequest` + `traceId` | 请求含 `business.taskId=TB-001` |
| Adapter | `InvokeRequest` | `RunHandle` → `InvokeResult` | `artifactRefs[]` 非空（成功时） |
| AG | prompt + **路径提示** | 文件或 roster 可验字段 | `autoCheck` 脚本 |
| DFX | 终态 | `usage-events/*.jsonl` | `billable` 与 `artifactOk` 一致 |
| VP | roster + 事件 + 文件 | TR1/TB-001 签字 | **禁止** 无文件改 status |
| 演进 | score + UsageEvent | `EvolutionProposal` | **VP 批后** 才改 matrix/路由 |

**跨 AG 传递规则（M0）**：

1. **禁止** AG↔AG 传话；仅 **PO→AG** + **共享文件/roster**（Hub）。  
2. 下一 AG **不依赖** 上一 AG 会话内容；若需衔接，PO 在 prompt 中给 **路径引用**（delta prompt），非全文转发。  
3. 对应 Workflow `stageOutputs[]` 的 vcompany 等价物：**artifactRefs + roster 行**。

### 1.2 编排原则（总裁/TR1 收口 · 对标「动态图」）

> **动态执行 + 静态契约 + 可 replay 的状态带**（CCB/总裁 **只改契约**，不进单条 micro-task 的 inner loop）。

| 概念 | vcompany 对应 | 禁止 |
|------|---------------|------|
| **动态执行** | M0 PO Hub：spawn 后按 E1–E5 分支、重试、VP skip | 无 trace 即改 roster 终态 |
| **静态契约** | Charter、`tb-001-benchmark.json`、`verifyTier`、cap | 运行中 PO 私下改成功标准 |
| **状态带（replay）** | `traceId`、`attemptCount`、`lastErrorCode`、`artifactOk`、UsageEvent | 口头 PASS |
| **改图结构** | CCB / 总裁（见 [FLOW 场景 §4.10](TB-001-FLOW场景与验收矩阵_V1.md)） | 用重试掩盖基线变更 |

M1 FlowRunner：**路径可有限分支**（`torch.cond` 式门禁），但 **验收标准不可运行时改写**。

---

## 2. IRuntimeAdapter（Adapter 层 · TR1 冻结）

### 2.1 职责边界

| 层 | 做 | 不做 |
|----|-----|------|
| **编排 L2** | 生成 `traceId`、`business.*`、选 agentId、重试策略 | 不调具体 HTTP/WS |
| **Adapter L3** | 把「执行一次 AG 任务」映射到 OpenClaw/未来 SDK | 不算总账、不写看板 |
| **DFX L4** | 收 UsageEvent、cap 门禁 | spawn 本身 |
| **OpenClaw** | `sessions_spawn`、会话、模型路由 | businessId 自造 |

### 2.2 接口（逻辑契约 · M1 可实现为 Python/TS）

```text
interface IRuntimeAdapter {
  /** 异步提交；立即返回 runHandle */
  invokeAsync(req: InvokeRequest): Promise<RunHandle>

  /** 阻塞直到终态或超时（PO 单线程批处理用） */
  invokeSync(req: InvokeRequest, timeoutMs): Promise<InvokeResult>

  cancel(handle: RunHandle): Promise<void>
  health(): Promise<HealthStatus>
}

InvokeRequest {
  agentId, prompt, taskName?
  business: { projectId, taskId, stepId, activityId, beatId? }
  traceId, attemptNumber, maxAttempts
}

RunHandle { runId, traceId, submittedAt }
InvokeResult { runId, outcome, artifactRefs[], usage?, errorCode? }
```

**机读**：`data/schemas/runtime-invoke-v1.schema.json`

---

## 3. 同步 vs 异步（OpenClaw v1 实测语义）

| 模式 | 行为 | v1 谁用 | TOKEN 记账时点 |
|------|------|---------|----------------|
| **异步（默认）** | `sessions_spawn` 立即返回；子会话后台跑；父会话 `sessions_yield` 或事件等待 | PO 分批 23 人；M1 Flow Runner | 子会话 **终态** 时写 UsageEvent `final` |
| **同步（封装）** | Adapter 内 `invokeAsync` + 内部 poll/await 直到 completed/timeout | 单 AG 探针、VP 脚本验收 | 同左，对外一次调用 |
| **禁止** | PO 未 yield 即宣称 23 人全绿 | — | 视为流程违规 |

```text
PO                    Adapter                  OpenClaw
 │  invokeAsync(req)     │                        │
 ├────────────────────►│  sessions_spawn          │
 │◄── RunHandle ───────┤◄── runId (immediate) ────┤
 │                     │      ... child runs ...  │
 │  await(handle)      │  poll / yield / event    │
 ├────────────────────►│                        │
 │◄── InvokeResult ────┤                        │
 │  emit UsageEvent    │                        │
```

**结论（TR1）**：

1. **AG 提供侧（OpenClaw）本质是异步 spawn**。  
2. **vcompany 通过 Adapter 提供同步语义**（便于 PO 逐批串行、简化 M0 验收）。  
3. **并行批（4～6 人）** = 多个 `invokeAsync` + 一次 `awaitAll`（M1）；M0 建议 **串行 sync 批** 控 cap。

---

## 4. 与 TR2 / TR3 的边界

| 内容 | TR1 | TR2 | TR3 |
|------|-----|-----|-----|
| 分层与 IRuntimeAdapter | ✅ 冻结 | 细化部署/拓扑 | — |
| OpenClaw 字段映射表 | ✅ | bridge/UC-06（若有关） | — |
| `OpenClawSpawnAdapter` **代码** | 伪代码/契约 | 可选原型 | ✅ 合入 vcompany |
| spawn 路由 `spawn-routing.json` | 引用纪律 | — | 合规审计 |
| CR / npm test | — | — | ✅ |

---

## 5. PDCP 引用方式

PDCP 材料 **只引用** 本文 §1 图 + §3 结论 + [TR1-方案备选与成本估算](TR1-方案备选与成本估算_V1.md) 中 **选定方案** 的成本行，**不得**在 PDCP 会新写 Adapter。

---

## 6. 运行时人格解耦与订阅 IDE-opus 桥（陈方柱 · OR-RUNTIME-001）

> **背景**：opus 级架构深审原走 **灵芽 metered（贵）**。2026-06-06 spike 实证：**opus 仅 Cursor IDE GUI 可用**；headless `cursor-agent`/CLI/SDK-local 仅 `grok-4.3 / kimi-k2.5 / composer-2.5`，`--model opus` 被显式拒绝。故新增「订阅版 IDE-opus」作为 L3 一种运行时。

### 6.1 人格 / 运行时解耦

L3 在 `OpenClawSpawnAdapter` 之外，把 **人格(编制)** 与 **运行时(通道+模型)** 分离（`data/agent-runtime-profiles.json` 已具基础）：

| 运行时 profile | openclawAgentId | 模型 | 成本 | 适用 |
|---|---|---|---|---|
| `lingya-claude-opus` | claude-agent | opus | 灵芽 metered（贵） | 兜底深审 |
| `cursor-ide-opus`（新） | chenfangzhu-ide | opus | **订阅内** | 深审/互搏（文件桥唤醒常驻 IDE 会话） |
| `cursor-ag-sonnet` / headless | cursor-agent | grok-4.3/kimi | 订阅内·近免费·并发 | 日常架构条目 |

**终态(OR-RUNTIME-001)**：同一人格（陈方弦）可在多运行时间按成本-质量择优；OpenClaw spawn 按 `profileId` 选运行时。

### 6.2 新增 L3 Adapter：CursorIdeOpusBridgeAdapter（文件桥）

```text
OpenClaw ──写 inbox/<id>.json──►  data/chenfangzhu/inbox/
                                        │
                          0-token 路由器(纯 python 轮询, 不调 LLM)
                     ┌──────────────────┼─────────────────────┐
              taskType=routine                         taskType=deep_review/debate
              headless cursor-agent --model grok-4.3    print 哨兵 AGENT_LOOP_WAKE_chenfangzhu
              (0 opus token, 可并发)                          │ notify_on_output 命中
                     │                                         ▼
                     │                              唤醒常驻 Cursor IDE-opus 会话 跑 1 turn
                     └───────────► outbox/<id>.json ◄──────────┘  (opus 写结果, 归档 inbox→done)
```

- **输入**：`inbox/<id>.json`（schema 见 `tools/chenfangzhu/README-contract.md`）。
- **输出**：`outbox/<id>.json`（status/route/model/output/tokenNote）。
- **唤醒机制**：`notify_on_output` 监视后台 shell stdout 的哨兵行（**事件门控**，非固定间隔 `/loop` 重发 prompt）。

### 6.3 TOKEN 成本模型（关键）

| 状态 | 成本 |
|------|------|
| 空闲（无任务） | **0**（路由器只 ls+sleep，不调 LLM） |
| routine 任务 | **0 opus token**（headless 订阅内） |
| deep 任务 | **1 次 opus turn / 任务** |

→ **opus 成本 = O(deep 任务数)，与轮询频率无关**；轮询频率只决定"发现延迟"。省钱闸门：每日 opus cap、deep 批处理、工作时段闸（仿 `vp-cerebellum`）。

### 6.4 OpenClaw 集成两态（A/B 否决，采 C+D）

| 选项 | 说明 | 取舍 |
|------|------|------|
| ~~A. 原生 agent=headless grok~~ | 非 opus | ❌ 失 opus 价值 |
| ~~B. 原生 agent=灵芽 opus~~ | metered 烧钱 | ❌ 即原痛点 |
| **D. 文件桥 inbox（v1·已验）** | VP/PO 投 inbox→桥→订阅 opus | ✅ 零风险、已端到端实测 |
| **C. OpenAI 兼容桥端点 / 自定义 provider（终态）** | OpenClaw 原生按 profileId 调订阅 IDE-opus | ✅ OR-RUNTIME-001 目标 |

> **命名**：拼音「柱」与陈方筑「筑」均=`chenfangzhu`，故 OpenClaw agentId 用 **`chenfangzhu-ide`** 避冲突。

### 6.5 原型与隐患（v1→正式开发）


### 6.6 VP/陈方柱 watcher 统一（OR-RUNTIME-002）

VP 与陈方柱使用**同一套 0-token 事件门控原语**（哨兵 + notify_on_output），不冲突，可合并为一个守护进程：

| 属性 | VP 轨 | 陈方柱轨 | 冲突？ |
|------|-------|---------|--------|
| 哨兵 | `AGENT_LOOP_WAKE_vp` | `AGENT_LOOP_WAKE_chenfangzhu` | **不冲突**（不同正则→各自会话） |
| 数据源 | `.vp-loop-sentinel.jsonl`（append-log） | `data/chenfangzhu/inbox/*.json`（file-queue） | **不重叠** |
| 目标会话 | VP 的 Cursor IDE | 陈方柱的 Cursor IDE | **独立会话** |
| 守护脚本 | `vp-loop-bridge.py`（已写） | `chenfangzhu-router.py`（已跑通） | **可合并** |

合并后：单 systemd unit / 单后台 shell → 同时守护两条队列 → 运维减半。哨兵正则不同 = `notify_on_output` 各自命中各自的会话，不串扰。

---

## 7. 修订

- `20260606-3` 增 §6.6 VP/陈方柱 watcher 统一（OR-RUNTIME-002）；双轨不冲突（哨兵/会话/数据源三隔离）
- `20260606` 增 §6 运行时人格解耦 + 订阅 IDE-opus 文件桥（陈方柱 OR-RUNTIME-001；spike 实证 opus 仅 IDE；C+D 集成）  
- `20260526` V1：Adapter、同步/异步  
- `20260526-2` 增端到端数据流（防 Workflow #001）；总裁「重视架构」  
- `20260526-3` 增 L5 能力自我演进（技能/性能/成本）  
- `20260526-4` §1.2 编排原则：动态执行 + 静态契约 + 可 replay 状态带
