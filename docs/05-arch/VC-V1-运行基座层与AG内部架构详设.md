> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# 运行基座层与 AG 内部架构 · 详设

> **定位**：本文是《虚拟公司 v1 · 架构设计说明书》（`docs/03-ipd/VC-V1-架构设计.md`）**运行基座层（L5）的下钻详设**，从属主文档；主文档为公司级架构权威。本文展开"最底层基座内部如何运转 + 单个 AG 员工内部如何执行 + 第三方/开源技术选型对 AG 内部架构的影响"，并以 **§2「L5 抽象边界与受控泄漏管理」为核心章节**。
> **状态**：`awaiting_review`（verdict 留空，撰写∥签批分离）。
> **不重复**：公司级 5 层 × 3 面、不变量、OR 追溯见主文档；本文不另起公司层次。

---

## 1. 范围与边界

| 项 | 内容 |
|----|------|
| In | **L5 抽象边界与泄漏管理（§2，核心）**；L5 内部子系统（§3）；单个 AG 员工内部子架构（§4）；跨机/外网协作基座（§5）；第三方/开源技术选型对 AG 内部架构的影响 + 是否戳穿 L5 边界（§6）；对上接口（§7） |
| Out | 公司级层次与三面（主文档 §3）；具体代码实现（TR2/开发工单）；词典同步（陈方柱按主文档 §11 diff 处理） |

**关键澄清（承接主文档 §1.3 澄清 A）**：单个 AG 员工内部的"认知/自主协调/通信/基座"是**员工级子架构**，不是公司层次。公司架构只通过 **L5 的窄接口（§2.3）** 与 AG 交互。

---

## 2. L5 抽象边界与受控泄漏管理（**核心章节**）

> 总裁提出的核心架构风险：理想分层里 L5 应只对上暴露**一个窄接口**（"给任务+人格→还结果"），把 OpenClaw/IDE/桥/跨机/MCP/各供应商复杂度全封死层内。但现实是 **L5 的技术约束封不死，被迫向上长出大量内部接口**——一旦如此，上层被实现细节污染、"换 L5 实现不影响上层"破产、分层退化成假分层。本章先把这个风险想透，再展开内部设计。

### 2.1 理想 vs 现实：为什么 L5 做不成完美黑盒

理想：L5 = 完美黑盒，上层只说"做这个任务"，不知道底下是 IDE 还是 headless、本机还是跨机、用不用 MCP。

现实（**已在发生的泄漏证据，必须正视，不假装黑盒**）：

| 泄漏证据 | 为什么封不死 | 已经污染到哪 |
|----------|--------------|--------------|
| `opus 仅 IDE GUI / headless 仅 grok-kimi-composer` | 供应商硬约束 + opus 唤醒依赖 IDE 生命周期（主文档 DEBT-01） | 控制面**已不得不知道**"deep 走 IDE、routine 走 headless" |
| 跨机重连/超时/不可达 | 网络物理现实，远程节点可能宕 | 上层须能处理"任务可能远程失败"这一结果 |
| MCP/各供应商接口同步异步语义异构 | 第三方协议不统一 | 调用语义差异可能逼出差异化接口 |
| session 上下文预算何时轮换 | 依赖运行时上报 contextTokens | 控制面需知道"何时该换 session" |

**结论**：TR1 给不出"L5 完美自闭环"的答案。**正确的工程应对不是假装能封死，而是把"封不死的部分"用一套受控机制显式管理**——这就是 §2.2–§2.5。

### 2.2 架构对策：窄接口 + 能力描述符（capability descriptor）模式

借鉴 **JDBC / POSIX / 设备驱动模型**：异构实现（不同数据库/文件系统/设备），对上是**一套窄接口 + 一份能力位（capability bits）**；调用方**按能力编程，不按实现编程**。

L5 对上同理：
- **一个执行动词** `invoke(task, persona, profile?) → outboxRef`：上层让 L5 干活的**唯一**入口（异步入队，结果走 outbox）。
- **一份能力描述符** `capabilities() → descriptor`：L5 声明"我有哪些运行时、各自什么约束/上限/成本/语义"，是**一份数据文档**（真源 `data/runtime-capabilities.json`），**不是一组方法**。
- **新约束 = 给描述符加字段，不是给 L5 加接口**。例如"opus 仅 IDE"不是新接口，而是描述符里 `profile.deep.opus.onlyVia = "ide-gui"` 一个字段；"某 MCP 仅同步"是 `channel.mcp-x.mode = "sync"` 一个字段。
- 上层（控制面的路由选择器）是**泛型能力匹配器**："给定任务的能力需求，找一个 capabilities 满足它的 profile" —— 而**不是**硬编码 `if deep then IDE`。

这把泄漏从**代码污染**降级为**数据声明**：约束变了改一份描述符，上层匹配逻辑不动。

### 2.3 L5 对上接口白名单（4 个）+ 接口数护栏（抽象泄漏度量红线）

> 直接回应总裁"L5 长出很多内部接口"的担忧：把"L5 对上暴露的接口数"当作**抽象泄漏度量**，设白名单红线。

**L5 → 上层 允许暴露的接口白名单（仅 4 个）**：

| # | 接口（名称｜id） | 性质 | 说明 |
|---|------------------|------|------|
| 1 | 派发执行｜`invoke` | 写(异步入队) | `invoke(task, persona, profile?)→outboxRef`；唯一执行动词 |
| 2 | 能力描述符｜`capabilities` | 读 | `capabilities()→descriptor`；声明运行时/约束/上限/成本/语义 |
| 3 | 回执回传｜`outbox` | 读/事件 | `outbox(taskId)→evidence`；幂等，完成证据 |
| 4 | 基座健康｜`health` | 读 | `health()→status`；可用性/降级信号（供观测） |

> 注：唤醒（trigger）是 **L5 内部** 机制（L5 据队列自唤醒），**不对上暴露**；上层只 `invoke` 入队，不调 wake——这是把"唤醒复杂度"封死在层内的关键，也是白名单只有 4 个的原因。

**接口数护栏（红线）**：
- **默认答案**：当"L5 需要告诉上层一件新事"时，**先加能力描述符字段，不加接口**。
- **红线**：任何新增第 5 个 L5→上接口的提案 = **抽象泄漏告警**，须经架构评审（CCB），并论证"为何不能改为描述符字段"。
- **机判**：统计 L5 模块对上 public 入口数 ≤ 白名单（4）；超出即 gate 告警（建议纳入 `contract_gate` 或新增 `l5-interface-guard`）。

### 2.4 能力描述符 schema（字段示例，真源 `data/runtime-capabilities.json`）

```jsonc
{
  "profiles": {
    "deep":    { "model": "opus", "onlyVia": "ide-gui", "wake": "ide-lifecycle",
                 "costModel": "subscription", "concurrency": 1, "leakRef": "L5-LEAK-1" },
    "routine": { "models": ["grok","kimi","composer"], "via": "headless",
                 "opus": false, "costModel": "metered-or-near-free", "concurrency": "n" }
  },
  "session": { "contextWindow": "<runtime-reported>", "refreshThresholdPct": "<config>" },
  "crosshost": { "nodes": ["<node-ids>"], "reachability": "best-effort",
                 "timeoutPolicy": "<config>", "trustDomain": "semi", "leakRef": "L5-LEAK-2" },
  "mcp": { "servers": [ { "id": "...", "mode": "sync|async", "perms": ["..."], "leakRef": "L5-LEAK-3" } ] },
  "limits": { "maxAttempts": "<config>" },
  "leaks": [ "L5-LEAK-1", "L5-LEAK-2", "L5-LEAK-3", "L5-LEAK-4" ]
}
```

要点：所有"封不死的约束"集中在描述符里以**字段 + leakRef** 表达；上层读字段做决策，绝不在上层代码内联这些约束。数值（阈值/上限/节点）一律 `<config>`/引真源，不内联原型数字。

### 2.5 受控泄漏登记（诚实标注，不散落成裸接口、不假装不存在）

| 泄漏 ID | 受控泄漏项 | 描述符承载字段 | 为什么封不死 | 受控方式（不变成裸接口） |
|---------|-----------|----------------|--------------|--------------------------|
| **L5-LEAK-1** | opus 仅 IDE-GUI 可达；deep 唤醒依赖 IDE 生命周期 | `profiles.deep.onlyVia/wake` | 供应商硬约束 + 唤醒信任根（DEBT-01） | 控制面读 `onlyVia` 做能力匹配选 profile，不硬编码"deep→IDE" |
| **L5-LEAK-2** | 跨机不可达/超时是上层可观测现实 | `crosshost.reachability/timeoutPolicy` | 网络物理现实 | 失败经 outbox 以 E3 fail-closed 返回，不新增"跨机状态查询接口" |
| **L5-LEAK-3** | MCP/供应商接口同步异步语义异构 | `mcp.servers[].mode` | 第三方协议不统一 | 适配器尽量归一；剩余差异以描述符字段暴露，不逐供应商开接口 |
| **L5-LEAK-4** | session 轮换时机依赖运行时上报 contextTokens | `session.contextWindow/refreshThresholdPct` | 依赖运行时遥测可得性 | 会话预算管理器读字段判断，描述符缺该字段时降级为保守策略 |

> 这些是**诚实承认封不死**的项。它们存在于描述符（数据），不存在于接口（代码）；上层"知道"它们，但通过读字段"知道"，而非通过调专用接口"知道"。这就是"受控泄漏" vs "失控泄漏"的分界。

### 2.6 "按能力编程不按实现编程"示例（泄漏被收敛的证据）

**反例（失控泄漏，本架构禁止）**：控制面里写 `if task.type=="deep_review": route="cursor-ide"`。→ opus-only-IDE 这个 L5 约束硬编码进了上层；明天 opus 可 headless 了要改上层代码。

**正例（受控，本架构采用）**：
1. 控制面路由选择器读 `capabilities()`。
2. 任务声明能力需求：`requires={model:opus}`。
3. 选择器泛型匹配：找 `profiles` 中满足 `model==opus` 的项 → 命中 `deep`（其 `onlyVia=ide-gui`）。
4. 据此走 IDE 通道——**但这是匹配结果，不是硬编码**。
5. 明天 opus 可 headless：只改 `data/runtime-capabilities.json` 一个字段（`routine.opus=true`），上层匹配逻辑零改动。

→ 泄漏从"代码里的 if"变成"数据里的字段"，"换 L5 实现不影响上层"得以保住。

### 2.7 架构债与开放问题（不埋着假装解决）

- **DEBT-L5-1 L5 非完美自闭环**：TR1 **不**声称 L5 是完美黑盒；以"窄接口 + 能力描述符 + 受控泄漏登记 + 接口白名单护栏"显式管理。残余风险：描述符自身可能随运行时/ MCP/跨机增多而**字段膨胀（schema churn）**——这是比"接口膨胀"更轻、但仍需跟踪的软泄漏。度量：描述符字段数与 leak 数随版本趋势。
- **开放问题 1**：哪些约束未来仍可能从"描述符字段"恶化为"逼出新接口"？（如某 MCP 需要回调/流式，单靠 invoke+outbox 表达不了时。）——需在每次新增运行时/工具时按 §2.3 护栏评审。
- **开放问题 2**：能力描述符的"上层可理解性"——上层泛型匹配器能否覆盖所有能力维度，还是某些能力终究需要上层特判？特判即泄漏，须登记。
- **开放问题 3**：接口白名单（4）是否够用须经评审；若评审认为某能力确实表达不了，宁可显式加第 5 个接口并登记，也不要让上层绕过描述符偷偷依赖实现。

---

## 3. 运行基座层（L5）内部结构（窄边界之内）

> 以下子系统全部封装在 §2.3 的 4 个窄接口之内；上层看不到它们，只看到 invoke/capabilities/outbox/health。

```mermaid
flowchart TB
  classDef narrow fill:#1a1608,stroke:#e8b84a,color:#e8b84a,font-weight:bold
  classDef ctl fill:#0f1520,stroke:#58a6ff,color:#e6edf3
  classDef dat fill:#0f1a12,stroke:#3fb950,color:#e6edf3
  classDef mgt fill:#1a1508,stroke:#d29922,color:#e6edf3

  upper["L1–L4 公司层"]:::narrow
  narrow["对上 4 窄接口<br/>invoke · capabilities · outbox · health"]:::narrow

  subgraph L5["L5 层内子系统"]
    direction TB
    tp["trigger-plane<br/><i>控制·0-token 唤醒</i>"]:::ctl
    rs["route-selector<br/><i>控制·读描述符匹配</i>"]:::ctl
    ra["runtime-adapter<br/><i>数据·invoke 实现</i>"]:::dat
    fb["file-bridge<br/><i>数据·inbox/outbox 搬运</i>"]:::dat
    ch["cross-host-gateway<br/><i>数据·跨机投递</i>"]:::dat
    rp["runtime-providers<br/><i>数据·OpenClaw/IDE/headless</i>"]:::dat
    it["identity-trust<br/><i>管理·认证/信任域</i>"]:::mgt
    dc["daemon-comms<br/><i>管理·守护/health</i>"]:::mgt
    agi["ag-internal<br/><i>↓ §4 员工栈</i>"]:::mgt
  end

  upper <-->|invoke/capabilities/outbox/health| narrow
  narrow --> tp
  narrow --> ra
  tp --> fb
  rs --> ra
  ra --> rp
  fb --> ch
  ch --> it
  ra --> agi
  dc --> narrow
```

| 子系统（名称｜ID） | 面 | 职责 | 对上是否可见 |
|--------------------|----|------|--------------|
| 触发面（事件门控唤醒器）｜`trigger-plane` | 控制面 | 0-token 轮询，仅事件 emit 哨兵唤醒贵资源会话 | **否**（L5 内部自唤醒） |
| 路由选择器｜`route-selector` | 控制面 | 读能力描述符，按需求匹配 profile/通道 | 半（逻辑在上层控制面，依据来自描述符） |
| 运行时适配器｜`runtime-adapter` | 数据面 | `invoke` 统一调用，吸收模型/通道变化 | **是**（即 invoke 实现） |
| 文件桥与队列｜`file-bridge` | 数据面 | inbox/outbox/done/processing 搬运，幂等可恢复 | 半（outbox 可见，搬运内部不可见） |
| 跨机接入网关｜`cross-host-gateway` | 数据面 | 跨机/外网 AG 接入、远程投递与回执回传 | **否**（封在 invoke 之内，泄漏经描述符） |
| 身份与信任边界｜`identity-trust` | 管理面 | 接入身份认证、授权、信任域、传输安全 | **否**（封在层内） |
| 运行时与供应商｜`runtime-providers` | 数据面 | OpenClaw / Cursor IDE / headless / 供应商 API | **否**（经 adapter 隐藏） |
| 守护与通信原语｜`daemon-comms` | 管理面 | systemd 守护、进程托管、哨兵 stdout | **否**（仅 health 反映） |
| AG 内部子架构｜`ag-internal` | — | 单个员工内部执行栈（§4） | **否**（封在 AG 边界内） |

设计要点：唤醒与搬运分离（A3/A6）、路由与调用分离（A1）、跨机封在 invoke 之内（泄漏经描述符 L5-LEAK-2）——**所有内部复杂度都不超出 4 个窄接口**。

---

## 4. 单个 AG 员工内部子架构（员工级栈）

> `ag-internal` 展开。一个 AG 接到工单后内部如何完成，粗分四层（**员工级**，勿与公司 5 层混淆）：

```mermaid
flowchart TB
  classDef layer fill:#161b22,stroke:#d29922,color:#e6edf3
  classDef note fill:#0d1117,stroke:#484f58,color:#8b949e

  wo["工单 inbox<br/><i>公司 L2 派发</i>"]:::note
  out["outbox 回执<br/><i>公司 L3 验真</i>"]:::note

  subgraph AG["ag-internal · 单 AG 员工边界"]
    direction TB
    brain["认知/推理层「脑」<br/>IDE opus / headless<br/>需求·架构·开发·测试·QA"]:::layer
    cere["自主协调层「小脑」<br/>0-LLM 事件门控·限流·session 健康"]:::layer
    bridge["通信层「桥」<br/>file-bridge · cross-host-gateway<br/>in/out 幂等"]:::layer
    plat["基座/平台层<br/>OpenClaw · IDE · 供应商 · systemd"]:::layer
    brain --> cere --> bridge --> plat
  end

  wo --> brain
  plat --> out
  persona["人格前言 + runtime-profile<br/><i>人格 ∥ 运行时解耦</i>"]:::note
  persona -.-> brain
```

| 内部层 | 是什么 | 实现 | 对上契约 |
|--------|--------|------|----------|
| 认知/推理层（"脑"） | LLM 会话本体，做需求/架构/开发/测试/QA | IDE 常驻 opus / headless grok-kimi-composer | 加载人格前言→产出 outbox 内容 |
| 自主协调层（"小脑"） | 0-LLM 事件门控、唤醒、限流、休息窗、session 健康 | 触发面哨兵 + 会话预算管理器 | 仅事件唤醒、空闲 0-token、超阈值轮换 |
| 通信层（"桥"） | 接收工单 / 回写 outbox / 跨机传输 | 文件桥 + 跨机接入网关 | 工单(in)/outbox(out) 幂等可恢复 |
| 基座/平台层 | 会话所跑的运行时与供应商、进程托管 | OpenClaw / IDE / 供应商 / systemd | 可替换运行时（运行时画像选择） |

**人格 ∥ 运行时解耦**：同一人格可在 IDE-opus / headless-grok / 跨机节点执行（运行时画像决定），人格前言一致——这是认知层可替换、成本可优化的关键，也是 §2 能力描述符 `profiles` 的来源。

**信息隐藏**：员工内部四层封装在 AG 边界内；公司架构只依赖 工单/outbox/profile 契约（即 §2.3 窄接口经 AG 落地的形态），不依赖其内部分层。

---

## 5. 跨机 / 外网协作的基座设计

> 承接主文档用例"AG 跨机/跨主机协作"。历史教训：跨机连共享中间件（如另一台机器连 Redis）易超时、外网 Agent 协同需信任边界。本系统**不**依赖跨机共享中间件，以"基座网关 + 文件/消息契约 + 身份信任域"接入，且**整体封在 invoke 之内**（泄漏经描述符 L5-LEAK-2，不新增上层接口）。

| 关注点 | 设计 | 落到元素 / 泄漏 |
|--------|------|------------------|
| 跨机传输 | 远程节点不直连本机内部队列/中间件；经 `cross-host-gateway` 契约化消息投递，超时/断连按可靠性策略重试，失败 fail-closed 不伪造 | `cross-host-gateway`；L5-LEAK-2 |
| 外网接入通道 | 外网 Agent 经网关受控接入，只暴露最小接口（接任务/回执），不暴露内部真源写权限 | `cross-host-gateway` + `identity-trust` |
| 身份认证 | 接入方须可验证身份（凭证/签名），匿名/未认证一律拒（fail-closed，INV-5） | `identity-trust` |
| 信任边界 | 信任域分级：本机内信任 / 跨机半信任 / 外网最小信任；跨域 outbox 仍走完成校验器（防跨机假绿，INV-3） | `identity-trust` + 完成校验器（主文档 L2） |
| 单一派发不破 | 跨机 AG 仍只能被 PO 经调度门面派发（INV-1）；外网 Agent 入会仍由主持人按轮次派发（OR-MEETING-001） | 调度门面 / 会议主持编排器（主文档 L2） |
| 成本归因 | 跨机/外网执行 token 仍计 UsageEvent，按节点归因纳入 cap（INV-2） | 成本核算器（主文档 L2） |

**与"另一台机器连 Redis 超时"教训对照**：刻意**避免**远程节点直连本机有状态中间件；跨机一律走 `cross-host-gateway` 的契约化、可重试、可恢复消息，远程不可达即 fail-closed——从架构上消除"远程连共享中间件超时拖垮本地"的耦合。**且这一切对上层只表现为 invoke 的一个 profile + 描述符字段，不戳穿 L5 边界。**

---

## 6. 第三方 / 开源技术选型对 AG 内部架构的影响（含"是否戳穿 L5 抽象边界"）

> 每个组件评估四问：**落在 AG 内部哪一层 / 提供什么能力 / 约束与耦合风险 / 是否可替换**，并新增关键风险维度 **"是否戳穿 L5 抽象边界、逼 L5 向上暴露额外接口？"**

| 组件 | 落在 AG 内部层 | 提供能力 | 约束 / 耦合风险 | 可替换性 | **是否戳穿 L5 边界（关键）** |
|------|----------------|----------|-----------------|----------|------------------------------|
| **OpenClaw** | 基座/平台 + 通信层 | spawn/invoke 网关；会话编排；多运行时接入 | 商业 SaaS 强依赖；网关挂则 spawn 中断 | 中（经适配器隔离，换需重做 adapter） | **高风险**：其原生 session/agent id 等概念易上浮。**对策**：适配器归一为 `invoke`+描述符，OpenClaw 专有概念以 handle/描述符字段隐藏，不上浮为接口 |
| **Cursor IDE（opus 常驻会话）** | 认知/推理层 | opus 深度推理唯一可达入口 | opus 仅 IDE-GUI；依赖 IDE 生命周期（唤醒信任根弱） | 低（opus 路径受硬约束） | **已泄漏**（L5-LEAK-1）：以描述符 `profiles.deep.onlyVia` 受控承载，不散为裸接口 |
| **OpenSpec** | 认知层方法论（需求/变更） | `/opsx:propose→apply→archive` 可追溯变更流 | 理念引入为主，硬绑目录则耦合 | 高（取理念不绑工具） | **不戳穿**：活在 AG 认知层（边界之下），不增 L5→上接口 |
| **Superpowers** | 认知层方法论（开发/验收） | TDD、verification-before-completion | 理念引入；不实跑测试则流于形式 | 高 | **不戳穿**：AG 内部方法论，不触 L5 边界 |
| **gstack** | 认知层方法论（评审） | 多角色评审命令（plan-eng-review/qa-only/review/ship） | 流程绑定风险 | 高 | **不戳穿**：协作壳，活在边界之下 |
| **GSD** | 认知层方法论（分解/验收） | 里程碑→切片→任务；must-haves；verify-work | must-haves 须落工单模板才生效 | 高 | **不戳穿**：方法论；其 must-haves 与完成校验器协同（仍在上层契约，非 L5 接口） |
| **第三方 Skill** | 认知层（按需能力） | 给 AG 注入专项能力 | 来源质量参差；过多撑大上下文（接 session 预算） | 高（按需挂载，须经能力矩阵/演进治理 INV-4） | **中风险**：若某 skill 索要新工具访问（多经 MCP），以描述符 `mcp`/能力字段承载；**若要求新 L5→上接口则触红线**须评审 |
| **MCP（Model Context Protocol）** | 通信层 + 认知层（工具访问） | 标准化工具/资源访问 | 工具权限即攻击面（最小权限）；server 可用性影响能力；同步异步异构 | 中高（协议标准化利于换 server） | **中高风险**（L5-LEAK-3）：各 server 语义异构。**对策**：MCP 访问留在 AG 内部（认知/通信层），以描述符 `mcp.servers[]` 字段声明，上层**绝不直接调 MCP server**——只 invoke 一个内部用 MCP 的任务，从而不戳穿 L5 边界 |
| **多模态模型 STT/TTS/视觉**（OR-HMI-IM，M1） | 通信层（IM 输入）+ 认知层（多模态推理） | 语音转写(STT)/合成(TTS)/图像视频理解，IM 多媒体通道 | **M1 引入，M0 不依赖**；外部模型可用性 + **高成本**（多媒体 token/调用贵） | 中（按模态换 provider，经适配器） | **中风险**：模态差异以描述符 `modalities[]` 字段承载（如 `voice.stt.provider`），不为每模态开新 L5 接口；仍走 `invoke`。**高成本须计 cost-ledger（INV-2）**；M0 仅冻结接口 |

**选型对 L5 抽象边界的总判断**：
- **危险区 = 平台/传输类**（OpenClaw / IDE-opus / MCP / 跨机）——它们**坐在 L5 边界上**，最易戳穿；对策统一是"适配器归一 + 能力描述符承载差异 + 受控泄漏登记"，把它们关进 4 个窄接口。
- **安全区 = 方法论类**（OpenSpec / Superpowers / gstack / GSD）——它们**活在 AG 认知层（边界之下）**，塑造"怎么想/怎么验"，不增 L5→上接口；应作为**理念/规范引入**，避免硬绑 CLI。
- **治理纪律**：任何第三方能力引入/升级走能力演进登记 + 人控 apply（INV-4）；新增若要戳穿白名单（第 5 接口）须 CCB 评审（§2.3 护栏）。

---

## 7. 对上接口（即 §2.3 白名单的落地）

| 接口（名称｜id） | 方向 | 契约要点 | 失败 / fail-closed |
|------------------|------|----------|--------------------|
| 派发执行｜`invoke` | 上→L5 | `invoke(task, persona, profile?)→outboxRef`；异步入队 | 不可达→重试预算→超限 fail-closed 标异常，不伪造 |
| 能力描述符｜`capabilities` | L5→上(读) | `capabilities()→descriptor`（含 profiles/session/crosshost/mcp/limits/leaks） | 缺字段→上层降级为保守策略，不擅自内联约束 |
| 回执回传｜`outbox` | L5→上(读/事件) | outbox（route/start/finish/content/receipt），幂等以 taskId | 缺字段→完成校验器判 FAIL（不亮绿，INV-3） |
| 基座健康｜`health` | L5→上(读) | `health()→status`；可用性/降级信号 | 不可用→上层走降级（INV-5 不 fail-silent） |

> 这 4 个就是 L5 对公司其余部分的**全部**对上接口。超出即抽象泄漏告警（§2.3 护栏）。

---

## 8. 开放问题

1. 接口白名单（4）是否够用须评审；新增运行时/MCP/跨机时按 §2.3 护栏逐次评估"能否仍用描述符字段表达"。
2. 能力描述符是否会随运行时/工具增多而字段膨胀（schema churn，DEBT-L5-1）；需度量字段/leak 数趋势。
3. 跨机接入网关/身份信任的具体协议（凭证、加密、信任域）TR2 设计；当前仅冻结接口与 fail-closed 语义。
4. 某些 MCP 若需回调/流式，单靠 invoke+outbox 可能表达不了 → 届时是否被迫开第 5 接口，须按护栏评审并登记。
5. opus 深度路径对 IDE 生命周期依赖（DEBT-01）跨机时更脆弱，跨机 deep 是否限为 routine 待定。

---

## 9. 修订记录

| 版本 | 日期 | 要点 |
|------|------|------|
| V1.1 | 2026-06-21 | **§3 L5 层内结构图 + §4 ag-internal 员工栈图**（主文档 §5.1.4 指针下钻可读）。 |
| V1.0 | 2026-06-16 | 首版：作为主架构文档 L5 下钻详设拆分成文。**核心章 §2「L5 抽象边界与受控泄漏管理」**：窄接口 + 能力描述符（JDBC/POSIX 类比）、对上接口白名单（4）+ 接口数护栏（泄漏度量红线）、能力描述符 schema、受控泄漏登记（L5-LEAK-1..4）、"按能力编程不按实现编程"示例、L5 非完美自闭环架构债。并展开 L5 内部子系统、单 AG 员工内部四层栈、跨机/外网协作、第三方技术选型对 AG 内部架构影响 + **是否戳穿 L5 边界**维度。 |

---

*运行基座层与 AG 内部架构详设 · 从属于《虚拟公司 v1 · 架构设计说明书》§5.7 · 核心章 §2 L5 抽象边界 · 状态 awaiting_review · verdict 留空*
