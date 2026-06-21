# 需求分析和系统设计说明书 · VC · V1

> **正式交付件** · 工单 `WO-REQ-TR1-ANALYSIS`  
> **文件名** · `VC-V1-需求分析和系统设计.md`（项目 VC + 文档版本 V1；TR1 门径由 git/`version-manifest` 管）  
> **模版**：[交付件_需求分析和系统设计说明书](../templates/交付件_需求分析和系统设计说明书.md)  
> **机读登记**：`data/projects/vcompany-v1/deliverables-v1.json`  
> **架构设计（只读）**：[VC-V1-架构设计](VC-V1-架构设计.md)

---

## 文档信息

| 项 | 内容 |
|----|------|
| 项目名称 | 虚拟公司 v1（vcompany-v1） |
| 版本 | V1.3 · 全量恢复（19 OR 七段式 + 第二篇 §1–§8） |
| 作者 | 陈方思（系统工程师） |
| 评审 | 陈方端 peer · 陈正孤 集成 REV · 陈方柱 SR 会签 |
| 关联工单 | WO-REQ-TR1-ANALYSIS |
| OR 真源 | `data/tr1-or-list.json` |

---

# 第一篇 需求分析

## 0. 为何 TR1 需求必须加重（相对 Workflow）

| Workflow 问题 | vcompany TR1 对策 |
|---------------|-------------------|
| 需求边界含混，后来缠入 OR/bridge/engine | 章程 In/Out + 本仓 OR **仅** vcompany/TB-001 |
| 验收不可衡量，TR 过轻（#004） | 每条 R-xx + 失败标准；VP 签字；**禁** spawn 前报完成 |
| stage 无输入输出契约（#001） | 需求层规定：**固定 artifact 路径** + `artifactOk` |
| 巡检/PM 口头 PASS（#005） | 验收 = **文件 + JSON 脚本**，见 R-12 |

---

## 1. 背景与目标

| 项 | 说明 |
|----|------|
| **干系人** | 总裁（决策）、VP（门禁）、陈小二 PO（TR1 方案共创 + 后续执行）、23 AG（团建参演） |
| **问题** | 多 Agent 组织缺少可复制的 IPD 样板、能力分级与可验收团建 |
| **目标** | 在 `vcompany` 仓落地 **M0**：文档 + 看板 + TB-001 团建验收，**不** 恢复外部业务 OR |
| **成功定义** | TR1 VP 签字 + TB-001 结案（VP-TB-001） |
| **架构目标** | AG 能力**自我演进**（技能 / 性能 / 成本），见 [AG能力自我演进架构](../05-arch/AG能力自我演进架构_V1.md) |

---

## 2. 范围

### 2.1 In Scope

- 章程、市场分析、组织编制、能力分类/认证规划
- IPD 文档、TR1/DCP 材料、团建 benchmark 与评分
- `dashboard/tb-001-roster.json`、`scripts/org-health.sh`、`scripts/tb-001-*.sh`
- OpenClaw PO spawn（**TR1 后**）；`vcompany-inbox/TB-001-charter.md`
- M0 可靠性策略（E1–E5、重试、UsageEvent 契约 — 文档级）

### 2.2 Out of Scope

- Workflow / bridge / engine 任何代码或 OR 队列
- AG 横向互聊、自动多 Agent 编排（M2）
- Dashscope 作为主供应商（v1）
- TR1 前业务代码大改（除 TR1 批准之「团建代码包」）

---

## 3. 假设和约束

### 3.1 假设

- OpenClaw spawn 引擎稳定可用；vcompany 与 OpenClaw 逻辑解耦
- DeepSeek/Cursor/Gemini/Anthropic 订阅在 M0 期内有效
- WSL 访问 Google 可能失败（E4 场景），Gemini 市场步可 skip 并登记

### 3.2 约束表

| 类型 | 约束 | 影响 |
|------|------|------|
| 成本 | TR1 灵芽 ¥50 cap；TB-001 成本 ≤¥60（分项） | spawn 前须估算 TOKEN |
| 合规 | .env/PAT 不入库；secrets 仅示例 | bootstrap 不包含真实凭证 |
| 技术栈 | opus 仅 Cursor IDE GUI 可用（headless 仅 grok/composer） | 深审需文件桥路由 |
| 组织 | 禁止 AG 横向互聊；仅 PO spawn | 编排唯一真源 |

### 3.3 业界需求工程规范 CHECKLIST

> 真源：`data/role-standards/checklists/syseng-v1.json`

| 规范 ID | 类别 | 规范名称 | 处置 | 证据章节 | 理由 |
|---------|------|----------|------|----------|------|
| REQ-001 | 需求完整性 | 每条 OR 有 ID/优先级/验收用例 | follow | §5A 七段式 | — |
| REQ-002 | 可追溯性 | OR→FT→SR→AR 双向追溯 | follow | 第二篇 §8.1 | — |
| REQ-003 | 可度量验收 | 验收用例可执行或直接复现 | follow | §4 R-xx 表 | — |
| REQ-004 | 约束显式化 | 技术/组织/成本约束入文档 | follow | §3.2 | — |
| REQ-005 | 范围边界 | In/Out 明确，防 scope creep | follow | §2 | — |
| REQ-006 | 竞争分析 | 友商/业界方案对标 | follow | §4.1 | — |
| REQ-007 | NFR 分析 | 非功能需求独立章节 | follow | §5 | — |

---

## 4. 功能需求（可衡量验收）

| ID | 需求 | 验收标准（可衡量） | 关联 OR |
|----|------|-------------------|---------|
| R-01 | 项目建仓 | `vcompany` 可 clone、CI 通过、章程 In/Out 明确 | OR-VC-001 |
| R-02 | 概念决策记录 | DCP1 纪要含 Go/No-Go + 团队方案 A/B/C | OR-VC-001 |
| R-03 | TR1 需求包 | OR 列表 + 本文档 + VP 签字记录 | OR-VC-001 |
| R-04 | 团建交付 | 23 roster 终态；meanScore≥70；≥21 人 score≥60 | OR-TB-001 |
| R-05 | 成本上限 | 成功路径 ≤¥50；预备池 ≤¥10；规划基准 ¥35～42 | OR-TB-001 |
| R-06 | 可靠性 | maxAttempts=3；green 不再 spawn；失败 billable=false | OR-DFX-001 |
| R-07 | PO 编排 | 仅 PO spawn；无 AG 横向；通道纪律（陈正秋 Shell） | OR-GOV-001 |
| R-08 | 市场洞察 | `tb-001-insight.md` ≥3 条，每条含 https URL | OR-MKT-001 |
| R-09 | 能力认证 | 团建后矩阵更新；L0→L1 规则见认证说明 | OR-CAP-001 |
| R-10 | 运行时 Adapter | TR1 冻结 `IRuntimeAdapter`；OpenClaw 异步 spawn；M0 可 sync 封装 | OR-VC-001 |
| R-11 | 方案成本可算 | TR1 方案 A/B/C 成本表；PDCP 仅引用 | OR-VC-001 |
| R-12 | 验收证据 | 禁手改状态；PASS=`artifactOk`+脚本；不引用 Workflow `/api/ors` | OR-VC-001 |
| R-13 | TR1 质量 | Workflow 教训清单 §3 全勾 | OR-VC-001 |
| R-14 | 能力自我演进 | 三维闭环 Observe→Evaluate→Decide→Act；L5 演进层；人类门禁 | OR-EVOL-001 |
| R-15 | 规范发布与执行 | 多文件规范入注册表；spec-run 派 AG 落地；纳入能力演进闭环 | OR-EVOL-001/OR-SPEC-001 |
| R-16 | 编排竞争分析 | 含业界对标、Workflow 反例、否决特性树 | OR-VC-001 |
| R-17 | 真实交付验证 | headless outbox 被 Checker 拒绝；IDE outbox 通过；新增 AG 零脚本改动 | OR-VERIFY-001 |
| R-18 | 调度器职责归位 | VP 不直接 dispatch；WO 节点完成自动推进；E2E 探针 | OR-SCHEDULER-001 |
| R-19 | 问题单闭环 | ISSUE-SCHEMA 定义；P0 唤醒 VP；Issue-WO 追溯 | OR-ISSUE-001 |
| R-20 | VP 例行自动化 | 每日日报生成；异常唤醒；不手动推正常工单 | OR-VP-ROUTINE-001 |
| R-21 | 工具链规范落地 | 工单模板含适用规范节；GSD must-haves 可机器验证 | OR-TOOLCHAIN-001 |
| R-22 | AG 上下文预算管理 | contextTokens 监控；超阈值触发 session 轮换；任务级隔离 | OR-CONTEXT-001 |
|| R-23 | 跨机/外网协作 | AG 跨机接入、契约化传输、身份信任边界；fail-closed | OR-XMACHINE-001 |

**失败标准（反例）**：

- 未过 TR1 即 spawn 或改团建代码包 → **违规，TR 作废**
- 无 OR 锚点的大段需求 → **不得进入 DCP2**
- 口头「已完成」无 roster/JSON 证据 → **不算验收**

---

## 4.1 竞争分析与方案对比（R-11 / R-16）

| 项 | 真源 |
|----|------|
| 团队编制 A/B/C + 成本 | TR1-方案备选与成本估算_V1.md |
| 编排/runtime 业界对标 | TR1-编排竞争分析与方案对比_V1.md（详见下方扩展） |
| 演进与 Hermes 式 norm 闭环 | AG能力自我演进架构_V1.md §8 |
| Workflow 反例 | TR1-Workflow教训与反模式清单_V1.md |
| TR1 裁定 | **M0 方案 A（ManualPO）**；否决 Workflow 特性树；M1 FlowRunner |

---

### 4.1A 竞品深度对比：CrewAI / LangGraph vs vcompany（2026-06-21 补充）

> 总裁要求补充 CrewAI 和 LangGraph 的竞分和方案对比。

#### 一句话定位

| 系统 | 本质 | 适合场景 |
|------|------|---------|
| **CrewAI** | 角色扮演式多 AG 任务协作框架 | 快速原型：内容生成/研究分析/一次性多步任务 |
| **LangGraph** | 状态机图驱动的工作流引擎 | 复杂分支工作流：含人工中断/条件路由/持久状态 |
| **vcompany（本系统）** | AI 编排型**组织操作系统** | 生产级持续运营：有编制/成本/绩效/演进/合规要求的真实公司 |

---

#### 核心维度对比

| 维度 | CrewAI | LangGraph | vcompany |
|------|--------|-----------|---------|
| **编排模式** | 角色+目标驱动，sequential/hierarchical crew | DAG 状态机，节点=AG/函数，边=条件路由 | Hub-Spoke 单一派发（INV-1）+ 文件桥 + 事件门控 |
| **调度策略** | Manager agent 自动分配任务 | 图引擎按 state 路由下一节点 | WO DAG 显式依赖链 + dispatcher 唯一入口 |
| **人控机制** | 有限（kickoff 前可介入）| 内置 interrupt_before/after（强）| INV-4 强制：演进/sign-off/高危操作必须人控；不可绕过 |
| **可信完成** | 无内置假绿检测（信任 AG 自报）| 无内置验真（信任节点返回值）| 双信号裁决（ping AND outbox.done）+ checker 纯函数验真（INV-3）|
| **成本控制** | 无内置 Token 铁律，运行即消耗 | 无内置 Token 铁律 | INV-2 强制：贵资源 O(任务数)不是O(时间)；空闲0Token；超cap自动停 |
| **持久性/韧性** | Session 级，无内置跨会话持久 | Checkpointer 可持久（需配置）| systemd 常驻守护 + 文件队列（进程崩溃队列不丢）|
| **AG 能力管理** | 无（角色是代码定义，不可演进）| 无 | roster + capability-matrix + evolution-ledger + 人控 apply（INV-4）|
| **成本/绩效观测** | 无内置成本看板 | 无内置成本看板 | UsageEvent + cost-ledger + dashboard + 绩效考核 |
| **组织结构** | 无（只有 crew，无部门/汇报线）| 无 | 编制名册 + 汇报线 + 岗位契约 + IPD 门径 |
| **合规/审计** | 无（run 完即结束）| 有（state history 可回放）| 每步状态 append-only + git 版本化 + 门禁 PASS 留痕 |
| **跨机协作** | 不支持 | 不支持（单进程/单集群）| UC-8 跨机接入网关 + identity-trust（A10 变化轴）|
| **部署方式** | Python包，嵌入应用 | Python包，嵌入应用/LangSmith云 | 文件系统 + systemd + HTTP dashboard，可本地/私有化部署 |

---

#### 编排模式详细对比

**CrewAI 编排模式：**
```
Crew
 ├─ Agent 1（role="研究员", goal="...", tools=[SearchTool]）
 │    └─ Task 1: "研究XX话题"
 ├─ Agent 2（role="撰写者", goal="..."）
 │    └─ Task 2: "根据研究写报告"（context=Task1输出）
 └─ Process: sequential | hierarchical

问题：AG角色是代码硬编码；任务完成=AG自报（无验真）；每次run重新开始（无持久编制）；无成本控制
```

**LangGraph 编排模式：**
```python
graph = StateGraph(AgentState)
graph.add_node("researcher", research_agent)
graph.add_node("writer", write_agent)
graph.add_conditional_edges("researcher",
    should_continue,           # 条件函数
    {"continue": "writer", "end": END}
)
graph.add_edge("writer", END)

优势：条件路由灵活；interrupt_before="human_review" 支持人工中断
问题：状态机是工程师定义的代码，非数据驱动；无组织级管理；无成本铁律
```

**vcompany 编排模式：**
```
WO DAG（数据驱动，data/work-orders/*.json）:
  WO-REQ-TR1 → WO-DESIGN-TR1 → WO-REVIEW-TR1（依赖链）
      ↓ 完成后由 wo-dag 自动派下一步
  dispatcher（唯一入口，INV-1）
      ↓ preflight检查（通道健康/taskType/角色）
  route-selector（按能力描述符，非硬编码）
      ↓ invoke → file-bridge → inbox
  AG 执行 → outbox
      ↓ checker.verify（纯函数，双信号，INV-3）
  看板绿点 ← PASS（真实完成）

优势：编排是数据（JSON）不是代码；AG可热替换；成本有铁律；完成有验真；组织有管理
```

---

#### 关键差异深度分析

**1. 假绿问题（CrewAI/LangGraph 都有，vcompany 专项解决）**

CrewAI/LangGraph 信任 AG 自报结果——AG 可以说"任务完成"但实际没有真正执行。vcompany 的解决方案：
- **双信号裁决**：必须有 ping（主动信号）AND outbox.done（文件证据）才算完成
- **checker 白名单**：route 字段必须在注册表白名单内（防 headless 伪造）
- **nonce 注入**（M1）：唤醒时注入随机数，outbox 须回显，使零成本伪造成本非零

**2. 成本失控（CrewAI/LangGraph 无铁律，vcompany 有架构级保证）**

CrewAI/LangGraph：运行 crew/graph = 消耗 Token，无内置空转保护。  
vcompany INV-2 铁律：`成本 = O(深度任务数)`，不是 `O(时间)`——
- 贵资源（IDE-opus）**事件门控**：只有真有任务才激活，空闲 Token = 0
- 日 cap 超限自动停派发，不靠人盯

**3. AG 能力无法演进（CrewAI/LangGraph 静态，vcompany 有演进闭环）**

CrewAI/LangGraph：AG 角色/能力是代码定义，改能力=改代码+重部署。  
vcompany：能力演进是数据：`evolution-proposal → CCB 审批 → apply → capability-matrix 更新`，不改代码，人控，可回滚。

**4. 组织vs工具（根本定位差异）**

CrewAI/LangGraph 是**开发工具**——工程师用来构建 AI 应用的框架。  
vcompany 是**组织操作系统**——像 ERP 之于企业，有编制、成本中心、绩效、合规、IPD 门径。

---

#### 方案选择决策树

```
需要 multi-agent 能力？
├─ 是：继续
└─ 否：单 AG 即可

需要快速原型（<1周上线，一次性任务）？
├─ 是：→ CrewAI（最快上手）
└─ 否：继续

需要复杂条件分支 + 人工中断流程？
├─ 是，且不需要组织管理：→ LangGraph
└─ 否，或需要组织管理：继续

需要持续运营（成本可控/AG可演进/合规留痕/编制管理）？
├─ 是：→ vcompany（本系统）
└─ 否但需要复杂工作流：→ LangGraph

需要私有化部署/离OpenClaw运行？
└─ → vcompany（IDE桥/文件桥/Shell探针完全不依赖SaaS）
```

---

---

#### 4.1B 为什么 runtime 调度器自研而不选 LangGraph？

> 总裁追问（2026-06-21）：当前方案里的 RUNTIME 调度器为何要自研不选 LangGraph？

这是一个值得深入回答的架构决策。结论是：**LangGraph 的执行模型与 vcompany AG 的执行模型存在结构性不匹配，但 M1/FlowRunner 阶段可以用 LangGraph 实现 WO DAG 的部分职责**。

> **修订记录**：第一版理由（IDE会话不是函数/0-token铁律）被总裁指出是错的——LangGraph node 内部实现是 IDE 还是 CLI 没有限制，这不是架构约束。  
> 第二版理由（工作流是数据不是代码）也被总裁指出有问题——数据 vs 代码不是核心，动态 DAG 也可以是数据。  
> 以下是正确的分析。

**一、真正的问题：确定性的动态 DAG（运行时拓扑可变）**

vcompany 需要的不是静态 DAG，也不是"可配置的预定义分支"，而是**在执行过程中可以动态修改拓扑的 DAG，且每次变化都可审计可回溯**。

典型场景：
```
场景1：WO-DESIGN-TR1 执行中发现 P0 缺陷
  → 动态插入新节点：wo_dag.insert_before(WO-DESIGN, WO-ISSUE-FIX-001)
  → WO-DESIGN 自动 blocked，等 fix 完成后继续

场景2：VP 决定在 TR1 评审前增加一轮额外 BoN 评审
  → 动态增加节点：wo_dag.add_node(WO-BON-REVIEW, depends_on=[WO-DESIGN])
  → 不重启已完成的节点

场景3：TR1 失败需要回退
  → 动态重路由：wo_dag.cancel_subtree(WO-TR2-*)
  → wo_dag.reroute(WO-TR1-GATE, new_depends_on=[WO-TR1-REWORK])
```

**LangGraph 的核心限制**：图拓扑在 `graph.compile()` 时固定。你可以有条件路由（预先写好的 if/else 分支），但无法在运行时**插入一个事先没有在 graph 里定义过的新节点**。要做到上面的场景，必须退出当前图执行、重定义图、重新 compile、重新启动——这破坏了已完成节点的状态，且不可避免地引入中断。

**vcompany WO DAG 的设计**：
- 每个 WO 是独立的 JSON 文件（`data/work-orders/WO-xxx.json`），含 `dependsOn[]` 字段
- DAG 引擎（wo-dag）只负责读 `dependsOn` 状态，不维护图的拓扑副本
- 在任何时刻，VP/调度器可以直接修改任意 WO 的 `dependsOn`，wo-dag 下一个轮询周期自动生效
- 每次修改都是 git commit，完整审计链（INV-3）

```
# vcompany 动态修改 DAG（不需要重启调度器，不影响已完成节点）
WO-ISSUE-FIX-001.json → {"status":"open", "dependsOn":[], "blocks":["WO-DESIGN-TR1"]}
WO-DESIGN-TR1.json    → {"status":"blocked", "waitingFor":["WO-ISSUE-FIX-001"]}
# wo-dag 下一个轮询：检测到 WO-ISSUE-FIX-001 done → 自动解锁 WO-DESIGN-TR1
```

**二、开放式节点类型（taskType 注册与调度引擎解耦）**

在 LangGraph 中，如果要支持一个新的任务类型（比如新增了一个 `market_insight_v2` taskType），你需要在图定义里增加对应的 node——这意味着改代码+重部署。

在 vcompany 中，taskType 注册在 `data/task-type-registry.json`（一个 JSON 文件）。调度引擎（dispatcher/wo-dag）不感知 taskType 的存在——它只负责写 inbox 和检测 outbox。**调度引擎代码永远不需要随 taskType 扩展而修改**。这是 A4 变化轴（完成判定规则可替换）的本质。

| | LangGraph | vcompany |
|--|--|--|
| 新增 taskType | 修改图定义代码 + 重部署 | 修改 task-type-registry.json（数据）|
| 运行时插入新 WO 节点 | 需退出图、重定义、重启 | 直接写新 WO JSON，下次轮询生效 |
| 拓扑修改审计 | 图 state 历史（checkpointer 里）| git commit on WO JSON（INV-3 标准）|
| 组织管理（roster/成本/绩效）| 自建 | 内置 |

**三、LangGraph 可以用在哪里**

虽然 LangGraph 不适合做 vcompany 的外层调度器，但**M1 阶段有合理的使用场景**：

| 场景 | 用法 | 适配方式 |
|------|------|---------|
| **WO DAG 条件路由**（M1）| 用 LangGraph 的图引擎管理 WO 节点间的条件分支 | LangGraph state → vcompany 文件队列桥接层 |
| **AG 内部复杂任务**（M1+）| AG 执行一个复杂的多步内部任务时，内部用 LangGraph 管理子步骤 | AG 内部使用，外部仍是 vcompany 的 invoke/outbox |
| **human-in-the-loop 模式**（M1）| LangGraph 的 interrupt_before/after 机制比 vcompany 当前手工方式更规范 | 集成到 WO review 节点 |

**四、FlowRunner（M1）的设计选项**

M1 的 FlowRunner 可以有两种实现路线：

```
选项A（纯自研）：
  wo-dag + 自建 DAG 推进引擎 + 条件路由 DSL
  优点：0 额外依赖，与现有文件队列无缝衔接
  缺点：工程量大，DAG 功能需从头实现

选项B（LangGraph 适配层）：
  LangGraph graph → 适配层 → vcompany 文件队列
  适配层职责：graph.node(invoke) → 写 inbox；等待 outbox → 返回 state
  优点：借用 LangGraph 成熟的 DAG 引擎和 human-interrupt
  缺点：引入 LangChain 依赖；需维护适配层；持久化仍需 checkpointer

TR1 裁定：M0 保持自研（文件队列+简单 wo-dag）；M1 FlowRunner 方案待 CCB 决策选A还是B，
不在 TR1 冻结范围内（A2 变化轴保证接口不变，实现可替换）。
```

#### 与 vcompany 的互补关系

vcompany 并不排斥 CrewAI/LangGraph，可以作为 AG 的**内部执行引擎**：

| 层次 | vcompany 负责 | CrewAI/LangGraph 可负责 |
|------|-------------|----------------------|
| 调度/派发/验真 | ✅ dispatcher + checker | — |
| 成本/绩效/合规 | ✅ cost-ledger + gate | — |
| 组织/演进管理 | ✅ roster + evolution-ledger | — |
| AG **内部执行逻辑** | 文件桥 outbox（结果）| ✅ CrewAI crew 作为内部任务执行器 |
| 复杂 AG 内部工作流 | 文件桥 outbox（结果）| ✅ LangGraph graph 作为 AG 内部状态机 |

即：vcompany 是**组织外壳**（调度/验真/成本），CrewAI/LangGraph 可以是 AG 的**内部大脑**（执行复杂任务逻辑）——两者互补而非竞争。

---

## 5. 非功能需求（DFX · M0 最小集）

> 集成评审 C-20260616143707878（BLOCK）：DFX 维度不足。本节已扩展至 10 个 DFX 属性，各属性在第二篇 §3 有对应 NFR 详细设计（含备选取舍/降级/度量基准）。

| 属性 | M0 要求 | 关联 OR / §3 |
|------|---------|------------|
| **可靠性** | E1–E5 分类+指数退避重试；maxAttempts(配置)；fail-closed；失败 billable=false | OR-DFX-001 / §3.2 |
| **可观测性** | 看板 HTTP 可访问无404；UsageEvent 可审计；健康信号机读；巡检 0-LLM | OR-HMI-001 / §3.3 |
| **安全/纪律** | INV-1 唯一派发；INV-5 未知/伪造 fail-closed；president_order 仅看板写入；跨机信任域白名单 | OR-GOV-001 / §3.4 |
| **性能/延迟** | 看板响应 <配置超时（预期2s）；spawn 触发 <配置延迟（预期30s）；空闲 TOKEN=0 | OR-DFX-001 / §3.5 |
| **可维护性** | 新增 AG 改动文件≤2个；0处硬编码memberId；配置统一化 | OR-VC-001 / §3.6 |
| **可测试性** | checker 纯函数可单测；gate 命令可在 CI 独立运行；验收标准机器可执行 | OR-VERIFY-001 / §3.7 |
| **可部署/可复制** | 第二用户按 bootstrap checklist 可运行 M0；secrets 不入库 | OR-VC-BOOTSTRAP-001 / §3.8 |
| **上下文预算** | session contextTokens 监控；超阈值触发 session 轮换；记忆下卸与重注入 | OR-CONTEXT-001 / §3.9 |
| **可扩展性** | IRuntimeAdapter TR1 冻结；路由表只增不改；ManualPO→FlowRunner 不触发上层改动 | OR-VC-001 / §3.10 |
| **可恢复性** | 进程/会话崩溃后从文件队列重建；systemd Restart=always；未消费 inbox 不丢失 | OR-DFX-001 / §3.2（降级策略）|
| **成本可归因** | cap/预备池/单人 retryBudget 引配置真源；UsageEvent 含 billable/taskRef；超 cap 停派发 | OR-DFX-001 / §3.1 |
| **易用性** | 总裁5分钟可读进展；VP 例行工作自动化；bootstrap checklist 每步有验证方式 | OR-HMI-001 / §3.11（注：易用性横切所有涉人 FT）|

---

---

## 5B. 术语表

> 集成评审 C-20260616143754032（WARN）：很多缩写和术语，不知道啥意思，没有术语表。

| 术语 / 缩写 | 全称 / 解释 |
|------------|------------|
| **OR** | Organizational Requirement（组织需求）——公司级业务需求，是需求分析的输入真源 |
| **FT** | Feature（特性）——系统对外提供的功能行为，由 OR 推导，用户可感知 |
| **SR** | System Requirement（系统需求）——描述系统如何运作才能实现 FT |
| **AR** | Architecture Requirement（架构需求）——分解到具体架构层/面/元素的实现需求 |
| **AG** | Agent——AI 员工，执行特定职责的 AI 实体（如陈方思/陈方柱/陈小二等） |
| **PO** | Product Owner——产品负责人，当前由陈小二承担，是唯一合法的工单派发者 |
| **VP** | Vice President——副总裁，公司经营管理层，负责门禁/异常升级/规范执行 |
| **INV-1~5** | 架构不变量，见架构V4.0 §3.6：INV-1=唯一派发；INV-2=贵资源事件门控；INV-3=真源机读可信；INV-4=演进须人控；INV-5=fail-closed |
| **L1~L5** | 公司级分层（架构V4.0 §3.1）：L1决策治理/L2经营管理/L3业务执行/L4能力资源/L5运行基座 |
| **三面** | 数据面（执行搬运）/控制面（调度决策）/管理面（治理观测），架构V4.0 §3.2 |
| **dispatcher** | 调度门面——统一派发入口，唯一能发工单给 AG 的组件 |
| **checker** | 完成校验器——纯函数，验证 AG outbox 是否真实完成 |
| **trigger-plane** | 触发面——事件门控唤醒层，只在有事件时激活 AG IDE 会话 |
| **outbox** | AG 完成工单后写入的输出文件，是交付件的载体 |
| **inbox** | 待处理工单文件，AG 轮询后处理 |
| **op-claw / OpenClaw** | AG 运行平台，提供 spawn/invoke 能力 |
| **IDE桥接 AG** | 运行在 Cursor/VS Code IDE 会话中的 AG（如陈方思/陈方柱），需要事件门控唤醒 |
| **headless** | 无 IDE 界面直接运行的 AG 模式，适合 grok/composer 等低成本模型 |
| **deep_review** | 深度审查任务类型，需要 opus 级模型，须通过 IDE 桥接运行 |
| **WO** | Work Order（工单）——系统执行任务的最小单元 |
| **WO DAG** | 工单有向无环图——工单之间的依赖和推进关系 |
| **spec-run** | 规范可执行化工具，将规范条文转换为可验证的执行计划 |
| **DEBT-01/02** | 架构债：DEBT-01=唤醒信任根待补活测；DEBT-02=完成信任根可伪造（M1演进） |
| **E1~E5** | 异常分类：E1=网络超时；E2=AG代码错误；E3=IDE不可达；E4=网络故障；E5=成本超限 |
| **billable** | 可计费——任务执行消耗的 Token 是否应计入成本 |
| **fail-closed** | 预设失败为安全态——未知/伪造/缺信号时默认拒绝而非放行（INV-5）|
| **CL-1~5** | 管理面控制回路（架构V4.0 §5.8）：CL-1成本控制/CL-2门径治理/CL-3异常升级/CL-4组织晋升/CL-5演进治理 |
| **vp-cerebellum** | VP 小脑——0-LLM 巡检脚本，实现 VP 例行工作自动化 |
| **nonce** | 随机一次性令牌——用于唤醒时注入防伪造（DEBT-02 M0最小信任锚）|
| **bootstrap** | 引导安装——从零建立 vcompany 的逐步操作清单 |
| **roster** | 编制名册——记录所有 AG 成员信息的数据文件 |
| **IPD** | Integrated Product Development（集成产品开发）——产品研发流程框架 |
| **TR1/DCP** | Technical Review 1（技术评审一阶段）/ Decision Checkpoint（决策检查点）——IPD 门径 |
| **TB-001** | Team Building 001（团建001）——首次 AG 团队建设活动 |

---

## 5A. OR 清单与七段式展开

### OR 清单汇总（25 条）

> V1.10 新增 2 条 OR：OR-HMI-BOARD-001（全套管理看板）、OR-HMI-VP-WORKBENCH-001（VP工作台）  
> V1.11 新增 2 条 OR（总裁 2026-06-17 补充）：OR-HMI-WO-UNIFIED-001（工单创建统一规范）、OR-HMI-IM-001（IM多媒体通道）

| OR ID | 标题 | 优先级 | 状态 | Owner |
|-------|------|--------|------|-------|
| OR-VC-001 | 虚拟公司 v1 组织与 IPD 样板建仓 | P0 | in_review | vp |
| OR-HMI-001 | 总裁人机接口（体验·团队·配置地图） | P0 | in_review | vp |
| OR-MFLOW-001 | 微流程模版与 SKILL 体系 | P0 | in_review | vp |
| OR-VC-BOOTSTRAP-001 | VC 从 0→1：场景分析、角色工作台、bootstrap 清单 | P0 | approved_r18 | vp |
| OR-TB-001 | 团建 TB-001：23 AG benchmark + 评分 | P0 | in_review | po |
| OR-DFX-001 | M0 可靠性/重试/TOKEN 可观测 | P0 | in_review | vp |
| OR-GOV-001 | PO Hub 编排与 spawn 纪律 | P0 | in_review | po |
| OR-MKT-001 | 市场洞察 TB-001 交付 | P1 | in_review | gemini |
| OR-CAP-001 | AG 能力 L0→L1 认证 | P1 | in_review | vp |
| OR-EVOL-001 | AG 能力自我演进（技能/性能/成本） | P0 | in_review | vp |
| OR-SPEC-001 | 规范 spec-run（能力演进执行臂） | P0 | in_review | vp |
| OR-RUNTIME-001 | AG 人格/运行时解耦 + 订阅 IDE-opus 文件桥 | P1 | draft | vp |
| OR-RUNTIME-002 | VP 唤醒投递从 stop-hook 迁事件门控 | P1 | draft | vp |
| OR-VERIFY-001 | 真实交付验证机制——TaskType Registry + 泛化 Checker | P0 | draft | ag-chenfangsi |
| OR-SCHEDULER-001 | 调度器职责归位——L1 触发层 + WO DAG 自动推进 | P1 | draft | ag-chenfangsi |
| OR-ISSUE-001 | 问题单（Issue）流程——分级分诊 + 状态机 | P1 | draft | ag-chenfangsi |
| OR-VP-ROUTINE-001 | VP 例行工作日历——团队健康/规范执行/进展/调度器巡检 | P1 | draft | ag-chenfangsi |
| OR-TOOLCHAIN-001 | 开发工具链规范——OpenSpec/Superpowers/gstack/GSD | P1 | draft | ag-chenfangsi |
| OR-CONTEXT-001 | AG 上下文预算管理——调度层保证 AG 处理性能最高 | P1 | draft | ag-chenfangsi |
| **OR-HMI-BOARD-001** | **全套管理看板——团队看板+项目看板+多视图（UI/CLI/SDK）** | **P1** | **draft** | **ag-chenfangsi** |
| **OR-HMI-VP-WORKBENCH-001** | **VP工作台——结构化任务规划接口（替代非正式聊天工单）** | **P1** | **draft** | **ag-chenfangsi** |
| **OR-HMI-WO-UNIFIED-001** | **工单创建统一规范——聊天/看板/CLI/IM 跨通道一致接口和模板** | **P1** | **draft** | **ag-chenfangsi** |
| **OR-HMI-IM-001** | **IM 多媒体通道——文字/语音/图像/视频，按场景选最高效的交互模态
|| OR-XMACHINE-001 | AG 跨机/外网协作——跨主机接入、契约化传输、身份与信任边界 | P1 | draft | ag-chenfangsi |** | **P1** | **draft** | **ag-chenfangsi** |

---

### OR-VC-001 · 虚拟公司 v1 组织与 IPD 样板建仓 · P0

> 集成评审说明（C-20260616143934118 WARN）：关于"AG横向互聊"前后不一致——**澄清**：OR-VC-001 的 Out 是"AG 自由横向互聊"（无结构化的 AG-to-AG 直接聊天）；OR-MEETING-001 引入的"结构化群聊会议"（有主持人、经 dispatcher、有纪要）是 **In**，两者不矛盾。详见本 OR 规范约束。

| 段 | 内容 |
|----|------|
| **标题** | 虚拟公司 v1 组织与 IPD 样板建仓 |
| **描述** | 建立 vcompany 组织章程、IPD 文档体系、看板与 CI 地基；明确 In/Out 范围——**In**：本仓+OpenClaw N 个 AG 团建、有主持人的结构化群聊会议（OR-MEETING-001）；**Out**：Workflow 业务 OR 队列、**AG 自由横向互聊**（无结构化直接聊天，M2 后才考虑）。交付可 clone、可评审、可团建的样板仓。 |
| **价值** | 总裁可在单仓看见 IPD 全链路（OR→FT→交付件→看板）；为 TB-001 团建与后续 M0 产品提供唯一真源；避免假绿；"AG 自由横向互聊=Out"保证编排纪律（INV-1），防止 AG 间绕过 PO 私自协商。 |
| **客户与场景** | 总裁审 TR1/PDCP——场景：每日看燃尽→读 OR→批日计划→TR1 过点。VP 编排文档与门禁——场景：VP 开 workspace，小脑汇报异常，VP 签批评审。PM 导入编制数据——场景：新 AG 加入时更新 roster.json，自动纳入调度。 |
| **验收用例** | ①（给总裁）CDCP 一页纸可引用，进展入口可 HTTP 访问；②（给 VP）TR1 VP 签字与 OR 列表齐全，role_gate PASS；③（给开发）CI vcompany-ci/qa 可在 PR 触发；④config-manifest.json 可机读覆盖关键路径。 |
| **规范约束** | 章程 In/Out 以 docs/00-charter 为准；**AG 自由横向互聊=Out（INV-1），结构化群聊会议=In（OR-MEETING-001，须经 dispatcher 建会）**；禁止 main 直推；Workflow /api/ors 不得作验收真源。 |
| **分析** | OR-VC-001 的核心价值是"建立可信的组织基础设施"，而不只是"建一个仓库"——可信=绿点可信/进展可读/变更可审计/角色可追溯。 |
| **Owner / due** | VP · 2026-05-29 |

---

### OR-HMI-001 · 总裁人机接口（体验·团队·配置地图）· P0

> 集成评审 C-20260616144307134（WARN）：验收用例看不懂，从谁的角度看验收？规范约束也是，约束谁？已加"验收主体"和"约束对象"标注。

| 段 | 内容 |
|----|------|
| **标题** | 总裁人机接口 |
| **描述** | 解决总裁五痛点：①配置散乱→统一 config-manifest；②登录四类→spawn 自检脚本；③勿当传声筒→VP/PO 自主推进，只在异常时联系总裁；④成本不可见→成本日报看板；⑤进展难找→单一进展入口。 |
| **价值** | 总裁 5～30 分钟可读进展、少登录多通道；PO/VP 自主推进无需总裁逐条踢；降低 TOKEN 与 reconnect 焦虑；总裁发令有单一入口不被 AG 冒充。 |
| **客户与场景** | **总裁**：早打开进展入口→点待办链接→批示 president_order→看 QA 例行页知 CI 状态。**VP**：维护 config-manifest，保证链接有效。**PO/PM**：看 team-admin 管理成员，更新 roster。 |
| **验收用例** | ①（**总裁验**）进展入口 §0 链到燃尽/QA/TR1 材料，全链接可点开无 404；②（**VP验**）config-manifest.json 覆盖关键路径且各路径文件存在；③（**PO/PM验**）team-admin.html 可增删改成员并同步 roster；④（**运维验**）spawn-access-check.py 无需总裁登录可跑通四类通道检查。 |
| **规范约束** | **约束总裁**：HMI 单入口 per 角色，不绕过进入内部系统。**约束 AG**：禁止冒充总裁发 president_order（指令仅看板写入）。**约束 VP**：配置真源不入库 .env/PAT。 |
| **Owner / due** | VP · 2026-05-29 |

---

### OR-MFLOW-001 · 微流程模版与 SKILL 体系（C10 团建可练）· P0

> 集成评审 C-20260616144610994（BLOCK）：提供哪些微流程，需求不清晰。已补充四类微流程定义和适用场景。

| 段 | 内容 |
|----|------|
| **标题** | 微流程模版与 SKILL 体系 |
| **描述** | 定义 **C01/C05/C10/C20 四类标准微流程**：C01=单人单步任务（检查、巡检）；C05=单人多步任务（写文档、设计稿）；C10=多人协作（团建演练、评审轮次）；C20=全流程生产（含 gate 验收，TR 期不改语义）。各流程以 proc-meta SKILL 形式挂载，PO 按 taskType 选用，AG 读 SKILL 执行。TR1 锁需求级流程定义，团建 TB-001 用 C10 演练协作。 |
| **价值** | PO 派发任务时有标准流程壳，不用每次自由组装；C10 使团建"按流程协作"可量化评分；C01/C05 减少 AG 执行中的不确定性；微流程与 spec-run 演进臂对齐，规范可执行化。 |
| **客户与场景** | VP/架构师写 catalog 定义；PO 按 taskType 选 C01-C20；AG 读 SKILL 执行流程步骤。场景①：团建 TB-001 第一步 PO 选 C10 协作流程→AG 按 plan→execute→verify→纪要执行→评分。场景②：系统工程师写需求分析选 C05→按模板写 §1-§8→gate 验收。 |
| **验收用例** | ①data/micro-flow-catalog.json 含 C01/C05/C10/C20 各自：定义、适用场景、最小步骤序列、验收条件；②C10 流程可在 TR1 demo 中端到端执行（plan→execute→verify→纪要）；③proc-meta SKILL 路径文档化，可被 OpenClaw 加载；④TR1 需求分析中 §2 FT-MFLOW-001 引用微流程为锁需求项。 |
| **规范约束** | C20 生产 gate 语义 TR1 期不改（CCB 互搏定案）；微流程变更走 evolution 或 CCB，禁止静默改 catalog；C01-C10 TR1 期可迭代，C20 需 CCB 评审。 |
| **分析** | M0 先锁 C01/C05/C10 基础定义，C20 视 TB-001 团建结果和 CCB 决策迭代；微流程粒度控制在"一次完整协作场景"而非"一个API调用"，确保对人和AG都可理解可执行。 |
| **Owner / due** | VP · 2026-06-03 |

---

### OR-VC-BOOTSTRAP-001 · VC 从 0→1：场景分析、角色工作台、bootstrap 清单 · P0

> 集成评审 C-20260616144736300（BLOCK）：从0→1范围不清晰，为何是向导编排PDCP而不是向导建立团队和流程？已补充范围说明：0→1包含建团队/建流程/建工具链，M1向导优先覆盖"建公司核心步骤"，PDCP向导是其中一部分。

| 段 | 内容 |
|----|------|
| **标题** | VC 从 0→1：建团队、建流程、建工具链 |
| **描述** | 第二用户可复制 vcompany——**"0→1"的范围**：①建团队（roster/编制/角色汇报线配置）②建流程（IPD门径配置/工单模板/看板）③建工具链（OpenClaw接入/IDE桥接/巡检脚本启动）④建监管（VP小脑/dashboard/ISSUE流程）。M0 以 bootstrap checklist（S0–S6 逐步操作）完成；M1 以交互式向导覆盖①②③④，降低手工配置负担。M1 排 PDCP 不是"只做 PDCP 向导"，而是"整个 bootstrap 向导进入 PDCP 排期规划"。 |
| **价值** | 降低「建多 AG 公司」边际成本；总裁 R-18 战略（多 AG 公司可复制）落地；对外演示完整 0→1 路径（非只是文档克隆）。 |
| **客户与场景** | 总裁、潜在第二客户、VP 售前。场景：clone 仓→按 checklist S0 配 .env/hooks→S1 建编制名册→S2 配 AG 通道→S3 启基础设施→S4 过门径 CDCP→S5 跑团建→S6 日常运营。 |
| **验收用例** | ①bootstrap checklist_M0.md 含 S0–S6 完整步骤，每步有"验证方式"列；②checklist 覆盖建团队/建流程/建工具链/建监管四大模块；③角色工作台表覆盖总裁/VP/PM/AG；④文档明确 M0 无一键 SaaS；⑤M1 向导条目（涵盖四大模块）进入 PDCP 排期，而非只是 PDCP 配置向导。 |
| **规范约束** | 总裁 2026-05-27 认可 R-18；bootstrap 不替代 TR1/PDCP 门禁；secrets 仅 .env 示例，不入库；M0 checklist 每步失败须有错误信息，不允许跳步继续。 |
| **分析** | "M1向导排PDCP"是排期决策，不是说向导只覆盖PDCP；0→1的核心障碍是团队配置和工具链接入，PDCP向导只是其中一个子流程。 |
| **Owner / due** | VP · 2026-06-10 |

---

### OR-TB-001 · 团建 TB-001：23 AG benchmark + 评分 · P0

| 段 | 内容 |
|----|------|
| **标题** | 团建 TB-001 |
| **描述** | OpenClaw 23 AG 按 benchmark 跑通 Observe 步；roster 终态、meanScore≥70、成本≤cap；manual(T3) 与 CCB 顺序互搏定案；TR1 Go 后方可 spawn。 |
| **价值** | 首波能力数据与团建文化；验证 PO 编排与 spawn 纪律；为 CAP/EVOL 提供 Observe 输入。 |
| **客户与场景** | PO 分批 spawn；VP 看 roster 燃尽；总裁看 TB 看板。场景：TR1 后 PO 开第一波→23 人 benchmark→VP-TB-001 签字。 |
| **验收用例** | ①dashboard/tb-001-roster.json 23 人终态；②meanScore≥70 且 ≥21 人 score≥60；③团建成本在 cap 内且有 usage 事件；④VP-TB-001 团队 PASS 与 manual 磁带定案；⑤CCB 变更后仅重验受影响 benchmark。 |
| **规范约束** | 前置：TR1 Go；spawn 路由表 gate；green 不再 spawn；maxAttempts=3；GitHub merge ≠ 团建 PASS。 |
| **Owner / due** | PO · 2026-06-06 |

---

### OR-DFX-001 · M0 可靠性/重试/TOKEN 可观测 · P0

| 段 | 内容 |
|----|------|
| **标题** | M0 可靠性/重试/TOKEN 可观测 |
| **描述** | 团建与 M0 运行可靠性：E1–E5 异常策略、roster 重试字段、失败 attempt billable=false、usage-events 可审计 TOKEN。 |
| **价值** | 成本可控、失败可解释；避免僵尸 run 与无限 spawn 烧 TOKEN。 |
| **客户与场景** | VP/运维陈正秋探针；PO 看 roster 重试；总裁看成本摘要。场景：spawn 失败→重试池→超限 fail-closed。 |
| **验收用例** | ①TB-001-可靠性异常与重试_V1 文档 E1–E5 齐全；②roster 含 maxAttempts/reliability 字段；③usage-events schema 可记录 billable 标记；④重试池策略与互搏 debate-tr1-reverify 一致。 |
| **规范约束** | 陈正秋 infra 仅 Shell 探针；禁止手改 Redis/run 状态冒充 PASS。 |
| **Owner / due** | VP · 2026-06-06 |

---

### OR-GOV-001 · PO Hub 编排与 spawn 纪律 · P0

| 段 | 内容 |
|----|------|
| **标题** | PO Hub 编排与 spawn 纪律 |
| **描述** | 仅 PO spawn；无 AG 横向；spawn-routing.json 门禁；ag-access-catalog 四类登录；spawn-access-check 自检。 |
| **价值** | 单一编排真源；降低越权 spawn 与通道混乱；PM .pm-response 可审计。 |
| **客户与场景** | 陈小二 PO 编批 spawn；VP 查路由表；总裁看 spawn 自检报告。场景：taskType=engine_code→cursor-agent。 |
| **验收用例** | ①workflow/config/spawn-routing.json 与 AGENTS 一致；②ag-access-catalog.json 四类通道齐全；③spawn-access-check.py CI 或例行可跑；④无 AG 横向互聊（章程 Out）；⑤pm-spawn-gate.sh 可机读验收 .pm-response。 |
| **规范约束** | bridge_down 派 chenzhengqiu 非 cursor-agent；高成本 spawn 需 vp_approved=1；OpenClaw gateway 状态与 spawn 分离验收。 |
| **Owner / due** | PO · 2026-06-03 |

---

### OR-MKT-001 · 市场洞察能力——AG 可产出有 URL 证据的市场分析 · P1

> 集成评审 C-20260616144839553（WARN）：这是事务，不是需求吧。已重构为能力需求：系统需要具备让 AG 产出有效市场洞察的能力（而不只是"完成团建市场步"这个事务）。

| 段 | 内容 |
|----|------|
| **标题** | 市场洞察能力——AG 产出有 URL 证据的市场分析 |
| **描述** | **能力需求**：系统需要支持 AG 执行市场分析并产出有效洞察——每条洞察有可访问的 https URL 证据，不允许纯文本无来源。对应的 AG（陈方无 Gemini IDE）需要有能力连接到互联网资源（Gemini 优先），若环境失败（如 WSL 访问 Google 受限）须明确登记 defer/skip，不允许假装完成。这是公司具备"市场感知能力"的最小交付。 |
| **价值** | 公司决策有真实市场输入，不只靠 AG 内部推断；验证 Gemini 多供应商通道的实际可用性；明确"有 URL 证据才算洞察"的质量标准，防止 AG 输出无来源的臆测。 |
| **客户与场景** | **PO（市场步）**：派发市场洞察任务→陈方无 Gemini IDE 执行→产出 docs/01-market/tb-001-insight.md ≥3条+URL→PO 验收。**VP（通道验证）**：市场步完成=Gemini 通道已验证可用，为后续 Gemini AG 部署提供依据。 |
| **验收用例** | ①insight.md ≥3 条，每条含可访问 https URL（不是本仓内链接）；②环境失败（Gemini/Google 不可达）须明确登记 defer 或 skip，不允许空输出标 PASS；③Gemini IDE 通道可用性记录存档（为后续 AG 能力矩阵提供数据）。 |
| **规范约束** | 父 OR OR-TB-001；URL 须可访问（非死链）；环境问题须明确登记（skip≠PASS）；Dashscope 停用，改 DeepSeek 作为 fallback。 |
| **Owner / due** | gemini · 2026-06-06 |

---

### OR-CAP-001 · AG 能力 L0→L1 认证 · P1

| 段 | 内容 |
|----|------|
| **标题** | AG 能力 L0→L1 认证 |
| **描述** | 团建后更新 ag-capability-matrix；≥21 人 score≥60；Wave-0 doc-only 改 matrix 政策；changelog 可追溯。 |
| **价值** | 能力可度量；认证与团建 benchmark 挂钩；为 EVOL 提供 Evaluate 输入。 |
| **客户与场景** | VP 维护 matrix；PO 团建后刷 L0→L1。场景：团建结束→matrix-wave0-changelog→VP 批。 |
| **验收用例** | ①ag-capability-matrix.json 与全编制表一致；②团建后 ≥21 AG score≥60；③wave0EditPolicy 文档化且互搏定案；④matrix-wave0-changelog.py 可生成变更记录。 |
| **规范约束** | Wave-0 不动 L1 实测仅文档 CAP；类脑 BA-10 Out 不阻塞 v1。 |
| **Owner / due** | VP · 2026-06-10 |

---

### OR-EVOL-001 · AG 能力自我演进（技能/性能/成本）· P0

> 集成评审 C-20260616145008062（BLOCK）：场景写的不太对，应该是AG自我演进的场景。已重写"客户与场景"为 Observe→Evaluate→Decide→Act 四步具体场景。

| 段 | 内容 |
|----|------|
| **标题** | AG 能力自我演进（Observe→Evaluate→Decide→Act 闭环） |
| **描述** | AG 的技能/性能/成本能力随时间持续提升，闭环分四步：**Observe**（收集 AG 执行质量数据：评分/成本/错误率）→**Evaluate**（VP 或 AG 分析短板，提出 evolution-proposal）→**Decide**（VP/CCB 审批：approve/hold_until/reject，人控不自升级）→**Act**（批准后 apply 写回能力矩阵/路由配置，可回滚）。Ollama 秘书是 Act 中"例行巡检演进"的子路线（M1）。 |
| **价值** | AG 能力不固定在团建时刻，可随项目推进持续提升；演进人控可审计可回滚，不会失控；规范/矩阵/注册表变更形成闭环，不靠口头追踪。Ollama 秘书实现后例行巡检 token 成本趋零。 |
| **客户与场景** | **场景1（Observe）**：vp-cerebellum 周期读团建评分/成本日报，发现 ag-X 某类任务错误率高，写入观测记录。**场景2（Evaluate）**：VP 或 ag-X 分析观测数据，提交 evolution-proposal（如"ag-X 增加 code-review SKILL"）。**场景3（Decide）**：VP 审阅提案，approve（立即生效）或 held_until（排期）或 reject；approve 须 VP 签批，AI 不可自批。**场景4（Act）**：apply 写回 capability-matrix 和 tasktype-registry；若失败自动回滚；成功写 changelog 可审计。 |
| **验收用例** | ①AG能力自我演进架构_V1 Observe→Evaluate→Decide→Act 四步闭环文档完整；②evolution-proposal-v1 schema 可提交/审批/apply/回滚；③VP 未批的 apply 被 fail-closed 拒绝（INV-4）；④held_until 字段生效：期间禁止 apply；⑤changelog 含 before/after/approver/ts，git 版本化可审计；⑥Ollama 秘书三阶段路线（M0脚本→M1本地LLM→M2自主）文档化并排期。 |
| **规范约束** | 禁止 PO 无 VP 批 apply held（INV-4）；演进不替代 TB-001 团建 PASS；子 OR OR-SPEC-001 为执行臂（spec-run 是 Act 的验证机制）。 |
| **分析** | 演进闭环的关键设计决策：Decide 步严格人控（INV-4），防止 AG 自升级失控；Observe 步 0-LLM（vp-cerebellum 脚本），不额外消耗 Token；Act 步有回滚机制，演进失败不留半生效。 |
| **Owner / due** | VP · 2026-06-15 |

---

### OR-SPEC-001 · 规范 spec-run（能力演进执行臂）· P0

| 段 | 内容 |
|----|------|
| **标题** | 规范可执行化（spec-run） |
| **描述** | **能力需求**：现有规范条文只是文档，无法验证是否真正落地执行。需要一套"规范注册+可执行化"机制：把规范条目注册到 spec-registry，通过 spec-run plan 生成执行计划，通过 spec-run verify 验收是否达标。每条规范必须明确验收方式（有脚本/defer待补/not_applicable），不允许含糊跳过（skip≠PASS）。这是 OR-EVOL-001 的"演进执行臂"——能力演进的 Act 步如何验证新规范已落地。 |
| **价值** | 规范条文可执行，不只是口头约定；规范变更可通过 spec-run 验收，不靠人工记忆；演进与 QA 门禁统一，减少"文档里有但代码/配置里没有"的漂移。 |
| **客户与场景** | **VP**：TR1 现场执行 spec-run plan live→输出执行计划，若有跳过项直接 No-Go，可观测规范覆盖率。**QA**：跑 qa-baseline-run 验收规范基线。**开发/系统工程师**：每次提交前 spec-verify-policy-gate.py 检查 verifyPolicy 完整性，CI 拦截含隐藏 skip 的提交。 |
| **验收用例** | ①spec-registry.json 每条规范含 verifyPolicy（有 script/defer_*/not_applicable 三选一）；②spec-run plan 输出 plan JSON（无隐藏 skip）；③spec-verify-policy-gate.py 在 CI 中对缺 policy 的条目 BLOCK；④TR1 现场可 live demo plan，失败即 No-Go。 |
| **规范约束** | 父 OR OR-EVOL-001（spec-run 是演进执行臂）；**skip ≠ PASS**（互搏定案，不允许隐藏跳过）；PDCP Go 前 publish 策略须评审。 |
| **Owner / due** | VP · 2026-06-15 |

---

### OR-RUNTIME-001 · AG 人格/运行时解耦 + 订阅 IDE-opus 文件桥 · P1

| 段 | 内容 |
|----|------|
| **标题** | AG 人格/运行时解耦 + 订阅 IDE-opus 文件桥 |
| **描述** | 把 AG「人格(编制)」与「运行时(通道+模型)」彻底解耦，OpenClaw spawn 时按 profileId 选运行时。spike 实证：opus 仅 Cursor IDE GUI 可用，headless 仅 grok/kimi/composer（显式拒绝 opus）。陈方柱 v1 文件桥已跑通 routine/deep 两路。 |
| **价值** | 用订阅版 opus 替代灵芽 metered 深审，opus 成本 = O(deep 任务数) 非 O(时间)，空闲零烧；同一人格可在灵芽-opus/IDE-opus/headless-grok 间按成本-质量择优。 |
| **客户与场景** | VP/架构深审走 IDE-opus；PO 日常走 headless grok（并发·近免费）。场景：OpenClaw 派架构任务→按 taskType 自动分流→deep 唤醒 IDE opus 一次→结果回 outbox。 |
| **验收用例** | ①spike 证据：headless --list-models 无 opus 且 --model opus 被拒（已录）；②文件桥 routine/deep 两路端到端实测通过；③人格一致性：两模型执行前加载同一 persona 前言；④agent-runtime-profiles.json 含 cursor-ide-opus profile；⑤0-token 路由层空闲不唤醒 opus；⑥OpenClaw 可按 profileId 选运行时（目标·M1）。 |
| **规范约束** | opus 仅 IDE GUI；禁止固定间隔 /loop 空转唤醒 opus（事件门控）；agentId 用 chenfangzhu-ide 避冲突；live openclaw.json 改动需备份+网关验证。 |
| **Owner / due** | VP · M1 |

---

### OR-RUNTIME-002 · AG 唤醒机制——从被动等待到事件门控 · P1

> 集成评审 C-20260616145416575（WARN）：写的像问题单，不像OR，也不是给VP专用的。已重构为能力需求：这是对"AG 唤醒机制"的能力需求，不只限于VP，适用于所有 IDE 桥接 AG（VP/陈方柱等），核心是"空闲0Token、有事才激活"。

| 段 | 内容 |
|----|------|
| **标题** | AG 唤醒机制——事件门控、空闲零 Token |
| **描述** | **能力需求**：所有 IDE 桥接的 AG（VP、陈方柱等深审 AG）当前依赖脆弱的 stop-hook 自唤醒，导致频繁误激活和空转烧 Token。需要建立：①事件门控唤醒（只有真正有任务/事件时才 emit 哨兵激活 IDE 会话）；②多 AG 哨兵互不串扰（各 AG 有独立哨兵正则）；③单一守护进程管理多 AG 唤醒（运维成本减半）。 |
| **价值** | IDE 桥接 AG 空闲时 Token=0（INV-2 铁律在运行时层的保证）；事件门控比 stop-hook 更可靠可预测；单一守护进程替代多个 hook，运维减半；适用于 VP、深审 AG 等所有 IDE 桥接 AG，不只是 VP。 |
| **客户与场景** | **VP**：被异常告警/日计划批准/问题单等事件唤醒，空闲不消耗 Token。**陈方柱等深审 AG**：被 deep_review 工单到来时唤醒，任务完成后 session 关闭不空转。**运维**：单一守护进程统一管理，日志可查，出问题有 systemd 自愈。 |
| **验收用例** | ①（给VP）真有事件时 VP IDE 被唤醒，空闲期间无额外 Token 消耗；②（给陈方柱）deep_review 工单到来时唤醒，完成后不被其他 AG 的哨兵误触；③（给运维）合并守护后只有一个 systemd unit，各 AG 哨兵正则互不串扰；④旧 stop-hook 保留作兜底，双轨过渡期无功能退化。 |
| **规范约束** | 禁止无新事件时空转唤醒 IDE 会话（INV-2）；哨兵正则每个 AG 唯一隔离；旧 stop-hook 过渡期保留，不此时强制摘除。 |
| **Owner / due** | VP · M1 |

---

### OR-VERIFY-001 · 真实交付验证机制——TaskType Registry + 泛化 Checker + WO DAG · P0

| 段 | 内容 |
|----|------|
| **标题** | 真实交付验证机制 |
| **描述** | 当前每日打卡存在假绿：headless/脚本代写 outbox 被误判为真实 IDE 完成。需建立 TaskType Registry（各通道打卡方式定义真源）+ 泛化 Checker（纯函数，按 taskType 验证 evidence）+ WO DAG（调度配置与执行解耦）。 |
| **价值** | 看板绿点可信任：绿=真实通道完成（IDE/OpenClaw/Shell），而非脚本冒充。新增 AG 只改 WO DAG members，零脚本改动。 |
| **客户与场景** | 总裁/VP 看 team-admin 看板绿点，可信任 AG 真在线。场景：每日 09:00+ 打卡工单触发→各 AG 按通道完成→Checker 验收→绿点。 |
| **验收用例** | ①headless outbox 反例：Checker 拒绝（tests/test_task_type_checker.py 通过）；②真实 IDE outbox 正例：route=cursor-ide，startedAt≠finishedAt，Checker 通过；③新增 AG 只改 WO DAG members 字段，零脚本改动；④TaskType Registry 改动须经 dev→test→QA gate，contract_gate 零违规。 |
| **规范约束** | Checker.verify 为纯函数，无 IO 副作用；Registry 为唯一真源，禁止绕过 gate 直接修改；WO DAG 成员列表来自工单配置，脚本不得硬编码。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-SCHEDULER-001 · 调度器职责归位——单一派发、WO 自动推进、E2E 探针 · P1

> 集成评审 C-20260616145552062（WARN）：L1定义都改过了吧，没同步；也没定义陈小二是唯一调度者，调度器是可指定的。已更新：使用架构V4.0分层术语（触发面/L2编排层），并明确调度器由角色标识符确定，可按配置指定。

| 段 | 内容 |
|----|------|
| **标题** | 调度器职责归位——单一派发 + WO 自动推进 + E2E 探针 |
| **描述** | 当前调度器职责分裂：VP/pm-loop/PO 三方都在做 dispatch，健康检查只验基础设施不验真实处理能力。需定义：①**触发面**（health-steward/pm-loop/cron 只唤醒 L2 编排层，不替代 PO 直接 dispatch，见架构V4.0 §5.5）；②**唯一调度者**（PO 角色——当前由陈小二承担，可按 roster 配置指定，非写死"陈小二"）；③**WO DAG 推进引擎**（节点完成自动触发下一步）；④**E2E 探针**（发一条探针任务验证调度器真实处理能力）。 |
| **价值** | VP 只做战略决策和异常升级；PO（当前陈小二）是唯一 dispatch 节点，编排有单一真源；触发面与编排层分离，改编排策略不改触发机制；WO 节点完成自动推进，不需要人盯。 |
| **客户与场景** | **VP**：看到工单自动在推进（看板颜色变化），只在异常时收到唤醒。**总裁**：看到团队运转不需要 VP 每步手动触发。**PO（陈小二）**：收到需要决策的调度输入，主动推进下一步，不被 VP 绕过。 |
| **验收用例** | ①（E2E探针）发一条探针任务给 PO（当前陈小二），她回复确认，调度器状态=green；②WO 节点完成→pm-loop 检测→刷新 scheduling-input→唤醒 PO→PO 决策下一步（VP 不介入）；③VP 不直接 dispatch 任务（所有 dispatch 经 dispatcher 单一入口，INV-1）；④WO blocked 状态被系统检测，阻止绕过直接推进。 |
| **规范约束** | 触发面（health-steward/pm-loop）→L2编排（dispatcher/wo-dag）→L4验证（checker），层次不得倒置（架构V4.0 §3.1分层）；PO 角色是唯一 dispatch 入口，可配置指定，非硬编码人名；pm-loop 只写 scheduling-input 和唤醒信号，不直接调 dispatch_task。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-ISSUE-001 · 问题单（Issue）流程——分级分诊 + 状态机 + WO 追溯 · P1

| 段 | 内容 |
|----|------|
| **标题** | 问题单流程 |
| **描述** | 全仓无问题单标准模板/提交入口/状态机。需定义：问题单分级（P0-P3）、状态机（open→triage→in_fix→verify→closed）、与 WO 的追溯关系（一张 Issue 对应哪些修复 WO）、P0/P1 知晓 CCB 的通道。 |
| **价值** | 问题发现→追踪→修复→验收形成闭环，不再靠人工发现和口头追踪。VP/总裁可在看板上看到 Issue 状态，不用每次来问。 |
| **客户与场景** | AG 发现 bug→写 ISSUE-*.json→调度器分诊（P0 唤醒 VP，P1 自动派 AG）→修复→QA verify→closed。总裁看 issues.html 看板了解质量状态。 |
| **验收用例** | ①data/issues/ISSUE-SCHEMA.json 定义标准字段+状态机；②P0 Issue 触发 VP 唤醒（vp-cerebellum 检测）；③P1/P2/P3 Issue 调度器自动分诊派发；④Issue 关闭须关联 WO done 且 QA verify PASS。 |
| **规范约束** | P0/P1 Issue 须有 CCB 知晓记录；Issue 不得无主（必须有 assignee）；修复 WO 必须 dependsOn Issue（追溯）。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-VP-ROUTINE-001 · 公司例行健康管理——VP 自动化巡检 · P1

> 集成评审 C-20260616145716940（WARN）：不限于VP吧，每个AG都有例行工作的，如何在AG内部闭环？澄清：本 OR 聚焦"VP层面的公司级例行管理"（成本/健康/进展/异常升级），AG 个体的例行工作（如打卡、session 轮换）由 OR-VERIFY-001/OR-CONTEXT-001 覆盖。两者分工：AG内部自律→OR-CONTEXT-001；公司级巡检和异常升级→本 OR。

| 段 | 内容 |
|----|------|
| **标题** | 公司例行健康管理——VP 0-LLM 自动巡检 + 异常升级 |
| **描述** | 公司级例行健康管理自动化：VP 的日常职责（成本监控/团队健康/工单进展/规范执行）由 0-LLM 巡检脚本自动完成；只有真正的异常（P0问题/成本超限/stall/CEO上报）才打扰 VP 或总裁。**AG 个体的例行工作**（打卡、session轮换、记忆整理）由 OR-VERIFY-001/OR-CONTEXT-001 在 AG 内部闭环，无需本 OR。 |
| **价值** | VP 不做日常运维，只做战略决策和异常处理；总裁看到公司自动运转，不需要 VP 每步手动推；成本、健康、进展、规范四类巡检全自动化，无 LLM 消耗。 |
| **客户与场景** | **VP**：小脑每日生成日报→只在异常时被唤醒→VP 处理后继续自动运转。**总裁**：只在 CEO 级问题（P0超长未解/成本失控）时收到上报，其余由 VP 自主处理。**区分**：AG 的打卡/session管理是 AG 自己的例行，不是VP巡检。 |
| **验收用例** | ①（给VP）每日 09:30+ 生成日报含五类巡检（成本/健康/进展/规范/异常），VP 不看也不影响业务；②日累计成本超 dailyBudgetCny(配置) 时自动停派发+唤醒 VP；③vp_routine_stall 触发唤醒（活跃 WO ≥stall_hours 无进展）；④P0 级问题自动写升级队列（CEO 通道），不占 VP IDE 回合；⑤VP 不需要手动触发来推进正常工单。 |
| **规范约束** | 巡检脚本 0-LLM（VP IDE 仅异常时消耗，INV-2）；12:00-14:00 休息窗口不主动唤醒；CEO 上报通道独立，不占 VP IDE 回合；**AG 个体例行工作不在本 OR 范围**，见 OR-VERIFY-001/OR-CONTEXT-001。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-TOOLCHAIN-001 · 开发工具链规范——OpenSpec/Superpowers/gstack/GSD · P1

| 段 | 内容 |
|----|------|
| **标题** | 开发工具链规范 |
| **描述** | vcompany 引入四类外部开发工具规范，已有 AG 规范落地矩阵，但工具理念未显式进入 OR 包和系统设计文档。需在 OR 层明确：各工具在 VC 研发流程中的定位（需求/设计/开发/测试/QA）、与 IPD 阶段的映射、实际落地方式（命令/Skill/理念），以及工具整合的调度实现层设计。 |
| **价值** | AG 执行任务时有标准规范依据（不是口头约定），评审时有工具层面的可验证标准，新 AG 入职看 OR 就知道用什么工具怎么用。 |
| **客户与场景** | 系统工程师写需求分析时参考 OpenSpec propose 理念；开发工程师用 TDD（Superpowers）；架构师用 gstack /plan-eng-review；QA 用 GSD verify-work 理念验收。 |
| **验收用例** | ①规范落地矩阵覆盖全部 active AG；②工单模板含「适用规范」章节，注明工具来源；③工具整合调度实现层设计文档存在（说明哪些工具命令在哪个阶段由谁触发）；④GSD must-haves 格式：每条验收标准可机器验证或人工直接复现（不允许主观表述）。 |
| **规范约束** | 工具理念作为规范引入，不强制安装对应 CLI（除非明确测试通过）；工具整合的调度实现层在 TR2 SR 阶段设计；工具规范不得覆盖已有 IPD 流程，只能补充和增强。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-CONTEXT-001 · AG 上下文预算管理——调度层保证 AG 处理性能最高 · P1

| 段 | 内容 |
|----|------|
| **标题** | AG 上下文预算管理 |
| **描述** | AG 的 LLM session 随任务累积上下文，当 contextTokens 接近 context window 上限时推理质量显著下降。当前调度层不感知 session context 大小，无机制在上下文膨胀前主动介入。需在调度层实现：contextTokens 监控、阈值触发 session 轮换、任务级 session 隔离、记忆下卸与重注入。 |
| **价值** | AG 始终在 fresh 或低负载 context 下工作，推理质量最高；避免因上下文过大导致的幻觉、遗忘、性能下降；调度器对 session 健康状态可见，不再是黑盒。 |
| **客户与场景** | 场景1：陈小二 WebChat session contextTokens 超 800K，调度器检测到后在下次派任前注入摘要+开新 session。场景2：重要深审任务（陈方柱 deep_review）每次在独立 session 执行，完成后提取结论写近期记忆.md，关 session。场景3：VP 例行巡检发现某 AG session token 使用率>80%，触发 session 轮换告警。 |
| **验收用例** | ①pm-loop 每轮从 OpenClaw sessions_list 读取 contextTokens，写入 data/ops/ag-session-health.json；②contextTokens>阈值（如 800K）触发 session_refresh 事件，调度器派发 memory-consolidation 任务；③重要任务（deep_review/互搏）使用独立 session 执行，完成后关闭；④关 session 前自动提取摘要写 data/<ag>/近期记忆.md，新 session 启动时注入。 |
| **规范约束** | contextTokens 阈值可配置（默认 80% context window）；session_refresh 不打断正在执行的任务；记忆提取为 LLM 调用，须纳入成本预算；任务隔离 session 的创建/销毁由 ag_dispatch 层管理，上层业务无感。 |
| **设计决策** | **选定路线 C（混合）**：调度器监控「何时」（外部可见性）+ AG 负责「整理什么」（内容判断）。路线 A（AG 内部闭环）：LLM 无精确 context 自感知；路线 B（外部强制轮换）：调度器不知内容重要性。混合路线职责清晰，前期以 B 实现外部监控，M1 加入 AG 协议完善整理质量。 |
| **Owner / due** | ag-chenfangsi |

---

### OR-HMI-BOARD-001 · 全套管理看板——团队看板+项目看板+多视图（UI/CLI/SDK）· P1

> 集成评审总裁 2026-06-17 新增。

| 段 | 内容 |
|----|------|
| **标题** | 全套管理看板——总裁桌面/团队管理/项目看板/多界面 |
| **描述** | 当前HMI仅有基础看板，缺三类关键看板：①**总裁桌面**（控制台+待办清单+关键指标概览）；②**团队管理看板**（部门/AG/设备：ID/联系方式/能力/规范/绩效/成本/运维管理，含工单创建和与AG交流创建工单）；③**项目看板**（管理视图/业务视图/开发视图/测试视图/待办和会议视图，各类工单进度）。三类看板须通过UI（Web）、CLI、SDK均可访问，支持二次开发。 |
| **价值** | 总裁和VP通过统一看板5分钟掌握全局；AG/人类均可通过CLI/SDK接入；团队管理实现AG/设备/成本全生命周期可见；项目看板按角色提供不同视图。 |
| **客户与场景** | **总裁桌面**：打开控制台→看待办（需签批/决策）+关键指标+一键进子看板。**团队管理**：VP查看AG-X的能力/成本/工单，直接在看板内创建修复工单或与AG对话自动生成草稿。**项目看板**：总裁选管理视图看OR完成率；开发选开发视图看AR工单；测试选测试视图看验收状态。**CLI**：`vc-cli board team --filter ag=XX`查看AG状态。 |
| **验收用例** | ①总裁桌面含待办清单+关键指标卡；②团队看板每个AG展示ID/通道/能力/规范/绩效/成本/相关工单/运维状态；③团队看板可创建工单（模板选择或AI生成草稿+人工确认）；④项目看板管理/业务/开发/测试/待办+会议视图均可选择；⑤CLI `vc-cli`命令可查询看板数据和创建工单；⑥SDK提供Python接口；⑦所有界面数据来源一致（同一data/JSON真源）。 |
| **规范约束** | 数据真源唯一（data/*.json），UI/CLI/SDK均只读真源不另建数据层；工单创建须经dispatcher（INV-1）；与AG对话创建工单须有人工确认步骤（INV-4）；不同视图只是同一数据的不同呈现。 |
| **Owner / due** | ag-chenfangsi · M1 |

---

### OR-HMI-VP-WORKBENCH-001 · VP工作台——结构化任务规划接口（替代非正式聊天工单）· P1

> 集成评审总裁 2026-06-17 新增，回应"自动化流程还没理顺，工单很不规范，缺乏设计"问题。

| 段 | 内容 |
|----|------|
| **标题** | VP工作台——结构化任务规划接口 |
| **描述** | 当前VP通过IDE聊天窗口（非正式）进行任务规划，存在：工单格式随意不可审计、M0自动化缺失、聊天记录非结构化。需设计：VP工作台——VP可在结构化环境中：规划迭代（按IPD阶段选WO模板）、查看任务队列、创建/批准/取消工单、与调度器交互（deliver_scheduler_async正式接口）、查看异常升级队列。M0临时规范：聊天创建工单的最低格式四要素。 |
| **价值** | VP工作不再是"发消息+希望理解"，而是结构化操作；工单创建有模板约束可审计；M0即使通过聊天也有最低格式规范，为M1工作台奠基。 |
| **客户与场景** | **VP规划TR1→TR2**：选'IPD TR2启动'模板→系统生成WO依赖链草稿→VP确认→dispatcher接受。**VP快速创建工单**：`vc-cli wo create --template WO-ISSUE-FIX --target ag-chenfangsi`。**M0临时规范**：VP通过聊天创建工单必须含[WO类型][目标AG][任务描述][验收标准]，否则系统提示。 |
| **验收用例** | ①VP工作台含任务队列/异常升级队列/快速创建入口；②M0临时规范：聊天创建工单缺四要素时系统提示；③WO模板库可选；④deliver_scheduler_async正式接口可用。 |
| **规范约束** | VP工作台不绕过dispatcher（INV-1）；M0临时规范是格式提示不是硬阻断；工作台是OR-HMI-BOARD-001的VP视图子模块。 |
| **Owner / due** | ag-chenfangsi · M1（M0临时规范先落地）|

---

### OR-HMI-WO-UNIFIED-001 · 工单创建统一规范——跨通道一致接口和模板 · P1

> 总裁 2026-06-17 补充：聊天/看板/VP控制台创建工单的界面和模板应统一规范；现有原型作参考基线。

| 段 | 内容 |
|----|------|
| **标题** | 工单创建统一规范——跨通道一致接口和模板 |
| **描述** | 工单创建分散在多个通道（聊天/看板/VP控制台/CLI），格式不统一、体验不一致。需定义统一规范：①无论哪个通道，WO格式和校验规则完全一致；②所有通道共享同一WO模板库；③草稿-确认-提交流程统一；④跨通道可追溯。现有陈小五原型作参考基线，本OR定义规范化设计。 |
| **价值** | VP和总裁无论从哪个界面创建工单，体验一致、格式规范；不因通道不同而漏填字段；减少工单返工和沟通成本。 |
| **客户与场景** | 场景1：VP在聊天输入'给陈方思创建TR2需求分解工单'→系统弹出与看板完全相同的WO-REQ-TR2模板界面。场景2：VP在看板创建草稿→切换CLI查看同一草稿→确认提交。场景3：语音输入'创建P1问题单分配给陈方思'→系统填充WO-ISSUE-FIX模板→显示预览确认。 |
| **验收用例** | ①同一WO模板在所有通道字段定义完全一致；②任何通道创建的草稿在其他通道可见和编辑；③四要素校验在所有通道一致执行；④工单最终通过dispatcher接受（INV-1）通道无关；⑤模板变更只需改一处（模板库），所有通道自动生效。 |
| **规范约束** | WO模板库是唯一真源（data/wo-templates/），不允许通道有自己的宽松模式；草稿通过data/wo-drafts/跨通道共享；校验逻辑在dispatcher层统一执行。 |
| **Owner / due** | ag-chenfangsi · M1 |

---

### OR-HMI-IM-001 · IM 多媒体通道——文字/语音/图像/视频 · P1

> 总裁 2026-06-17 提出：和AG交流不一定文字效率最高，语音/图像/视频有时更高效。

| 段 | 内容 |
|----|------|
| **标题** | IM 多媒体通道——按场景选最高效的交互模态 |
| **描述** | 当前与AG的交互以文字为主（IDE聊天/CLI），但不同场景下其他模态可能更高效：①**语音**——快速口述查询/指令，适合移动场景或手头有其他工作时；②**图像**——截图给AG分析（错误界面/UI稿/架构图），比文字描述更精确；③**视频**——录制演示给AG看（如何复现问题/期望交互流程），比截图更完整。需要统一的IM通道框架，根据输入类型自动路由到合适的模型和处理流程，输出结果可以是文字/语音/图像的混合。 |
| **价值** | 总裁和VP可以选择最自然的方式与AG交流；语音输入让移动场景可用；图像/视频输入减少需求描述歧义；多媒体输出让AG回复更直观。 |
| **客户与场景** | **语音**：VP开车时语音问'今天成本超标吗？'→系统语音回复。**图像**：总裁截图UI设计稿→'按这个风格改看板'→AG分析给出修改建议。**视频**：VP录制'这是bug复现步骤'→AG分析给出问题单草稿。**混合输出**：总裁问项目进度→AG用文字概述+燃尽图截图回复。 |
| **验收用例** | ①文字输入统一到IM通道框架；②语音输入：录音→STT→AG处理→TTS输出，延迟<配置超时；③图像输入：截图→视觉模型分析→文字/操作回复；④视频输入：录制→视频理解→结构化分析；⑤混合输出：AG可返回文字+图表+语音；⑥所有输入最终转换为结构化指令（复杂操作须人工确认）。 |
| **规范约束** | 语音/视频处理依赖外部模型（STT/TTS/视觉），M1引入；高成本多媒体操作须纳入cost-ledger（INV-2）；涉及敏感内容须数据不留存机制；复杂操作须人工确认步骤（INV-4）。 |
| **分析** | 不同模态的适用场景：文字=精确命令/结构化数据；语音=快速查询/移动场景；图像=视觉需求/截图分析；视频=复杂流程演示/bug复现。系统应能根据输入类型自动选择合适的处理模型，不要求用户手动选模态。 |
| **Owner / due** | ag-chenfangsi · M1 |

---

## 6. 里程碑与 TR/DCP 映射

| 里程碑 | 内容 | 门禁 |
|--------|------|------|
| M0-建仓 | 文档/看板/脚本骨架 | 总裁授权 ORG-000 |
| M0-DCP1 | 概念 Go | 总裁 · PDCP1 纪要 |
| M0-TR1 | 需求评审 | VP 签字 + 本文档 + OR 列表 |
| M0-DCP2 | 方案锁资源 | **TR1 结论** + 成本表 |
| M0-TB-001 | 团建执行 | TR1 Go |
| M0-结案 | VP-TB-001 | 评分脚本输出 |

---

## 7. 依赖与假设

| 依赖 | 说明 |
|------|------|
| OpenClaw | spawn 引擎；与 vcompany 逻辑解耦 |
| 订阅 | DeepSeek/Cursor/Gemini/Anthropic；Gemini 市场步 Windows |
| 网络 | WSL 访问 Google 可能失败 — 已标 E4 |

---

## 7A. M0 自动化缺口说明（总裁 2026-06-17 指出）

> **问题**：M0 自动化流程还没理顺，方案都还缺失。当前通过 VP 聊天窗口进行任务规划，聊天过程采用的工单很不规范、很随意、缺乏设计。
>
> **根因**：自动化工作流（dispatcher/wo-dag/IPD工作流模板）在 M0 末期才逐步就绪；在 M0 未完成之前，VP 必须依赖非正式渠道（IDE聊天）完成日常工作。
>
> **M0 临时规范**（OR-HMI-VP-WORKBENCH-001 的 M0 子目标）：VP 通过聊天创建工单时必须包含四要素：`[WO类型] [目标AG] [任务描述] [验收标准]`；缺失时系统应提示（不硬阻断）。
>
> **M1 目标**：VP 工作台（OR-HMI-VP-WORKBENCH-001）提供结构化工单创建界面，聊天方式保留但格式规范化，逐步迁移到正式工作台。
>
> **影响**：当前 WO-MGMT-TR1-SUBMIT、WO-INFRA-BRIDGE-02 等工单进度均在 VP 聊天推进，本文档作为 WO-REQ-TR1-ANALYSIS 的正式交付件，填补了部分规范缺口；全面自动化需等 M1。

---

## 8. 开放问题

| # | 问题 | 状态 |
|---|------|------|
| Q1 | cap ¥50 + 预备池 ¥10 分项 vs 合计 ¥60 | **已定：分项**（总裁 CDCP Go） |
| Q2 | UsageEvent 自动采集是否 TR1 阻塞 | **不阻塞 TR1**；M1 实现 |
| Q3 | PDCP 会议时间 | TR1 通过后另排 |
| Q4 | TR1 阶段 Claude 支援 | **灵芽已充值 ¥50**；可单独 spawn，严控 TOKEN |
| Q5 | 陈小二 TR1 角色 | **参与方案设计**（非仅 spawn 执行） |
| Q6 | OR-CONTEXT-001 上下文管理路线 | **已定：路线 C 混合**（见 §5A OR-CONTEXT-001 设计决策） |

---

## 8A. AG 运行时选择与订阅 IDE-opus 桥（OR-RUNTIME-001）

> **架构详见** [VC-V1-架构设计-附录A-运行时与Adapter](VC-V1-架构设计-附录A-运行时与Adapter.md) §6。

| 项 | 说明 |
|----|------|
| **问题** | opus 级架构深审原走灵芽 metered（贵、受 cap）。spike 实证：opus 仅 Cursor IDE GUI 可用，headless cursor-agent/CLI/SDK-local 仅 grok/kimi/composer（--model opus 被拒）。 |
| **需求** | ①人格/运行时解耦，按成本-质量择优运行时；②用订阅版 IDE-opus 替代灵芽 metered 深审；③同一人格多运行时「分身」。 |
| **方案** | **D（v1·已验）**：OpenClaw→inbox→0-token 路由→routine=headless grok / deep=唤醒常驻 IDE-opus 会话→outbox。**C（终态）**：OpenAI 兼容桥端点让 OpenClaw 原生按 profileId 调订阅 opus。A/B 否决（A 非 opus；B 灵芽烧钱）。 |
| **成本** | opus 成本 = O(deep 任务数)，非 O(时间)；0-token 路由层空闲不唤醒 opus；闸门：每日 opus cap、deep 批处理、工作时段闸。 |
| **里程碑** | v1（D 文件桥）即用；C（桥端点/分身）排 M1。 |

---

## 9. 修订

### 9.1 版本历史

- `20260621` **V1.17**：§4.1B 再次修订（总裁两轮纠正）——确定性动态DAG是核心需求：LangGraph图拓扑在compile时固定，运行时插入新节点需退出重启；vcompany WO DAG支持运行时拓扑修改（插入/删除/重路由），每次变化=WO JSON写入，git版本化可审计（INV-3）；第二原因：taskType与调度引擎解耦（A4变化轴），LangGraph新增taskType需改代码，vcompany只改registry JSON
- `20260621` **V1.16**：§4.1B 补充"RUNTIME调度器为何自研不选LangGraph"——5个具体原因（0-token铁律/IDE会话模型/验真逻辑/文件系统存储/WO DAG数据化）；LangGraph适用场景（WO DAG条件路由/AG内部任务/human-in-the-loop）；M1 FlowRunner两种实现选项（纯自研vs LangGraph适配层，待CCB决策）
- `20260621` **V1.15**：§4.1A CrewAI / LangGraph 竞品深度对比——一句话定位/核心维度对比表/编排模式详细对比/3个关键差异分析/方案选择决策树/与vcompany互补关系
- `20260617` **V1.14**：补完整演进路线图（§4 OneTrack重写）——M0/M1/M2三阶段全系统演进计划；OpenClaw依赖分析（不是所有AG都需要，IDE桥/Shell探针/Gemini桥完全不依赖OpenClaw）；四个替代方案（Ollama本地/直接API/自建平台/保留OpenClaw）；迁移触发条件
- `20260617` **V1.13**：处置第三轮集成评审13条意见（4 BLOCK+9 WARN）——B2:AG档案完整schema（17列/节能/成本/绩效/记忆）；B3:WO模板schema设计（字段/校验/DAG/dispatcher）；B4:团队看板17列完整线框图（参考team.html原型）；B1:MFLOW模板已在V1.9；W2/W3:创建WO vs派发WO概念清晰+PO/VP作为ROUTER设计；W4:校验粒度+已执行步骤处理；W5:异常通道可配置（escalation_policy）；W6:会议Token节省5策略；W7:Issue来源扩展（人类/系统/评审转换）；W8:DAG分层展示+AG待办联动；W9:补业务视图线框图；W1:IPD全里程碑工作流表格
- `20260617` **V1.12**：总裁要求补具体UI设计——总裁桌面/团队管理看板/工单创建模板/项目看板（管理视图+开发视图+待办+会议视图）/IM多媒体通道界面/CLI界面示例 共7个ASCII线框图，元素和布局完整
- `20260617` **V1.11**：总裁2026-06-17补充——新增OR-HMI-WO-UNIFIED-001（工单创建统一规范，跨聊天/看板/CLI/IM一致模板和校验）+ OR-HMI-IM-001（IM多媒体通道：文字/语音/图像/视频）；新增FT-HMI-WO-UNIFIED-001 + FT-HMI-IM-001（含4个SR：文字/语音/图像/视频通道，M1引入后三类）；OR总数25条，FT总数27个
- `20260617` **V1.10**：总裁2026-06-17补充——新增OR-HMI-BOARD-001（全套管理看板）+OR-HMI-VP-WORKBENCH-001（VP工作台）；新增4个FT：FT-HMI-EXECUTIVE-001（总裁桌面）/FT-HMI-TEAM-BOARD-001（团队管理看板含设备）/FT-HMI-PROJECT-BOARD-001（项目多视图）/FT-HMI-CLI-SDK-001（CLI/SDK二次开发）；补§7A M0自动化缺口说明；OR总数21条，FT总数25个
- `20260616` **V1.9**：补内置IPD工作流SR（FT-DISPATCH-CATALOG-001新增SR-DISPATCH-IPD-WORKFLOW，来自ipd-tr-workflow-v1.json）；补AG能力评估具体方案（FT-AG-CATALOG-001新增SR-AG-CAPABILITY-ASSESS：口试题+评分写入矩阵+触发时机+入场检查）
- `20260616` **V1.8**：集成评审第二轮13条意见处置——AR定义重写为Assigned Requirement（含工作量估算）；BLOCK新增FT-AG-CATALOG-001（内置AG角色目录）+FT-DISPATCH-CATALOG-001（内置调度策略/WO模板/异常处理）；W1(FT-VC-BUILD拆分基础设施vs立项)；W2(HMI补项目管理内容)；W3(§1.5补全依赖清单)；W4(异常流程避免死锁，含SR-DISPATCH-ANOMALY-HANDLING)；W5(FT-GATE-ENGINE扩展流程门禁)；W6(演进补自动生效路径)；W7(MFLOW四类模板设计方案)；W8(§1.2补系统级性能规格表)；W9(接口表触发面注释)；W10(去除具体AG名字→角色标识符)；W11(AR ID说明)
- `20260616` **V1.7**：全部 43 SR 加 SR功能概述行；§8 全部 16 AR 补规格/输入/输出/验收格式（4个约定态AR新增详细节）
- `20260616` **V1.6**：集成评审23条意见（6 BLOCK+17 WARN）全部处置——FT改为用户/OR视角、§5 DFX扩展12属性、OR-MFLOW/BOOTSTRAP/EVOL/RUNTIME-002/SCHEDULER-001/VP-ROUTINE-001重构、新增§5B术语表（31条）、§3 NFR加SR/FT引用
- `20260616` **V1.5**：§3 NFR深化（补设计决策/降级/度量基准）+ §7接口补schema/错误码/超时 + §8 AR补状态机/失败处理；BoN评审问题（P10-P16）+ 总裁评审影响（P1-P9）已登记 §9.2
- `20260616` **V1.4**：§2 全量重写，从架构 V4.0（公司级5层×3面，28元素，8UC）重新推导19个FT；Best of N Compose——FT-DISPATCH-001/FT-VERIFY-DUAL-001 来自候选稿A，FT-MEETING-001/FT-CROSS-HOST-001 来自候选稿B，余15个FT直接从架构元素边界推导；总计43 SR/368场景，覆盖主流/错误/边界/降级/运维
- `20260615` **V1.3 全量恢复**：19 条 OR 七段式 + 第二篇 §1–§8 完整写出；原文 V1.3 2026-06-12 由陈方思完成但未 commit，今日重建并立即提交
- `20260612` **V1.3**：第一篇 §5A 18 条 OR 全量七段式；第二篇 §2 全量 FT/SR IPO；§8.1 追溯矩阵全量更新；总行数 774 行（outbox `doc-update-full-or-20260612` 记录）
- `20260612` **V1.2**：OR-EVOL-001 补充 Ollama 秘书实现方案（FT-EVOL-CEREBELLUM-001/SR-EVOL-001/AR-COMP-OLLAMA-001/SR-IF-15）
- `20260612` **V1.1-B**：§2 系统设计 §1-§8 首次写出；AR 列表 9 条；追溯矩阵
- `20260610` **V1.1**：OR 清单扩为 18 条；新增 §5A 四条治理 OR 七段式；§9.2 OR-FT 追溯矩阵
- `20260606` **V1.0-B**：增 §8A AG 运行时选择与订阅 IDE-opus 桥（OR-RUNTIME-001；C+D）
- `20260526` **V1.0**：TR1 准入需求分析首版；CDCP Go；总裁批 TR1 Claude ¥50

---

### 9.2 评审问题台账（总裁评审 + Best of N 评审）

> 来源：
> - **总裁评审 P1–P9**：2026-06-15~16 总裁多轮评审架构文档，对系统设计有连带影响
> - **BoN 内部评审 P10–P16**：陈方柱以 composer-2.5（异厂）+ claude-4.6-sonnet（异档）双模型 readonly 评审，发现架构设计问题，部分同样影响系统设计
> - **BoN §2 候选稿评审**：2026-06-16 Best of N Compose 过程，候选稿 A/B 各提出场景覆盖和设计建议

#### 总裁评审问题（P1–P9，架构已修正，系统设计连带影响）

| # | 发现 | 提出方 | 时间 | 对系统设计的影响 | 处置状态 |
|---|------|--------|------|----------------|---------|
| P1 | 分层像"业务流程贴层号"，不是架构 | 总裁 | 2026-06-15 | §2 FT原来按OR名称映射，已在V1.4全量重写为按架构层/面元素边界推导 | ✅ V1.4已修 |
| P2 | L4观测/L5演进是功能/横切，不该是"层" | 总裁 | 2026-06-15 | §3 NFR质量属性须按三面分布写设计，不能另立"面" | ✅ NFR已按三面注明落点 |
| P3 | 层级搞错级别（单AG内部栈，非VC公司级）| 总裁 | 2026-06-16 | §2 FT所有元素须用公司级5层名称（dispatcher/wo-dag/checker等），不用AG内部栈命名 | ✅ V1.4已修 |
| P4 | 架构出现原型实例硬数字（23AG、¥50等）| 总裁 | 2026-06-16 | §2场景表中引用阈值须指向配置真源，不内联原型数字 | 🟡 §2中部分场景已改为"配置"，但存量检查未全面 |
| P5 | 用例缺AG跨机协作场景 | 总裁 | 2026-06-16 | V1.4新增FT-CROSS-HOST-001（6 SR/60场景），覆盖UC-8全路径 | ✅ V1.4已修 |
| P6 | 词典与架构准绳倒置 | 总裁 | 2026-06-15/16 | §7接口表元素命名须与架构V4.0 §5.2一致（有意义名+稳定id） | 🟡 §7接口表元素命名待对齐 |
| P7 | 运行基座层内部复杂，技术选型影响AG内部架构 | 总裁 | 2026-06-16 | FT-RUNTIME-ROUTE-001须体现capabilities描述符模式（按能力编程非按实现编程），已在SR-ROUTE-CAPABILITY实现 | ✅ V1.4已修 |
| P8 | 逻辑/开发/构建三视图元素需一致 | 总裁 | 2026-06-16 | §8 AR命名须与架构§5.2/§6.1一致；元素名用"调度门面\|dispatcher"格式 | 🟡 §8 AR命名待全面对齐 |
| P9 | L5技术约束致无法自闭环，恐"长出大量内部接口" | 总裁 | 2026-06-16 | §7接口表须体现L5仅4个窄接口（invoke/capabilities/outbox/health），其余为L1-L4面间接口 | 🟡 §7待补窄接口注释 |

#### BoN 内部评审问题（P10–P16，系统设计须响应）

| # | 发现（由 composer-2.5 + claude-4.6-sonnet 双模型提出）| 对系统设计的影响 | 系统设计处置 |
|---|------|----------------|-------------|
| P10 | `route-selector(L5)→runtime-profile(L4)` 上向依赖（"依赖向下"叙事与真实调用图不一致）| FT-RUNTIME-ROUTE-001 须说明 route-selector 读 runtime-profile 是"配置查询"（管理面→控制面），非业务调用违反分层 | §2 SR-ROUTE-CAPABILITY 已注明"按能力描述符路由，非硬编码"；§7 capabilities接口须标注L5→L4配置查询语义 |
| P11 | 完成信任根（DEBT-02）V1已知可伪造，仅排TR2（风险错配）| SR-VERIFY-HEADLESS SC-VFH-08已标注DEBT-02残余风险；M0须给最小不可伪造锚（nonce/PID-MTIME），降低"零成本绕过" | 系统设计§3 NFR-VERIFIABILITY须补：M0最小信任锚设计原则；§8 AR-COMP-CHECKER-001须含M1演进路径 |
| P12 | 能力描述符字段无界=影子接口，护栏只防方法数不防字段膨胀（DEBT-05）| capabilities()接口字段须有schema治理；新约束加描述符字段须经CCB评审 | §7 capabilities接口补字段阈值告警规则；SR-ROUTE-CAPABILITY SC-RC-06已覆盖DEBT-12场景 |
| P13 | L5护栏/跨机网关/会议元素是"约定"非"机制"（多个gate/元素待实现）| §8 AR须明确哪些M0靠约定、哪些靠机制；l5-interface-guard/wake-replay-gate等脚本排TR2 | §8 AR-COMP-CHECKER-001等须标注"待实现"vs"已实现"状态 |
| P14 | 管理面过载（13元素混治理/成本/身份/HR），且无人观测管理面自身 | §8 AR须按子域分组（治理/成本/身份/HR），并补管理面自身健康观测AR | §8 AR清单须按管理面子域重组 |
| P15 | 架构守"流程正确"≠"内容正确"；语义质量校验未声明在不在架构边界内 | §3 NFR须补NFR-SEMANTIC-QUALITY：明确语义质量是否在系统设计边界内（在→给机判锚；不在→人类review兜底）| 新增NFR-SEMANTIC-QUALITY节 |
| P16 | L1治理靠L2落地，无独立紧急熔断臂 | §5共架构须补紧急熔断路径（L1→L5直达"全局暂停"，不经L2 dispatcher）| §5.5 共架构补紧急熔断设计 |

#### BoN 候选稿评审发现（§2 FT设计建议）

| 来源 | 发现 | 处置 |
|------|------|------|
| 候选稿A SR-VERIFY-HEADLESS SC-VFH-08 | DEBT-02残余风险：精心伪造可通过M0白名单，假绿率非零 | 已在场景中标注DEBT-02；§3 NFR-VERIFIABILITY补最小信任锚 |
| 候选稿A SR-DISPATCH-GOVAUTH SC-DIGA-08 | 连续越权触发CL-3回路升级P1 ISSUE | 已在场景覆盖；与§3 NFR-DISCIPLINE设计原则对齐 |
| 候选稿B SR-MEETING-BUDGET | 长会session-budget与OR-CONTEXT-001强耦合；并发会议budget池独立 | 已覆盖10个场景；§3 NFR-CONTEXT-BUDGET须补会议场景下的budget治理 |
| 候选稿B SR-CROSSHOST-LATERAL SC-LAT-09 | 横向调用异常超阈值主动隔离节点（速率限制+隔离升级）| 已覆盖；§3 NFR-DISCIPLINE补跨机横向调用检测度量 |
- `20260615` V1.3 全量恢复：19 条 OR 七段式 + 第二篇 §1–§8 完整写出；原文 V1.3 2026-06-12 由陈方思完成但未 commit，今日重建并立即提交
- `20260612` V1.3：第一篇 §5A 18 条 OR 全量七段式；第二篇 §2 全量 FT/SR IPO；§8.1 追溯矩阵全量更新；总行数 774 行（outbox `doc-update-full-or-20260612` 记录）
- `20260612` V1.2：OR-EVOL-001 补充 Ollama 秘书实现方案（FT-EVOL-CEREBELLUM-001/SR-EVOL-001/AR-COMP-OLLAMA-001/SR-IF-15）
- `20260612` V1.1-B：§2 系统设计 §1-§8 首次写出；AR 列表 9 条；追溯矩阵
- `20260610` V1.1：OR 清单扩为 18 条；新增 §5A 四条治理 OR 七段式；§9.2 OR-FT 追溯矩阵
- `20260606` V1.0-B：增 §8A AG 运行时选择与订阅 IDE-opus 桥（OR-RUNTIME-001；C+D）
- `20260526` V1.0：TR1 准入需求分析首版；CDCP Go；总裁批 TR1 Claude ¥50

---

# 第二篇 系统设计

> **纪律**：本篇是**系统方案**（SR 级场景·输入·处理·输出、AR 清单、接口一览），**禁止**写架构师专属的 4+1 逻辑/开发/部署/运行视图全文、L1–L5 词典正文、领域 AE 元素清单。

### 业界系统设计 CHECKLIST

> 真源：`data/role-standards/checklists/syseng-design-v1.json`

| 规范 ID | 处置 | 证据章节 | 理由 |
|---------|------|----------|------|
| SD-001 备选方案 A/B/C | follow | §1.1 | — |
| SD-002 OR→AR 追溯矩阵 | follow | §8.1 | — |
| SD-003 SR 场景 IPO | follow | §2 各 FT | — |
| SD-004 接口一览表 | follow | §7 | — |
| SD-005 NFR 设计 | follow | §3 | — |
| SD-006 无 4+1 视图 | follow | 全篇审查 | 4+1 在架构师文档 |
| SD-007 CHECKLIST §3.4 填写 | follow | 本表 | — |

---

## 1. 方案分析

### 1.1 备选方案

| 方案 | 概述 | 优点 | 缺点 | 结论 |
|------|------|------|------|------|
| **方案 A（ManualPO）** | VP/总裁手工推进，陈小二 PO 批 spawn，pm-loop 探测状态 | 架构最简；无自动化风险；与现有 OpenClaw 完全兼容 | 人力依赖大；总裁/VP 频繁介入；不可扩展 | **选定 M0** |
| **方案 B（FlowRunner）** | Temporal/Prefect 式 DAG 编排器，自动 step 推进 | WO 自动流转；VP 只看异常；可扩展 | 引入外部编排依赖；TR1 期风险大；偏离 Workflow 教训 | **M1 目标**；TR1 期否决 |
| **方案 C（全自治 AG）** | AG 间自主协商触发，无集中调度器 | 去中心化；自扩展 | 纪律无保证；章程 Out；无法审计 | 否决（章程禁止 AG 横向互聊） |

**选定总体方案**：M0 采用方案 A（ManualPO），由陈小二 PO 唯一 dispatch，VP 小脑监控异常；M1 迁方案 B（FlowRunner），保持接口不变。

### 1.2 外部可见的规格

> 集成评审 C-20260616165750778（W8）：总体只看到功能FT，没有系统级规格定义（性能规格/延迟规格等）。系统级性能规格在此处汇总，详细设计见 §3.5 NFR-PERFORMANCE。

| 规格项 | 可见性 | 真源 | 规格值（引配置） |
|--------|--------|------|----------------|
| 团建 meanScore≥N | 外部 | dashboard/tb-001-roster.json | N引`ag-cost-config.json` |
| 看板 HTTP 可访问 | 外部 | http://127.0.0.1:18766 | 响应<配置超时（预期<2s，本地IO）|
| VP 签字记录 | 外部 | data/reviews/ | — |
| AG 能力认证矩阵 | 外部 | data/ag-capability-matrix.json | — |
| 成本日报 | 内部 | data/ops/ag-cost-summary.json | — |
| spawn 路由规则 | 内部 | workflow/config/spawn-routing.json | — |
| **派发延迟** | 内部 | vp-cerebellum日报 | 工单提交到AG收到 <配置触发延迟（预期<30s）|
| **空转Token消耗** | 内部 | usage-events.jsonl | =0（INV-2铁律）|
| **新增AG改动量** | 内部 | contract-gate | ≤2文件（roster+WO DAG members）|
| **P0异常升级延迟** | 内部 | vp-cerebellum日报 | ≤1巡检周期（MQ-1 SLO）|
| **成本超cap响应** | 内部 | cost-ledger | ≤1巡检周期→停billable（MQ-6 SLO）|
| **内置taskType数** | 外部 | tasktype-registry.json | 开箱9类（见FT-DISPATCH-CATALOG-001）|
| **内置AG角色数** | 外部 | roster.json | 开箱9类角色（见FT-AG-CATALOG-001）|

### 1.3 约束和限制

| 类型 | 约束 | 对方案的影响 |
|------|------|--------------|
| 成本/TOKEN | TR1 灵芽 ¥50 cap | 系统设计须优先 0-token 路由；巡检脚本无 LLM |
| 技术栈 | opus 仅 Cursor IDE GUI；headless 仅 grok/composer | 深审架构须文件桥，M0 不可全自动 |
| 组织 | 禁止 AG 横向互聊；仅 PO spawn | 编排集中于陈小二，单点风险需 VP 监控 |
| 合规 | .env/PAT 不入库 | bootstrap 只提供示例 .env |

### 1.4 假设和依赖

| 假设/依赖 | 来源 | 不满足时影响 |
|-----------|------|--------------|
| OpenClaw spawn 可用 | 外部服务 | TB-001 无法 spawn，团建阻塞 |
| WSL 网络可达 api2.cursor.sh | 本地环境 | IDE 桥接中断，陈方思/陈方柱不可用 |
| vp-cerebellum.py 运行中 | 本地脚本 | VP 例行工作中断，异常不会被检测到 |
| Ollama 本地服务可用（M1） | 本地 LLM | 秘书层降级为脚本探针 |

### 1.5 开源机制和框架

> 集成评审 C-20260616164414984（WARN）：这少了。已补充全部外部依赖和框架。

| 组件/框架 | 许可证/类型 | 用途 | 约束与风险 |
|-----------|------------|------|------------|
| **OpenClaw** | 商业SaaS | AG spawn/invoke/session管理 | E3 超时→重试；无法自部署；依赖网关稳定 |
| **Cursor IDE** | 商业订阅 | IDE桥接AG（陈方思/陈方柱）运行环境 | opus 仅 Cursor IDE GUI 可用（spike实证）；受控泄漏L5-LEAK-1 |
| **Cursor IDE 插件/Agent** | 商业订阅 | headless cursor-agent CLI | 仅支持 grok/kimi/composer；opus 被拒 |
| **WSL2 + Ubuntu 22.04** | 开源（GPL） | Linux 运行环境（脚本/守护/文件桥）| WSL 访问 Google 可能失败（E4）；网络配置依赖代理 |
| **systemd** | LGPL | 守护进程管理（Restart=always，抗会话抖动）| 依赖 WSL 支持 systemd（--user）；Linger 配置 |
| **Python 3.x** | PSF | 所有脚本/检查工具/看板服务 | 版本锁定 3.10+；避免 walrus 兼容问题 |
| **Git** | GPL | 文档/数据版本化（INV-3真源）| 须禁止 main 直推；PR 门禁待总裁开启 |
| **pytest** | MIT | checker 单元测试 | 版本锁定；CI 中需独立可跑 |
| **Ollama（M1）** | MIT | 本地 LLM 秘书（qwen2.5:7b）| 本地部署需 GPU/CPU；M0 不依赖 |
| **OpenSpec（理念）** | 方法论 | 需求变更 propose/apply/archive | 理念引入，无强制 CLI 安装；实践靠纪律 |
| **Superpowers/GSD/gstack（理念）** | 方法论 | TDD/验收/评审工具理念 | 理念引入不强制安装；见 OR-TOOLCHAIN-001 |
| **inotify（Linux内核）** | GPL | 文件队列变化事件检测 | WSL2 内核版本需≥5.x；降级可用轮询 |
| **HTTP/HTTPS** | 协议 | 看板服务（18766）/ OpenClaw Gateway（18789）| 端口号引 config-manifest；不硬编码 |

---

## 2. 功能性需求的系统方案

> **FT 定义原则**（集成评审 C-20260616150549947 纠正）：FT 描述**系统对外提供的功能行为**，视角来自用户/OR——用户能否看到某一内部层取决于 OR 是否有要求；FT 的边界由 OR 和用户需求推导，而非由架构层划定。SR 描述系统需要如何运作才能实现 FT；AR 才分解到各层各面各架构元素。
>
> **Best of N Compose 来源**：FT-DISPATCH-001 / FT-VERIFY-DUAL-001 来自候选稿A；FT-MEETING-001 / FT-CROSS-HOST-001 来自候选稿B；其余直接从 OR+用户需求推导撰写。SR 内容大部分已复用，仅 FT 定性从架构层视角改为用户/OR 视角。

### FT 清单（19个，按功能域分组）

> FT 按功能域而非架构层分组。每个 FT 描述系统给哪类用户提供什么功能；涉及的架构元素仅供实现参考，不决定 FT 的边界。

| 功能域 | FT ID | 功能概述（给谁用，做什么）| 来源 OR/UC |
|--------|-------|--------------------------|-----------|
| 公司建立 | FT-VC-BUILD-001 | 从零建立 vcompany 仓、看板、门径——VP/总裁通过门径Go、看板可读 | OR-VC-001/BOOTSTRAP |
| 公司建立 | FT-HMI-CONSOLE-001 | 总裁5分钟读进展、VP控制台单一入口——指令可达、进展可读 | OR-HMI-001 |
| 工单与执行 | FT-DISPATCH-001 | PO 唯一提交工单、系统路由 AG 执行——编排有序可审计 | OR-GOV-001/SCHEDULER-001 |
| 工单与执行 | FT-VERIFY-DUAL-001 | 系统自动裁决 AG 是否真正完成——绿点即真实通道完成，防假绿 | OR-VERIFY-001 |
| 工单与执行 | FT-WO-DAG-ADVANCE-001 | WO节点完成后自动推进下一步——VP无需手动触发正常流程 | OR-SCHEDULER-001 |
| 会议与协作 | FT-MEETING-001 | 结构化多AG群聊会议——有主持、有纪要、有决议待签 | OR-MEETING-001 |
| 会议与协作 | FT-CROSS-HOST-001 | 跨机/外网AG接入协作——远程AG安全参与、outbox照样验真 | UC-8 |
| 成本与可靠性 | FT-COST-CONTROL-001 | 成本可见、超限自动停派发——贵资源按任务数计费 | OR-DFX-001 |
| 成本与可靠性 | FT-SESSION-BUDGET-001 | AG上下文预算自动管理——推理质量稳定、不因上下文膨胀退化 | OR-CONTEXT-001 |
| 治理与门禁 | FT-VP-ROUTINE-001 | VP例行工作自动化——只在真有异常时被唤醒，不做日常运维 | OR-VP-ROUTINE-001 |
| 治理与门禁 | FT-GATE-ENGINE-001 | 交付件门禁自动机判+人工签批——fail-closed，缺签批不放行 | OR-SPEC-001 |
| 治理与门禁 | FT-EVOL-HUMAN-001 | AG能力演进人控apply——AI提方案，人审批后才生效 | OR-EVOL-001/CAP-001 |
| 团建与业务 | FT-TASK-EXECUTE-001 | AG按工单执行任务并提交交付件——团建benchmark/市场洞察/日常打卡 | OR-TB-001/MKT-001 |
| 问题与评审 | FT-ISSUE-FSM-001 | 问题单分级闭环——P0即时唤醒VP，问题追踪直到QA验收关闭 | OR-ISSUE-001 |
| 问题与评审 | FT-REVIEW-ROUND-001 | 集成评审轮次——设计稿经SR/AR多轮会签，BLOCK必须修复 | UC-3 |
| 基础能力（OR要求可见）| FT-TRIGGER-WAKE-001 | AG按需唤醒、空闲零Token——事件门控，深度任务才激活会话 | OR-RUNTIME-002 |
| 基础能力（OR要求可见）| FT-RUNTIME-ROUTE-001 | AG运行时按能力路由——按能力描述符选通道，不硬编码实现 | OR-RUNTIME-001 |
| 微流程 | FT-MFLOW-001 | 标准微流程模版——团建/协作按C01/C05/C10/C20执行有章可循 | OR-MFLOW-001 |
| 工具链规范 | FT-TOOLCHAIN-001 | 开发工具链规范落地——OpenSpec/TDD/gstack/GSD有依据可验收 | OR-TOOLCHAIN-001 |
| **内置能力** | **FT-AG-CATALOG-001** | **VC内置AG角色能力目录——开箱即有哪些角色、会什么、如何扩展（新增，集成评审BLOCK）** | **OR-VC-001/CAP-001** |
| **内置能力** | **FT-DISPATCH-CATALOG-001** | **VC内置调度策略目录——开箱即有哪些taskType路由和WO模板（新增，集成评审BLOCK）** | **OR-GOV-001/SCHEDULER-001** |
| **人机接口** | **FT-HMI-EXECUTIVE-001** | **总裁桌面——控制台+待办事项+关键指标概览** | **OR-HMI-001/HMI-BOARD-001** |
| **人机接口** | **FT-HMI-TEAM-BOARD-001** | **团队管理看板——AG/部门/设备，含能力/绩效/成本/运维/工单创建** | **OR-HMI-BOARD-001** |
| **人机接口** | **FT-HMI-PROJECT-BOARD-001** | **项目看板——管理/业务/开发/测试/待办+会议 多视图** | **OR-HMI-BOARD-001** |
| **人机接口** | **FT-HMI-CLI-SDK-001** | **CLI/SDK 接口——命令行和编程接口，支持二次开发** | **OR-HMI-BOARD-001** |
| **人机接口** | **FT-HMI-WO-UNIFIED-001** | **工单创建统一规范——跨聊天/看板/CLI/IM 一致模板和校验** | **OR-HMI-WO-UNIFIED-001** |
| **人机接口** | **FT-HMI-IM-001** | **IM 多媒体通道——文字/语音/图像/视频，按场景选最高效模态** | **OR-HMI-IM-001** |

---

### FT-VC-BUILD-001 · VC 公司基础设施建立——团队/流程/工具链从零就绪（OR-VC-001/BOOTSTRAP-001）

> **功能概述**（集成评审 C-20260616163315987 纠正：CDCP/TR1/DCP2 是项目立项，不是建立VC）：**本 FT 描述"建立 vcompany 基础设施"**——团队编制配置就绪（roster.json）、流程文档体系建立（docs/）、工具链接入运行（IDE桥/OpenClaw/看板）、CI 可跑。  
> **区分**：FT-VC-BUILD-001 = 基础设施就绪；SR-VC-IPD-GATE（本FT下的SR）= 项目立项门径（CDCP→TR1→DCP2），是在基础设施就绪后**走的 IPD 项目管理流程**，不是"建立VC"本身。
>
> **核心元素**：gov-console、ipd-gate、ccb、roster、capability-matrix、dashboard、daemon-comms
> **接口**：gate `{gateId,deliverable,evidence}→PASS/FAIL`
> **不变量**：INV-4（门径须人控签批）、INV-5（缺签批fail-closed）
> **OR**：OR-VC-001、OR-VC-BOOTSTRAP-001

#### SR-VC-IPD-GATE · IPD 门径 Go/No-Go 签批

> **SR功能**：VP 提交交付件后系统运行机判并等待总裁/VP 人工签批，通过后才放行后续派发
>
> **元素**：ipd-gate → gov-console（人工签批）→ dispatcher（放行派发）
> **层次动线**：L1管理面 → 人工审批 → L2控制面放行

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| IPD-01 | TR1材料准备完毕，VP提交门径 | `{gateId:TR1, deliverable:VC-V1-需求分析和系统设计.md, evidence:role_gate=PASS}` | ipd-gate检查role_gate结果：PASS → 提交总裁/VP人工签批 | 无AG派发（门径未过） | gov-console显示待签批；dashboard显示gate=pending | 门径进入人工签批队列 | 缺role_gate=PASS → 不提交签批，返回PRE_GATE_FAIL |
| IPD-02 | 总裁签批TR1 Go | 总裁经gov-console签字 `{gate:TR1, verdict:GO, signer:CEO}` | ipd-gate记录verdict=GO + 签字+时间戳 → dispatcher解锁后续spawn | deliverable-store记录门径通过 | dashboard显示TR1=PASS；审计日志写 | 门径通过；PO可开始团建spawn | 无总裁签字不允许自动GO（INV-4） |
| IPD-03 | VP提交但资料不完整 | 交付件缺§3.4 CHECKLIST | gate-engine检查：CHECKLIST未填 → gate FAIL | 无 | dashboard显示CHECKLIST缺失；ISSUE自动创建 | 门径FAIL；退回补充资料 | INV-5 fail-closed；缺失项精确定位 |
| IPD-04 | 总裁No-Go（方案不通过） | 总裁签批 `{verdict:NO_GO, reason:方案需调整}` | ipd-gate记录verdict=NO_GO → dispatcher继续锁定spawn | 无spawn | gov-console记录No-Go及原因；dashboard显示NO_GO | 门径No-Go；等VP修改后重提交 | No-Go是合法决策；不bypass直接spawn（INV-4） |
| IPD-05 | 门径结果被绕过尝试（直接spawn） | 非PO在TR1 gate=pending时尝试spawn | dispatcher检查ipd-gate状态：TR1未过 → 拒绝spawn | 无invoke | ISSUE:GATE_BYPASS_ATTEMPT；审计写 | spawn被拒；ISSUE通知VP | INV-1+INV-4双重拦截 |
| IPD-06 | CDCP（概念决策）门径 | 总裁批CDCP `{gateId:CDCP, verdict:GO}` | ipd-gate记录CDCP=GO → DCP1纪要落盘；M0建仓正式启动 | 无 | dashboard显示CDCP=PASS；org建仓工单入队 | 项目正式开始 | 无CDCP GO不允许后续TR1提交 |
| IPD-07 | role_gate机判（系统工程师） | `python3 scripts/role_gate.py --gate syseng-delivery-gate-v1` | gate-engine运行role_gate；检查DELIV-*全部检查点 | 无 | gate-engine输出exit_code=0（PASS）或FAIL + ownerLayerOnFail | PASS进ipd-gate提交；FAIL返回具体缺项 | 机判FAIL不能手动覆盖为PASS（INV-4） |
| IPD-08 | 多版本并发门径请求 | TR1和TR2并发提交gate | ipd-gate串行处理：TR1先入队，TR2等待 | 无并发state混淆 | 审计两次独立门径；互不干扰 | 两个门径独立完成 | 并发不意味着可并行签批；保持人工单线签批 |

#### SR-VC-ROSTER-SETUP · 编制名册与能力资源建立

> **SR功能**：编制名册和能力矩阵的建立与变更——新增/停用 AG 改配置不改代码
>
> **元素**：roster（L4管理面）→ capability-matrix → evolution-ledger
> **层次动线**：L4管理面数据建立 → L2控制面（dispatcher引用roster）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| ROSTER-01 | 初始化ag编制名册 | `data/team-members.json`，N个AG，各含memberId/orgRole/channel | 无控制面处理（纯数据） | deliverable-store入编数据 | contract-gate校验roster schema合法 | roster.json版本化入git | schema不合法→gate FAIL；禁手改（INV-3） |
| ROSTER-02 | 新增AG入编 | 新增`{memberId:ag-new, orgRole:dev, channel:openclaw}` | dispatcher读取roster时自动包含ag-new | file-bridge自动为ag-new创建inbox/outbox目录 | capability-matrix初始L0；dashboard显示新成员 | 新AG可被派发；checklist 零脚本改动验证 | schema校验必须通过；新增≤2文件改动（架构目标） |
| ROSTER-03 | 非法修改roster（手改）| 直接编辑roster.json绕过contract-gate | contract-gate CI扫描检测到未经gate的直接修改 | 无 | CI FAIL；ISSUE:MANUAL_ROSTER_TAMPER | 修改被回滚；ISSUE通知VP | INV-3：真源禁手改 |
| ROSTER-04 | 能力矩阵初始化 | 团建前ag-capability-matrix.json全部L0 | 无（纯数据）| deliverable-store建档 | contract-gate校验matrix schema | matrix.json可被checker/evolution-ledger引用 | 无 |
| ROSTER-05 | 团建后能力认证更新 | 团建meanScore≥阈值，VP批L0→L1 | evolution-ledger提演进提案；CCB人工批 | capability-matrix.json版本升级 | 审计写evolution changelog；dashboard更新能力等级 | N个AG从L0→L1；matrix changelog可追溯 | 无VP批apply不生效（INV-4） |
| ROSTER-06 | AG离职/停用 | VP决定停用ag-x | evolution-ledger更新：ag-x.status=inactive | dispatcher收到inactive状态不派发ag-x | dashboard标ag-x=inactive | ag-x不再收到工单；roster保留历史记录 | 停用是人控决策（INV-4）；不自动删除历史 |
| ROSTER-07 | 编制角色汇报线定义 | 新增汇报线`{memberId:ag-y, reportsTo:vp}` | 无（纯数据）| 数据入roster | contract-gate校验汇报线合法 | 汇报线可审计 | 循环汇报线→gate FAIL |
| ROSTER-08 | bootstrap第二用户clone仓配置编制 | 第二用户按checklist配置团队编制 | 无（人工操作）| 按模板创建roster/matrix | checklist逐项可勾选；M0无一键SaaS | 仓可运营；OR-VC-BOOTSTRAP-001验收 | checklist项明确"验证方式"；无则标FAIL |

#### SR-VC-DASHBOARD-INIT · 看板与基础设施启动

> **SR功能**：看板 HTTP 服务和基础守护进程启动，总裁打开浏览器即可看到进展
>
> **元素**：daemon-comms（L5管理面）→ dashboard（L2管理面）→ vp-console
> **层次动线**：L5基座启动 → L2管理面观测就绪

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| DASH-01 | 启动dashboard-serve | `python3 scripts/vp-dashboard-serve.py` | daemon-comms管理进程；systemd守护 | 无AG执行 | 健康探针：HTTP GET /api/health返回200 | 看板HTTP可访问 | 进程崩溃→systemd重启；告警 |
| DASH-02 | 总裁打开进展入口 | HTTP GET http://127.0.0.1:<port>/ | dashboard-serve返回首页HTML | 无 | 所有链接非404；燃尽图/QA/TR1材料链接均可点开 | 总裁5分钟内读进展 | 任何404→MQ-5 SLO违反；ISSUE |
| DASH-03 | config-manifest.json可机读 | 总裁/工具读取配置清单 | 无控制面 | 无 | config-manifest.json schema合法；覆盖关键路径；看板可链 | 配置透明可读 | schema缺字段→contract-gate FAIL |
| DASH-04 | president-order写入 | 总裁经看板Web写`{president_order:"GO"}` | vp-console检测president_order字段 → 触发VP唤醒或调度动作 | 无 | vp-console记录收到president_order；trigger-plane发wake | VP被唤醒处理总裁指令 | president_order仅看板写入（最小权限）；AG不可伪造 |
| DASH-05 | OpenClaw网关启动 | 启动gateway进程（L5 runtime-providers） | daemon-comms管理；config-manifest注册端口 | 无 | 网关健康：`health()`返回available | AG spawn通道就绪 | 网关启动失败→spawn通道不可用；E3触发 |
| DASH-06 | 看板数据更新（AG完成任务） | checker.verify返回PASS | dashboard读取verify_result更新绿点 | 无 | dashboard无缓存脏数据；绿点立即可见 | 总裁看到最新进展 | dashboard读取失败→显示degraded；不假装OK |
| DASH-07 | bootstrap清单检查 | `VC-bootstrap-checklist_M0.md`逐项执行 | 无控制面 | 人工按步骤执行 | 每项有明确验证命令；执行后可勾选 | M0可运营 | 无验证方式的步骤标INCOMPLETE；不允许假设PASS |
| DASH-08 | 系统健康探针汇总 | vp-cerebellum 0-LLM巡检 | vp-console汇总：看板/网关/trigger-plane/dashboard状态 | 无LLM调用 | 健康文件写data/ops/；dashboard显示系统状态 | VP了解基础设施状态 | 任一基础设施异常→ISSUE；VP唤醒 |

---

### FT-HMI-CONSOLE-001 · 总裁控制台与人机接口（OR-HMI-001）

> **功能概述**（集成评审 C-20260616163712897 W2 补充：只看到了团队管理，没有项目管理内容）：总裁5分钟内可读**团队状态 + 项目进展**——看到燃尽图、团队能力矩阵、成本摘要、异常问题单、**当前项目门径状态（CDCP/TR1/DCP2 进展）**、**OR 完成情况**；可发 president_order 指令；VP 只在真有异常时被唤醒。
>
> **核心元素**：dashboard、gov-console、vp-console、cost-ledger
> **接口**：escalate、president-order
> **不变量**：INV-4（指令仅看板写入，AG不可冒充总裁）
> **OR**：OR-HMI-001

#### SR-HMI-PROGRESS · 总裁进展阅读（5分钟可读）

> **SR功能**：总裁5分钟内读懂当日进展、成本、异常，全部链接可点开无404
>
> **元素**：dashboard → deliverable-store → cost-ledger
> **层次动线**：L2管理面·观测

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| PROG-01 | 总裁打开进展入口 | HTTP GET /:port/ | dashboard-serve返回首页 | 无 | 所有链接200；燃尽图渲染 | 总裁看到项目全貌 | 任何链接404→ISSUE |
| PROG-02 | 查看燃尽图 | GET /dashboard/president-burndown.html | dashboard读roster.done_count/total | 无 | 数据实时（非手工）；diff清晰 | 总裁掌握完成率 | 数据文件读取失败→降级空图+告警 |
| PROG-03 | 查看AG团队状态 | GET /dashboard/team-admin.html | dashboard读team-channel-health.json | 无 | 每个AG显示在线/离线/degraded | 总裁知谁在工作 | 健康文件过期→显示stale警告 |
| PROG-04 | 查看成本摘要 | GET /dashboard/cost.html | dashboard读ag-cost-summary.json | 无 | 成本按AG/日/taskType分组 | 总裁掌握今日开销 | 成本文件缺失→显示N/A+告警 |
| PROG-05 | 查看问题单列表 | GET /dashboard/issues.html | dashboard读data/issues/*.json | 无 | P0/P1问题高亮；状态机状态显示 | 总裁了解质量状态 | issues目录空→显示空列表（非错误） |
| PROG-06 | 点击TR1材料链接 | 点击TR1材料docs链接 | dashboard md-viewer返回文档 | 无 | 文档可读；非404 | 总裁看到交付件全文 | 文件不存在→404捕获→ISSUE |
| PROG-07 | 看板响应时间SLO | 总裁操作频繁点击 | dashboard-serve本地IO读取 | 无LLM | 响应<2s（本地文件）；MQ-5 | 不卡顿 | >2s→性能ISSUE |
| PROG-08 | 看板显示门径状态 | 看板首页显示CDCP/TR1/DCP2状态 | dashboard读ipd-gate记录 | 无 | 门径状态可见且准确 | 总裁知道当前在哪个门径 | 状态不可手改（INV-3）；只读显示 |
| PROG-09 | 总裁查看项目OR完成情况 | GET /dashboard/or-progress | dashboard读tr1-or-list.json + deliverables状态 | 无 | 每条OR状态（in_review/done）可见 | 总裁知道OR完成率和剩余工作 | OR状态来自机读，非手工填写 |
| PROG-10 | 总裁查看当前迭代计划 | GET /dashboard/iterations | dashboard读work-orders/*.json（当前版本active WO）| 无 | 迭代进度、负责人、预计完成可见 | 总裁知道当前在做什么 | WO状态不可手改（INV-3）|

#### SR-HMI-TEAM-MANAGE · 团队成员管理

> **SR功能**：通过 Web 界面管理团队成员、查看能力矩阵、验证通道健康
>
> **元素**：dashboard（team-admin）→ roster（L4管理面）→ evolution-ledger
> **层次动线**：L2管理面 → L4管理面数据变更（须gate）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| TEAM-01 | 通过Web界面新增成员 | Web提交 `{memberId:ag-new, orgRole:syseng}` | gate-engine校验格式 → roster走变更流程（须VP确认）| roster.json更新 | contract-gate验证；dashboard立即显示新成员 | 新成员可见；可被派发 | 无VP确认→不立即生效（INV-4） |
| TEAM-02 | 查看成员能力矩阵 | GET /dashboard/capability | dashboard读ag-capability-matrix.json | 无 | L0/L1能力等级显示 | 总裁看到团队能力全景 | 矩阵文件缺失→显示未初始化 |
| TEAM-03 | spawn自检报告 | GET /dashboard/spawn-check | spawn-access-check.py输出 | 无LLM | 四类通道（IDE/OpenClaw/Shell/Gemini）全通过 | 通道健康可见 | 任一通道失败→标RED+ISSUE |
| TEAM-04 | 编制汇报线可视化 | GET /dashboard/org-chart | dashboard读roster.reportsTo字段 | 无 | 层级关系正确渲染 | 总裁看到组织架构 | 循环汇报→显示错误提示 |
| TEAM-05 | 停用成员 | Web操作停用ag-x | evolution-ledger记录→VP确认→roster.status=inactive | dispatcher停止派发ag-x | dashboard标inactive | ag-x不再收工单 | 无VP确认不自动停用（INV-4） |
| TEAM-06 | 团建评分查看 | GET /dashboard/tb-001-roster.json | dashboard读roster评分字段 | 无 | meanScore/通过率可见；与OR-TB-001验收对齐 | 总裁看团建结果 | 评分未写入→显示未结案 |
| TEAM-07 | 成员通道登录验证 | spawn-access-check.py无需总裁登录运行 | 无控制面 | 脚本检查四类通道访问 | 输出通道状态报告 | 四类通道全通过 | 失败通道标注具体错误 |
| TEAM-08 | 历史成员记录查看 | 查看离职/inactive成员历史 | dashboard读roster（含inactive） | 无 | 历史记录保留；不可删除 | 审计可追溯 | 禁止删除历史记录（INV-3） |

---

### FT-DISPATCH-001 · 工单统一派发路由（OR-GOV-001/SCHEDULER-001）

> **功能概述**（集成评审 C-20260617090032238 W2 纠正："PO提交工单"描述有歧义）：
>
> **概念澄清（重要）**：  
> - **创建工单**（谁都可以）：总裁/VP/AG/自动生成/CLI/IM通道 均可**创建**工单草稿  
> - **派发工单**（唯一入口）：所有工单最终必须经过 **dispatcher（PO角色持有）** 才能正式派发给AG执行——这是 INV-1 的含义，不是说只有PO能创建工单  
>
> **PO/VP 作为 ROUTER**（集成评审 C-20260617090155531 W3）：  
> - PO 是**调度角色**（dispatcher），不是人名——陈小二当前担任PO角色，但PO可以是任何人或配置的路由规则  
> - VP 通过 `deliver_scheduler_async` 委托调度器（经 dispatcher 单一入口），而不是绕过它  
> - 若 VP 或总裁想直接路由，他们可以**同时担任 PO 角色**（在 roster 中配置），此时仍经过 dispatcher 这个控制点  
> - 自动触发（cron/stall/事件门控）也必须经 dispatcher，触发面只负责唤醒 L2，不绕过派发节点
>
> **核心元素**：dispatcher、wo-dag、trigger-plane、route-selector、runtime-adapter、file-bridge
> **接口**：dispatch `{woId,taskType,personaRef,deps[],costHint}`、invoke、capabilities
> **不变量**：INV-1（唯一派发）、INV-2（事件门控）、INV-5（fail-closed）
> **UC**：UC-2、UC-3 | **OR**：OR-GOV-001、OR-SCHEDULER-001

#### SR-DISPATCH-NORMAL · 正常任务派发（routine/deep 分流，按 capabilities 路由）

> **SR功能**：正常任务派发：PO提交工单→系统按能力路由→AG收到并开始执行
>
> **层次动线**：L2控制面 → L5控制面（route）→ L5数据面（invoke）→ L3数据面（ag-worker）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-DISN-01 | PO发起routine任务 | `{woId,taskType=daily_checkin,personaRef=ag-x,deps=[],costHint=low}` | dispatcher鉴权PO → wo-dag推进 → route-selector读capabilities() | runtime-adapter.invoke入队headless通道；file-bridge写inbox | cost-ledger记录costHint；dashboard显示in_progress | AG headless收到工单开始执行 | 非PO→dispatcher拒（INV-1）；未知taskType→fail-closed |
| SC-DISN-02 | PO发起deep_review任务 | `{woId,taskType=deep_review,personaRef=ag-chenfangzhu,deps=[WO-PREV-001.done]}` | dispatcher鉴权 → route-selector查capabilities()：`deep.onlyVia=ide-gui`（按能力非硬编码）→ 匹配cursor-ide profile | runtime-adapter.invoke异步入队；file-bridge写inbox；trigger-plane检测新条目发wake哨兵（INV-2） | 唤醒事件写日志；cost-ledger预记deep-start | ag-chenfangzhu IDE会话被唤醒执行深审 | deps未全done→wo-dag hold，不invoke |
| SC-DISN-03 | route-selector查能力 | route-selector调`capabilities()` | dispatcher请求capabilities descriptor | runtime-adapter返回`{profiles:[cursor-ide,headless-grok],constraints:[opus-only-ide-gui],leaks:[L5-LEAK-1]}` | — | descriptor写入route-selector缓存；路由决策基于descriptor字段 | 缺必要字段→上层保守降级，不内联约束 |
| SC-DISN-04 | wo-dag节点完成自动推进 | WO DAG中前置节点outbox.done=true | wo-dag读deliverable-store；检测deps全done→自动dispatch下一节点 | dispatcher接收dispatch调用；走正常路径 | dashboard节点状态更新；VP不介入（INV-1不破）| 下一节点自动开始；触发路径写审计 | deps中任一FAIL→wo-dag不推进；hold写ISSUE |
| SC-DISN-05 | costHint预估超近似告警阈值 | `costHint=high`，日累计接近cap | dispatcher调cost-ledger.check()：未超hard cap→带告警继续 | invoke正常入队 | cost-ledger标warning；dashboard显示成本提醒 | 任务正常派发；VP看板出现成本警告 | 超hard cap→停spawn，唤醒VP（CL-1） |
| SC-DISN-06 | deps有节点未完成（blocked） | `deps=[WO-X-001.done]`，WO-X-001仍in_progress | wo-dag检测deps：WO-X-001.status≠done→hold | 不调用invoke；file-bridge不写inbox | dashboard显示blocked；cost-ledger无计费 | 当前节点状态=blocked | deps长期stall→超配置超时写ISSUE，VP告警 |
| SC-DISN-07 | 同woId重复dispatch（幂等） | 同一`{woId=WO-001}`二次dispatch | dispatcher检查wo-dag状态：WO-001已in_progress→幂等拦截 | file-bridge不写重复inbox；trigger-plane不重复发wake | cost-ledger不重复记账 | 返回已存在outboxRef；无副作用 | 若woId=done重dispatch→拒绝并记告警 |
| SC-DISN-08 | capabilities()返回缺关键字段 | runtime-adapter返回不完整descriptor | route-selector检测profiles为空→降级保守策略 | 选最安全已知可用的最低能力路由 | 管理面记录降级告警；dashboard显示degraded route | 任务以降级通道执行；标route_degraded=true | 若所有profile均不可用→fail-closed |

> **W4 校验粒度说明**（C-20260617090311452）：校验发生在**工单级**（dispatch时）和**子步骤级**（每个sub-WO invoke前）。已执行的sub-WO **不回滚**——WO DAG的设计原则是"已完成步骤保留，停止后续步骤"；异常时ISSUE记录已完成步骤，VP决策是重跑失败步骤还是全部重来。

#### SR-DISPATCH-PREFLIGHT · 预检门控（通道不健康 / 未知 taskType）

> **SR功能**：派发前预检：通道不健康/未知taskType/角色不存在时立即拒绝，不让错误任务进队列
>
> **层次动线**：L2控制面 → L5管理面（health）→ L5控制面（route）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-DISP-01 | 通道health=degraded时派发 | `{taskType=deep_review}`，trigger-plane health返回degraded | dispatcher预检：health()非available→阻止invoke | file-bridge不写入；trigger-plane不发wake | dashboard显示通道degraded；cost-ledger无计费 | dispatch返回PRE_CHECK_FAIL；任务queued等恢复 | health长期degraded→ISSUE告警VP；不fail-silent |
| SC-DISP-02 | dispatch包含未知taskType | `{taskType=unregistered_custom_type}` | dispatcher查tasktype-registry：不在注册表→fail-closed | 不调用route-selector；不写inbox | 写ISSUE：UNKNOWN_TASK_TYPE；cost-ledger无计费 | dispatch返回UNKNOWN_TASK_TYPE_FAIL | 未知taskType一律拒（INV-5） |
| SC-DISP-03 | personaRef不在roster | `{personaRef=ag-nonexistent}` | dispatcher查roster：ag-nonexistent不存在→预检失败 | 不入队；不唤醒 | dashboard无变化；写ISSUE PRE_CHECK_FAIL | dispatch拒绝；返回PERSONA_NOT_FOUND | roster为权威；不允许幽灵AG任务 |
| SC-DISP-04 | trigger-plane启动中不可达 | dispatch请求到达，trigger-plane进程未响应 | dispatcher预检health()→超时→退避等待→重试N次后fail-closed | invoke暂不入队 | 重试日志写运维日志；超限后dashboard显示E1 | 超maxAttempts→fail-closed；任务标E1_blocked | 不伪造唤醒（INV-5） |
| SC-DISP-05 | health()返回status=unavailable | daemon-comms报告基座不可用 | dispatcher读health：unavailable→停止整批dispatch | 已在队列中的任务暂停消费 | cost-ledger记录halted；vp-console收到告警 | 派发暂停；VP收到escalate | fail-closed非fail-silent；恢复后从队列头重消费 |
| SC-DISP-06 | capabilities()调用超时 | route-selector调runtime-adapter.capabilities()超时 | route-selector降级：使用最近缓存descriptor或最保守profile | 以降级profile invoke；file-bridge写inbox标degraded_route | 管理面记CAPABILITIES_TIMEOUT告警 | 任务以降级通道执行 | 无缓存且超时→fail-closed |
| SC-DISP-07 | 目标路由通道被管理面封禁 | gate-engine封禁cursor-ide通道（维护窗口）| dispatcher查gate-engine：cursor-ide=blocked→deep_review无可用路由 | 不入队 | 写ISSUE：ROUTE_BLOCKED | dispatch返回ROUTE_UNAVAILABLE_FAIL | 封禁是人控动作；不绕过；INV-5 |
| SC-DISP-08 | 预检全通过但invoke首次失败 | 预检OK，runtime-adapter.invoke()返回E1_TIMEOUT | dispatcher收到E1→进入SR-DISPATCH-RETRY流程 | file-bridge清理未完成inbox条目 | cost-ledger标本次billable=false | 任务进入重试序列 | 超maxAttempts→fail-closed |

#### SR-DISPATCH-GOVAUTH · 非 PO 尝试被 INV-1 拒截

> **SR功能**：权限门控：非PO不能派发，AG横向调用被拦截，VP委托路径合法
>
> **不变量**：INV-1（Hub-Spoke，唯一派发）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-DIGA-01 | 非PO AG横向dispatch | ag-chenfangsi直接调dispatch(`{personaRef=ag-chenfangzhu}`) | dispatcher鉴权：caller≠PO→NO_CROSS_AG_DISPATCH拦截（INV-1）| 不入队；不写inbox | ISSUE自动登记：UNAUTHORIZED_DISPATCH；dashboard记录拦截 | dispatch返回FORBIDDEN_INV1 | 每次越权尝试写审计日志 |
| SC-DIGA-02 | PO（陈小二）合法dispatch | `{caller=po-chenxiaoer, woId=WO-001, taskType=daily_checkin}` | dispatcher鉴权：caller=PO→通过；wo-dag推进 | invoke正常入队 | cost-ledger记录；dashboard更新 | 任务正常派发 | — |
| SC-DIGA-03 | AG伪造PO身份 | `{caller=ag-x, identity_claim=po-chenxiaoer}` | dispatcher验证identity：ag-x实际标识≠PO→拒绝 | 不入队 | ISSUE：IDENTITY_CLAIM_MISMATCH；审计写 | dispatch返回FORBIDDEN_INV1 | 身份绑定是控制面职责；不依赖AG自报 |
| SC-DIGA-04 | VP委托PO派发（合法路径） | VP写president_order→vp-console→deliver→dispatcher（PO作Hub）| dispatcher收到VP委托：确认通过dispatcher单一入口 | invoke正常派发 | 审计写VP委托路径；不算越权 | 任务正常派发；Hub-Spoke拓扑保持 | VP不得绕过dispatcher直接invoke AG（INV-1）|
| SC-DIGA-05 | 跨机远程AG横向dispatch | cross-host-gateway收到远程AG发来dispatch请求 | dispatcher检查：remote AG≠PO→NO_CROSS_AG_DISPATCH拦截（INV-1，跨机不破单一派发）| identity-trust记录越权 | ISSUE：CROSS_HOST_UNAUTHORIZED_DISPATCH | 拒绝；写跨机安全告警 | 认证通过≠有dispatch权 |
| SC-DIGA-06 | 非PO尝试直接写wo-dag | ag-x直接写data/work-orders/WO-001.json status=done | wo-dag监测：状态变更非经dispatcher→INV-3+INV-1双违反；rollback告警 | deliverable-store不接受手改来源 | ISSUE：MANUAL_STATE_TAMPER | wo-dag状态回滚；绿点不亮 | INV-3禁手改；INV-1禁非PO推进 |
| SC-DIGA-07 | PO dispatch未注册taskType | `{caller=po, taskType=invented_type}` | dispatcher鉴权通过（PO）→tasktype-registry查：invented_type不存在→fail-closed | 不入队 | ISSUE：UNKNOWN_TASK_TYPE | dispatch返回UNKNOWN_TASK_TYPE_FAIL | INV-5：未知类型默认拒 |
| SC-DIGA-08 | 连续越权触发升级 | 同一AG在1小时内连续3次横向dispatch尝试 | dispatcher计数器检测连续越权→写高优先级ISSUE | issue-fsm：severity=P1→vp-console唤醒VP | VP收到escalate | ISSUE标severity=P1；VP告警触发 | CL-3异常升级回路 |

#### SR-DISPATCH-BATCH · 批量并发派发（团建场景）

> **SR功能**：批量并发派发（团建场景）：N个AG同时收到工单，单个失败不影响其他

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-DIBT-01 | PO批量spawn团建第一波 | TB-001 charter，分批名单N个AG，maxAttempts=3(配置) | dispatcher逐条dispatch→wo-dag并行推进；route-selector缓存capabilities（批内复用）| runtime-adapter.invoke×N异步入队；trigger-plane每AG独立wake哨兵（INV-2）| cost-ledger累计；dashboard批量燃尽 | N个AG收到工单执行；roster逐条更新 | 单个AG失败不影响其他；超cap中止 |
| SC-DIBT-02 | 批量中单个AG spawn失败 | AG-X第2波spawn时E1超时 | dispatcher对AG-X进入重试序列；其他AG继续并行执行 | AG-X inbox清空标retry；其他正常 | AG-X roster.reliability.status=E1_retrying；billable=false | AG-X重试；其余不受影响 | 超maxAttempts→AG-X fail-closed，billable=false |
| SC-DIBT-03 | 批量派发中累计成本超cap | 第15个AG spawn后日累计超cap(配置) | dispatcher调cost-ledger.check()：超hard cap→停止后续spawn | 未invoke的AG不入队 | cost-ledger写CAP_EXCEEDED；vp-console escalate唤醒VP | 后续AG暂停；VP收到告警 | CAP_EXCEEDED后0笔新billable（MQ-6 SLO）|
| SC-DIBT-04 | 已完成AG不重复spawn（幂等）| AG-Y roster.status=green再次出现在批次 | dispatcher检查wo-dag：AG-Y节点status=done→跳过 | file-bridge不写AG-Y inbox | cost-ledger无新计费 | AG-Y跳过；批次其他AG继续 | green不再spawn（R-06需求）|
| SC-DIBT-05 | 批量route-selector capabilities缓存复用 | N个AG同taskType=daily_checkin | route-selector首次查capabilities()，后N-1次走缓存（TTL=配置）| N次invoke走同一profile | 1次capabilities() I/O；降低L5查询压力 | N个任务均路由到headless-grok | 缓存过期或profile变化→重查；不静默使用过期路由 |
| SC-DIBT-06 | 批量超配置并发上限 | dispatcher同时dispatch超max_concurrent(配置) | dispatcher限流：超出部分进入等待队列；优先级排序 | invoke分批入队 | cost-ledger记录排队事件 | 批次有序执行；不丢失任何任务 | 无限并发会导致O(时间)成本退化（违INV-2精神）|
| SC-DIBT-07 | 批量中部分AG对应未知taskType | 名单中3个AG分配了unregistered_type | dispatcher对这3个AG fail-closed；其余N-3个AG正常派发 | 其余正常写入 | 3个ISSUE:UNKNOWN_TASK_TYPE | 3个AG跳过；其他完成 | fail-closed非静默；不推测未知taskType路由 |
| SC-DIBT-08 | 批次全部完成cost-ledger汇总 | N个AG全部outbox.done=true且checker PASS | wo-dag检测全节点done→batch状态=completed | deliverable-store汇总 | cost-ledger出批次汇总报告；meanScore可计算 | roster终态；VP-TB-001签字准备就绪 | 部分FAIL的AG不计入PASS汇总 |

#### SR-DISPATCH-RETRY · E1–E3 失败重试与 fail-closed

> **SR功能**：失败重试：E1-E3按类型指数退避，超限fail-closed，失败不计费

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-DIRE-01 | E1网络超时，重试1次成功 | invoke()返回E1_TIMEOUT，attempt=1 | dispatcher捕获E1→计入attempt→指数退避wait→重试invoke | file-bridge清除stale条目；重新写入 | cost-ledger标attempt1.billable=false；attempt2成功=billable | 第2次invoke成功；任务继续 | 退避时间见配置 |
| SC-DIRE-02 | E1连续失败maxAttempts耗尽 | invoke连续E1，attempt=3（配置上限）| dispatcher检测attempt≥maxAttempts→fail-closed；wo-dag节点标E1_failed | file-bridge不再写inbox | cost-ledger全部attempt billable=false；写ISSUE E1_MAX_ATTEMPTS | 任务状态=fail；不亮绿点 | 不伪造完成（INV-5） |
| SC-DIRE-03 | E2 AG执行中抛异常 | AG执行逻辑报错，outbox.error写入 | wo-dag读outbox.error→节点标E2_error | file-bridge outbox含error字段 | cost-ledger标billable=false；写ISSUE E2_EXECUTION_ERROR | 任务fail；roster更新reliability.status=E2 | E2重试前需确认是否幂等（配置retry_on_e2）|
| SC-DIRE-04 | E3 IDE会话不可达（deep_review）| trigger-plane发wake，AG IDE无响应；超maxWakeAttempts | dispatcher检测E3_SESSION_UNAVAILABLE→fail-closed | file-bridge inbox保留（未消费）；不写outbox | cost-ledger标billable=false；ISSUE:E3_IDE_UNREACHABLE | 任务状态=E3_blocked | 不伪造IDE完成（DEBT-01重放活测关注此路径）|
| SC-DIRE-05 | 重试期间WO状态保持retrying | invoke重试进行中，attempt=2 | wo-dag节点状态=retrying；阻止新重复dispatch到同一节点 | file-bridge inbox只有当前attempt条目 | dashboard显示retrying；cost-ledger无新计费 | WO节点status=retrying；透明可观测 | INV-3：状态不可手改 |
| SC-DIRE-06 | 重试幂等（同taskId多invoke）| dispatcher对同taskId连发2次invoke（网络重传）| runtime-adapter以taskId做幂等key：第2次检测已in-flight→返回已有outboxRef | file-bridge不写重复inbox | cost-ledger不重复计费 | 只有1份任务在执行 | 无幂等设计会导致双计费+双wake（DEBT-01串扰）|
| SC-DIRE-07 | 退避时间指数增长 | attempt=1 wait 2s, attempt=2 wait 4s, attempt=3 wait 8s | dispatcher读退避配置：base_wait×2^attempt；不硬编码 | 每次退避后重新检查health()；若恢复提前重试 | 退避日志写运维日志 | 退避时序可观测 | 配置max_backoff防止无限等待 |
| SC-DIRE-08 | fail-closed后自动写ISSUE通知VP | 任意E1/E2/E3 fail-closed | wo-dag节点fail-closed→issue-fsm写ISSUE（severity按taskType配置，P0任务=P0 ISSUE）| — | vp-console检测P0 ISSUE→CL-3升级回路唤醒VP | VP收到escalate | fail-closed不是静默失败（INV-5）|

#### SR-DISPATCH-CANCEL · 取消 / 超时 / WO blocked

> **SR功能**：取消与超时：VP可显式取消WO，超时自动cancel，blocked节点等deps完成自动恢复

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-DICN-01 | WO超时cancel | 任务执行时间超过task_timeout(配置) | dispatcher收到超时信号→节点状态=timeout→停止invoke派发 | file-bridge写inbox cancellation marker | cost-ledger标billable=false；ISSUE TASK_TIMEOUT | 任务状态=timeout；不伪造完成 | 超时是预期失败；INV-5不伪造 |
| SC-DICN-02 | VP显式取消WO | VP经vp-console发出cancel_wo(woId) | dispatcher接收VP cancel命令→wo-dag标status=cancelled | file-bridge写cancellation；runtime-adapter发interrupt信号 | cost-ledger已执行部分billable=true；审计写VP cancel | WO状态=cancelled；dashboard更新 | 人控取消是合法动作；已执行不退费 |
| SC-DICN-03 | deps blocked导致WO hold | deps=[WO-X.done]，WO-X长期in_progress | wo-dag周期检查deps：超配置hold_timeout→触发超时告警 | 不调用invoke | dashboard显示blocked+elapsed_time | 节点status=blocked | 超hold_timeout写ISSUE；VP决策继续等/cancel |
| SC-DICN-04 | 取消已在执行中的任务 | AG正在执行，cancel信号到达 | dispatcher发interrupt_invoke→runtime-adapter发中断信号 | file-bridge标taskId为interrupted；outbox不写done | cost-ledger部分执行billable按已消耗计 | 任务状态=interrupted；无PASS，无绿点 | 不强制伪造完成（INV-5）|
| SC-DICN-05 | 已cancelled WO再次dispatch | `{woId=WO-001}`再次dispatch，status=cancelled | dispatcher查wo-dag：status=cancelled→拒绝重新激活 | 不入队 | ISSUE建议re-open流程 | dispatch返回WO_CANCELLED_REJECT | 防止意外重启已取消工作流（INV-4精神）|
| SC-DICN-06 | 超时cancel billable核算 | task_timeout触发cancel，AG未写任何outbox | cost-ledger接收timeout cancel事件：无outbox，billable=false | deliverable-store无新条目 | 审计日志：timeout_at, billable=false | 无成本消耗 | 与E1 fail成本处理一致 |
| SC-DICN-07 | blocked WO deps解除自动恢复 | WO-X（deps）完成，发出done信号 | wo-dag监测到deps解除→blocked节点自动进入dispatch序列 | dispatcher自动派发；走SR-DISPATCH-NORMAL | dashboard状态从blocked→in_progress | 节点自动恢复执行；无需VP手工干预 | 自动恢复不跳过预检 |
| SC-DICN-08 | cancel/timeout事件写审计日志 | 任意cancel/timeout事件 | wo-dag状态机每次转换写审计append-only日志（INV-3可追溯）| — | dashboard历史状态可查 | 审计条目含event_type/woId/taskId/actor/timestamp | 手改wo状态不产生审计条目→可检测（INV-3）|

---

### FT-VERIFY-DUAL-001 · 可信完成裁决——绿点即真实完成（OR-VERIFY-001）

> **功能概述**：总裁/VP 看到的绿点真实可信——系统通过双信号（ping+outbox）自动判断 AG 是否真正完成，脚本伪造、时间差为零、路由不合法均被拒绝，假绿写入问题单告警。
>
> **核心元素**：checker（纯函数无IO）、tasktype-registry、deliverable-store、dashboard
> **接口**：verify `verify(taskType,evidence)→{pass,reason}`、outbox
> **不变量**：INV-3（真源机读可信）、INV-5（fail-closed）
> **UC**：UC-2、UC-6 | **DEBT**：DEBT-02 | **OR**：OR-VERIFY-001

#### SR-VERIFY-NORMAL · 正常双信号完成（ping AND outbox.done，IDE路由）

> **SR功能**：正常完成裁决：ping AND outbox.done双信号均到达才PASS，绿点亮起计费
>
> **层次动线**：L3数据面（outbox写入）→ L2控制面（verify纯函数）→ L2管理面（dashboard）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-VFN-01 | IDE AG完成deep_review写outbox | outbox `{taskId=X, route=cursor-ide, startedAt=T1, finishedAt=T2(T2>T1), content=非空, receipt=ide-session-id}` | checker.verify(taskType=deep_review, evidence=outbox)→读tasktype-registry：route∈{cursor-ide} AND time_delta>0 AND content≠null→全通过 | deliverable-store存档（幂等以taskId）| dashboard亮绿点；cost-ledger记billable=true deep_review | verify()返回`{pass:true}`；绿点可见 | 任一条件不满足→FAIL |
| SC-VFN-02 | ping信号：IDE session活跃确认 | trigger-plane记录wake_ack + outbox.done=true | checker消费ping(wake_ack) AND outbox.done两信号；双信号均到达才PASS | deliverable-store存档outbox | dashboard绿点；事件序列：wake→execute→outbox.done→ping.ack→PASS | verify PASS；UsageEvent写入 | 只有单信号→FAIL（SR-VERIFY-PARTIAL）|
| SC-VFN-03 | daily_checkin任务正常完成 | outbox `{taskType=daily_checkin, route=headless-grok, startedAt≠finishedAt, content=checkin-summary}` | checker.verify(daily_checkin, evidence)→registry：daily_checkin规则=route∈{headless-grok,cursor-ide} AND time_delta>0 | deliverable-store存档 | dashboard亮绿点；cost-ledger billable=true routine | PASS；roster.last_checkin更新 | headless-grok在daily_checkin白名单 |
| SC-VFN-04 | verify纯函数可重复调用 | 同一outbox证据多次调用checker.verify() | checker是纯函数无IO：相同输入→相同输出；无状态副作用 | 不触发deliverable-store写入（只读）| 稳定返回`{pass:true}` | 可单元测试；结果确定性 | 纯函数是架构约束（A4）|
| SC-VFN-05 | PASS后dashboard亮绿点 | checker.verify返回pass=true | checker→dashboard写入verify_result=PASS + taskId + timestamp | dashboard读deliverable-store渲染看板 | dashboard HTTP返回200；绿点可见（MQ-5 SLO）| 总裁看到绿点 | FAIL→红点/橙点；不亮绿（INV-3）|
| SC-VFN-06 | PASS后cost-ledger记一次billable | 正常PASS，taskType=deep_review | wo-dag收到PASS信号→调cost-ledger.record(taskId, billable=true) | UsageEvent append-log写入一条 | cost-ledger聚合日成本 | UsageEvent含{taskId,type=deep,billable:true} | 重复verify不重复计费（SR-VERIFY-IDEMPOTENT）|
| SC-VFN-07 | 不同taskType使用不同registry规则 | outbox A：taskType=deep_review；outbox B：taskType=daily_checkin | checker按taskType分别查registry规则；deep_review规则≠daily_checkin规则 | 各自存档 | dashboard分taskType展示状态 | 两taskType均PASS；规则差异体现registry可扩展（A4）| 新taskType不在registry→fail-closed |
| SC-VFN-08 | 新增AG自动适配（零改动）| 新AG（ag-new）加入WO DAG，taskType已在registry | checker.verify按taskType查规则，不依赖memberId | deliverable-store接受新AG outbox（以taskId幂等）| dashboard新AG绿点；roster自动更新 | 新增AG零脚本改动（架构目标）| 新AG产出不合规outbox→checker照样FAIL |

#### SR-VERIFY-HEADLESS · headless 脚本伪造被 checker 拒（fail-closed）

> **SR功能**：假绿拦截：headless脚本伪造/时间差为零/路由不在白名单均被checker拒绝
>
> **不变量**：INV-3（假绿必须被拒）、INV-5（fail-closed）| **UC**：UC-6

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-VFH-01 | headless脚本伪造deep_review outbox | outbox `{taskType=deep_review, route=shell-script, startedAt=T1, finishedAt=T2, content=fake}` | checker.verify→registry查：deep_review.allowed_routes=[cursor-ide]→shell-script∉白名单→FAIL | deliverable-store存档（存档≠PASS）| dashboard不亮绿；写ISSUE FAKE_GREEN_ATTEMPT | verify返回`{pass:false, reason:"route=shell-script not in whitelist"}`| INV-3+INV-5；ISSUE分级P1 |
| SC-VFH-02 | API调用伪造headless-api route | outbox `{route=headless-api, taskType=deep_review}` | checker：headless-api∉deep_review白名单→FAIL | — | ISSUE：UNAUTHORIZED_ROUTE | FAIL；绿点不亮 | 新route须经SR-VERIFY-REGISTRY-GATE入白名单 |
| SC-VFH-03 | 时间差=0伪造（瞬间完成）| outbox `{startedAt=2026-06-16T10:00:00Z, finishedAt=2026-06-16T10:00:00Z}` | checker：time_delta=0→不可能是真实执行→FAIL | — | ISSUE：ZERO_TIME_DELTA | FAIL；原因="时间差=0，疑似伪造" | DEBT-02演进至签名 |
| SC-VFH-04 | content字段为空的伪造 | outbox `{route=cursor-ide, startedAt≠finishedAt, content=""}` | checker：content=""→FAIL（content须非空字符串）| — | ISSUE：EMPTY_CONTENT | FAIL | 空content视为无实际交付 |
| SC-VFH-05 | 伪造route=cursor-ide但时间差=0 | outbox `{route=cursor-ide, startedAt=T, finishedAt=T, content=非空}` | checker：route=cursor-ide✓；time_delta=0→FAIL | — | ISSUE：ZERO_TIME_DELTA | FAIL；规则逐项串联 | 多维校验：route+time+content均须通过 |
| SC-VFH-06 | 多字段组合伪造 | outbox仅缺少receipt字段（其他均合法）| checker按registry规则逐项检查 | — | 结果取决于taskType registry规则定义 | FAIL（若规则含receipt）/ PASS（若不含）| DEBT-02：receipt是弱锚；M1演进至session nonce绑定 |
| SC-VFH-07 | FAIL后写ISSUE，绿点不亮 | 任意FAIL场景 | checker.verify返回pass=false→issue-fsm写ISSUE(severity=P1 for fake green) | dashboard不更新绿点 | vp-console读ISSUE→escalate VP | VP收到假绿告警 | FAIL不静默（INV-5）|
| SC-VFH-08 | DEBT-02残余风险：精心伪造通过白名单 | 攻击者构造`{route=cursor-ide, startedAt=T1, finishedAt=T2, content=valid_looking}` | checker：route/time/content全通过→PASS（但可能是伪造！）| — | 当前M0无法区分→假绿概率非零 | PASS（潜在假绿）；DEBT-02已知风险 | 缓解：M1引入wake nonce注入+outbox绑PID-MTIME |

#### SR-VERIFY-PARTIAL · 只有 outbox 无 ping（单信号不完整）

> **SR功能**：单信号不完整：只有outbox没有ping（或反之）不构成可信完成，标incomplete

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-VFP-01 | 只有outbox无ping（wake_ack缺失）| outbox写入完整；但trigger-plane wake_ack未到达 | checker双信号检查：outbox.done=true✓；ping(wake_ack)=false→AND不满足→FAIL | deliverable-store存档outbox（单信号存档）| ISSUE：MISSING_PING_SIGNAL；dashboard无绿点 | verify FAIL；reason="缺少ping信号" | 等待ping超时后fail-closed |
| SC-VFP-02 | 只有ping无outbox（AG被唤醒但未产出）| trigger-plane发wake，IDE收到；但AG未写outbox.done | checker：ping=true✓；outbox.done=false→FAIL | deliverable-store无新条目 | ISSUE：MISSING_OUTBOX | verify FAIL；reason="缺少outbox信号" | AG唤醒≠完成 |
| SC-VFP-03 | outbox存在但route字段缺失 | outbox`{taskId=X, startedAt=T1, finishedAt=T2, content=valid}`（无route字段）| checker：route字段null/missing→FAIL | deliverable-store存档（含缺字段）| ISSUE：MISSING_FIELD_ROUTE | FAIL；reason="route字段缺失" | INV-5：字段不完整fail-closed |
| SC-VFP-04 | outbox存在但content=null | outbox `{route=cursor-ide, startedAt≠finishedAt, content=null}` | checker：content=null→FAIL | — | ISSUE：NULL_CONTENT | FAIL | content=null视为无交付 |
| SC-VFP-05 | outbox未达最小字段集 | outbox仅含`{taskId, route}`（缺startedAt/finishedAt/content）| checker：逐项检查required fields→多项缺失→FAIL | — | ISSUE：INCOMPLETE_OUTBOX | FAIL；reason列出所有缺失字段 | 最小字段集由registry规则定义 |
| SC-VFP-06 | ping存在但outbox.done未写（执行中）| trigger-plane wake_ack到；AG仍在执行 | checker：等待outbox.done（轮询+超时）；超verify_timeout(配置)→FAIL | file-bridge outbox未写done标记 | ISSUE：VERIFY_TIMEOUT | FAIL | 等待不无限；超时fail-closed |
| SC-VFP-07 | 部分信号FAIL写ISSUE分级 | 连续多个AG缺ping信号（trigger-plane可能故障）| checker连续N个MISSING_PING→issue-fsm聚合判断 | — | ISSUE分级：单个=P2；连续N个=P1系统告警 | VP收到系统性告警 | 单个缺信号P2；批量P1系统问题 |
| SC-VFP-08 | 等待超时后fail-closed不伪造 | ping到但outbox.done超时 | checker超时→fail-closed；不自动写outbox.done | deliverable-store不新增条目 | ISSUE：OUTBOX_TIMEOUT | FAIL；任务需人工决策重发 | 不伪造完成（INV-5）|

#### SR-VERIFY-UNKNOWN · 未注册 taskType → fail-closed

> **SR功能**：未知类型fail-closed：未注册taskType、registry不可读均立即FAIL，不猜测

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-VFU-01 | taskType未在registry注册 | `verify(taskType=invented_new, evidence)` | checker查tasktype-registry：invented_new键不存在→fail-closed（INV-5）| 不访问deliverable-store | ISSUE：UNKNOWN_TASK_TYPE | FAIL；reason="taskType未注册" | 未注册不猜测规则 |
| SC-VFU-02 | taskType值为空字符串 | `verify(taskType="", evidence)` | checker：taskType=""→预检fail-closed | — | ISSUE：INVALID_TASK_TYPE | FAIL | 空字符串视为无效 |
| SC-VFU-03 | taskType值为null | `verify(taskType=null, evidence)` | checker：taskType=null→预检fail-closed | — | ISSUE：NULL_TASK_TYPE | FAIL | null不合法 |
| SC-VFU-04 | tasktype-registry.json读取失败 | checker调用时registry IO错误 | checker：registry不可读→fail-closed（INV-5，宁FAIL不猜测）| — | ISSUE：REGISTRY_READ_ERROR；运维告警 | FAIL；reason="registry不可读" | INV-3：不可读≠空白通过 |
| SC-VFU-05 | 新taskType发布但未入registry | 开发新增taskType=code_review，未更新registry | checker：code_review不存在→FAIL | — | ISSUE：UNKNOWN_TASK_TYPE | FAIL；需走registry变更流程 | 先registry入门，后verify通过 |
| SC-VFU-06 | taskType拼写错误 | outbox `{taskType=deep_reveiw}`（拼写错误）| checker：deep_reveiw不在registry→FAIL | — | ISSUE：UNKNOWN_TASK_TYPE | FAIL | 不做模糊匹配；精确匹配是可信基础 |
| SC-VFU-07 | fail-closed触发registry补录工单 | 连续N次UNKNOWN_TASK_TYPE（同一taskType）| issue-fsm聚合：自动创建WO补录registry | — | vp-console收到补录工单建议 | WO建议：补录taskType规则 | 系统自动感知registry缺口 |
| SC-VFU-08 | registry版本回滚后已知taskType恢复 | registry.json从v2.0回滚至v1.5（经门控）| checker重新加载registry；v1.5包含taskType→verify PASS | — | dashboard回滚后PASS恢复 | verify PASS | 回滚须经门控（INV-4人控）|

#### SR-VERIFY-REGISTRY-GATE · Registry 变更须 dev→test→QA 门控

> **SR功能**：Registry变更门控：须经dev→test→QA三级，无VP批不能apply
>
> **不变量**：INV-3（真源版本化）、INV-4（演进须人控）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-VFR-01 | registry变更dev阶段验证通过 | 变更提案：新增taskType=code_review；checker-unit测试通过 | gate-engine检查dev gate：checker-unit PASS+变更格式合法→dev通过；推入test阶段 | — | gate-engine记录dev_gate=PASS；审计写 | 变更进入test阶段 | dev gate FAIL→阻止进入test |
| SC-VFR-02 | registry变更test阶段失败 | test环境回归测试：现有taskType验证结果不一致 | gate-engine：test gate FAIL→阻止变更推进QA | registry变更rollback | ISSUE：TEST_GATE_FAIL | 变更被拒；registry维持原版本 | INV-5：test gate FAIL→fail-closed |
| SC-VFR-03 | 变更未经dev直接尝试入test | 开发者跳过dev gate直接提交test | gate-engine：检测dev_gate_status=missing→FAIL | — | ISSUE：GATE_BYPASS_ATTEMPT | test受理拒绝 | INV-4+INV-5：不允许跳门控 |
| SC-VFR-04 | QA签批后变更生效 | dev gate PASS→test gate PASS→QA签批（VP/CCB人工审批）| gate-engine：qua_gate需人工签批（INV-4）→CCB审批→apply变更写入registry | registry.json版本升级（git）| dashboard显示registry版本；签批留痕 | 新taskType生效 | 无VP/CCB签批→qua gate FAIL（INV-4）|
| SC-VFR-05 | 变更回滚 | 新版本registry导致生产问题→VP发起回滚 | gate-engine：回滚须同样经门控（至少QA确认）→apply写回旧版本 | registry.json回退（git revert）| 审计写回滚原因/时间/操作者 | registry回退；checker重新加载旧版本 | 回滚≠免门控；INV-4 |
| SC-VFR-06 | 并发变更请求串行门控 | 两个独立变更PR-A和PR-B同时提交 | gate-engine串行处理：PR-A先入队，PR-B等待 | registry一次只处理一个变更 | 两次变更各自审计轨迹 | PR-A完成全流程后PR-B再开始 | 并发变更可能引入规则冲突；串行是安全策略 |
| SC-VFR-07 | 变更带trustAnchor=signed字段（DEBT-02演进）| 新taskType规则含`{trustAnchor:"signed"}` | gate-engine：检测trustAnchor→需签名验证能力（M1/M2特性）→当前M0标REQUIRES_M1_SIGNING | — | ISSUE：SIGNING_NOT_YET_IMPLEMENTED | 变更入registry但trustAnchor不生效；M0降级无签名 | M0不实现签名但不丢弃字段；为DEBT-02保留钩子 |
| SC-VFR-08 | 无签批变更尝试apply | 脚本自动apply registry变更（绕过签批）| gate-engine：apply请求检测approver=null→INV-4拒绝 | registry不更新 | ISSUE：UNAUTHORIZED_APPLY（INV-4违反）| apply失败；registry不变 | INV-4核心：AI不可自升级 |

#### SR-VERIFY-IDEMPOTENT · 同 taskId 重复 verify 幂等去重

> **SR功能**：重复verify幂等：同taskId多次调用结果相同，不重复计费，不出现双绿点
>
> **关联DEBT**：DEBT-01（wake-replay重复唤醒幂等）

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SC-VFI-01 | 同taskId重复调用verify | checker.verify(taskType=daily_checkin, evidence={taskId=X})被调用2次 | checker纯函数：相同输入→相同输出；不产生新副作用 | deliverable-store幂等key=taskId：第2次写入检测到taskId=X已存在→不覆盖 | dashboard不重复写verify_result | 两次verify均返回`{pass:true}`；副作用只计一次 | 幂等是checker纯函数的自然属性 |
| SC-VFI-02 | 重复verify不重复计费 | taskId=X已PASS+billable=true；再次verify→触发cost-ledger | cost-ledger幂等key=taskId：taskId=X已有billable=true记录→第2次跳过 | UsageEvent不追加第2条 | 账单无重复条目；day_cost不双计 | 一个任务一条UsageEvent(billable) | 不幂等会导致TB-001成本虚报 |
| SC-VFI-03 | 同taskId连发2次verify | dispatcher/wo-dag重试时连发2次verify | checker执行两次（纯函数），结果相同；deliverable-store第2次幂等忽略 | file-bridge outbox以taskId幂等：第2次写入忽略 | dashboard只显示1个PASS；1条UsageEvent | 外部调用者收到2次PASS响应，实际只有1份证据 | 幂等保证系统一致性 |
| SC-VFI-04 | 首次PASS后再次verify直接返回缓存 | taskId=X已PASS（缓存TTL内）；再次调用verify | checker检查deliverable-store：taskId=X verify_result=PASS已存在→返回缓存结果 | 不读tasktype-registry（短路返回）| 响应更快；系统负载降低 | 立即返回`{pass:true, from_cache:true}` | 缓存仅用于PASS；FAIL不缓存（防缓存FAIL阻断后续真实PASS）|
| SC-VFI-05 | 首次FAIL后fix再verify | taskId=X首次verify FAIL；AG重新产出合规outbox（新taskId=Y）| checker：taskId=X→FAIL（不变）；taskId=Y→新独立verify→PASS | deliverable-store：X和Y是独立条目 | dashboard：X标FAIL；Y标PASS | 修复须产出新taskId；不能以旧taskId复活FAIL | FAIL幂等：旧taskId FAIL不可被覆盖为PASS（INV-3）|
| SC-VFI-06 | 重复唤醒场景幂等（wake-replay DEBT-01）| trigger-plane重复发送同一taskId的wake哨兵 | checker以taskId幂等：同taskId只接受1份outbox | file-bridge：同taskId第2次写入检测重复→忽略 | cost-ledger只计1次billable | wake-replay测试场景验证此行为 | DEBT-01关注点：重复唤醒不产生双计费 |
| SC-VFI-07 | dashboard不重复显示双绿点 | taskId=X两次verify PASS | dashboard以taskId做去重：只显示1个绿点 | — | 看板视图幂等；无重复绿点 | 总裁看到1个绿点；可信（INV-3）| 双绿点导致总裁误判完成度 |
| SC-VFI-08 | 幂等边界：不同taskId不互相影响 | taskId=X（FAIL）和taskId=Y（独立verify）| checker：X和Y完全独立 | deliverable-store：X/Y独立存档 | dashboard分别显示X=FAIL，Y=PASS | 幂等隔离：每个taskId是独立的幂等域 | 避免"某taskId失败污染其他taskId" |

---

### FT-WO-DAG-ADVANCE-001 · 工单流自动推进——VP无需手动触发（OR-SCHEDULER-001）

> **W5 说明**（C-20260617090539321）：单独提"VP无需手动触发"是因为这是 OR-SCHEDULER-001 的核心价值。**异常处理通道是可配置的**：  
> - stall/超时 → VP唤醒（默认）或升总裁（配置 escalation_policy）  
> - P0 ISSUE → VP唤醒+总裁上报（可配 cc_ceo=true）  
> - 系统性故障 → 可配置跳过VP直接升总裁  
> 配置文件：`data/vp-cerebellum-config.json` 的 `escalate_filters` 字段控制升级路由。

> **功能概述**：工单节点完成后系统自动派发下一步，VP 只在异常（stall/blocked超时）时收到告警——日常工作流不需要 VP 逐步手动踢，调度器是唯一推进入口，推进过程可审计。
>
> **核心元素**：wo-dag、dispatcher、scheduling-input、deliverable-store、vp-console
> **接口**：dispatch（wo-dag触发）、escalate（stall时）
> **不变量**：INV-1（推进经dispatcher）、INV-3（节点状态不可手改）
> **OR**：OR-SCHEDULER-001

> **W8 DAG分层展示与AG待办联动设计**（C-20260617103449438）：

**复杂 DAG 分层展示（工单看板中）**

```
工单看板中的DAG视图示例:

  [WO-IPD-TR1]  (父)
     ├── [WO-MGMT-TR1-PREP]    ✅ done
     ├── [WO-REQ-TR1-ANALYSIS] 🟡 in_progress  ← 当前层
     │      └── sub: [WO-REVIEW-TR1-REQ]        ⬜ 等前置
     ├── [WO-DESIGN-TR1-ARCH]  ⬜ blocked (等WO-REQ完成)
     └── [WO-REVIEW-TR1]       🔒 locked  (等全部前置)
```

分层规则：①一级=父工单（阶段级）②二级=主工单（交付件级）③三级=子工单（任务级）④四级=微任务（sub-step，一般不显示）  
展开粒度由用户选择：默认显示到二级，可展开到三级。

**AG 待办联动机制**（每个AG看到的是与自己相关的工单切片）：  
- AG详情面板"工单tab" = `work-orders` 中 `assignee=agId` 的工单切片  
- 项目看板业务视图可过滤"仅看我负责的FT/SR"  
- 待办+会议视图的"我的工单"就是这个切片  
- 级联更新：父工单完成→子工单自动解锁→出现在对应AG的待办中

---

#### SR-DAG-AUTO-ADVANCE · WO节点完成自动推进下一步

> **SR功能**：节点完成后wo-dag自动派发下一步，VP不需要手动推进正常流程

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| DAG-01 | 前置节点完成，触发下一步 | 节点N-1的outbox.done=true + checker PASS | wo-dag读deliverable-store：deps[N-1]=done → 自动dispatch节点N | dispatcher接收dispatch调用；正常invoke | dashboard节点N状态从blocked→in_progress | 下一节点自动开始；VP不介入 | deps中任一非done→不推进 |
| DAG-02 | 多deps节点等所有前置完成 | 节点N有deps=[A.done, B.done]，A先完成 | wo-dag检测A done+B not_done→维持blocked；等B | 不invoke；file-bridge不写 | dashboard显示partially_blocked | 继续等待B完成 | B长期未完成→超时ISSUE |
| DAG-03 | 并行分支汇聚 | 两个并行节点（A/B）均done→汇聚节点C | wo-dag检测A.done AND B.done→dispatch节点C | dispatcher dispatch节点C | dashboard显示并行完成+C开始 | 节点C自动开始；并行轨合并 | 一个失败→C blocked；写ISSUE |
| DAG-04 | wo-dag探测scheduling-input | pm-loop刷新scheduling-input后触发wo-dag检查 | wo-dag读scheduling-input：发现新就绪节点→自动dispatch | dispatcher接收；invoke入队 | dashboard看板同步 | VP不需要手工推进正常工单 | scheduling-input不可读→wo-dag暂停；告警 |
| DAG-05 | E2E探针验证调度器（陈小二）| 发送探针任务给陈小二 | dispatcher dispatch探针任务→陈小二接收→回复outbox | deliverable-store存档探针outbox | checker验证探针回复 | 探针round-trip成功；调度器状态=green | 超timeout无回复→E2E探针FAIL；ISSUE |
| DAG-06 | VP经vp-console委托推进 | VP通过deliver_scheduler_async委托陈小二 | vp-console→dispatcher（单一入口）→陈小二→下一步决策 | dispatcher dispatch陈小二 | 审计写VP委托路径 | 任务经陈小二路由；INV-1保持 | VP不直接invoke AG（INV-1）|
| DAG-07 | stall检测与VP唤醒 | active_wo≥stall_hours无进展 | wo-dag检测stall→escalate VP | — | vp-console收到stall告警；trigger-plane发VP wake | VP被唤醒处理stall工单 | stall超过配置时间写P1 ISSUE |
| DAG-08 | WO blocked状态阻止绕过 | 某节点blocked时尝试直接标done | wo-dag检测：非经dispatcher的状态变更→INV-3拦截 | deliverable-store不接受手改 | ISSUE：MANUAL_STATE_TAMPER | 手改被拒；状态维持blocked | INV-3：禁手改真源 |

---

### FT-MEETING-001 · 结构化多AG群聊会议（OR-MEETING-001）

> **W6 TOKEN节省设计**（C-20260617090643057）：会议TOKEN节省的关键机制：  
> ①**按需唤醒**（INV-2）：每轮只唤醒当前发言者，其他AG不消耗Token  
> ②**session-budget管理**：超阈值时摘要后轮换session，不让上下文无限积累  
> ③**低成本模型优先**：routine发言轮次可配置使用 headless grok（便宜）而非 IDE-opus（贵）  
> ④**会议前摘要注入**：长会议开始时注入历史摘要而非完整记录  
> ⑤**moderator配置**：`meetings/<id>.json` 的 `tokenPolicy` 字段可配置各角色的modelTier

> **功能概述**：发起人经系统创建一场有主持人的群聊会议，AG 按轮次发言、机要员记录纪要、会议结束输出决议和待办——会议有秩序（非自由乱聊）、纪要可追溯、决议须人工签批方生效。
>
> **核心元素**：dispatcher、moderator、ag-worker（参会）、secretary、trigger-plane、session-budget
> **接口**：meeting、turn、minutes
> **不变量**：INV-1（建会/派发只经dispatcher）、INV-2（每轮只唤醒当前发言者）、INV-4（纪要verdict仅"待签提议"）
> **UC**：UC-7 | **OR**：OR-MEETING-001

#### SR-MEETING-OPEN · 会议建立与开场

> **SR功能**：会议创建与开场：缺角色立即fail-closed，secretary订阅旁听通道

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| OPEN-01 | 正常建会，所有字段齐全 | `{meetingId:"m1", topic:"规划", attendees:["ag-A","ag-B"], moderator:"mod-1", secretary:"sec-1", state:"INIT"}` | dispatcher校验通过，注册meeting对象，state→OPEN | secretary订阅m1旁听通道 | secretary写入出席记录（attendees快照） | `{meetingId:"m1", state:"OPEN"}` 成功响应 | 无异常 |
| OPEN-02 | 缺moderator字段 | `{meetingId:"m2", topic:"x", attendees:["ag-A"], secretary:"sec-1"}` | dispatcher检测moderator为空，拒绝建会 | 无ag-worker唤醒 | 无secretary记录写入 | `{error:"MISSING_MODERATOR", code:422}` | fail-closed：缺角色一律拒建，INV-1兜底 |
| OPEN-03 | 缺secretary字段 | `{meetingId:"m3", topic:"x", attendees:["ag-A"], moderator:"mod-1"}` | dispatcher检测secretary为空，拒绝建会 | 无 | 无 | `{error:"MISSING_SECRETARY", code:422}` | fail-closed |
| OPEN-04 | attendees为空列表 | `{meetingId:"m4", topic:"x", attendees:[], moderator:"mod-1", secretary:"sec-1"}` | dispatcher检测attendees为空，拒绝 | 无 | 无 | `{error:"EMPTY_ATTENDEES", code:422}` | fail-closed |
| OPEN-05 | meetingId已存在（重复建会）| `{meetingId:"m1", ...}` | dispatcher检测meetingId冲突，拒绝 | 无 | 无 | `{error:"MEETING_ALREADY_EXISTS", code:409}` | 幂等保护，不覆盖已有会议 |
| OPEN-06 | moderator引用不存在的AG | `{moderator:"mod-ghost", ...}` | dispatcher查找moderator注册表失败 | 无 | 无 | `{error:"MODERATOR_NOT_FOUND", code:404}` | fail-closed |
| OPEN-07 | trigger-plane门控：建会事件到达但令牌配额耗尽 | 正常建会请求，trigger-plane token=0 | trigger-plane门控拦截，不传入dispatcher | 无AG被唤醒 | 无 | `{error:"TRIGGER_QUOTA_EXHAUSTED", code:429}` | INV-2门控保护，建会事件排队等配额 |
| OPEN-08 | secretary注册旁听通道超时 | 建会请求正常，secretary超时无响应 | dispatcher已注册meeting，等待secretary确认超时 | ag-worker尚未就位 | secretary无响应，回滚meeting state→FAILED | `{error:"SECRETARY_SUBSCRIBE_TIMEOUT", code:503}` | 回滚并关闭meeting，fail-closed |
| OPEN-09 | topic字段含非法字符 | `{topic:"<script>alert(1)</script>", ...}` | dispatcher字段校验拦截非法字符 | 无 | 无 | `{error:"INVALID_TOPIC_FORMAT", code:400}` | 输入净化，fail-closed |
| OPEN-10 | 正常建会后state流转检查 | 同OPEN-01 | dispatcher确认state:INIT→OPEN有效 | moderator通知就绪 | secretary写出席快照 | meeting state为OPEN，可接受turn | 无异常 |

#### SR-MEETING-TURN · 轮次派发（INV-1/INV-2严守）

> **SR功能**：轮次派发：只有moderator经dispatcher才能派turn，每轮只唤醒当前发言者

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| TURN-01 | 正常首轮，meeting state=OPEN | `{meetingId:"m1", round:1, speakerRef:"ag-A", prompt:"请发言"}` | moderator验证speakerRef在attendees，dispatcher路由turn | trigger-plane唤醒ag-A，其他AG不唤醒 | secretary旁听，记录round:1发言 | ag-A发言结果写入roundIndex | 无异常 |
| TURN-02 | ag-B绕过主持人直连dispatcher发turn | `{meetingId:"m1", round:2, speakerRef:"ag-B", caller:"ag-B"}` | dispatcher检测caller非moderator，拒绝 | 无ag-worker执行 | 无secretary记录 | `{error:"BYPASS_MODERATOR", code:403}` | INV-1：turn只能由moderator经dispatcher发出 |
| TURN-03 | 唤醒非当前轮的ag-C（非speakerRef）| moderator发turn，speakerRef=ag-A，trigger-plane尝试唤醒ag-C | trigger-plane只向ag-A发送激活信号 | ag-C不被唤醒 | secretary记录仅ag-A发言 | ag-C无响应（正常）| INV-2：每轮只唤醒当前发言者 |
| TURN-04 | round编号乱序 | `{round:5}` 但会议当前round=3 | moderator检测round跳跃，拒绝执行 | 无 | 无 | `{error:"ROUND_MISMATCH", code:409}` | fail-closed，防乱序注入 |
| TURN-05 | speakerRef引用不在attendees的AG | `{speakerRef:"ag-X"}` | moderator查attendees无ag-X，拒绝 | 无 | 无 | `{error:"SPEAKER_NOT_ATTENDEE", code:403}` | fail-closed |
| TURN-06 | meeting state=CLOSED时发起turn | meeting已关闭 | dispatcher检测meeting state≠OPEN，拒绝 | 无 | 无 | `{error:"MEETING_CLOSED", code:410}` | fail-closed |
| TURN-07 | ag-A发言超时未返回 | turn正常下发，ag-A无响应超过timeout | moderator检测超时，发出timeout通知 | trigger-plane撤销ag-A激活信号 | secretary记录本轮超时事件 | `{event:"TURN_TIMEOUT", round:N}` | fail-closed：超时不视为完成 |
| TURN-08 | trigger-plane配额为0时turn到达 | 正常turn请求，trigger-plane token=0 | trigger-plane拦截，不传递激活信号 | ag-A不被唤醒 | secretary记录门控拦截 | `{event:"TRIGGER_QUOTA_ZERO", round:N}` | INV-2：贵资源门控，排队等配额 |
| TURN-09 | 并发两个turn对同一round（重复提交）| 同一round的两条turn消息 | moderator幂等检查，第二条拒绝 | 只执行一次发言 | secretary记录一条发言 | 第二条返回`{error:"DUPLICATE_TURN", code:409}` | 幂等保护 |
| TURN-10 | 正常轮次结束，moderator推进round | ag-A发言完成 | moderator收到ag-A完成信号，round:1→2 | trigger-plane激活ag-B（round:2的speakerRef）| secretary更新roundIndex | `{meetingId:"m1", round:2}` | 无异常 |

#### SR-MEETING-SECRETARY · 机要旁听记录（INV-4：只记录不裁决）

> **SR功能**：机要旁听记录：只记录不裁决，verdict仅输出"待签提议"不可自签

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SEC-01 | 正常旁听，ag-A发言完成 | ag-A turn完成事件 | moderator广播发言内容至旁听通道 | 无（secretary不参与执行）| secretary追加roundIndex[round:1]=ag-A发言摘要 | roundIndex更新成功 | 无异常 |
| SEC-02 | secretary尝试写verdict为"已批准" | `{verdict:"APPROVED", decisionId:"d1"}` | secretary提交verdict | 管理面校验：secretary无签批权限 | 拒收，生成"待签提议"条目 | `{error:"VERDICT_REQUIRES_HUMAN_APPROVAL", proposal:{decisionId:"d1", status:"PENDING_SIGN"}}` | INV-4：verdict仅为"待签提议" |
| SEC-03 | secretary尝试修改已写入的历史轮次记录 | 请求更新roundIndex[round:1] | 管理面校验roundIndex append-only | 写操作被拒 | 无 | `{error:"ROUND_INDEX_IMMUTABLE", code:403}` | DEBT-04缓解：append-only保障可对照 |
| SEC-04 | secretary尝试主动派发turn（越权）| secretary发出turn请求 | dispatcher检测caller=secretary（非moderator），拒绝 | 无AG唤醒 | 无 | `{error:"SECRETARY_CANNOT_DISPATCH", code:403}` | INV-1：secretary无派发权 |
| SEC-05 | secretary旁听通道断线重连 | 旁听通道中断后重连 | moderator无感知 | 无执行影响 | secretary从上次checkpoint续写roundIndex | 重连后补录断线期间的发言事件 | 旁听故障不影响会议；secretary幂等续录 |
| SEC-06 | LLM摘要生成失败（DEBT-04场景）| ag-A发言内容过长，摘要LLM超时 | 无（secretary异步摘要）| 原始发言文本仍append-only写入 | secretary标记该轮摘要status=FAILED，原文保留 | `{roundIndex[round:N]: {raw:"...", summary:null, status:"SUMMARY_FAILED"}}` | 降级：原文保留，摘要失败不中断会议 |
| SEC-07 | 会议关闭后secretary输出最终纪要 | meeting state→CLOSING事件 | moderator通知secretary汇总 | 无 | secretary聚合roundIndex，输出minutes | `{minutes:{decisions:[...], todos:[...], disputes:[...], attendance:[...], allVerdictsPendingSign:true}}` | INV-4：所有verdict均为待签提议 |
| SEC-08 | 纪要中todos缺少owner字段 | secretary生成todos时owner为空 | 管理面校验todos.owner必填 | 无 | 生成校验警告，todos条目标status=INCOMPLETE | `{warning:"TODO_MISSING_OWNER"}` | 告警，不中断纪要输出 |
| SEC-09 | 分歧记录 | moderator标记本轮存在分歧 | moderator通知secretary记录分歧 | 无 | secretary写入disputes[{round:N, parties:["ag-A","ag-B"]}] | disputes条目写入成功 | 无异常 |
| SEC-10 | secretary尝试删除出席记录 | 请求删除attendance中某条 | 管理面校验attendance不可删除 | 无 | 拒绝 | `{error:"ATTENDANCE_IMMUTABLE", code:403}` | fail-closed，出席记录不可篡改 |

#### SR-MEETING-BUDGET · 长会 session-budget 超阈值轮换

> **SR功能**：长会session预算管理：超阈值触发轮换，不打断正在执行的发言

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| BUDGET-01 | 正常会议，累计token未超阈值 | 每轮turn含token消耗上报 | session-budget累计token，未超阈 | ag-worker正常执行 | secretary记录每轮token | `{ratio:N/T}` | 无异常 |
| BUDGET-02 | 单轮token超软阈值（80%）| ag-A发言token达软阈值 | session-budget通知moderator预警 | ag-worker本轮仍完成 | secretary记录预警 | `{warning:"SESSION_BUDGET_SOFT_LIMIT"}` | 预警，会议继续 |
| BUDGET-03 | 累计token超硬阈值，触发轮换 | 会议进行中，累计token达硬阈值 | session-budget通知moderator强制轮换；moderator封存当前session，创建新session | ag-worker当前轮完成后暂停 | secretary记录session轮换事件 | `{event:"SESSION_ROTATED", old_session:"s1", new_session:"s2"}` | fail-closed：超硬阈值后新turn进入新session |
| BUDGET-04 | 轮换期间turn到达（边界竞态）| session轮换中，新turn请求到达 | dispatcher检测session处于ROTATING状态，拒绝新turn | 无ag-worker唤醒 | secretary记录turn被阻塞 | `{error:"SESSION_ROTATING", code:503}` | fail-closed，轮换完成前turn排队 |
| BUDGET-05 | 新session创建失败（资源不足）| session轮换，但新session初始化失败 | moderator收到session创建失败通知 | 无ag-worker唤醒 | secretary记录会议进入PAUSED状态 | `{event:"SESSION_ROTATE_FAILED", meeting_state:"PAUSED"}` | fail-closed：会议暂停，不伪造新session |
| BUDGET-06 | per-AG token配额耗尽 | ag-A本轮token达个人配额上限 | session-budget通知moderator，ag-A本轮强制截断 | ag-A发言被截断 | secretary记录截断事件 | `{event:"SPEAKER_BUDGET_EXHAUSTED", speaker:"ag-A"}` | 截断不等于发言完成；secretary标本轮不完整 |
| BUDGET-07 | 整个会议budget池耗尽 | 会议全局token超全局上限 | session-budget通知moderator强制关闭 | 所有ag-worker停止唤醒 | secretary生成紧急纪要；verdict标PENDING_SIGN | `{event:"MEETING_BUDGET_EXHAUSTED", state:"FORCE_CLOSED"}` | fail-closed：强制关闭，INV-4纪要仍需人签 |
| BUDGET-08 | session轮换后历史context跨session引用 | ag-B在新session引用旧session发言 | moderator注入summary作为context桥接 | ag-worker通过summary获取历史 | secretary记录context桥接 | `{event:"CROSS_SESSION_CONTEXT_BRIDGE"}` | 降级：无法直接引用原文，以摘要桥接 |
| BUDGET-09 | 预算管理器自身故障 | session-budget无响应 | moderator检测预算管理器故障 | ag-worker发言暂停 | secretary记录故障 | `{event:"BUDGET_MANAGER_UNAVAILABLE", meeting_state:"SUSPENDED"}` | fail-closed：无法计费则暂停 |
| BUDGET-10 | 会议结束时token消耗汇总 | meeting state→CLOSING | session-budget汇总所有session token | 无 | secretary写入minutes.session_budget_summary | `{minutes:{session_budget_summary:{total_tokens:N}}}` | 无异常 |

#### SR-MEETING-CLOSE · 收敛关闭与纪要输出

> **SR功能**：会议关闭与纪要输出：收敛后secretary汇总输出minutes，verdict须人工签批

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| CLOSE-01 | 正常收敛关闭 | moderator发出CLOSE指令 | dispatcher设置meeting state→CLOSING，拒绝新turn | ag-worker完成最后一轮 | secretary汇总roundIndex，输出完整minutes | `{state:"CLOSED", minutes:{verdicts:"PENDING_SIGN"}}` | 无异常 |
| CLOSE-02 | CLOSING期间有新turn请求 | meeting state=CLOSING，新turn到达 | dispatcher拒绝新turn | 无 | secretary记录拒绝 | `{error:"MEETING_CLOSING", code:410}` | fail-closed |
| CLOSE-03 | secretary汇总超时 | CLOSING后secretary超过汇总超时阈值 | moderator检测超时 | 无 | secretary被强制截断，输出部分minutes | `{event:"SECRETARY_SUMMARY_TIMEOUT", minutes:{status:"PARTIAL"}}` | 降级：部分纪要仍需人工补全，INV-4保持 |
| CLOSE-04 | 强制关闭（管理员指令）| 管理员发出强制CLOSE | dispatcher忽略当前round状态，直接state→CLOSED | ag-worker当前轮中断 | secretary记录强制关闭 | `{state:"CLOSED", event:"FORCE_CLOSE_BY_ADMIN"}` | fail-closed：已有minutes保留，INV-4保持 |
| CLOSE-05 | 纪要输出后尝试修改 | 请求修改已输出的minutes | 管理面校验minutes不可修改 | 无 | 拒绝修改 | `{error:"MINUTES_IMMUTABLE", code:403}` | INV-4+append-only |
| CLOSE-06 | 已CLOSED后重复发送CLOSE | 再次发出CLOSE指令 | dispatcher检测state=CLOSED，幂等返回成功 | 无 | 无 | `{state:"CLOSED", idempotent:true}` | 幂等保护 |
| CLOSE-07 | 纪要中verdict被置为"APPROVED" | secretary生成minutes时verdict=APPROVED | 管理面校验拒绝 | 无 | verdict强制改为PENDING_SIGN | `{warning:"VERDICT_OVERRIDDEN_TO_PENDING_SIGN"}` | INV-4：强制降级 |
| CLOSE-08 | 关闭时有未处理的disputes | minutes汇总时disputes非空 | moderator标记含未解决分歧 | 无 | secretary在minutes标disputes_unresolved:true | `{minutes:{disputes_unresolved:true}}` | 告警，不阻塞关闭 |
| CLOSE-09 | 关闭时ag-worker离线 | 某ag-worker在最后一轮后断线 | moderator检测ag-worker离线，跳过该AG | 无 | secretary记录缺席 | `{attendance:[{ag:"ag-C", status:"ABSENT"}]}` | 降级：记录缺席，不阻塞关闭 |
| CLOSE-10 | 关闭后清理trigger-plane激活状态 | meeting state→CLOSED | trigger-plane清除所有与该meetingId关联的激活信号 | 无ag-worker可被唤醒 | secretary记录cleanup完成 | `{event:"TRIGGER_PLANE_CLEANUP_DONE"}` | INV-2清理，防幽灵激活 |

#### SR-MEETING-CONCURRENT · 并发会议 session 隔离

> **SR功能**：并发会议隔离：多场会议互不影响，资源和数据隔离，故障单一会议不扩散

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| CONC-01 | 两个并发会议同时运行（m1/m2）| m1 turn round:2, m2 turn round:1同时到达 | dispatcher按meetingId路由，各会议独立处理 | m1-ag-A和m2-ag-C分别唤醒，互不干扰 | secretary-m1和secretary-m2各自写roundIndex | 两会议各自推进 | 无异常 |
| CONC-02 | 跨会议turn路由错误 | `{meetingId:"m1", speakerRef:"ag-X"}` 但ag-X属于m2 | dispatcher校验speakerRef不在m1.attendees，拒绝 | 无 | 无 | `{error:"SPEAKER_NOT_IN_MEETING", code:403}` | fail-closed，meetingId隔离 |
| CONC-03 | ag-worker同时参与两个会议 | ag-A在m1 round:3和m2 round:1都是speakerRef | trigger-plane按meetingId独立激活（两个不同激活信号）| ag-A顺序或并行执行 | secretary-m1、secretary-m2各自记录 | 两条发言各自归属正确meeting | 若ag-A不支持并发，trigger-plane排队 |
| CONC-04 | 一个会议CLOSED不影响其他 | m1 CLOSED | dispatcher设m1 state→CLOSED | m1的ag-worker停止被唤醒 | m1 secretary输出minutes | m2继续正常运行 | 隔离保障 |
| CONC-05 | 并发会议数超系统上限 | 第N+1个建会请求到达（N为上限）| dispatcher检测并发meeting数超阈值，拒绝新建会 | 无 | 无 | `{error:"CONCURRENT_MEETING_LIMIT_EXCEEDED", code:429}` | fail-closed，保护系统资源 |
| CONC-06 | 并发会议中trigger-plane配额竞争 | m1/m2同时触发turn，trigger-plane配额不足 | trigger-plane按优先级或FIFO分配配额 | 低优先级turn排队 | secretary记录排队事件 | `{event:"TRIGGER_QUOTA_CONTENTION"}` | INV-2门控，公平调度 |
| CONC-07 | 跨会议secretary数据隔离 | secretary-m1尝试读取m2的roundIndex | 管理面校验meetingId权限 | 无 | secretary-m1无m2读权限，拒绝 | `{error:"CROSS_MEETING_ACCESS_DENIED", code:403}` | 数据隔离，fail-closed |
| CONC-08 | moderator故障影响范围 | m1的moderator故障 | dispatcher检测m1 moderator不可达，m1进入SUSPENDED | m2不受影响 | m1 secretary记录moderator故障 | `{m1_state:"SUSPENDED", m2_state:"IN_PROGRESS"}` | 故障隔离 |
| CONC-09 | 并发CLOSE操作 | 同时发出m1 CLOSE和m2 CLOSE | dispatcher串行处理各自CLOSE，互不干扰 | 各ag-worker各自结束 | secretary-m1/m2各自输出minutes | 两份独立minutes输出 | 无异常 |
| CONC-10 | 并发会议中同一ag-worker超per-meeting配额 | ag-A在m1中token配额耗尽，m2中仍有配额 | session-budget按meetingId独立计费 | ag-A在m1被截断，在m2正常 | secretary各自记录 | `{m1:{ag-A_status:"BUDGET_EXHAUSTED"}, m2:{ag-A_status:"OK"}}` | 按meeting隔离计费 |

---

### FT-SESSION-BUDGET-001 · AG上下文预算自动管理（OR-CONTEXT-001）

> **功能概述**：系统自动监控 AG 的 session 上下文用量，超阈值时在当前任务结束后轮换 session 并注入历史摘要——AG 始终在轻负载环境下工作，推理质量稳定，不会因上下文膨胀悄悄退化。
>
> **核心元素**：session-budget、dispatcher、ag-worker、cost-ledger
> **接口**：session-health `{ag,contextTokens}`
> **不变量**：INV-2（贵资源按需不空转）
> **OR**：OR-CONTEXT-001

#### SR-SESSION-MONITOR · contextTokens 监控与阈值告警

> **SR功能**：session健康监控：contextTokens超阈值→等当前任务完成→轮换→注入历史摘要

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| SM-01 | 正常会话，contextTokens在阈值内 | pm-loop读OpenClaw sessions_list：`{ag:ag-x, contextTokens:500K}` | session-budget检测：500K < 阈值(800K,配置)→正常 | ag-worker正常执行 | data/ops/ag-session-health.json更新 | 无动作；会话健康 | 无 |
| SM-02 | contextTokens超软阈值（80%）| `{ag:ag-x, contextTokens:640K}` (80% of 800K) | session-budget预警：达软阈值→通知dispatcher下次派任前准备session轮换 | ag-worker本次任务继续 | dashboard显示预警；cost-ledger记录 | `{warning:"SESSION_BUDGET_SOFT_LIMIT", ratio:0.8}` | 预警不中断；为轮换做准备 |
| SM-03 | contextTokens超硬阈值（100%）| `{contextTokens:820K}` | session-budget触发session_refresh事件→dispatcher等当前任务完成→派memory-consolidation任务 | ag-worker完成当前任务后暂停 | cost-ledger记录memory-consolidation token消耗 | `{event:"SESSION_REFRESH_TRIGGERED"}` | session_refresh不打断执行中任务 |
| SM-04 | deep_review任务独立session | taskType=deep_review，dispatch时 | dispatcher为该任务创建独立session（per-task session隔离）| ag-worker在新session执行 | 任务完成后session关闭；结论写data/<ag>/近期记忆.md | `{session_isolated:true, closed_on_done:true}` | 任务隔离session；上层业务无感 |
| SM-05 | session关闭前记忆下卸 | deep_review任务完成，session即将关闭 | session-budget触发memory-consolidation：LLM提取摘要 | ag-worker执行摘要提取 | 摘要写data/<ag>/近期记忆.md；session关闭 | `{summary_written:true, session_closed:true}` | 摘要提取失败→写告警；session仍关闭（不依赖摘要才能关闭）|
| SM-06 | 新session启动时注入近期记忆 | ag-worker开新session | dispatcher注入data/<ag>/近期记忆.md作为context前言 | ag-worker接收到历史摘要 | 新session可引用历史结论 | `{context_injected:true}` | 近期记忆文件缺失→空context启动；不阻塞 |
| SM-07 | session-budget自身故障 | pm-loop读sessions_list失败 | session-budget无法获取contextTokens | ag-worker继续执行 | 记录监控故障告警；不阻止执行 | `{warning:"SESSION_BUDGET_MONITOR_UNAVAILABLE"}` | 非fail-closed（监控故障不阻止执行）；但告警升级 |
| SM-08 | 阈值可配置验证 | config: contextTokens_threshold=0.8 | session-budget读配置：使用配置阈值而非硬编码 | 无 | 配置变更立即生效；不重启 | `{threshold_applied:0.8}` | 配置缺失→使用默认值；不崩溃 |

---

### FT-COST-CONTROL-001 · 成本可见与超限自动控制（OR-DFX-001）

> **功能概述**：VP/总裁随时可查各 AG 的 Token 用量和成本；超配置上限后系统自动停止新 billable 派发并唤醒 VP——成本可归因、可预警、有闸门，不会出现无限烧钱。
>
> **核心元素**：cost-ledger、vp-console、dispatcher、dashboard
> **接口**：escalate（超cap时）
> **不变量**：INV-2（贵资源成本=O(深度任务数)非O(时间)）
> **OR**：OR-DFX-001 | **管理面控制回路**：CL-1

#### SR-COST-ACCOUNTING · UsageEvent追加记账

> **SR功能**：UsageEvent追加记账：按AG/taskType/billable分类，超cap自动停派发唤醒VP

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| CA-01 | AG完成deep_review，记一次billable | checker PASS，taskType=deep_review | cost-ledger接收UsageEvent{type:SUCCESS, tokens:N, model:opus, billable:true} | UsageEvent追加写data/ops/usage-events.jsonl | dashboard成本更新；日报摘要 | `{UsageEvent:{taskId, tokens:N, cost:X, billable:true}}` | 无异常 |
| CA-02 | AG执行失败，billable=false | invoke返回E1/E2/E3 fail-closed | cost-ledger接收UsageEvent{type:FAILED, billable:false} | UsageEvent追加（含失败标记）| 失败不计费；dashboard无新cost | `{cost:0, billable:false, reason:E1}` | 失败不计费（OR-DFX-001 R-06）|
| CA-03 | 日累计超dailyBudgetCny | 今日累计成本达cap(配置) | cost-ledger触发cap告警→escalate VP；停新billable spawn | dispatcher暂停新派发（costHint=high除非VP批）| vp-console收到告警；dashboard显示成本告警 | `{event:"DAILY_CAP_EXCEEDED", new_billable:"SUSPENDED"}` | MQ-6 SLO：检测→停spawn→唤醒≤1巡检周期 |
| CA-04 | Cursor配额达quotaCritical | 配额使用率达criticalThreshold(配置) | cost-ledger读配额指标→触发escalate | 无 | ISSUE写入；VP唤醒 | `{event:"QUOTA_CRITICAL", quota_used:N%}` | 超配额比超金额更紧迫；P0 ISSUE |
| CA-05 | UsageEvent幂等（重复写入）| 同一taskId的UsageEvent写入两次 | cost-ledger幂等key=taskId：第2次忽略 | usage-events.jsonl不追加重复条目 | 账单无重复；day_cost不双计 | 幂等保护 | 不幂等会导致成本虚报 |
| CA-06 | 空转窗口TOKEN=0验证 | trigger-plane空闲（无wake事件）| session-budget读contextTokens=空闲 | ag-worker无执行 | cost-ledger：0笔新billable UsageEvent | TOKEN=0（INV-2满足）| 空转不计费；贵资源成本=O(任务数)验证 |
| CA-07 | cost-ledger自身故障 | UsageEvent写入时cost-ledger无响应 | dispatcher检测cost-ledger故障 | 执行结果已返回 | UsageEvent写入失败；告警+重试写入队列 | `{event:"COST_LEDGER_UNAVAILABLE"}` | 非fail-closed（不阻塞执行）；告警并重试 |
| CA-08 | 每日成本日报生成 | vp-cerebellum 09:30+巡检触发 | cost-ledger汇总当日UsageEvent（0 LLM）| 无执行 | 日报写data/ops/vp-daily-report-{date}.json；dashboard更新 | `{report:{auto:N%, api:N%, total:N%}}` | 日报生成失败→ISSUE；VP告警 |

---

### FT-VP-ROUTINE-001 · VP 例行工作自动化——异常才人工介入（OR-VP-ROUTINE-001）

> **功能概述**：VP 的日常巡检（成本/健康/进展/问题单）由系统 0-LLM 脚本自动完成并生成日报；只有真正的异常（P0问题/成本超限/stall等）才唤醒 VP——VP 不做日常运维，只做战略决策和异常处理。
>
> **核心元素**：vp-console、dashboard、gov-console、issue-fsm、trigger-plane
> **接口**：escalate `{severity,issueRef,owner}`
> **不变量**：INV-2（VP巡检脚本0-LLM；贵资源仅异常时消耗）
> **OR**：OR-VP-ROUTINE-001 | **管理面控制回路**：CL-1、CL-3

#### SR-VP-DAILY-REPORT · 每日0-LLM巡检报告

> **SR功能**：每日0-LLM巡检报告：五类信号自动采集，异常才唤醒VP，正常不打扰

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| VP-01 | 09:30+触发每日巡检 | cron触发vp-cerebellum巡检脚本 | vp-console读五类信号：成本/AG健康/WO进展/ISSUE/门禁（全0-LLM）| 无AG执行；纯文件IO | 日报写data/ops/vp-daily-report-{date}.json | 日报含：成本/健康/进展/P0 ISSUE/异常摘要 | 日报生成失败→ISSUE；VP唤醒 |
| VP-02 | P0异常触发VP唤醒 | 巡检发现P0 ISSUE | vp-console写升级队列vp-escalation-queue.jsonl | 无LLM调用 | trigger-plane发VP wake哨兵 | VP IDE被唤醒（仅异常时，INV-2）| VP唤醒延迟≤1巡检周期（MQ-1 SLO）|
| VP-03 | 成本超cap触发CL-1回路 | 巡检读UsageEvent：日累计>cap | vp-console触发CL-1：停billable spawn+写ISSUE+唤醒VP | 无新AG执行 | VP收到成本告警；dashboard显示cost_alert | `{event:"CL1_COST_CONTROL", new_billable:"SUSPENDED"}` | cap超限后0笔新billable（MQ-6）|
| VP-04 | stall检测与CL-3回路 | 巡检发现active_wo≥stall_hours无进展 | vp-console触发CL-3：escalate VP+分析stall工单 | 无 | VP收到stall告警；可决策重新调度或cancel | `{event:"CL3_STALL_ESCALATE", stall_wos:[...]}` | 连续stall超配置→P0 ISSUE升总裁 |
| VP-05 | CEO上报回路 | P0 ISSUE升级且VP无法自处理 | vp-console写vp-escalation-queue.jsonl（CEO通道） | 无 | gov-console可见上报条目；不占VP IDE回合 | `{escalation:{target:CEO, severity:P0, issueRef:...}}` | CEO上报不依赖VP IDE回合（INV-2精神）|
| VP-06 | 12:00-14:00休息窗口不唤醒 | 异常发生在12:00-14:00 | vp-console检测当前时间在休息窗口 | 无唤醒 | 异常写队列；14:00后补发 | `{event:"DEFERRED_WAKEUP", reason:"rest_window"}` | 休息窗口内P0异常仍写队列；14:00后立即补发 |
| VP-07 | 正常例行无异常不唤醒VP | 所有巡检项目均正常 | vp-console：无P0/P1 ISSUE，成本正常，WO推进正常 | 无 | 日报写入；无唤醒 | VP不被打扰（INV-2精神）| 正常情况下VP只看日报；不需要手动推工单 |
| VP-08 | 门禁异常检测 | 巡检发现contract-gate FAIL | vp-console读gate-engine状态：FAIL | 无 | ISSUE:GATE_FAIL；VP唤醒（P1）| VP处理门禁异常 | 门禁FAIL是P1；VP唤醒处理 |

---

### FT-GATE-ENGINE-001 · 门禁判定——交付件门禁+流程门禁（OR-SPEC-001）

> **功能概述**（集成评审 C-20260616165142330 W5 扩展：不只交付件有门禁，流程也可能有门禁）：系统提供两类门禁：①**交付件门禁**（role_gate/contract_gate：交付件提交后自动机判，机判PASS才提人工签批）；②**流程门禁**（dispatch-preflight/ipd-gate：工单派发前预检通道健康/类型合法，门径执行前检查前置条件）——两类门禁均 fail-closed，缺签批或前置不满足一律拒绝。
>
> **核心元素**：gate-engine、ipd-gate、ccb、evolution-ledger、spec-registry
> **接口**：gate `{gateId,deliverable,evidence}→PASS/FAIL`
> **不变量**：INV-4（门禁须人控签批）、INV-5（fail-closed，缺签批默认拒）
> **OR**：OR-SPEC-001 | **管理面控制回路**：CL-2/CL-5

#### SR-GATE-DELIVERY · 交付件门禁判定

> **SR功能**：交付件门禁：role_gate机判PASS后才提人工签批，缺签批不放行

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| GD-01 | role_gate机判通过 | `python3 scripts/role_gate.py --gate syseng-delivery-gate-v1` | gate-engine运行role_gate；检查DELIV-ALT-PLANS/DELIV-AR-TRACE/DELIV-CHECKLIST-FILLED等 | 无 | exit_code=0 PASS；ownerLayerOnFail定位具体缺项 | PASS；可提交ipd-gate签批 | 任何FAIL项→gate FAIL；精确定位 |
| GD-02 | CHECKLIST未填写 | 交付件§3.3 CHECKLIST空表格 | gate-engine检查DELIV-CHECKLIST-FILLED：空表→FAIL | 无 | ISSUE：CHECKLIST_NOT_FILLED | FAIL；返回具体缺项章节 | INV-5：缺项fail-closed |
| GD-03 | 交付件含4+1越界内容 | 交付件§2出现"逻辑视图"章节 | gate-engine检查DELIV-NO-4PLUS1：检测到4+1关键词→FAIL | 无 | ISSUE：4PLUS1_BOUNDARY_VIOLATION | FAIL；系统工程师须移除越界内容 | INV-5；属架构师交付件不是系统设计 |
| GD-04 | 撰写∥签批分离检查 | 撰写者自签verdict=PASS | gate-engine检查OUTBOX-VERDICT-NULL：verdict≠null且来自撰写者→FAIL | 无 | ISSUE：SELF_SIGNING_VIOLATION | FAIL（INV-4：AI不可自签批）| 撰写者verdict必须null |
| GD-05 | 正常流程机判+人工签批 | role_gate PASS→提交VP人工签批 | gate-engine：机判PASS（不自签PASS/FAIL）；等人工 | 无 | VP签批→gate记录verdict=PASS + 签字 | PASS；进ipd-gate下一阶段 | 无人工签批→gate=pending；不自动推进 |
| GD-06 | spec-run plan live demo | `python3 scripts/spec-run.py plan` | gate-engine运行spec-run plan；缺script的verifyPolicy必须显式defer/not_applicable | 无 | spec-verify-policy-gate：缺defer/not_applicable→FAIL | PASS（verifyPolicy全合规）/ FAIL（存在hidden skip）| skip≠PASS（互搏定案）|
| GD-07 | contract-gate校验 | `python3 scripts/contract_gate.py` | gate-engine运行contract-gate；检查契约archLayer合法、零违规 | 无 | exit_code=0 PASS；契约层/面合法 | PASS | 违规条目精确定位 |
| GD-08 | gate误拒申诉 | 合规交付件被gate判FAIL（误判）| gate-engine记录申诉；VP人工复核 | 无 | VP确认误判→覆盖gate结果 | PASS（人工覆盖）；审计写 | 误拒可申诉（MQ-3/MQ-4）；误放率=0优先（MQ-4=0）|
| GD-09 | 流程门禁：工单派发前预检 | PO提交taskType=unknown_type的工单 | gate-engine（dispatch-preflight）：taskType不在registry→fail-closed | 无dispatch | ISSUE：UNKNOWN_TASK_TYPE | 流程级gate fail-closed | 流程gate与交付件gate同等地位 |
| GD-10 | 流程门禁：门径前置条件检查 | VP提交TR1 gate但role_gate未完成 | ipd-gate检查前置：role_gate=PASS？→否则fail-closed | 无 | 返回前置未满足详情 | 门径FAIL；前置条件明确 | 门径有序性由gate保证，不靠人记住 |

---

### FT-EVOL-HUMAN-001 · AG 能力演进——人控审批 + 满足规范可自动生效（OR-EVOL-001/CAP-001）

> **功能概述**（集成评审 C-20260616165359625 W6：只有人审批这一条路么？满足一定规范是否能自动生效加事后审计）：系统支持**两条演进路径**：①**人工审批路径**（默认）：VP/CEO 显式 approve 后才 apply；②**规范自动生效路径**（可配置）：提案满足所有前置规范检查（spec-run全PASS + 无DEBT-risk字段）时，系统自动 apply 并即时写入事后审计记录，VP 异步复核。路径①是高风险演进（如路由规则/权限矩阵变更），路径②适用于低风险标准化演进（如能力等级更新/SKILL添加）。
>
> **核心元素**：evolution-ledger、ccb、capability-matrix、runtime-profile
> **接口**：evolve（人控apply）
> **不变量**：INV-4（AI提案不自升级，apply须VP/CEO）
> **OR**：OR-EVOL-001、OR-CAP-001 | **管理面控制回路**：CL-4、CL-5

#### SR-EVOL-PROPOSE · 演进提案提交与审批

> **SR功能**：演进提案提交与审批：AI提方案，VP/CCB批准后才apply写回配置

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| EP-01 | AG提交演进提案 | evolution-proposal JSON：{proposalId, type:skill_upgrade, ag:ag-x, spec:...} | evolution-ledger接收提案；状态=pending_review | 无apply动作 | dashboard显示pending提案；VP可查看 | `{proposalId, status:pending_review}` | AI提交提案≠自动生效（INV-4）|
| EP-02 | spec-run plan验证（OR-SPEC-001）| `python3 scripts/spec-run.py plan` | gate-engine运行spec-run plan；检查verifyPolicy | 无 | verifyPolicy缺script显示defer；无hidden skip | PASS（可提VP审批）/ FAIL（存在skip）| skip≠PASS；改进计划须可执行 |
| EP-03 | VP批准apply | VP经vp-console审批`{proposalId, verdict:APPROVED, approver:vp}` | evolution-ledger：verdict=APPROVED→CCB apply | capability-matrix.json版本升级；runtime-profile更新（若适用）| 审计写changelog；dashboard显示能力等级更新 | `{proposalId, status:applied, effective_at:now}` | apply须人工签批（INV-4）；无签批fail-closed |
| EP-04 | VP拒绝（held_until）| VP认为时机未到→`{verdict:HELD, held_until:"2026-07-01"}` | evolution-ledger：状态=held；held_until字段写入 | 无apply | dashboard显示held状态 | `{proposalId, status:held, held_until:"2026-07-01"}` | held期间不可apply（INV-4）|
| EP-05 | apply过程中失败（回滚）| apply写回capability-matrix时IO错误 | evolution-ledger检测apply失败→自动回滚至pre-apply版本 | capability-matrix回退 | 审计写回滚原因；ISSUE：APPLY_FAILED | `{proposalId, status:rollback}` | apply失败不留半生效（INV-4原则）|
| EP-06 | 无签批尝试自动apply | 脚本直接调apply接口（绕过人工）| evolution-ledger检测approver=null→INV-4拒绝 | 无apply | ISSUE：UNAUTHORIZED_APPLY | `{error:"APPLY_REQUIRES_HUMAN_APPROVAL"}` | INV-4核心：AI提案不自升级 |
| EP-07 | 团建后L0→L1认证（OR-CAP-001）| 团建meanScore≥threshold(配置)，VP提演进提案 | evolution-ledger记录L0→L1提案；走正常审批流程 | capability-matrix从L0→L1（apply后）| changelog可追溯；dashboard显示L1 | `{ag:ag-x, level:L1, effective_at:T}` | 认证须经CCB apply（INV-4）；不自动晋级 |
| EP-08 | 演进changelog可审计 | 任何apply后 | evolution-ledger写changelog:{proposalId, type, before, after, approver, ts} | git版本化（INV-3）| 总裁/VP可查审计历史 | changelog可追溯；可diff | 手改changelog→git检测（INV-3）|
| EP-09 | 低风险演进自动生效 | 提案满足：spec-run全PASS + risk_level=low + 无DEBT-risk字段 | evolution-ledger自动apply + 写事后审计log | capability-matrix/SKILL自动更新 | 审计log含auto_applied_at + spec_run_result | 低风险演进立即生效；VP异步看到changelog | 不满足条件→降级走人工审批路径（INV-4兜底）|
| EP-10 | VP异步复核自动生效的演进 | VP定期（如每日）查看 auto_applied 条目 | evolution-ledger提供auto_applied列表；VP可撤销 | 撤销后回滚（同EP-05 rollback流程）| 审计可查VP是否复核 | VP能事后撤销低风险演进 | 撤销须经gate（INV-4延伸：apply可逆但不可逃避审计）|

---

### FT-TASK-EXECUTE-001 · AG 按工单执行任务并提交交付件（OR-TB-001/MKT-001）

> **功能概述**：AG 收到工单后执行任务（团建benchmark/市场洞察/日常打卡/深审等），把结果写入 outbox 提交——每种任务有固定输出路径，checker 自动验收，新增 AG 无需改代码。
>
> **核心元素**：ag-worker、deliverable-store、runtime-adapter、file-bridge
> **接口**：invoke（接收任务）、outbox（产出交付）
> **OR**：OR-TB-001、OR-MKT-001 | **UC**：UC-2、UC-3

#### SR-TASK-NORMAL · 任务正常执行产出

> **SR功能**：AG收到工单按taskType执行，写outbox到固定路径，checker自动验收

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| TN-01 | AG收到工单，开始执行 | file-bridge写inbox/{taskId}.json | ag-worker（IDE会话或headless）读inbox | ag-worker执行任务（深审/打卡/市场洞察等）| 无（执行中不verify）| 执行开始；处于in_progress | 收到interrupt信号→安全停止 |
| TN-02 | AG完成任务写outbox | ag-worker写outbox/{taskId}.json `{route,startedAt,finishedAt,content,receipt}` | 无控制面干预（ag-worker直接写）| file-bridge检测outbox写入 | checker.verify触发；PASS→绿点 | outbox写入成功 | 字段不完整→checker FAIL（SR-VERIFY-PARTIAL）|
| TN-03 | IDE会话产出deep_review交付 | ag-worker执行深审，写outbox `{route=cursor-ide, receipt=ide-session-id}` | 无 | deliverable-store存档 | checker验真（SR-VERIFY-NORMAL）；ping AND outbox.done PASS | 深审完成；绿点+billable | headless无法产出cursor-ide路由（DEBT-02）|
| TN-04 | 市场洞察交付（Gemini通道）| 陈方无（Gemini IDE）执行市场洞察 | route-selector匹配gemini-ide profile | ag-worker写outbox `{route=gemini-ide, content=insights}` | checker验真：gemini-ide在OR-MKT-001 registry白名单 | 市场洞察PASS；insight.md ≥3条 | Gemini不可达（E4 WSL访问Google失败）→skip标记+登记非PASS |
| TN-05 | 人格前言加载 | dispatcher在invoke中携带personaRef | ag-worker启动时读runtime-profile加载人格前言 | 执行任务（含人格上下文）| 无 | ag-worker行为符合人格约定 | 人格文件缺失→ag-worker以默认上下文执行；告警 |
| TN-06 | 任务产出固定路径 | WO指定deliverablePath | ag-worker按指定路径写交付件 | deliverable-store检测固定路径写入 | artifactOk校验路径存在且非空 | 交付件在约定路径 | 路径不存在→artifactOk=false；checker FAIL |
| TN-07 | 团建benchmark Observe步 | AG-X收到TB-001 Observe任务 | dispatcher批量派发（SR-DISPATCH-BATCH）| ag-worker执行benchmark；写outbox+score字段 | checker验真；roster.score更新 | AG-X score写入；roster更新 | E1超时→重试；超maxAttempts→fail-closed，billable=false |
| TN-08 | 新AG零脚本适配 | 新AG ag-new加入WO DAG | 无脚本改动（只改WO DAG members + roster）| ag-worker读inbox正常执行 | checker按taskType验真（不依赖memberId）| ag-new正常完成任务；checker PASS | 新AG outbox不合规→checker FAIL（同其他AG）|

---

### FT-ISSUE-FSM-001 · 问题单分级闭环（OR-ISSUE-001）

> **W7 Issue来源扩展**（C-20260617100133365：为什么只能AG发现问题）：Issue来源是多样的：  
> ①**AG自动发现**：checker FAIL/gate FAIL/cost超限/stall检测/合规扫描  
> ②**人类发现**：总裁/VP通过看板/IM通道/集成评审直接写Issue  
> ③**系统自动触发**：监控脚本/cron探针/外部告警接入  
> ④**集成评审转换**：评审意见 BLOCK→自动转Issue（review→issue pipeline）  
> 下面SR-ISSUE-CREATE已扩展覆盖所有来源。

> **功能概述**：AG 发现问题写 ISSUE，系统按严重度自动分诊——P0 立即唤醒 VP、P1 自动派修复工单、关闭须 QA 验收——问题从发现到关闭形成闭环，总裁/VP 可在看板上跟踪，不靠人工口头追踪。
>
> **核心元素**：issue-fsm、vp-console、gov-console、dispatcher
> **接口**：escalate `{severity,issueRef,owner}`
> **OR**：OR-ISSUE-001 | **UC**：UC-4 | **管理面控制回路**：CL-3

#### SR-ISSUE-CREATE · 问题单创建与分级

> **SR功能**：问题单创建分级：P0即时唤醒VP，P1/P2/P3自动分诊，关闭须QA验收

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| IC-01 | AG发现bug写P0 ISSUE | `data/issues/ISSUE-{date}-001.json`，severity=P0，必有assignee | issue-fsm接收：severity=P0→触发escalate VP | 无 | vp-console检测P0 ISSUE→trigger-plane发VP wake | VP被唤醒；ISSUE.status=triage | P0无assignee→gate FAIL；ISSUE不合规拒收 |
| IC-02 | P1 ISSUE自动分诊派发 | severity=P1，component=checker | issue-fsm：P1→dispatcher自动派发修复WO（dependsOn=ISSUE-ID）| dispatcher dispatch修复WO | 修复WO.dependsOn=Issue-ID（追溯）| ISSUE.status=in_fix；WO创建 | 无assignee→ISSUE拒收 |
| IC-03 | Issue关闭须QA verify PASS | 修复WO done，QA verify | issue-fsm：WO done→等QA verify | QA执行验证 | checker验真QA outbox PASS | ISSUE.status=closed | QA verify FAIL→ISSUE保持in_fix；不自动closed |
| IC-04 | P0/P1须有CCB知晓记录 | P0 ISSUE关闭时 | issue-fsm检查ccb_notified字段：必须有CCB知晓记录 | 无 | 无CCB记录→ISSUE不能closed | `{error:"CCB_NOTIFICATION_REQUIRED"}` | INV-4：重大问题须CCB知晓 |
| IC-05 | Issue状态机违法转换 | 尝试从closed→in_fix（重新打开）| issue-fsm：closed→in_fix不在状态机中 | 无 | `{error:"INVALID_STATE_TRANSITION"}` | 转换被拒 | 须重建新ISSUE；不复活已关闭 |
| IC-06 | 修复WO必须dependsOn Issue | 修复WO无dependsOn字段 | wo-dag校验：修复类WO须有dependsOn=Issue-ID | 无 | gate FAIL：WO_MISSING_ISSUE_REF | WO被拒；须补dependsOn | 追溯是强制要求（INV-3精神）|
| IC-07 | P2/P3 Issue自动路由 | severity=P2，component=dashboard | issue-fsm：P2→VP不唤醒；自动派修复WO（低优先级队列）| dispatcher低优先级派发 | 修复WO创建；dashboard显示P2 ISSUE | ISSUE.status=in_fix（自动）| P2/P3不唤醒VP；自动处理 |
| IC-08 | ISSUE数量超告警阈值 | 连续N个P1 ISSUE未closed（N=配置）| issue-fsm：P1积压超阈值→升级为P0告警 | 无 | vp-console收到积压告警；trigger-plane发VP wake | VP收到ISSUE积压告警 | 积压ISSUE是系统健康信号 |

---

### FT-REVIEW-ROUND-001 · 集成评审轮次——BLOCK 必须修复（UC-3）

> **功能概述**：设计稿/交付件提交后经 SR（架构师）和 AR（系统工程师）多轮会签——BLOCK 必须修复才能进入下一轮，WARN 须书面答复，超最大轮次升 VP 裁决——评审过程有记录，不靠口头确认。
>
> **核心元素**：gate-engine、deliverable-store、dispatcher、checker
> **OR**：UC-3 | **接口**：gate

#### SR-REVIEW-SR-ROUND · SR评审（架构师会签）

> **SR功能**：集成评审轮次：BLOCK必须修复，WARN须书面答复，超轮次升VP裁决

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| RV-01 | 设计稿提交SR评审 | `{reviewId, deliverable:VC-V1-架构设计.md, reviewer:ag-chenfangzhu}` | gate-engine创建评审轮次：Round 1，状态=in_review | dispatcher派发SR评审任务给架构师 | 架构师评审，写review outbox：{PASS/BLOCK, comments[]} | `{reviewId, round:1, status:in_review}` | 无reviewee→不创建评审 |
| RV-02 | Round 1 BLOCK，作者补稿 | 架构师返回BLOCK，含BLOCK条目 | gate-engine记录Round 1=BLOCK；通知作者补稿 | 作者修改交付件 | 修改版本入deliverable-store | `{round:1, verdict:BLOCK, items:[...]}` | BLOCK须修复；不能忽略 |
| RV-03 | Round 2通过 | 作者补稿，重提Round 2 | gate-engine检查：BLOCK条目已解决→Round 2=PASS | 无 | 架构师签批Round 2=PASS | `{round:2, verdict:PASS, signed_by:ag-chenfangzhu}` | PASS须签批（INV-4）|
| RV-04 | WARN条目书面答复 | Round 1含WARN（非BLOCK）| gate-engine：WARN须书面答复（不强制修改）| 作者写answer.md | 答复入deliverable-store；评审人确认 | `{warn_items:[{id:W1, answer_ref:answer.md}]}` | WARN不阻塞，但须有书面答复 |
| RV-05 | 超最大轮次升级VP | Round 2仍BLOCK→Round 3 | gate-engine：超max_rounds(配置)→升级VP裁决 | 无 | vp-console收到升级；VP决策 | `{event:"REVIEW_ESCALATED_TO_VP", round:3}` | 超轮次不无限循环；VP终裁 |
| RV-06 | 撰写∥签批分离 | 撰写者自签PASS | gate-engine检测：reviewer==author→拒绝（INV-4）| 无 | ISSUE：SELF_REVIEW_VIOLATION | 自签被拒 | INV-4：不可自签批 |
| RV-07 | AR评审（系统工程师会签）| AR列表提交陈方思会签 | gate-engine派AR评审任务给陈方思 | 陈方思审AR边界/追溯/接口 | 陈方思签批PASS/BLOCK | `{ar_review:PASS, signed_by:ag-chenfangsi}` | 同SR评审流程 |
| RV-08 | 评审轮次审计可追溯 | 任意评审轮次结束 | gate-engine写评审记录：{round,verdict,items,reviewer,ts} | reviews/目录存档 | 历史评审可查；INV-3版本化 | 评审历史可追溯 | 手改评审记录→git检测 |

---

### FT-TRIGGER-WAKE-001 · AG 按需唤醒——空闲零 Token（OR-RUNTIME-002）

> **功能概述**：AG（含 VP 的 IDE 会话和 陈方柱的深审会话）只在真正有任务到来时被激活，空闲时 Token 消耗为零——这是"贵资源成本=O(任务数)不是O(时间)"铁律的运行时保证，OR-RUNTIME-002 明确要求从 stop-hook 迁移至事件门控。
>
> **核心元素**：trigger-plane、daemon-comms、file-bridge、ag-worker
> **接口**：wake（事件才唤醒）
> **不变量**：INV-2（贵资源事件门控；空闲0token）
> **OR**：OR-RUNTIME-002 | **DEBT**：DEBT-01（唤醒信任根）

#### SR-WAKE-NORMAL · 正常事件门控唤醒

> **SR功能**：事件门控唤醒：有任务才emit哨兵激活IDE会话，空闲Token=0

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| WN-01 | 新工单写入inbox，触发wake | file-bridge写inbox/{taskId}.json | trigger-plane检测新条目→emit哨兵AGENT_LOOP_WAKE_{ag}（仅此刻，INV-2）| ag-worker IDE会话收到notify_on_output匹配 | wake日志写data/ops/ | ag-worker被唤醒；开始读inbox | 未收到任务→0-token等待；不空转 |
| WN-02 | 哨兵正则隔离（不同AG不串扰）| 同时有VP任务和陈方柱任务入队 | trigger-plane为VP emit AGENT_LOOP_WAKE_vp；为陈方柱emit AGENT_LOOP_WAKE_chenfangzhu | 两个IDE会话各自被对应哨兵唤醒 | 两个ag-worker独立执行；无交叉 | VP和陈方柱各自被唤醒 | 哨兵正则严格匹配；DEBT-01串扰场景覆盖 |
| WN-03 | 空闲期间不唤醒（INV-2）| 无新inbox条目；无wake事件 | trigger-plane 0-token轮询：无新条目→不emit哨兵 | ag-worker IDE会话静默 | TOKEN=0（空闲）；INV-2满足 | 无唤醒；无TOKEN消耗 | 固定/loop空转被明确禁止（INV-2）|
| WN-04 | wake replay：漏唤醒场景（DEBT-01）| 写入工单后trigger-plane漏emit哨兵 | trigger-plane重试预算内补发；超maxWakeAttempts→标E3 | 补发后ag-worker被唤醒；产真实outbox | checker验真；PASS | 最终唤醒并产真实outbox | 超maxAttempts仍未唤醒→标E3、不写任何完成、不亮绿（wake-replay-gate）|
| WN-05 | wake replay：重复唤醒场景（DEBT-01）| 同taskId连发2次哨兵 | trigger-plane幂等：同taskId至多1次激活 | ag-worker至多执行1份outbox | checker以taskId幂等：只接受1份 | UsageEvent只计1次（无重复计费）| 幂等是DEBT-01的缓解手段 |
| WN-06 | systemd守护抗会话抖动 | ag-worker IDE会话崩溃 | daemon-comms：systemd Restart=always；恢复trigger-plane进程 | file-bridge queue保留未消费条目 | 恢复后trigger-plane重新轮询未消费条目 | trigger-plane自愈；未消费任务不丢 | 会话抖动不丢任务；systemd兜底 |
| WN-07 | VP唤醒（小脑写wake） | vp-wake-store emit_loop_sentinel追尾vp-loop-sentinel.jsonl | vp-loop-bridge.py 0-token轮询检测到新哨兵行→emit AGENT_LOOP_WAKE_vp | VP IDE会话被唤醒 | VP读取escalate/异常信息 | VP被唤醒；仅异常时 | 无新哨兵行→0-token等待；不空转（INV-2）|
| WN-08 | 合并守护（OR-RUNTIME-002目标）| 两套watcher（VP+陈方柱）合并为一守护进程 | daemon-comms管理单一守护；两套哨兵互不串扰 | 两个IDE会话各自被正确唤醒 | 运维：一个systemd unit | 运维成本减半；功能不变 | 哨兵正则隔离保证无串扰 |

---

### FT-RUNTIME-ROUTE-001 · AG 运行时按能力路由（OR-RUNTIME-001）

> **功能概述**：系统按 AG 的能力描述符（而非硬编码"deep=IDE"）选择合适的运行通道——opus 深审自动路由到 IDE 会话，日常任务路由到低成本 headless；更换模型供应商时上层业务无感知，这是 OR-RUNTIME-001 的核心需求。
>
> **核心元素**：route-selector、runtime-adapter、runtime-profile（L4控制面）、runtime-providers
> **接口**：capabilities → invoke
> **不变量**：INV-2（按能力路由；不内联实现假设）
> **变化轴**：A1（模型供应商/运行通道可替换）
> **OR**：OR-RUNTIME-001

#### SR-ROUTE-CAPABILITY · 按能力描述符路由

> **SR功能**：按能力描述符路由：读capabilities()按字段选通道，不硬编码"deep=IDE"

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| RC-01 | deep_review任务路由至IDE-opus | `{taskType=deep_review, model=opus}` | route-selector查capabilities()：`{profiles:[cursor-ide], constraints:[opus-only-ide-gui], leaks:[L5-LEAK-1]}`；匹配cursor-ide | runtime-adapter.invoke入队cursor-ide通道 | trigger-plane为cursor-ide session发wake | deep任务进IDE会话 | API直接调opus→能力描述符返回不可达（INV-2；D1决策）|
| RC-02 | routine任务路由至headless-grok | `{taskType=daily_checkin, model=grok}` | route-selector查capabilities()：grok在routine profiles；匹配headless-grok | runtime-adapter.invoke入队headless CLI | 无IDE唤醒；headless直接执行 | routine任务并发headless（接近免费）| headless不支持的taskType→路由至IDE；或fail-closed |
| RC-03 | 按能力描述符编程（非硬编码）| route-selector收到任务 | route-selector读descriptor字段：`leaks:[L5-LEAK-1]`说明"opus仅IDE"→上层按描述符选路由（不hardcode"deep→IDE"）| 路由决策基于descriptor；未内联实现 | 描述符变更自动生效；无需改代码 | 路由可替换（A1）| 描述符字段缺失→保守降级；不猜测 |
| RC-04 | 替换模型供应商（A1可替换）| 从OpenClaw切换至新供应商 | runtime-adapter：新供应商Adapter实现invoke/capabilities接口；route-selector无需修改 | 新供应商runtime-providers执行invoke | 上层（dispatcher/wo-dag）无感知 | 供应商替换透明；A1实现 | 新Adapter不实现invoke/capabilities→L5接口护栏告警 |
| RC-05 | L5-LEAK-1受控泄漏 | opus-only-ide-gui约束 | runtime-adapter在capabilities()返回`leaks:[L5-LEAK-1]`显式声明 | 上层按leaks字段调整行为（非硬编码）| leaks字段版本化；可审计 | 约束承载在描述符；不戳穿L5边界 | 未声明leaks的约束→DEBT-05；须补描述符 |
| RC-06 | 能力描述符字段阈值告警（DEBT-12）| descriptor字段数超阈值（如>10个字段）| l5-interface-guard脚本检测字段数 | 无 | 超阈值→告警；须CCB评审是否新增必要 | `{warning:"DESCRIPTOR_FIELD_COUNT_EXCEEDED"}` | 字段膨胀是影子接口（DEBT-12缓解）|
| RC-07 | 多profileId分身路由 | 同一人格（ag-chenfangzhu）指定不同运行时 | route-selector读runtime-profile：不同profileId=cursor-ide-opus/headless-grok | 不同任务路由至不同运行时 | 人格一致性：两路均加载同一persona前言；单一outbox署名 | 分身路由实现（OR-RUNTIME-001目标）| profileId不在registry→fail-closed |
| RC-08 | Gemini IDE通道路由（陈方无）| `{taskType=market_insight, channel=gemini-ide}` | route-selector读capabilities()：gemini-ide在market_insight profile | runtime-adapter.invoke入队Gemini通道；Windows本机pywinauto桥 | 陈方无Gemini IDE会话执行；/process-inbox | 市场洞察任务Gemini执行 | Gemini通道E4（WSL访问Google失败）→skip+登记非PASS |

---

### FT-CROSS-HOST-001 · 跨机/外网 AG 安全接入协作（UC-8）

> **功能概述**：另一台机器或外网的 AG 可安全接入本 vcompany 参与工作——经认证后仍只能被 PO 通过正常派发路径使用，跨机的 outbox 照样经 checker 验真，成本按节点归因——跨机不破坏任何编排纪律和可信完成标准。
>
> **核心元素**：cross-host-gateway、identity-trust、dispatcher、checker、cost-ledger
> **接口**：host-join、invoke、verify
> **不变量**：INV-1（跨机不破单一派发）、INV-3（跨机outbox照样验真）、INV-5（未认证接入拒）
> **UC**：UC-8 | **变化轴**：A10

#### SR-CROSSHOST-JOIN · 远程 AG 接入认证

> **SR功能**：跨机接入认证：TLS+凭证+信任域三层校验，任一失败立即拒绝

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| JOIN-01 | 正常接入，凭证有效 | `{identity_credential:"valid-cert", capability_declaration:["task-execute"], trust_domain:"partner-A"}` | cross-host-gateway转发至identity-trust | identity-trust校验凭证，信任域partner-A已注册 | dispatcher注册远程节点；能力声明入库 | `{status:"JOINED", nodeId:"remote-1"}` | 无异常 |
| JOIN-02 | 凭证无效（伪造证书）| `{identity_credential:"forged-cert", ...}` | cross-host-gateway转发，identity-trust校验失败 | 无节点注册 | 无 | `{error:"INVALID_CREDENTIAL", code:401}` | INV-5：未认证接入一律拒 |
| JOIN-03 | 凭证过期 | `{identity_credential:"expired-cert", ...}` | identity-trust检测证书过期 | 无 | 无 | `{error:"CREDENTIAL_EXPIRED", code:401}` | INV-5 fail-closed |
| JOIN-04 | 信任域不在白名单 | `{trust_domain:"unknown-org", ...}` | identity-trust查信任域白名单，未找到 | 无 | 无 | `{error:"TRUST_DOMAIN_NOT_AUTHORIZED", code:403}` | INV-5 fail-closed |
| JOIN-05 | 能力声明包含越权能力（如"moderator"）| `{capability_declaration:["task-execute","moderator"]}` | identity-trust校验：moderator超出权限范围 | 无 | 无 | `{error:"CAPABILITY_EXCEEDS_TRUST_LEVEL", code:403}` | INV-1+INV-5：越权声明拒绝 |
| JOIN-06 | 重复接入（nodeId已注册）| 同一远程节点再次发host-join | identity-trust检测nodeId重复 | 幂等返回已有注册信息 | 无 | `{status:"ALREADY_JOINED", nodeId:"remote-1"}` | 幂等保护 |
| JOIN-07 | TLS握手失败 | 远程节点无法建立TLS连接 | cross-host-gateway拒绝未加密连接 | 无 | 无 | `{error:"TLS_HANDSHAKE_FAILED", code:400}` | INV-5：传输层fail-closed |
| JOIN-08 | identity-trust自身故障 | 正常接入请求，identity-trust无响应 | cross-host-gateway等待identity-trust超时 | 无节点注册 | 无 | `{error:"IDENTITY_TRUST_UNAVAILABLE", code:503}` | INV-5 fail-closed：认证服务不可用不降级放行 |
| JOIN-09 | 接入后心跳超时（节点离线）| 节点接入后心跳停止 | identity-trust检测心跳超时，撤销节点授权 | dispatcher从授权节点列表移除 | 记录节点离线事件 | `{event:"NODE_EVICTED", reason:"HEARTBEAT_TIMEOUT"}` | fail-closed：离线节点不可派发 |
| JOIN-10 | 能力声明为空 | `{capability_declaration:[]}` | identity-trust校验：能力声明不可为空 | 无 | 无 | `{error:"EMPTY_CAPABILITY_DECLARATION", code:422}` | fail-closed |

#### SR-CROSSHOST-DISPATCH · 跨机任务派发（INV-1不破）

> **SR功能**：跨机任务派发：仍只能由PO经dispatcher派发，跨机不破单一派发纪律

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| DISP-01 | 正常跨机派发，目标节点已认证 | `{taskId:"t1", speakerRef:"remote-ag-1", target_node:"remote-1"}` | dispatcher查授权节点，remote-1有效；cross-host-gateway转发invoke | 远程ag-worker执行，结果回传 | checker验证回传结果签名 | `{taskId:"t1", verified:true}` | 无异常 |
| DISP-02 | 目标节点未经认证 | `{target_node:"unauth-node"}` | dispatcher查授权节点：unauth-node不在列表 | 无invoke发出 | 无 | `{error:"TARGET_NODE_NOT_AUTHORIZED", code:403}` | INV-5 fail-closed |
| DISP-03 | 远程AG尝试绕过dispatcher横向调用 | remote-ag-1直接向remote-ag-2发invoke | cross-host-gateway检测invoke来源为AG非dispatcher | 拒绝转发 | 无 | `{error:"LATERAL_INVOKE_BLOCKED", code:403}` | INV-1：跨机亦不破单一派发 |
| DISP-04 | invoke携带的能力不匹配 | speakerRef要求能力，remote-1未声明 | dispatcher校验能力匹配失败 | 无 | 无 | `{error:"CAPABILITY_MISMATCH", code:422}` | fail-closed |
| DISP-05 | cross-host-gateway传输失败 | invoke在传输中网络断开 | cross-host-gateway检测连接断开，重试N次后失败 | 无执行 | 无 | `{error:"GATEWAY_TRANSPORT_FAILURE", code:503}` | fail-closed：不伪造完成 |
| DISP-06 | 远程节点在任务执行中被撤销授权 | invoke已发出，identity-trust撤销该节点 | cross-host-gateway收到撤销通知，向dispatcher发取消信号 | 远程ag-worker被强制中断 | checker记录任务中断 | `{event:"TASK_CANCELLED_NODE_REVOKED"}` | fail-closed：撤销即中断 |
| DISP-07 | 任务结果回传延迟超时 | invoke成功，但回传超timeout | dispatcher检测回传超时 | 无结果可用 | checker记录超时 | `{error:"INVOKE_RESULT_TIMEOUT", code:504}` | fail-closed：超时不视为成功 |
| DISP-08 | 跨机invoke幂等检查 | 同一taskId的invoke发送两次 | cross-host-gateway幂等校验，第二次返回已有状态 | 只执行一次 | checker验证仅一份结果 | `{taskId:"t1", idempotent:true}` | 幂等保护，防重复执行 |
| DISP-09 | 跨机invoke同步trigger-plane（INV-2跨机验证）| 跨机invoke触发本地trigger-plane | trigger-plane为远程任务分配配额 | 远程ag-worker获得激活令牌 | 无 | `{trigger_token_issued:true}` | INV-2跨机亦受门控 |
| DISP-10 | 跨机派发结果含敏感数据检测 | 远程ag-worker返回含本地敏感标记内容 | cross-host-gateway内容过滤扫描 | 过滤命中，结果被脱敏 | checker记录内容过滤事件 | `{result:"[REDACTED]", event:"SENSITIVE_DATA_FILTERED"}` | 安全fail-closed |

#### SR-CROSSHOST-VERIFY · 跨机 outbox 验真（INV-3防假绿）

> **SR功能**：跨机outbox验真：签名+哈希+时间戳三重校验，跨机假绿同样被拒

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| VERIFY-01 | 正常验真，签名与哈希均匹配 | `{outboxId:"ob1", signature:"valid-sig", payload_hash:"abc123"}` | cross-host-gateway转发verify至checker | 无 | checker验签通过，哈希匹配 | `{outboxId:"ob1", verified:true}` | 无异常 |
| VERIFY-02 | 签名无效（跨机伪造结果）| `{signature:"forged-sig"}` | checker验签失败 | 无 | 结果被拒绝 | `{error:"SIGNATURE_INVALID"}` | INV-3：跨机outbox验真，防假绿 |
| VERIFY-03 | 哈希不匹配（内容被篡改）| `{signature:"valid-sig", payload_hash:"tampered-hash"}` | checker验签通过，但哈希校验失败 | 无 | 结果被拒绝 | `{error:"PAYLOAD_HASH_MISMATCH"}` | INV-3 fail-closed |
| VERIFY-04 | 签名过期 | `{signature:"expired-sig", timestamp:"2000-01-01"}` | checker检测签名时间戳超有效窗口 | 无 | 结果被拒绝 | `{error:"SIGNATURE_EXPIRED"}` | INV-3+INV-5 fail-closed |
| VERIFY-05 | outboxId不存在（幽灵outbox）| `{outboxId:"ghost-ob"}` | checker查outbox注册表，未找到 | 无 | 结果被拒绝 | `{error:"OUTBOX_NOT_FOUND", code:404}` | fail-closed |
| VERIFY-06 | 同一outboxId重复提交verify（重放攻击）| 同一outboxId第二次verify | checker幂等检查：已验证 | 无 | 无 | `{idempotent:true, verified:true}` | 幂等保护，防重放 |
| VERIFY-07 | checker自身故障 | 正常verify请求，checker无响应 | dispatcher等待checker超时 | 无结果被接受 | 无 | `{error:"CHECKER_UNAVAILABLE", code:503}` | INV-3 fail-closed：验真服务不可用不降级放行 |
| VERIFY-08 | 批量outbox验真中部分失败 | 一批10个outbox，3个签名无效 | checker逐一验真 | 7个通过，3个拒绝 | 3个失败记录告警 | `{verified:7, rejected:3}` | fail-closed：失败条目单独处理 |
| VERIFY-09 | 跨机outbox含机密标记 | verify通过，但内容被标为机密 | checker验真后触发内容分级检查 | 无 | identity-trust校验接收方权限 | 若无权限：`{error:"CONTENT_CLASSIFICATION_DENIED"}` | 安全fail-closed |
| VERIFY-10 | verify完成后outbox状态更新 | ob1验真通过 | dispatcher接受结果，outbox状态→CONSUMED | cross-host-gateway通知远程节点 | checker记录CONSUMED | `{outboxId:"ob1", status:"CONSUMED"}` | 防止outbox被二次消费 |

#### SR-CROSSHOST-UNREACHABLE · 远程节点不可达 fail-closed

> **SR功能**：远程节点不可达：fail-closed不伪造完成，等恢复或人工介入

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| UNREACH-01 | 远程节点完全离线 | invoke发出，TCP连接被拒 | cross-host-gateway立即收到连接拒绝 | 无执行 | cost-ledger不计费 | `{error:"NODE_UNREACHABLE", reason:"CONNECTION_REFUSED"}` | INV-5 fail-closed，不伪造完成 |
| UNREACH-02 | 远程节点响应超时 | invoke发出，等待超timeout | cross-host-gateway重试N次后放弃 | 无 | cost-ledger记录ATTEMPT（不记SUCCESS）| `{error:"NODE_TIMEOUT", retries:N}` | fail-closed：超时不等于完成 |
| UNREACH-03 | 远程节点返回5xx错误 | invoke到达，远程节点返回503 | cross-host-gateway解析响应，识别5xx | 无有效执行 | 无 | `{error:"REMOTE_NODE_ERROR", http_status:503}` | fail-closed，任务标FAILED |
| UNREACH-04 | 网络分区（丢包率过高）| invoke发出，网络丢包80% | cross-host-gateway检测丢包，链路降级 | 无有效执行 | cost-ledger不计费 | `{error:"NETWORK_PARTITION_DETECTED"}` | fail-closed：降级不发送 |
| UNREACH-05 | 远程节点在任务执行中途断线 | invoke成功，结果回传时断线 | cross-host-gateway回传通道中断 | 执行结果丢失 | checker未收到结果，标INCOMPLETE | `{event:"PARTIAL_RESULT_LOST", status:"INCOMPLETE"}` | fail-closed：不伪造完成 |
| UNREACH-06 | 不可达时的幂等重试 | 超时后上层重试，发送相同taskId | cross-host-gateway幂等检查，taskId已存在且状态FAILED | 无新执行 | 无 | `{taskId:"t1", idempotent:true, status:"FAILED"}` | 幂等保护，防重复执行 |
| UNREACH-07 | 降级策略：路由至备用节点 | invoke目标remote-1不可达，存在备用节点remote-1b | dispatcher查备用节点列表，remote-1b已认证 | cross-host-gateway转发至remote-1b | checker验真remote-1b结果 | `{taskId:"t1", executed_on:"remote-1b"}` | 降级执行，不伪造原节点完成 |
| UNREACH-08 | 所有备用节点均不可达 | remote-1和remote-1b均不可达 | dispatcher无可用节点，任务进入PENDING_MANUAL | 无执行 | cost-ledger记录PENDING | `{event:"ALL_NODES_UNREACHABLE", status:"PENDING_MANUAL"}` | fail-closed：等待人工介入，不伪造 |
| UNREACH-09 | 不计费场景 | 任务FAILED，无结果 | dispatcher通知cost-ledger任务失败 | 无 | cost-ledger记录UsageEvent{cost:0, status:FAILED} | `{cost:0, status:"FAILED"}` | 不可达不计费 |
| UNREACH-10 | 心跳超时触发撤销 | 心跳停止，identity-trust撤销授权 | dispatcher收到撤销通知，取消所有pending invoke | 所有pending任务标CANCELLED | cost-ledger记录取消 | `{event:"ALL_PENDING_TASKS_CANCELLED"}` | INV-5：撤销即取消 |

#### SR-CROSSHOST-LATERAL · 跨机 AG 横向调用被拒（INV-1）

> **SR功能**：跨机横向调用拦截：远程AG尝试横向调用立即被gateway拒绝，同样受INV-1约束

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| LAT-01 | 跨机remote-ag-A直接调用remote-ag-B | `{invoke, caller:"remote-ag-A", target:"remote-ag-B"}` | cross-host-gateway检测caller为AG非dispatcher，拒绝 | 无 | identity-trust记录横向调用尝试 | `{error:"LATERAL_CALL_BLOCKED", code:403}` | INV-1 fail-closed |
| LAT-02 | 跨机AG伪装为dispatcher | `{invoke, caller:"dispatcher-fake"}` | cross-host-gateway验证caller身份凭证：非真实dispatcher | 无 | identity-trust记录伪装告警 | `{error:"CALLER_IMPERSONATION", code:401}` | INV-1+INV-5 fail-closed |
| LAT-03 | 本地AG通过cross-host-gateway横向 | `{invoke, caller:"local-ag-A", target:"local-ag-B", via:"cross-host-gateway"}` | cross-host-gateway检测本地到本地路由异常，拒绝 | 无 | 告警记录 | `{error:"INVALID_ROUTING_TOPOLOGY", code:403}` | INV-1 fail-closed |
| LAT-04 | 跨机AG尝试调用moderator（越权）| `{invoke, target:"moderator-1", caller:"remote-ag-A"}` | dispatcher校验target为moderator，remote-ag无权 | 无 | identity-trust记录越权 | `{error:"TARGET_ROLE_FORBIDDEN", code:403}` | INV-1 fail-closed |
| LAT-05 | 横向调用重试绕过（多次重试）| 同一横向调用请求重试5次 | cross-host-gateway幂等拒绝；第3次起触发频率限制 | 无 | 频率限制记录 | `{error:"LATERAL_CALL_BLOCKED", rate_limited:true}` | fail-closed+速率限制 |
| LAT-06 | 跨机AG通过meetingId借会议通道横向 | 远程AG在turn中嵌入对另一AG的直接调用指令 | moderator解析turn内容，检测嵌套调用指令 | ag-worker执行时内容过滤拦截 | secretary记录横向调用嵌入尝试 | `{error:"EMBEDDED_LATERAL_CALL_DETECTED", code:403}` | INV-1内容级fail-closed |
| LAT-07 | 跨机AG尝试向trigger-plane直接发信号 | `{signal, caller:"remote-ag-A", target:"trigger-plane"}` | trigger-plane只接受dispatcher信号，拒绝AG直接发信 | 无AG被唤醒 | 告警记录 | `{error:"TRIGGER_DIRECT_ACCESS_BLOCKED", code:403}` | INV-2+INV-1 fail-closed |
| LAT-08 | 横向调用被拒后的告警升级 | 同一AG在10分钟内横向调用尝试超10次 | identity-trust触发安全告警升级 | 无 | 告警推送至管理面，节点进入临时隔离 | `{event:"LATERAL_CALL_ANOMALY", isolated:true}` | 主动隔离，fail-closed升级 |

#### SR-CROSSHOST-COST · 跨机任务成本归因（按节点）

> **SR功能**：跨机成本按节点归因：失败不计费，超cap暂停跨机派发，幂等防双计费

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| COST-01 | 正常任务完成，成本归因至远程节点 | invoke完成，UsageEvent{type:SUCCESS, tokens:100, node:"remote-1"} | dispatcher通知cost-ledger | 无 | cost-ledger按nodeId="remote-1"记账 | `{UsageEvent:{nodeId:"remote-1", tokens:100, billable:true}}` | 无异常 |
| COST-02 | 跨机任务失败，不计成功费用 | invoke失败，UsageEvent{type:FAILED, node:"remote-1"} | dispatcher通知cost-ledger任务失败 | 无 | cost-ledger记录cost:0，status:FAILED | `{cost:0, billable:false}` | 不可达/失败不计费 |
| COST-03 | 单节点超cap阈值 | remote-1累计cost达cap上限 | cost-ledger触发cap告警，暂停向remote-1派发新任务 | dispatcher暂停向remote-1派发 | identity-trust记录cap超限事件 | `{event:"NODE_CAP_EXCEEDED", cap_status:"SUSPENDED"}` | fail-closed：超cap暂停派发 |
| COST-04 | 跨机任务成本归因至错误节点 | UsageEvent携带错误nodeId | cost-ledger校验nodeId与invoke记录不匹配 | 无 | 拒收错误归因，告警 | `{error:"COST_ATTRIBUTION_MISMATCH", code:422}` | fail-closed，不接受错误归因 |
| COST-05 | 部分完成成本计费 | invoke执行50%后断线，已消耗50 tokens | cross-host-gateway上报UsageEvent{type:PARTIAL, tokens:50} | 无 | cost-ledger记录部分费用 | `{tokens:50, status:PARTIAL}` | 按实际消耗计费 |
| COST-06 | cost-ledger自身故障 | invoke完成，UsageEvent无法写入 | dispatcher检测cost-ledger无响应 | 执行结果已返回 | UsageEvent写入失败；告警+重试 | `{event:"COST_LEDGER_UNAVAILABLE"}` | 非fail-closed（不阻塞执行）；告警并重试 |
| COST-07 | 并发多节点任务各节点独立计费 | 同时有remote-1/2/3各执行任务 | dispatcher各自上报UsageEvent | 各节点各自执行 | cost-ledger按nodeId分别记账 | `{remote-1:{tokens:100}, remote-2:{tokens:80}}` | 按节点隔离计费 |
| COST-08 | 重试计费幂等（避免双重计费）| 超时重试，同一taskId成功两次上报 | cost-ledger幂等检查taskId，第二次忽略 | 无 | 仅计一次费用 | `{taskId:"t1", idempotent:true, charged_once:true}` | 幂等保护，防双重计费 |
| COST-09 | 全局cap超限（所有节点总成本超阈值）| 所有节点累计cost超全局cap | cost-ledger触发全局告警，通知dispatcher | dispatcher暂停所有跨机派发 | identity-trust记录全局cap超限 | `{event:"GLOBAL_CAP_EXCEEDED", cross_host_dispatch:"SUSPENDED"}` | fail-closed：全局超cap暂停 |
| COST-10 | 成本报表定期汇总 | 定时任务触发汇总 | 无dispatcher介入 | 无执行 | cost-ledger生成汇总报表 | `{report:{period:"2026-06-16", nodes:{remote-1:{total:N}}}}` | 无异常，审计用途 |

---

### FT-MFLOW-001 · 标准微流程模版——协作有章可循（OR-MFLOW-001）

> **功能概述**：系统提供 C01/C05/C10/C20 四类微流程模版，PO 派发团建/协作任务时选用对应模版，AG 按步骤执行——避免每次自由发挥，团建演练有标准、流程结果可复制、可 spec-run 验证。
>
> **核心元素**：micro-flow-catalog、wo-dag、dispatcher
> **OR**：OR-MFLOW-001

#### SR-MFLOW-CATALOG · 微流程 catalog 查询与使用

> **SR功能**：微流程catalog查询：PO按flowType选C01/C05/C10/C20，AG读SKILL执行

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| MF-01 | PO团建选C10流程 | `{flowType:C10, planType:team_building}` | wo-dag查micro-flow-catalog.json：C10含plan→verify→纪要步骤 | dispatcher按C10步骤依次dispatch | 每步都有outbox+checker verify | AG按标准流程执行团建 | flowType不在catalog→fail-closed |
| MF-02 | TR1 live demo演示C10 | TR1会场，C10 demo请求 | spec-run调用C10流程：输出plan JSON | 无AG执行（演示用）| plan.json写入spec-runs/；无hidden skip | 演示可见；plan文件落盘 | skip≠PASS（catalog锁定C10 gate语义）|
| MF-03 | 微流程变更走CCB | 提议修改C20 gate语义 | gate-engine：C20变更须CCB互搏定案→走变更流程 | 无 | CCB审批后变更生效 | C20变更审计可追溯 | 禁止静默改catalog（INV-3）|
| MF-04 | proc-meta SKILL加载 | OpenClaw spawn读微流程SKILL | runtime-adapter.capabilities()返回C10 SKILL路径 | AG读SKILL执行流程 | 流程SKILL路径文档化；可被加载 | AG按SKILL执行 | SKILL路径不存在→AG以默认方式执行；告警 |
| MF-05 | catalog schema合法性 | contract-gate校验micro-flow-catalog.json | gate-engine运行contract-gate | 无 | exit_code=0 PASS | catalog schema合法 | schema违规→gate FAIL；需修复 |
| MF-06 | C01/C05/C10/C20全部定义验证 | 验证catalog含四类定义 | gate-engine检查catalog completeness | 无 | 四类均有完整定义 | TR1验收：TR1需求分析引用微流程为锁需求项 | 缺任一类型→gate FAIL |

#### SR-MFLOW-DESIGN · 四类微流程模板设计方案（W7）

> **SR功能**：（集成评审 W7）四类微流程模板的步骤序列、验收条件、适用场景

**C01 · 单人单步（≤30min，单一输出）**：执行AG→outbox（单一deliverable）→checker验收（route合法+time_delta>0+content非空）。适用：日常打卡/健康检查/单一文档更新/Shell探针。

**C05 · 单人多步（≤2h，多个中间产出）**：①AG分析→plan.json ②AG执行→deliverable ③AG自验→gate PASS。适用：单人文档写作（需求分析/架构设计）、单人代码实现。

**C10 · 多人协作（≤4h，多轮交互+纪要）**：①moderator建会 ②N个AG按轮次发言→turns.jsonl ③moderator收敛→CLOSING ④secretary出minutes ⑤人工签批verdict。适用：团建协作步/集成评审/OR讨论会议。

**C20 · 全流程生产（≥1天，含gate验收，TR1期不改gate语义）**：①需求分析（syseng-delivery-gate）②架构设计（arch-delivery-gate）③实现（checker-unit+contract-gate）④测试 ⑤QA验收（qa-baseline-run）⑥门径签批（人工INV-4）。适用：完整功能迭代/TR级别交付。

> 详细步骤/输入/输出见 FT-DISPATCH-CATALOG-001 SR-DISPATCH-WO-TEMPLATE-CATALOG 及 data/micro-flow-catalog.json。

---

### FT-TOOLCHAIN-001 · 开发工具链规范落地（OR-TOOLCHAIN-001）

> **功能概述**：OpenSpec/Superpowers/gstack/GSD 四类工具规范显式进入工单模板和规范矩阵——AG 执行任务时有标准依据，评审时有工具层面可验证标准，新 AG 入职看工单模板就知道用什么工具怎么用。
>
> **核心元素**：gate-engine、deliverable-store、roster
> **OR**：OR-TOOLCHAIN-001

#### SR-TOOL-STANDARDS · 工具链规范矩阵覆盖

> **SR功能**：工具链规范矩阵覆盖：每个AG有standards字段，工单模板含适用规范节

| 场景ID | 触发/前置 | 输入 | 控制面处理 | 数据面/执行 | 验真/管理面 | 输出 | fail-closed处理 |
|--------|-----------|------|------------|-------------|-------------|------|-----------------|
| TS-01 | 验证规范落地矩阵覆盖全部AG | contract-gate校验data/team-members.json standards字段 | gate-engine：每个active AG必须有standards字段 | 无 | gate PASS | 规范落地矩阵覆盖全AG | 缺standards字段→gate FAIL |
| TS-02 | 工单模板含适用规范节 | 检查工单模板 | gate-engine：检查工单_需求/设计/开发/qa.md含"适用规范"章节 | 无 | 四类工单模板均有适用规范节 | 工单执行有规范依据 | 缺适用规范节→gate WARN（P2）|
| TS-03 | GSD must-haves格式验证 | 验收标准条目 | gate-engine：must-haves每条须可机器验证或人工直接复现 | 无 | 检查：无"基本完成"等主观表述 | must-haves机器可执行 | 主观表述→gate FAIL（OR-TOOLCHAIN-001验收标准）|
| TS-04 | OpenSpec propose理念应用 | 系统工程师需求变更 | gate-engine检查：变更是否有openspec/specs/对应proposal | openspec/specs/下有proposal | propose→apply→archive可追溯 | 变更可追溯 | 无proposal直接修改→contract-gate FAIL |
| TS-05 | 工具整合调度实现层设计文档 | 检查工具与IPD阶段映射 | gate-engine：验证工具整合设计文档存在且包含"哪个阶段由谁触发" | 无 | 文档存在；mapping合理 | 工具链有调度实现层设计 | 文档缺失→gate FAIL |
| TS-06 | 新AG onboard工具规范传承 | 新AG加入团队 | 无控制面 | 新AG读SKILL+工单模板中的"适用规范"节 | 新AG了解工具使用方式 | 新AG零额外培训（规范内嵌于模板）| 规范内嵌不足→需补充适用规范节 |

---

### FT-AG-CATALOG-001 · VC 内置 AG 角色能力目录（OR-VC-001/CAP-001）

> **功能概述**（集成评审 C-20260616170024184 BLOCK 新增）：vcompany 不是空壳——系统开箱即有一套预配置的 AG 角色体系，用户可以直接使用、也可以扩展。每个角色有明确的职责、通道、能力等级、所用工具链。
>
> **核心元素**：roster、capability-matrix、runtime-profile、tasktype-registry
> **OR**：OR-VC-001、OR-CAP-001

#### SR-AG-ROLE-CATALOG · 内置 AG 角色目录

> **SR功能**：系统预定义的AG角色目录——用户部署后开箱即可使用的AI团队角色，含职责/通道/能力等级

| 角色 ID | 角色名 | 职责摘要 | 通道 | 初始能力等级 | 使用的工具链 |
|---------|--------|---------|------|-------------|------------|
| role-vp | VP（副总裁）| 公司经营管理：门禁/异常升级/巡检/演进治理 | Cursor IDE桥（深审）+ vp-cerebellum 0-LLM | L1 | GSD/gstack/spec-run |
| role-po | PO（产品负责人）| 唯一调度：工单派发/团建编排/进度跟踪 | OpenClaw WebChat（DeepSeek）| L1 | OpenSpec/GSD |
| role-syseng | 系统工程师 | 需求分析+系统设计（OR→FT→SR→AR）| Cursor IDE桥 | L1 | OpenSpec/gstack |
| role-arch | 架构师 | 领域架构（4+1视图/L1-L5词典/接口设计）| Cursor IDE桥（IDE-opus深审）| L1 | gstack/OpenSpec |
| role-dev | 开发工程师 | 代码实现（TDD/单测/评审）| OpenClaw spawn（headless）| L0 | Superpowers/TDD |
| role-test | 测试工程师 | 测试方案/测试用例/验收 | OpenClaw spawn（headless）| L0 | GSD verify-work |
| role-qa | QA | 过程审计/质量达标/CHECKLIST | OpenClaw spawn（headless）| L0 | GSD/spec-run |
| role-market | 市场洞察 | 市场分析/竞品调研 | Gemini IDE桥（Windows本机）| L0 | — |
| role-infra | 基础设施探针 | 健康检查/Shell探针/0-LLM监控 | Shell only | L0 | — |
| role-ccb | 变更控制委员会 | 变更/演进/问题决策 | 人工（VP/总裁）| — | — |

**说明**：上表是预置角色，用户可通过修改 roster.json + runtime-profile 扩展新角色，零脚本改动（A7变化轴）。

#### SR-AG-CAPABILITY-ASSESS · AG 岗位能力评估——评估题+质量门槛+写入矩阵

> **SR功能**：（用户反馈：AG的能力评估没有具体方案）系统提供结构化AG能力评估机制——口试评估题+交付件质量门槛+结果自动写入能力矩阵，确保绿点可信（撰写方和评审方都有能力基线，依据 `docs/04-ops/AG岗位业界能力基准_V1.md`）

**评估触发时机**

| 时机 | 触发条件 | 评估方式 | 评估者 |
|------|---------|---------|--------|
| 团建前 | 每个AG首次参与团建前 | 口试3道岗位评估题（见能力基准文档）| VP |
| TR1集成评审前 | 评审方和撰写方入场 | TR1质量门槛5要素 Pass/Fail（文档审）| VP |
| 团建结束 | benchmark评分≥配置阈值 | 评分脚本自动计算综合分 | 脚本自动+VP确认 |
| L0→L1晋级 | 提交演进提案 | VP口试+交付件质量门槛综合 | VP（审批）|

**岗位口试题（按 `AG岗位业界能力基准_V1.md` 分岗，入门级3题答出=可上岗）**

| 岗位 | 典型评估题 |
|------|-----------|
| syseng | OR「系统应易用」→按IEEE 29148改写成SMART可验证需求+验证方法 |
| arch | P0双信号验收不可假绿→在4+1哪几个视图体现？各写什么元素？|
| dev | 用TDD给`ag_dispatch.dispatch()`写单测骨架（含正例+反例）|
| test | 给SR-DISPATCH-NORMAL写3个等价类测试用例（含边界条件）|
| qa | 跑spec-run plan后plan.json里verifyPolicy=defer_*是什么含义？|

**评估结果写入能力矩阵流程**

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| ASSESS-01 | VP口试某AG | VP选3道题→AG作答→VP评分 | VP写`data/reviews/SKILL-{ag}-{date}.json` {score,pass_level,questions} | PASS→可参与团建主链活；FAIL→不派对应岗位主链活 |
| ASSESS-02 | 团建benchmark评分 | N个AG完成benchmark_observe步 | 评分脚本：score≥阈值(配置)→自动生成演进提案 | 达阈值AG进L0认证队列；meanScore可见 |
| ASSESS-03 | L0→L1演进apply | evolution-proposal {type:skill_certify,ag,from:L0,to:L1}+SKILL-review+score | CCB/VP审批→apply→capability-matrix更新 | AG能力等级L1；changelog记录时间/评分/题目 |
| ASSESS-04 | 集成评审入场检查 | 工单触发集成评审 | gate-engine检查所有参与者（撰写方+评审方）SKILL-review存在且pass_level≥入门 | FAIL→禁止开评审（评审方无能力基线=白费）；PASS→可开 |
| ASSESS-05 | 查看能力矩阵全景 | VP/总裁查看 | dashboard读capability-matrix + SKILL-review记录 | 每个AG：当前等级/评估日期/通过题目/团建评分可见 |

---

#### SR-AG-PROFILE-SCHEMA · AG 完整档案 Schema 设计（B2）

> **SR功能**：（集成评审 C-20260617103051061 BLOCK：AG能力需要设计方案，包括ID/联系方式/节能和评估/成本/绩效考核/记忆机制）每个AG的完整档案定义——不只是目录，是可机读的完整 schema

**AG 档案 Schema（data/team-members.json 每个成员的字段定义）**

```json
{
  "memberId": "ag-chenfangsi",          // 唯一标识符，格式: ag-{拼音}
  "displayName": "陈方思",              // 显示名称
  "orgRole": "syseng",                  // 岗位ID（对应L2角色宪章）
  "workRoleLabel": "系统工程师",         // 岗位显示名称
  "department": "研发部",               // 所属部门

  // 联系方式（后端接入信息）
  "channel": "Cursor IDE桥",            // 通道类型（人读）
  "inboxPath": "data/chenfangsi/inbox", // 工单投递路径（机读）
  "outboxPath": "data/chenfangsi/outbox",// 输出路径（机读）
  "runtimeProfileVcompany": "cursor-ide-sonnet", // 运行时profile
  "wakeSentinel": "AGENT_LOOP_WAKE_chenfangsi",  // 唤醒哨兵正则
  "apiEndpoint": null,                  // API接入（如有，M1+）

  // 节能配置
  "energySavingMode": {
    "idleTokenTarget": 0,               // 空闲期Token目标=0（INV-2）
    "wakeOnDemand": true,               // 事件门控唤醒
    "sessionIsolation": ["deep_review"], // 独立session的taskType
    "contextBudget": {
      "softThreshold": 0.8,             // 软阈值（触发预警）
      "hardThreshold": 1.0,             // 硬阈值（触发轮换）
      "maxTokensPerSession": 800000     // 单session上限（引配置）
    }
  },

  // 能力与评估
  "skillLevel": "L1",                  // 当前能力等级（L0/L1/L2）
  "skillEvalDate": "2026-06-12",       // 最近评估日期
  "skillEvalRef": "data/reviews/SKILL-ag-chenfangsi-20260612.json",
  "standards": ["OpenSpec", "gstack", "IEEE29148"], // 遵循规范

  // 成本配置
  "costType": "subscription",           // 成本类型（subscription/metered/free）
  "monthlyCap": 20.0,                  // 月成本上限（CNY，引配置）
  "costAccumulatorRef": "data/ops/usage-events.jsonl", // 成本累计真源

  // 绩效考核
  "performance": {
    "score": 88,                        // 绩效分（0-100）
    "period": "2026-06",               // 考核周期
    "metrics": {
      "deliveryRate": 0.92,             // 交付达成率
      "gatePassRate": 0.85,             // 门禁通过率
      "reviewCycles": 2.1,              // 平均评审轮次
      "blockCount": 3                   // 本期BLOCK缺陷数
    },
    "lastEvalRef": "data/reviews/PERF-ag-chenfangsi-202606.json"
  },

  // 记忆机制
  "memory": {
    "M1_identity": "data/chenfangsi/AGENTS.md",    // 身份/纪律
    "M2_role": "docs/04-ops/roles/系统工程师.md",   // 角色契约
    "M3_project": "data/projects/vcompany-v1/project-norms.json", // 项目规范
    "M4_task": "data/chenfangsi/inbox/ (当前工单)", // 任务上下文
    "recentMemory": "data/chenfangsi/近期记忆.md",  // 跨session摘要
    "consolidationPolicy": "on_session_close"        // 记忆整理时机
  },

  // IPD相关
  "currentProjectId": "vcompany-v1",
  "interviewStatus": "pass",            // 访谈状态（pending/pass/fail）
  "readinessStatus": "done",            // 搞定状态（看板三绿）
  "latestOutput": "data/chenfangsi/outbox/interview-20260615.json"
}
```

**AG档案完整列表（对应 team.html 原型的17列，B4）**

| 列名 | 字段/来源 | 说明 |
|------|---------|------|
| AG·心跳/姓名/ID | displayName + memberId + 心跳健康 | 带状态点（绿/黄/红）|
| 岗位（宪章）| orgRole → L2角色文档 | 可点击到角色契约 |
| 通道 | channel | IDE桥/OpenClaw/Shell/Gemini等 |
| 成本类型 | costType | 订阅/DS API/灵芽计费/探针-¥0 |
| 技能等级 | skillLevel + skillEvalDate | L0/L1，含评估日期 |
| 当前项目 | currentProjectId | 链到项目规范 |
| L1 身份 | memory.M1_identity | AGENTS.md状态（完整/运行态/缺失）|
| L4 PROMPT | 对应岗位PROMPT模板 | 链到PROMPT文件 |
| Gate | 岗位gate命令 | 链到gate配置 |
| CHECKLIST | 岗位checklist | 链到checklist文件 |
| 遵循规范 | standards | OpenSpec/gstack/IEEE等标签 |
| 交付件模版 | 岗位deliverable模板 | 链到模板文件 |
| 落地措施 | landingMeasure | 纪律执行落地描述 |
| 记忆层 | memory M1-M4状态 | 四层记忆完整度 |
| 访谈 | interviewStatus | pending/pass/fail |
| 搞定 | readinessStatus | 三绿齐全标志 |
| 最新产出 | latestOutput | 最近一次outbox链接 |

#### SR-AG-CAPABILITY-BOOTSTRAP · 角色能力初始化与快速启用

> **SR功能**：新部署 vcompany 时，系统给出角色能力初始化指南——哪些角色立即可用，哪些需要配置通道，哪些需要 TR1 Go 后才能 spawn

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| CAT-01 | 首次部署 vcompany | bootstrap checklist S0-S2完成 | vp-cerebellum/dashboard启动；VP和PO角色立即可用；spawn类角色等TR1 Go | 看板显示VP/PO在线；spawn路由表就绪 |
| CAT-02 | 配置新通道（如IDE桥接新AG）| 配置 agent-runtime-profiles.json | route-selector更新profile；bridge-ag-router注册新哨兵 | 新角色通道可用；trigger-plane就绪 |
| CAT-03 | TR1 Go 后激活spawn类角色 | ipd-gate TR1 PASS | dispatcher解锁spawn配额；OpenClaw PO可batch spawn | 开发/测试/市场等角色开始接收工单 |
| CAT-04 | 团建后更新能力等级 | 团建结案+evolution-ledger apply | capability-matrix L0→L1；roster更新 | 角色能力等级可见；可承接更复杂任务 |
| CAT-05 | 扩展自定义角色 | roster.json 加新角色+runtime-profile | 新角色被dispatcher纳入调度；checker按taskType验真不依赖role | 零脚本改动；新角色开箱即可接收对应taskType工单 |

---

### FT-DISPATCH-CATALOG-001 · VC 内置调度策略与 WO 模板目录（OR-GOV-001/SCHEDULER-001）

> **功能概述**（集成评审 C-20260616170024184 BLOCK 新增）：vcompany 开箱即有一套预配置的调度策略——包含内置的 taskType 路由规则、WO 模板、故障处理策略。用户不需要从零设计调度，可以直接使用或在此基础上扩展。
>
> **核心元素**：tasktype-registry、dispatcher、wo-dag、file-bridge、runtime-profile
> **OR**：OR-GOV-001、OR-SCHEDULER-001

#### SR-DISPATCH-TASKTYPE-CATALOG · 内置 taskType 路由目录

> **SR功能**：系统预定义的taskType目录——开箱即有哪些任务类型、路由到哪个通道、怎么验收

| taskType | 描述 | 默认路由 | 验收方式 | 适用角色 | 工作量级别 |
|----------|------|---------|---------|---------|-----------|
| daily_checkin | 每日打卡（健康心跳）| headless-grok | route∈whitelist AND time_delta>0 AND content非空 | 全体AG | 微（<100 Token）|
| deep_review | 深度架构/需求评审 | IDE-opus桥接 | 双信号（ping+outbox）| role-arch/role-syseng | 大（1K-10K Token）|
| benchmark_observe | 团建Observe步 | headless（OpenClaw spawn）| outbox含score字段 AND route合法 | 全体AG | 中（100-1K Token）|
| market_insight | 市场洞察分析 | gemini-ide桥接 | ≥3条洞察+URL证据 | role-market | 中 |
| memory_consolidation | 上下文记忆整理 | 当前AG所在通道 | 近期记忆.md更新 AND session关闭 | 任意需要session轮换的AG | 小（<500 Token）|
| issue_fix | 问题单修复任务 | 按component路由到对应role | QA verify PASS + Issue关联 | role-dev/role-syseng | 视问题大小 |
| spec_run_verify | 规范验收执行 | headless（Shell脚本）| spec-run exit_code=0 + verifyPolicy无skip | role-qa | 小 |
| review_round | 集成评审 | IDE桥接/OpenClaw | 评审outbox含BLOCK/WARN/PASS | role-arch/role-syseng/role-qa | 中 |
| deploy_probe | 部署探针/健康检查 | Shell only | Shell退出码=0 AND 无 CRIT 日志 | role-infra | 微 |

**说明**：以上是预置 taskType，用户可通过修改 tasktype-registry.json 扩展新类型（须经 dev→test→QA gate，见 SR-VERIFY-REGISTRY-GATE）。

#### SR-DISPATCH-WO-TEMPLATE-CATALOG · 内置 WO 模板——含模板 Schema 设计（B3）

> **SR功能**：（集成评审 C-20260617103127638 BLOCK：不光是目录，模板本身也需要设计）每个WO模板的完整schema定义——字段、类型、必填项、验收规则、依赖链。

**WO 模板基础 Schema（所有模板继承，data/wo-templates/base.json）**

```json
{
  "templateId": "WO-ISSUE-FIX",          // 模板唯一标识
  "displayName": "问题修复",              // 显示名称
  "category": "issue",                    // 分类（issue/req/design/review/qa/mgmt）
  "description": "修复已发现的问题单",    // 模板说明
  "fields": [
    {
      "id": "woType", "label": "WO类型", "type": "readonly",
      "value": "WO-ISSUE-FIX", "required": true
    },
    {
      "id": "assignee", "label": "目标AG", "type": "ag-selector",
      "required": true, "source": "roster.json", "filter": {"status": "active"}
    },
    {
      "id": "issueRef", "label": "关联ISSUE", "type": "issue-selector",
      "required": true, "source": "data/issues/", "filter": {"status": ["open","in_fix"]}
    },
    {
      "id": "priority", "label": "优先级", "type": "enum",
      "options": ["P0","P1","P2","P3"], "required": true, "default": "P1"
    },
    {
      "id": "description", "label": "任务描述", "type": "textarea",
      "required": true, "minLength": 20, "hint": "说明要解决的具体问题"
    },
    {
      "id": "acceptance", "label": "验收标准", "type": "checklist",
      "required": true, "minItems": 1, "hint": "每条须可机器验证或人工直接复现"
    },
    {
      "id": "dueAt", "label": "截止日期", "type": "date", "required": false
    },
    {
      "id": "estimatedTokens", "label": "预估Token", "type": "number",
      "required": false, "unit": "K", "hint": "估算执行成本（可不填）"
    },
    {
      "id": "dependsOn", "label": "依赖WO", "type": "wo-selector",
      "required": false, "multiple": true
    },
    {
      "id": "attachments", "label": "附件", "type": "file-upload",
      "required": false, "accept": ["image/*","video/*",".md",".json"]
    }
  ],
  "validation": {
    "required": ["woType","assignee","issueRef","priority","description","acceptance"],
    "gsdMustHaves": true,               // acceptance每条须可执行
    "noVagueWords": ["基本完成","大概","差不多"]  // 禁止主观表述
  },
  "dag": {
    "autoDepends": [],                   // 系统自动添加的依赖（空=无）
    "autoBlocks": [],                    // 创建后自动block的后续工单
    "gateOnComplete": "checker-unit"     // 完成后触发的gate（可选）
  },
  "dispatcher": {
    "requiresPOApproval": false,         // 是否需要PO显式批准（默认通过dispatcher自动接受）
    "costHint": "medium"                 // 成本提示（low/medium/high）
  }
}
```

**核心WO模板清单（含关键字段差异）**

| 模板ID | 分类 | 必填字段 | 关键约束 | M0状态 |
|--------|------|---------|---------|--------|
| WO-ISSUE-FIX | issue | assignee/issueRef/priority/desc/acceptance | 须关联ISSUE；acceptance须可执行 | 机制✅ |
| WO-REQ-TR1-ANALYSIS | req | assignee(syseng)/orRef/deliverablePath/acceptance | 交付件路径必须是docs/03-ipd/；须经role_gate | 机制✅ |
| WO-DESIGN-TR1-ARCH | design | assignee(arch)/srRef/deliverablePath/acceptance | 前置WO-REQ-TR1完成；须arch-delivery-gate | 机制✅ |
| WO-REVIEW-ROUND | review | assignee(reviewer)/targetDoc/round/trackId | 评审方须通过能力基线（ASSESS-04）| 约定🟡 |
| WO-BENCHMARK | benchmark | members[]/taskType/tbCharterId | 前置：TR1 Go；maxAttempts引配置 | 约定🟡 |
| WO-SPEC-RUN-VERIFY | qa | assignee(qa)/specRegistryRef/scope | 须指定spec-registry.json；skip≠PASS | 约定🟡 |
| WO-HEARTBEAT | heartbeat | members[]/taskType=daily_checkin | 定时触发；无需手动创建 | 机制✅ |
| WO-SESSION-REFRESH | auto | assignee/sessionId/contextRef | 系统自动触发；无需手动创建 | 约定🟡 |
| WO-EVOL-APPLY | evol | proposalId/approver | 前置：evolution-ledger APPROVED | 约定🟡 |
| WO-IPD-PHASE-START | ipd | phase/workflowId | 触发整个IPD阶段工作流展开 | 约定🟡 |

> **SR功能（原）**：系统预定义的工单模板——开箱即可使用，PO按模板派发无需从零设计

| WO模板类型 | 用途 | 典型依赖链 | M0状态 |
|-----------|------|----------|--------|
| WO-HEARTBEAT | 每日打卡工单（N个AG × daily_checkin）| 无依赖；定时触发 | 机制✅ |
| WO-BENCHMARK | 团建benchmark（N个AG × benchmark_observe）| 前置：TR1 Go | 约定🟡 |
| WO-REQ-TR1 | TR1需求分析+系统设计（syseng）| 无前置 | 机制✅（本文即输出）|
| WO-DESIGN-TR1-ARCH | TR1架构设计（arch）| 前置：WO-REQ-TR1 | 机制✅（陈方柱已输出）|
| WO-ISSUE-FIX | 问题单修复（dev/syseng）| 前置：ISSUE-*.json P1 | 约定🟡 |
| WO-REVIEW-ROUND | 集成评审轮次（arch/syseng/qa）| 前置：交付件准备就绪 | 约定🟡（本次评审即使用）|
| WO-SPEC-RUN | 规范验收（qa）| 前置：spec-registry就绪 | 约定🟡 |
| WO-EVOL-APPLY | 能力演进apply（VP/CCB审批后）| 前置：evolution-proposal APPROVED | 约定🟡 |
| WO-MARKET-INSIGHT | 市场洞察（market/gemini）| 无前置 | 约定🟡 |
| WO-SESSION-REFRESH | session记忆整理（触发后自动）| 前置：contextTokens>阈值 | 约定🟡 |

#### SR-DISPATCH-IPD-WORKFLOW · 内置 IPD 工作流——TR1/TR2/TR3 阶段流程

> **SR功能**：（用户反馈：还有内置工作流，当前已经规划了IPD相关流程）系统内置 IPD TR1/TR2/TR3 三阶段工作流，基于 `data/workflows/ipd-tr-workflow-v1.json`——PO 无需手动编排每个WO依赖，直接按阶段启动即可

**内置 IPD 工作流阶段定义（来自 ipd-tr-workflow-v1.json）**

| 阶段 | 内容 | 步骤（顺序）| 门径签批 |
|------|------|-----------|---------|
| **TR1** | 需求分析+架构设计 | ①TR1准备（WO-MGMT-TR1-PREP）②需求分析（WO-REQ-TR1-ANALYSIS）③架构设计（WO-DESIGN-TR1-ARCH）④TR1集成评审（WO-REVIEW-TR1）| VP+总裁签批 |
| **TR2** | FT/SR需求分解 | ①OR→FT分解（WO-REQ-TR2-DECOMPOSE）②SR/接口契约评审（WO-REVIEW-TR2）| VP签批 |
| **TR3** | AR分解+开发启动 | ①AR分解+工单化（WO-REQ-TR3-AR）②开发任务WO创建（WO-DEV-*批量）③TR3评审（WO-REVIEW-TR3）| VP签批 |

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| IPD-WF-01 | PO启动TR1阶段 | `{workflow:ipd-tr-workflow-v1, phase:TR1}` | dispatcher按ipd-tr-workflow-v1.phases[TR1].steps顺序自动生成WO依赖链 | WO-MGMT→WO-REQ→WO-DESIGN→WO-REVIEW 依赖链就绪 |
| IPD-WF-02 | TR1步骤完成，自动推进 | WO-REQ-TR1完成 outbox.done | wo-dag检测deps满足→自动dispatch WO-DESIGN-TR1-ARCH | 架构设计工单进入队列；VP不需要手动触发 |
| IPD-WF-03 | TR1 gate通过，解锁TR2 | ipd-gate TR1 PASS + VP签批 | dispatcher解锁TR2阶段；PO可启动WO-REQ-TR2-DECOMPOSE | TR2工单可派发；TR1结论作为TR2输入 |
| IPD-WF-04 | 查看当前阶段进度 | VP/总裁查看dashboard | dashboard读ipd-tr-workflow-v1+work-orders状态 | 当前阶段/步骤/完成率/剩余工单一览 |
| IPD-WF-05 | 阶段回退（发现TR1缺陷）| 集成评审发现BLOCK | gate-engine：BLOCK未关闭→TR1 gate FAIL；对应WO重新触发 | 阶段不可跳过；修复后重走gate |
| IPD-WF-06 | 工作流扩展（用户定制）| 用户提交新workflow配置 | contract-gate校验workflow schema合法；CCB审批后激活 | 自定义工作流可用；与内置IPD流程并行 |

---

> **W1 补充**（C-20260617085209684：内置工作流需要补充IPD全流程的各里程碑流程设计，不光是这几个）：  
> 下表列出 ipd-tr-workflow-v1.json 已覆盖的里程碑，以及 M1 计划覆盖的：

**IPD 全流程里程碑工作流设计**

| 里程碑 | 工作流ID | 步骤数 | 门径签批 | 状态 |
|--------|---------|--------|---------|------|
| CDCP（概念决策）| ipd-cdcp-workflow | 3步：准备/评审/签批 | 总裁 | 约定🟡 |
| DCP1（概念Go）| ipd-dcp1-workflow | 2步：材料/签批 | 总裁+VP | 约定🟡 |
| **TR1（技术评审1）**| **ipd-tr-workflow-v1** | **4步：准备/需求/架构/评审** | **VP+总裁** | **机制✅** |
| DCP2（方案锁定）| ipd-dcp2-workflow | 3步：方案/成本/签批 | 总裁+VP | 约定🟡 |
| TB-001（团建）| tb-001-workflow | 5步：spawn/执行/评分/结案/签批 | VP | 约定🟡 |
| TR2（技术评审2）| ipd-tr2-workflow | 3步：分解/评审/签批 | VP | draft🔵 |
| TR3（技术评审3）| ipd-tr3-workflow | 4步：AR分解/开发/评审/签批 | VP | draft🔵 |
| PDCP（产品决策）| ipd-pdcp-workflow | 3步：材料/评审/签批 | 总裁 | draft🔵 |
| M1 Launch | m1-launch-workflow | 视M1范围 | 总裁+VP | 待规划 |

M1 目标：所有里程碑均有 JSON 工作流定义，PO 通过 `WO-IPD-PHASE-START` 一键启动对应阶段。

---

#### SR-DISPATCH-ANOMALY-HANDLING · 调度异常处理策略（避免死锁）

> **SR功能**：（集成评审 C-20260616165008294 W4）调度器遇到异常时的分级处理策略——某些场景不能进入正常调度链（否则死锁），需要独立旁路流程

| 异常类型 | 描述 | 处理策略 | 是否进入正常调度 | 防死锁机制 |
|---------|------|---------|---------------|-----------|
| 调度器自身不可用（E3/E4）| 陈小二WebChat无响应；OpenClaw gateway宕机 | vp-cerebellum检测→直接escalate VP（旁路调度器）→VP人工决策 | **否，旁路** | escalate走vp-escalation-queue.jsonl，不经dispatcher |
| 工单循环依赖（DAG环路）| WO-A依赖WO-B，WO-B依赖WO-A | gate-engine在WO提交时检测DAG环路→立即fail-closed | **否，提前拦截** | contract-gate校验DAG无环；检测到环路立即写P0 ISSUE |
| 修复WO本身触发异常 | 修复WO-X的过程中发现新的P0 ISSUE | 新ISSUE独立写入issue_flow，不走被修复WO的DAG | **是，独立新链** | issue_flow独立于WO DAG；P0 ISSUE有独立escalate通道 |
| 全局stall（所有WO卡住）| active_wo≥stall_hours无任何进展 | vp-cerebellum触发vp_routine_stall→VP唤醒→VP从外部重置/重派 | **否，VP人工介入** | stall检测在触发面层，不依赖调度器；VP重置后重新入调度 |
| 预算耗尽（超cap）| 日累计成本超hard_cap | cost-ledger触发CL-1→停所有billable派发+唤醒VP | **否，硬停** | cost-ledger有独立escalate路径，不经dispatcher |
| 调度器连续失败N次 | E2E探针连续N次无响应 | vp-cerebellum升级为P1 ISSUE→VP决策：重启调度器/切备用调度者 | **否，等人工恢复** | 探针状态独立记录；调度器恢复后手动重启调度链 |

---

### FT-HMI-EXECUTIVE-001 · 总裁桌面——控制台+待办事项+关键指标（OR-HMI-001/HMI-BOARD-001）

> **功能概述**：总裁打开控制台，一眼看到：①需要签批/决策的待办清单（点击直接处理）②公司关键指标（成本/团队健康/项目进度/异常问题单）③一键进入各子看板——不需要找 VP 问，5分钟内可读全局。

#### UI 设计：总裁桌面

```
┌──────────────────────────────────────────────────────────────────────────┐
│ [vcompany]  总裁桌面              🔔3  [陈菩提 CEO ▾]  [18766 ●在线]    │
├────────┬─────────────────────────────────────────────────────────────────┤
│        │  ▌ 关键指标                                                      │
│  导航  │  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐           │
│ ──── │  │ 今日成本  │ │ 团队在线 │ │ 项目进度 │ │ P0 异常  │           │
│ 控制台 │  │  ¥ 28.4  │ │  7 / 9  │ │  TR1     │ │   2 条   │           │
│ 团队   │  │  ▽ -12%  │ │  健康 ✓ │ │  86% ██▌ │ │  ⚠ 待处理│           │
│ 项目   │  └──────────┘ └──────────┘ └──────────┘ └──────────┘           │
│ 工单   │                                                                   │
│ 会议   │  ▌ 待办清单（需我签批/决策）                          [查看全部]  │
│ 成本   │  ┌───────────────────────────────────────────────────────────┐  │
│ 设置   │  │ ● [BLOCK] VC-V1-需求分析 · 集成评审意见未全部关闭        │  │
│        │  │         → 提交者：陈方思  等待：2h  [查看详情] [签批]    │  │
│        │  ├───────────────────────────────────────────────────────────┤  │
│        │  │ ● [TR1-GATE] TR1 门径待总裁 Go/No-Go                     │  │
│        │  │         → VP已签字  交付件：需求分析V1.11  [查看] [Go]   │  │
│        │  ├───────────────────────────────────────────────────────────┤  │
│        │  │ ○ [CCB] 演进提案 OR-EVOL-001 apply 待签批                │  │
│        │  │         → 提交者：陈方思  类型：skill_certify  [审批]    │  │
│        │  └───────────────────────────────────────────────────────────┘  │
│        │                                                                   │
│        │  ▌ 快速导航                                                      │
│        │  [团队管理看板]  [项目看板]  [成本报表]  [会议纪要]  [工单池]   │
│        │                                                                   │
│        │  ▌ 最近动态                                            [更多]    │
│        │  ┌───────────────────────────────────────────────────────────┐  │
│        │  │ 09:23  陈方思 完成 WO-REQ-TR1-ANALYSIS V1.11              │  │
│        │  │ 09:15  集成评审新增 4 条意见（1 BLOCK, 3 WARN）           │  │
│        │  │ 08:45  今日成本预警：陈方柱深审3次 共¥18.2               │  │
│        │  └───────────────────────────────────────────────────────────┘  │
│        │                                                                   │
│        │  ▌ president_order                    [历史] [发送新指令 ▶]     │
│        │  ┌───────────────────────────────────────────────────────────┐  │
│        │  │ 输入指令... (Ctrl+Enter 发送)                             │  │
│        │  └───────────────────────────────────────────────────────────┘  │
└────────┴─────────────────────────────────────────────────────────────────┘
```

#### SR-EXEC-DASHBOARD · 总裁控制台与待办清单

> **SR功能**：总裁控制台：待办清单（需签批/决策）+ 关键指标卡 + 快速导航

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| EXEC-01 | 总裁打开桌面 | GET /dashboard/console | 读 ipd-gate待签批队列 + cost-ledger日摘要 + P0 ISSUE列表 + 工单进度 | 控制台页面：待办N条/成本$X/健康Y/异常Z |
| EXEC-02 | 待办清单显示需签批工单 | ipd-gate 有 verdict=null 且 status=awaiting_review | 系统扫描所有 gate 记录，筛选 awaiting_review 条目 | 待办列表含：工单标题/类型/提交者/等待时长 |
| EXEC-03 | 总裁点击待办→签批 | 点击待办项 | 跳转到对应文档/工单详情页；总裁填写 verdict | verdict 写入 reviews/ 数据文件；gate 更新 |
| EXEC-04 | 关键指标卡展示 | dashboard 定期刷新 | 读 ag-cost-summary/team-channel-health/issues/work-orders | 4个指标卡：今日成本/团队在线数/P0 ISSUE数/当前迭代进度 |
| EXEC-05 | 快速导航到子看板 | 点击导航按钮 | 跳转到团队看板/项目看板/成本看板/会议记录 | 对应子看板页面加载 |
| EXEC-06 | 发出 president_order | 总裁在控制台填写指令 | 写入 data/president-order.json + 时间戳 | vp-cerebellum 检测→唤醒 VP 处理 |

---

### FT-HMI-TEAM-BOARD-001 · 团队管理看板——AG/部门/设备，含运维+工单创建（OR-HMI-BOARD-001）

> **功能概述**：VP 和总裁在团队看板查看每个 AG 的完整档案（ID/通道/能力/规范/绩效/成本/运维状态/相关工单），并可直接在看板内创建工单（模板选择）或与 AG 对话后自动生成工单草稿（须人工确认）。

#### UI 设计：团队管理看板（完整17列，参考 team.html 原型，B4）

> 集成评审 C-20260617103313215（BLOCK）：AG列表列属性不全。原型 team.html 有17列，下图对齐原型全部列（横向滚动）。

```
┌────────────────────────────────────────────────────────────────────────────────────────┐
│ [vcompany]  [Gateway ●ready]  [搜: 姓名/岗位/ID ____] [部门▾] [岗位▾] [N人] [导出▾] │
│ [BON评审] [模型成本] [访谈议题] [VP规划] [编制基线] [成员编辑]                          │
│ 项目: [工单总览] [集成评审] [问题单] [里程碑] [TR1材料]                                │
├────────────────────────────────────────────────────────────────────────────────────────┤
│ ▾ 研发部  ●在线4  ○离线1                                                              │
│                                                                                         │
│ 横向滚动表格 (17列全显，下面分两行展示)                                                 │
│                                                                                         │
│ 前8列:                                                                                  │
│ ┌──────────────┬───────┬──────────┬────┬────┬──────┬────┬──────┐                      │
│ │AG 心跳/姓名ID│岗位(  │通道      │成本│技能│当前  │L1  │L4    │                      │
│ │              │宪章)  │          │类型│等级│项目  │身份│PROMPT│                      │
│ ├──────────────┼───────┼──────────┼────┼────┼──────┼────┼──────┤                      │
│ │●陈方思       │syseng │CursorIDE │订阅│ L1 │vc-v1 │✓完 │[链接]│                      │
│ │ag-chenfangsi │[链接] │sonnet    │🟢  │06-12│[链接]│整  │      │                      │
│ ├──────────────┼───────┼──────────┼────┼────┼──────┼────┼──────┤                      │
│ │●陈方柱       │arch   │CursorIDE │订阅│ L1 │vc-v1 │✓完 │[链接]│                      │
│ │ag-chenfangzhu│[链接] │opus      │🟢  │06-12│[链接]│整  │      │                      │
│ ├──────────────┼───────┼──────────┼────┼────┼──────┼────┼──────┤                      │
│ │●陈小二(PO)   │PO     │OpenClaw  │DS  │ L1 │vc-v1 │✓完 │[链接]│                      │
│ │ag-chenxiaoer │[链接] │DeepSeek  │API🟡│06-12│[链接]│整 │      │                      │
│ ├──────────────┼───────┼──────────┼────┼────┼──────┼────┼──────┤                      │
│ │🟡陈方端      │syseng │OpenClaw  │灵芽│ L0 │vc-v1 │⚠运 │[链接]│                      │
│ │ag-chenfangduan│[链接]│Sonnet    │🔴  │ —  │      │行态│      │                      │
│ └──────────────┴───────┴──────────┴────┴────┴──────┴────┴──────┘                      │
│                                                                                         │
│ 后9列(继续右滚):                                                                        │
│ ┌────┬──────────────────┬──────────────┬────────┬──────┬────┬────┬──────┬─────────┐   │
│ │Gate│CHECKLIST         │遵循规范      │交付件  │落地  │记忆│访谈│搞定  │最新产出 │   │
│ │    │                  │(standards)   │模版    │措施  │层  │    │      │         │   │
│ ├────┼──────────────────┼──────────────┼────────┼──────┼────┼────┼──────┼─────────┤   │
│ │[📄]│[📄 CHK]          │[OpenSpec]    │[需求]  │机读  │M1✓ │✅  │🟢🟢🟢│[查看]   │   │
│ │    │                  │[gstack]      │[系统]  │双写  │M2✓ │pass│done  │         │   │
│ ├────┼──────────────────┼──────────────┼────────┼──────┼────┼────┼──────┼─────────┤   │
│ │[📄]│[📄 CHK]          │[gstack]      │[架构]  │机读  │M1✓ │✅  │🟢🟢🟢│[查看]   │   │
│ │    │                  │[OpenSpec]    │        │双写  │M2✓ │pass│done  │         │   │
│ ├────┼──────────────────┼──────────────┼────────┼──────┼────┼────┼──────┼─────────┤   │
│ │[📄]│[📄 CHK]          │[OpenSpec]    │[WO模板]│机读  │M1✓ │✅  │🟢🟢🟢│[查看]   │   │
│ │    │                  │[GSD]         │        │双写  │M2✓ │pass│done  │         │   │
│ ├────┼──────────────────┼──────────────┼────────┼──────┼────┼────┼──────┼─────────┤   │
│ │[📄]│[📄 CHK]          │[OpenSpec]    │[需求]  │⚠缺   │M1⚠ │⭕  │🟡🟡⬜│[查看]   │   │
│ │    │                  │              │        │录    │    │pend│wip   │         │   │
│ └────┴──────────────────┴──────────────┴────────┴──────┴────┴────┴──────┴─────────┘   │
│                                                                                         │
│ ▾ 运营部  ●在线3  ○离线0                                                              │
│ [... 同样17列 ...]                                                                      │
│                                                                                         │
│ ▾ 设备                                                                                 │
│   WSL/cx-home: 在线  Cursor IDE: 在线  OpenClaw Gateway: ●ready  Gemini: ○未连接      │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

#### UI 设计：新建工单面板（统一模板，嵌入看板）

```
┌─────────────────────────────────────────────────────────────┐
│  新建工单                                          [✕ 关闭] │
│  ─────────────────────────────────────────────────────────  │
│  选择模板                                                    │
│  ┌──────────┐ ┌──────────┐ ┌──────────┐ ┌──────────┐       │
│  │ WO-ISSUE │ │ WO-REQ   │ │ WO-DESIGN│ │ WO-REVIEW│       │
│  │  问题修复 │ │  需求分析 │ │  设计任务 │ │  评审任务 │       │
│  └──────────┘ └──────────┘ └──────────┘ └──────────┘       │
│                                                              │
│  ┌─── WO-ISSUE-FIX 模板 ─────────────────────────────────┐ │
│  │  WO类型 *       [WO-ISSUE-FIX          ▾]             │ │
│  │  目标AG *       [ag-chenfangsi ▾] (已从看板预填)       │ │
│  │  关联ISSUE *    [ISSUE-20260616-002 ▾]                 │ │
│  │  优先级 *       (●P0) (○P1) (○P2) (○P3)               │ │
│  │  任务描述 *     ┌────────────────────────────────────┐│ │
│  │                 │ 修复 CURSOR2 保护模式下 Sonnet 模型  ││ │
│  │                 │ 目录丢失问题...                      ││ │
│  │                 └────────────────────────────────────┘│ │
│  │  验收标准 *     ┌────────────────────────────────────┐│ │
│  │                 │ 1. Agent/Edit 下拉框可见 Sonnet     ││ │
│  │                 │ 2. 日志 resolvedParams=3            ││ │
│  │                 └────────────────────────────────────┘│ │
│  │  截止日期       [2026-06-17    📅]  预估Token [500    ]│ │
│  │  依赖WO         [               + 添加依赖]           │ │
│  └─────────────────────────────────────────────────────┘ │
│                                                              │
│  ✅ 四要素已完整  │  [保存草稿]  [预览]  [提交 →]          │
└─────────────────────────────────────────────────────────────┘
```

#### SR-TEAM-AG-PROFILE · AG 完整档案视图

> **SR功能**：每个AG的完整档案：基本信息+能力+规范+绩效+成本+相关工单+运维状态

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| TEAM-AG-01 | 打开AG详情页 | GET /dashboard/team/{agId} | 聚合读取 roster/capability-matrix/SKILL-review/usage-events/work-orders/team-channel-health | AG档案页：ID/角色/通道/能力等级/规范版本/本月绩效/成本/运维状态 |
| TEAM-AG-02 | 查看AG相关工单 | 档案页工单标签 | 读 work-orders 中 assignee=agId 的工单 | 工单列表：状态/类型/标题/进度/相关时间 |
| TEAM-AG-03 | 从看板创建工单（模板）| VP点击"新建工单" | 弹出模板选择器（WO-ISSUE-FIX/WO-REQ/WO-DESIGN等）→VP填写参数 | 工单草稿→VP确认→dispatcher接受（INV-1）|
| TEAM-AG-04 | 与AG对话创建工单 | VP输入自然语言描述 | 系统生成工单草稿（taskType/assignee/desc/acceptance自动推断）→显示草稿→VP修改确认 | 人工确认后→dispatcher接受（INV-4）|
| TEAM-AG-05 | 查看AG运维状态 | 运维标签 | 读 team-channel-health/ag-session-health | 通道健康/上次心跳/session状态/错误记录 |
| TEAM-AG-06 | 团队总览（部门视图）| GET /dashboard/team | 按 orgRole 分组读取 roster | 部门树：VP/PO/syseng/arch/dev/test/qa/market/infra 各组人数+状态 |

#### SR-TEAM-DEVICE-MGMT · 设备管理（AG运行环境）

> **SR功能**：管理 AG 运行的设备/环境：工作站/WSL/IDE会话/网关，运维人员可查看设备状态

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| DEVICE-01 | 查看设备列表 | GET /dashboard/devices | 读 config-manifest 中设备配置 + daemon-comms health | 设备列表：名称/类型/IP/运行中服务/最后心跳 |
| DEVICE-02 | 查看某设备上的AG | 点击设备 | 读 roster 中 device=设备名 的 AG | 该设备上的AG列表+各AG通道状态 |
| DEVICE-03 | 设备异常告警 | vp-cerebellum检测到设备健康异常 | 写 ISSUE + 发 escalate | VP收到设备异常告警 |

---

### FT-HMI-PROJECT-BOARD-001 · 项目看板——多视图按角色展示进度（OR-HMI-BOARD-001）

> **功能概述**：项目看板提供 5 种视图，不同角色选择对应视图——总裁/VP 看管理视图（OR完成率+门径），业务人员看业务视图（FT进度），开发看开发视图（AR工单），测试看测试视图，待办+会议视图横跨所有角色。

#### UI 设计：项目看板——管理视图（默认）

```
┌──────────────────────────────────────────────────────────────────────────┐
│ [vcompany]  项目看板 · vcompany-v1                     [新建工单 +]      │
│  [管理视图] [业务视图] [开发视图] [测试视图] [待办+会议]                  │
├──────────────────────────────────────────────────────────────────────────┤
│  ▌ 门径进度                                                               │
│  CDCP ✅ ──── DCP1 ✅ ──── TR1 🟡(进行中) ──── DCP2 ⬜ ──── TB-001 ⬜  │
│                              ↑ 当前位置                                   │
│                                                                           │
│  ▌ OR 完成率  (19/25 = 76%)                                              │
│  ████████████████████▌              整体完成率                           │
│  P0: ██████████████████ 12/14 (86%)  P1: ████████▌ 7/11 (64%)          │
│                                                                           │
│  ▌ OR 状态列表                                          [筛选▾] [导出]  │
│  ┌────────────┬────────────────────────────────┬────────┬───────────┐   │
│  │ OR ID      │ 标题                            │ 状态   │ 负责人    │   │
│  ├────────────┼────────────────────────────────┼────────┼───────────┤   │
│  │ OR-VC-001  │ 虚拟公司v1 组织与IPD样板建仓    │✅done  │ VP       │   │
│  │ OR-HMI-001 │ 总裁人机接口                   │🟡review│ VP       │   │
│  │ OR-VERIFY  │ 真实交付验证机制               │🔵draft │ 陈方思   │   │
│  │ OR-HMI-IM  │ IM多媒体通道                   │🔵draft │ 陈方思   │   │
│  └────────────┴────────────────────────────────┴────────┴───────────┘   │
│                                                                           │
│  ▌ 里程碑燃尽图                              [周▾] [2026-06 ◀ ▶]       │
│     100% |●                                                               │
│      75% |  ●─●                 ←计划线                                 │
│      50% |      ●─●─●           ─实际线                                 │
│      25% |              ●─●─●                                           │
│       0% └──────────────────────────────                                 │
│           05-26  06-01  06-08  06-15  06-17(今天)                       │
└──────────────────────────────────────────────────────────────────────────┘
```

#### UI 设计：项目看板——业务视图（FT 进度，W9补充）

> 集成评审 C-20260617103705665（WARN）：没看到业务视图。

```
┌──────────────────────────────────────────────────────────────────────────┐
│ [vcompany]  项目看板 · vcompany-v1  [业务视图]         [新建需求工单 +]  │
├──────────────────────────────────────────────────────────────────────────┤
│  ▌ FT 完成率总览   (27 FTs · 完成 12 · 进行中 9 · 待开始 6)             │
│  ████████████▌            44%  完成                                      │
│                                                                           │
│  ▌ FT 进度列表                          [筛选▾] [功能域▾] [OR▾]         │
│  ┌─────────────────────────────────────────────────────────────────┐    │
│  │ 功能域: 公司建立                                                  │    │
│  │ ┌──┬────────────────────┬────┬──────────────┬────────────────┐ │    │
│  │ │状│ FT 名称            │OR  │ SR完成度      │ 用户验收状态  │ │    │
│  │ ├──┼────────────────────┼────┼──────────────┼────────────────┤ │    │
│  │ │✅│FT-VC-BUILD-001     │VC- │ 3/3 SR      │ ✅ PASS        │ │    │
│  │ │  │IPD仓建立与门径     │001 │ ███████ 100% │ VP已签字      │ │    │
│  │ ├──┼────────────────────┼────┼──────────────┼────────────────┤ │    │
│  │ │🟡│FT-HMI-CONSOLE-001  │HMI │ 2/2 SR      │ 🟡 评审中     │ │    │
│  │ │  │总裁桌面            │001 │ ███████ 100% │ 集成评审BLOCK  │ │    │
│  │ └──┴────────────────────┴────┴──────────────┴────────────────┘ │    │
│  │                                                                  │    │
│  │ 功能域: 工单与执行                                               │    │
│  │ ┌──┬────────────────────┬────┬──────────────┬────────────────┐ │    │
│  │ │✅│FT-DISPATCH-001     │GOV │ 6/6 SR      │ ✅ PASS        │ │    │
│  │ │  │工单统一派发路由    │001 │ ███████ 100% │ 系统工程师签字 │ │    │
│  │ ├──┼────────────────────┼────┼──────────────┼────────────────┤ │    │
│  │ │🔵│FT-HMI-TEAM-BOARD   │HMI │ 0/2 SR      │ ⬜ 待开始      │ │    │
│  │ │  │团队管理看板        │BRD │ ░░░░░░░  0%  │ 未实现        │ │    │
│  │ ├──┼────────────────────┼────┼──────────────┼────────────────┤ │    │
│  │ │🔵│FT-HMI-IM-001       │IM  │ 0/4 SR      │ ⬜ 待开始      │ │    │
│  │ │  │IM多媒体通道        │001 │ ░░░░░░░  0%  │ M1排期        │ │    │
│  │ └──┴────────────────────┴────┴──────────────┴────────────────┘ │    │
│  └─────────────────────────────────────────────────────────────────┘    │
│                                                                           │
│  ▌ SR 明细（点击FT展开）                                                 │
│  ▾ FT-DISPATCH-001                                                       │
│    SR-DISPATCH-NORMAL    ✅ 8/8场景  checker PASS                        │
│    SR-DISPATCH-PREFLIGHT ✅ 8/8场景  checker PASS                        │
│    SR-DISPATCH-GOVAUTH   ✅ 8/8场景  测试通过                            │
│    SR-DISPATCH-BATCH     ✅ 8/8场景  TB-001验证通过                      │
│    SR-DISPATCH-RETRY     ✅ 8/8场景  E1-E3全场景覆盖                     │
│    SR-DISPATCH-CANCEL    ✅ 8/8场景  VP验收通过                          │
└──────────────────────────────────────────────────────────────────────────┘
```

#### UI 设计：项目看板——开发视图（Kanban）

```
┌──────────────────────────────────────────────────────────────────────────┐
│ [vcompany]  项目看板 · vcompany-v1  [开发视图]         [新建AR工单 +]    │
├─────────────────┬───────────────────┬───────────────┬────────────────────┤
│  📋 待开发 (8)  │  🔨 进行中 (5)    │  🔍 待验收(3) │  ✅ 已完成 (12)  │
│─────────────────┼───────────────────┼───────────────┼────────────────────│
│ AR-COMP-CHECKER │ AR-COMP-SCHEDULER │ AR-COMP-GATE  │ AR-COMP-CEREBELLUM│
│ 完成校验器      │ 调度门面           │ 门禁引擎      │ VP小脑监控         │
│ 陈方思 · ~300行 │ 陈小二 · ~600行   │ VP · ~200行   │ VP · ✅ 已运行    │
│ [启动]          │ [查看] [更新]      │ [验收] [详情] │                   │
│─────────────────│                   │               │ AR-COMP-DASHBOARD │
│ AR-COMP-EVOL   │ AR-COMP-SESSION   │ AR-COMP-ISSUE │ 进展看板           │
│ 演进提案引擎    │ 会话预算管理器     │ 问题单状态机  │ VP · ✅ 已运行    │
│ VP · ~500行    │ 陈方思 · ~600行   │ 陈方思 · ~400 │                   │
│ [启动]          │ [更新进度]         │ [提交验收]    │ AR-COMP-BRIDGE    │
│─────────────────│                   │               │ 文件桥路由器       │
│ AR-COMP-MEETIN │ AR-COMP-IDENTITY  │               │ 陈方柱 · ✅运行   │
│ 会议主持编排器  │ 身份与信任边界     │               │                   │
│ 陈方思 · ~700行 │ 陈方思 · ~800行   │               │                   │
│ [启动]          │ [更新进度]         │               │                   │
└─────────────────┴───────────────────┴───────────────┴────────────────────┘
  各列底部: [+ 添加工单]
```

#### UI 设计：项目看板——待办+会议视图

```
┌──────────────────────────────────────────────────────────────────────────┐
│ [vcompany]  项目看板 · vcompany-v1  [待办+会议视图]                      │
├──────────────────────────┬───────────────────────────────────────────────┤
│  📌 待我处理              │  🗓 近期会议                                  │
│  ─────────────────────── │  ─────────────────────────────────────────── │
│  [需签批] TR1 门径 Go     │  2026-06-17 09:00  TR1 集成评审会议           │
│  → 等待2.5h [Go] [No-Go] │  参会：陈方思/陈方柱/陈正孤  主持：陈菩提     │
│                           │  状态：open  [进入会议] [查看议程]            │
│  [需审批] EVOL提案        │                                               │
│  skill_certify ag-X       │  2026-06-16 15:00  Best of N 评审会议         │
│  [Approve] [Hold] [Reject]│  状态：closed  [查看纪要]                     │
│                           │                                               │
│  [需决策] BLOCK 意见回复  │  📋 待关闭事项（来自会议纪要）               │
│  C-20260616xxxxxx         │  ─────────────────────────────────────────── │
│  [查看] [指派修复]         │  [ ] 集成评审会议 决议#1: FT重构              │
│                           │      owner:陈方思  截止:今日  [完成]         │
│  📋 我的工单（陈方思）    │  [ ] 集成评审会议 决议#2: AR定义纠正          │
│  ─────────────────────── │      owner:陈方思  截止:今日  [完成]         │
│  [in_progress] WO-REQ-TR1│  [✅] 集成评审会议 决议#3: 新增术语表         │
│  WO-REQ-TR1-ANALYSIS V1.11│     owner:陈方思  已完成                     │
│                           │                                               │
│  [processing] WO-INFRA-02 │  📞 发起新会议                               │
│  Bridge路由与可观测性     │  ┌────────────────────────────────────────┐  │
│                           │  │ 议题 [                               ]│  │
│  [done] WO-INTERVIEW-v2   │  │ 参会 [+ 添加成员]                     │  │
│  十一问访谈               │  │ 主持 [陈菩提 ▾]  机要 [陈方思 ▾]     │  │
│                           │  │                  [创建会议]            │  │
│                           │  └────────────────────────────────────────┘  │
└──────────────────────────┴───────────────────────────────────────────────┘
```

#### SR-PROJECT-VIEWS · 项目多视图

> **SR功能**：5种项目视图：管理/业务/开发/测试/待办+会议——同一数据，不同角度

| 视图 | 展示内容 | 目标用户 | 关键指标 |
|------|---------|---------|---------|
| **管理视图** | OR完成率+门径状态（CDCP/TR1/DCP2 进度）+里程碑燃尽图+成本总览 | 总裁/VP | OR完成%/当前门径/下一里程碑 |
| **业务视图** | FT完成率+每个FT下SR状态+用户验收状态 | 总裁/VP/PO | FT完成率/验收通过% |
| **开发视图** | AR工单进度（每个AR的开发状态/负责人/剩余估算）+代码review状态 | 开发/架构 | AR完成数/阻塞数/剩余Token |
| **测试视图** | 验收用例执行进度+缺陷数+gate状态（checker/role_gate） | 测试/QA | 用例通过率/P0缺陷数/gate状态 |
| **待办+会议视图** | 当前待签批工单+近期会议纪要+未关闭决议待办 | 全体 | 待签批N条/待办N条/未解决分歧N条 |

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| PROJ-01 | 选择管理视图 | GET /dashboard/project?view=management | 读 tr1-or-list/ipd-gate记录/cost-ledger | OR完成率饼图+门径时间线+成本趋势 |
| PROJ-02 | 选择业务视图 | GET /dashboard/project?view=business | 读 work-orders（WO-REQ-*/WO-DESIGN-*）+ reviews | FT列表+每FT下SR完成状态 |
| PROJ-03 | 选择开发视图 | GET /dashboard/project?view=dev | 读 work-orders（WO-DEV-*）+ AR列表 | AR工单看板（todo/in_progress/done/blocked）|
| PROJ-04 | 选择测试视图 | GET /dashboard/project?view=test | 读 work-orders（WO-QA-*）+ checker结果 + gate状态 | 验收状态表+缺陷列表+gate覆盖率 |
| PROJ-05 | 选择待办+会议视图 | GET /dashboard/project?view=todo | 读 gate 待签批 + meetings/minutes + ISSUE open | 待签批工单+会议列表+未关闭待办 |
| PROJ-06 | 工单状态跳转 | 点击看板中工单 | 跳转到工单详情 | 工单完整信息+相关OR/AR/ISSUE |

---

### FT-HMI-CLI-SDK-001 · CLI/SDK 接口——命令行和编程接口，支持二次开发（OR-HMI-BOARD-001）

> **功能概述**：除 Web 看板外，系统提供 CLI（`vc-cli`）和 Python SDK（`vc-sdk`）两种接口——运维人员可以通过命令行查询状态和创建工单，开发者可以通过 SDK 将 vcompany 数据集成到其他系统或工具。

#### UI 设计：CLI 界面示例

```bash
# 查看团队状态
$ vc-cli board team --role syseng

  vcompany 团队管理  (2026-06-17 08:45)
  ═══════════════════════════════════════════════════════════
  角色: syseng (系统工程师)

  ID              状态    能力  本月成本  当前任务
  ─────────────── ─────── ──── ──────── ──────────────────
  ag-chenfangsi   ✅在线  L1   ¥8.2     WO-REQ-TR1 (进行中)
  ag-chenfangduan ⭕离线  L0   ¥0.3     无

  总计: 2 人 / 在线 1 人

# 创建工单（交互式）
$ vc-cli wo create --template WO-ISSUE-FIX --assignee ag-chenfangsi

  创建工单 (WO-ISSUE-FIX)
  ─────────────────────────────────
  目标AG:       ag-chenfangsi ✓
  关联ISSUE:    [输入ISSUE ID，回车跳过] > ISSUE-20260614-002
  优先级:       [P0/P1/P2/P3] > P0
  任务描述:     > 修复CURSOR2保护模式下Sonnet不显示问题
  验收标准:     > 1. Agent/Edit下拉可见Sonnet
                > 2. [回车完成]

  ─────────────────────────────────
  草稿预览:
    WO类型: WO-ISSUE-FIX
    目标AG: ag-chenfangsi
    优先级: P0
    描述: 修复CURSOR2保护模式下Sonnet不显示问题
    验收: 1. Agent/Edit下拉可见Sonnet

  确认提交? [Y/n] > Y
  ✅ 工单已创建: WO-ISSUE-20260617-001
  → 已通过 dispatcher 接受

# 查看工单状态
$ vc-cli wo list --status blocked

  阻塞中的工单 (2条)
  ═══════════════════════════════════════════════════════════
  WO-DEV-HEARTBEAT-WO-V1    dev  [blocked]  等待: WO-VERIFY-001
  WO-INFRA-BRIDGE-02        infra [blocked] 等待: VP决策
```

#### SR-CLI-COMMANDS · CLI 命令接口

> **SR功能**：`vc-cli` 命令行工具，支持查询看板数据、创建工单、查看AG状态

| 命令 | 描述 | 示例 | 输出 |
|------|------|------|------|
| `vc-cli board team` | 查看团队看板 | `vc-cli board team --filter role=syseng` | 团队成员列表（表格）|
| `vc-cli board project` | 查看项目看板 | `vc-cli board project --view management` | 管理视图指标 |
| `vc-cli ag status` | 查看AG状态 | `vc-cli ag status --id ag-chenfangsi` | AG完整档案 |
| `vc-cli wo create` | 创建工单 | `vc-cli wo create --template WO-ISSUE-FIX --assignee ag-chenfangsi` | 工单草稿→确认→创建 |
| `vc-cli wo list` | 查看工单列表 | `vc-cli wo list --status in_progress` | 工单列表 |
| `vc-cli gate status` | 查看门禁状态 | `vc-cli gate status --gate TR1` | gate当前状态+待签批项 |
| `vc-cli cost daily` | 查看今日成本 | `vc-cli cost daily` | 按AG/taskType分组成本 |

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| CLI-01 | VP用CLI创建工单 | `vc-cli wo create --template WO-ISSUE-FIX` | 显示模板参数提示→VP填写→显示草稿→确认 | 工单写入work-orders/→dispatcher接受（INV-1）|
| CLI-02 | 运维查看AG状态 | `vc-cli ag status --all` | 读roster+team-channel-health | 所有AG状态表格 |
| CLI-03 | 批量查询工单 | `vc-cli wo list --assignee ag-X --status blocked` | 读work-orders过滤 | blocked工单列表 |
| CLI-04 | CLI命令失败处理 | 无效参数或数据文件不存在 | 输出清晰错误信息+建议命令 | `Error: AG 'ag-X' not found. Use 'vc-cli ag list' to see available AGs.` |

#### SR-SDK-INTERFACE · Python SDK 接口

> **SR功能**：`vc-sdk` Python包，允许开发者编程访问vcompany数据和创建工单

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| SDK-01 | 读取AG能力矩阵 | `sdk.agents.get_capability_matrix()` | 读capability-matrix.json | AG能力字典 `{ag_id: {level, skills, cost}}` |
| SDK-02 | 查询工单列表 | `sdk.workorders.list(status='in_progress')` | 读work-orders/*.json过滤 | 工单列表对象 |
| SDK-03 | 创建工单 | `sdk.workorders.create(template='WO-ISSUE-FIX', assignee='ag-X', desc='...')` | 生成工单JSON→dispatcher接受（INV-1）| 工单ID |
| SDK-04 | 订阅事件 | `sdk.events.subscribe(event_type='P0_ISSUE')` | 监听P0 ISSUE写入 | 触发回调函数 |
| SDK-05 | SDK 认证 | SDK调用须提供API Key或本地凭证 | 校验凭证→授权（INV-5）| 未授权→拒绝 |

---

### FT-HMI-WO-UNIFIED-001 · 工单创建统一规范——跨通道一致模板和校验（OR-HMI-WO-UNIFIED-001）

> **功能概述**（总裁 2026-06-17：聊天/看板/VP控制台创建工单应统一规范；现有原型作参考基线）：无论用户通过哪个通道（聊天窗口/看板界面/VP控制台/CLI/IM语音）创建工单，看到的模板字段、校验规则、草稿流程、提交接口完全一致——同一模板库，同一校验规则，同一dispatcher入口。

#### UI 设计：工单创建——统一界面（跨聊天/看板/CLI触发相同界面）

```
┌──────────────────────────────────────────────────────────────────────────┐
│  创建工单    ← 无论从哪个通道触发，界面完全一致         [✕]              │
│  ──────────────────────────────────────────────────────────────────────  │
│  STEP 1  选择模板                         [搜索模板...]                  │
│                                                                           │
│  常用模板:                                                                │
│  ┌────────────┐ ┌────────────┐ ┌────────────┐ ┌────────────┐            │
│  │📋 问题修复 │ │📝 需求分析 │ │🏗 设计任务 │ │🔍 评审任务 │            │
│  │WO-ISSUE-FIX│ │WO-REQ-*   │ │WO-DESIGN-* │ │WO-REVIEW-* │            │
│  └────────────┘ └────────────┘ └────────────┘ └────────────┘            │
│  [查看所有模板  ▾]                                                        │
│  ──────────────────────────────────────────────────────────────────────  │
│  STEP 2  填写工单字段    (模板: WO-ISSUE-FIX)                           │
│                                                                           │
│  WO类型 *         [WO-ISSUE-FIX                    ▾]                   │
│  目标AG *         [选择或搜索 AG...                ▾] ← 下拉/搜索        │
│  关联ISSUE        [ISSUE-20260616-002 ▾]               ← 可选            │
│  优先级 *         (●P0) (○P1) (○P2) (○P3)                               │
│  任务描述 *       ┌─────────────────────────────────────────────────┐   │
│                   │ (从聊天/语音识别自动填充，可编辑)                 │   │
│                   │                                                  │   │
│                   └─────────────────────────────────────────────────┘   │
│  验收标准 *       ┌─────────────────────────────────────────────────┐   │
│                   │ 1. ...                                           │   │
│                   │ 2. ...                                           │   │
│                   └─────────────────────────────────────────────────┘   │
│  截止日期         [────日期选择器────📅]   预估Token [___]               │
│  依赖WO           [无依赖 ▾]                [+ 添加]                     │
│  附件             [📎 上传图片/截图]         (支持拖拽)                  │
│  ──────────────────────────────────────────────────────────────────────  │
│  STEP 3  校验和提交                                                       │
│                                                                           │
│  校验结果:   ✅WO类型  ✅目标AG  ✅任务描述  ✅验收标准                  │
│              ⚠ 预估Token未填（建议填写，不强制）                         │
│                                                                           │
│  [保存草稿]    [预览工单]    [提交 →]                                    │
│  草稿自动保存到 data/wo-drafts/（所有通道可见）                          │
└──────────────────────────────────────────────────────────────────────────┘
```

#### SR-WO-TEMPLATE-UNIFIED · 统一WO模板库与跨通道草稿

> **SR功能**：所有通道共享同一WO模板库（data/wo-templates/），草稿跨通道共享，模板变更一处生效全部通道

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| WOU-01 | 聊天创建工单 | VP输入自然语言指令 | 系统识别意图→选择最匹配模板→弹出与看板相同的填写界面 | 统一工单填写界面（所有通道一致）|
| WOU-02 | 看板创建工单 | VP点击"新建工单"按钮 | 弹出模板选择器→选择后展示字段→与聊天弹出的界面字段完全相同 | 同WOU-01界面 |
| WOU-03 | CLI创建工单 | `vc-cli wo create --template WO-ISSUE-FIX` | 命令行逐步提示字段（与模板字段一致）| 同样的四要素校验结果 |
| WOU-04 | 跨通道草稿共享 | VP在聊天创建草稿→未提交→切换到看板 | 草稿写入data/wo-drafts/；所有通道轮询drafts/ | 看板显示"继续上次的草稿"；字段已填 |
| WOU-05 | 模板变更自动生效 | 管理员更新模板库 | 所有通道读同一data/wo-templates/；无需各通道单独更新 | 变更后所有通道立即使用新模板 |
| WOU-06 | 校验规则一致性 | 任何通道提交WO草稿 | dispatcher层统一校验（四要素+格式）；通道层只做格式转换 | 校验FAIL→提示缺失字段；通道无关 |
| WOU-07 | 语音通道模板填写 | 语音输入工单各字段 | STT将语音转文字→填充对应模板字段→显示预览 | 预览与文字/看板通道格式相同 |

---

### FT-HMI-IM-001 · IM 多媒体通道——文字/语音/图像/视频（OR-HMI-IM-001）

> **功能概述**（总裁 2026-06-17：和AG交流不一定文字效率最高，语音/图像/视频有时更高效）：提供统一的 IM 通道框架，用户按场景选最自然的输入模态——文字用于精确命令，语音用于快速查询和移动场景，图像用于视觉需求说明，视频用于复杂流程演示。系统自动识别输入类型并路由到合适的处理模型，输出支持文字/语音/图像混合。

#### UI 设计：IM 多媒体通道界面

```
┌──────────────────────────────────────────────────────────────────────────┐
│  💬 IM 通道    [陈菩提] ←→ [vcompany AG]               [最小化] [✕]    │
│  ──────────────────────────────────────────────────────────────────────  │
│  消息记录区                                                               │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  09:23  陈菩提                                                    │   │
│  │  ┌─────────────────────────────────────────────────────────────┐ │   │
│  │  │ 🖼 [截图: Cursor模型下拉截图.png]  今天Sonnet还是不显示        │ │   │
│  │  └─────────────────────────────────────────────────────────────┘ │   │
│  │                                                                    │   │
│  │  09:23  vcompany AG                                        [复制] │   │
│  │  ┌─────────────────────────────────────────────────────────────┐ │   │
│  │  │ 根据截图分析：看板显示catalogModelId=default，Sonnet不在列   │ │   │
│  │  │ 表。建议：                                                    │ │   │
│  │  │ 1. 执行 `ecs-go.ps1 restore-env`                            │ │   │
│  │  │ [创建工单: WO-ISSUE-FIX · 陈方思]   [已有ISSUE-002]         │ │   │
│  │  └─────────────────────────────────────────────────────────────┘ │   │
│  │                                                                    │   │
│  │  09:35  陈菩提                                                    │   │
│  │  ┌─────────────────────────────────────────────────────────────┐ │   │
│  │  │ 🎤 [语音 0:12] "今天成本超标了吗"                            │ │   │
│  │  └─────────────────────────────────────────────────────────────┘ │   │
│  │                                                                    │   │
│  │  09:35  vcompany AG                                               │   │
│  │  ┌─────────────────────────────────────────────────────────────┐ │   │
│  │  │ 🔊 [语音回复] + 文字: 今日成本¥28.4，未超标(cap=¥50)        │ │   │
│  │  │ 最大开销: 陈方柱deep_review×3 = ¥18.2                       │ │   │
│  │  └─────────────────────────────────────────────────────────────┘ │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                                                                           │
│  输入区                                                                   │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │ 输入消息... (支持 @ 提及 AG)                     [Enter发送]    │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                                                                           │
│  多媒体输入工具栏:                                                        │
│  [🎤 语音] [🖼 图片/截图] [📹 视频] [📋 创建工单] [📎 附件] [😀 表情] │
│                                                                           │
│  语音录制中:  ████████████  0:08  [停止] [取消]                         │
│  (停止后显示波形 → 确认发送 or 重录)                                     │
│                                                                           │
│  图片预览 (上传后):                                                       │
│  ┌──────────────────────────────────────────────────────────────────┐   │
│  │  [图片缩略图]  描述这张图: [输入说明...]  [发送] [取消]          │   │
│  └──────────────────────────────────────────────────────────────────┘   │
│                                                                           │
│  💡 快捷指令: /成本 /状态 /工单 /帮助                                   │
└──────────────────────────────────────────────────────────────────────────┘
```

#### SR-IM-TEXT · 文字通道（统一到IM框架）

> **SR功能**：现有文字聊天统一到IM通道框架，与其他模态使用同一会话管理和路由机制

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| IM-T-01 | 文字查询 | VP输入"今天成本超标了吗" | IM路由→0-LLM查询cost-ledger | 文字回复"今日成本X，未超标/超标Y" |
| IM-T-02 | 文字创建工单 | VP输入"给陈方思创建TR2分解工单" | IM识别意图→触发WOU-01统一创建流程 | 弹出统一模板界面 |
| IM-T-03 | 文字查看状态 | "当前有哪些blocked工单" | IM路由→读work-orders过滤 | 表格或列表形式返回 |

#### SR-IM-VOICE · 语音通道（M1引入）

> **SR功能**：语音输入→STT→AG处理→TTS输出，适合移动场景和快速查询

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| IM-V-01 | 语音查询状态 | 录音"今天成本超标了吗" | STT转文字→路由到cost-ledger查询→TTS合成回答 | 语音回复（含关键数字）；同时显示文字版 |
| IM-V-02 | 语音创建工单 | 录音"给陈方思创建P1问题单，描述是XXX" | STT→意图识别→填充WO-ISSUE-FIX模板字段→显示预览 | 文字预览（供确认）；确认后提交 |
| IM-V-03 | 语音指令模糊时 | 录音指令不够清晰 | 系统识别歧义→文字提问澄清 | 文字追问"您是要创建X还是Y类型工单？" |
| IM-V-04 | 语音通道不可用 | STT服务故障 | 降级到文字输入，提示语音服务不可用 | "语音服务暂时不可用，请使用文字输入" |
| IM-V-05 | 复杂操作语音确认 | 语音指令触发删除/重置等高危操作 | 不自动执行，文字显示操作详情要求文字或按钮确认（INV-4）| "您要执行[操作X]，请点击确认按钮" |

#### SR-IM-IMAGE · 图像通道（M1引入）

> **SR功能**：图像输入（截图/照片/设计稿/架构图）→视觉模型分析→结构化回复或操作建议

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| IM-I-01 | 截图错误界面 | 上传错误截图 | 视觉模型分析截图→识别错误类型/位置/可能原因 | 文字分析报告+建议工单草稿 |
| IM-I-02 | 上传UI设计稿 | 上传界面设计图 | 视觉模型分析→识别界面元素/布局/风格 | "根据设计稿，建议修改以下看板元素：..." |
| IM-I-03 | 上传架构图 | 上传手绘或工具生成的架构图 | 视觉模型分析架构→与现有文档对比→提出不一致项 | 文字分析+差异对比 |
| IM-I-04 | 图像内容隐私 | 上传含敏感信息的截图 | 检测敏感内容（如密钥/密码）→提示脱敏→数据不留存 | "检测到可能的敏感信息，建议处理后重新上传" |
| IM-I-05 | 图像+文字组合 | 上传截图+"请根据这个改进XX" | 视觉模型+文字指令联合理解 | 综合图文指令的回复 |

#### SR-IM-VIDEO · 视频通道（M1引入）

> **SR功能**：视频录制（屏幕录制/摄像头录制）→视频理解模型→结构化分析（bug复现步骤/交互流程演示等）

| 场景ID | 触发/前置 | 输入 | 系统行为 | 输出 |
|--------|-----------|------|---------|------|
| IM-VD-01 | 录制bug复现步骤 | 上传屏幕录制视频 | 视频理解→分析操作序列→提取步骤→生成问题单草稿 | 问题单草稿（含复现步骤）+视频时间戳标注 |
| IM-VD-02 | 演示期望的交互流程 | 上传原型演示视频 | 视频理解→分析UI交互序列→转化为需求描述 | 结构化需求描述草稿（供SR填写参考）|
| IM-VD-03 | 视频过长分段处理 | 上传>5分钟视频 | 按场景切分→分段分析→合并摘要 | 分段摘要+全局摘要 |
| IM-VD-04 | 视频+语音说明 | 视频含讲解语音 | 视频帧分析+语音轨道STT→联合理解 | 文字描述"视频中在X时刻操作了Y，讲解提到Z" |
| IM-VD-05 | 视频处理成本控制 | 视频分析任务提交 | 估算成本→超过配置阈值时提示用户确认 | 成本确认提示；确认后才开始处理（INV-2+INV-4）|

---

## 场景覆盖统计

| 组别 | FT ID | SR数 | 场景数 |
|------|-------|------|--------|
| L1决策治理 | FT-VC-BUILD-001 | 3 | 24 |
| L1决策治理 | FT-HMI-CONSOLE-001 | 2 | 16 |
| L2经营·控制 | FT-DISPATCH-001 | 6 | 48 |
| L2经营·控制 | FT-VERIFY-DUAL-001 | 6 | 48 |
| L2经营·控制 | FT-WO-DAG-ADVANCE-001 | 1 | 8 |
| L2经营·控制 | FT-MEETING-001 | 6 | 60 |
| L2经营·控制 | FT-SESSION-BUDGET-001 | 1 | 8 |
| L2经营·管理 | FT-COST-CONTROL-001 | 1 | 8 |
| L2经营·管理 | FT-VP-ROUTINE-001 | 1 | 8 |
| L2经营·管理 | FT-GATE-ENGINE-001 | 1 | 8 |
| L2经营·管理 | FT-EVOL-HUMAN-001 | 1 | 8 |
| L3业务执行 | FT-TASK-EXECUTE-001 | 1 | 8 |
| L3业务执行 | FT-ISSUE-FSM-001 | 1 | 8 |
| L3业务执行 | FT-REVIEW-ROUND-001 | 1 | 8 |
| L5运行基座 | FT-TRIGGER-WAKE-001 | 1 | 8 |
| L5运行基座 | FT-RUNTIME-ROUTE-001 | 1 | 8 |
| L5运行基座 | FT-CROSS-HOST-001 | 6 | 60 |
| 横切 | FT-MFLOW-001 | 1 | 6 |
| 横切 | FT-TOOLCHAIN-001 | 1 | 6 |
| **合计** | **19 FTs** | **43 SRs** | **368场景** |

> 注：FT-DISPATCH-001和FT-VERIFY-DUAL-001来自Best of N候选稿A（每SR 8场景），FT-MEETING-001和FT-CROSS-HOST-001来自候选稿B（每SR 10场景），其余15个FT直接从架构V4.0推导撰写。所有FT均覆盖主流/错误流（E1-E5/INV违反）/边界/降级/运维场景。

---

## 3. 非功能性需求设计

> **三面分布原则**（P2响应）：质量属性分布在三面实现，不单列为"面"——管理面承载成本/治理/可观测；控制面承载调度纪律/可靠/可扩展；数据面承载可测试/可部署。每条 NFR 标注**落点（层/面）**。
>
> **NFR 格式**：设计原则 + 备选与取舍 + 降级策略 + 场景 IPO + 度量基准 + **关联SR/FT编号**（B6，集成评审 C-20260616151636931：NFR 的输出和功能需求一样要有 SR/AR 方案，重复的提供编号）。
>
> **说明**：NFR 的设计方案已体现在 §2 各 FT 的 SR 中（SR 是系统级需求，覆盖功能性和非功能性场景）；本节每个 NFR 标注关联的 FT/SR 编号，避免重复。

---

### 业界系统设计 NFR CHECKLIST（第二篇 §3 必填）

| 规范 ID | NFR项 | 处置 | 证据章节 |
|---------|-------|------|---------|
| Q-NFR-001 | NFR测量指标与验收口径（ISO/IEC 25010）| follow | §3每节度量基准 |
| Q-REL-001 | 可靠性——重试预算/幂等 | follow | §3.2 |
| Q-OBS-001 | 可观测性 | follow | §3.3 |
| Q-SEC-001 | 安全——签批分离/审计留痕 | follow | §3.4/§3.12 |
| Q-COST-001 | 成本可观测——TOKEN/订阅纪律 | follow | §3.1 |
| Q-TEST-001 | 可验证性——机读gate/artifactOk | follow | §3.7 |

---

### 3.1 NFR-COST · 成本/TOKEN 控制

> **落点**：L2经营管理·管理面（cost-ledger + vp-console）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可靠性/成本 |
| 设计原则 | 贵资源成本 = O(深度任务数)非 O(时间)（INV-2铁律）；巡检脚本 0 LLM；VP 仅在异常时消耗 IDE；spawn 失败 billable=false；阈值引配置真源 `data/ag-cost-config.json` |
| 备选与取舍 | A:全局TOKEN限额（简单但无法按AG/taskType分析）；**B:按AG+taskType+billable归因UsageEvent（选定）**；C:实时费用流（依赖供应商API，M0不满足）。选B：可审计、可按AG停止、可离线分析，M0规模够用 |
| 降级策略 | cost-ledger不可用→UsageEvent写入重试队列（非阻塞执行）；日报生成失败→写ISSUE但不阻塞业务；配额API不可达→降级用UsageEvent估算，标ESTIMATED |
| 场景 | 每日TOKEN累积超dailyBudgetCny（引`data/ag-cost-config.json`) |
| 输入 | usage-events.jsonl每条事件；ag-cost-summary.json；Cursor配额API |
| 处理 | vp-cerebellum 0-LLM累加日成本→超soft_cap(配置)预警→超hard_cap(配置)停billable spawn+写ISSUE+唤醒VP |
| 输出 | data/ops/vp-daily-report-{date}.json含成本分组摘要；Cursor配额auto/API/合计%可见；ISSUE自动创建 |
| 度量基准 | 超dailyBudgetCny(配置) 必有ISSUE创建，延迟≤1巡检周期；空转窗口TOKEN=0（INV-2验证）；巡检脚本CPU<1%；失败attempt全部billable=false（无漏计）；日报生成成功率100%（失败写ISSUE兜底）|
| **关联SR/FT** | §2 FT-COST-CONTROL-001（SR-COST-ACCOUNTING）；§2 FT-VP-ROUTINE-001（SR-VP-COST）；§8 AR-COMP-COST-001 |

### 3.2 NFR-RELIABILITY · 可靠性与重试

> **落点**：L2经营管理·控制面（dispatcher/wo-dag）+ L5运行基座·数据面（runtime-adapter）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可靠性 / OR-DFX-001 |
| 设计原则 | E1-E5分类处理；maxAttempts引配置真源；fail-closed防无限重试；失败billable=false；outbox以taskId幂等 |
| 备选与取舍 | A:全局重试（无法按错误类型区分）；**B:按E1-E5分类+指数退避（选定）**；C:断路器模式（M1引入）。选B：错误可分析，失败不计费，幂等不双发 |
| 降级策略 | E3（IDE不可达）：保留inbox等恢复，不伪造完成（DEBT-01）；E4（网络分区）：fail-closed标PENDING_MANUAL；全部E类超maxAttempts→ISSUE自动升级VP |
| 场景 | spawn失败→指数退避→重试→超maxAttempts(配置) |
| 输入 | spawn请求，maxAttempts配置，E1-E5故障事件 |
| 处理 | 按故障类型分支→指数退避(base_wait×2^attempt，引配置)→超限fail-closed→billable=false→写ISSUE |
| 输出 | roster.reliability.status；usage-events标billable=false；ISSUE自动创建 |
| 度量基准 | 无无限spawn（每次重试可审计）；失败attempt全部billable=false（0例外）；E1-E5各类有独立ISSUE分级；maxAttempts耗尽到ISSUE创建延迟≤1轮询周期；同taskId重复invoke只执行1次（幂等）|
| **关联SR/FT** | §2 FT-DISPATCH-001（SR-DISPATCH-RETRY）；§2 FT-TASK-EXECUTE-001（SR-TN-07 spawn失败超限）；§8 AR-COMP-SCHEDULER-001（失败处理）|

### 3.3 NFR-OBSERVABILITY · 可观测性

> **落点**：L2经营管理·管理面（dashboard/vp-console）+ L4能力资源·管理面（健康信号）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可观测 / OR-HMI-001 |
| 设计原则 | 健康/用量/门禁信号均可机读；看板无404；信号采集0-LLM；信号真源版本化（INV-3）；每个观测点有单一真源 |
| 备选与取舍 | A:实时推送流（依赖稳定连接）；**B:轮询文件+HTTP静态渲染（选定）**；C:Prometheus/Grafana（M0过重）。选B：0外部依赖、0额外TOKEN |
| 降级策略 | dashboard-serve宕机→systemd重启；数据文件过期→显示stale警告而非空白；健康文件写入失败→写ISSUE但不阻塞业务 |
| 场景 | 总裁/VP查团建状态/成本/异常 |
| 输入 | HTTP GET请求（看板）/ vp-cerebellum 0-LLM读数据文件 |
| 处理 | dashboard-serve读本地JSON→渲染HTML；vp-cerebellum周期读UsageEvent/health/ISSUE |
| 输出 | 燃尽图/team-admin/QA/cost页均HTTP可访问；vp-daily-report含五类巡检 |
| 度量基准 | 看板0个404（MQ-5 SLO）；dashboard响应<配置超时（预期<2s，本地IO）；P0 ISSUE从发现到VP唤醒≤1巡检周期（MQ-1 SLO）；信号时效性：上一巡检周期内的数据；AgentHealth文件超期标stale |
| **关联SR/FT** | §2 FT-HMI-CONSOLE-001（SR-HMI-PROGRESS）；§2 FT-VP-ROUTINE-001（SR-VP-DAILY-REPORT）；§8 AR-COMP-DASHBOARD-001 |

### 3.4 NFR-DISCIPLINE · 纪律与安全

> **落点**：L2经营管理·控制面（dispatcher INV-1）+ L5运行基座·管理面（identity-trust）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §2.2 Out / §3.2 约束 |
| 设计原则 | Hub-Spoke编排（INV-1）：唯一dispatch入口；fail-closed（INV-5）：未知类型/未认证/伪造默认拒；最小权限：president_order仅看板写入；跨机信任域白名单；历史审计：状态变更append-only（INV-3）|
| 备选与取舍 | A:纯文档约定（已发生越权ISSUE-20260612-003）；**B:ag-constraints.json机读+dispatcher鉴权+audit log（选定）**。选B：可审计、可扩展、有教训 |
| 降级策略 | dispatcher鉴权不可用→fail-closed（禁止所有dispatch，宁停业务不放行）；identity-trust不可用→跨机接入全拒（INV-5）；横向调用频繁→速率限制+节点临时隔离（BoN SC-LAT-09）|
| 场景 | 非PO AG尝试横向dispatch；跨机AG尝试横向调用 |
| 输入 | bridge_enqueue/dispatch调用，caller身份 |
| 处理 | dispatcher鉴权：caller≠PO→NO_CROSS_AG_DISPATCH拦截；连续越权N次(配置)→P1 ISSUE+CL-3升级 |
| 输出 | dispatch被阻断；ISSUE自动登记；审计日志append-only |
| 度量基准 | 越权dispatch拦截率=100%；连续N次越权→P1 ISSUE时延≤1巡检周期；横向调用异常超速率→节点隔离自动触发；审计日志完整（状态变更与audit条目1:1）|
| **关联SR/FT** | §2 FT-DISPATCH-001（SR-DISPATCH-GOVAUTH）；§2 FT-CROSS-HOST-001（SR-CROSSHOST-LATERAL）；§8 AR-COMP-GATE-001 |

---

### 3.5 NFR-PERFORMANCE · 性能与延迟

> **落点**：L2经营管理·管理面（vp-console/dashboard观测）+ L5运行基座·控制面（trigger-plane延迟）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可靠性（OR-DFX-001/OR-CONTEXT-001）|
| 设计原则 | 巡检0-LLM；看板本地文件IO响应快；事件门控（INV-2）保证贵资源按需不空转；深审任务延迟可接受（走文件桥，非同步HTTP）；性能目标引配置真源（P4响应）|
| 备选与取舍 | 看板A:实时推送（依赖持久连接）；**B:轮询+静态渲染（选定）**。深审延迟A:同步等待（阻塞）；**B:异步文件桥+事件门控（选定）**，成本=O(任务数)非O(时间) |
| 降级策略 | dashboard响应超阈值→异步渲染+部分返回；trigger-plane poll周期延长→唤醒延迟增加（告警但不失败）；capabilities超时→降级使用缓存descriptor |
| 场景 | 总裁打开dashboard页面；deep_review任务等待时延 |
| 输入 | HTTP GET /:port/；deep_review dispatch请求 |
| 处理 | dashboard-serve读本地JSON→渲染返回；dispatcher→trigger-plane→emit哨兵→IDE session唤醒 |
| 输出 | 看板页响应；AG IDE会话收到任务 |
| 度量基准 | dashboard响应<配置响应超时（本地文件，预期<2s）；spawn触发到AG收到工单<配置触发延迟（预期<30s）；空转窗口TOKEN=0；vp-cerebellum单次巡检CPU<配置CPU上限；capabilities缓存命中率>配置命中阈值 |
| **关联SR/FT** | §2 FT-HMI-CONSOLE-001（SR-HMI-PROGRESS PROG-07）；§2 FT-TRIGGER-WAKE-001（SR-WAKE-NORMAL WN-03空闲零Token）；§2 FT-RUNTIME-ROUTE-001（SR-ROUTE-CAPABILITY RC-04降级）|

---

### 3.6 NFR-MAINTAINABILITY · 可维护性

> **落点**：L4能力资源·管理面（roster/registry数据层）+ L2控制面（wo-dag配置化）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5 可维护 |
| 设计原则 | 配置优于硬编码（A7变化轴）；新增AG零脚本改动；所有路径经config引用；元素命名有意义名+稳定id（P8响应）|
| 备选与取舍 | A:代码内硬编码成员/路由（已造成ISSUE-20260612-003）；**B:JSON配置化（选定）**。选B：零代码变更加AG、可git diff/回滚 |
| 降级策略 | config文件损坏→contract-gate CI拦截；路径引用错误→启动时检查FAIL而不是运行时崩溃 |
| 场景 | 新AG加入团建 |
| 输入 | WO DAG members新增memberId；roster.json新增条目 |
| 处理 | 零脚本改动；checker按taskType验证不依赖memberId；dispatcher读roster自动包含新AG |
| 输出 | 新AG可被调度和验收 |
| 度量基准 | 新增AG改动文件≤2个；0处硬编码memberId（contract-gate扫描）；配置变更须contract-gate PASS；元素名与架构V4.0 §5.2一致（P8）|
| **关联SR/FT** | §2 FT-TASK-EXECUTE-001（SR-TN-08新AG零改动）；§2 FT-VERIFY-DUAL-001（SR-VFN-08新AG自动适配）；§8 AR-COMP-GATE-001 |

---

### 3.7 NFR-TESTABILITY · 可测试性

> **落点**：L2控制面（checker纯函数）+ L3数据面（deliverable-store schema）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §4 R-12 / OR-VERIFY-001 |
| 设计原则 | Checker.verify为纯函数（无IO副作用，A4变化轴）；spec-run plan可离线执行（无LLM）；gate命令可在CI独立运行；验收标准机器可执行或人工直接复现（GSD must-haves格式）|
| 备选与取舍 | A:端到端集成测试（慢、依赖运行环境）；**B:纯函数单测+gate-CI（选定）**。两者组合：单测覆盖Checker，gate覆盖系统级契约，wake-replay-gate覆盖唤醒/重放（DEBT-01）|
| 降级策略 | 单测CI失败→阻止合入（硬门禁）；gate-engine不可用→人工gate审批（INV-4备案）|
| 场景 | 开发Checker新验证逻辑 |
| 输入 | outbox JSON，taskType；spec-registry条目 |
| 处理 | pytest tests/test_task_type_checker.py正例/反例；spec-run plan离线输出 |
| 输出 | 测试结果PASS/FAIL；无副作用；gate exit_code |
| 度量基准 | checker-unit gate：正例PASS+反例FAIL（100%通过）；spec-verify-policy-gate：缺script必有显式defer（0例外）；contract-gate：0违规；wake-replay-gate（DEBT-01，待补脚本排TR2）|
| **关联SR/FT** | §2 FT-VERIFY-DUAL-001（SR-VERIFY-HEADLESS、SR-VERIFY-REGISTRY-GATE）；§2 FT-GATE-ENGINE-001（SR-GD-01 role_gate）；§8 AR-COMP-CHECKER-001 |

---

### 3.8 NFR-DEPLOYABILITY · 可部署/可复制性

> **落点**：L1决策治理·管理面（ipd-gate）+ L5运行基座·管理面（daemon-comms守护）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5A OR-VC-BOOTSTRAP-001 |
| 设计原则 | 第二用户可clone仓后按bootstrap checklist配置并运行（M0不承诺一键SaaS）；secrets仅.env示例不入库；每个checklist步骤有明确验证方式（GSD must-haves格式）；基座守护systemd Restart=always |
| 备选与取舍 | A:一键SaaS脚本（总裁R-18明确否决M0）；**B:逐步checklist+分步验证（选定）**；C:容器化（M0不必要）。选B：透明可排错、逐步可验证 |
| 降级策略 | 某步骤失败→checklist标FAIL+明确错误信息；不允许跳步继续；M1向导排入PDCP backlog |
| 场景 | 第二用户clone vcompany仓并启动 |
| 输入 | git clone + .env配置 + VC-bootstrap-checklist_M0.md |
| 处理 | checklist每步有命令+验证方式；systemd unit可跑；看板HTTP可访问 |
| 输出 | M0功能可用；bootstrap结果可勾选 |
| 度量基准 | checklist每项有"验证方式"列（无主观"感觉可用"）；systemd服务restart<配置恢复超时；M1一键向导条目进入PDCP排期 |
| **关联SR/FT** | §2 FT-VC-BUILD-001（SR-VC-DASHBOARD-INIT DASH-07 bootstrap清单）；§2 FT-HMI-CONSOLE-001（SR-HMI-TEAM-MANAGE TEAM-08）；§8 AR-COMP-CEREBELLUM-001 |

---

### 3.9 NFR-CONTEXT-BUDGET · AG 上下文预算

> **落点**：L2经营管理·控制面（session-budget横切）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5A OR-CONTEXT-001 |
| 设计原则 | 路线C混合（总裁决策，P6）：调度层监控"何时"+AG负责"整理什么"；阈值引配置（P4）；session_refresh不打断执行中任务；深审任务独立session（INV-2精神）|
| 备选与取舍 | A:AG内部自感知（LLM无精确context感知）；B:外部强制轮换（不知内容重要性）；**C:混合（选定）**。选C：外部可见+内容质量，职责清晰 |
| 降级策略 | session-budget监控不可用→记录告警但不阻止执行；memory-consolidation摘要失败→session仍关闭但近期记忆.md写告警；新session注入失败→空context启动+告警 |
| 场景 | 某AG session contextTokens超阈值(配置) |
| 输入 | pm-loop读OpenClaw sessions_list contextTokens |
| 处理 | contextTokens>阈值→写session_refresh事件→等当前任务完成→派memory-consolidation→开新session→注入摘要 |
| 输出 | AG在fresh session继续；近期记忆.md更新 |
| 度量基准 | session轮换触发延迟≤1派发周期；近期记忆注入成功率（失败须告警）；deep_review任务session关闭率=100%；摘要TOKEN纳入成本预算（可审计）；会议场景：per-meeting budget独立计量 |
| **关联SR/FT** | §2 FT-SESSION-BUDGET-001（SR-SESSION-MONITOR全8个场景）；§2 FT-MEETING-001（SR-MEETING-BUDGET）；§8 AR-COMP-SESSION-001 |

---

### 3.10 NFR-SCALABILITY · 可扩展性

> **落点**：L2控制面（dispatcher接口冻结）+ L4控制面（runtime-profile/tasktype-registry扩展性）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §4.1 方案对比（M0→M1迁移路径）|
| 设计原则 | 变化轴A1-A10（架构V4.0 §3.5）定义封装边界；IRuntimeAdapter TR1冻结（A1）；新增AG零脚本改动（A7）；路由表只增不改（开放封闭原则）；编排可从ManualPO迁FlowRunner不触发上层改动（A2）|
| 备选与取舍 | A:提前实现FlowRunner（超出TR1范围）；**B:TR1冻结接口+M1替换实现（选定）**。选B：TR1期风险最低，契约隔离变化 |
| 降级策略 | FlowRunner引入失败→回退ManualPO（接口不变）；新AG加入失败→contract-gate拦截（不破坏存量）|
| 场景 | AG从N人扩展至N+M人；ManualPO迁FlowRunner |
| 输入 | 新memberId加入roster；FlowRunner接管编排 |
| 处理 | 新AG：改roster+WO DAG members；迁FlowRunner：替换编排层，IRuntimeAdapter不变 |
| 输出 | 现有AG/工单/验收逻辑不受影响 |
| 度量基准 | 新增AG改动文件≤2个；IRuntimeAdapter接口变更须CCB+OpenSpec propose；M1迁移不触发AR-COMP-CHECKER-001改动；路由表变更只增不改（contract-gate校验）|
| **关联SR/FT** | §2 FT-RUNTIME-ROUTE-001（SR-ROUTE-CAPABILITY RC-04供应商替换）；§2 FT-DISPATCH-001（SR-DISPATCH-NORMAL SC-DISN-01/02路由）；§4 OneTrack §4.2 |

---

### 3.11 NFR-USABILITY · 易用性（总裁/VP人机接口）

> **落点**：L2经营管理·管理面（dashboard/vp-console）+ L1决策治理·管理面（gov-console）

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §5A OR-HMI-001 |
| 设计原则 | 总裁5-30分钟可读进展（MQ-5）；单入口per角色；所有链接无404；VP例行0-LLM自动化；管理面动作有单一入口可审计（架构V4.0 §4.3）|
| 备选与取舍 | A:多入口分散（已造成Workflow教训）；**B:单入口+看板聚合（选定）**。VP巡检A:LLM每次分析（贵）；**B:0-LLM脚本+仅异常时消耗IDE（选定，INV-2）**|
| 降级策略 | dashboard宕机→systemd重启，SLO计时暂停；燃尽图数据过期→标stale不隐藏；VP IDE会话不可用→告警写队列，VP人工查看看板 |
| 场景 | 总裁每日查看项目进展 |
| 输入 | HTTP GET /:port/ |
| 处理 | dashboard-serve返回首页；链接指向燃尽/QA/TR1材料 |
| 输出 | 5分钟内总裁可了解进展/成本/异常 |
| 度量基准 | 进展入口页0个404；燃尽图数据实时（非手工填写）；VP例行工作异常时才需人工介入（vp_routine_stall stall_hours可见）；president_order响应延迟≤1巡检周期 |
| **关联SR/FT** | §2 FT-HMI-CONSOLE-001（SR-HMI-PROGRESS、SR-HMI-TEAM-MANAGE）；§2 FT-VP-ROUTINE-001（SR-VP-DAILY-REPORT VP-07正常不唤醒）；§8 AR-COMP-DASHBOARD-001 |
| **注意** | 易用性横切所有涉人FT（评审 C-20260616151244934）：FT-VC-BUILD-001建立过程/FT-REVIEW-ROUND-001评审界面/FT-GATE-ENGINE-001门禁反馈均有易用性要求，本节仅提炼通用指标，具体见各FT SR |

---

### 3.12 NFR-VERIFIABILITY · 完成可信度与信任根（P11 BoN响应）

> **落点**：L2控制面（checker）+ L4控制面（tasktype-registry）+ L5数据面（runtime-adapter信号）
>
> **背景**：BoN评审P11发现DEBT-02风险错配——M0 checker仅靠route/时间差/content字段，精心构造的outbox可通过白名单（零成本伪造）。须在M0给出最小不可伪造锚，降低假绿风险。

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §4 R-12 / OR-VERIFY-001 |
| 设计原则 | **双信号裁决**：完成 = ping(主) AND outbox.done(辅)；**M0最小信任锚**：trigger-plane在唤醒时注入nonce（随机数）到任务context，outbox须携带nonce echo（使零成本伪造成本非零）；DEBT-02已知残余风险明确登记，排M1签名演进 |
| 备选与取舍 | A:纯字段校验（M0现状，DEBT-02已知可绕）；**B:双信号+nonce注入（选定M0最小锚）**；C:完整HMAC-SHA256签名（M1/M2）。选B：实现简单、成本非零、registry trustAnchor字段为C演进保留hook |
| 降级策略 | nonce注入失败→任务仍可派发，verify降级至M0字段校验（标warn）；ping不可达→单outbox校验，reason="ping_missing"，标incomplete而非FAIL（保留可恢复性）|
| 场景 | 验真一份deep_review outbox的可信度 |
| 输入 | outbox{taskId,route,startedAt,finishedAt,content,nonce_echo}；ping(wake_ack)；registry规则 |
| 处理 | checker验真：route∈白名单 AND time_delta>0 AND content非空 AND nonce_echo=触发时注入的nonce → PASS；否则FAIL+reason |
| 输出 | {pass,reason,trust_level:"dual_signal_nonce"/"dual_signal_no_nonce"/"fail"} |
| 度量基准 | 双信号双PASS率（真实IDE任务）；nonce校验覆盖率（M0目标>配置比例）；DEBT-02假绿率=可伪造成本/任务价值（M0已知非零，M1签名后趋0）；registry trustAnchor字段已预留（DEBT-02钩子）|
| **关联SR/FT** | §2 FT-VERIFY-DUAL-001（SR-VERIFY-HEADLESS全8场景，SR-VERIFY-NORMAL SC-VFN-02双信号）；§8 AR-COMP-CHECKER-001（M1演进路径）|

---

### 3.13 NFR-SEMANTIC-QUALITY · 语义质量边界（P15 BoN响应）

> **落点**：L2管理面（gate-engine语义校验边界声明）
>
> **背景**：BoN评审P15指出"架构守流程正确≠内容正确"。系统设计须明确声明：语义质量是否在系统设计边界内。

| 项 | 内容 |
|----|------|
| 对应需求分析章节 | 第一篇 §4 R-12 / OR-TOOLCHAIN-001 |
| 边界声明 | **语义质量（内容是否正确/有价值）不在系统设计的强制边界内**——系统设计保证"流程完整性"（谁在正确通道完成了outbox），不保证"内容正确性"（深审结论是否准确）|
| 机判锚 | 可机判的语义质量指标：outbox.content非空（格式有内容）；字数/长度≥配置下限；必要章节标题存在；GSD must-haves每条可机器验证（OR-TOOLCHAIN-001）|
| 人类review兜底 | 无法机判的语义质量：结论准确性/创新性/完整深度 → 由SR/AR会签人工覆盖；集成评审QA执行（gate-engine仅标"待会签"，不伪造PASS，INV-4）|
| 降级策略 | 机判锚失败→内容质量WARN（非FAIL，不阻止outbox归档）；会签缺席→交付件标awaiting_review（INV-4）|
| 度量基准 | 机判覆盖率：能机判的语义指标100%有checker规则；人工会签SLO：集成评审完成时间≤配置评审SLO；GSD must-haves中"主观表述"检测：0例外（contract-gate校验）|
| **关联SR/FT** | §2 FT-GATE-ENGINE-001（SR-GD-05撰写∥签批分离）；§2 FT-REVIEW-ROUND-001（SR-RV-06自签拒绝）；§2 FT-TOOLCHAIN-001（SR-TS-03 GSD must-haves格式）|

---

## 4. OneTrack 设计——演进路线图

> **2026-06-17 补充**（总裁提出：系统方案里没看到演进方案）：本节补充完整演进路线图（M0→M1→M2），以及 OpenClaw 依赖分析和替代方案。

### 4.0 OpenClaw 依赖分析（"一定要依赖OpenClaw么？"）

**结论：不是所有 AG 都需要 OpenClaw，OpenClaw 是可替换的。**

| AG 类型 | 是否需要 OpenClaw | 替代方案 |
|---------|-----------------|---------|
| IDE 桥接 AG（VP/陈方柱/陈方思） | **不需要** | 文件桥（inbox/outbox）+ trigger-plane 哨兵唤醒，完全不经OpenClaw |
| Shell 探针 AG（陈正秋/陈正天）| **不需要** | 直接调用脚本，无需spawn平台 |
| Gemini IDE AG（陈方无）| **不需要** | Gemini IDE桥（pywinauto），独立通道 |
| OpenClaw spawn AG（团建/开发/测试）| 当前依赖 | **A1变化轴**：IRuntimeAdapter 已抽象，可替换为其他spawn平台 |

**OpenClaw 替代路线（M1/M2）：**

| 替代方案 | 适用场景 | 成本对比 | 迁移难度 |
|---------|---------|---------|---------|
| **本地 Ollama + 直接 invoke**（M1）| 例行/巡检/摘要任务 | 免费（本地算力）| 低：仅需改runtime-profile |
| **直接 API 调用**（M1）| 有 API key 的模型 | 按token计费，无平台费 | 低：IRuntimeAdapter.invoke()已抽象 |
| **自建 AG 调度平台**（M2）| 企业私有化部署 | 固定平台成本 | 中：需实现spawn/session接口 |
| **保留 OpenClaw**（当前M0）| 需要复杂session管理的AG | 商业SaaS费用 | — |

**不依赖 OpenClaw 的最小系统（M0 现状）：**  
陈方思（IDE桥）+ 陈方柱（IDE桥）+ VP 小脑 + dashboard + Shell探针 = **整个治理和研发核心** — 均不经 OpenClaw。  
OpenClaw 当前只用于**团建 spawn**（TR1后才开始），M0期间可以不用。

### 4.1 完整演进路线图（M0 → M1 → M2）

```
M0（当前·文档运营阶段）
├─ 编排: ManualPO + 文件桥（IDE桥接AG） + Shell探针
├─ 验证: 基础 checker（文档级，DEBT-02已知风险）
├─ 看板: dashboard（HTTP静态）
├─ 会议: 人工主持 + 文件记录
├─ IM: 文字（IDE聊天）
├─ AG: VP/PO/syseng/arch 运行；dev/test/qa/market 等TR1后激活
├─ OpenClaw: 仅团建spawn（TR1 Go后）；其余AG不依赖
└─ 自动化: 小脑0-LLM巡检；WO手动推进

M1（FlowRunner + 多媒体 + Ollama 阶段）
├─ 编排: FlowRunner（WO DAG 自动推进，IRuntimeAdapter不变）
├─ 验证: 泛化 Checker 全量 + nonce 最小信任锚
├─ 看板: VP工作台（结构化WO创建）+ 项目多视图看板
├─ 会议: moderator/secretary 脚本化（DEBT-04改善）
├─ IM: 语音/图像通道（STT/TTS/视觉模型）
├─ AG: 本地 Ollama（qwen2.5:7b）接管例行巡检
├─ OpenClaw: 可选（IRuntimeAdapter支持按profile选平台）
│   ├─ routine: 直接API调用 or Ollama（不走OpenClaw）
│   └─ deep: IDE桥接（不走OpenClaw）
└─ 演进: 低风险演进可自动生效（规范满足+事后审计）

M2（自主协作 + 离线可用 阶段）
├─ 编排: 自治编排（AG间可经授权协作，不破INV-1）
├─ 验证: 完整签名（HMAC-SHA256绑定不可伪造信号，DEBT-02解决）
├─ 看板: SDK二次开发全面集成（vc-sdk 生态）
├─ 会议: 跨机会议（A10/A9 全联通）
├─ IM: 视频通道 + 多模态混合输出
├─ AG: 全角色自主评估演进（Observe→Evaluate→Decide→Act完整闭环）
├─ OpenClaw: 可选/可替换（自建平台 or 直接API）
└─ 部署: 企业私有化部署选项
```

### 4.2 跨版本策略（接口稳定性保证）

| 维度 | M0 现状 | M1 目标 | M2 目标 | 接口保证 |
|------|---------|---------|---------|---------|
| 编排 | ManualPO（文件桥）| FlowRunner | 自治协作 | IRuntimeAdapter 不变（A2变化轴）|
| 验证 | 基础checker+双信号 | nonce最小信任锚 | HMAC-SHA256签名 | checker.verify接口不变（A4变化轴）|
| OpenClaw | 仅team build使用 | 可选（per profile）| 可替换/自建 | invoke/capabilities接口隔离（A1变化轴）|
| 本地AI | 不依赖 | Ollama qwen2.5 例行 | 更多本地模型 | IRuntimeAdapter profile可换 |
| 成本路由 | headless grok / IDE桥 | profileId按能力选 | 全自动最优路由 | capabilities描述符驱动 |
| 看板 | HTTP静态 | VP工作台 | SDK生态 | dashboard HTTP接口不变 |
| 会议 | 人工 | 脚本化（M1引入）| 跨机群聊 | meeting/turn/minutes接口不变 |
| IM | 文字 | 语音/图像 | 视频/多模态 | IM通道框架统一（per modalityType）|

### 4.3 迁移触发条件（何时从 M0 升 M1）

| 条件 | 说明 |
|------|------|
| 门径 | **PDCP Go** 后可启动 M1 规划；**TR2 完成** 后可开始 M1 实现 |
| 编排迁移 | FlowRunner 实现完成且 WO DAG 自动推进E2E探针通过 |
| 验证迁移 | wake-replay-gate 脚本补全（DEBT-01）且 nonce 注入完成 |
| IM迁移 | STT/TTS 模型接入且 vc-sdk 0.1 发布 |
| 无强制迁移 | M0 和 M1 可并行运行；迁移是增量而非全量替换 |

### 4.2 接口兼容性

| 接口/SR | 版本 | 兼容策略 | 破坏性变更条件 |
|---------|------|----------|----------------|
| IRuntimeAdapter | TR1 冻结 | M1 实现扩展，接口不变 | CCB 批准 + OpenSpec propose |
| spawn-routing.json | v1 | 新增通道只增不改 | 修改现有路由须 CCB |
| ISSUE-SCHEMA.json | v1 | 新增字段向后兼容 | 删除/重命名字段须 CCB |

### 4.3 对各组件的约束

| 组件/AR | OneTrack 约束 | 说明 |
|---------|---------------|------|
| AR-COMP-TRIGGER-001 | 触发面规范不随编排方案切换而变 | M0→M1 触发面接口保持稳定 |
| AR-COMP-SCHEDULER-001 | 调度器接口（deliver_scheduler_async）不变 | VP 调用方式 M0/M1 一致 |
| AR-COMP-CHECKER-001 | Checker.verify 为纯函数，无 IO 副作用 | M1 泛化时不引入 side effect |

---

## 5. 共架构设计

| 部署场景 | 共享架构要素 | 差异点 | 约束 |
|----------|--------------|--------|------|
| M0 文档运营 | vp-cerebellum、dashboard-serve、spawn-routing | 无 FlowRunner；Checker 基础实现 | 手动推进，总裁/VP 参与多 |
| 团建 TB-001 | OpenClaw spawn、TaskType Registry、roster JSON | 批量并发 spawn；score 计算额外逻辑 | TR1 Go 后才可 spawn |
| 演进评审（M1） | 演进提案引擎、Ollama 秘书、spec-run | Ollama 本地服务额外依赖 | 须本地 GPU/CPU 资源 |
| IDE 桥接 AG | 文件桥路由器、0-token 路由层 | 每个桥接 AG 独立 watcher | 工作时段闸；深审任务独立 session |

---

## 6. 特性隔离设计

| 本版特性/FT | 对比特性 | 关系类型 | 说明 |
|-------------|----------|----------|------|
| FT-VERIFY-001 真实交付验证 | FT-TB-001 团建执行 | 耦合 | Checker 验证 TB-001 团建 outbox；共享 TaskType Registry |
| FT-SCHEDULER-001 调度器归位 | FT-ISSUE-001 问题单 | 扩展 | Issue P0/P1 分诊依赖调度器 dispatch 能力 |
| FT-EVOL-001 演进闭环 | FT-SPEC-001 规范执行 | 耦合 | spec-run 是演进执行臂，两者共享 spec-registry |
| FT-CONTEXT-001 上下文预算 | FT-SCHEDULER-001 调度器 | 扩展 | session_refresh 事件由调度器处理 |
| FT-RUNTIME-WAKE-001 唤醒门控 | FT-SCHEDULER-001 | 横切 | 唤醒机制横切所有需要 VP/AG 响应的场景 |
| FT-GOV-SPAWN-001 spawn 纪律 | FT-TB-001 团建 | 耦合 | 团建 spawn 路由遵循 GOV 纪律，路由表共享 |

---

## 7. 子系统间接口描述一览表

> **L5窄接口注释**（P9响应）：L5运行基座对上仅4个窄接口（invoke/capabilities/outbox/health），标注为`[L5-窄]`。其余均为L1-L4面间接口。元素命名与架构V4.0 §5.2一致（名称｜id格式，P6/P8响应）。
>
> **触发面说明**（集成评审 C-20260616170150703：触发面是啥，架构里有这个么）：**触发面（trigger-plane）是架构V4.0 §5.5定义的一等架构元素**，属于L5运行基座·控制面，职责是0-token事件门控唤醒L2编排层，不替代L1业务域。见架构V4.0 §3.1分层说明。
>
> **接口中角色标识符约定**（集成评审 C-20260616170247782）：接口表使用**角色标识符**（如"IDE桥接深审AG｜bridge-ag"），不使用具体AG人名——人员可变，角色不变。
>
> **接口格式**：提供方｜消费方 | 同步/异步 | 入参schema | 出参schema | 错误码 | 超时策略 | 幂等性

| 接口ID | 名称 | 提供方｜id | 消费方 | 同步/异步 | 入参 | 出参 | 错误码 | 超时/重试 | 幂等 |
|--------|------|-----------|--------|-----------|------|------|--------|-----------|------|
| SR-IF-00 | 触发面→L2唤醒 `[L5-窄]` | 触发面｜trigger-plane | 调度门面｜dispatcher / wo-dag | 异步sentinel emit | `{trigger,ts,reason}` | 无（单向emit）| 无错误码（只写日志）| 无超时（fire&forget）| 不幂等（同trigger多次emit=多次唤醒，checker幂等兜底）|
| SR-IF-01 | 统一派发 | 调度门面｜dispatcher | PO（仅PO）| 异步入队 | `{woId,taskType,personaRef,deps[],costHint}` | `{dispatchId,status,outboxRef?}` | 403=非PO（INV-1）；422=未知taskType（INV-5）；503=通道不可用 | 超时=配置dispatch_timeout；重试=dispatcher内部预检失败直接返回错 | 以woId幂等；同woId重发返回已有dispatchId |
| SR-IF-02 | AG outbox写入 `[L5-窄]` | 文件桥与队列｜file-bridge（AG写入）| 完成校验器｜checker | 异步文件 | outbox `{taskId,route,startedAt,finishedAt,content,receipt?,nonce_echo?}` | 无（异步写，checker异步读）| 文件写失败=本地IO错，不返回错误码（AG自重试）| 无超时（文件IO）| 以taskId幂等；同taskId重写忽略 |
| SR-IF-03 | 完成校验 | 完成校验器｜checker | 进展看板｜dashboard / 门禁引擎｜gate-engine | 同步纯函数 | `verify(taskType:str, evidence:outbox)` | `{pass:bool,reason:str,trust_level:str}` | 无HTTP错误码（纯函数）；pass=false即错误语义 | 无超时（纯函数，内存操作）| 完全幂等（纯函数，相同输入相同输出）|
| SR-IF-04 | 成本事件追加 | AG spawn系统 / 完成校验器 | 成本核算器｜cost-ledger | 异步append-log | `{taskId,ag,type:SUCCESS|FAILED|PARTIAL,tokens:int,model:str,billable:bool}` | 无（append，不返回）| 写失败=告警+重试队列；不阻塞执行 | 无超时（本地文件）| 以taskId幂等；同taskId重追加忽略 |
| SR-IF-05 | 总裁指令写入 | 总裁（看板Web）| 经营控制与巡检台｜vp-console | 异步文件监控 | `{president_order:str,ts:ISO8601,operator:"president"}` | 无（单向写）| 非president来源→拒（最小权限）| 无超时（文件写）| 不需幂等（每条指令独立处理）|
| SR-IF-06 | VP唤醒哨兵emit `[L5-窄]` | 触发面｜trigger-plane（vp-loop-bridge）| VP IDE notify_on_output | 异步stdout | `AGENT_LOOP_WAKE_vp {reason,ts}` emit到stdout | 无（单向）| 哨兵丢失=DEBT-01，触发重试预算 | DEBT-01唤醒重试≤maxWakeAttempts(配置)，超限标E3 | 不幂等（但checker以taskId幂等兜底双唤醒）|
| SR-IF-07 | IDE桥接深审AG唤醒哨兵emit `[L5-窄]` | 触发面｜trigger-plane（bridge-ag-router，当前由chenfangzhu-router实现）| IDE桥接深审AG（当前为陈方柱）notify_on_output | 异步stdout | `AGENT_LOOP_WAKE_{bridge-ag-id} {reason,ts}` — 角色标识符可配置，非硬编码 | 无 | 同SR-IF-06 | 同SR-IF-06 | 哨兵正则与VP哨兵隔离（WAKE_vp ≠ WAKE_{bridge-ag-id}）（集成评审 C-20260616170247782：接口表不得出现具体AG名字）|
| SR-IF-08 | 演进apply | 能力演进登记｜evolution-ledger / 变更控制委员会｜ccb | VP门控 | 同步（人工审批后触发）| `{proposalId,type,spec,approver,verdict:APPROVED|HELD,held_until?}` | `{proposalId,status,effective_at?}` | 401=无VP批（INV-4）；409=held_until未到；500=apply中途失败自动回滚 | apply超时→回滚（不留半生效，INV-4）| 以proposalId幂等；重apply返回已有状态 |
| SR-IF-09 | spec-run plan | 能力演进登记｜evolution-ledger | QA/VP live demo | 同步 | `plan(registry:data/spec-registry.json)` | spec-runs/{runId}.json `{items:[{id,policy,status:PASS|defer_*|not_applicable}]}` | 缺script且无defer/not_applicable→FAIL（spec-verify-policy-gate）| 无超时（离线计算）| 幂等（同registry版本同输出）|
| SR-IF-10 | ISSUE写入 | 任意AG / issue状态机｜issue-fsm | 经营控制与巡检台｜vp-console（P0检测）| 异步文件 | ISSUE-schema `{id,severity:P0-P3,title,component,assignee,status:open,...}` | 无（单向写）| 无assignee→不写（约束：ISSUE必须有assignee）| 无超时（文件写）| 以ISSUE-id幂等 |
| SR-IF-11 | VP委托派发 | 经营控制与巡检台｜vp-console | 调度门面｜dispatcher（经陈小二）| 异步 | `deliver_scheduler_async({woId,instruction,priority})` | `{accepted:bool,schedulerId}` | 403=VP绕过PO直接invoke AG→拒（INV-1）| 委托超时→VP重试；不直接invoke（INV-1）| 以woId幂等 |
| SR-IF-12 | session健康监控 | 会话预算管理器｜session-budget（pm-loop读API）| 经营控制与巡检台｜vp-console / 调度门面｜dispatcher | 异步定期拉取 | OpenClaw sessions_list API（内部）→读`{ag,session_id,contextTokens}` | data/ops/ag-session-health.json `{ag,contextTokens,ratio,status:ok|soft|hard}` | API不可达→降级写告警，不阻止执行 | 拉取间隔=配置poll_interval；API超时=配置api_timeout | 幂等（覆盖写）|
| SR-IF-13 | memory-consolidation任务 | 调度门面｜dispatcher（session轮换触发）| AG本体（memory-consolidation任务）| 异步工单 | WO `{taskType:memory-consolidation,ag,session_id,context_ref}` | data/<ag>/近期记忆.md `{summary:str,session_id,ts}` | LLM失败→降级：session仍关闭但近期记忆.md写告警 | 任务超时=配置task_timeout；失败→billable=false | 以session_id幂等 |
| SR-IF-14 | bootstrap checklist | 文档（人工）| 第二用户 | 文档人工 | VC-bootstrap-checklist_M0.md逐步执行 | 各步骤验证结果（可勾选）| 步骤失败=checklist标FAIL+明确错误信息 | 无超时（人工）| 人工逐步，不涉及幂等 |
| SR-IF-15 | Ollama秘书接口（M1）| 运行时与供应商｜runtime-providers（Ollama）| 经营控制与巡检台｜vp-console secretary模块 | 同步HTTP | `POST /api/generate {model,prompt,context}` | `{summary:str,key_points:[],action_items:[{text,owner}]}` | Ollama不可用→降级至脚本探针（M0模式）| HTTP超时=配置ollama_timeout；失败→降级不阻塞巡检 | 非幂等（LLM每次输出不同）；以ts区分 |

---

## 8. AR 列表（Assigned Requirements · 分配需求）

> **AR = Assigned Requirement（分配需求）**（集成评审 C-20260616170659703 纠正）：  
> AR 是将 SR 分解后**分配给每个架构元素**的需求条目——说明"该架构元素需要满足什么需求"，不是组件定义。  
> `AR-ID` 中的元素标识符对应架构V4.0 §5.2 中的有意义名｜id；一个元素下可有多条 AR（来自不同 SR）。  
> AR 是启动迭代开发的输入（C-20260616170918416）：每条 AR 含工作量估算，为后续 TR2 开发排期提供依据。

### 8.0 AR 概览（Assigned Requirements 汇总，含工作量估算）

| AR-ID | 分配给架构元素｜id | 关键来源SR | 分配需求概述 | M0状态 | 工作量估算 |
|-------|-----------------|-----------|------------|--------|-----------|
| AR-COMP-TRIGGER-001 | 触发面｜trigger-plane | SR-WAKE-NORMAL / SR-TRIGGER-WAKE-001 | 需要支持0-token事件门控唤醒：检测到inbox新条目才emit哨兵，各AG哨兵正则隔离，systemd守护抗抖动 | 机制✅ | ~200行Python；预估开发AG 2K Token×3轮，测试AG 1K Token；wake-replay-gate脚本排TR2 |
| AR-COMP-BRIDGE-001 | 文件桥路由器｜file-bridge | SR-DISPATCH-NORMAL / SR-ROUTE-CAPABILITY | 需要支持：按taskType路由工单到headless或IDE桥；写inbox/监听outbox；归档done/；routine任务直接CLI，deep任务触发哨兵唤醒 | 机制✅ | ~400行Python；已运行；改进（stale回收/retry）估~1K Token开发 |
| AR-COMP-SCHEDULER-001 | 调度门面｜dispatcher | SR-DISPATCH-NORMAL/PREFLIGHT/GOVAUTH/BATCH | 需要支持：INV-1唯一派发鉴权；预检（通道健康/taskType/personaRef）；wo-dag节点自动推进；E2E探针 | 机制✅+约定🟡 | dispatcher已运行；wo-dag自动推进~600行，排TR2；开发AG ~3K Token |
| AR-COMP-CHECKER-001 | 完成校验器｜checker | SR-VERIFY-NORMAL/HEADLESS/PARTIAL/UNKNOWN | 需要实现：纯函数verify(taskType,evidence)→{pass,reason}；双信号（ping AND outbox.done）；nonce注入支持（M1）；registry热加载 | 约定🟡 | ~300行Python；开发AG ~2K Token，单测AG ~1K Token；排TR2 |
| AR-COMP-GATE-001 | 门禁引擎｜gate-engine | SR-GD-01/GATE-DELIVERY | 需要支持：role_gate/contract_gate/spec-verify-policy-gate三类gate命令；exit_code=0/1语义；误拒可申诉机制 | 机制✅ | role_gate/contract_gate已运行；spec-verify-policy-gate已运行；改进~500 Token |
| AR-COMP-COST-001 | 成本核算器｜cost-ledger | SR-COST-ACCOUNTING | 需要支持：UsageEvent追加写（幂等以taskId）；日成本累加；超cap写ISSUE+emit escalate；按AG/taskType分组汇总 | 约定🟡 | UsageEvent追加已有；聚合/超限逻辑~400行；开发AG ~2K Token |
| AR-COMP-CEREBELLUM-001 | 经营控制与巡检台｜vp-console | SR-VP-DAILY-REPORT/COST | 需要支持：每N分钟0-LLM巡检（成本/健康/进展/规范/异常）；生成日报；P0写escalate队列；CL-1/CL-3回路 | 机制✅ | vp-cerebellum.py已运行；持续迭代；改进~1K Token/次 |
| AR-COMP-DASHBOARD-001 | 进展看板｜dashboard | SR-HMI-PROGRESS | 需要支持：HTTP服务多看板页面（燃尽/team-admin/QA/cost/issues）；所有链接无404；响应<配置超时 | 机制✅ | 已运行；新页面/维护~500 Token/次 |
| AR-COMP-EVOL-001 | 能力演进登记｜evolution-ledger | SR-EVOL-PROPOSE/EP-01 | 需要支持：proposal/apply/rollback完整流程；INV-4人控强制；held_until；changelog git版本化；spec-run集成 | 约定🟡 | schema已设计；apply脚本~500行；开发AG ~3K Token；排TR2 |
| AR-COMP-ISSUE-001 | 问题单状态机｜issue-fsm | SR-ISSUE-CREATE/IC-01 | 需要支持：ISSUE-SCHEMA定义（P0-P3状态机）；P0触发VP唤醒；P1/P2/P3自动分诊；Issue-WO追溯 | 机制✅+约定🟡 | ISSUE文件+cerebellum检测已运行；分诊派发~400行排TR2；~2K Token |
| AR-COMP-SESSION-001 | 会话预算管理器｜session-budget | SR-SESSION-MONITOR | 需要支持：pm-loop读contextTokens；软/硬阈值触发；session_refresh事件；memory-consolidation任务；近期记忆注入 | 约定🟡 | ~600行pm-loop扩展；开发AG ~3K Token；排TR2 |
| AR-COMP-IDENTITY-001 | 身份与信任边界｜identity-trust | SR-CROSSHOST-JOIN | 需要支持：TLS+身份凭证+信任域三层校验；能力声明越权拒；心跳超时撤销；横向调用速率限制+临时隔离 | 约定🟡 | ~800行；开发AG ~4K Token；排TR2/3（DEBT-06）|
| AR-COMP-CROSSHOST-001 | 跨机接入网关｜cross-host-gateway | SR-CROSSHOST-DISPATCH/VERIFY | 需要支持：跨机工单转发；outbox回传+checker验真；不可达fail-closed不伪造；成本按nodeId归因 | 约定🟡 | ~1000行；开发AG ~5K Token；排TR2/3（DEBT-06）|
| AR-COMP-MEETING-001 | 会议主持编排器｜moderator | SR-MEETING-OPEN/TURN/CLOSE | 需要支持：create/dispatch_turn/close接口；轮次顺序控制（INV-2）；session-budget集成；并发会议隔离 | 约定🟡 | ~700行；开发AG ~4K Token；排TR2（DEBT-04）|
| AR-COMP-SECRETARY-001 | 会议机要员｜secretary | SR-MEETING-SECRETARY | 需要支持：只读旁听turns.jsonl（append-only）；LLM摘要+降级（原文保留）；verdict强制"待签提议" | 约定🟡 | ~400行；开发AG ~2K Token；排TR2 |
| AR-COMP-OLLAMA-001 | Ollama秘书｜ollama-sec | SR-VP-DAILY-REPORT（M1）| 需要支持（M1）：HTTP /api/generate接口；结构化摘要输出；Ollama不可用时降级至脚本探针 | 约定🟡（M1）| ~300行集成；本地部署配置；排M1 |

> **工作量说明**：Token估算为单次开发任务的IDE AG Token消耗（不含测试），实际视任务复杂度±50%；代码行数为估算量级参考。更精确估算需TR2设计后拆解任务。

---

### 8.1 AR 详细说明

#### AR-COMP-TRIGGER-001 · 触发面｜trigger-plane（L5·控制面）

> **M0状态**：机制 ✅ | **DEBT-01**：唤醒信任根待补wake-replay-gate活测脚本（排TR2）

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 trigger-plane；INV-2（贵资源事件门控）|
| 职责拆分 | ①0-token轮询inbox/sentinel文件（vp-loop-bridge.py）②事件检测到新条目→emit哨兵AGENT_LOOP_WAKE_{ag}③哨兵正则隔离（不同AG哨兵不串扰）④合并守护（OR-RUNTIME-002，运维减半）|
| 接口 | SR-IF-00（触发→L2唤醒）；SR-IF-06/07（VP/陈方柱哨兵）|
| 状态机 | idle→detected（新条目）→emitting（emit哨兵）→idle；超maxWakeAttempts→E3（不伪造完成）|
| 失败处理 | 进程崩溃→systemd Restart=always自愈；漏唤醒→重试预算内补发；超maxWakeAttempts→标E3+ISSUE；哨兵串扰→正则隔离（AGENT_LOOP_WAKE_vp不匹配WAKE_chenfangzhu）|
| M0约定 | wake-replay-gate脚本（漏/重/串扰活测）排TR2 |
| **规格** | trigger-plane.wake(agentId, taskId, reason): void — 检测到inbox新条目时emit对应哨兵字符串到stdout |
| **输入** | 文件队列变化事件（inotify/轮询）；.vp-loop-sentinel.jsonl新行 |
| **输出** | stdout emit `AGENT_LOOP_WAKE_{agentId} {taskId} {reason}`；不返回任何值（fire&forget） |
| **验收** | pytest tests/test_wake_trigger.py：正常唤醒 PASS；空转不唤醒 PASS；哨兵隔离（VP不触发chenfangzhu）PASS（待补wake-replay-gate脚本） |

#### AR-COMP-BRIDGE-001 · 文件桥路由器｜file-bridge（L5·数据面）

> **M0状态**：机制 ✅

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 file-bridge；A1（运行通道可替换）|
| 职责拆分 | ①轮询inbox读新工单②按taskType/profile路由：routine→headless CLI；deep→触发哨兵唤醒IDE会话③写inbox/{taskId}.json完成投递④监听outbox/{taskId}.json完成信号⑤归档done/ |
| 接口 | SR-IF-02（outbox写入）；SR-IF-07（哨兵emit）|
| 失败处理 | inbox读失败→systemd重启后重新轮询（未消费条目保留）；outbox写失败→AG重试写；deep任务IDE不可达→标E3保留inbox等恢复（不伪造完成，DEBT-01）|
| **规格** | file-bridge.route(taskId, taskType, profile) → outboxRef — 将工单文件写入inbox，监听outbox完成信号 |
| **输入** | WO JSON `{taskId, taskType, personaRef, prompt, costHint}`；route-selector给出的profile |
| **输出** | `data/<ag>/inbox/{taskId}.json` 写入成功；任务完成后 `data/<ag>/outbox/{taskId}.json` 可读 |
| **验收** | contract-gate: outbox schema合法；端到端验收：routine任务→headless执行→outbox写入→checker PASS；deep任务→IDE唤醒→outbox写入→checker PASS |

#### AR-COMP-SCHEDULER-001 · 调度门面｜dispatcher（L2·控制面）

> **M0状态**：机制（陈小二） ✅ + 约定（WO DAG自动推进排TR2）

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 dispatcher + wo-dag；INV-1（唯一派发）|
| 职责拆分 | ①鉴权（caller必须是PO）②预检（通道健康/taskType注册/personaRef在roster）③invoke分发（经file-bridge或OpenClaw）④wo-dag节点状态跟踪⑤E2E探针验证（定期发探针任务确认陈小二可用）|
| 接口 | SR-IF-01（派发路由）；SR-IF-11（VP委托）|
| 状态机 | dispatch_requested→preflight_check→invoking→awaiting_outbox→done/failed；blocked（deps未完成）→自动恢复（deps完成触发）|
| 失败处理 | 非PO dispatch→立即拒绝（INV-1）；通道不健康→hold并告警；E1-E3→指数退避重试；maxAttempts耗尽→fail-closed+ISSUE；连续越权→P1 ISSUE+CL-3升级 |
| **规格** | dispatcher.dispatch(workOrder) → dispatchId — 唯一派发入口；wo-dag.advance(nodeId) — 自动推进工单DAG |
| **输入** | 工单 `{woId, taskType, personaRef, deps[], costHint}`；调用者必须是PO角色 |
| **输出** | `{dispatchId, status:queued|in_progress, outboxRef?}`；wo-dag节点状态更新；cost-ledger记账 |
| **验收** | spawn-routing-gate：通道一致无AG横向；E2E探针：发探针任务→陈小二回复→round-trip成功；INV-1：非PO调用返回403 |

#### AR-COMP-CHECKER-001 · 完成校验器｜checker（L2·控制面）

> **M0状态**：约定 🟡 | 脚本待补TR2 | **DEBT-02**：nonce注入和注册表trustAnchor字段为M1演进保留钩子

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 checker；A4（完成判定规则可替换）；INV-3（验真）|
| 职责拆分 | ①纯函数verify(taskType, evidence)②读tasktype-registry规则③逐项校验：route∈白名单 AND time_delta>0 AND content非空 AND nonce_echo（M0目标）④返回{pass,reason,trust_level}⑤fail-closed：未知taskType/registry不可读均FAIL |
| 接口 | SR-IF-03（完成校验）|
| 约束 | 无IO副作用（可单元测试）；禁绕过registry硬编码白名单（A4）|
| 失败处理 | registry不可读→fail-closed（INV-5，宁FAIL不猜测）；未知taskType→FAIL（INV-5）；verify计算超时（不应发生，纯函数）→panic兜底 |
| M1演进 | nonce注入+registry trustAnchor=signed → HMAC-SHA256绑定不可伪造信号（DEBT-02路线图）|
| **规格** | checker.verify(taskType: str, evidence: outbox) → {pass: bool, reason: str, trust_level: str} — 纯函数无IO副作用 |
| **输入** | taskType（从tasktype-registry查规则）；evidence（outbox文件内容：route/startedAt/finishedAt/content/nonce_echo?） |
| **输出** | `{pass: bool, reason: str, trust_level: "dual_signal_nonce"|"dual_signal_no_nonce"|"fail"}` |
| **验收** | checker-unit gate：正例（IDE outbox）→pass=true；反例（headless伪造/时间差=0/content空）→pass=false；纯函数：相同输入N次调用输出相同 |

#### AR-COMP-GATE-001 · 门禁引擎｜gate-engine（L2·管理面·治理）

> **M0状态**：机制 ✅（role_gate.py + contract_gate.py）

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 gate-engine；INV-4（演进须人控）；INV-5（fail-closed）|
| 职责拆分 | ①role_gate：检查交付件§DELIV-*项②contract_gate：检查契约archLayer合法③spec-verify-policy-gate：检查verifyPolicy完整性④误拒可申诉（MQ-3/MQ-4取舍：误放率=0优先）|
| 接口 | SR-IF-09（spec-run plan）|
| 失败处理 | gate FAIL→精确定位ownerLayerOnFail；FAIL不可手动覆盖为PASS（INV-4）；误拒→人工复核可申诉 |
| **规格** | gate-engine.gate(gateId, deliverable, evidence) → {result: PASS|FAIL, items: [{id, status, detail}]} |
| **输入** | gateId（如syseng-delivery-gate-v1）；deliverable（交付件文件路径）；evidence（outbox/签批记录） |
| **输出** | `{result: PASS|FAIL, exit_code: 0|1, items: [{id, status, ownerLayerOnFail}]}`；FAIL时每项精确定位到责任层 |
| **验收** | role_gate.py --strict exit_code=0（PASS）；FAIL项ownerLayerOnFail不为空；缺签批自动判FAIL（INV-4）；误拒率≤配置阈值（MQ-3） |

#### AR-COMP-COST-001 · 成本核算器｜cost-ledger（L2·管理面·成本）

> **M0状态**：约定 🟡 | UsageEvent追加已设计，聚合/超限脚本待补

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 cost-ledger；A5（成本/计费模型可替换）|
| 职责拆分 | ①追加写UsageEvent{taskId,ag,tokens,billable,model}②累加日成本③超soft_cap预警④超hard_cap停billable spawn+ISSUE+唤醒VP⑤按AG/taskType/日期分组汇总 |
| 接口 | SR-IF-04（成本事件追加）|
| 失败处理 | cost-ledger不可用→写入重试队列（非阻塞执行）；日报生成失败→写ISSUE但不阻塞业务；幂等：同taskId重追加忽略（防双计费）|
| **规格** | cost-ledger.record(event: UsageEvent): void（幂等，以taskId去重）；cost-ledger.check(ag?, cap) → {ok: bool, current: float, cap: float} |
| **输入** | UsageEvent `{taskId, ag, type:SUCCESS|FAILED|PARTIAL, tokens, model, billable: bool}` |
| **输出** | 追加写 `data/ops/usage-events.jsonl`；超cap时写 `data/issues/ISSUE-*.json` + emit escalate信号 |
| **验收** | billable=false的event不计入成本总额；同taskId两次record只记一次（幂等）；超dailyBudgetCny后0笔新billable dispatch（MQ-6） |

#### AR-COMP-CEREBELLUM-001 · 经营控制与巡检台｜vp-console（L2·管理面·观测）

> **M0状态**：机制 ✅（vp-cerebellum.py已运行）

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 vp-console；CL-1到CL-5管理面控制回路 |
| 职责拆分 | ①0-LLM周期巡检五类信号（成本/AG健康/WO进展/ISSUE/门禁）②异常升级（P0→VP唤醒/CEO上报）③12:00-14:00休息窗口不唤醒④CL-1成本控制/CL-3异常升级/stall检测 |
| 接口 | SR-IF-05（总裁指令）；SR-IF-06（VP唤醒哨兵）|
| 失败处理 | 进程崩溃→systemd自愈；stop-hook兜底（双轨过渡）；巡检自身异常→写ISSUE+存活探针报告 |
| **规格** | 0-LLM巡检进程：每N分钟读数据文件→生成日报→检测异常→emit escalate信号（不调用LLM） |
| **输入** | `data/ops/usage-events.jsonl`；`data/issues/*.json`；`data/work-orders/*.json`；`data/.vp-loop-sentinel.jsonl` |
| **输出** | `data/ops/vp-daily-report-{date}.json`（五类巡检结果）；异常时append到 `.vp-loop-sentinel.jsonl` |
| **验收** | P0 ISSUE触发VP唤醒≤1巡检周期；成本超cap停派发≤1巡检周期（MQ-6）；巡检脚本CPU<1%；日报含成本/健康/进展/规范/异常五类 |

#### AR-COMP-DASHBOARD-001 · 进展看板｜dashboard（L2·管理面·观测）

> **M0状态**：机制 ✅（vp-dashboard-serve.py已运行）

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 dashboard |
| 职责拆分 | ①HTTP服务看板页面②渲染燃尽图/team-admin/QA/cost/issues③无404（MQ-5）④数据实时（非手工填写）|
| 失败处理 | HTTP服务宕机→systemd重启；数据文件过期→标stale不隐藏；数据缺失→显示N/A+告警 |
| **规格** | HTTP服务 GET /:port/* → HTML/JSON：渲染燃尽图/team-admin/QA/cost/issues页面 |
| **输入** | 本地数据文件（roster/issues/usage-events/capability-matrix）；HTTP GET请求 |
| **输出** | HTML页面（看板）/ JSON数据；所有链接有效无404 |
| **验收** | 全部入口页链接HTTP 200（MQ-5 SLO）；dashboard响应<配置超时（本地IO，预期<2s）；燃尽图数据实时非手工填写 |

#### AR-COMP-EVOL-001 · 能力演进登记｜evolution-ledger（L4·管理面·治理）

> **M0状态**：约定 🟡 | schema已设计，apply脚本待补

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 evolution-ledger；INV-4（演进须人控）；A8（门径/治理规则可替换）|
| 职责拆分 | ①接收演进提案②spec-run plan验证③VP/CCB门控apply④写回runtime-profile/capability-matrix⑤apply失败自动回滚（不留半生效）⑥changelog可审计（git版本化）|
| 接口 | SR-IF-08（演进apply）；SR-IF-09（spec-run plan）|
| 失败处理 | apply中途失败→自动回滚（INV-4）；无VP批试apply→拒绝（INV-4）；held_until期间→禁apply |
| **规格** | evolution-ledger.propose(proposal) → proposalId；evolution-ledger.apply(proposalId, approver) → {ok, effective_at}（人控） |
| **输入** | 演进提案 `{type, spec, proposer}`；apply时还需 `{approver, verdict: APPROVED|HELD, held_until?}` |
| **输出** | 提案写入 evolution-ledger；apply后写回 capability-matrix/tasktype-registry/runtime-profile；changelog记录 |
| **验收** | 无VP批的apply返回401（INV-4）；apply失败自动回滚（不留半生效）；changelog含before/after/approver/ts可git diff；spec-verify-policy-gate：缺script显式defer |

#### AR-COMP-ISSUE-001 · 问题单状态机｜issue-fsm（L3·管理面·执行）

> **M0状态**：机制（ISSUE文件+cerebellum检测） ✅ + 约定（自动分诊派发排TR2）

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 issue-fsm；CL-3异常升级回路 |
| 状态机 | open→triage→in_fix→verify→closed；P0:发现→VP唤醒≤1巡检周期（MQ-1）|
| 职责拆分 | ①ISSUE-schema定义（P0-P3分级+状态机）②P0检测→VP唤醒③P1/P2/P3分诊（M0靠cerebellum，TR2靠自动派发）④WO.dependsOn=Issue-ID追溯⑤P0/P1须有CCB知晓记录 |
| 失败处理 | ISSUE无assignee→不写（约束必须有assignee）；状态非法转换→拒（状态机保护）|
| **规格** | ISSUE-SCHEMA：{id, severity:P0-P3, title, component, assignee, status:open→triage→in_fix→verify→closed, woRef?} |
| **输入** | AG写入 `data/issues/ISSUE-{date}-{seq}.json`（符合ISSUE-SCHEMA） |
| **输出** | P0触发 vp-cerebellum emit VP唤醒信号；P1/P2/P3写入分诊队列待dispatcher处理 |
| **验收** | ISSUE-SCHEMA.json contract-gate PASS；P0触发唤醒≤1巡检周期（MQ-1）；Issue无assignee被gate拒绝；关闭须关联WO done且QA verify PASS |

#### AR-COMP-SESSION-001 · 会话预算管理器｜session-budget（L2·控制面）

> **M0状态**：约定 🟡 | pm-loop扩展设计完整，实现待补

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 session-budget；OR-CONTEXT-001；INV-2 |
| 职责拆分 | ①pm-loop周期读contextTokens②超soft_cap预警③超hard_cap→写session_refresh事件④等当前任务完成→派memory-consolidation⑤deep_review任务独立session⑥session关闭前摘要提取 |
| 接口 | SR-IF-12（session健康监控）；SR-IF-13（memory-consolidation任务）|
| 失败处理 | 监控不可用→记录告警但不阻止执行；摘要提取失败→session仍关闭但写告警；注入失败→空context启动+告警 |
| **规格** | session-budget.monitor() → void（0-LLM轮询）；session-budget.trigger_refresh(agId, sessionId) → void（写refresh事件） |
| **输入** | OpenClaw sessions_list API返回的 `{ag, session_id, contextTokens}`；配置 `{soft_threshold, hard_threshold}` |
| **输出** | 写 `data/ops/ag-session-health.json`；超hard_threshold时写session_refresh事件到调度队列 |
| **验收** | session轮换触发延迟≤1派发周期；新session启动含近期记忆注入（失败须告警）；deep_review任务session关闭率=100%（不泄漏） |

#### AR-COMP-IDENTITY-001 · 身份与信任边界｜identity-trust（L5·管理面·身份）

> **M0状态**：约定 🟡 | 接口冻结，脚本待补TR2/3 | DEBT-06（跨机协作无专属OR）

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 identity-trust；A10（分布协作）；INV-5（未认证接入拒）|
| 职责拆分 | ①凭证校验（TLS+身份证书）②信任域白名单③能力声明校验（越权能力拒）④心跳监控（超时撤销授权）⑤横向调用异常计数（超速率临时隔离）|
| 失败处理 | identity-trust不可用→所有跨机接入拒（INV-5，fail-closed非fail-silent）；凭证过期→撤销授权+取消pending任务 |
| M0约定 | 信任域白名单维护靠配置文件约定；实时撤销机制待TR2实现 |
| **规格** | identity-trust.authenticate(credential, trust_domain, capabilities) → {ok: bool, nodeId?, reason?} |
| **输入** | 远程AG提交的 `{identity_credential, trust_domain, capability_declaration}` |
| **输出** | 认证成功→注册到授权节点列表，返回nodeId；失败→拒绝，返回reason |
| **验收** | 未认证/凭证过期/信任域不在白名单均返回401/403（INV-5）；identity-trust不可用时所有跨机接入被拒（fail-closed非fail-silent）；心跳超时自动撤销节点授权 |

#### AR-COMP-CROSSHOST-001 · 跨机接入网关｜cross-host-gateway（L5·数据面）

> **M0状态**：约定 🟡 | 接口冻结，实现排TR2/3

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 cross-host-gateway；A10（分布协作）；INV-1/INV-3/INV-5 |
| 规格 | `gateway.connect(nodeId, credential, capabilities) → session`；`gateway.relay(taskId, payload) → outboxRef`（转发工单和结果）|
| 输入 | 远程AG连接请求（含身份凭证）；待转发的工单和结果 |
| 输出 | 已认证连接的session；转发后的outbox（供本地checker验真）|
| 验收 | 未认证连接被拒（INV-5）；转发的outbox经checker验真（INV-3）；跨机派发仍只经dispatcher（INV-1）|
| M0约定 | 接口已冻结于本文档；代码实现排TR2/3（DEBT-06）|

#### AR-COMP-MEETING-001 · 会议主持编排器｜moderator（L2·控制面）

> **M0状态**：约定 🟡 | 设计完整，脚本待补TR2

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 moderator；INV-1（建会/派发只经dispatcher）；INV-2（每轮只唤醒当前发言者）|
| 规格 | `moderator.create(meetingConfig) → meetingId`；`moderator.dispatch_turn(meetingId, round, speakerRef, prompt)`；`moderator.close(meetingId)`|
| 输入 | 会议配置 `{topic, attendees, moderator, secretary}`；各轮发言者和prompt |
| 输出 | 会议状态（OPEN/IN_SESSION/CLOSING/CLOSED）；轮次派发结果；会议关闭信号 |
| 验收 | 缺角色建会fail-closed；绕主持人直连返回403（INV-1）；每轮只唤醒speakerRef（INV-2）；CLOSING后新turn被拒 |
| M0约定 | 脚本待补TR2；M0依靠人工主持+文件记录来模拟 |

#### AR-COMP-SECRETARY-001 · 会议机要员｜secretary（L3·管理面）

> **M0状态**：约定 🟡 | 设计完整，脚本待补TR2

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 secretary；INV-4（纪要verdict仅"待签提议"）；DEBT-04（机要纪要LLM可能失真）|
| 规格 | `secretary.record(meetingId, round, content)` → append-only写turns.jsonl；`secretary.summarize(meetingId) → minutes`|
| 输入 | 会议各轮发言内容（只读旁听）；会议关闭信号 |
| 输出 | `data/meetings/{id}/turns.jsonl`（append-only）；`data/meetings/{id}/minutes.json`（decisions/todos/disputes/attendance）|
| 验收 | turns.jsonl不可修改（DEBT-04缓解）；verdict字段强制为"待签提议"（INV-4）；摘要失败降级保留原文 |
| M0约定 | 摘要生成待实现；TR2补纪要Checker式机判（DEBT-04）|

#### AR-COMP-OLLAMA-001 · Ollama秘书｜ollama-sec（L5·数据面·M1）

> **M0状态**：约定 🟡 | M1排期，M0不依赖

| 项 | 内容 |
|----|------|
| 架构来源 | 架构V4.0 §5.2 runtime-providers（Ollama作为本地provider）；OR-EVOL-001（演进执行臂）|
| 规格 | `ollama.generate(prompt, context) → {summary, key_points, action_items}` via HTTP POST /api/generate |
| 输入 | 巡检数据（usage-events/health/WO状态）作为context；摘要请求prompt |
| 输出 | 结构化摘要 `{summary: str, key_points: [], action_items: [{text, owner}]}`；写入vp-secretary-brief |
| 验收 | Ollama不可用→自动降级至脚本探针（M0模式），不阻塞巡检；HTTP响应<配置超时 |
| M0约定 | M1引入，qwen2.5:7b本地部署；接口已冻结于SR-IF-15 |

---

### 8.1 OR–FT–SR–AR 追溯矩阵

| OR | FT | SR | AR |
|----|----|----|-----|
| OR-VC-001 | FT-VC-001 | SR-VC-001 | AR-COMP-DASHBOARD-001 |
| OR-HMI-001 | FT-VC-001 | SR-VC-001 | AR-COMP-DASHBOARD-001 |
| OR-VC-BOOTSTRAP-001 | FT-VC-001 | SR-VC-001 | AR-COMP-DASHBOARD-001 |
| OR-TB-001 | FT-TB-001 | SR-TB-001 | AR-COMP-SCHEDULER-001 / AR-COMP-CHECKER-001 |
| OR-DFX-001 | FT-DFX-001 | SR-DFX-001 | AR-COMP-CEREBELLUM-001 |
| OR-GOV-001 | FT-GOV-SPAWN-001 | SR-GOV-SPAWN-001 | AR-COMP-SCHEDULER-001 / AR-COMP-BRIDGE-001 |
| OR-MKT-001 | FT-TB-001 | SR-TB-001 | AR-COMP-SCHEDULER-001 |
| OR-CAP-001 | FT-TB-001 | SR-TB-001 | AR-COMP-CHECKER-001 |
| OR-EVOL-001 | FT-EVOL-001 | SR-EVOL-001 | AR-COMP-EVOL-001 / AR-COMP-OLLAMA-001 |
| OR-SPEC-001 | FT-EVOL-001 | SR-EVOL-001 | AR-COMP-EVOL-001 |
| OR-RUNTIME-001 | FT-GOV-SPAWN-001 | SR-GOV-SPAWN-001 | AR-COMP-BRIDGE-001 |
| OR-RUNTIME-002 | FT-RUNTIME-WAKE-001 | SR-RUNTIME-WAKE-001 | AR-COMP-TRIGGER-001 |
| OR-VERIFY-001 | FT-VERIFY-001 | SR-VERIFY-001 | AR-COMP-CHECKER-001 |
| OR-SCHEDULER-001 | FT-SCHEDULER-001 | SR-SCHEDULER-001 | AR-COMP-SCHEDULER-001 / AR-COMP-CEREBELLUM-001 |
| OR-ISSUE-001 | FT-ISSUE-001 | SR-ISSUE-001 | AR-COMP-ISSUE-001 / AR-COMP-CEREBELLUM-001 |
| OR-VP-ROUTINE-001 | FT-SCHEDULER-001 | SR-SCHEDULER-001 | AR-COMP-CEREBELLUM-001 |
| OR-TOOLCHAIN-001 | FT-TOOLCHAIN-001 | SR-TOOLCHAIN-001 | AR-COMP-EVOL-001 |
| OR-MFLOW-001 | FT-MFLOW-001 | SR-MFLOW-001 | AR-COMP-EVOL-001 |
| OR-CONTEXT-001 | FT-CONTEXT-001 | SR-CONTEXT-001 | AR-COMP-CONTEXT-001 |

---

## 9. 系统设计评审结论

| 角色 | 结论 | 签字/日期 |
|------|------|-----------|
| 系统工程师 陈方思（主笔） | 第一篇 + 第二篇 §1–§8 已完整输出；gate syseng-delivery-gate-v1 待机判 | 2026-06-15 |
| 架构师 陈方柱（SR 会签） | 待会签 §8 AR 与架构边界 | — |
| PO 陈小二 | 待确认 §2 FT-SCHEDULER-001 / FT-GOV-SPAWN-001 | — |
| QA | 🔒 双侧能力基线未齐 | — |
