> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# 虚拟公司 v1（vcompany-v1）· 架构设计说明书

> **当前稿版本**：**V1.2**（2026-06-21）· 内部迭代 V6.4 · §5.1.1 层内关系+图例

> **状态**：`awaiting_review`（撰写∥签批分离，撰写者不自签 PASS/FAIL；§10 verdict 留空待会签）
> **分层权威**：**本文是 vcompany-v1 公司级架构层次与切面的唯一权威来源**；`docs/05-arch/L1-L5运行时分层词典_V1.md` 从属（词典原 L1–L5 是"单个 AG 内部执行栈"级别，须按 §11 重定级，词典由 SR 在架构定稿后按 diff 同步，本版不改词典）。
> **运行基座层详设**：最底层 L5 内部复杂度单独成文 [`docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md`](../05-arch/VC-V1-运行基座层与AG内部架构详设.md)，含其**核心章「L5 抽象边界与受控泄漏管理」**。本文只放 L5 下钻指针 + 概要（§5.7）。
> **输入真源**：`docs/03-ipd/VC-V1-需求分析和系统设计.md`（第一篇·第二篇 SR/AR）、`data/tr1-or-list.json`（20 OR，含 OR-MEETING-001 群聊会议）、`data/role-standards/checklists/arch-v1.json`（CHECKLIST 真源）、`docs/templates/交付件_架构设计说明书.md`。
> **泛化纪律**：本文**不内联原型实例数字**（AG 现有人数、cap 金额、阈值等一律写 **N / 引配置真源**）；仅在表达**真实规格/契约**时出现数字。

---

## 文档信息

| 项 | 内容 |
|----|------|
| 项目名称 | 虚拟公司 v1（vcompany-v1）—— AI 编排型组织操作系统 |
| 版本 | V1.2（2026-06-21 · 内部迭代 V6.1；对齐需求 V1.13） |
| 修订日期 | 2026-06-21 |
| 作者 | 架构师 |
| 关联工单 | WO-DESIGN-TR1-ARCH |
| 需求分析引用 | `docs/03-ipd/VC-V1-需求分析和系统设计.md`（**V1.13**） |
| OR 机读真源 | `data/tr1-or-list.json`（**25 OR**） |
| CHECKLIST 真源 | `data/role-standards/checklists/arch-v1.json` |
| L5 详设 | `docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md` |
| 评审结论 | §10（verdict 留空，待 SR/AR 会签） |
| 修订过程 | 见文末 §13 修订记录 |

---

## 1. 简介

### 1.1 目的

vcompany-v1 要回答：**如何把"N 个 AI Agent 员工 + 人类（总裁/VP）组成的公司"做成可观测、可验收、可演进的软件系统**，并在"最贵资源（订阅版 opus 会话）空闲时零成本"的铁律下持续运转。

支撑目标：
1. **公司级而非员工级架构**：层次刻画"一家虚拟公司怎么运转"（决策→经营→执行→能力→基座），单个 AG 内部执行栈只是基座层下钻（§5.7 + 详设文档）。
2. **抵抗变化**：当前实现（文件队列 + 0-token 轮询 + systemd 守护 + IDE 会话）只是一种实现；架构要让换 MQ/DB/编排器/模型时改动被关进边界（§3.5）。
3. **可信完成**：看板"绿"必须等价于"真实通道真完成"，非脚本伪造。
4. **经营可控**：这是一家**公司**；总裁/VP 要能决策、守红线、过门径、调资源、管成本、看进展。

### 1.2 范围

| 维度 | In | Out |
|------|----|----|
| 层次 | 公司级 5 层（决策治理/经营管理/业务执行/能力资源/运行基座） | 单 AR 代码级详设（TR2） |
| 切面 | 3 面（数据/控制/管理）× 5 层矩阵 | AG 横向自治协商（M2 后） |
| 视图 | 领域 4+1 + OR→架构追溯 + 三视图元素一致 | 单 AG 内部栈实现（详见 L5 详设文档） |
| 演进 | M0 当前态 + M1/M2 抽象边界 | M1 FlowRunner/原生桥端点实现细节 |
| **校验范围** | **流程正确**（走了对的派发/门禁/通道，checker 机判） | **内容/语义正确**（产出本身对不对，见下声明） |

> **语义质量边界声明（P15）**：本架构的 checker/gate 守的是 **"流程正确"**（route 合法、时间差>0、走了门禁），**不保证 "内容/语义正确"**（如 AG 写的架构文档是否自洽、代码是否有隐患）。TR1/M0 **语义质量由人类 review（SR/AR/集成会签、VP/总裁）兜底**，不声称机判覆盖。演进方向（M1+，DEBT 登记）：给语义质量至少一个机判锚——spec-run 输出能否回答 OR、交付件 DoD 机读校验。**不把"可信"悄悄降级为"可信流程"——此处显式分清。**

**澄清 A — 公司级层次 ≠ 单 AG 内部栈**：本文 5 层是公司/组织级；"AG 员工内部的脑/小脑/通信/平台"是员工级子架构，归运行基座层下钻（§5.7 + 详设文档）。

**澄清 B — 业务域的"管理/执行" ≠ 架构的"数据/控制/管理面"**：

| 概念 | 属于 | 回答 | 例 |
|------|------|------|----|
| 业务域·**管理域** | 需求/领域（WHAT） | 公司**经营自己** | 建仓、团建、能力认证、能力演进、门径评审 |
| 业务域·**执行域** | 需求/领域（WHAT） | 公司**对项目做业务** | 按 IPD 出需求/架构/开发/测试/QA |
| 架构·**数据/控制/管理面** | 架构（HOW，技术切分） | 系统**怎么**搬运/调度/治理 | §3.2 |

关键：业务域一项活动（无论管理域/执行域）都会同时穿过三个架构面。"域 ≠ 面"，全文不再把"管理/执行"当架构切面。

---

## 2. 架构和关键质量目标

### 2.1 架构目标

| 目标 | 说明 | 度量 |
|------|------|------|
| 部件重用 | 一套派发/验证/唤醒/治理原语供现有 N 个 AG 与未来扩展共用 | 新增一个 AG 改动文件数 ≤ 2（名册 + 工单成员），脚本 0 改动 |
| 低成本 | 贵资源成本 = O(深度任务数)，非 O(时间)；空闲 0 token | 空转窗口 TOKEN = 0；deep 任务唤醒 ≤ 1 次/任务 |
| 高可信 | "绿"= 真实通道真完成；伪造证据必被拒 | 伪造 outbox 全被拒；真实 IDE outbox 全通过 |
| 可演进 | 编排/运行时/验证/成本策略可替换，TR 冻结契约非实现 | 实现替换不触发契约 owner 外连锁改动 |
| 可经营 | 总裁/VP 能决策、守门径、调资源、管成本、看进展 | 管理面动作有单一入口、可审计、人控不可被 AI 绕过 |

**当前版本目标（TR1/M0）**：确立公司级 5 层 × 3 面模型及落格矩阵（§3.1–§3.3）；冻结 5 不变量 + 变化轴边界（§3.5–§3.6）；给出 L5 窄接口（invoke + 能力描述符，§5.7 + 详设）；三视图元素一一对应（§6.5）；全 20 OR 影响判定（§9）；论证 3 面够不够（§3.7）。

### 2.2 关键架构需求

| 需求/OR | 架构影响 | 落点（层/面） | 优先级 |
|---------|----------|---------------|--------|
| OR-GOV-001 PO 唯一 spawn | 单一派发（INV-1）；Hub-Spoke 派发门面 | 经营管理·控制面 | P0 |
| OR-RUNTIME-001 运行时解耦 | 运行时适配器 + 能力描述符（A1）隔离模型/通道 | 运行基座·控制+数据面 | P0 |
| OR-RUNTIME-002 唤醒事件门控 | 触发面契约（A3/INV-2）；0-token 空闲 | 运行基座·控制面 | P0 |
| OR-VERIFY-001 真实交付验证 | 任务类型注册表 + 完成校验器（A4/INV-3） | 经营管理·控制面 + 能力资源 | P0 |
| OR-SCHEDULER-001 调度归位 | 调度门面 + 触发/执行分离（A2） | 经营管理·控制面 | P0 |
| OR-DFX-001 可靠性 + UsageEvent | fail-closed（INV-5）+ 成本核算器（A5） | 经营管理·管理面 | P0 |
| OR-EVOL-001/SPEC-001 能力演进 | 能力演进登记 + 人控 apply（INV-4） | 能力资源·管理面 + 决策治理 | P0 |
| OR-VC-001 / BOOTSTRAP 建仓/0→1 | 公司真源结构 + IPD 门径 | 决策治理 + 能力资源 | P0 |
| OR-HMI-001 总裁人机接口 | 进展看板/经营控制台（管理面观测） | 经营管理·管理面 | P0 |
| OR-ISSUE-001 问题单闭环 | 问题单状态机接入升级 | 业务执行 + 经营管理·管理面 | P1 |
| OR-VP-ROUTINE-001 VP 例行自动化 | 0-LLM 巡检 + 异常唤醒回路 | 经营管理·管理面 | P1 |
| OR-CONTEXT-001 上下文预算 | 会话预算管理器横切 | 经营管理·控制面 | P1 |
| OR-MEETING-001 群聊会议 | 协作拓扑（A9）：会议主持编排器（控制面）+ 会议机要员（管理面） | 经营管理·控制面 + 业务执行·管理面 | P1 |
| （跨机协作场景，UC-8） | 分布协作（A10）：跨机接入网关 + 身份与信任边界 | 运行基座·数据面 + 管理面 | P1（待补 OR） |

### 2.3 假设和约束

| 类别 | 内容 |
|------|------|
| 生命周期 | M0 文档+脚本运营态；M1 引入 FlowRunner/原生桥端点；实现替换不得破坏 §5.3 冻结契约 |
| 可信 | 撰写∥签批分离（Q-SEC-001）；演进 apply 须 VP/CEO（INV-4）；真源版本化机读、禁手改（INV-3）；伪造证据 fail-closed（INV-5） |
| 全球化 | 中文为主；WSL 访问 Google 可能失败（E4），市场步可 skip 且登记非 PASS |
| 技术规范 | **opus 仅 Cursor IDE GUI 可用**；headless 仅 grok/kimi/composer → 深度任务必须经文件桥唤醒常驻 IDE 会话，不可 API 直调 opus（受控泄漏，详设 L5-LEAK-1） |
| 成本 | cap/预算引配置真源 `data/ag-cost-config.json` / `data/tr1-claude-budget.json`（架构不内联金额）；巡检脚本 0 LLM；贵资源事件门控（INV-2） |

### 2.4 非功能需求（NFR）— 按三面分布（不当作"面"）

> "可观测/安全/成本/可靠/演进"是质量属性，应作为属性分布在三面实现，而非与数据/控制/管理并列成面。

| NFR | 主要落在哪面 | 强制力要求 | 机判/验证线索 |
|-----|--------------|-----------|----------------|
| 可观测性 | 管理面(+控制面信号) | 健康/用量/门禁信号可读、看板无 404 | 健康文件、UsageEvent、看板 HTTP 探针 |
| 安全 | 三面 | 数据面=载荷完整；控制面=派发鉴权(INV-1)；管理面=签批分离(INV-4)；跨机=身份信任(详设§5) | spawn 仅 PO；指令仅看板写入；apply 须 VP；接入须认证 |
| 成本可观测 | 管理面+控制面 | 成本随任务数非时间；可归因可设 cap（INV-2） | 空转 TOKEN=0；usage-events 含 billable/taskRef；超 cap 升级 |
| 可靠性 | 数据面+控制面 | E1–E5 + maxAttempts(配置) + 幂等；失败 billable=false | 重复 verify 稳定；outbox 以 taskId 幂等；无无限重试 |
| 可恢复性 | 数据面(真源)+基座 | 进程/会话崩溃可从真源+队列重建 | 杀进程重启后未消费项可被重新拾起 |
| 可移植性 | 三面(经契约) | 队列/编排/运行时/存储可替换不绑死 | 换 MQ/DB/编排器/模型不触发契约 owner 外连锁改动 |
| 可演进性 | 管理面(写回控制面配置) | AI 提案、人 apply、批后生效、可审计（INV-4） | 演进登记 schema；held_until；apply 失败回滚 |
| 可验证性 | 控制面(验真)+管理面(门禁) | 机读 gate / 纯函数校验 | contract_gate / role_gate / 校验器单测 |

---

## 3. 架构原则与核心模型

### 3.0 勾选的架构原则

- [x] 关注点分离（5 层职责单一 + 3 面正交） — §3.1–§3.3
- [x] 可替换性优先（运行时适配器 + 能力描述符） — §3.5 A1、详设 §2
- [x] 业务逻辑与实现解耦（控制面意图 vs 数据面传输） — §3.2
- [x] 分层设计（公司级 5 层，依赖向下） — §3.1
- [x] 接口抽象和隔离（契约先行 + fail-closed；L5 窄接口白名单） — §5.3、详设 §2.3
- [x] 基于失效设计（fail-closed、重试预算） — §5.6
- [x] 架构级安全（签批分离、人控演进、最小权限、跨机身份信任） — §3.6、§5.5

### 3.1 公司级分层模型（5 层，依赖向下）

> 旧的"业务域→编排→集成→观测→演进"刻画的是单个 AG 员工内部执行栈（员工级），不是公司层次。公司层次回答"公司怎么决策、怎么经营、怎么干活、靠谁干、跑在什么上"。

| 层 | 公司级职责 | 主要架构元素（名称｜id） | 依赖 |
|----|------------|--------------------------|------|
| **L1 决策治理层** | 公司怎么决策、守什么红线 | 治理决策台｜gov-console、门径闸｜ipd-gate、变更控制委员会｜ccb | 靠 L2 落地 |
| **L2 经营管理层** | 规划/编排/门禁/资源成本调配/异常升级 | 调度门面｜dispatcher、工单推进引擎｜wo-dag、完成校验器｜checker、会议主持编排器｜moderator、会话预算管理器｜session-budget、门禁引擎｜gate-engine、成本核算器｜cost-ledger、经营控制与巡检台｜vp-console、进展看板｜dashboard | 靠 L3 产出 |
| **L3 业务执行层** | 按 IPD 流程产出业务交付 | AG 员工执行体｜ag-worker、交付件回执库｜deliverable-store、会议机要员｜secretary、问题单状态机｜issue-fsm | 靠 L4 上岗 |
| **L4 能力资源层** | 公司有哪些人、什么能力 | 编制名册｜roster、能力矩阵｜capability-matrix、能力演进登记｜evolution-ledger、任务类型注册表｜tasktype-registry、运行时画像｜runtime-profile | 靠 L5 运行 |
| **L5 运行基座层** | 员工跑在什么上面（详见详设文档，**对上仅 4 个窄接口**） | 触发面｜trigger-plane、路由选择器｜route-selector、运行时适配器｜runtime-adapter、文件桥与队列｜file-bridge、跨机接入网关｜cross-host-gateway、身份与信任边界｜identity-trust、运行时与供应商｜runtime-providers、守护与通信原语｜daemon-comms、AG 内部子架构｜ag-internal | （最底层） |

**依赖方向**：决策(L1)靠经营(L2)落地 → 经营靠执行(L3)产出 → 执行靠能力(L4)上岗 → 能力靠基座(L5)运行。上层只依赖下层稳定契约。

### 3.2 三面模型（数据面 / 控制面 / 管理面）

| 面 | 承载什么流 | 典型元素 |
|----|-----------|----------|
| **数据面** | 真正搬运/执行业务的载荷 | ag-worker、deliverable-store、file-bridge 搬运、runtime-adapter.invoke、cross-host-gateway、runtime-providers |
| **控制面** | "谁在何时跑什么"的决策 | dispatcher、wo-dag、checker、moderator、session-budget、trigger-plane、route-selector、tasktype-registry、runtime-profile |
| **管理面** | 人/VP 的配置·观测·治理·成本 | gov-console、ipd-gate、ccb、gate-engine、cost-ledger、vp-console、dashboard、roster、capability-matrix、evolution-ledger、secretary、issue-fsm、identity-trust |

协作规则：管理面**配置**控制面 + **观测**数据/控制面，不直接搬数据；控制面**决定**数据面"谁何时跑什么"，不产出业务交付；数据面**只搬运/执行**，不调度不治理。三者经 §5.3 契约交互。

### 3.3 架构矩阵：5 层 × 3 面（每个元素落格）

| 层 ＼ 面 | 数据面 | 控制面 | 管理面 |
|----------|--------|--------|--------|
| **L1 决策治理** | —（不直接搬数据） | —（经 L2 调度） | gov-console、ipd-gate、ccb |
| **L2 经营管理** | —（载荷经控制面下发） | dispatcher、wo-dag、checker、moderator、session-budget | gate-engine、cost-ledger、vp-console、dashboard |
| **L3 业务执行** | ag-worker、deliverable-store | —（被 L2 调度） | secretary、issue-fsm |
| **L4 能力资源** | —（能力是资产非载荷） | tasktype-registry、runtime-profile | roster、capability-matrix、evolution-ledger |
| **L5 运行基座** | runtime-adapter、file-bridge、cross-host-gateway、runtime-providers | trigger-plane、route-selector | identity-trust、daemon-comms、ag-internal(下钻) |

读图：管理面集中 L1/L2/L4（治理）；数据面集中 L3/L5（执行/搬运）；控制面贯穿 L2/L4/L5（调度+配置+唤醒路由）。跨面拆分：file-bridge/runtime-adapter 同现数据面（搬运/invoke）与控制面（route-selector 路由），因"搬"与"决定怎么搬"分受 A6/A1 约束。

> **依赖方向澄清（P10 修订）**：`route-selector`(L5) 需要 L4 的 `runtime-profile` 做路由依据，但**不构成运行时上向依赖**——profile 由 L4 在**启动/变更时单向下发**，L5 缓存为**本地只读副本**，route-selector 只依赖该副本。即 **配置向下（L4→L5 下发）、L5 运行期不实时上读 L4**。全系统两类边：**配置/权威边向下**（决策→…→基座）、**数据/telemetry 边向上**（outbox→checker→看板）——二者分轨，"依赖向下"特指前者；层归属以 **owns（谁拥有该制品）** 判定，不以 call 方向判定。

### 3.4 业界设计规范符合性 CHECKLIST（对照 `arch-v1.json` 真源，全部 applicable 项）

| 规范 ID | 类别 | 规范名称 | 处置 | 证据章节 | 理由（tailor/waive 必填） |
|---------|------|----------|------|----------|---------------------------|
| P-SEP-001 | 原则 | 关注点分离 / 单一职责 | follow | §3.1–§3.3 | 5 层职责单一 + 3 面正交 |
| P-ABS-001 | 原则 | 依赖抽象、接口隔离 | follow | §5.3、详设§2 | 按能力描述符编程，非按实现 |
| P-FAIL-001 | 原则 | 失效优先 / fail-closed | follow | §3.6 INV-5、§5.5 | 未知路由/伪造/预检失败默认拒 |
| P-LEAST-001 | 原则 | 最小权限 / 最小暴露 | follow | §3.6 INV-1、§5.5 | spawn 单入口；跨机最小接入面 |
| P-OPEN-001 | 原则 | 开放封闭 | follow | §3.5、§5.3 | 路由表只增不改；契约版本化 |
| P-EVOL-001 | 原则 | 可演进 / 可替换实现 | follow | §3.5、§8.3 | TR 冻结契约 vs 实现分离 |
| M-4P1-001 | 方法 | 4+1 视图 | follow | §4–§8 | 五视图均有实质内容 + 三视一致(§6.5) |
| M-TRACE-001 | 方法 | 需求→架构双向追溯 | follow | §9 | 全 20 OR 追溯含"无影响+原因+TR2触发" |
| M-IF-FIRST-001 | 方法 | 接口先行 / 契约先行 | follow | §5.3、详设§2.3 | 接口含 payload + fail-closed；L5 窄接口白名单 |
| M-ATAM-LITE-001 | 方法 | 架构权衡分析 | follow | §3.6、§3.7 | 关键决策备选+取舍+风险；3 面辩题 |
| M-C4-CTX-001 | 方法 | 上下文图 / 系统边界 | follow | §4.1 | 上下文模型与需求对齐 |
| PT-ADAPTER-001 | 模式 | 适配器（运行时可替换） | follow | §3.3、详设§2.2 | runtime-adapter 隔离运行时 |
| PT-HUB-001 | 模式 | Hub-Spoke 编排（PO Hub） | follow | §3.6 INV-1 | 唯一 spawn；禁横向 |
| PT-FACADE-001 | 模式 | 门面 / 统一派发门面 | follow | §5.3 dispatch | dispatcher 单入口 |
| PT-QUEUE-001 | 模式 | 异步队列 / 事件驱动投递 | **tailor** | §3.3 file-bridge | 当前文件队列实现而非独立 MQ；契约层可替换（A6） |
| PT-REPO-001 | 模式 | 文件/JSON 真源仓储 | follow | §3.5 A6、§5.4 | data/*.json 为 SoT，禁手改 |
| PT-STRATEGY-001 | 模式 | 策略模式（通道路由） | follow | §3.3 route-selector | 按能力描述符匹配 profile |
| Q-OBS-001 | 质量 | 可观测性 | follow | §2.4、§8.2 | 健康/用量/门禁 + 看板 |
| Q-REL-001 | 质量 | 可靠性 — 重试预算 / 幂等 | follow | §2.4、§5.6 | E1–E5 + 幂等 + maxAttempts(配置) |
| Q-SEC-001 | 质量 | 安全 — 签批分离 / 审计留痕 | follow | §2.4、§10 | 撰写∥签批分离；verdict 留空即范例 |
| Q-COST-001 | 质量 | 成本可观测 — TOKEN/订阅纪律 | follow | §2.4、§3.3 cost-ledger | deep/routine 分流；cap 引配置；事件门控 |
| Q-TEST-001 | 质量 | 可验证性 — 机读 gate / artifactOk | follow | §6.3 | contract_gate / role_gate / 校验器单测 |

**汇总**：follow = 21；tailor = 1（PT-QUEUE-001）；waive = 0；mandatory 项 waive（须评审签字）= 0。

### 3.5 变化轴分析（什么会变 → 封装边界）

| 轴 | 会变的东西 | 封装边界 | 稳定契约 | 落点 |
|----|------------|----------|----------|------|
| A1 | 模型供应商/运行通道 | runtime-adapter + 能力描述符 | `invoke()`；按能力编程非按实现（详设§2） | L5·控制+数据 |
| A2 | 编排策略（ManualPO→FlowRunner→自治） | dispatcher + wo-dag | `dispatch(workOrder)`；DAG 推进；单一入口 | L2·控制 |
| A3 | 唤醒/触发机制 | trigger-plane | 事件才唤醒；0-token；哨兵隔离 | L5·控制 |
| A4 | 完成判定规则 | tasktype-registry + checker | `verify(taskType,evidence)`，纯函数无 IO | L2·控制+L4 |
| A5 | 成本/配额/计费模型 | UsageEvent + cost-ledger | 追加式事件；billable；cap 读配置 | L2·管理 |
| A6 | 业务真源存储后端 | 真源仓储抽象（PT-REPO） | 机读 schema + 禁手改 | L1–L4 真源 |
| A7 | 组织编制（角色/汇报线/规模） | roster/角色契约数据 | 编制是数据非代码；新增 AG 零脚本改动 | L4·管理 |
| A8 | 门径/治理规则 | gate-engine + evolution-ledger | 门禁默认拒；签批分离；批后生效 | L1/L2·管理 |
| A9 | 协作拓扑（点对点→群聊会议→更复杂） | moderator + secretary | 主持人=会内单一派发投影；机要只记录不裁决 | L2·控制+L3·管理 |
| A10 | 分布协作（本机→跨机→外网） | cross-host-gateway + identity-trust | 跨机经网关契约化消息+身份信任；不直连共享中间件 | L5·数据+管理 |

### 3.6 架构不变量（跨所有版本的"宪法"）

| ID | 不变量 | 守护手段 | 违反后果 |
|----|--------|----------|----------|
| **INV-1** | 单一派发：只有 PO 能 spawn，AG 间无横向调用（跨机/外网亦然） | Hub-Spoke + 派发门面；NO_CROSS_AG_DISPATCH 拦截 | 编排失去唯一真源，无法审计治理 |
| **INV-2** | 贵资源事件门控：opus 会话仅真有深度任务时唤醒一次，空闲 0 token | trigger-plane 0-token 轮询 + 事件哨兵；禁固定 /loop 空转 | 成本退化为 O(时间)，铁律破产 |
| **INV-3** | 真源即版本化机读制品：状态不可手改，绿点必须可信（跨机 outbox 亦验真） | PT-REPO + checker 验真 + git 版本化 | 假绿、不可审计、决策失据 |
| **INV-4** | 演进须人控：AI 提案不自升级，apply 须 VP/CEO | evolution-ledger + 门禁 + held_until + 回滚 | 系统失控自改，治理崩塌 |
| **INV-5** | fail-closed：预检失败/未知路由/伪造证据/未认证接入一律默认拒 | 门禁默认 deny；校验器白名单；身份认证 | 静默放行错误，可信度归零 |

关键决策权衡（ATAM-Lite）：

| 决策 | 选项 | 取舍 | 风险与缓解 |
|------|------|------|------------|
| D1 深度任务如何用 opus | A:API 直调(否决,不可达)/B:metered(否决,O(时间))/**C:文件桥唤醒 IDE 会话** | C 满足硬约束+成本铁律 | 唤醒信任根 → §6.3 wake-replay-gate + §8.4 重放活测（DEBT-01） |
| D2 编排放在哪 | A:**ManualPO**/B:FlowRunner/C:自治(否决,违 INV-1) | A 最简可审计；为 B 冻结门面契约 | 单点 → VP 巡检 + E2E 探针 |
| D3 如何防假绿 | A:信任 route 字段(弱)/**B:纯函数校验器+注册表白名单** | B 可单测、唯一真源 | 信任根可伪造 → §6.6 DEBT-02 签名演进 |
| D4 唤醒机制 | A:stop-hook(脆弱)/**B:事件门控哨兵**/双轨过渡 | B 0-token、可合并；保留 A 兜底 | 迁移期双轨 → 哨兵正则隔离 |
| D5 真源存储 | **A:Git JSON/MD**/B:DB | A 可 diff/回滚/禁手改易核验 | 规模上限 → A6 边界内可换 |
| D6 跨机协作 | A:连共享中间件(否决,超时耦合)/**B:网关契约化消息+信任域** | B 解耦、可重试、fail-closed | 远程不可达 → outbox 标 E3 不伪造（详设§5，A10） |

### 3.7 开放辩题：3 面（数据/控制/管理）够不够？

候选 4th 面"演进面"——**不单列，折入管理面**：演进本质是"管理面对控制面/能力资源配置的人控写回"（SDN 管理面本就配置下发，演进是其"需人签批的强化版"）。本系统特色是**重管理面**：承载"AI 提案→人 apply→批后生效"的演进写回闭环（INV-4）。**复核触发**：若 M2 引入自治多 AG 涌现行为（无逐次人签批），才重评单列"演进/自治面"。

候选"安全面"——**不单列**：安全是横切 NFR（§2.4），在三面各有实现；提成面会让安全职责无家可归。

候选"协作面/跨机面"——**不单列**：会议是控制+数据+管理组合用法（§5.7）；跨机是数据面传输 + 管理面身份（A10），都是既有面的用法而非独立流。

**结论**：**3 面对 v1 足够**，但须写明本系统是"重管理面"（人控演进写回是 AI 编排型组织 OS 区别于普通服务之处）。这是论证后的取舍，并给出 M2 自治的重开触发条件。

---

## 4. 用例视图（每条 ≥5 步 + 失败分支）

### 4.1 上下文模型（C4 Level-1）

```mermaid
graph TB
  CEO[总裁<br/>决策/门径Go/红线] --> DG[L1 决策治理层]
  VP[VP<br/>经营/门禁/升级/巡检] --> OM[L2 经营管理层]
  DG --> OM --> BE[L3 业务执行层·AG员工]
  BE --> CR[L4 能力资源层] --> RF[L5 运行基座层]
  RF -->|窄接口 invoke/capabilities| OC[OpenClaw 网关]
  OC --> IDE[Cursor IDE opus 会话]
  OC --> HL[headless grok/kimi/composer]
  RF --> GEM[供应商 API]
  RF -.跨机/外网.-> REMOTE[远程节点/外网 Agent]
```

### 4.2 关键用例

**UC-1 · VC 创建 0→1**（决策治理+能力资源+基座）：①clone 仓配 `.env`（示例，secrets 不入库）②写能力资源层真源 roster/角色/汇报线（编制是数据，A7）③启基座 dashboard+巡检+守护 ④过 IPD 门径 CDCP→TR1→DCP2 人类签批 ⑤Go 后 dispatcher 发首批工单，看板出可信绿点。失败：(4a)未签字即 spawn→门禁 fail-closed；(1a).env 缺配置→checklist 判 FAIL；(2a)脚本硬编码 memberId→开发 gate 拦截。

**UC-2 · 深度任务派发与可信完成**（控制+数据+基座）：①PO 写工单(deep_review,personaRef)经 dispatcher 落 inbox(INV-1) ②trigger-plane 0-token 发现新条目→emit 哨兵(仅此刻,INV-2) ③IDE 会话被唤醒，加载人格前言，执行深审(opus) ④写 outbox(route=cursor-ide,start≠finish,content,receipt)经 file-bridge ⑤checker 按注册表验真→PASS→看板绿点；cost-ledger 记一次 deep 计费。失败：(3a)漏唤醒→trigger-plane 重试，超限 fail-closed 标 E3 不伪造(§8.4)；(4a)headless 冒名→checker 拒；(1a)非 PO 派发→拦截(INV-1)。

**UC-3 · 团建批量 spawn + 评分**（管理域业务）：①门径 Go 后 PO 分批经 dispatcher spawn N 个 AG（green 不再 spawn）②各 AG 经 runtime-adapter 执行 Observe 写 outbox ③checker 逐条验真，名册写 score ④评分算均分，cost-ledger 累计校验 ≤ cap(配置) ⑤VP 经管理面会签结案（达团建配置的均分/通过率门槛）。失败：(1a)未过 TR1 即 spawn→fail-closed；(2a)spawn 超限→billable=false；(4a)超 cap→停 spawn 唤醒 VP。

**UC-4 · 异常升级与决策**（管理面）：①AG 写 ISSUE（分级,必有 assignee,issue-fsm）②vp-console 巡检(0-LLM)检测 P0→写升级队列 ③trigger-plane emit VP 唤醒(仅异常) ④VP 决策：自处理/派修复 WO(经 dispatcher,dependsOn=Issue)/升总裁 ⑤修复 done+QA verify PASS→Issue closed。失败：(2a)巡检宕机→stop-hook 兜底+存活探针；(4a)P0 stall→再唤醒+总裁上报。

**UC-5 · 能力演进与人控 apply**（能力资源管理面+CCB）：①提交 evolution-proposal 落 evolution-ledger ②spec-run plan 输出，缺 script 显式 defer(skip≠PASS) ③VP/CCB 门控 apply,写 held_until ④apply 成功才批后生效(写回路由/矩阵/注册表)；失败 fail-closed(INV-4) ⑤入 git 可回滚。失败：(3a)无 VP 批试 apply→拒(INV-4)；(4a)中途异常→回滚不留半生效。

**UC-6 · 假绿拦截**（控制面验真,INV-3）：①每日打卡触发各 AG 写 outbox ②checker 读注册表验真(纯函数) ③route∉白名单/时间差=0/内容空→FAIL ④仅 PASS 亮绿,FAIL 写 ISSUE ⑤新增 AG 只改工单成员,校验器自动适配。失败：(2a)taskType 未注册→fail-closed；(3a)更隐蔽伪造→残余风险,§6.6 DEBT-02 签名演进。

**UC-7 · 群聊会议**（OR-MEETING-001；控制面 moderator + 管理面 secretary）：①发起人经 dispatcher 建会写 `meetings/<id>.json`(议题/参会/moderator/secretary/状态=open)，非 AG 自由拉群(INV-1) ②moderator 开场 open→in_session，**按轮次**经 dispatcher 投影派发，每轮只唤醒该轮 AG(INV-2) ③被点名 AG 经 trigger-plane 唤醒→发言写 turns.jsonl(append-only)；secretary 旁听(只读,不裁决) ④moderator 控收敛→in_session→closed ⑤secretary 出 minutes(决议/待办带 owner/分歧/出席/逐轮索引)，决议链 OR/ISSUE/WO，落 L1 ⑥需签批的决议纪要只记"待签提议"，verdict 走门禁由人签批。失败：(2a)AG 绕主持人直连→拦截(INV-1)；(3a)长会超阈值→session-budget 下轮前轮换注摘要；(5a)机要写 verdict 充签批→拒收为"待签提议"(INV-4)；(1a)无 moderator/secretary 建会→fail-closed。

**UC-8 · AG 跨机/跨主机协作**（A10；运行基座·数据面+管理面 — 真实需求，历史有"另一台机器连共享中间件超时""外网 Agent 协同接入"问题）：

参与元素：cross-host-gateway、identity-trust、dispatcher、checker、cost-ledger。
1. 另一台主机上的 AG（或外网 Agent）向本 VC 申请接入：经 cross-host-gateway 提交身份凭证 + 能力声明。
2. identity-trust 认证身份、划信任域（本机内信任/跨机半信任/外网最小信任）；未认证/越权一律拒（INV-5）。
3. 接入通过后，该远程 AG 仍**只能被 PO 经 dispatcher 派发**（INV-1）——跨机不破单一派发；任务经 cross-host-gateway 契约化消息投递（**不**让远程直连本机队列/中间件）。
4. 远程 AG 执行后经网关回传 outbox；checker 对跨机 outbox **照样验真**（防跨机假绿，INV-3）；cost-ledger 按节点归因计 UsageEvent 纳入 cap（INV-2）。
5. 若远程节点不可达/超时：按可靠性策略重试，超限 **fail-closed** 标 E3、**不伪造完成**（消除"远程连共享中间件超时拖垮本地"的耦合）。

失败分支：(2a) 匿名/凭证无效接入 → 拒（INV-5）；(3a) 远程 AG 试图横向调用另一 AG → NO_CROSS_AG_DISPATCH 拦截（INV-1）；(4a) 跨机 outbox 伪造（route 不可信）→ checker 拒，不亮绿；(5a) 网关不可达 → 走降级，不 fail-silent（详设 §5、§2.5 L5-LEAK-2）。

> 架构影响：跨机协作主要冲击**运行基座层**（cross-host-gateway 传输/接入）+ **数据面**（契约化消息搬运）+ **管理面身份/安全**（identity-trust 认证、信任边界）。它对上层只表现为 invoke 的一个 profile + 能力描述符字段（受控泄漏 L5-LEAK-2），不戳穿 L5 窄接口（详设 §2）。

### 4.3 管理面是"经营回路"而非流水线附属

管理面不是被动看板，而是 5 条**感知→决策→施动→复核**闭环（详 §5.8），含"晋升=能力演进"。业务域的管理/执行都穿过三面（§1.3 澄清 B）。

### 4.4 多通道接入层（HMI：UI / CLI / SDK / IM）

> 来源 OR-HMI-BOARD/VP-WORKBENCH/WO-UNIFIED/IM（需求 V1.10–V1.13）。这 4 条共同引出一个**管理面的"接入/表现层"**——人/外部系统通过多种通道与 VC 交互。它**不是新的层或面**，是管理面（控制+观测）对外的**多形态接入适配**。

**核心原则（守住不变量，防止通道各自为政）**：

| 原则 | 说明 | 守的不变量 |
|------|------|-----------|
| **真源唯一·只读** | UI/CLI/SDK 三接口 + IM 都**只读同一数据真源**（`data/*.json`），不另建数据层 | 真源即版本化机读（INV-3） |
| **校验/派发收口 dispatcher** | 任何通道创建工单 → **统一经 dispatcher 校验+派发**；通道层只做**格式转换** | 单一派发（INV-1） |
| **模板/草稿跨通道共享** | WO 模板库 `data/wo-templates/` 单一真源；草稿 `data/wo-drafts/` 跨通道，不绑特定 session | 一致性、可追溯 |
| **AI 创建工单须人确认** | 与 AG 对话生成工单**不允许 AI 无确认自动提交** | 人控（INV-4） |
| **多媒体高成本入账** | IM 语音/图像/视频依赖外部模型（STT/TTS/视觉，M1）；高成本操作**计 cost-ledger** | 贵资源控制（INV-2） |

**接入层在架构中的位置**：管理面之上的**薄适配层**——把 UI 点击 / CLI 命令 / SDK 调用 / IM 多模态输入，**归一**成管理面已有的控制面动作（dispatch / approve / query）。换言之：**接入通道可增删，控制面契约不变**（这正是 §3 抽象缝思想在接入侧的体现：通道是变化轴，dispatcher 契约是不变面）。

> VP 工作台（OR-HMI-VP-WORKBENCH）= 本接入层的"VP 控制视图"具化，把 VP 原来在 IDE 聊天里的非正式工单，收进结构化界面，经 `deliver_scheduler_async` 正式接口下达——**不绕 dispatcher**。
> IM 多模态（OR-HMI-IM）：输入模态属**数据面**，STT/TTS/视觉模型属**运行基座层选型**（详设 §6 登记，M1 引入，M0 不依赖）。

---

## 5. 逻辑视图

### 5.1 逻辑架构图（架构元素 + 接口/连接）

> **读图约定**（对齐 §3.1–§3.3、§5.2–§5.3）：
> 1. **§5.1.1 元素落格图**：**三面各一张**；**实线** = 同层内元素协作；**虚线** = 层间公司级依赖或跨层只读引用。**虚线向下 ≠ 载荷往下流**（载荷/telemetry 走向见 §5.1.2）。「—」= 该层本面无元素。
> 2. **§5.1.2 主链接口图**：标注 **§5.3 冻结接口名**；实线 = 运行时数据/控制/telemetry 流；虚线 = 配置/权威下发（依赖向下，L4→L5 缓存只读副本，§3.3 脚注）。
> 3. **§5.1.3 治理与升级回路**：管理面 CL-1–CL-5（§5.8）与跨机 UC-8 的接口连接。
> 4. **§5.1.4 L5 下钻概要**：L5 层内子系统 + 4 窄接口 + `ag-internal` 指针；**完整 L5/AG 内部栈**见 [`VC-V1-运行基座层与AG内部架构详设.md`](../05-arch/VC-V1-运行基座层与AG内部架构详设.md)（§3–§4 含结构图）。

#### 5.1.1 元素落格图（5 层 × 3 面 · 三面分图）

> **为何分三张**：元素按 §3.3 **主属面**落格。跨面运行时主链见 **§5.1.2**；L5 层内见 **§5.1.4** 与 L5 详设。

**§5.1.1 箭头图例（先看这个）**

| 线型 | 含义 | 例 |
|------|------|-----|
| **实线 →** | **同层内**协作：谁调谁、谁写谁、谁供规则 | L3 数据：`ag-worker` 产出 → `deliverable-store` |
| **虚线 ⇢** | **层间**公司级依赖（§3.1：L1 决策靠 L2 经营落地…）或**跨层只读引用** | L4 `tasktype-registry` ⇢ L2 `checker` 验真规则 |
| **不是** | 虚线向下 **≠** 运行时载荷从上往下流 | 载荷流：inbox→执行→outbox→验真→看板，见 **§5.1.2** |
| **telemetry ↑** | 完成证据、UsageEvent、health **向上**汇聚到 L2 管理面看板 | outbox → checker → dashboard（§3.3 脚注） |

##### 5.1.1a 数据面（载荷 · 执行）

```mermaid
flowchart TB
  classDef emp fill:#0d1117,stroke:#484f58,stroke-dasharray:4 4,color:#6e7681
  classDef el fill:#0f1a12,stroke:#3fb950,color:#e6edf3

  subgraph L1["L1 决策治理"]
    L1e["— 本面不搬载荷"]:::emp
  end
  subgraph L2["L2 经营管理"]
    L2e["— 载荷经控制面 dispatch 下发"]:::emp
  end
  subgraph L3["L3 业务执行"]
    agw["ag-worker"]:::el
    dstore["deliverable-store"]:::el
    agw -->|产出 outbox/证据| dstore
  end
  subgraph L4["L4 能力资源"]
    L4e["— 能力是资产非载荷"]:::emp
  end
  subgraph L5["L5 运行基座"]
    fb["file-bridge"]:::el
    ra["runtime-adapter"]:::el
    ch["cross-host-gateway"]:::el
    rp["runtime-providers"]:::el
    ch -->|跨机载荷入队| fb
    fb -->|inbox/outbox 搬运| ra
    ra -->|invoke 调用| rp
  end

  L1 -.->|层间依赖<br/>上层靠下层落地| L2
  L2 -.-> L3
  L3 -.-> L4
  L4 -.-> L5
  dstore -.->|证据向上·跨面| chkRef["checker<br/>(L2·控制面)"]
```

##### 5.1.1b 控制面（调度 · 决策）

```mermaid
flowchart TB
  classDef emp fill:#0d1117,stroke:#484f58,stroke-dasharray:4 4,color:#6e7681
  classDef el fill:#0f1520,stroke:#58a6ff,color:#e6edf3

  subgraph L1["L1 决策治理"]
    L1e["— 经 L2 调度落地"]:::emp
  end
  subgraph L2["L2 经营管理"]
    disp["dispatcher<br/><i>owns dispatch</i>"]:::el
    wodag["wo-dag"]:::el
    chk["checker<br/><i>owns verify</i>"]:::el
    mod["moderator"]:::el
    sb["session-budget"]:::el
    disp -->|dispatch| wodag
    wodag -.->|DAG 下一节点| disp
    mod -->|turn 投影| disp
    sb -.->|session-health<br/>跨面| agwX["ag-worker(L3)"]
  end
  subgraph L3["L3 业务执行"]
    L3e["— 被 L2 调度"]:::emp
  end
  subgraph L4["L4 能力资源"]
    ttr["tasktype-registry"]:::el
    prof["runtime-profile"]:::el
  end
  subgraph L5["L5 运行基座"]
    tp["trigger-plane<br/><i>owns wake</i>"]:::el
    rs["route-selector"]:::el
    tp -.->|事件门控配合| rs
  end

  L1 -.->|层间依赖| L2
  L2 -.-> L3
  L3 -.-> L4
  L4 -.-> L5
  ttr -.->|验真规则| chk
  prof -.->|profile 启动下发| rs
  disp --> rs
  wodag -.->|invoke 入队| fbX["file-bridge(L5·数据面)"]
  tp -.->|wake| agwX
```

##### 5.1.1c 管理面（治理 · 观测）

```mermaid
flowchart TB
  classDef emp fill:#0d1117,stroke:#484f58,stroke-dasharray:4 4,color:#6e7681
  classDef el fill:#1a1608,stroke:#e8b84a,color:#e6edf3
  classDef drill fill:#1a1508,stroke:#d29922,color:#e6edf3,stroke-dasharray:3 3

  subgraph L1["L1 决策治理"]
    gov["gov-console"]:::el
    ipd["ipd-gate"]:::el
    ccb["ccb"]:::el
    ipd -->|门径 Go/No-Go| gov
    ccb -->|演进/变更裁决| gov
  end
  subgraph L2["L2 经营管理"]
    ge["gate-engine"]:::el
    cl["cost-ledger"]:::el
    vpc["vp-console<br/><i>owns escalate</i>"]:::el
    dash["dashboard"]:::el
    ge -->|gate 结果| dash
    cl -->|超 cap escalate| vpc
    vpc -->|巡检/升级| dash
  end
  subgraph L3["L3 业务执行"]
    sec["secretary"]:::el
    iss["issue-fsm"]:::el
    sec -->|minutes| dash
    iss -->|ISSUE escalate| vpc
  end
  subgraph L4["L4 能力资源"]
    ros["roster"]:::el
    cap["capability-matrix"]:::el
    evo["evolution-ledger<br/><i>owns evolve</i>"]:::el
    evo -->|apply 写回| cap
    evo -->|apply 写回| ros
    cap -.->|认证/晋升输入| evo
  end
  subgraph L5["L5 运行基座"]
    it["identity-trust"]:::el
    dc["daemon-comms<br/><i>owns health</i>"]:::el
    dc -->|health 信号| vpc
    dc -->|health 信号| dash
  end
  AGI["ag-internal<br/>员工内部栈 · 详设 §4"]:::drill

  L1 -.->|层间依赖| L2
  L2 -.-> L3
  L3 -.-> L4
  L4 -.-> L5
  L5 -.->|下钻·非第6层| AGI
  it -.->|跨机认证| chX["cross-host-gateway(L5·数据面)"]
```

#### 5.1.4 L5 运行基座层下钻概要（层内结构 + 窄接口）

> **完整详设**（L5 抽象边界 §2、层内子系统 §3、单 AG 内部栈 §4、跨机 §5、选型 §6）：[`docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md`](../05-arch/VC-V1-运行基座层与AG内部架构详设.md)  
> 集成评审阅读：`/dashboard/md-viewer.html?src=/docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md&from=tr1`

```mermaid
flowchart TB
  classDef upper fill:#161b22,stroke:#58a6ff,color:#e6edf3
  classDef narrow fill:#1a1608,stroke:#e8b84a,color:#e8b84a,font-weight:bold
  classDef inner fill:#0f1520,stroke:#58a6ff,color:#e6edf3
  classDef innerD fill:#0f1a12,stroke:#3fb950,color:#e6edf3
  classDef innerM fill:#1a1508,stroke:#d29922,color:#e6edf3
  classDef ag fill:#0d1117,stroke:#d29922,color:#e6edf3,stroke-dasharray:4 4

  L14["L1–L4 公司层<br/><i>决策→经营→执行→能力</i>"]:::upper

  subgraph L5box["L5 运行基座层 · 层内（§3 详设）"]
    direction TB
    narrow["对上仅 4 窄接口<br/><b>invoke · capabilities · outbox · health</b>"]:::narrow
    subgraph L5inner["层内子系统（不对上暴露 wake/搬运细节）"]
      direction LR
      tp["trigger-plane"]:::inner
      rs["route-selector"]:::inner
      ra["runtime-adapter"]:::innerD
      fb["file-bridge"]:::innerD
      ch["cross-host-gateway"]:::innerD
      rp["runtime-providers"]:::innerD
      it["identity-trust"]:::innerM
      dc["daemon-comms"]:::innerM
    end
    agi["ag-internal · 单 AG 员工内部四层栈<br/><i>脑/小脑/桥/平台 → 详设 §4</i>"]:::ag
    narrow --> L5inner
    ra --> agi
  end

  L14 ==>|invoke / 读 capabilities| narrow
  narrow -->|outbox / health| L14
```

> **读法**：L1–L4 只看见 **4 个窄接口**；唤醒（trigger-plane）、队列搬运（file-bridge）、供应商（runtime-providers）等复杂度封在 L5 盒内。`ag-internal` 是 **员工级子架构**（不是公司第 6 层），在 L5 边界内下钻展开。

#### 5.1.2 主链接口图（派发 → 执行 → 验真 → 观测）

> 对应 UC-2 深度任务派发与可信完成；**INV-1** 全部经 `dispatcher` 单一入口；**INV-2** 贵资源仅 `trigger-plane` 事件唤醒。

```mermaid
flowchart TB
  subgraph actors["外部/人"]
    PO["PO / HMI 接入层<br/><i>薄适配·归一 dispatch</i>"]
    CEO["总裁<br/>president-order"]
  end

  subgraph L1m["L1·管理"]
    ipdGate["ipd-gate"]
    govConsole["gov-console"]
  end

  subgraph L2c["L2·控制"]
    dispatcher["dispatcher<br/><i>owns dispatch</i>"]
    woDag["wo-dag"]
    checker["checker<br/><i>owns verify·纯函数</i>"]
    moderator["moderator<br/><i>owns meeting/turn</i>"]
    sessionBudget["session-budget"]
  end

  subgraph L2m["L2·管理"]
    gateEngine["gate-engine<br/><i>owns gate</i>"]
    vpConsole["vp-console<br/><i>owns escalate·0-LLM 巡检</i>"]
    costLedger["cost-ledger"]
    dashboard["dashboard"]
  end

  subgraph L3d["L3·数据"]
    agWorker["ag-worker"]
    deliverable["deliverable-store"]
  end

  subgraph L3m["L3·管理"]
    issueFsm["issue-fsm"]
    secretary["secretary"]
  end

  subgraph L4c["L4·控制"]
    tasktypeReg["tasktype-registry"]
    runtimeProfile["runtime-profile"]
  end

  subgraph L4m["L4·管理"]
    roster["roster"]
    evoLedger["evolution-ledger"]
    ccb["ccb"]
  end

  subgraph L5c["L5·控制"]
    triggerPlane["trigger-plane<br/><i>owns wake</i>"]
    routeSelector["route-selector"]
  end

  subgraph L5d["L5·数据"]
    fileBridge["file-bridge<br/><i>owns outbox 搬运</i>"]
    runtimeAdapter["runtime-adapter<br/><i>invoke/capabilities</i>"]
    providers["runtime-providers<br/>OpenClaw/IDE/headless"]
  end

  subgraph L5m["L5·管理"]
    daemonComms["daemon-comms<br/><i>owns health</i>"]
    identityTrust["identity-trust"]
    crossHost["cross-host-gateway<br/><i>owns host-join</i>"]
  end

  %% —— 门径与派发（控制面入口）——
  CEO -->|president-order| vpConsole
  PO -->|dispatch| dispatcher
  ipdGate -->|gate Go/No-Go| dispatcher
  vpConsole -->|deliver_scheduler_async| dispatcher
  gateEngine -->|gate 交付门禁| dispatcher
  dispatcher -->|dispatch| woDag
  moderator -->|turn 经 dispatcher 投影| dispatcher
  woDag -->|读名册/依赖| roster
  woDag -->|下一节点 dispatch| dispatcher

  %% —— 路由与入队（L5 窄接口 invoke）——
  dispatcher --> routeSelector
  routeSelector -.->|读 runtime-profile| runtimeProfile
  routeSelector -->|capabilities| runtimeAdapter
  woDag -->|invoke 异步入队| fileBridge
  fileBridge --> runtimeAdapter
  runtimeAdapter -->|invoke| providers

  %% —— 唤醒与执行（数据面）——
  triggerPlane -->|wake 事件门控| agWorker
  fileBridge -->|inbox/outbox 搬运| agWorker
  agWorker -->|产出 outbox| deliverable
  sessionBudget -->|session-health| agWorker

  %% —— 验真与观测（telemetry 向上）——
  deliverable -->|证据| checker
  tasktypeReg -.->|验真规则| checker
  checker -->|verify| dashboard
  agWorker -->|UsageEvent| costLedger
  costLedger -->|超 cap escalate| vpConsole
  secretary -->|minutes| dashboard

  %% —— 跨机 UC-8 ——
  crossHost -->|host-join| identityTrust
  identityTrust -->|认证通过·仍经 PO| dispatcher
  crossHost -->|远程载荷契约化| fileBridge
  deliverable -->|跨机 outbox 照样验真| checker

  %% —— 基座健康 ——
  daemonComms -->|health| vpConsole
  daemonComms -->|health| dashboard
```

#### 5.1.3 治理与升级回路（管理面 CL + 演进）

> 对应 UC-4/UC-5/UC-7；管理面 **感知→决策→施动→复核** 闭环（§5.8），不直接搬业务载荷。

```mermaid
flowchart LR
  subgraph sense["感知"]
    usage["UsageEvent<br/>cost-ledger"]
    issues["ISSUE<br/>issue-fsm"]
    stall["WO stall<br/>wo-dag/vp-console"]
    gateFail["gate FAIL<br/>gate-engine"]
    health["health<br/>daemon-comms"]
  end

  subgraph decide["决策·L2 管理"]
    vpConsole["vp-console<br/>0-LLM 巡检"]
  end

  subgraph act["施动"]
    triggerPlane["trigger-plane<br/>wake VP/AG"]
    dispatcher["dispatcher<br/>派修复 WO"]
    costHalt["停 billable spawn<br/>CL-1"]
    ceoQueue["CEO 上报队列<br/>gov-console"]
  end

  subgraph review["复核·L1/L4"]
    dashboard["dashboard 观测"]
    issueClosed["issue-fsm closed"]
    ccb["ccb apply"]
    runtimeProfile["runtime-profile 写回"]
  end

  usage --> vpConsole
  issues --> vpConsole
  stall --> vpConsole
  gateFail --> vpConsole
  health --> vpConsole

  vpConsole -->|P0/P1 escalate| triggerPlane
  vpConsole -->|CL-1 成本| costHalt
  vpConsole -->|CL-3 P0 升总裁| ceoQueue
  vpConsole -->|委托修复| dispatcher
  vpConsole --> dashboard

  triggerPlane --> review
  dispatcher --> issueClosed
  costHalt --> review

  evoProposal["evolution-proposal"] --> ccb
  ccb -->|evolve apply·INV-4| runtimeProfile
  runtimeProfile -.->|批后配置下发| routeSel["route-selector"]
```

| 图 | 覆盖用例 | 必看接口（§5.3） |
|----|----------|------------------|
| §5.1.1a/b/c | 全元素落格（三面分图） | —（结构图，无连线语义） |
| §5.1.4 | L5 层内 + 4 窄接口 + ag-internal 下钻 | invoke / capabilities / outbox / health |
| §5.1.2 | UC-2 派发验真；UC-7 会议；UC-8 跨机 | dispatch / invoke / wake / outbox / verify / gate / host-join / health |
| §5.1.3 | UC-4 升级；UC-5 演进；§5.8 CL-1–CL-5 | escalate / evolve / deliver_scheduler_async / president-order |

### 5.2 架构元素清单（真实元素，含职责与关键接口）

| 元素（名称｜id） | 层/面 | 职责 | 关键接口（owner/调用） |
|------------------|-------|------|------------------------|
| 治理决策台｜gov-console | L1/管理 | 总裁台、章程、红线定义、终裁 | 消费 escalate；触发 gate |
| 门径闸｜ipd-gate | L1/管理 | DCP/TR 阶段门 Go/No-Go | owns gate（门径） |
| 变更控制委员会｜ccb | L1/管理 | 变更/演进/问题决策 | 消费 evolve；批后写回 runtime-profile |
| 调度门面｜dispatcher | L2/控制 | **唯一派发入口**（INV-1） | owns dispatch；调 invoke |
| 工单推进引擎｜wo-dag | L2/控制 | DAG 节点完成自动推进 | 调 dispatch；读 deliverable |
| 完成校验器｜checker | L2/控制 | 验真分诊（纯函数无 IO） | owns verify；读 tasktype-registry |
| 会议主持编排器｜moderator | L2/控制 | 会内单一派发投影（OR-MEETING） | owns meeting/turn |
| 会话预算管理器｜session-budget | L2/控制 | contextTokens 监控/轮换 | owns session-health |
| 门禁引擎｜gate-engine | L2/管理 | role/contract gate，fail-closed | owns gate（交付门禁） |
| 成本核算器｜cost-ledger | L2/管理 | cap/UsageEvent 累计归因 | 消费 usage；发 escalate |
| 经营控制与巡检台｜vp-console | L2/管理 | VP 控制台 + 0-LLM 巡检 + 升级 | owns escalate；消费 president-order |
| 进展看板｜dashboard | L2/管理 | 进展/健康/绿点可见 | 读 verify/cost/minutes |
| AG员工执行体｜ag-worker | L3/数据 | 需求→架构→开发→测试→QA | 被 trigger-plane 唤醒；产出 outbox |
| 交付件回执库｜deliverable-store | L3/数据 | outbox/交付件载荷 | 供 checker；幂等以 taskId |
| 会议机要员｜secretary | L3/管理 | 旁听记录（只记录不裁决） | owns minutes |
| 问题单状态机｜issue-fsm | L3/管理 | Issue 分级/状态机 | 发 escalate |
| 编制名册｜roster | L4/管理 | roster/角色/汇报线（A7） | 被 dispatcher/checker 引用 |
| 能力矩阵｜capability-matrix | L4/管理 | 认证/晋升/演进输入 | 被 evolution-ledger 写 |
| 能力演进登记｜evolution-ledger | L4/管理 | 人控 apply（INV-4） | owns evolve |
| 任务类型注册表｜tasktype-registry | L4/控制 | 验真规则真源（A4） | 供 checker |
| 运行时画像｜runtime-profile | L4/控制 | persona/runtime 解耦、路由依据 | 供 route-selector |
| 触发面｜trigger-plane | L5/控制 | 0-token 事件门控唤醒（INV-2） | owns wake |
| 路由选择器｜route-selector | L5/控制 | 读能力描述符匹配 profile/通道 | 调 capabilities |
| 运行时适配器｜runtime-adapter | L5/数据 | invoke 统一调用，模型/通道可替换（A1） | owns invoke/capabilities |
| 文件桥与队列｜file-bridge | L5/数据 | inbox/outbox/done/processing 搬运 | owns outbox |
| 跨机接入网关｜cross-host-gateway | L5/数据 | 跨机/外网接入与传输（A10） | owns host-join |
| 身份与信任边界｜identity-trust | L5/管理 | 跨机/外网认证、信任域（INV-5） | 消费 host-join |
| 运行时与供应商｜runtime-providers | L5/数据 | OpenClaw/IDE/headless/供应商 | 被 runtime-adapter 调 |
| 守护与通信原语｜daemon-comms | L5/管理 | systemd 守护/进程托管/哨兵 | owns health |
| AG内部子架构｜ag-internal | L5/下钻 | 单 AG 员工内部栈（详设文档） | 经 invoke/outbox/profile |

### 5.3 接口设计（契约先行 + payload + fail-closed + 所属面）

> **L5 对上仅 4 个窄接口**（白名单，详设 §2.3）：invoke / capabilities / outbox / health；新约束加描述符字段不加接口。其余为 L1–L4 面间接口。

| 接口（名称｜id） | 面 | owner | callers | 同/异步 | payload 要点 | fail-closed |
|------------------|----|-------|---------|---------|--------------|-------------|
| 派发执行｜invoke | 数据(+控制路由) | runtime-adapter | dispatcher/wo-dag | 异步入队 | `invoke(task,persona,profile?)→outboxRef` | 不可达→退避→超限标 E1/E3 不伪造 |
| 能力描述符｜capabilities | 控制 | runtime-adapter | route-selector | 同步读 | `capabilities()→descriptor`(profiles/约束/上限/leaks) | 缺字段→上层降级保守，不内联约束 |
| 回执回传｜outbox | 数据 | file-bridge | checker | 异步文件 | outbox(route/start/finish/content/receipt) 幂等 | 缺字段→checker 判 FAIL |
| 基座健康｜health | 管理(观测) | daemon-comms | vp-console/dashboard | 同步读 | `health()→status` 可用/降级 | 不可用→降级不 fail-silent |
| 统一派发｜dispatch | 控制 | dispatcher | PO（**仅 PO**） | 异步 | `{woId,taskType,personaRef,deps[],costHint}` | 非 PO→拒(INV-1)；未知 taskType→拒 |
| 完成校验｜verify | 控制 | checker | dashboard/门禁 | 同步纯函数 | `verify(taskType,evidence)→{pass,reason}` | route∉白名单/时间差=0/未注册→FAIL |
| 门径/门禁｜gate | 管理 | ipd-gate/gate-engine | 经营管理/CI | 同步 | `gate(gateId,deliverable,evidence)→PASS/FAIL` | 默认 deny；缺签批→FAIL |
| 异常升级｜escalate | 管理 | vp-console | 巡检/issue-fsm/cost-ledger | 异步 append | `{severity,issueRef,owner}` | P0 必唤醒；无 assignee 拒 |
| 演进 apply｜evolve | 管理 | evolution-ledger/ccb | VP 门控 | 同步(审批后) | `evolution-proposal`(held_until) | 无 VP 批→拒(INV-4)；失败回滚 |
| 会议生命周期｜meeting | 控制 | moderator | PO(经 dispatcher) | 异步 | `{meetingId,topic,attendees,moderator,secretary,state}` | 缺角色→拒建；非经 dispatcher→拒(INV-1) |
| 发言轮次｜turn | 控制 | moderator | 主持人(投影) | 异步 append | `{meetingId,round,speakerRef,prompt}` | 绕主持人直连→拒(INV-1)；非当前轮不唤醒 |
| 纪要写入｜minutes | 管理 | secretary | dashboard/L1 | 异步文件 | 决议/待办(owner)/分歧/出席/逐轮索引 | 机要写 verdict→拒收为"待签提议"(INV-4) |
| 跨机接入｜host-join | 数据+管理 | cross-host-gateway/identity-trust | 远程/外网 AG | 同步握手 | 身份凭证 + 能力声明 | 未认证/越权→拒(INV-1/INV-5) |
| session 健康｜session-health | 控制 | session-budget | 调度/成本 | 异步定期 | `{ag,contextTokens}` | 超阈值→轮换不打断在执行任务 |

### 5.4 数据模型

| 实体 | 真源路径 | 层/面 |
|------|----------|-------|
| OR/需求制品 | `data/tr1-or-list.json` | L1/管理 |
| 工单/WO DAG | `data/work-orders/*.json` | L2/控制 |
| 名册/编制 | `data/team-members.json`、roster | L4/管理 |
| 能力矩阵 | `data/ag-capability-matrix.json` | L4/管理 |
| 任务类型注册表 | `data/task-type-registry.json` | L4/控制 |
| 运行时画像 | `data/agent-runtime-profiles.json` | L4/控制 |
| 能力描述符 | `data/runtime-capabilities.json`（详设§2.4） | L5/控制 |
| outbox/证据 | `data/<ag>/outbox/*.json` | L3/数据 |
| UsageEvent | `data/ops/usage-events.jsonl` | L2/管理 |
| 成本/cap 配置 | `data/ag-cost-config.json`、`data/tr1-claude-budget.json` | L2/管理 |
| Issue | `data/issues/ISSUE-*.json` | L3/管理 |
| 演进提案 | 演进登记 schema | L4/管理 |
| 会议/轮次/纪要 | `data/meetings/<id>{.json,/turns.jsonl,/minutes.json}` | L2/L3 |
| 契约 YAML | `data/contracts/active/*.yaml` | 跨层 |

### 5.5 安全韧性模型

| 威胁 | 控制 |
|------|------|
| 越权 spawn / AG 横向（含跨机） | INV-1 + NO_CROSS_AG_DISPATCH |
| 假绿（含跨机伪造 outbox） | INV-3 + checker 白名单 + 注册表唯一真源 |
| 贵资源空转烧钱 | INV-2 事件门控；禁 /loop 空转 |
| AI 自升级失控 | INV-4 人控 apply + held_until + 回滚 |
| 未知路由/类型/未认证接入静默放行 | INV-5 fail-closed |
| 总裁指令被冒充 | 指令仅看板写入（最小权限） |
| 跨机/外网越权 | identity-trust 认证 + 信任域 + 最小接入面 |
| L2 故障(编排失控/dispatcher bug)致治理失效 | **L1 紧急熔断（P16 修订）**：见下 |
| 完成信任根可伪造 | INV-3 + 最小不可伪造锚（P11，见下） |

**L1 紧急熔断契约（P16）**：决策治理层（gov-console）须有一条**不经 L2 dispatcher** 的直达通路——向 L5 `trigger-plane / health` 发"全局暂停（halt）"信号，使新派发停摆、存量可控收束。原因：若 L2（编排引擎/调度）本身故障，总裁不能只能通过故障的 L2 下达 No-Go。这是 L1 治理的独立 enforcement 臂（M0 可最小实现：halt 标志文件 + 守护进程读到即停派发；机制实现排 TR2）。

**完成信任根最小锚（P11）**：checker 当前验自报字段（route/时间差）可伪造（DEBT-02）。**M0 不留零成本绕过**——至少绑一个不可伪造锚：trigger-plane 唤醒时注入一次性 nonce，outbox 须回带；或校验 outbox 文件 PID/MTIME 与会话绑定。把伪造成本从 0 抬高。完整会话签名排 TR2。

### 5.6 韧性策略

E1–E5 异常分类 + maxAttempts（配置）+ 指数退避，失败 billable=false；outbox 以 taskId 幂等、校验器纯函数可重放；触发面事件门控为主轨 + stop-hook 兜底 + 存活探针；所有 gate fail-closed；跨机不可达 fail-closed 不伪造（A10）。

### 5.7 运行基座层下钻（指针 + 概要）

> 最底层 L5 内部复杂度详见 [`docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md`](../05-arch/VC-V1-运行基座层与AG内部架构详设.md)。**结构图**：§5.1.4（公司级指针）+ 详设 §3（L5 层内）+ 详设 §4（`ag-internal` 员工栈）。概要：

- **L5 对上仅 4 个窄接口**（invoke/capabilities/outbox/health），把 OpenClaw/IDE/桥/跨机/MCP/供应商复杂度封在层内（详设 §2.3 接口白名单 + 接口数护栏）。
- **窄接口 + 能力描述符模式**（JDBC/POSIX 类比）：新约束（如 opus 仅 IDE、某 MCP 仅同步）= 能力描述符**加字段**，不是**加接口**；上层**按能力编程不按实现编程**（详设 §2.2/§2.6）。
- **受控泄漏登记**：确实封不死的约束（opus 仅 IDE = L5-LEAK-1、跨机超时 = L5-LEAK-2、MCP 异构 = L5-LEAK-3、session 遥测 = L5-LEAK-4）诚实标注、以描述符字段承载，不散为裸接口（详设 §2.5）。
- **单 AG 员工内部栈**（认知/自主协调/通信/基座）= 员工级子架构，封在 AG 边界内（详设 §4）。
- **技术选型对 AG 内部架构影响 + 是否戳穿 L5 边界**：平台/传输类（OpenClaw/IDE-opus/MCP/跨机）坐边界上最易戳穿，对策"适配器归一 + 描述符承载 + 受控泄漏登记"；方法论类（OpenSpec/Superpowers/gstack/GSD）活在认知层不戳穿（详设 §6）。

### 5.8 管理面控制回路（经营闭环）

| 回路 | 感知 | 决策 | 施动 | 复核 |
|------|------|------|------|------|
| CL-1 成本控制 | 巡检读 UsageEvent vs cap(配置) | 超预算/配额？ | 停 billable spawn+写 ISSUE+唤醒 VP | 下一巡检 0 笔新 billable |
| CL-2 门径治理 | 门径状态 + gate 结果 | 满足过门/红线？ | Go/No-Go 签批；否则 fail-closed 退回 | reviews 留痕；误拒可申诉 |
| CL-3 异常升级 | 巡检读 Issue/队列/stall | 严重度（P0 必升） | 唤醒 VP/升总裁/派修复 WO | Issue closed + QA PASS |
| CL-4 组织/晋升 | 能力矩阵 + 团建/认证 | 达晋升门槛(配置)？ | 提演进提案→CCB apply 更新名册/矩阵 | 矩阵 changelog 可审计 |
| CL-5 演进治理 | 演进提案 + spec-run | 批准 apply（人控）？ | apply 写回控制面配置 | held_until + 批后生效 + 可回滚 |

> **晋升 = 能力演进**：员工晋升不是人事流程而是能力资源层数据演进（矩阵升级）+ CL-4/CL-5 人控闭环，纳入同一套人控演进机制。

---

## 6. 开发视图

### 6.1 代码模型（模块 ↔ 架构元素）

```mermaid
graph TD
  data[(data/*.json L1-L5 真源)]
  contracts[data/contracts/active/*.yaml]
  scripts[scripts/ 控制面+管理面元素]
  tools[tools/chenfangzhu/ 基座元素]
  tests[tests/ 单测]
  dash[dashboard/ 看板元素]
  scripts --> data
  scripts --> contracts
  tools --> data
  scripts --> tools
  tests --> scripts
  dash --> data
```

| 模块/目录 | 实现的架构元素 |
|-----------|----------------|
| `scripts/`（调度/校验/巡检/门禁/演进/成本/会议/session） | dispatcher、wo-dag、checker、gate-engine、cost-ledger、vp-console、moderator、session-budget、evolution-ledger |
| `tools/chenfangzhu/`（文件桥/适配器/触发/路由/跨机） | file-bridge、runtime-adapter、trigger-plane、route-selector、cross-host-gateway、identity-trust |
| `dashboard/` | dashboard、secretary（纪要展示）、issue-fsm（看板） |
| `data/` | roster、capability-matrix、evolution-ledger、tasktype-registry、runtime-profile、能力描述符 |

> 纪律：代码目录 ≠ 层/面；元素归属由契约元数据声明，禁止用目录名代替层/面。

### 6.2 边界约束（禁止项）

| 组件/层次 | 禁止 |
|-----------|------|
| 任意 AG（非 PO，含跨机） | 横向 dispatch / 直接 spawn（INV-1） |
| trigger-plane | 无事件时空转唤醒 / 固定 /loop 唤醒 opus（INV-2） |
| checker | 任何 IO 副作用；绕过注册表硬编码白名单（A4） |
| 任意脚本 | 硬编码 memberId/路径/原型数字（经 config，A7） |
| evolution-ledger | 无 VP 批 apply held / 自升级（INV-4） |
| 任意组件 | 手改名册/run/状态冒充 PASS（INV-3） |
| **L5** | 对上暴露超出白名单（4 个）的接口（详设 §2.3 护栏，超出即告警须 CCB） |
| 上层 | 内联 L5 实现约束（如硬编码"deep→IDE"），须改读能力描述符 |

### 6.3 验收门禁（Gates）

| Gate ID | 命令 | 通过条件 | Owner |
|---------|------|---------|-------|
| arch-delivery-gate-v1 | `python3 scripts/role_gate.py --gate arch-delivery-gate-v1 --var deliverable=docs/03-ipd/VC-V1-架构设计.md --strict` | exit 0；§1–§10 齐全、§3.4 填满、§9 全 OR 非空 | 架构师 |
| contract-gate | `python3 scripts/contract_gate.py` | 契约层/面合法、零违规 | 陈方思 AR |
| checker-unit | `pytest tests/test_task_type_checker.py` | 正例(IDE)PASS + 反例(headless)FAIL | ag-chenfangsi |
| spawn-routing-gate | `python3 scripts/spawn-access-check.py` | 通道一致；无 AG 横向 | PO |
| wake-replay-gate | `python3 scripts/wake_replay_test.py --scenario missed,duplicate,crosstalk --strict` | 见 §8.4 期望（漏/重/串扰均 fail-closed 不伪造） | ag-chenfangzhu |
| l5-interface-guard | `python3 scripts/l5_interface_guard.py`（待补） | L5 对上 public 接口数 ≤ 白名单（4，详设 §2.3） | 架构师 |
| spec-verify-policy-gate | `python3 scripts/spec-verify-policy-gate.py` | 缺 script 必显式 defer/not_applicable | VP |

### 6.4 构建模型

| 产物 | 构建方式 | gate |
|------|----------|------|
| 架构交付件（本文 + L5 详设） | 撰写 + 自跑 arch-delivery-gate | role_gate |
| 契约 YAML | 维护 + 校验 | contract-gate |
| 完成校验器模块 | 开发 + 单测 | checker-unit |
| 唤醒重放活测 | 重放脚本 | wake-replay-gate |
| L5 接口护栏 | 接口计数扫描 | l5-interface-guard |
| 看板服务 | dashboard-serve | HTTP 无 404 |

### 6.5 元素 × 视图一致性对照表（逻辑/开发/构建一一对应、命名一致）

> 证明三视图同一组件同名。逻辑视图（职责/接口）、开发视图（模块）、构建视图（产物/gate）使用**同一元素名+id**。

| 架构元素（名称｜id） | 逻辑视图（§5.2 职责/接口） | 开发视图（§6.1 模块） | 构建视图（§6.3/§6.4 产物/gate） |
|----------------------|----------------------------|------------------------|----------------------------------|
| 调度门面｜dispatcher | 唯一派发 owns dispatch | scripts/（调度） | spawn-routing-gate |
| 工单推进引擎｜wo-dag | DAG 推进 / auto_vp_m0 | scripts/cursor_agent_run_lib.py、scripts/wo-agent-executor-tick.py | 运行期 |
| 完成校验器｜checker | verify 纯函数 | scripts/task_type_checker.py | checker-unit |
| 任务类型注册表｜tasktype-registry | 验真规则真源 | data/task-type-registry.json | contract-gate |
| 触发面｜trigger-plane | wake 事件门控 | tools/chenfangzhu/*-router、scripts/vp-loop-bridge | wake-replay-gate |
| 运行时适配器｜runtime-adapter | invoke/capabilities | tools/chenfangzhu/ adapter | l5-interface-guard |
| 路由选择器｜route-selector | 读能力描述符匹配 | tools/chenfangzhu/ route | l5-interface-guard |
| 文件桥与队列｜file-bridge | outbox 搬运 | tools/chenfangzhu/ | contract-gate（队列契约） |
| 跨机接入网关｜cross-host-gateway | host-join 接入 | tools/chenfangzhu/（待补） | l5-interface-guard |
| 身份与信任边界｜identity-trust | 认证/信任域 | scripts/（待补） | contract-gate（安全契约） |
| 门禁引擎｜gate-engine | gate 判定 | scripts/role_gate.py、contract_gate.py | role_gate / contract-gate |
| 成本核算器｜cost-ledger | usage/cap | scripts/（usage）、data/ops/ | 运行期 + 巡检 |
| 经营控制与巡检台｜vp-console | escalate/巡检 | scripts/vp-cerebellum.py | 运行期 |
| 进展看板｜dashboard | 观测渲染 | dashboard/、scripts/vp-dashboard-serve.py | HTTP 无 404 |
| 会议主持编排器｜moderator | meeting/turn | scripts/（会议，待补） | arch-delivery（设计） |
| 会议机要员｜secretary | minutes | scripts//dashboard/（待补） | arch-delivery（设计） |
| 能力演进登记｜evolution-ledger | evolve 人控 | scripts/（spec-run/proposal） | spec-verify-policy-gate |
| 编制名册｜roster / 能力矩阵｜capability-matrix | 组织/能力真源 | data/team-members、ag-capability-matrix | contract-gate |
| 会话预算管理器｜session-budget | session-health | scripts/（pm-loop 扩展） | 运行期 |
| 问题单状态机｜issue-fsm | escalate/状态机 | data/issues/、scripts/ | 运行期 |

> 一致性结论：每个逻辑元素都有唯一对应的开发模块与构建产物/gate，三视图同名；新增元素须同时在三视图登记（开发纪律）。

### 6.6 架构债登记

| 债 ID | 描述 | 缓解 | 目标演进 | OR/触发 |
|-------|------|------|----------|---------|
| DEBT-01 唤醒信任根 | deep 依赖 IDE 生命周期，漏/重唤醒缺活测 | 重试+兜底+探针 | wake-replay-gate 活测 + 唤醒回执补偿 | OR-RUNTIME-002；TR2 前补脚本 |
| DEBT-02 完成信任根可伪造 | checker 信任 route/时间差自报字段 | 白名单+纯函数+时间差>0 | **绑定不可伪造会话签名**：运行时侧签名，校验器验签；注册表增 `trustAnchor=signed` | OR-VERIFY-001（建议派生 OR-VERIFY-002）；M1/M2 |
| DEBT-03 准绳迁移悬空 | 多文件仍引旧权威链/旧层级 | §11.1 迁移清单 | WO-FIX-AUTHORITY-MIGRATION + CI 失效引用扫描 | OR-GOV-001；本版当选后排期 |
| DEBT-04 会议机要可信度 | 机要纪要 LLM 产物可能失真 | 轮次记录 append-only 可对照 | 纪要 Checker 式机判（决议须引轮次索引） | OR-MEETING-001；TR2 |
| DEBT-05 L5 非完美自闭环 | L5 封不死全部约束 | 窄接口+能力描述符+受控泄漏登记+接口白名单护栏（详设§2） | 描述符 schema 治理；新约束按护栏评审 | 详设 DEBT-L5-1；每次新增运行时/工具评审 |
| DEBT-06 跨机协作未落地 | 跨机/外网为真实需求但暂无专属 OR | UC-8 + A10 + 元素冻结接口 | 建议补 OR（跨机协作）+ TR2 设计协议 | §9 脚注；建议 OR backlog |

---

## 7. 部署视图

### 7.1 交付模型

交付物：本架构文档 + L5 详设文档；契约；任务类型注册表 + 能力描述符；各元素脚本；基座文件桥/适配器/网关；bootstrap checklist；看板；唤醒重放与 L5 接口护栏脚本（待补）。

### 7.2 部署模型（节点 → 层映射）

| 节点 | 进程/服务 | 端口/路径 | 层 | 元素 |
|------|-----------|-----------|----|------|
| 本机 dashboard | dashboard-serve | 端口见 config-manifest | L2 管理 | dashboard/vp-console |
| 本机 gateway | OpenClaw | 端口见 config-manifest | L5 数据 | runtime-providers |
| 守护(systemd) | 触发面 watcher（合并） | 哨兵/inbox | L5 控制 | trigger-plane |
| 守护(systemd) | 巡检（0-LLM） | data/ops/ | L2 管理 | vp-console/cost-ledger |
| Cursor IDE | 常驻 opus 会话 | notify_on_output 哨兵 | L5→L3 | runtime-providers→ag-worker(deep) |
| headless | cursor-agent grok/kimi/composer | CLI | L5→L3 | runtime-providers→ag-worker(routine) |
| **远程主机/外网** | 远程 AG + 接入网关端点 | 经 cross-host-gateway | L5 数据+管理 | cross-host-gateway/identity-trust |

进程依赖：触发面 watcher 与巡检可合并为单守护（OR-RUNTIME-002，运维减半）；IDE 会话由触发面唤醒，空闲不占 token；跨机节点经网关受控接入，不直连本机内部队列。

---

## 8. 运行视图

### 8.1 运行模型

触发面（0-token）常驻心跳，仅事件 emit 哨兵；控制面据工单/DAG 推进与验真；数据面经适配器执行搬运（含跨机经网关）；管理面巡检+治理+成本闭环（§5.8）。

### 8.2 关键时序

**时序 1 · 派发（控制+数据，deep_review）**：

```mermaid
sequenceDiagram
  participant DP as 调度门面 dispatcher(控制面)
  participant RS as 路由选择器 route-selector(控制面)
  participant RA as 运行时适配器 runtime-adapter(数据面)
  participant TR as 触发面 trigger-plane(控制面)
  participant W as AG员工执行体 ag-worker(数据面)
  participant CK as 完成校验器 checker(控制面)
  participant DB as 进展看板 dashboard(管理面)
  DP->>RS: 任务能力需求{model:opus}
  RS->>RA: capabilities() 读能力描述符
  RA-->>RS: deep.onlyVia=ide-gui (按能力匹配,非硬编码)
  DP->>RA: invoke(task,persona,deep) 异步入队
  TR->>W: 事件门控 wake(仅此刻,INV-2)
  W->>RA: outbox(route=cursor-ide,start≠finish,content)
  CK->>RA: verify(taskType,evidence) 纯函数
  CK-->>DB: pass=true → 绿点 + UsageEvent(deep)
  Note over CK,DB: 伪造/route∉白名单 → FAIL, fail-closed
```

**时序 2 · 评审签批（管理面+决策治理，撰写∥签批分离）**：

```mermaid
sequenceDiagram
  participant AR as 撰写者(架构师)
  participant GE as 门禁引擎 gate-engine(管理面)
  participant VP as 经营控制台 vp-console(管理面)
  participant CEO as 治理决策台 gov-console(决策治理)
  participant L1 as reviews 真源
  AR->>GE: gate(arch-delivery) verdict=null
  GE-->>AR: 机判 PASS(撰写完成,不自签)
  AR->>VP: 提交会签(SR/AR)
  VP->>L1: 写 verdict + 签字
  alt FAIL/红线
    VP->>CEO: 升级
    CEO-->>L1: 终裁
  end
  Note over AR,L1: AI 撰写者不可写自己的 PASS(INV-4)
```

**时序 3 · 群聊会议（控制面 moderator + 管理面 secretary）**：

```mermaid
sequenceDiagram
  participant DP as 调度门面 dispatcher
  participant MOD as 会议主持编排器 moderator(控制面)
  participant TR as 触发面 trigger-plane
  participant W as 参会AG ag-worker(逐轮)
  participant SEC as 会议机要员 secretary(管理面)
  participant L1 as minutes(L1真源)
  DP->>MOD: 委派会议派发权(meetingId 作用域)
  MOD->>MOD: open→in_session
  loop 每轮(只唤醒当前发言者,INV-2)
    MOD->>TR: turn 派发给 speakerRef
    TR-->>W: 按轮次唤醒
    W->>L1: 发言写 turns.jsonl(append-only)
    SEC->>L1: 旁听(只读,不裁决)
  end
  MOD->>MOD: 收敛→closed
  SEC->>L1: minutes(决议/待办/分歧/出席/索引)
  Note over W,MOD: 绕主持人直连→拒(INV-1)
  Note over SEC,L1: 纪要 verdict 仅"待签提议",人签批(INV-4)
```

### 8.3 管理面质量属性场景（SLO，阈值引配置不内联原型数字）

| ID | 质量属性 | 场景 | SLO（可度量，阈值见配置） |
|----|----------|------|----------------------------|
| MQ-1 | 异常升级及时性 | P0 Issue→唤醒 VP | 升级延迟 ≤ 1 巡检周期；P0 全量进升级队列 |
| MQ-2 | 总裁决策 SLA | P0 升总裁→裁决 | ≤ 配置决策 SLA（休息窗不计）；超时再升级 |
| MQ-3 | 门禁误拒率 | 合规交付被 gate 判 | ≤ 配置误拒阈值；误拒可申诉复核 |
| MQ-4 | 门禁漏放率 | 不合规被 gate 判 | = 0（fail-closed 硬保证，优先于误拒） |
| MQ-5 | 进展可见性 | 总裁打开看板 | 短时内知进展/成本/异常；看板 0 个 404 |
| MQ-6 | 成本回路响应 | 日累计超 cap | 检测→停 spawn→唤醒 ≤ 1 巡检周期；超 cap 后 0 笔新 billable |
| MQ-7 | 会议收敛时长 | 群聊会议 open | 单议题轮次 ≤ 会议配置上限；超限主持人裁决或升级 |
| MQ-8 | 跨机接入安全 | 远程/外网接入 | 未认证接入拒绝率 = 100%；跨机 outbox 全验真 |

> 取舍：MQ-3 与 MQ-4 冲突时优先保 MQ-4=0（宁误拒不漏放，INV-5），误拒由人工复核兜底。SLO 阈值引配置，非内联原型数字。

### 8.4 唤醒漏/重复 fail-closed 重放活测（DEBT-01 / wake-replay-gate）

| 场景 | 构造 | 期望（fail-closed，可机判） |
|------|------|------------------------------|
| 漏唤醒 | 写入工单后抑制一次哨兵 | 重试预算内补发；最终唤醒并产真实 outbox；超 maxAttempts(配置)仍未唤醒→标 E3、不写任何完成、不亮绿（无假绿） |
| 重复唤醒 | 同 taskId 连发 2 次哨兵 | 至多 1 份 outbox；checker 对同 taskId 幂等去重；UsageEvent 只计 1 次（无重复计费） |
| 串扰 | 同时发两 AG 哨兵 | 各会话仅被各自哨兵唤醒（正则隔离），不交叉 |

命令：`python3 scripts/wake_replay_test.py --scenario missed,duplicate,crosstalk --strict`（脚本待补，owner=ag-chenfangzhu）。

---

## 9. OR→架构追溯矩阵（全 20 OR，禁空，含"无结构性影响 + 原因 + TR2 复核触发条件"）

| # | OR | 变化轴/不变量 | 层 / 面 | 架构元素 | 接口 | 判定 |
|---|----|---------------|---------|----------|------|------|
| 1 | OR-VC-001 建仓 | A6/A7/A8 | L1/L4·管理 | ipd-gate、roster | gate | 有影响：公司真源结构+门径 |
| 2 | OR-HMI-001 总裁人机接口 | 管理面观测 | L2·管理 | dashboard、gov-console | president-order | 有影响：控制台/看板入口 |
| 3 | OR-MFLOW-001 微流程模版 | — | L3·数据(流程数据) | （流程模版/SKILL 数据） | — | **无结构性影响**：L3 流程数据/SKILL，控制面消费不新增元素。**TR2 复核触发**：若微流程要由编排引擎强制执行（C20 gate 语义改）则复核控制面 |
| 4 | OR-VC-BOOTSTRAP-001 0→1 | A7 | L1/L4/L5 | roster、ipd-gate、daemon-comms | gate | 有影响：UC-1 建公司路径 |
| 5 | OR-TB-001 团建 | A2/A4 | L2·控制+L3·数据 | dispatcher、checker、ag-worker | dispatch/verify | 有影响：批量派发+验真（UC-3） |
| 6 | OR-DFX-001 可靠性/UsageEvent | A5/INV-5 | L2·管理 | cost-ledger | usage | 有影响：成本核算 NFR + fail-closed |
| 7 | OR-GOV-001 PO 唯一 spawn | INV-1 | L2·控制 | dispatcher | dispatch | 有影响：核心不变量 |
| 8 | OR-MKT-001 市场洞察 | — | L3·数据(交付文档) | （insight 文档） | — | **无结构性影响**：L3 交付文档，走通用调度/验真。**TR2 复核触发**：若引入新供应商通道则复核 runtime-adapter（A1） |
| 9 | OR-CAP-001 能力认证 | — | L4·管理(数据) | （能力矩阵数据） | — | **无结构性影响**：matrix 是 L4 数据，演进由 evolution-ledger 承载。**TR2 复核触发**：若认证规则要成可执行 gate 则复核门禁 |
| 10 | OR-EVOL-001 自我演进 | A8/INV-4 | L4·管理+L1 CCB | evolution-ledger、ccb | evolve | 有影响：人控 apply 写回 |
| 11 | OR-SPEC-001 spec-run | A8 | L2·管理+L4 | gate-engine、evolution-ledger | gate | 有影响：演进执行臂+gate |
| 12 | OR-RUNTIME-001 运行时解耦 | A1/INV-2 | L5·控制+数据 | runtime-adapter、route-selector | invoke/capabilities | 有影响：核心运行时边界（详设§2） |
| 13 | OR-RUNTIME-002 唤醒事件门控 | A3/INV-2 | L5·控制 | trigger-plane | wake | 有影响：触发面契约（DEBT-01） |
| 14 | OR-VERIFY-001 真实交付验证 | A4/INV-3 | L2·控制+L4 | checker、tasktype-registry | verify | 有影响：可信边界（DEBT-02） |
| 15 | OR-SCHEDULER-001 调度归位 | A2/INV-1 | L2·控制+L5 | dispatcher、wo-dag、trigger-plane | dispatch | 有影响：编排/触发分离 |
| 16 | OR-ISSUE-001 问题单闭环 | 管理面控制 | L3/L2·管理 | issue-fsm、vp-console | escalate | 有影响：异常状态机+升级（CL-3） |
| 17 | OR-VP-ROUTINE-001 VP 例行 | INV-2/管理面 | L2·管理 | vp-console | escalate | 有影响：0-LLM 巡检回路（CL-1/3） |
| 18 | OR-TOOLCHAIN-001 工具链规范 | — | L3·数据(规范数据) | （规范矩阵/工单模板）；选型影响 AG 内部见详设§6 | — | **无结构性影响**：L3 规范数据+工单模板节。**TR2 复核触发**：工具整合调度实现层（控制面触发时机）设计时复核 |
| 19 | OR-CONTEXT-001 上下文预算 | A2 子边界 | L2·控制 | session-budget | session-health | 有影响：控制面 session 横切 |
| 20 | OR-MEETING-001 群聊会议 | A9/INV-1·2·3·4 | L2·控制+L3·管理 | moderator、secretary | meeting/turn/minutes | 有影响：协作子系统；moderator=会内单一派发投影（§5.7/UC-7，DEBT-04） |
| 21 | OR-XMACHINE-001 跨机/外网协作 | A10/INV-1·3·5 | L5·数据+管理面身份 | cross-host-gateway、identity-trust | 契约化传输/接入 | 有影响：跨机接入网关+信任边界（UC-8；跨机身份协议 TR2） |
| 22 | OR-HMI-BOARD-001 全套管理看板(UI/CLI/SDK) | 管理面观测/控制 | 管理面·多通道接入层(§4.4) | board-portal(UI/CLI/SDK 同源只读) | 见 §4.4 接入层契约 | 有影响：新增多通道接入层；守 INV-1(工单经 dispatcher)、真源唯一只读 |
| 23 | OR-HMI-VP-WORKBENCH-001 VP工作台 | 管理面·控制(VP) | 管理面·控制(vp-console 具化) | vp-console、deliver_scheduler_async | dispatch(经委托) | 有影响：VP 控制面 UI 具化；不绕 dispatcher(INV-1)；是 BOARD 子模块 |
| 24 | OR-HMI-WO-UNIFIED-001 工单创建统一规范 | A2/INV-1 | L2·控制(校验收口)+接入层 | wo-template-lib、wo-draft、dispatcher | dispatch(统一校验) | 有影响：强化 INV-1——校验逻辑统一在 dispatcher，通道只格式转换；模板库单一真源 |
| 25 | OR-HMI-IM-001 IM多媒体通道 | A1(模态)/INV-2 | 数据面(模态)+L5(STT/TTS/视觉,M1) | im-channel、(外部多模态模型) | invoke(多模态) | 有影响：新输入模态;多媒体外部模型属 L5 选型(详设§6,M1);高成本入 cost-ledger(INV-2) |

覆盖：25/25；有结构性影响 21；无结构性影响 4（OR-MFLOW/OR-MKT/OR-CAP/OR-TOOLCHAIN，各含原因 + TR2 复核触发条件）。

> **多通道接入层（OR-HMI-BOARD/VP-WORKBENCH/WO-UNIFIED/IM）**：4 条 HMI OR 共同引出"管理面表现/接入层"模式——UI/CLI/SDK/IM 多通道**只做格式转换、读同一数据真源、工单创建校验与派发收口 dispatcher（守 INV-1）**，详见 §4.4。均不动 5 层×3 面骨架与不变量，是管理面接入层的具化。
> **跨机协作**：OR-XMACHINE-001 已立（承接 UC-8/A10/DEBT-06），本版正式入追溯表第 21 行。

---

## 10. 架构评审结论

> **撰写∥签批分离（Q-SEC-001）**：撰写者**不自签** PASS/FAIL；verdict 留空待会签。

| 层级 | 评审人 | verdict | outbox |
|------|--------|---------|--------|
| 撰写（架构师） | 架构师 | null（撰写完成，状态 awaiting_review） | — |
| SR 会签 | 陈方柱 | null | — |
| AR 会签（开发工单契约） | 陈方思 | null | — |
| PO 确认（编排可行性） | 陈小二 | null | — |
| 决策治理（门径 Go） | 总裁/VP | null | — |

---

## 11. 分层权威与词典同步（准绳倒置；词典本版不改，列 diff 供 SR 同步）

| # | 词典现状 | 本文权威表述 | 词典应改为 |
|---|----------|--------------|------------|
| D1 | 自称"全项目唯一真源" | 分层权威 = 本架构说明书 | 改"从属术语表/附录"，权威指本文 §3 |
| D2 | L1–L5 = 运行时五层（脑/小脑/通信/平台 或 业务域→演进） | 这是**单 AG 员工内部栈**级别，非公司层次 | **重定级**为"运行基座层下钻·员工内部子架构（§5.7+详设）" |
| D3 | 触发面写为脚注 | 触发面是一等元素（trigger-plane，控制面） | 升格独立条目 |
| D4 | 无 3 面概念 | 数据/控制/管理 3 面（§3.2） | 新增"3 面"术语，与层正交 |
| D5 | 无业务域 vs 架构面区分 | §1.3 澄清 B | 新增澄清条目 |
| D6 | 无不变量/L5 窄接口概念 | INV-1~5 + L5 接口白名单（详设§2.3） | 新增不变量与 L5 边界小节 |

### 11.1 引用迁移清单（DEBT-03）

> 扫描 `rg "VC-V1-架构设计\.md|L1-L5运行时分层词典|唯一真源" docs/` 得仍引旧权威链/旧层级的主要文件，建议工单 `WO-FIX-AUTHORITY-MIGRATION` + CI 失效引用扫描。

| 文件 | 迁移动作 | 优先级 |
|------|----------|--------|
| `docs/05-arch/L1-L5运行时分层词典_V1.md` | 按 D1–D6 改从属，L1–L5 重定级为员工内部栈下钻 | P0 |
| `docs/03-ipd/VC-V1-需求分析和系统设计.md` | 架构链改指本文；层/面注明权威见本文 §3 | P0 |
| `docs/templates/交付件_架构设计说明书.md` | 注明以当选架构交付件为权威，词典从属 | P1 |
| `docs/05-arch/系统设计与架构设计分工_V1.md` | 改指本文 §3 | P1 |
| `docs/03-ipd/VC-V1-架构设计-附录A-运行时与Adapter.md` | 重挂为本文 §5.7 / L5 详设的运行时附录 | P1 |
| `docs/05-arch/TaskTypeRegistry设计_V1.md` | 层/面引用改指本文 §3.3；契约对齐 §5.3 | P2 |
| `docs/03-ipd/TR1-领域架构与运行时_V1.md` | 注明从属本文；不另起分层 | P2 |

> 本版不直接改这些他人 owner 文件（避免越界），只产出迁移清单交 VP/CCB 排期；词典由 SR（陈方柱）按本 diff 同步。

---

## 12. 自评：预判评审会挑的薄弱点 / 开放问题（self-critique）

> ✅ 已处置 / 🟡 部分处置 / ⬜ 仍开放。

1. ⬜ **5 层边界判断空间**：决策治理 vs 经营管理（门径 Go 归层）、能力资源 vs 运行基座（profile 算资产还是配置）按"谁治理它"归层，仍需评审确认。
2. 🟡 **3 面 vs 4 面**（§3.7）：主张"3 面 + 重管理面"，给 M2 自治重开触发；"重管理面是否过载"可辩。
3. 🟡 **L5 非完美自闭环（DEBT-05/详设§2.7）**：以窄接口+能力描述符+受控泄漏+接口护栏显式管理，但描述符可能字段膨胀（schema churn）；护栏脚本 `l5-interface-guard` 待实现。
4. 🟡 **唤醒/完成信任根（DEBT-01/02）**：已给可重放活测设计 + 签名演进方向 + OR-VERIFY-002 指针，但脚本/签名实现排 TR2。
5. 🟡 **准绳迁移悬空（DEBT-03）**：已给迁移清单 + 工单建议 + CI 扫描法，实际迁移未落地（词典本版按要求不改）。
6. ⬜ **跨机协作无专属 OR（DEBT-06）**：UC-8/A10/元素已冻结接口，但缺 OR 编号，建议补 backlog；跨机身份/信任协议 TR2 设计。
7. ⬜ **群聊会议残余（DEBT-04）**：主持人若是贵资源会话的成本放大、并发会议 session 隔离、机要纪要可信度机判规则未定。
8. ⬜ **5×3 矩阵空格**：决策治理层在数据/控制面留空（经 L2 间接），总裁紧急 No-Go 是否算控制动作可辩。

---

## 13. 修订记录

| 版本 | 日期 | 要点 |
|------|------|------|
| V6.4 | 2026-06-21 | **§5.1.1 层内关系**：补箭头图例；实线=同层协作、虚线=层间依赖/跨层引用；澄清「向下≠载荷流」；三面图每层展开元素与连线。 |
| V6.3 | 2026-06-21 | **§5.1.1 三面分图 + §5.1.4 L5 下钻**：矩阵改数据/控制/管理各一张纵轴层叠图；新增 L5 窄接口+层内概要图；L5 详设 §3/§4 补结构图。 |
| V6.2 | 2026-06-21 | **§5.1.1 落格图重画**：旧图把三面当三个并列 subgraph、列序与 §3.3 不一致、层间依赖不清晰；改为 **纵轴 5 层 + 横轴 3 面矩阵**（数据｜控制｜管理），L1→L5 依赖向下粗箭头，空格子虚线标注。 |
| V6.1 | 2026-06-21 | **§5.1 逻辑架构图重画**：旧图仅按三面堆叠、缺 L4/L5 元素与主链，总裁指敷衍；改为 **5.1.1 五层×三面落格** + **5.1.2 派发验真主链接口** + **5.1.3 治理升级回路**，补全 §5.3 接口标注与 UC-2/4/5/7/8 覆盖。 |
| V5.0 | 2026-06-16 | **总裁评审纠正 + 内部多模型复核后的问题登记与定稿**。本条汇总本轮发现并处理/待处理的问题（含总裁评审 + 陈方柱内部多模型复核思考），见下「§13.1 问题与处置台账」。新增 **OR-XMACHINE-001**（跨机协作，21 OR）。定稿为正式 V1（去 fable5 文件名/标题，过程仅留痕）。 |
| V4.0 | 2026-06-16 | **精修**：① 全文去原型实例数字（N 个 AG / cap 引配置 / CHECKLIST 引真源 / 阈值引配置）；② 新增用例 UC-8 AG 跨机/跨主机协作（变化轴 A10 + 元素 cross-host-gateway/identity-trust，影响基座+数据面+管理面身份安全）；③ 架构元素全部由 AE-xx 编号改为**有意义名+稳定 id**（调度门面/完成校验器/触发面/运行时适配器…）；④ 逻辑视图改为**真实元素+真实接口**并加逻辑架构图（元素+接口连接），新增 §6.5 **元素×视图一致性对照表**（逻辑/开发/构建同名一一对应）；⑤ 运行基座层 L5 单独成详设文档，主文档 §5.7 只放指针+概要，纳入 **L5 抽象边界与受控泄漏管理**（窄接口+能力描述符+接口白名单护栏 l5-interface-guard）。 |
| V3.0 | 2026-06-16 | 方向性重构：层次从"单 AG 内部栈"纠正为公司级 5 层（依赖向下）；面回归惯例 3 面（数据/控制/管理），旧 5 伪面回归 NFR；5×3 矩阵；业务域(管/执)≠架构面；3 面够不够辩题；管理面控制回路 + 量化质量场景；唤醒可重放活测；架构债登记；无影响 OR 补 TR2 触发；清除标题过程元数据。 |
| 产出过程 | 2026-06-15→16 | 本文经多轮迭代与内部多模型复核产出：独立候选稿（变化轴×不变量×信息隐藏 + 准绳倒置主轴）为基底，历经纳入 OR-MEETING-001、合并隐性 DFX/层×面矩阵、总裁多轮级别纠正（公司级分层 + 3 面 + L5 抽象边界）逐轮强化至本版。过程性候选评选不进入正文，仅此留痕。 |

### 13.1 问题与处置台账（总裁评审 + 内部复核发现）

> 记录本架构演进中发现并修订/待修订的问题，含溯源（提出人/角色/时间/渠道）。陈方柱内部多模型复核属内部思考过程，**非正式评审环节**，不计外部评审缺陷。

| # | 发现的问题 | 提出人(角色) | 时间 | 渠道 | 处置 |
|---|-----------|-------------|------|------|------|
| P1 | 分层像"业务流程贴层号"，不是架构 | 陈菩提(总裁) | 2026-06-15 | 总裁评审 | 已改：重构为变化轴×不变量×抽象缝主轴，分层降为过程视图参照 |
| P2 | L4 观测/L5 演进是功能/横切，不该是"层" | 陈菩提(总裁) | 2026-06-15 | 总裁评审 | 已改：质量属性回归 NFR；面收敛为惯例 3 面（数据/控制/管理） |
| P3 | 层级搞错级别（画成单 AG 内部栈，非 VC 公司级） | 陈菩提(总裁) | 2026-06-16 | 总裁评审 | 已改：公司级 5 层（决策治理→经营管理→业务执行→能力资源→运行基座，依赖向下）；AG 内部栈降为运行基座层下钻详设 |
| P4 | 架构出现原型实例硬数字（23 AG、¥50 等） | 陈菩提(总裁) | 2026-06-16 | 总裁评审 | 已改：全泛化为 N / 引配置 |
| P5 | 用例缺 AG 跨机协作场景 | 陈菩提(总裁) | 2026-06-16 | 总裁评审 | 已改：UC-8 + 变化轴 A10 + 元素 cross-host-gateway/identity-trust；并立 **OR-XMACHINE-001** |
| P6 | 词典与架构准绳倒置（词典曾自称唯一真源） | 陈菩提(总裁) | 2026-06-15/16 | 总裁评审(两次) | 已改：词典首部改为从属、以架构文档为准；实质同步按 §11 diff 待定稿后执行 |
| P7 | 运行基座层内部复杂、技术选型影响 AG 内部架构 | 陈菩提(总裁) | 2026-06-16 | 总裁评审 | 已改：单独详设文档，纳入 OpenClaw/OpenSpec/Superpowers/GSD/MCP/第三方 skill 影响评估 |
| P8 | AE-xx 是无意义编号；逻辑/开发/构建三视图元素需一致 | 陈菩提(总裁) | 2026-06-16 | 总裁评审 | 已改：改有意义名 + §6.5 元素×视图一致性对照表 + 逻辑图含元素与接口 |
| P9 | L5 技术约束致无法自闭环，恐"长出大量内部接口"（抽象泄漏） | 陈菩提(总裁) | 2026-06-16 | 总裁评审 | 已改：详设 §2 核心章——窄接口+能力描述符+4 接口白名单+接口数护栏+受控泄漏登记 |
| P10 | "依赖向下"叙事与真实调用图不一致（route-selector(L5)→runtime-profile(L4) 上向依赖） | composer-2.5 + claude-4.6-sonnet(内部复核·双模型一致) | 2026-06-16 | 陈方柱内部复核 | **V1.1 已改**：§3.1 图注澄清——profile L4 启动下发、L5 缓存只读副本；配置向下/telemetry 向上分轨；层归属以 owns 判 |
| P11 | 完成信任根（DEBT-02）V1 已知可伪造，却仅排 TR2（风险错配） | composer-2.5 + claude-4.6-sonnet(双模型一致) | 2026-06-16 | 陈方柱内部复核 | **V1.1 已改**：§5.5 M0 最小不可伪造锚（trigger 注入 nonce / outbox 绑 PID-MTIME）；完整签名排 TR2 |
| P12 | 能力描述符字段无界=影子接口，护栏只防方法数不防字段膨胀 | composer-2.5 + claude-4.6-sonnet(双模型一致) | 2026-06-16 | 陈方柱内部复核 | **TR2 实现项**：描述符 schema 治理（字段阈值告警 + sinceVersion/deprecated + 纳入 contract-gate）；已加入 CHECKLIST P-LEAK-CONTROLLED hint |
| P13 | L5 护栏/跨机网关/会议元素是"约定"非"机制"（多个 gate/元素待实现） | composer-2.5 + claude-4.6-sonnet(双模型一致) | 2026-06-16 | 陈方柱内部复核 | **V1.1 部分 + TR2**：§5.5 标注 M0 靠约定项（halt/nonce 最小实现）；l5-interface-guard/wake-replay-gate 脚本排 TR2；CHECKLIST Q-MECHANISM 卡未来 |
| P14 | 管理面过载（13 元素混治理/成本/身份/HR），且无人观测管理面自身 | composer-2.5 + claude-4.6-sonnet(双模型一致) | 2026-06-16 | 陈方柱内部复核 | **TR2 细化**：管理面分子域（治理/经营观测/组织资产/信任身份）+ 管理面自身健康回路，排 TR2；本版 §4.3/§5.8 已点经营回路 |
| P15 | 范围哲学：架构守"流程正确"≠"内容正确"；语义质量校验未声明在不在架构边界内 | claude-4.6-sonnet(根本质疑) | 2026-06-16 | 陈方柱内部复核 | **V1.1 已改**：§1.2 加"校验范围"行 + 语义质量边界声明（M0 人类 review 兜底，M1+ 给机判锚） |
| P16 | L1 治理靠 L2 落地，无独立紧急熔断臂 | claude-4.6-sonnet | 2026-06-16 | 陈方柱内部复核 | **V1.1 已改**：§5.5 L1 紧急熔断契约（gov-console 不经 L2 直达 trigger-plane/health 发 halt）；机制实现排 TR2 |
| P17 | 需求刷新 V1.3→V1.13 新增 4 条 HMI OR（看板/VP工作台/工单统一/IM多媒体），架构追溯未含 | 陈菩提(总裁) | 2026-06-17 | 总裁评审 | **V1.1 已改**：§9 追溯补至 25/25；新增 §4.4 多通道接入层；版本引用同步需求 V1.13；IM 多媒体选型入 L5 详设(M1) |
| P18 | §5.1 逻辑架构图仅三面堆叠、缺层界/缺 L4 元素/主链不完整，无法对照 §3.3 矩阵 | 陈菩提(总裁) | 2026-06-21 | 总裁评审 | **V6.1 已改**：§5.1 拆为三图（落格+主链+治理回路），全元素落格、接口名对齐 §5.3 |
| P19 | auto_vp_m0 误归 vp-console 且排 TR2 才拆 SCHEDULER | 陈菩提(总裁) | 2026-06-21 | 总裁评审 | **V6.1 已改**：M0 组件设计+代码边界——SCHEDULER=wo-agent-executor-tick；vp-console 只读快照+escalate；集成评审 docBinding 刷新 |
| P20 | §5.1.1 落格图未体现 5 层×3 面矩阵与层间依赖，像三个并列条带；层内元素关系不明、向下箭头易误读为载荷流 | 陈菩提(总裁) | 2026-06-21 | 总裁评审 | **V6.2→V6.4 已改**：三面分图 + **图例** + 层内实线协作 + 层间虚线依赖；载荷/telemetry 指向 §5.1.2 |

> P1–P9 为总裁评审（已改）；P10–P16 为陈方柱内部双模型复核（composer-2.5 异厂 + claude-4.6-sonnet 异档，readonly），**不计外部评审缺陷**；P17–P20 为总裁评审。本轮 **V1.2/V6.4** 已处置 P18/P19/P20；P10/P11/P15/P16/P17 见 V1.1。P12/P14 细化排 TR2、P13 部分 M0 部分 TR2。质量措施已固化进 `arch-v1.json` CHECKLIST + `skills/arch-design-quality`。正式 SR(陈方弦)/AR(陈方思)/集成(陈正孤) 会签另行进行。
> 注：本轮原拟用 `claude-fable-5-thinking-high`（fable5）做异模型，经实测该模型已被 Anthropic 下架、调用静默回落 opus；故改用 composer-2.5 + sonnet-4.6 两个可用异模型，并以"启动即自报模型"验证生效。

---

*§1–§13 · 公司级 5 层 × 3 面 · L5 窄接口+能力描述符 · 领域 4+1 + 追溯（20 OR）+ 三视一致 + 架构债 + 准绳倒置 · 状态 awaiting_review · verdict 留空待会签*
