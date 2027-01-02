> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# TR1 · 编排与运行时 · 竞争分析与方案对比 · V1

> **用途**：满足 TR1 需求分析 **竞争分析 / 方案对比**（R-11、R-16）；说明 **为何不复制 agentfuture Workflow 特性树**；为 PDCP 锁 **编排形态 + 运行时** 提供依据。  
> **配套**：[TR1-需求分析_V1](TR1-需求分析_V1.md) · [TR1-方案备选与成本估算_V1](TR1-方案备选与成本估算_V1.md) · [TR1-领域架构与运行时_V1](TR1-领域架构与运行时_V1.md) · [TR1-Workflow教训与反模式清单_V1](TR1-Workflow教训与反模式清单_V1.md)  
> **编制**：陈小五-VP · 2026-05-26

---

## 1. 分析命题

| 问题 | TR1 结论（摘要） |
|------|------------------|
| 多 Agent 团建/组织编排，业界怎么做？ | **薄骨架 + 非确定 Activity + 可 replay 历史 + 显式决策点（人/策略）** |
| 全特性预编码 Workflow 是否可行？ | **v1 不可行**；组合爆炸；与 Workflow 项目 W1/W4/W8 同型风险 |
| vcompany v1 选什么？ | **M0 ManualPO + IRuntimeAdapter**；M1 声明式 Flow；**不** 引入重型 Temporal 集群（M2 可选评估） |
| 与 PyTorch 类比 | 动态执行 ≈ forward 分支；静态契约 ≈ Charter/benchmark；tape ≈ Event History / roster |

**编排原则（总裁/TR1 锁定）**：见架构 [§1.2](TR1-领域架构与运行时_V1.md) — **动态执行 + 静态契约 + 可 replay 状态带**。

---

## 2. 竞争/对标对象（编排与 Agent 运行时）

> 以下为 **技术路线对标**，非商业招标评分；agentfuture Workflow **仅作反例**，不列为 v1 选型。

| 对标 | 类型 | 核心机制 | 多 Agent / 人审 | 与 vcompany 关系 |
|------|------|----------|-----------------|------------------|
| **Temporal / Cadence** | 持久化工作流 | Workflow **确定性**；副作用在 **Activity**；**Event History replay**；Signal 等人审 | ✅ 成熟（HITL 教程） | **架构最接近**「脑干」；v1 **不部署**，M1 吸收设计模式 |
| **LangGraph** | Agent 状态图 | 节点 + 条件边；checkpoint；router 常为 LLM | ✅ | M2 可参考子图；易画大图爆炸 |
| **Camunda / BPMN** | 人治流程 | User Task、外部任务、表单 | ✅✅ CCB 类 | 适合 **改契约**；不适合 23 微任务 inner loop |
| **Airflow / Prefect** | DAG 批调度 | 静态 DAG + 参数；弱 Agent 分支 | △ | 不适合 E1–E5 密集重试 + spawn |
| **AWS Step Functions** | 声明式状态机 | Choice/Parallel；JSON ASL | △ | Choice 过多 → 与「特性树」同爆炸 |
| **Kubernetes Operator** | 调和循环 | 期望状态 CRD vs 实际；controller reconcile | △ 无内置人审 | 与 **roster 期望态** 同构；可 M2 借鉴 |
| **AutoGen / CrewAI 等** | 对话编排 | AG 互聊即流程 | ✅ 默认 | **TOKEN 爆炸**；v1 **禁止** 作 L2 真源 |
| **OpenClaw spawn** | 会话运行时 | `sessions_spawn` 异步；yield | △ 无域层验收 | v1 **L3 Adapter**，非 L2 编排 |
| **Hermes Agent** | 单 Agent + 闭环学习 | 回合后 **Background Review** 写 SKILL/memory；**Curator** 整理技能库 | △ 单 Agent | **演进同向**；见 [AG能力自我演进架构 §8](../05-arch/AG能力自我演进架构_V1.md#8-与-hermes-式-runtimenorm-闭环对照总裁--tr1)；v1 **不替换** PO Hub |
| **agentfuture Workflow（历史）** | 代码化 engine + OR 队列 | 预实现 stage/特性；Redis 状态 | 曾绑业务 OR | **反例**；见 LESSONS #001–#005 |

---

## 3. 业界如何解决「动态图爆炸」

| 策略 | 代表 | 做法 |
|------|------|------|
| **分离确定性与非确定性** | Temporal | 控制流可 replay；LLM/spawn/HTTP 进 Activity |
| **录制再执行** | Event Sourcing | 崩溃用 history 恢复，不重复 LLM |
| **显式等待决策** | Signal / `wait_condition` | VP/CCB/人审不占 worker 空转 |
| **静态契约外置** | BPMN User Task / CRD | 改范围走流程，不在每次 spawn 改规则 |
| **验收外置** | CI / 合约测试 | T0 脚本 PASS 才推进（对应 `artifactOk`） |
| **事后编译热点** | PyTorch Dynamo 类比 | 从 tape 提炼高频路径 → M1 声明式 Flow（仅 T0 边） |

**共性**：**智能决策点显式化**（Planner / Policy / Human），**不** 埋在 2000 行 `if scenario` engine 里。

---

## 4. vcompany 编排方案对比（TR1 选型）

### 4.1 方案 D · 复制 Workflow 特性树（**否决**）

| 项 | 内容 |
|----|------|
| 描述 | 在 vcompany 实现 engine、OR 队列、stage 全分支 |
| 优点 | 历史熟悉 |
| 缺点 | W1/W4/W8；与建仓目标无关；**不可 cap**；无 artifact 契约 |
| TR1 | **No-Go**（Out of Scope 已声明） |

### 4.2 方案 E · 上架 Temporal 集群（**搁置 v1**）

| 项 | 内容 |
|----|------|
| 描述 | PO/Flow 全迁 Temporal Cloud/自建 |
| 优点 | 生产级 replay、HITL、可观测 |
| 缺点 | 运维与建模成本高；团建 M0 过重；与 OpenClaw 双运行时 |
| TR1 | **M2 再评估**；吸收 **模式** 不吸收 **部署** |

### 4.3 方案 F · LangGraph 为 L2（**搁置 v1**）

| 项 | 内容 |
|----|------|
| 描述 | 23 benchmark 画成图，LLM router |
| 优点 | Agent 生态熟 |
| 缺点 | 易横向边；TOKEN；图维护成本 |
| TR1 | 与 CDCP **禁止 AG 横向** 冲突；M2 子图可议 |

### 4.4 方案 A · ManualPO + Adapter（**选定 · 与团队方案 A 一致**）

| 项 | 内容 |
|----|------|
| 描述 | 陈小二 PO Hub；`IRuntimeAdapter` → OpenClaw；roster + 脚本验收 |
| 优点 | 符合 M0 cap；静态契约清晰；tape 字段已定义 |
| 缺点 | PO 人时；动态分支靠纪律 |
| TR1 | **Go**；见 [方案备选 §2](TR1-方案备选与成本估算_V1.md) |

### 4.5 方案 G · M1 声明式 FlowRunner（**TR1 冻结设计，PDCP 后实现**）

| 项 | 内容 |
|----|------|
| 描述 | `IFlowEngine` 读 flow JSON；强制 `spawn→verify→artifactOk`；`escalation` 枚举 |
| 优点 | 收束「动态图」为有限 `cond`；可 replay |
| 缺点 | 需开发；manual/T3 仍须 VP 节点 |
| TR1 | 架构批准；**不阻塞** TR1 签字 |

---

## 5. 综合评分（TR1 · 百分制加权）

权重继承 [方案备选 §1](TR1-方案备选与成本估算_V1.md)；下表为 **编排/runtime 维度** 专项。

| 方案 | 可维护 | 可验收 | 成本可控 | 可靠性 | 实施风险 | 战略契合 | **加权** |
|------|--------|--------|----------|--------|----------|----------|----------|
| D Workflow 树 | 20 | 25 | 30 | 35 | 25 | 10 | **24** |
| E Temporal | 85 | 90 | 70 | 95 | 50 | 75 | **78** |
| F LangGraph | 60 | 55 | 45 | 50 | 55 | 50 | **53** |
| **A ManualPO** | **75** | **70** | **90** | **75** | **85** | **95** | **82** |
| G FlowRunner | 80 | 85 | 85 | 85 | 65 | 90 | **83** |

**TR1 组合决策**：

- **M0 执行**：**A**（人已编排，机读验收子集）  
- **M1 演进**：**G**（实现 Temporal **模式**，非必须 Temporal **产品**）  
- **明确否决**：**D**  
- **E/F**：遗留项 L3/L4（见评审记录）

---

## 6. Workflow 定位（相对 vcompany · TR1 裁决）

| 旧定位（/agentfuture） | TR1 新定位 |
|------------------------|------------|
| 预实现全部 IPD/OR 特性的 Workflow **引擎** | **反模式参考**（LESSONS） |
| engine + Redis 状态即验收 | **禁止**；验收 = artifact + 脚本 |
| 建议中的「Workflow」 | **编排运行时** ≈ 薄骨架 + Activity(Adapter) + tape |

```text
Workflow Runtime（目标形态，M1+）
  = Temporal-like 控制流
  + OpenClaw Activity
  + vcompany 域层（roster / benchmark / verifyTier）
  + 决策点：PO | VP | CCB | 总裁
```

**不是**：再建一棵「特性树」。

---

## 7. 风险与缓解（竞争分析结论）

| 风险 | 缓解 |
|------|------|
| ManualPO 口头 PASS | R-12；`artifactOk`；benchmark-check |
| 动态分支无 replay | `traceId`、attempt、UsageEvent |
| 场景遗漏 | [TB-001-FLOW场景矩阵](TB-001-FLOW场景与验收矩阵_V1.md) |
| 改契约 silent | CCB §4.10；禁止 PO 改 cap/标准 |
| M1 又做成特性树 | Flow 只含 **已分析** 的 T0 边 + escalation 枚举 |

---

## 8. TR1 需求追溯

| 需求 | 本文档章节 |
|------|------------|
| R-11 方案 A/B/C 成本 | §4–§5 + 方案备选 §3 |
| R-16 编排竞争分析与方案对比 | §2–§6 全文 |
| R-10 Adapter | §4.4、§6 |
| R-13 Workflow 教训 | §4.1、§6 |

---

## 9. 修订

- `20260526` V1：TR1 竞争分析 — 业界编排 vs Workflow 反例 vs vcompany A/G 路线  
- `20260526-2` 增 Hermes Agent 对标（runtime→norm 与 spec-run/演进同向）
