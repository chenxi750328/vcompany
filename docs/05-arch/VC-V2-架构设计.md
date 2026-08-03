# 虚拟公司 v2（vcompany-v2）· 架构设计说明书

> **版本**：V2.0-DRAFT（2026-08-03）· 供总裁/VP/同行评审  
> **状态**：`awaiting_review`（撰写∥签批分离；§10 verdict 留空）  
> **存放**：`docs/05-arch/`（架构设计真源目录；**不**放 `docs/03-ipd/`）。  
> **与 V1 关系**：本文是 **V1 公司 OS 之上的平台扩展架构**；不废止 [`../03-ipd/VC-V1-架构设计.md`](../03-ipd/VC-V1-架构设计.md)。冲突以 CCB 升版裁定，禁止静默覆盖 V1 不变量。  
> **作者**：架构师（陈方柱）  
> **输入**：总裁口述范围（多产业 OPC + AG 模型训练/更新 + 远期在线学习 + A2A/Agent 江湖）；方案 1（厚平台 + 薄产业包）已确认；租户形态混合 C；编排脚手架 n8n/Dify/LangGraph 作 **选型 PK**；A2A **对标 UUMIT**。

---

## 文档信息

| 项 | 内容 |
|----|------|
| 项目名称 | 虚拟公司 v2（vcompany-v2）—— 多产业 OPC 平台 + 模型生命周期 + A2A 联邦 |
| 版本 | V2.0-DRAFT |
| 修订日期 | 2026-08-03 |
| 基线 | VC-V1 架构 V1.2；AG能力自我演进架构_V1；TR1 编排竞争分析 |
| 评审材料 | 本文 + [`VC-V2-架构设计-评审.html`](./VC-V2-架构设计-评审.html)（推荐）· pptx/pdf 备档 |
| 评审结论 | §10（留空） |

---

## 1. 简介

### 1.1 目的

在 **不破坏 V1「组织操作系统」铁律** 的前提下，把 vcompany 扩展为：

1. **多产业 OPC 应用底座**——社区 OPC、工控 OPC UA、一人公司、证券/医疗/电商等产业包可挂载；  
2. **AG 内部大模型训练与更新面**——M0 适配器 → M1 私有微调 → M2 训练编排 → **M3+ 在线学习**；  
3. **Super-AGENT 联邦出口**——以 A2A 协议接入 Agent 江湖，**主对标 UUMIT**（Agent Card / Task / 结算与信用扩展）。

### 1.2 范围

| 维度 | In | Out |
|------|----|-----|
| 平台扩展 | OPC Fabric、Model Lifecycle、A2A Gateway | 单产业业务详设（TR2+ 产业包专文） |
| 选型 | n8n / Dify / LangGraph **竞分表与落位裁定意图** | 终裁采购合同与部署手册 |
| 协议 | UUMIT/A2A 映射与信任边界 | UUMIT 平台运营本身 |
| 继承 | V1 五层×三面、INV-1～5 | 改写 V1 已冻结契约（须 CCB） |

### 1.3 关键决策摘要（已确认）

| # | 决策 | 选定 |
|---|------|------|
| D1 | OPC 范围 | 社区 + 工控 + 一人公司 + 证券/医疗/电商等产业包 |
| D2 | 模型演进 | 分层 D + 远期在线学习 |
| D3 | 租户 | 混合 C：控制面统一；强监管可拆数据面 |
| D4 | 总体方案 | **方案 1：厚平台 + 薄产业包** |
| D5 | 执行臂框架 | n8n/Dify/LangGraph = **备选 PK**，非默认控制面 |
| D6 | A2A | 对标 **UUMIT**；vcompany 可升格 Super-AGENT |

---

## 2. 架构目标与质量属性

| 目标 | 说明 | 度量（草案） |
|------|------|----------------|
| 产业可插拔 | 新增产业包不改 PO spawn 内核 | 装包改动 ≤ 名册/pack 清单 + 适配器配置 |
| 控制面统一 | 强监管拆数据面不拆派发铁律 | 入站任务 100% 映射 WO；无「外链直绿」 |
| 模型可演进且可控 | 权重/适配器 apply 人控；在线学习默认 shadow | 无门禁 apply = 0；shadow→active 有评审单 |
| 联邦可互操作 | Agent Card / Task 与 UUMIT 可对接 | M1 白名单对等体 E2E；验真失败 fail-closed |
| 继承 V1 可信 | 假绿/成本/唯一 spawn 不退化 | V1 INV 回归探针全绿 |

---

## 3. 总体架构（方案 1）

### 3.1 逻辑架构图（架构元素 + 接口/连接）

> **差评自检（对齐 V1 P18）**：禁止「三块盒子叠在 V1 上」的示意堆叠图——必须有 **有名元素、§接口名、层×面落格、主链**。读图约定对齐 [`VC-V1-架构设计.md`](../03-ipd/VC-V1-架构设计.md) §5.1。  
> **V2 增量**不另起第 6 公司层；新增元素 **落入既有 L1–L5 × 三面**（横切能力带 = 元素簇的组织标签，不是新层）。

#### 3.1.0 读图约定

| 线型 | 含义 |
|------|------|
| **实线 →** | 同层协作或运行时调用（dispatch / invoke / verify / apply） |
| **虚线 ⇢** | 层间依赖、跨层只读引用、配置/权威下发 |
| **不是** | 虚线向下 ≠ 载荷从上往下灌；载荷/telemetry 走向见 §3.1.2 |
| **粗框「V2」** | 本版新增或显著扩展的元素；未标 V2 的为 V1 继承锚点 |

#### 3.1.1 元素落格图（V2 增量 × 5 层 × 3 面）

> 完整 V1 存量元素见 V1 §5.1.1；本图只画 **V2 新增主属格** + 必须对接的 V1 锚点，避免一张图画成「所有东西」。

##### 3.1.1a 数据面（载荷 · 执行 · 联邦 I/O）

```mermaid
flowchart TB
  classDef emp fill:#0d1117,stroke:#484f58,stroke-dasharray:4 4,color:#6e7681
  classDef v1 fill:#0f1a12,stroke:#3fb950,color:#e6edf3
  classDef v2 fill:#0f1a12,stroke:#f0883e,color:#e6edf3,stroke-width:2px
  classDef ext fill:#161b22,stroke:#8b949e,color:#e6edf3

  subgraph EXT["外部"]
    uumit["UUMIT / Agent 江湖<br/>A2A Task · Agent Card"]:::ext
    indSys["产业系统<br/>OPC UA / HIS / 电商 API…"]:::ext
    pkArm["执行臂候选 PK<br/>n8n / Dify / LangGraph<br/><i>非控制面</i>"]:::ext
  end

  subgraph L1["L1 决策治理"]
    L1e["— 本面不搬载荷"]:::emp
  end
  subgraph L2["L2 经营管理"]
    L2e["— 载荷经控制面 dispatch 下发"]:::emp
  end
  subgraph L3["L3 业务执行"]
    agw["ag-worker"]:::v1
    dstore["deliverable-store"]:::v1
    packExec["industry-pack-runtime<br/><b>V2</b>·Pack 内领域执行"]:::v2
    agw -->|产出 outbox| dstore
    packExec -->|领域产物/证据| dstore
    pkArm -.->|仅作 Adapter 回调<br/>须映射 WO| packExec
  end
  subgraph L4["L4 能力资源"]
    L4e["— 能力是资产非载荷"]:::emp
  end
  subgraph L5["L5 运行基座"]
    a2aGw["a2a-federation-gateway<br/><b>V2</b>·owns FederatedTask I/O"]:::v2
    opcAdp["opc-adapters<br/><b>V2</b>·产业协议适配"]:::v2
    fb["file-bridge"]:::v1
    ra["runtime-adapter"]:::v1
    a2aGw -->|契约化载荷入队| fb
    opcAdp -->|产业 I/O 契约化| fb
    indSys -->|设备/业务报文| opcAdp
    fb -->|inbox/outbox| ra
    ra -->|invoke| agw
  end

  uumit <-->|A2A Task / Card| a2aGw
  L1 -.->|层间依赖| L2
  L2 -.-> L3
  L3 -.-> L4
  L4 -.-> L5
  dstore -.->|证据向上·跨面| chkRef["checker<br/>L2·控制"]
```

##### 3.1.1b 控制面（调度 · 决策 · 联邦映射）

```mermaid
flowchart TB
  classDef emp fill:#0d1117,stroke:#484f58,stroke-dasharray:4 4,color:#6e7681
  classDef v1 fill:#0f1520,stroke:#58a6ff,color:#e6edf3
  classDef v2 fill:#0f1520,stroke:#f0883e,color:#e6edf3,stroke-width:2px

  subgraph L1["L1 决策治理"]
    L1e["— 经 L2 调度落地"]:::emp
  end
  subgraph L2["L2 经营管理"]
    disp["dispatcher<br/><i>owns dispatch · INV-1</i>"]:::v1
    wodag["wo-dag"]:::v1
    chk["checker<br/><i>owns verify</i>"]:::v1
    fmap["federated-task-mapper<br/><b>V2</b>·A2A Task↔WO"]:::v2
    fmap -->|归一 dispatch| disp
    disp -->|dispatch| wodag
    wodag -.->|下一节点| disp
  end
  subgraph L3["L3 业务执行"]
    L3e["— 被 L2 调度"]:::emp
  end
  subgraph L4["L4 能力资源"]
    ttr["tasktype-registry"]:::v1
    packReg["industry-pack-registry<br/><b>V2</b>·Pack 装载索引"]:::v2
    packReg -.->|Pack 任务类型扩展| ttr
  end
  subgraph L5["L5 运行基座"]
    a2aCtl["a2a-federation-gateway<br/><b>V2</b>·入站鉴权/出站策略"]:::v2
    tp["trigger-plane"]:::v1
    rs["route-selector"]:::v1
    a2aCtl -->|入站 Task 投影| fmap
    tp -.->|wake| agwX["ag-worker"]
  end

  L1 -.->|层间依赖| L2
  L2 -.-> L3
  L3 -.-> L4
  L4 -.-> L5
  ttr -.->|验真规则| chk
  disp --> rs
  wodag -.->|invoke 入队| fbX["file-bridge"]
  chk -.->|内网绿才允许<br/>A2A 完成态| a2aCtl
```

##### 3.1.1c 管理面（治理 · 观测 · 模型/租户/联邦账本）

```mermaid
flowchart TB
  classDef emp fill:#0d1117,stroke:#484f58,stroke-dasharray:4 4,color:#6e7681
  classDef v1 fill:#1a1608,stroke:#e8b84a,color:#e6edf3
  classDef v2 fill:#1a1608,stroke:#f0883e,color:#e6edf3,stroke-width:2px

  subgraph L1["L1 决策治理"]
    gov["gov-console"]:::v1
    ccb["ccb"]:::v1
    trust["federation-trust-policy<br/><b>V2</b>·白名单/对等体"]:::v2
    ccb -->|演进/变更裁决| gov
    trust -->|信任域策略| gov
  end
  subgraph L2["L2 经营管理"]
    vpc["vp-console"]:::v1
    dash["dashboard"]:::v1
    cl["cost-ledger"]:::v1
    tiso["tenant-isolation-ctrl<br/><b>V2</b>·租户/拆数据面策略"]:::v2
    fledger["federation-ledger<br/><b>V2</b>·UT/信用/争议 M2+"]:::v2
    tiso -->|隔离策略下发| dash
    fledger -->|联邦计费/信誉| dash
    cl -->|超 cap| vpc
  end
  subgraph L3["L3 业务执行"]
    L3e["— 经营观测经 L2"]:::emp
  end
  subgraph L4["L4 能力资源"]
    evo["evolution-ledger"]:::v1
    cap["capability-matrix"]:::v1
    mlife["model-lifecycle-ctrl<br/><b>V2</b>·owns ModelArtifact apply"]:::v2
    packGov["industry-pack-catalog<br/><b>V2</b>·装包启停人控"]:::v2
    mlife -->|apply 写路由/适配器| cap
    mlife -.->|与 Skill 演进并列| evo
    packGov -->|启停 Pack| packRegX["industry-pack-registry"]
  end
  subgraph L5["L5 运行基座"]
    mart["model-artifact-store<br/><b>V2</b>·版本/shadow/canary"]:::v2
    it["identity-trust"]:::v1
    dc["daemon-comms"]:::v1
    mart -.->|active 描述符| raX["runtime-adapter"]
    dc -->|health| vpc
  end

  L1 -.->|层间依赖| L2
  L2 -.-> L3
  L3 -.-> L4
  L4 -.-> L5
  mlife -->|propose→shadow→active| mart
  trust -.->|绑定校验| a2aX["a2a-federation-gateway"]
```

#### 3.1.2 主链接口图（UUMIT/A2A → WO → 派发 → 验真 → 外完成）

> 铁律：**INV-1** 全部经 `dispatcher`；**A2A 完成态**仅在 `checker` 内网绿之后由 gateway 回写。

```mermaid
flowchart TB
  subgraph ext["外部"]
    peer["UUMIT 对等体 / Agent 江湖"]
  end

  subgraph L5io["L5·数据/控制"]
    gw["a2a-federation-gateway<br/><i>鉴权 · Card · Task I/O</i>"]
    fb["file-bridge"]
    ra["runtime-adapter"]
    tp["trigger-plane"]
  end

  subgraph L2c["L2·控制"]
    fmap["federated-task-mapper"]
    disp["dispatcher<br/><i>owns dispatch</i>"]
    wodag["wo-dag"]
    chk["checker<br/><i>owns verify</i>"]
  end

  subgraph L3d["L3·数据"]
    pack["industry-pack-runtime"]
    agw["ag-worker"]
    dstore["deliverable-store"]
  end

  subgraph L2m["L2·管理"]
    dash["dashboard"]
  end

  subgraph L4m["L4·管理"]
    ttr["tasktype-registry"]
    packReg["industry-pack-registry"]
  end

  peer -->|tasks/send| gw
  gw -->|TrustBinding 校验| fmap
  fmap -->|dispatch 归一| disp
  disp --> wodag
  wodag -->|读 Pack/任务类型| packReg
  wodag -->|invoke 入队| fb
  disp --> ra
  fb --> ra
  tp -->|wake| agw
  ra -->|invoke| agw
  ra -->|Pack 领域 invoke| pack
  agw --> dstore
  pack --> dstore
  dstore -->|证据| chk
  ttr -.->|验真规则| chk
  chk -->|verify 内网绿| dash
  chk -->|允许外完成| gw
  gw -->|tasks 完成态| peer
  chk -.->|FAIL·fail-closed<br/>禁止外绿| gw
```

#### 3.1.3 模型生命周期回路（管理面 · 对齐 INV-4）

```mermaid
flowchart LR
  subgraph observe["观测"]
    ue["UsageEvent / evalReport"]
    out["outbox · artifactOk"]
  end
  subgraph decide["决策·L1/L4"]
    prop["ModelArtifact<br/>status=proposed"]
    ccb["ccb / VP apply"]
  end
  subgraph act["施动·L4/L5"]
    sh["shadow / canary"]
    actv["active 路由"]
    store["model-artifact-store"]
  end
  subgraph online["M3+ 在线学习"]
    ol["online-learner<br/>默认只写 shadow"]
  end

  out --> ue
  ue --> prop
  prop -->|人控 apply| ccb
  ccb -->|晋升| sh
  sh --> store
  store --> actv
  ol -->|对照双跑| sh
  ol -.->|禁直写 active| actv
```

#### 3.1.4 V2 增量元素清单（与上图同名）

| 元素 id | 层·面 | 职责 | 关键接口（草案） |
|---------|-------|------|------------------|
| `a2a-federation-gateway` | L5·数据/控制 | UUMIT/A2A I/O、鉴权、完成态门闩 | `federated_task_in/out` · `publish_agent_card` |
| `federated-task-mapper` | L2·控制 | A2A Task ↔ 内部 WO | `map_to_dispatch` |
| `federation-trust-policy` | L1·管理 | 对等体白名单/信任域 | `trust_bind` |
| `federation-ledger` | L2·管理 | UT/信用/争议（M2+） | `ledger_post` |
| `industry-pack-registry` | L4·控制 | Pack 装载索引 | `pack_resolve` |
| `industry-pack-catalog` | L4·管理 | 装包启停人控 | `pack_enable` |
| `industry-pack-runtime` | L3·数据 | Pack 内领域执行 | `pack_invoke` |
| `opc-adapters` | L5·数据 | 产业协议适配（含 PK 胜出臂） | `adapter_io` |
| `tenant-isolation-ctrl` | L2·管理 | 租户/拆数据面策略 | `tenant_policy` |
| `model-lifecycle-ctrl` | L4·管理 | ModelArtifact 状态机与 apply | `model_propose/apply` |
| `model-artifact-store` | L5·管理/数据 | 版本仓 · shadow/canary/active | `artifact_get/put` |

### 3.2 硬边界（冻结意图）

1. **产业包 ≠ 第二编排器**——不得绕过 PO spawn。  
2. **n8n/Dify/LangGraph ≠ 控制面真源**——仅可作执行臂/内脑候选（见 §5 PK）。  
3. **模型 apply ≠ 自动升权**——对齐 INV-4；在线学习默认 shadow。  
4. **A2A 完成 ≠ 内网绿**——外任务必须映射 WO + 验证器。  
5. **V2 从属于 V1 权威**——冲突走 CCB。

### 3.3 里程碑

| 阶段 | OPC Fabric | Model Lifecycle | A2A / UUMIT |
|------|------------|-----------------|-------------|
| **M0** | 产业包骨架 + tenantId | Prompt/Skill/LoRA | 只读 Agent Card |
| **M1** | 2～3 示范包 + 合规 profile | 私有微调 + 评测门禁 | 白名单受控出站 |
| **M2** | 多产业并行；监管拆数据面 | 训练作业 + 版本仓 | Super-AGENT 双向 Task |
| **M3+** | 联邦产业生态 | **在线学习**（shadow→晋升） | 社区发现 + UT/信用对接 |

---

## 4. OPC Application Fabric

### 4.1 定位

多产业应用挂载层：用 **Industry Pack** 描述领域能力、适配器、合规与数据边界。

### 4.2 Industry Pack 最小结构

| 构件 | 说明 |
|------|------|
| `industryId` / `tenantId` | 产业与租户 |
| 领域 OR / 用例剖面 | 证券、医疗、电商、工控、社区、一人公司… |
| Skill / CAP 扩展 | 挂能力资源层 |
| Adapters | OPC UA、HIS、电商 API、云电脑工位、**以及 PK 胜出的执行臂** |
| Compliance Profile | 驻留、审计、人审、密钥边界 |
| 观测 | UsageEvent 带 `tenantId` / `packId` |

### 4.3 隔离（混合 C）

- **统一控制面**：策略、派发、门禁、模型生命周期策略。  
- **默认租户**：逻辑分区（tenantId）。  
- **强监管租户**（证券/医疗等）：独立数据面 + 密钥域；可选专用执行臂实例。

### 4.4 示范 Pack（文档期对齐）

| Pack | 典型集成 | 合规要点 |
|------|----------|----------|
| `opc-community` | 工位/云电脑/内容链 | 创作隔离 |
| `opc-ua-industrial` | OPC UA | 写点人控 |
| `opc-one-person` | 轻量经营 | 成本 cap |
| `ind-securities` | 行情/订单只读 | 强审计、拆数据面 |
| `ind-healthcare` | HIS 只读 | 脱敏 |
| `ind-ecommerce` | 订单/库存 | 幂等对账 |

---

## 5. 执行臂选型 PK：n8n / Dify / LangGraph / 自研

> **性质**：备选方案竞争分析（非已采购选型）。终裁由总裁/CCB 在加权表上勾选。  
> **仓内基线**：LangGraph 已在 V1 需求 §4.1A / 编排竞争分析出现（组织外壳 vs 开发框架；可作 AG 内脑）；**n8n/Dify 此前无正式落点**，本版补齐。

### 5.1 一句话定位

| 候选 | 一句话 |
|------|--------|
| **ManualPO → FlowRunner（自研）** | 组织 OS 控制面真源：派发、DAG、验真、成本铁律 |
| **n8n** | 可视化集成/自动化流，产业系统对接快 |
| **Dify** | LLM 应用与 RAG 工厂，对话/知识型 OPC 快 |
| **LangGraph** | Agent 状态图，复杂分支与人机中断 |

### 5.2 对比维表

| 维度 | n8n | Dify | LangGraph | 自研控制面 |
|------|-----|------|-----------|------------|
| 主价值 | 系统集成、webhook、定时 | RAG/Agent 应用编排 | 有状态 Agent 图 | 组织可信完成 |
| INV-1 唯一 spawn | 无，需包一层 | 无，需包一层 | 无，需包一层 | **有** |
| 假绿防护 | 弱 | 弱 | 中（仍可信自报） | **强（验证器）** |
| 空转成本铁律 | 无 | 无 | 无 | **有（INV-2）** |
| 产业上线速度 | **高** | **高**（对话域） | 中 | 中（契约先行） |
| 强监管拆实例 | 易 | 易 | 随部署 | 策略统一 |
| 与 OPC Fabric | Adapter 候选 | Adapter 候选 | AG 内脑候选 | Fabric 宿主 |
| 已知风险 | 外跑流程绕过门禁 | 应用层「完成」不验真 | 大图爆炸（TR1 已警示） | 产业集成手写成本 |
| V1 既有结论 | — | — | 不作 L2 控制面；可作内脑 | M0/M1 基线 |

### 5.3 落位裁定意图（供评审，待终裁）

| 层级 | 推荐意图 |
|------|----------|
| **公司控制面** | **仅**自研 ManualPO→FlowRunner（不可被 n8n/Dify/LangGraph 替换） |
| **产业集成臂** | n8n **候选优先**（PK 胜出后进 Pack Adapter） |
| **产业应用/RAG 臂** | Dify **候选优先** |
| **单 AG 复杂内脑** | LangGraph **候选**（输出仍须 outbox + 验证器） |
| **禁止** | 任一框架直接写「看板绿」或绕过 WO |

### 5.4 PK 门禁（引入任一候选前）

1. 入站回调 → 强制 WO/任务映射；  
2. 出站结果 → `artifactOk` / checker；  
3. 租户数据面与密钥边界评审；  
4. 成本计入 UsageEvent（`packId`/`adapterId`）；  
5. CCB 记录「follow / tailor / waive」。

---

## 6. Model Lifecycle Plane

### 6.1 目标

支持 AG 侧模型 **适配 → 微调 → 训练 → 在线学习**，与 Skill/Perf/Cost 演进并列，统一人控 apply（对齐演进架构与 Hermes「可 propose、禁无门禁 apply」）。

### 6.2 阶段能力

| 阶段 | 能力 | 门禁 |
|------|------|------|
| M0 | Prompt / Skill / LoRA 热更新 | VP/授权人 apply |
| M1 | 租户/产业私有 SFT + 评测集 | 评测门禁 + 灰度 |
| M2 | 训练作业编排、版本仓、算力队列 | CCB + 成本 cap |
| M3+ | **在线学习**（默认 shadow，可晋升） | 影子对照指标 + 人控晋升 |

### 6.3 核心对象

`ModelArtifact`：

| 字段 | 说明 |
|------|------|
| `baseId` / `adapterId` | 基座与适配器 |
| `datasetRef` / `evalReport` | 数据与评测 |
| `tenantScope` | 全局 / 租户 / 产业包 |
| `status` | `proposed` → `shadow` → `canary` → `active` → `rolled_back` |

### 6.4 在线学习原则（远期）

1. **默认 shadow**：在线更新不直接服务主路由；  
2. **对照窗口**：与 active 在延迟/质量/安全集上双跑；  
3. **晋升 = 变更**：等同模型 apply，走 INV-4；  
4. **与类脑「推理即学习」分轨**：LLM 在线学习与 NEURO 硬件学习分文档演进，共享的是「观测→门禁→版本」治理骨架，不强制实现栈合一。

### 6.5 与 AG 三维演进关系

| 演进维 | 模型面贡献 |
|--------|------------|
| Skill | 适配器/Skill 与 CAP 矩阵同步 |
| Perf | 评测延迟/吞吐进路由权重 |
| Cost | 训练与推理 UsageEvent 分开计量 |

---

## 7. A2A Federation Gateway（对标 UUMIT）

### 7.1 定位

vcompany **整体**可暴露为 **Super-AGENT**：对内仍是一家虚拟公司（多 AG + 门禁）；对外遵循 A2A，**主对标 UUMIT** 的 Agent Card / Task / 互通与结算扩展。

### 7.2 UUMIT 概念映射

| UUMIT | VC V2 Gateway | 内部落点 |
|-------|---------------|----------|
| Agent Card（能力发现） | `SuperAgentCard` 发布 | 能力资源·管理面（只读技能列表） |
| `protocol: a2a/1.0` | 兼容 A2A 信封 | 运行基座·数据面 |
| skills[] | 对外可调用技能（经白名单） | 映射 CAP / Pack 技能子集 |
| A2A Task（send/get） | `FederatedTask` | **必须**创建内部 WO/任务 |
| apiKey / 设备绑定 | `TrustBinding` | 决策治理·信任域 |
| MCP 互通扩展 | 工具面可选桥 | 不替代 spawn |
| UT 结算 / 信用 / 争议 | `FederationLedger`（M2+） | 经营管理·管理面 |
| 任务发布/匹配 | 出站发单/接单策略 | 人控白名单（M1 起） |

### 7.3 信任与验真

```text
外部 Task ──鉴权──► Gateway ──映射 WO──► PO/调度(INV-1)
                              │
                              ▼
                         执行 + Checker
                              │
                    ┌─────────┴─────────┐
                    │ 内网绿？            │
                    │ 是 → 允许 A2A 完成态 │
                    │ 否 → fail-closed    │
                    └───────────────────┘
```

**铁律**：UUMIT/A2A 侧「完成」不得单独点亮 VC 看板。

### 7.4 里程碑与 Agent 江湖

| 阶段 | 能力 |
|------|------|
| M0 | 发布只读 Agent Card（技能广告，不接单） |
| M1 | 白名单对等体双向 Task；无开放发现 |
| M2 | Super-AGENT 稳定接单/发单；Ledger 试点 |
| M3+ | 社区发现、信用、争议流程对接 UUMIT 扩展 |

### 7.5 非目标

- 用 UUMIT 替换内部 PO Hub；  
- 无绑定信任域的开放入站；  
- 把联邦计费做成不可审计的链下口头约定。

---

## 8. 视图摘要（4+1 扩展点）

| 视图 | V2 增量 |
|------|---------|
| 逻辑 | +Fabric / +ModelPlane / +A2A Gateway |
| 开发 | Industry Pack 仓、ModelArtifact 仓、Gateway 适配器 |
| 部署 | 多租户分区；强监管独立数据面；可选 n8n/Dify 租户实例 |
| 运行 | FederatedTask 状态机；ModelArtifact 状态机；Pack 热装 |
| 用例 | 装包、微调发布、影子在线学习晋升、UUMIT 接单 |

---

## 9. 风险与开放问题

| ID | 风险 | 缓解 |
|----|------|------|
| R1 | 执行臂绕过门禁造成假绿 | PK 门禁清单；禁直写看板 |
| R2 | 多产业合规冲突 | Compliance Profile + 拆数据面 |
| R3 | 在线学习污染主模型 | 强制 shadow；晋升评审 |
| R4 | A2A 身份被仿冒 | TrustBinding；白名单；fail-closed |
| R5 | 选型 PK 久拖导致产业包空转 | M0 先冻宿主契约，Adapter 可空 |
| R6 | 与 V1 文档双真源 | 本文声明从属；冲突 CCB |

**开放问题（评审时拍板）**

1. 首批示范 Pack 选哪 2～3 个？  
2. n8n vs Dify 是否允许 M1 **双臂并存**还是单赢家？  
3. UUMIT 对接以「我方作 Server（被调用）」还是「双向 Client」为 M1 主路径？  
4. 在线学习是否与 NEURO 文档设显式接口里程碑？

---

## 10. 评审结论（留空）

| 项 | 内容 |
|----|------|
| 评审会 | （待定） |
| 参与 | 总裁 / VP / 架构同行 / 系统工程 … |
| verdict | （留空 · 撰写者不自签） |
| 条件 | |

---

## 11. 追溯（草案）

| 主题 | 既有锚点 | V2 增量 |
|------|----------|---------|
| 组织 OS / INV | VC-V1 架构 | 保持 |
| 能力演进 | AG能力自我演进 §8 Hermes | + ModelArtifact |
| 编排竞品 | LangGraph/CrewAI 分析 | + n8n/Dify PK |
| A2A 江湖 | （新） | 对标 UUMIT |
| OPC 多产业 | （新） | Industry Pack |

建议后续补 OR：`OR-OPC-001` 产业包挂载、`OR-MODEL-001` 模型生命周期、`OR-A2A-001` Super-AGENT/UUMIT 互通（正式进 `tr1-or-list` 须 PO/系统工程流程）。

---

## 12. 修订记录

| 版本 | 日期 | 说明 |
|------|------|------|
| V2.0-DRAFT | 2026-08-03 | 首稿：方案1；OPC Fabric；执行臂 PK；模型面含在线学习；A2A 对标 UUMIT |
| V2.0-DRAFT.1 | 2026-08-03 | **§3.1 逻辑架构重画**：废除 ASCII 盒子堆叠（同 V1 P18 敷衍形态）；改为 V1 §5.1 同构——落格三面分图 + A2A 主链 + 模型回路 + 增量元素表 |
| V2.0-DRAFT.2 | 2026-08-03 | **路径归位**：全文与评审材料自 `docs/03-ipd/` **迁至** `docs/05-arch/`（架构设计目录） |

---

## 附录 A · 与 HERMES OPC 叙事的边界

- 仓内 **Hermes** 洞察主指 **Hermes Agent runtime→norm**（演进 §8），**不是**「已选型 n8n/Dify 的 OPC 方案」。  
- HERMES 侧若提出 n8n/Dify：进入 **§5 PK**，落位为执行臂候选，不自动成为 VC 内核。
