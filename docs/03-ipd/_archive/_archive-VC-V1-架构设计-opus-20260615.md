> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# 架构设计说明书 · 虚拟公司 v1 · V1

> **本版 2026-06-15 全量重写**（应 VP 重发工单 WO-DESIGN-TR1-ARCH；旧 6-12 单薄稿与 6-10「L1=触发层」稿均废止归档）
> **文件名** · `VC-V1-架构设计.md`
> **状态**：架构师签署稿 · `awaiting_review`（§10 verdict 留空，签批另派）
> **模版**：[交付件_架构设计说明书](../templates/交付件_架构设计说明书.md)
> **需求输入**：[VC-V1-需求分析和系统设计](VC-V1-需求分析和系统设计.md)（19 OR · R-01~R-16 · 第二篇 SR/AR）
> **运行时细节附录**：[附录A-运行时与Adapter](VC-V1-架构设计-附录A-运行时与Adapter.md)
> **分层背景资料**：[L1-L5运行时分层词典_V1](../05-arch/L1-L5运行时分层词典_V1.md)（仅作层号统一参照，非本文论证主轴）

---

## 文档信息

| 项 | 内容 |
|----|------|
| 项目名称 | 虚拟公司 v1（vcompany-v1） |
| 版本 | V1.0 · TR1 |
| 作者 | **架构师**（陈方柱） |
| 关联工单 | WO-DESIGN-TR1-ARCH |
| 需求输入 | `docs/03-ipd/VC-V1-需求分析和系统设计.md` |
| 状态 | 架构师签署稿 · awaiting_review |

---

## 1. 简介

### 1.1 目的与待解问题

虚拟公司 v1 是一个 **「AI 编排型组织操作系统」**：把一个由 23 个 AI Agent（AG）+ 人类（总裁/VP）组成的"公司"，做成一套**可观测、可验收、可演进**的软件系统。本架构设计要回答的不是"有哪些脚本"，而是四个**结构性问题**：

| # | 结构性问题 | 本文回答处 |
|---|-----------|-----------|
| Q1 | 一条需求（OR）如何变成**可信的**交付，而不是"有个文件就算完成"？ | §5.3.3 双信号裁决、§5.5 假绿威胁 |
| Q2 | 23 个能力/成本/可用性各异的 AG，如何被**统一调用**又**各按通道**执行？ | §5.1 分层、附录A Adapter、§5.3.2 选型 |
| Q3 | 成本（TOKEN/订阅）如何**结构性可控**，而不是靠自觉？ | §2.1 成本目标、§5.3.3 路由分级、§8.1 0-token 编排 |
| Q4 | 这套组织如何**自我改进**，又不失去人类控制？ | §5.4 演进数据流、§9 OR-EVOL 追溯 |

> 这四问是本架构的"承重墙"。后续每个视图都应能回指到其中一问；凡不服务于这四问的元素，属实现细节，归附录或代码注释，不进本文。

### 1.2 范围与边界

- **覆盖**：19 条 OR 的架构落点；P0 OR 的"层 / 元素 / 接口 / 失败模式"四元组；TR1 冻结的契约与 schema。
- **冻结（TR1 交付）**：`IRuntimeAdapter` 接口、`runtime-invoke-v1.schema.json`、TaskType Registry schema、问题单状态机 schema、ag-dispatch 契约。冻结=接口稳定可被依赖，**实现排 TR2/TR3**。
- **不含**：Adapter 具体实现代码、全量 FT/SR 分解（→TR2 `WO-REQ-TR2-DECOMPOSE`）、外部业务 OR 队列、AG 横向互聊与全自动多 Agent 编排（→M2）。

---

## 2. 架构核心：变化点、不变量与抽象缝（本架构的"自己的思考"）

> 一个系统的**业务逻辑**回答"它做什么流程"（OR 进来→编排→执行→验收→演进）；**架构**回答"哪里会变、哪里绝不能破、用什么抽象缝把变化挡在系统其余部分之外"。本节是本设计的承重思考，§5 的 L1–L5 只是它在**过程视图**上的投影。
>
> 方法论根：Parnas「为变化而设计 / 信息隐藏」——架构 = 围绕**预期变化轴**切出模块边界，使一处变化不外溢。

### 2.1 变化轴（这个组织 OS 已知会变的维度）

| 变化轴 | 已观测/预期的变化 | 若无抽象缝会怎样 |
|--------|-------------------|------------------|
| V1 运行时/模型 | opus 仅 IDE→6 月配额波动→灵芽兜底→未来 API 开放 | 每次换模型都要改编排代码 |
| V2 AG 规模与角色 | 23 人，将增减；角色复用到新项目 | 加一个 AG 改多处脚本 |
| V3 通道形态 | Cursor IDE / Gemini IDE(pywinauto) / OpenClaw / Shell，将增 | 编排层被通道细节污染 |
| V4 "完成"的判据 | 不同 taskType 完成标准不同，且会新增 | Checker 逻辑散落、改一处漏两处（已实测假绿） |
| V5 后端形态 | 当前文件队列+systemd；规模上来可能换 Redis/MQ | 业务逻辑绑死存储实现 |
| V6 供应商/成本策略 | DeepSeek/Cursor/Gemini/Anthropic，cap 与路由策略会调 | 成本策略写死在 spawn |
| V7 能力等级与路由权重 | L0→L3 随团建/演进变 | 升级要改代码而非数据 |

### 2.2 不变量（无论怎么变，这些绝不能破——架构的"承重墙"）

| 不变量 | 一句话 | 守护机制 |
|--------|--------|----------|
| I1 真实信号 | "完成"必须有真实通道证据，文件不可伪造 | ping(主信号) ∧ outbox(辅) 双信号缝 |
| I2 单一派发 | 只有 PO 能 spawn；无 AG 横向 | ag_dispatch 单门面（Facade 缝） |
| I3 人控演进 | AI 能提案，不能自升级 | propose/apply 分离，apply=VP 缝 |
| I4 默认拒绝 | 未知/缺证据/超时一律判否 | fail-closed 贯穿每个缝 |
| I5 成本随工作量 | 贵资源(opus)成本=O(真实任务) 非 O(时间) | 0-token 编排 + 事件门控唤醒 |
| I6 撰写≠签批 | 产出者不自签验收 | verdict 分离 + gate |

### 2.3 抽象缝（架构的本体：每条缝吸收一个变化轴、守住相关不变量）

> 这才是"架构元素"——不是脚本，是**让变化不外溢的接缝**。

| 缝 ID | 抽象缝 | 吸收变化轴 | 守住不变量 | 当前实现（可换） | 接口契约 |
|-------|--------|-----------|-----------|------------------|----------|
| **S1 运行时缝** | `IRuntimeAdapter`：人格↔运行时解耦 | V1, V5, V6 | I5 | OpenClaw spawn / IDE 桥 / headless | SR-IF-06 runtime-invoke |
| **S2 派发缝** | `ag_dispatch` 单门面 + preflight | V2, V3 | I2, I4 | bridge_enqueue/spawn | SR-IF-03 |
| **S3 完成判据缝** | TaskType Registry(数据) + Checker(纯函数) | V4 | I1, I4 | registry JSON + checker | SR-IF-01/02 |
| **S4 真实信号缝** | ping 主信号抽象 | V3 | I1 | /api/heartbeat/ping | SR-IF-04 |
| **S5 能力/路由缝** | matrix + runtime-profile(数据驱动) | V2, V7, V6 | I3 | JSON + 演进门控 | EvolutionProposal |
| **S6 演进缝** | propose/apply 分离 | V7 | I3, I6 | 自省臂→VP | propose schema |

**架构的一句话**：vcompany v1 = **6 条抽象缝**，每条把一个变化轴关进盒子、对外只暴露契约，从而"换模型/加 AG/换后端/改完成判据"都不动业务其余部分，同时 6 个不变量在所有缝上恒成立。

> 与第 3 节决策的关系：§3.2 的 AD-1~4 是"在某条缝上当前选了哪种实现"；缝本身（S1–S6）是稳定的，实现可随变化轴演进——这正是"当前后端只是当前状态"（你的第 3 点）的架构表达：**后端是 S1/S5 缝的当前实现，非架构本身**。

---

### 2.4 管理域目标（VC 管理操作系统并列视图）

> 决议 2 要求：架构不能只覆盖任务执行流，必须并列写清**虚拟公司管理面**（组织、IPD、门禁、总裁台、编制、成本、秘书/小脑）。管理面决策（人控、门禁、演进批复）与执行面派发（L2/L3 dispatch）边界清晰。

| 管理子域 | 核心制品/机制 | 与任务流边界 | 守护不变量 |
|----------|---------------|--------------|------------|
| 组织与编制 | team-members.json、roster、AGENTS.md (L1) | 编制变化只改数据，不改 S2 派发代码 | I2 单一派发（PO 唯一入口） |
| IPD 门径 | IPD 里程碑、TR 冻结清单、project-norms | 门径 Go/NoGo 由总裁/VP 决策，执行面只读 | I3 人控演进、I6 撰写≠签批 |
| 治理与门禁 | work-orders、reviews、exception-registry、role_gate | 评审/ exception 闭环走 L4 信号，管理面定 gate 规则 | I1 真实信号、I4 fail-closed |
| 成本与进展 | ag-cost-config、vp-cerebellum、小脑过滤、燃尽看板 | 成本 cap 路由策略在 S5 数据，执行面 0-token 守 I5 | I5 成本随工作量 |
| 总裁台/秘书 | president-console、DAILY-PLAN-TODAY、vp-wake | 唤醒/计划只读 L2 意图，人类决策不被自动 apply | I3 人控演进 |

**边界纪律**：管理面 = 决策/门禁/演进批复（VP/总裁）；执行面 = 按已批意图 dispatch/执行/验真（PO/AG）。管理面变更走 propose/apply 缝，执行面严守 S2 单派发。

---

## 2bis. 关键质量目标 + 全量 OR/DFX 影响分析

### 2bis.1 架构目标（每条带"为什么"与可证伪度量）

| 目标 | 为什么是架构级（而非实现细节） | 度量（可证伪） |
|------|-------------------------------|----------------|
| **可信交付** | 若"完成"不可信，整套组织 OS 的输出都不可信——这是系统存在的前提 | 假绿率=0：抽查 N 个绿点，每个都有真实通道证据（ping+outbox 双证） |
| **成本结构性可控** | AG 调用直接花钱；若靠自觉，规模一上来必失控（已实测 37h 哨兵风暴差点烧 token） | opus 成本 = O(deep 任务数) 而非 O(时间)；空闲态 0 token |
| **部件重用 / 零脚本扩展** | 23→N 个 AG 时，若每加一个都要改代码，组织无法规模化 | 新增 AG 仅改 WO DAG `members` 字段，脚本改动行数=0 |
| **可演进且人控** | 组织要能从运行结果改进自己，但 AI 自改能力=失控风险 | 演进只产 proposal，apply 须 VP/CEO；自动 apply 数=0 |
| **抗运行环境抖动** | 宿主（Cursor/WSL/cloud agent）会话会断、工作区会降级（已实测多次） | 干活层 systemd 守护，NRestarts 自愈；会话断不丢任务 |

### 2bis.2 全量 OR × 架构影响分析（19 OR，非关键须说明原因）

> 判据：一条 OR**有架构影响** ⟺ 它新增/改动某条抽象缝（S1–S6）或某个不变量（I1–I6）；否则它是**在既有缝内的业务/内容工作**，记"无架构影响 + 原因"。

| OR | 优先级 | 架构影响 | 落在缝/不变量 · 或 无影响原因 |
|----|--------|----------|-------------------------------|
| OR-VERIFY-001 | P0 | **有** | S3 完成判据缝 + I1 真实信号（改"完成"定义） |
| OR-RUNTIME-001 | P1 | **有** | S1 运行时缝（人格↔运行时解耦） |
| OR-RUNTIME-002 | P1 | **有** | S2/唤醒：干活层与会话层解耦（I5） |
| OR-GOV-001 | P0 | **有** | S2 派发缝 + I2 单一派发 |
| OR-SCHEDULER-001 | P1 | **有** | 触发面边界 + S2（I2）；调度器 AR |
| OR-DFX-001 | P0 | **有** | 横切：I4 fail-closed + I5 成本 + 观测缝（重试/UsageEvent） |
| OR-EVOL-001 | P0 | **有** | S6 演进缝 + I3 人控演进 |
| OR-SPEC-001 | P0 | **有** | S6 子缝：规范执行臂（spec-run 作演进 Act′） |
| OR-CAP-001 | P1 | **有（数据驱动）** | S5 能力/路由缝（matrix 升级走数据非代码，守 I3） |
| OR-CONTEXT-001 | P1 | **有** | 调度层新增"上下文预算"约束→影响 S2 preflight 入参（性能 NFR 落架构） |
| OR-ISSUE-001 | P1 | **有（轻）** | 在 S2/L2 内新增 issue 状态机；不改缝结构，但定义新数据契约 |
| OR-HMI-001 | P0 | **弱** | 主要在观测面（看板读 health/roster）；不新增缝，复用 I-观测。架构影响限于"只读投影层" |
| OR-MFLOW-001 | P0 | **弱** | 微流程 catalog 是 L2 内**数据内容**；走既有 S2 派发，不新增缝 |
| OR-TB-001 | P0 | **无（数据/内容）** | 团建是 S1–S6 缝的一次**运行实例**（产 Observe 数据），不改任何缝。原因：benchmark/roster 是业务内容 |
| OR-MKT-001 | P1 | **无** | 市场洞察是 chenfangwu 通道的一次任务内容；通道缝(S2/S1)已存在。原因：纯交付内容 |
| OR-VC-001 | P0 | **无（元/容器）** | 建仓是"把这套架构装进一个 Git 仓"的容器需求，不新增运行时缝。原因：组织/仓库脚手架 |
| OR-VC-BOOTSTRAP-001 | P0 | **元架构（可复制性）** | 不改运行缝，但对架构提"可被第二用户复制"的**部署性要求**→见 §7.1 交付模型 + UC-7 |
| OR-TOOLCHAIN-001 | P1 | **无（工程规范）** | 开发工具链约定，作用于 §6 开发视图的 Gates，不改运行架构。原因：流程规范非结构 |

**小结**：19 OR 中 **11 条触缝/不变量**（真架构需求），**3 条弱**（仅观测/数据内容），**5 条无架构影响**（团建/市场/建仓/工具链——均为既有缝内的业务内容或元容器需求，已逐条注明原因）。

### 2bis.3 隐性 DFX / 非功能需求（需求文档未显式列 OR，但对架构有强制力）

> 来自需求 §3 约束、§5 NFR、以及运行实测教训。这些"没有 OR 编号但必须落架构"的要求：

| 隐性 DFX | 来源 | 架构落点 |
|----------|------|----------|
| **可恢复性**（会话/工作区抖动不丢活） | 实测 cloud agent workspace=none ×多次 | S1/守护：systemd 干活层脱离会话；§7.3 |
| **幂等**（重启/重投不重复执行/不重复烧 token） | 实测 37h 哨兵风暴 | outbox 幂等去重 + stale 回收（待 SR-BRIDGE-STALE-001） |
| **可审计**（每个绿点可回溯证据） | I1 + 总裁"看进展" | route/model/tokenNote/complianceReceipt 字段；reviews 真源 |
| **上下文预算**（AG 处理性能不被长上下文拖垮） | OR-CONTEXT-001 + 需求性能 NFR | S2 preflight 纳入上下文预算检查（新增入参） |
| **可移植/可复制**（第二用户能搭起同一套） | OR-VC-BOOTSTRAP-001 | 真源全在 vcompany 仓；IDE/OpenClaw/Gemini 仅壳；bootstrap checklist |
| **降级可用**（某通道/模型挂了仍能干） | opus 配额波动实测 | S1 多 profile 兜底；deepEnabled 开关；headless 降级 |
| **可观测成本**（花了多少看得见） | R-18 cap、Q-COST | UsageEvent + 灵芽报表 + cost 看板 |

### 2bis.4 假设和约束

| 类别 | 内容 | 对架构的强制力 |
|------|------|----------------|
| 技术硬约束 | **opus 仅 Cursor IDE GUI 可用**，headless 仅 grok/kimi/composer（spike 实证） | 深审必须走"文件桥唤醒 IDE 会话"，不能用 API 直调——这是 §5.1 桥存在的根本原因 |
| 可信约束 | 禁手改状态/Redis 冒充 PASS；完成须双信号；默认 fail-closed | 贯穿 §5.5、§6.2 |
| 成本约束 | 灵芽 ¥50 + 预备池 ≤¥10（R-18）；订阅/Shell 优先 | §5.3.2 选型、§5.3.3 路由 |
| 组织约束 | PO 唯一 spawn；禁 AG 横向；建仓期不为本仓派 cursor-agent 写码 | §5.1 PO Hub、§6.2 |
| 环境现实 | cloud agent 重连会把工作区路径反斜杠序列化→workspace=none | §7.2 部署须 systemd 脱离会话；§8.1 干活/唤醒解耦 |

---

## 3. 架构原则与决策

### 3.1 本架构的 5 条核心原则（按对本系统的重要性排序，非清单堆砌）

1. **真实信号 > 文件推断**（最重要）。判断一个 AG"真完成"，以它**主动发出的信号**（IDE 会话调 ping）为准，文件特征（outbox 字段）仅作辅证。原因：文件可被任何脚本伪造，主动信号需要真实的会话在场。
2. **数据真源也要门禁**。`task-type-registry`、`ag-capability-matrix` 这类 L1/L2 **数据制品**，变更须走 dev→test→QA，与代码同级门禁。原因：把"散落的逻辑"收成"集中的数据真源"是对的，但若数据谁都能改，等于把"散落假绿"换成"集中假绿"。
3. **业务意图与执行实现解耦**。Checker 挂在 `taskType` 上而非挂在具体 WO 上；编排层只表达"派什么类型的活"，执行层决定"怎么调哪个通道"。原因：23 个 AG 通道各异，若编排层硬编码通道，无法重用。
4. **默认拒绝（fail-closed）**。未知 taskType、缺信号、preflight 失败、未消费超时——一律判否/隔离，不静默放行。原因：组织 OS 的错误成本是"假绿污染决策"，宁可漏报不可误报。
5. **干活层与会话层解耦**。耐久工作（路由/执行/验证）跑在 systemd 守护进程；会话只做"被唤醒来出 opus 深度产出"。原因：会话/工作区会抖动（已实测），不能让一次断线丢掉整条流水线。

### 3.2 关键架构决策与权衡（ATAM-lite）

> 架构的价值在"否决了什么"。以下是 4 个真实做过取舍的决策。

**AD-1 · 用文件队列而非消息队列（MQ）/数据库**

| | 选项 |
|---|---|
| 选 | 文件队列（inbox/outbox/done/processing）+ python 轮询/事件门控 |
| 弃 | Redis Stream / Temporal / RabbitMQ |
| 理由 | M0 规模（日 ~100 dispatch）文件足够；文件=Git 可版本化可审计、零额外服务、**0-token**；MQ 引入运维负担与"看不见的状态" |
| 代价（诚实） | 无事务、并发靠 os.rename 原子性、无内建 stale 回收（已暴露为 ISSUE-20260612-001 哨兵风暴） |
| 触发重审条件 | 通道数 >20 或日 dispatch >1000 → 重新评估引入 Redis Stream |

**AD-2 · 深审走"文件桥唤醒 IDE 会话"而非 API 直调**

| | 选项 |
|---|---|
| 选 | deep 任务 → 桥 emit 哨兵 → notify_on_output 唤醒常驻 IDE-opus 会话 |
| 弃 | 直接调 Anthropic/灵芽 API 跑 opus |
| 理由 | **硬约束**：spike 实证 opus 仅 IDE GUI 可用，headless/API 取不到 opus（订阅版）；灵芽 API 版 opus 是 metered 烧钱 |
| 代价 | 需养一个常驻 IDE 会话；唤醒依赖会话在场 |
| 缓解 | 干活层 systemd 不依赖会话；会话断只暂停 deep，routine 照跑，恢复后重挂 tail |

**AD-3 · "完成"采双信号裁决而非单看 outbox**

| | 选项 |
|---|---|
| 选 | 完成 = `ping 到达(主)` AND `outbox.done(辅)` |
| 弃 | 只看 outbox 文件存在 / 只看 outbox 字段 route≠headless |
| 理由 | 单看文件→headless 脚本可伪造（假绿）；字符串特征防伪可被配置绕过 |
| 代价 | 需 AG 会话主动调 ping，多一步 |
| 收益 | 假绿率→0；这是 Q1 的架构答案 |

**AD-4 · 演进只 propose，apply 是人类**

| | 选项 |
|---|---|
| 选 | 自省臂出 EvolutionProposal(status=proposed)，optimizer.step=VP/CEO |
| 弃 | Hermes 式后台 review 自动写盘改 skill |
| 理由 | 多 AG 组织里自动 apply L2+ 能力=失控；与 cap/门禁冲突 |
| 代价 | 演进有人工延迟 |
| 收益 | 可演进与可控的平衡点（§9 OR-EVOL） |

### 3.4 业界设计规范符合性 CHECKLIST

> 真源：`data/role-standards/checklists/arch-v1.json`（22 条）；每条 follow/tailor/waive。本表为集成评审必查实例。

| 规范 ID | 类别 | 名称 | 处置 | 证据章节 | 理由（tailor/waive 必填） |
|---------|------|------|------|----------|---------------------------|
| P-SEP-001 | 原则 | 关注点分离 | follow | §5.1、§5.6 | 业务/编排/执行/观测分层 |
| P-ABS-001 | 原则 | 依赖抽象/接口隔离 | follow | §5.2 | IRuntimeAdapter + SR-IF 契约 |
| P-FAIL-001 | 原则 | fail-closed | follow | §3.1、§5.5 | 未知 type/缺信号/超时拒绝 |
| P-LEAST-001 | 原则 | 最小权限 | follow | §5.5 | 通道/spawn 入口收敛于 PO |
| P-EVOL-001 | 原则 | 可演进/可替换 | follow | 附录A、§5.4 | TR 冻结 vs 实现分离 |
| P-OPEN-001 | 原则 | 开放封闭 | tailor | §5.2 | 契约版本化；M0 未做插件化，规模到再说 |
| M-4P1-001 | 方法 | 4+1 视图 | follow | §4–§8 | 五视图均有实质内容 |
| M-TRACE-001 | 方法 | 需求→架构追溯 | follow | §9 | 全 P0 OR 覆盖 |
| M-IF-FIRST-001 | 方法 | 接口先行 | follow | §5.2 | SR-IF 表 + TR 冻结清单 |
| M-ATAM-LITE-001 | 方法 | 架构权衡分析 | follow | §3.2 | AD-1~AD-4 备选+取舍+风险 |
| M-C4-CTX-001 | 方法 | 上下文图 | follow | §4.1 | 与需求 §4 对齐 |
| PT-ADAPTER-001 | 模式 | 适配器 | follow | 附录A | L3 IRuntimeAdapter |
| PT-HUB-001 | 模式 | Hub-Spoke 编排 | follow | §5.1 | PO 唯一 spawn |
| PT-FACADE-001 | 模式 | 门面 | follow | §5.2 | ag_dispatch 单入口 |
| PT-REPO-001 | 模式 | 文件/JSON 真源 | follow | §5.4 | data/*.json SoT |
| PT-QUEUE-001 | 模式 | 异步队列 | follow | §5.1、AD-1 | 文件队列 |
| PT-STRATEGY-001 | 模式 | 策略（通道路由） | follow | §5.3.3 | taskType→通道 |
| M-MQ-001 | 模式 | 消息队列 | waive | AD-1 | M0 规模文件队列足够，引 MQ 增运维；通道>20 重审 |
| Q-OBS-001 | 质量 | 可观测性 | follow | §8.2 | health + UsageEvent |
| Q-REL-001 | 质量 | 可靠性/重试/幂等 | follow | §5.5、§6.2 | outbox 幂等；重试预算 |
| Q-SEC-001 | 质量 | 安全/签批分离/审计 | follow | §6.2、§10 | 撰写≠签批 |
| Q-COST-001 | 质量 | 成本可观测 | follow | §5.3.3、§8.1 | deep/routine 分流 |
| Q-TEST-001 | 质量 | 可验证/机读 gate | follow | §6.3 | role_gate/contract_gate |

**汇总**：follow 21 · tailor 1 · waive 1（M-MQ-001，非 mandatory）· mandatory 项 waive 0。

---

## 4. 用例视图

### 4.1 上下文模型（系统边界）

```text
        总裁                                   VP
   (Go/No-Go·看进展·CEO级裁决)          (TR门禁·异常升级·演进审批)
        │  president-console                  │  vp-dashboard / 唤醒
        ▼                                     ▼
  ┌───────────────────────────────────────────────────────────┐
  │            虚拟公司 v1 · 编排型组织 OS                       │
  │   业务域(OR/契约) → 编排(PO/WO) → 集成(桥/Adapter)          │
  │                      ↑观测(健康/用量/门禁)  ↑演进(矩阵/profile)│
  └──────┬──────────────────────────────────────┬─────────────┘
         │ 唯一 spawn(ag_dispatch)                │ 真实完成信号(ping)
         ▼                                        ▼
   PO 陈小二(编排)                          AG 池 23 人
                          ┌────────────┬────────────┬───────────┐
                       OpenClaw     Cursor IDE    Gemini IDE   Shell
                       (spawn)      (opus 桥)     (pywinauto)  (探针)
```

边界外部实体：总裁/VP（人类）、OpenClaw Gateway、各供应商 API。系统内 AG 之间**无横向调用**，全经 PO Hub。

### 4.2 关键用例（每条 ≥5 步场景路径）

| 用例 | 参与架构元素 | 场景路径 | 失败分支 |
|------|--------------|----------|----------|
| **UC-1 工单派发** | ag_dispatch(L3)·桥·AG·Checker(L4) | ①PO 读 scheduling-input 选下一拍 ②选 taskType ③ag_dispatch preflight 查 readyForFlow ④桥写 inbox + emit 哨兵 ⑤AG 会话处理写 outbox ⑥Checker 验 ⑦归档 done | preflight 失败→暂停新派发、告警；AG 超时→重试预算内重派，超限 fail-closed |
| **UC-2 真实打卡** | run-team-hb-wo(L2)·Registry·Checker·ping(L3)·health(L4) | ①health-steward cron 09:00+ 触发 ②读 WO DAG 节点 taskType ③Registry 取 completionCheck ④AG 完成调 ping ⑤AG 写 outbox ⑥Checker verify=ping∧done ⑦绿点 | 仅 outbox 无 ping→incomplete 记 reason，不绿；未知 type→fail-closed |
| **UC-3 集成评审轮次** | WO DAG(L2)·桥(deep)·reviews(L4) | ①设计稿入 review 节点 ②派 SR 评审(架构师) ③派 AR 评审(系统工程师) ④BLOCK 回写作者 ⑤作者补稿 ⑥Round N+1 ⑦全 PASS→签批 | BLOCK 未清→不进下一阶段；撰写者自签→gate FAIL |
| **UC-4 问题单闭环** | issue_flow(L2)·dispatch(L3)·QA(L4) | ①AG 写 ISSUE-*.json ②issue_flow 登记 ③按 severity 分诊(P0 唤醒 VP) ④修复 WO dependsOn Issue ⑤QA verify ⑥closed | 无主 Issue→拒登记；修复无 verify→不许 closed |
| **UC-5 深审唤醒** | 桥哨兵(L3)·IDE-opus 会话 | ①deep_review 入 inbox ②桥认领 emit 哨兵 ③notify_on_output 唤醒 IDE 会话 ④opus 深审 ⑤写 outbox+归档 | 会话不在场→任务滞留，超时须 stale 回收(ISSUE-20260612-001) |
| **UC-6 自我演进** | 自省臂(小脑)·EvolutionProposal·VP | ①小脑 tick 扫自身 outbox ②评估复发缺陷/合规信号 ③写 .cerebellum-todos ④生成 proposal(proposed) ⑤VP 审 ⑥apply 矩阵/路由 | 绝不自 apply；VP 未批→保持原级 |
| **UC-7 VC 创建（从 0→1 建组织）** | 章程(L1)·编制 roster·runtime-profiles·bootstrap checklist·systemd | ①定义章程 In/Out + OR 基线（L1 业务域立起来） ②登记 AG 编制 roster + 每个 AG 的 runtime-profile（S1/S5 缝实例化） ③配 vp-bridge-config 通道 + 起 systemd 守护（S2 缝就位） ④按 bootstrap checklist 配 .env/hooks/看板 ⑤投冒烟任务验证 UC-1/UC-2 端到端通 ⑥总裁 Go → 进入常态运行 | 缺章程→无 L1 真源拒建；通道未就绪→preflight 不绿不派；第二用户复制时凭证缺失→checklist 阻断 |
| **UC-8 AG 入职/扩编（既有 VC 加人）** | roster·runtime-profiles·WO DAG·matrix | ①登记新 AG 身份(L1 AGENTS.md) ②挂 runtime-profile(选通道/模型) ③WO DAG members 加该 AG ④首次打卡走 UC-2 验真 ⑤团建 benchmark→matrix 定级 | 仅改数据(roster/DAG/profile)，**零脚本改动**（验证 V2 变化轴被 S5 缝吸收） |

---

## 5. 逻辑视图

### 5.1 子系统分层模型（= 过程视图，非架构本体）

> **定位澄清（回应"L1–L5 像业务逻辑不像架构"）**：下面这张 L1–L5 图描述的是**一条 OR 在组织里流动的过程阶段**（业务域→编排→集成→观测→演进）——它是**过程视图/数据流视图**，方便对齐全仓层号，但**它不是本架构的承重思考**。架构的承重思考是 §2 的 **6 条抽象缝（S1–S6）× 6 个不变量（I1–I6）**：L1–L5 是"系统在干活时数据怎么走"，S1–S6 是"系统为应对变化在哪里切了缝"。前者会随业务流程调整，后者才是稳定的架构。
>
> 换句话说：**L1–L5 回答"流程长什么样"，S1–S6 回答"为什么这样切才扛得住变化"**。下图仅供过程对齐。

```text
┌ 业务域(L1) · 稳定制品 ────────────────────────────────────┐
│ tr1-or-list · charter · roster · benchmark · 契约 YAML     │
│ task-type-registry(数据真源)                               │
└───────────────┬───────────────────────────────────────────┘
                │ 读需求/契约
┌ 编排(L2) · 推进与闸门 ▼───────────────────────────────────┐
│ PO(陈小二·唯一派发) · work_order_lib(WO DAG)               │
│ issue_flow · scheduling_input · run-team-heartbeat-wo      │
│ 集成评审轮次                                                │
└───────────────┬───────────────────────────────────────────┘
                │ dispatch 意图（不含通道细节）
┌ 运行时集成(L3) · 执行与验证 ▼─────────────────────────────┐
│ ag_dispatch(唯一门面) → IRuntimeAdapter                    │
│ vp-bridge-router(IDE/Gemini 桥) · task_type_checker        │
│ heartbeat_ping_api                                         │
└───────────────┬───────────────────────────────────────────┘
                │ evidence（用量/健康/验收）
┌ 观测门禁(L4) · 可信信号 ▼─────────────────────────────────┐
│ team-channel-health · UsageEvent · QA/spec gate · reviews  │
└───────────────┬───────────────────────────────────────────┘
                │ 反馈（score/gap）
┌ 能力演进(L5) · 批后生效 ▼─────────────────────────────────┐
│ ag-capability-matrix · agent-runtime-profiles · 自省臂      │
└───────────────────────────────────────────────────────────┘
横切：触发面(health-steward/pm-loop/cron/IDE哨兵)只唤醒 L2，不 dispatch
```

> 注（回应"L4/L5 是不是层"的质疑）：严格说 **观测与演进是横切关注点**，此处用 L4/L5 编号只为全仓层号统一；它们的本质是"贯穿 L1–L3 的反馈回路"，不是压在 L3 下的栈层。集成评审已记此为架构债（见 §10 备注）。

### 5.1bis 管理子系统逻辑视图（与任务执行流并列）

> 管理面是**决策与门禁操作系统**，与 L1–L5 任务执行流并列（非包含）。管理面负责"定规则、批演进、看门禁"，执行面负责"按规则 dispatch/执行/验真"。

```text
管理面 (决策/门禁)
├── 组织编制 (L1 数据) : roster + team-members + AGENTS.md
├── IPD 门径 (L1/L2) : 里程碑 · TR 冻结 · project-norms
├── 治理门禁 (L2/L4) : reviews · exception · role_gate · spec gate
├── 成本演进 (L5) : ag-cost-config · matrix · cerebellum filter
└── 总裁台 (横切) : president-console · DAILY-PLAN · wake reconcile
          ↓ 决策结果（propose/apply 缝）
执行面 (L2 编排 → L3 执行)
```

**与任务流边界**：
- 管理面输出：已签批的 OR/能力矩阵/门禁规则（L1/L5 数据）
- 执行面输入：仅读已批制品，按 S2 派发意图执行
- 严禁：管理面直接 dispatch（违 I2）；执行面自改 gate/矩阵（违 I3/I4）

此视图补足原稿"偏重 dispatch" 的不足，使架构同时覆盖 VC 管理 OS 与任务 OS。

### 5.2 接口设计（SR-IF 全表 · 含 payload 与失败语义）

| 接口 ID | 名称 | owner | callers | 同步性 | 请求/响应 payload | 失败 / fail-closed |
|---------|------|-------|---------|--------|-------------------|--------------------|
| SR-IF-00 | 触发→L2 唤醒 | health-steward/pm-loop | L2 执行器 | 异步 | `{trigger, ts}` → 无返回 | 触发面只唤醒不 dispatch；失败仅记日志，不阻断 |
| SR-IF-01 | TaskType Registry 读 | task_type_registry | run-team-hb-wo, Checker | 读 | key=taskType → `{id, execMethod, completionCheck, owner, version}` | 写入非 dev→test→QA 链路→CI gate 拒；读未知 id→调用方 fail-closed |
| SR-IF-02 | Checker.verify | task_type_checker | run-team-hb-wo | 同步纯函数 | `verify(taskType, evidence, registry)` → `{passed:bool, reason:str}` | 未知 type→`passed=false`；纯函数无 IO |
| SR-IF-03 | dispatch_task | ag_dispatch | issue_flow, 调度器 | 异步 | `dispatch_task(memberId, taskId, prompt)` → `{ok, taskId, route}` | preflight 失败→暂停新派发，**不**暂停存量；超时→重试预算 |
| SR-IF-04 | heartbeat ping | vp-dashboard | IDE 会话 | 同步 | `POST /api/heartbeat/ping {agent, taskId}` → `{ok}` | 仅 IDE 会话来源；脚本/CLI 来源→拒绝(403 语义) |
| SR-IF-05 | bridge wake | vp-bridge-router | IDE 会话 | 异步 | inbox/<id>.json + 哨兵行 + .bridge-wake.json | 未消费→退避+stale 回收(SR-BRIDGE-STALE-001) |
| SR-IF-06 | runtime-invoke | IRuntimeAdapter | ag_dispatch | 异步 | `runtime-invoke-v1.schema.json` | TR1 冻结 schema；实现 TR3 |

每条 SR-IF 都遵循 §3.1 原则 4（fail-closed）。**TR1 冻结清单** = SR-IF-01/02/04/06 的 schema + SR-IF-03 的函数签名。

### 5.3 技术模型

#### 5.3.1 技术架构总述（当前实现 = 抽象缝的一种落地，非架构本身）

> **回应"后端只是当前状态、会扩展"**：下面描述的文件队列/systemd/IDE 桥是 §2 抽象缝 **S1（运行时）、S2（派发）、S5（能力/路由）当前的实现选择**，**不是架构本体**。架构要求的是"这些缝的契约稳定、实现可换"（不变量 I5 + 变化轴 V5）。判据：换掉下面任一实现，只要守住对应 SR-IF 契约，业务其余部分不动。

三段式（当前实现）：**文件真源 → 0-token 编排/路由（systemd 守护）→ 会话执行（IDE/headless）**。精髓是"贵资源（opus 会话）只在真有 deep 活时被唤醒一次"。

**已规划的扩展路径（架构已为之留缝，非现做）**：

| 变化轴 | 当前实现 | 扩展实现（缝不变） | 触发条件 |
|--------|----------|--------------------|----------|
| V5 后端 | 文件队列 | Redis Stream / MQ（S2 契约 SR-IF-03 不变） | 通道>20 或日>1000 dispatch |
| V1 运行时 | IDE 桥 + headless | opus 开放 API 后直调（S1 契约 SR-IF-06 不变） | 供应商放开 |
| V3 通道 | IDE/Gemini/OpenClaw/Shell | 新通道(如企业 IM)（S2 路由表加项） | 新接入需求 |
| V6 供应商 | DeepSeek/Cursor/灵芽 | 新供应商（S5 profile 加项，数据驱动） | 成本/能力变化 |

→ 所以本文 §7 部署、§8 运行描述的是**当前实现快照**；架构的承诺是 §2 的缝与契约，不是这张快照。

#### 5.3.2 技术选型（带备选与理由）

| 领域 | 选型 | 备选 | 理由 | 重审条件 |
|------|------|------|------|----------|
| 编排/队列 | 文件队列+python 轮询 | Redis Stream / Temporal | M0 规模够、0-token、可审计（AD-1） | 通道>20 或日>1000 |
| 运行时 | IRuntimeAdapter→OpenClaw/IDE 桥 | 直连供应商 API | 人格/运行时解耦；opus 仅 IDE（AD-2） | opus 开放 API 后 |
| 唤醒 | 哨兵+notify_on_output | 固定 /loop 轮询唤醒 | 空闲 0-token；不烧钱 | — |
| 守护 | systemd --user(Linger) | 会话内后台 shell | 抗工作区抖动、自愈（实测必要） | — |
| 模型路由 | deep=IDE-opus / routine=headless grok | 全 metered API | 成本最优、按难度分级 | 配额政策变 |

#### 5.3.3 关键技术方案（展开）

- **Checker 挂 taskType**（OR-VERIFY-001）：Registry 把"某类任务怎么算完成"声明为数据（`completionCheck` DSL），Checker 是解释该 DSL 的纯函数。新增 AG 不动代码，只在 WO DAG 加 members + 选已注册 taskType。
- **双信号完成裁决**（AD-3）：`完成 = ping(主) AND outbox.done(辅)`。ping 由 IDE 会话主动发，证明"真有会话在场干了活"；outbox 提供产出内容。两者缺一 = incomplete。
- **成本分级路由**：`taskType=deep_review/debate` → 唤醒 IDE-opus（订阅内，按任务计）；`routine/auto` → headless grok（订阅内，近免费，可并发）。0-token 路由层只在 deep 真到达时才 emit 哨兵，空闲不唤醒。
- **干活/唤醒解耦**（OR-RUNTIME-002）：systemd 桥负责路由/执行/写 wake（耐久）；会话侧只 tail 哨兵日志被唤醒（易失但不丢活）。

### 5.4 数据模型与演进数据流

| 实体 | 真源 | 层 | 谁可写 |
|------|------|----|--------|
| OR 清单 | `data/tr1-or-list.json` | L1 | VP（经 OR 流程） |
| 能力矩阵 | `data/ag-capability-matrix.json` | L1/L5 | VP apply（演进门控） |
| TaskType Registry | `data/task-type-registry.json` | L2 数据 | dev→test→QA 链路 |
| 运行时 profile | `data/agent-runtime-profiles.json` | L5 | VP |
| 桥配置 | `data/vp-bridge-config.json` | L3 | PO/VP |
| 问题单 | `data/issues/ISSUE-*.json` | L2 | issue_flow（状态机） |
| 任务/结果 | `data/<ch>/{inbox,outbox,done}` | L3 | 桥 + AG |

**演进数据流（Q4 / OR-EVOL）**：

```text
运行(dispatch/verify) ─► UsageEvent + outbox + roster (Observe)
        ─► 自省臂/evaluate (score, gap, 复发BLOCK)
        ─► EvolutionProposal(proposed)
        ─► VP/CEO 审 ── 批 ─► apply matrix/profile/route
                        └ 否 ─► 保持原级，记 reason
```

### 5.5 安全韧性模型

**触发面（OR-SCHEDULER-001，非 L1）**：health-steward(cron)/pm-loop(tick)/cron/IDE 哨兵，**只唤醒 L2，禁直接 dispatch 成员**。

**威胁-控制表**：

| 威胁 | 控制 | 韧性策略 | 状态 |
|------|------|----------|------|
| headless 冒充 IDE 完成（假绿） | 双信号(ping∧done)；ping 仅 IDE 来源 | Checker fail-closed，缺信号记 reason | ✅ 设计定 |
| 数据真源绕 gate 直改（held-bypass） | Registry/matrix 变更须 dev→test→QA + CI diff gate | 无测试/签字→BLOCK | ⏳ G-REGISTRY 待建 |
| 未知 taskType 静默 pass | Checker 未知 type→false | 枚举冻结+版本化 | ✅ |
| 调度三方抢派 | 单一 dispatch 节点(PO)；VP 经 deliver_scheduler_async | pm-loop 仅写 scheduling-input | ✅ |
| 桥任务无人消费无限 rearm（哨兵风暴） | stale 回收（rearm 计数+超时归档） | 超限→stale/ 目录+告警+停 emit | ⏳ SR-BRIDGE-STALE-001 开发中 |
| 会话/工作区抖动丢任务 | 干活层 systemd 守护脱离会话 | NRestarts 自愈；会话断不丢活 | ✅ 已落地 |

### 5.6 逻辑视图架构元素清单（15 元素，含调用关系）

| ID | 名称 | 层 | 类型 | 关联 | 调用关系 |
|----|------|----|------|------|----------|
| E-01 | tr1-or-list | L1 | 数据 | 全 OR | 被 L2 读 |
| E-02 | work_order_lib | L2 | 库 | WO DAG | 调 ag_dispatch；被 PO 调 |
| E-03 | issue_flow | L2 | 模块 | OR-ISSUE | 扫 outbox→dispatch/bridge |
| E-04 | scheduling_input_lib | L2 | 库 | OR-SCHEDULER | pm-loop 写；PO 读 |
| E-05 | task_type_registry | L2 | 数据 | OR-VERIFY | 被 hb-wo/Checker 读 |
| E-06 | run-team-heartbeat-wo | L2 | 执行器 | OR-VERIFY | 读 Registry→dispatch→Checker |
| E-07 | ag_dispatch | L3 | 门面 | SR-IF-03 | preflight→bridge/spawn |
| E-08 | vp-bridge-router | L3 | 守护 | SR-IF-05 | 路由 inbox→headless/哨兵；写 wake；调 issue_flow/自省臂 tick |
| E-09 | task_type_checker | L3 | 纯函数 | SR-IF-02 | 被 hb-wo 调；读 Registry |
| E-10 | heartbeat_ping_api | L3 | 接口 | SR-IF-04 | 被 IDE 会话调；写 health |
| E-11 | IRuntimeAdapter | L3 | 契约 | SR-IF-06 | 被 ag_dispatch 调；TR3 实现 |
| E-12 | team-channel-health | L4 | 模块 | OR-DFX | 探针→readyForFlow→门控 |
| E-13 | health-steward | 触发面 | 守护 | OR-SCHEDULER | cron 唤醒 L2；自愈 |
| E-14 | ag-capability-matrix | L1/L5 | 数据 | OR-CAP/EVOL | 演进 apply 写 |
| E-15 | cfz-self-evolve(自省臂) | L5 | 模块 | OR-EVOL | 小脑 tick 调；扫 outbox→proposal |

---

## 6. 开发视图

### 6.1 代码模型与依赖

```text
work_order_lib ─► ag_dispatch ─► scheduler_lib
issue_flow ─► bridge_enqueue ─► (data/<ch>/inbox)
           └► pm_wake_store / vp_wake_store
vp-bridge-router ─► bridge_wake_store
                 ├► issue_flow.tick
                 ├► cfz-self-evolve.tick   (自省臂)
                 └► ds-fallback-exec
run-team-heartbeat-wo ─► task_type_checker ─► (只读) task_type_registry
```

依赖规则：上层可依赖下层契约，**禁反向**；Checker 不依赖任何写盘模块（纯函数）。

### 6.2 AR/模块边界约束（禁止项）

| 组件 | 禁止 | 违反检测 |
|------|------|----------|
| task_type_checker | 写 outbox/任何 IO；硬编码业务；未知 type 静默 pass | 单测 + 代码评审 |
| task_type_registry | 非 dev→test→QA 写入；运行期热改 | G-REGISTRY |
| run-team-heartbeat-wo | 成员硬编码（须来自 WO DAG） | 评审 |
| ag_dispatch | 派发前不跑 preflight | 集成测试 |
| pm-loop / VP | 绕 PO 直接 dispatch | 评审 + scheduling-input 审计 |
| heartbeat_ping_api | 接受脚本/CLI 来源 | 来源校验单测 |
| 自省臂 | 自动 apply 任何演进 | 代码审 + proposal status 检查 |

### 6.3 验收门禁（Gates）

| Gate | 命令 | 通过条件 | Owner |
|------|------|---------|-------|
| G-ARCH | `role_gate.py --gate arch-delivery-gate-v1` | 19 检查全 PASS | 架构师自跑 |
| G-OR | `spec-verify-tr1-or.py` | OR 九项齐全 | VP |
| G-CONTRACT | `contract_gate.py` | archLayer 合法、零违规 | 陈方思 |
| G-CHECKER | `pytest tests/test_task_type_checker.py` | headless 反例拒、IDE 正例过 | 陈方筋 |
| G-REGISTRY | registry diff gate（待建） | 变更带测试+QA 签字 | 陈方思 |
| G-DOC | `vp-doc-consistency-check.py` | 代码-文档一致 | VP |

### 6.4 构建模型

| 产物 | 构建 | gate |
|------|------|------|
| 契约 YAML | `data/contracts/active/*.yaml` | contract_gate |
| TaskType Registry | `data/task-type-registry.json` | G-REGISTRY |
| OR 渲染 | `or-render-list.py` | G-OR |
| 架构交付件 | 本文 | G-ARCH |

---

## 7. 部署视图

### 7.1 交付模型

文档（docs/03-ipd, 05-arch）+ 契约（data/contracts）+ 看板（dashboard/*.html）+ 配置（data/*.json）+ systemd unit。

### 7.2 部署拓扑

```text
┌ WSL (Linux · 主) ─────────────────────────────────────────┐
│ systemd --user (Linger=yes):                               │
│   vp-bridge-router.service  ← Restart=always, 抗抖动        │
│ 常驻进程: vp-dashboard(:18766) · OpenClaw Gateway(:18789)  │
│ 文件队列: data/<ch>/{inbox,outbox,done,processing,stale}   │
│ 会话: Cursor IDE-opus(陈方柱) · DeepSeek(陈方思)            │
└──────────────┬─────────────────────────────────────────────┘
               │ 文件桥(pywinauto, 跨 WSL/Win)
┌ Windows ─────▼─────────────────────────────────────────────┐
│ VS Code + Gemini IDE 订阅聊天(陈方无)                       │
└────────────────────────────────────────────────────────────┘
```

| 节点 | 进程 | 端口/路径 | 依赖 | 失败影响 |
|------|------|-----------|------|----------|
| dashboard | vp-dashboard | :18766 | health.json | 看板不可看，不影响派发 |
| gateway | OpenClaw | :18789 | profiles | spawn 类不可用，桥类仍可 |
| bridge | vp-bridge-router.service | systemd | bridge-config | 全线停（故 systemd 守护） |
| ping | /api/heartbeat/ping | :18766 | IDE 会话 | 打卡判定缺主信号 |

### 7.3 已知部署风险

cloud agent 重连把工作区路径反斜杠序列化→workspace=none→会话侧文件工具失效。**架构对策**：干活层 systemd 不受影响（绝对路径）；只有会话侧 tail/写盘受影响，恢复后重挂。根治需宿主侧（Cursor 客户端序列化修复）。

---

## 8. 运行视图

### 8.1 运行时架构

```text
触发面 ─唤醒─► L2 编排 ─dispatch─► L3 执行 ─verify─► L4 门禁 ─► 看板/演进
(cron/tick)   (issue_flow/WO)   (桥/IDE/headless)  (Checker/health)

常驻：
 1. vp-bridge-router.service  — 轮询 inbox + drain 哨兵 + issue_flow.tick + 自省臂.tick（0-token）
 2. 会话侧 tail               — 唤醒层（易失，不丢活）
 3. pm-loop                   — 周期刷 scheduling-input
成本不变量：空闲态 0 token；opus 仅 deep 任务唤醒一次。
```

### 8.2 关键时序

**派发**（见 §4.2 UC-1）、**打卡双信号**（UC-2）、**评审轮次**（UC-3）。三条核心时序的失败分支均在 §4.2 失败分支列与 §5.5 韧性表。

**打卡时序细化**：

```text
health-steward(cron 09:00+) → run-team-hb-wo 读 WO DAG
  → 逐节点 taskType → Registry.completionCheck
  → dispatch 各 AG → AG 完成: POST ping + 写 outbox
  → Checker.verify(ping∧done) → 真绿; 否则 incomplete(reason)
  → team-channel-health 刷新 → 看板
```

### 8.3 可观测与运维

| 信号 | 来源 | 看板 |
|------|------|------|
| 团队健康 | team-channel-health.json | team-admin |
| 项目健康 | scheduling-input.json | work-orders-overview |
| 问题单 | data/issues/ | issues.html |
| 成本 | UsageEvent/灵芽报表 | cost |
| 桥/自省 | vp-bridge-router.log / cfz-self-evolve.log | — |

观测挂接点：ping→health；Checker.verify→reviews；dispatch→UsageEvent；自省臂→.cerebellum-todos + proposals。

---

## 9. OR→架构追溯矩阵（全 OR，禁空）

> 全量 OR×架构影响（含"无影响+原因"）的判定已在 **§2bis.2**；隐性 DFX 在 **§2bis.3**。本表给每条 OR 的层/元素/接口/失败模式落点，"架构层"列仅过程视图参照，**真正落点看"缝"列**。

| OR | 优先级 | 缝/不变量 | 架构层(过程) | 架构元素 | 关键接口 | 失败模式覆盖 |
|----|--------|-----------|--------------|----------|----------|--------------|
| OR-VC-001 | P0 | 元容器 | L1 | or-list/charter/IPD 制品 | — | 缺章程拒建(UC-7) |
| OR-HMI-001 | P0 | — | L4 | vp-dashboard/team-admin | /api/health/channels | 看板降级不阻派发 |
| OR-TB-001 | P0 | — | L1/L5 | roster/benchmark/matrix | — | green 不再 spawn |
| OR-DFX-001 | P0 | Q3 | L4 | team-channel-health/UsageEvent | SR-IF-03 | preflight fail→暂停新派 |
| OR-GOV-001 | P0 | Q2 | L2/L3 | ag_dispatch 单一派发 | SR-IF-03 | 越权 dispatch→评审拒 |
| OR-RUNTIME-001 | P0 | Q2/Q3 | L3/L5 | 桥/runtime-profiles | SR-IF-05/06 | opus 不可用→headless 降级 |
| OR-VERIFY-001 | P0 | Q1 | L2/L3 | registry/checker/ping | SR-IF-01/02/04 | 未知 type/缺信号 fail-closed |
| OR-SCHEDULER-001 | P1 | Q2 | 触发面/L2 | health-steward/调度器 AR | SR-IF-00 | 触发面不 dispatch |
| OR-ISSUE-001 | P1 | — | L2 | issue_flow/ISSUE schema | — | 无主/无 verify 拒 closed |
| OR-VP-ROUTINE-001 | P1 | — | L4 | vp-cerebellum/日报 | — | 12-14 不唤醒 |
| OR-RUNTIME-002 | P1 | Q3 | L3 | systemd 守护/事件门控 | SR-IF-05 | stale 回收 |
| OR-MFLOW-001 | P1 | — | L2 | micro-flow-catalog | — | 变更走 CCB |
| OR-CAP-001 | P1 | Q4 | L5 | ag-capability-matrix | — | 无验收不升级 |
| OR-EVOL-001 | P2 | Q4 | L5 | EvolutionProposal/自省臂 | — | 绝不自 apply |
| OR-SPEC-001 | P1 | Q4 | L4 | spec-registry/spec-run | — | skip≠PASS |
| OR-MKT-001 | P1 | — | L3 | chenfangwu Gemini 桥 | execScript | 失败 skip 登记非 PASS |
| OR-VC-BOOTSTRAP-001 | P1 | — | L1 | bootstrap checklist | — | 不替代门禁 |
| OR-TOOLCHAIN-001 | P2 | — | L4 | 工具链规范 | — | — |

---

## 10. 架构评审结论

> **本撰写任务 verdict 留空（null）**——撰写与签批分离（§3.1 安全原则、L2 红线），评审由独立任务填写。

| 层级 | 评审人 | verdict | outbox |
|------|--------|---------|--------|
| SR 同行评审 | 陈方弦 | （待评审任务） | — |
| AR 会签 | 陈方思 | （待评审任务） | — |
| 集成 REV | 陈正孤 | （待评审任务） | — |

**架构师自留架构债**（交评审确认，不自行 PASS）：

1. **L4/L5 层号争议**：观测/演进本质是横切关注点，当前用栈层编号属全仓统一妥协；建议后续以"横切关注点"重标（已记，排期再议）。
2. **G-REGISTRY / SR-BRIDGE-STALE-001 未上线**：两个 fail-closed 控制点仍是"设计定、实现欠"，标 TR1 遗留。

---

*本版 2026-06-15 全量重写 · §1–§10 · 4 承重墙 + 4+1 + ATAM-lite + 全 OR 追溯 · 架构师主笔 · awaiting_review*
