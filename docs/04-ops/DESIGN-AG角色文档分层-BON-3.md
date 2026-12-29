> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 角色文档三层分层体系 · 设计决策文档

> **文档编号**：DESIGN-AG角色文档分层-BON-3
> **设计视角**：行业工具规范（Industry Tool Standards）
> **状态**：提案（BON-3 = Best-of-N Draft 3）
> **日期**：2026-06-11
> **适用范围**：vcompany 全部 23 个 AG 岗位
> **对齐规范**：Claude AGENTS.md Spec · OpenAI Agent Design Principles · RACI (PMBOK) · DoD (Scrum Guide 2020) · Twelve-Factor App

---

## 0. BON 三方案定位对比

| 方案 | 设计视角 | 核心问题 | 最强特点 |
|------|----------|----------|----------|
| BON-1 | AG 执行视角 | AG 运行时需要什么信息？ | 加载效率高，适合 AG 自主工作 |
| BON-2 | 组织治理视角 | 谁对什么负责？ | RACI 完整，权责链路清晰 |
| **BON-3**（本文档） | **行业工具规范视角** | 哪层文件对齐哪个行业规范？ | 显式引用 Claude/OpenAI 规范，四工具三段式，DoD 可执行，Anti-patterns 防退化 |

---

## 1. 行业规范引用基础

### 1.1 Claude AGENTS.md 规范

> **引用来源**：Anthropic Claude — Agent System Documentation（AGENTS.md specification）

**规范核心**：AGENTS.md 是 agent 在当前 repo/workspace 中的**系统级配置文件**，不是任务 prompt。

- 定义范围：身份（identity）、能力（capabilities）、工具访问（tool access）、输出格式（output format）
- 明确不包含：任务执行 SOP、任务输入/输出描述、项目名称与工单 ID
- 核心类比：Dockerfile 定义镜像能力，不定义容器运行时参数；AGENTS.md 定义 agent 能力，不定义当前任务

**对本系统的映射**：`data/<ag>/AGENTS.md` = Layer 1 身份层的实现载体

---

### 1.2 OpenAI Agent 设计原则

> **引用来源**：OpenAI Agent SDK Documentation — System Instructions vs User Prompt separation

**规范核心**：Instructions（系统层）vs Prompt（任务层）严格分离。

| 层级 | OpenAI 术语 | 本系统对应 | 稳定性 |
|------|-------------|-----------|--------|
| 系统层 | System Instructions | Layer 1 + Layer 2 | 跨任务恒定 |
| 任务层 | User Prompt | Layer 3 | 任务特异，每单不同 |

**设计原则**：agent 身份定义越稳定清晰，任务层越轻量，执行越可靠；身份模糊导致任务层不断"补偿性重定义"，造成混层。

---

### 1.3 RACI 矩阵

> **引用来源**：PMBOK (Project Management Body of Knowledge) — Responsibility Assignment Matrix

**规范核心**：Responsible / Accountable / Consulted / Informed 四象限明确职权边界。

- **R（执行）**：谁负责执行这项工作
- **A（批准）**：谁最终拍板，唯一负责人
- **C（咨询）**：谁提供输入，双向沟通
- **I（知会）**：谁需要被通知，单向

**对本系统的映射**：`docs/04-ops/roles/岗位.md` = Layer 2 组织层的 RACI 实现载体

---

### 1.4 DoD（Definition of Done）

> **引用来源**：Scrum Guide 2020 — Definition of Done

**规范核心**：每个可交付物必须有**逐项可机械核查**的完成标准，而非主观判断。

- DoD 三特征：**可打勾**（binary yes/no）、**可自动化验证**（grep/count/file-exists）、**无歧义**（不含"足够"/"合理"等模糊词）
- 典型反例："语义全文一致"（主观）→ 修正为："搜索全文 'L1'，验证每处定义一致，≥0 个矛盾 = PASS"

**对本系统的映射**：`PROMPT_WO-*.md` 的"验收自检"部分 = Layer 3 DoD 实现

---

### 1.5 Twelve-Factor App — Factor III: Config

> **引用来源**：The Twelve-Factor App (https://12factor.net) — III. Config: Store config in the environment

**规范类比**：

| Twelve-Factor 概念 | AG 文档类比 | 稳定性 |
|-------------------|------------|--------|
| 代码（不随环境变化）| AG 身份与能力（Layer 1）| 低频变 |
| 配置（随环境变化）| 任务指令（Layer 3）| 高频变 |

**设计原则**：身份定义（稳定）与任务指令（易变）绝对分离。混合写入同一文件 = Twelve-Factor 中"硬编码配置到代码"的反模式。

---

## 2. 三层体系设计

### 架构概述

```
┌──────────────────────────────────────────────────────────────┐
│  Layer 3: docs/templates/PROMPT_WO-*.md                      │
│  任务层（任务特异，高频变；对齐 OpenAI User Prompt + DoD）       │
│                          ↓ → 引用指针，不复制                  │
├──────────────────────────────────────────────────────────────┤
│  Layer 2: docs/04-ops/roles/岗位.md                          │
│  组织层（治理规则，中频变；对齐 RACI Matrix + PMBOK）            │
│                          ↓ → 引用指针，不复制                  │
├──────────────────────────────────────────────────────────────┤
│  Layer 1: data/<ag>/AGENTS.md                                │
│  身份层（能力恒定，低频变；对齐 Claude AGENTS.md + OpenAI Instr） │
└──────────────────────────────────────────────────────────────┘
```

---

### Layer 1 — AGENTS.md（Agent 系统配置文件）

**对齐规范**：Claude AGENTS.md Spec + OpenAI System Instructions

**定义**：AG 在当前 workspace 中的运行时身份证。随会话**常驻加载**，不因任务而变化。

**核心问题**：我是谁？我的核心能力是什么？我被授权使用哪些工具？我的输出格式约定？我永不做什么？

| 类别 | 必须包含 | 禁止包含 |
|------|----------|----------|
| **身份** | AG 名称、代号、岗位标签（Architect/Developer/QA/...）| 工单 ID（WO-*）、项目名称（vcompany-v1）|
| **能力** | 核心方法论（3-5 条，方法论层面而非操作步骤）| 具体任务的执行步骤序列 |
| **工具授权** | 工具名 + 本 AG 的授权场景（不写操作方法）| 工具的详细使用序列（留给 Layer 3）|
| **输出规范** | outbox 路径约定、交付件格式规范 | 特定任务的输入文件列表 |
| **行为约束** | 跨任务恒定的行为禁止（普世原则）| 任务特有的禁止事项 |
| **通道配置** | 路由配置（bridge/openclaw）、模型参数 | RACI 矩阵、派发触发规则 |

**引用方式**：其他层通过 `→ 角色身份：data/<ag>/AGENTS.md` 引用，不复制内容。

**格式约束**（对齐 Claude AGENTS.md 精简要求）：
- 字数 ≤ 500 字（常驻加载，精炼是质量指标）
- 第一人称"我是..."（自我声明风格）
- 禁止出现任何动词序列（"第一步...第二步..."）
- 禁止出现工单类 ID（WO-*、TASK-*、issue-*）

---

### Layer 2 — roles/岗位.md（组织治理文档）

**对齐规范**：RACI Matrix（PMBOK）+ 岗位职责书

**定义**：VP/总裁视角定义的岗位合规文件，约定该岗位在组织中的权责边界。AG **查阅**而非常驻加载。

**核心问题**：这个岗位对组织承担什么？与谁协作？可自主决定什么？需要批准什么？哪类工单派给哪个 AG？

| 类别 | 必须包含 | 禁止包含 |
|------|----------|----------|
| **使命** | 岗位使命（第三人称，2-3 句）| AG 的个人能力描述 |
| **RACI** | 任务类型 × 角色四象限完整矩阵 | AG 的工具栈细节 |
| **决策权** | 自主权 / VP 批准 / CCB 批准的边界表 | 任务执行的具体步骤 |
| **质量门禁** | TR 签批准入标准、集成评审触发条件 | 任务层的 DoD 清单 |
| **派发规则** | taskType → AG 映射 + 触发条件 | AGENTS.md 中已有的身份信息 |
| **工具合规** | "哪类工作必须走哪个工具"（合规要求）| 工具如何使用（操作方法，留 Layer 3）|

**引用方式**：通过 `→ AG 身份：data/<ag>/AGENTS.md` 引用 Layer 1，不复制。禁止包含 PROMPT 基线列表（调度索引归属 `AG岗位任务与PROMPT规范.md`）。

---

### Layer 3 — PROMPT_WO-*.md（任务执行 Prompt）

**对齐规范**：OpenAI User Prompt Design + Scrum DoD

**定义**：特定工单的完整即时指令。AG 接单时读取，完成后归档（data/done/）。

**核心问题**：这个任务的具体输入是什么？要产出什么文件？四工具在本任务如何具体操作？如何判断完成？

| 类别 | 必须包含 | 禁止包含 |
|------|----------|----------|
| **引用头** | → Layer 1 + Layer 2 的文件指针（共 2 行）| 角色身份的任何描述 |
| **任务上下文** | 具体输入文件路径列表（带文件名）+ 项目背景 2-3 句 | 项目通用背景（Layer 2 已有）|
| **四工具操作** | 每个工具在本任务的**具体操作步骤**（何时调用/输入/期望输出）| 泛泛的"参考工具文档" |
| **输出规格** | 具体文件路径、格式、各节最低要求 | 工具能力的通用描述 |
| **DoD** | 逐项可打勾、可机械验证的完成标准（≥ 5 条）| 主观评价标准（"合理"/"足够"）|
| **专项禁止** | 本任务特有的禁止行为 | 跨任务通用的行为准则（Layer 1 已有）|

**格式约束**：首行必须是 spawnHeader：`【角色·任务·工具】一句话描述`

---

## 3. 四工具在三层中的分布矩阵

| 工具框架 | Layer 1（声明：我拥有此能力）| Layer 2（规定：必须在此场景使用）| Layer 3（操作：本任务具体步骤）|
|----------|---------------------------|--------------------------------|-------------------------------|
| **OpenSpec** `propose/apply/archive/specs` | 声明："我维护 `specs/` 目录，用 `propose`/`apply`/`archive` 管理规范变更" | 规定："架构接口变更必须经 OpenSpec 提案，CCB 批准后方可 `apply`；废弃接口执行 `archive`" | 具体：§5.2 初稿完成后对每个 SR-IF 执行 `specs propose specs/interface-<ID>.yaml`；TR 评审通过后 `specs apply`；完成后 `specs` 列表验证 ≥6 条 active |
| **Superpowers** `writing-plans/systematic-debugging/verification-before-completion/code-review` | 声明："我使用 `systematic-debugging` 诊断架构问题，`verification-before-completion` 确保交付完整性" | 规定："TR 签批前必须完成 `verification-before-completion` 自检，结果记入 outbox" | 具体：§5.2 每个接口设计后运行 `systematic-debugging`（5-Why 排查接口断层）；§8 完成后运行 `verification-before-completion`（对照模版逐节，搜索"TODO"字符串，确认 ≥0 残留）|
| **gstack** `/spec//autoplan//plan-eng-review//qa-only//ship//canary//review` | 声明："我使用 `/plan-eng-review` 进行工程评审，`/spec` 查询规范" | 规定："集成评审（Integration Review）走 `/plan-eng-review` 流程；输出结论纳入 TR 评审包，不可跳过" | 具体：§5 架构视图草稿完成后调用 `/plan-eng-review`（输入：设计草稿 + OR 列表；期望：P0 OR 逐条有架构落点，接口完整性 ≥6 条）；将结论填入 §9.1 预审准备 |
| **IPD 自研** `OR七段式/TR1交付件/工单闸门/集成评审/巡检纪律` | 声明："我理解 OR 七段式格式，TR1 交付件结构，集成评审闸门机制" | 规定："TR1 交付件必须覆盖全部 P0 OR 追溯；工单闸门：架构集成评审通过后方可开启 Dev 工单" | 具体：打开 `data/tr1-or-list.json`，对每个 P0 OR 执行七段式映射（架构响应层/负责元素/关键接口/决策/风险/验证方法），填入 §2.2 OR→架构追溯表 |

**核心分层原则**（三段式）：

```
Layer 1 → 声明（我拥有这个工具，用于这类场景）
Layer 2 → 规定（这个工具在组织流程中何时必须使用）
Layer 3 → 操作（本任务中这个工具的具体输入/时机/期望输出）
```

---

## 4. 变更影响分析

| 变化类型 | 只需改哪层 | 无需改哪层 | 说明 |
|----------|-----------|-----------|------|
| AG 获得新工具能力（如新增 MCP 工具）| Layer 1 | L2、L3 | 身份层更新 |
| 架构师获得 CCB 投票权 | Layer 2 | L1、L3 | 决策权边界变更 |
| TR2 阶段新增架构安全评审要求 | Layer 2（质量门禁）| L1、L3 | 组织流程变更 |
| 具体工单的输入文件路径变更 | Layer 3 | L1、L2 | 任务特异变更 |
| 某任务增加新的验收标准 | Layer 3（DoD）| L1、L2 | 任务特异变更 |
| AG 核心能力升级（新增 ADR 设计能力）| Layer 1 | L2（引用自动更新）、L3 | 身份演进 |
| 组织架构重组，新增 AG 岗位 | Layer 2 | L1（AG 能力不变）、L3 | 组织重构 |
| gstack 工具命令接口更新 | L1（工具授权）+ L3（操作步骤）| L2（合规要求不变）| 工具版本升级 |
| OpenSpec 提案流程变更 | L1（授权描述）+ L2（合规要求）| L3（具体 spec ID 不变）| 流程升级 |

---

## 5. Anti-patterns（常见混层错误）

### AP-01：任务 SOP 写入 AGENTS.md ❌

```markdown
<!-- 错误示例 — AGENTS.md 中出现 -->
## 执行 SOP
1. 只看 processing/ 目录（优先）和 inbox/
2. 按 taskType：deep_review → IDE 架构评审
3. 写 data/chenfangzhu/outbox/<id>.json
4. mv processing/<id>.json → done/
```

**违反规范**：Claude AGENTS.md Spec — "AGENTS.md 是身份文件，不是 task SOP"  
**问题**：SOP 随任务类型和工作流变化，若写入身份层，每次流程调整都要修改 AGENTS.md，破坏身份层低频变原则。  
**修正**：SOP 逻辑迁移至对应 `PROMPT_WO-*.md`；AGENTS.md 只写"我通过 outbox 交付，路径：`data/chenfangzhu/outbox/`"

---

### AP-02：AGENTS.md 主职用 taskType 标注而非岗位职能 ❌

```markdown
<!-- 错误示例 — AGENTS.md 中出现 -->
| deep_review / 互搏 | **你的主职** · IDE 架构评审 |
```

**违反规范**：OpenAI System Instructions — "身份定义必须基于能力，而非任务队列"  
**问题**：`deep_review` 是 taskType（任务分类标签），不是岗位职能。岗位是「架构师」，职能是「4+1 视图设计、OR→架构追溯、TR 接口冻结」。  
**修正**：`我是架构师，核心职能是领域架构设计：4+1 视图建模、OR→架构元素追溯、TR 阶段接口冻结`

---

### AP-03：roles/ 重复 AGENTS.md 的工具栈内容 ❌

```markdown
<!-- 错误示例 — roles/架构师.md 中出现 -->
## 规范（四工具 + IPD）
- gstack `/plan-eng-review`
- Superpowers `systematic-debugging`
- OpenSpec `specs/` 维护
- IPD：`交付件_架构设计说明书`
```

**违反规范**：Twelve-Factor III Config — "单一真源原则（Single Source of Truth）"  
**问题**：工具栈在 AGENTS.md 已有权威定义，roles/ 复制等于维护两份可能不一致的真源。  
**修正**：roles/ 改为 `→ 工具授权详见 data/chenfangzhu/AGENTS.md §工具授权`；仅在工具合规要求处写"架构接口变更必须经 OpenSpec 归档（合规要求，非操作步骤）"

---

### AP-04：PROMPT 行内重定义角色身份 ❌

```markdown
<!-- 错误示例 — PROMPT_WO-DESIGN-TR1 中出现 -->
| 角色 | **架构师** — 对 **全项目领域架构** 负责，不是「SR 视角补丁工」 |
```

**违反规范**：OpenAI User Prompt Design — "Prompt 引用角色，不定义角色"  
**问题**：角色定义在 AGENTS.md 已有权威来源，PROMPT 行内重复导致两份真源可能漂移，且每次派发都要验证两处一致性。  
**修正**：PROMPT 中仅写 `→ 角色身份：data/chenfangzhu/AGENTS.md`（单行引用）

---

### AP-05：PROMPT 泛泛列出工具名而无具体操作步骤 ❌

```markdown
<!-- 错误示例 — PROMPT_WO-DESIGN-TR1 中出现 -->
## 规范（四工具 + IPD）
- gstack `/plan-eng-review`
- Superpowers `systematic-debugging`
- OpenSpec `specs/` 维护
- IPD：TR1 交付件格式
```

**违反规范**：Scrum DoD — "可执行性原则；工具引用必须具体到操作层"  
**问题**：这相当于在任务书中写"参考工具手册"——AG 无从知道本任务何时调用、输入什么、期望什么输出。  
**修正**：每个工具写"何时调用 → 输入什么文件/参数 → 期望输出/完成标准"（见 §3 四工具操作矩阵）

---

### AP-06：PROMPT 的 DoD 包含不可机械验证的主观标准 ❌

```markdown
<!-- 错误示例 — PROMPT_WO-DESIGN-TR1 中出现 -->
- [ ] 与需求分析范围一致，无未声明的 Out of Scope 架构
- [ ] L1–L5 语义全文一致，无第二套定义
```

**违反规范**：Scrum DoD — "DoD 必须 binary yes/no，不含主观判断"  
**问题**："语义全文一致" 无法机械验证；"无未声明" 需要完整理解全文，AG 自检时容易误判。  
**修正**：
- ✅ `搜索全文 "L1"，提取每处定义，逐条与 §3 L1 定义对比，发现矛盾 = FAIL`
- ✅ `在 §2 范围章节找到 Out of Scope 列表，确认架构元素均已在范围内 = PASS`

---

### AP-07：roles/ 包含任务执行约束（而非岗位合规红线）❌

```markdown
<!-- 错误示例 — roles/架构师.md 中出现 -->
## 禁止
- 临时 PROMPT 补 §x
- 两套 L1–L5 分层
- 禁止从 scripts/ 目录反推架构
```

**违反规范**：RACI Matrix — "岗位禁止 = 职权越界行为，不是任务执行细节"  
**问题**："禁止从 scripts/ 反推架构" 是某个具体任务的约束，不是跨任务的岗位合规红线。写入 roles/ 会造成每个架构任务都要检查是否遵循 roles/ 中所有禁止项。  
**修正**：roles/ 禁止 = 职权越界类（如"禁止在撰写任务同时签批 verdict"）；具体任务约束留在 Layer 3

---

### AP-08：roles/ 包含 PROMPT 基线目录列表 ❌

```markdown
<!-- 错误示例 — roles/架构师.md 中出现 -->
## PROMPT 基线（派发必引用）
| ID | 场景 |
| wo-design-tr1 | TR1 架构设计全量/维护 |
| task-arch-peer-review | 陈方弦同行评审 |
```

**违反规范**：单一真源原则 — "PROMPT 基线目录是调度索引，归属运营文档"  
**问题**：PROMPT 基线目录属于 `AG岗位任务与PROMPT规范.md` 管理，写入 roles/ 产生第二个维护点，且导致 roles/ 的更新频率被调度频率绑架（高频化）。  
**修正**：roles/ 只写 "哪类 taskType 由本岗位负责"（触发条件），具体 PROMPT ID 索引由 `AG岗位任务与PROMPT规范_V1.md` 统一维护。

---

## 6. 层间引用规范

### 引用拓扑

```
Layer 3: PROMPT_WO-*.md
    │ → 角色身份：data/chenfangzhu/AGENTS.md       (L3 → L1，必须)
    │ → 岗位宪章：docs/04-ops/roles/架构师.md       (L3 → L2，必须)
    ▼
Layer 2: docs/04-ops/roles/架构师.md
    │ → AG 身份：data/chenfangzhu/AGENTS.md         (L2 → L1，必须)
    ▼
Layer 1: data/chenfangzhu/AGENTS.md
    （无向下引用；此层是引用终点）
```

### 引用禁止规则

| 禁止的引用方向 | 原因 |
|--------------|------|
| Layer 1 → Layer 2 或 Layer 3 | 身份层不依赖组织规则，依赖则破坏身份稳定性 |
| Layer 2 → Layer 3 | 岗位宪章不依赖具体任务，否则每次任务变更都要改 roles/ |
| 任何层复制另一层内容（而非引用）| 违反单一真源，产生漂移风险 |

---

## 7. 三方案最强特点总结

| 方案 | 最强特点 |
|------|----------|
| **BON-1（AG 视角）** | 聚焦「AG 运行时需要什么」，信息加载效率最高；最适合 AG 冷启动场景 |
| **BON-2（组织视角）** | RACI 权责链路清晰，适合 VP/总裁做治理审计和岗位问责 |
| **BON-3（行业工具视角）** | 显式引用 Claude/OpenAI 规范作为分层依据，四工具三段式（声明→规定→操作），DoD 可执行性约束，8 条 Anti-patterns 防止混层退化 |

## BON-3 最值得保留的 3 个设计决策

### 决策 D1：四工具三段式分层（声明→规定→操作）

**内容**：Layer 1 声明"我有这个工具能力"，Layer 2 规定"什么情况下必须用"，Layer 3 给出"本任务具体步骤"。三层各司其职，任何层都不重复另一层的职责。

**价值**：消除了 AP-05 "泛泛列工具名" 反模式，同时避免了 AP-03 "工具栈内容重复" 问题。工具信息在三层各有恰当的粒度表达。

---

### 决策 D2：DoD 可执行性约束（binary 核查原则）

**内容**：PROMPT 的验收自检清单每条必须是 binary yes/no，可通过搜索/计数/文件存在性机械验证，不含主观判断词（"合理"/"足够"/"一致"等单独出现时无效）。

**价值**：让 AG 自检从"感觉完成了"升级为"可证明完成了"。直接对齐 Scrum DoD 规范，且与 CI/CD 自动化验证天然兼容。

---

### 决策 D3：Anti-patterns 作为分层原则的直接推论

**内容**：8 个反模式不是事后补充，每个都明确标注"违反规范：XXX"，从三层设计原则直接推导，形成完整的违规检测清单。

**价值**：让设计文档兼具"正向规则"和"反向检测"双重功能；新 AG 或新文档评审时可直接对照 Anti-patterns 清单执行合规检查，防止系统在日常运营中逐渐退化到混层状态。
