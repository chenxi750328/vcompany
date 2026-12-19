# WO-REV-领域架构 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：不自签、不代答、不闭环）  
> AG：chenxiaojiu（ARCH 席受托）｜日期：2026-10-09（Asia/Shanghai）  
> 对应评审批注：**#35**（是否仅限 DSH）· **#36**（索引存储可配置/可扩展/外接知识库）· **#37**（流程图 vs 架构图）  
> 真源：`reviews-site/raw/03-领域架构.md`（canonical v1.1）  
> 参考写法（只读）：`/home/cx/vcompany/docs/03-ipd/TR1-领域架构与运行时_V1.md`、`/home/cx/vcompany/docs/05-arch/VC-V2-架构设计.md`（L1–L5 元素｜接口｜依赖向下）

---

## 0. 结论摘要（供总裁批注用，非最终答复）

| 批注 | 复算结论（证据见 §1–§3） | 缺口类型 |
|------|-------------------------|----------|
| **#35** | TR1 **冻结宿主 = DSH**（hook 挂点 + agent loop）；TR2 实现为 **DSH 插件**（`dsh.plugin` + `agent/pre-step`）。**非**「算法层只能跑在 DSH」：C1/C2/C3/C6 与 JSONL store 可经 **Host Adapter** 迁出；**当前交付物无独立 Adapter 模块**，生产亦未挂插件。 | **设计意图可抽象 vs 实现硬绑定 DSH 插件形态** |
| **#36** | **路径可配置**（`storePath` / `tracePath` / `$DSH_HOME`）；**后端不可插拔**（D2-a：单文件 JSONL + 进程内 Map 全量 cosine，无 SQLite/向量库驱动层）；**无外接知识库接口**（C3 仅读本机 store）。 | **可配置性=路径级；扩展性=TR1 未冻结、TR2 未实现** |
| **#37** | 真源 **§1 偏分层架构图**，**§3 为典型端到端流程图**（W1–W4 / R1–R6 活动链 + 分支）；全文 **无 mermaid/graph TD**；与 vcompany 架构写法（元素表 + 接口契约 + 层级依赖）**不对齐**。 | **文档体裁缺口**（需补架构视图，非替换 §3 数据流） |

---

## 1. 复算：流程图还是架构图（#37）

### 1.1 复算命令

```bash
cd /home/cx/dptest

# A) 是否存在标准架构图语法（mermaid / graph / sequence）
rg -n '```mermaid|graph |flowchart|sequenceDiagram' reviews-site/raw/03-领域架构.md
# 期望：0 命中 → 实测：0 命中

# B) 流程图特征：编号的写/读阶段与「step 结束 / 触发」控制流
rg -n '^\s*(step 结束|agent/pre-step 触发|\(W[0-9]\)|\(R[0-9]\))' reviews-site/raw/03-领域架构.md
# 实测：§3 L115–141 含 W1–W4、R1–R6 链与「命中/跳过」分支

# C) 架构图特征：层级标签密度（L0–L6、三域边界）
rg -c 'L[0-9]' reviews-site/raw/03-领域架构.md
# 实测：21 处（主要集中在 §1 分层 ASCII 框图）

# D) 三域边界表（架构元素：COG / compaction / 短期上下文）
rg -n '三域边界' reviews-site/raw/03-领域架构.md
# 实测：§2 L99–107，3 行边界表（R-COG-15）
```

### 1.2 证据与裁定

| 节 | 图示类型 | 节点语义 | 证据 |
|----|----------|----------|------|
| **§1 分层架构** | **分层架构图（机制级）** | L0 事件源 → L6 溯源；DSH hook A/B；OLLAMA 服务点；Adapter 声明 | 垂直层级框 + 「热路径 L3→L4→L5」说明（L27–96） |
| **§3 端到端数据流** | **流程图 / 活动图** | `(W1)抽取→(W2)embed→…`；`(R1)触发→…→(R5)注入|(R6)跳过` | 顺序箭头 + 分支菱形语义（L113–141）；配套 12 行 I/O 验收表（L144–156） |
| **§4–§6** | **接口/边界表**（架构契约） | C1–C6、同步异步、TR 边界 | 非图，属 vcompany 认可的「机制 + 接口」正文 |

**裁定（ARCH 席复算，待总裁确认）**：

1. 文件名与 §0 自称「机制级架构」**成立**，但 **§3 占评审视觉重心的是流程图**，缺独立的「架构元素 + 接口 + 层级关系」图（批注 #37 成立）。
2. 对照 vcompany TR1 写法：`TR1-领域架构与运行时_V1.md` **§1 先给 L1–L5 层与 Adapter**，**§1.1 另给端到端数据流**——两层视图分离。COG 真源将分层（§1）与流程（§3）同件并列，**未像 vcompany 那样显式标注「逻辑架构视图 vs 场景数据流视图」**。

---

## 2. 复算：DSH 依赖边界（#35）

### 2.1 复算命令

```bash
cd /home/cx/dptest

# 插件内 DSH 专属 API / 环境
rg -n 'DSH_HOME|\.dsh|agent/pre-step|ctx\.on|decision\.|payload\.|source\.kind|dsh\.plugin' \
  plugins/cognition/index.js plugins/cognition/package.json

# TR1 声明的 hook（含 compaction）vs 代码实际注册
rg -n 'compaction|pre-step' reviews-site/raw/03-领域架构.md
rg -n 'ctx\.on\(' plugins/cognition/index.js

# 生产宿主是否加载 cognition（部署边界）
grep -rn cognition /home/cx/.dsh-02/profiles/ 2>/dev/null | wc -l
# 实测：0（插件有 package.json 身份，未 insert 进 cordis.patch.yml）

# 路径硬编码（除 DSH_HOME 外）
rg -n '/home/cx|~/.dsh' plugins/cognition/index.js
# 实测：loadConfig 候选含 /home/cx/dptest/config/cognition.json（开发兜底，非运行时硬绑）
```

### 2.2 依赖边界表

| 依赖项 | 分类 | 说明 | 代码/真源锚点 |
|--------|------|------|----------------|
| **`dsh.plugin` + `apply(ctx)`** | **硬依赖** | 仅 DSH 插件加载器调用 | `plugins/cognition/package.json` L11–14；`index.js` L630 |
| **`ctx.on('agent/pre-step', …)`** | **硬依赖** | DSH 瀑布 hook 名与 `next()` 语义 | `index.js` L718–726 |
| **`decision.kind === 'enter'` / `decision.messages`** | **硬依赖** | DSH 0.x agent 步决策对象形态 | `index.js` L726–739 |
| **`message.source.kind`（user / runtime-context / plugin:cognition）** | **硬依赖（0.2）** | 过滤 query、避免自注入 | `index.js` L736–745 |
| **`payload.agent.session` / `step` / `identity`** | **硬依赖** | 会话与身份隔离（C3 identityScope） | `index.js` L728–734 |
| **`DSH_HOME` → store/trace 路径** | **可抽象** | 换宿主可用等价 env + `storePath`/`tracePath` | `index.js` L84–86；`config/cognition.json` L16–17 |
| **`$COG_CONFIG` / 仓内 `config/cognition.json`** | **可抽象** | 配置单入口 C5，不绑 DSH API | `index.js` L89–94 |
| **C1 OLLAMA HTTP `127.0.0.1:11434`** | **可抽象** | 标准 HTTP embed；禁云端为策略非 DSH | `03-领域架构.md` §4 C1；`index.js` embed 调用 |
| **JSONL store + 进程内 retrieve** | **可抽象** | 纯 Node fs + 内存 Map；无 DSH import | `index.js` L305–365、L465+ |
| **`ctx.compaction` 观察 hook** | **TR1 冻结 / TR2 未实现** | 真源 CON-3、§1 hook B；代码 **无** `ctx.on('compaction')` | 真源 L34–35、L371；代码仅注释级 compaction 去重 L793 |
| **「Adapter 层隔离 DSH API」** | **TR1 声明 / TR2 缺口** | 真源 §1 图注 Adapter 框；实现 **未** 拆分 host-adapter 模块 | 真源 L85–86；`index.js` 直连 hook |

**对 #35 的拟答复要点（待总裁确认，非代答）**：

- **TR1 范围**：方案 A 明确 **宿主 = DeepSeek Harness（DSH）**，挂点 `agent/pre-step` / 观察 `ctx.compaction`（`03-领域架构.md` §0、§1、CON-3）。在此边界内，**不是**「任意运行时即插即用」。
- **TR2 现状**：交付形态 = **DSH 插件**；换宿主需实现等价 **IHostCognitionAdapter**（至少：`onPreStep(messages, query, sessionCtx) → messages'` + 步末写事件 + 可选 compaction 观察）。**该接口 TR1 未单独成文**，Adapter 仅为 §1 文字框。
- **生产**：`grep cognition ~/.dsh-02/profiles/` = **0** → 即便在 DSH 上亦 **未端到端挂载**（与 smartag/submission 一致）。

---

## 3. 复算：索引 / store 可配置性与外接知识库（#36）

### 3.1 复算命令

```bash
cd /home/cx/dptest

# store 实现形态
rg -n 'makeStore|storePath|jsonl|sqlite|SQLite|chroma|qdrant|faiss' \
  plugins/cognition/index.js config/cognition.json

# 向量索引：是否有独立索引文件
rg -n 'retrieve|reload|cosine|Map\(\)' plugins/cognition/index.js | head -20

# TR1 契约路径 vs TR2 真路径
rg -n 'cognition/store|cognition\.jsonl' reviews-site/raw/03-领域架构.md config/cognition.json

# 生产 store 是否存在
ls -la /home/cx/.dsh-02/data/cognition.jsonl 2>&1
# 实测：No such file or directory（存量 0；插件未挂）
```

### 3.2 实现复算结论

| 维度 | TR1 真源声明 | TR2 代码事实 | 可配置？ | 可扩展/外接？ |
|------|-------------|-------------|----------|--------------|
| **存储介质** | `data/cognition/store/`（向量+元数据，L56–58） | **`$DSH_HOME/data/cognition.jsonl`**，op:`put`/`stale` 两行原语 | **路径**可配（C5 `storePath`） | **后端不可换**（无 StoreDriver 接口） |
| **向量索引** | 「向量索引（查 top-K）」 | **无独立索引文件**；`reload()` 读全文件 → `Map` → retrieve **全量 active 条 cosine** | topK/threshold 可配 | **未** 支持外置 ANN/向量库 |
| **SQLite** | 未声明 | **无引用** | — | 否 |
| **外接知识库** | 未声明 | C3 仅 `retrieve(store, qvec, …)` 读本进程 store | — | **否**（无 federated retrieve / RAG 连接器） |
| **trace** | `logs/cognition/trace-*.jsonl` | 同，`tracePath` 可配 | 路径可配 | append-only 策略固定 |

**对 #36 的拟答复要点（待总裁确认）**：

1. **可配置**：C5 冻结键含 `storePath`、`tracePath`、`embedEndpoint`、`embedModel` 等——**改路径/端点/模型不需改码**（R-COG-16 机制）；解析 `$DSH_HOME`（`index.js` L84–87）。
2. **可扩展（当前未交付）**：D2-a 基线 **刻意**「单 JSONL + 进程内索引」（`04-方案与成本` D2-a，`index.js` L11–12）。扩展外置库 = **新 AR**：实现 C2/C3 的 StorePort + 索引同步策略；TR1 **未冻结**外接知识库 FT。
3. **真源漂移**：TR1 §1 L56 目录名 `data/cognition/store/` 与 TR2 单文件 `cognition.jsonl` **不一致**——评审答复应指向 **C5 `storePath` 机制** + 实现路径，避免混用旧目录叙述。

---

## 4. 建议架构图（元素 + 接口 + 层级）— 拟补视图（#37）

> 下图供 **修订 03-领域架构 §1 或增 §1.A** 时使用；**不替代** §3 端到端数据流（vcompany 惯例：架构视图与场景流分离）。

```text
┌─────────────────────────────────────────────────────────────────────────┐
│ L-Host 运行基座（TR1 冻结实例：DeepSeek Harness · 可替换为 IHostAdapter） │
│  元素：agent-loop │ hook: agent/pre-step（写 messages）                  │
│        ctx.compaction（观察，TR2 待挂） │ 会话短期上下文（messages/query）   │
│  窄接口 → COG：PreStepContext { sessionId, stepId, agentId, messages,   │
│              query } ──C4──► messages'                                   │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ C4 inject / 步末写事件
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ L-COG 认知域（COG）                                                       │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐   │
│  │ L1 Writer   │  │ L2 StorePort│  │ L3 Retriever│  │ L4 Injector │   │
│  │ extract+embed│─►│ JSONL D2-a  │◄─│ topK cosine │─►│ budget+block│   │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘  └─────────────┘   │
│         │ C1 embed       │ C2 put/stale    │ C3 retrieve              │
│         ▼                ▼                 ▼                          │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                      │
│  │ L5 Budget   │  │ L6 Trace    │  │ C5 Config   │                      │
│  │Governance   │  │ C6 jsonl    │  │单入口 json  │                      │
│  └─────────────┘  └─────────────┘  └─────────────┘                      │
└───────────────────────────────┬─────────────────────────────────────────┘
                                │ C1 HTTP（禁非 127.0.0.1）
                                ▼
┌─────────────────────────────────────────────────────────────────────────┐
│ L-Embed 本地嵌入服务（OLLAMA :11434 · nomic/bge 等由 C5 配置）            │
└─────────────────────────────────────────────────────────────────────────┘

三域边界（逻辑，非部署进程）：
  COG ◄──query/session── 短期上下文 ◄──compaction 摘要── ctx.compaction
  COG ──注入块──► 短期上下文；COG ──X──► 不替代 compaction、不改 llm/stream
```

### 4.1 接口一览（与 §4 C1–C6 对齐）

| 接口 | 方向 | 同步/异步 | 调用方 → 提供方 |
|------|------|-----------|----------------|
| **C1 embed** | 数据 | 写异步 / 查同步 | Writer/Retriever → OLLAMA |
| **C2 store** | 数据 | 写异步 | Writer → StorePort（JSONL） |
| **C3 retrieve** | 数据 | 同步（热路径） | Injector → StorePort |
| **C4 inject** | 控制 | 同步 hook | Host pre-step → COG → Host `next()` |
| **C5 config** | 管理 | 重启生效 | 运维 → `config/cognition.json` |
| **C6 trace** | 观测 | 异步旁路 | 全域 → jsonl |

---

## 5. 缺口类型汇总

| ID | 缺口 | 严重度 | 建议归属 |
|----|------|--------|----------|
| G-ARCH-01 | §3 流程图缺并列「架构元素图」 | 中（#37） | TR1 文档修订或评审答复附件 |
| G-ARCH-02 | Adapter 层 TR1 有声明、TR2 无模块 | 中（#35） | TR2/TD：HostAdapter 接口说明 |
| G-ARCH-03 | `ctx.compaction` hook TR1 冻结、代码未注册 | 高（R-COG-14 链） | TR2 实现或 TR1 tailor 说明 |
| G-ARCH-04 | store 目录叙述 vs jsonl 实现不一致 | 低 | 真源勘误 `storePath` |
| G-ARCH-05 | Store 后端不可插拔、无外接 KB | 中（#36） | 若 OR 要求外接 KB → 新开 FT/AR；否则 TR1 明示 Out |
| G-DEPLOY-01 | cognition 未挂生产 profile | 高 | 总裁 GO 后的部署 WO（非本件代答） |

---

## 6. 未解风险（如实呈报）

1. **宿主单点**：TR1 CON-4 单宿主；COG 与 DSH 会话/compaction 强耦合，**未验证**其他运行时。
2. **R-COG-14 弱链**：无 compaction 观察 → `origin` / `sourceStep` 仅依赖写入侧 `origin:'user'`，compaction 错源场景 **缺 hook 级证据**。
3. **Store 扩展**：若未来外接向量库，现有 **全量 cosine + 无锁 JSONL append**（并发 WO 已记录）与 ANN 一致性需另案。
4. **生产零挂载**：架构评审若按「已上线系统」提问，当前答案只能基于 **harness/冒烟** + 真源契约，**非** 3081 生产行为。

---

## 7. 拟答复草稿（总裁确认前不得对外作为最终意见）

### 7.1 批注 #35 — 是否只能在 DSH 上用？

**拟答**：TR1 冻结的**部署实例**是 DSH（hook + agent loop），因此**本方案 TR1/TR2 交付默认在 DSH 上运行**。认知算法与存储（C1–C3、JSONL）**不依赖** DSH 私有 API，但 **注入通道 C4 依赖 DSH 的 `agent/pre-step` 瀑布契约**；迁移需 Host Adapter，**当前未单独交付**。生产环境 cognition 插件 **尚未挂 profile**（2026-10-09 复算 0 命中）。

### 7.2 批注 #36 — 索引存储可配置、可扩展、外接知识库？

**拟答**：**可配置**至路径与检索参数（`storePath`、`topK`、`scoreThreshold` 等，C5）。**基线 D2-a 不可换后端**（单 JSONL + 进程内向量扫描），**未提供**外接知识库或联邦检索接口；若需要，应作为 **新需求/FT** 单独立项，不在现 TR1 冻结范围内。

### 7.3 批注 #37 — 流程图 vs 架构图？

**拟答**：复算确认 **§3 为端到端流程图（W/R 活动链）**；**§1 为分层机制图但混排数据流箭头**；缺少 vcompany 风格的 **「元素 + 接口 + 层级」独立架构视图**。建议采纳本文 **§4** 作为补图草稿，**保留 §3** 作场景数据流（与 vcompany TR1 §1 / §1.1 分工一致）。

---

## 8. 复算命令清单（可复制）

```bash
# 图类型
cd /home/cx/dptest && rg -n '```mermaid|graph |flowchart' reviews-site/raw/03-领域架构.md
cd /home/cx/dptest && rg -n 'step 结束|agent/pre-step 触发|\(W[0-9]\)|\(R[0-9]\)' reviews-site/raw/03-领域架构.md

# DSH 依赖
cd /home/cx/dptest && rg -n 'DSH_HOME|ctx\.on|agent/pre-step|decision\.|dsh\.plugin' plugins/cognition/
grep -rn cognition /home/cx/.dsh-02/profiles/ | wc -l

# Store
cd /home/cx/dptest && rg -n 'makeStore|storePath|jsonl|sqlite' plugins/cognition/index.js config/cognition.json
ls -la /home/cx/.dsh-02/data/cognition.jsonl

# compaction：真源 vs 代码
rg -n 'ctx\.compaction' reviews-site/raw/03-领域架构.md
rg -n 'ctx\.on\(' plugins/cognition/index.js
```

---

*ARCH 席复算完成。以上均为「拟答复草稿，待总裁确认闭环」，不构成 PASS/FAIL 或需求变更批准。*
