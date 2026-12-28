# WO-REV-OR粒度与范围 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：不自签、不代答、不闭环）
> AG：chenxiaojiu（REQ 席受托）｜日期：2026-10-09（Asia/Shanghai）｜复算时间：15:46+
> 对应评审批注：**#23**（OR-COG-001 · 实体粒度）· **#24**（OR-COG-002 · query 范围）· **#25**（OR-COG-004 · 为何只写总裁交互）
> 真源：`reviews-site/raw/01-OR-list.md` · `reviews-site/raw/01-OR-list-merged.md` · `reviews-site/raw/02-需求分析.md` · 实现 `plugins/cognition/index.js`

---

## 0. 结论摘要（一页）

| 批注 | 总裁问题（摘要） | 复算结论（实现为准） | 缺口类型 |
|------|------------------|----------------------|----------|
| **#23** | 记忆针对 AG / 团队 / 可配置分层？ | **单宿主、单文件全局池**（`$DSH_HOME/data/cognition.jsonl`）；记录带 `agentId` 仅作溯源字段，**检索不按 identity 过滤**；无团队层、无 scope 配置键 | **G1 文实不符**（架构 CON-5 宣称 identity 硬隔离，代码未做） |
| **#24** | query 检索范围哪些层级、可配置？ | **对 store 内全部 active 条做语义 top-K**；不按 session/agent 过滤；可配置项仅有 `topK`/`scoreThreshold` 等，**无 retrieveScope** | **G3 配置缺口** + **G4 多 AG 同 host 泄漏风险** |
| **#25** | 为何场景只写总裁交互？agent 自跑也要同样机制 | 挂点为通用 **`ctx.on('agent/pre-step')`**，代码中 **0 处总裁专用事件**；OR 文案「总裁交互式」= **客户/场景叙述**，非技术范围限制 | **G2 叙述缺口**（需求表未显式覆盖 headless/subagent/后台 loop） |

**REQ 席立场（拟答复，非裁决）**：TR2 实现已冻结的语义是「**host 单例认知网 + 同一 Agent 身份内跨会话共享**」（`02-需求分析.md` L19、L29、L44 Out「不跨 Agent 身份」）；但代码当前更接近「**host 全局池**」，与 CON-5 不一致，需在 #23/#24 闭环时 **二选一**：补实现 identity 过滤，或修订 CON-5/OR 口径并登记风险。

---

## 1. 复算：实体粒度（#23）

### 1.1 复算命令

```bash
cd /home/cx/dptest
# 存储与元数据字段
rg -n 'storePath|agentId|sessionId|scope' plugins/cognition/index.js
# retrieve 是否按 agentId / sessionId 过滤（期望：无 filter 语句）
rg -n 'function retrieve|for \(const rec of act\)|rec\.agentId|sessionId\s*===' plugins/cognition/index.js
# 配置层是否有粒度/scope 键（期望：无）
rg -n 'retrieveScope|memoryScope|namespace|team' config/cognition.json plugins/cognition/index.js || true
# 架构文档宣称
rg -n 'CON-5|同一 Agent 身份|host 单例' reviews-site/raw/03-领域架构.md reviews-site/raw/02-需求分析.md
```

### 1.2 代码证据

| 维度 | 行为 | 行号 |
|------|------|------|
| **存储粒度** | 单文件 JSONL，`storePath: '$DSH_HOME/data/cognition.jsonl'`，进程内 `Map<eventId, rec>` | `index.js:76,309-310` |
| **写入粒度** | 每条 `put` 写入 `sessionId`、`stepId`、`agentId`（来自 `payload.agent`） | `index.js:407-418,729-734,896` |
| **默认 identity** | 宿主未提供 `agent.identity.id` 时 **硬编码默认 `chenxiaojiu`** | `index.js:734` |
| **读取粒度** | `retrieve()` 遍历 **`store.active()` 全量**，仅过滤：向量可比性、分数阈值、topK、`excludeInPlace` | `index.js:468-511,791-800` |
| **注释 vs 实现** | 注释写「identity 作用域隔离」 | `index.js:465` — **循环内无 `rec.agentId === 当前 agentId` 判断** |

### 1.3 复算结论（实体粒度到底是什么）

1. **部署/存储实体**：**DSH 宿主进程 × 单 store 文件**（「host 单例认知网」，OR-COG-001 规格约束 #3）。
2. **逻辑归属字段**：**AG 级 `agentId` + 会话级 `sessionId` + 步级 `stepId`** —— 仅用于溯源（inject 日志 `sourceSession`、store 行审计），**不构成存储分片**。
3. **团队/组织层**：**不存在**；`02-需求分析.md` §2.2 Out #5 明确「不跨 Agent 身份共享」，但未定义「团队共享池」。
4. **可配置分层**：**当前不可配置**；`config/cognition.json` 的 `FROZEN_KEYS`（`index.js:82-81`）无 `memoryScope` / `storePathPerAgent` 等键。

→ 总裁 #23 的准确答法：**文档意图 = 同一 AG 身份内的 host 单例共享；TR2 代码实态 = host 全局单池（跨 session 共享已做，跨 agentId 隔离未做）。**

---

## 2. 复算：query 检索范围（#24）

### 2.1 复算命令

```bash
cd /home/cx/dptest
rg -n 'retrieve\(|store\.active\(\)|seenInPlace|scoreThreshold|topK' plugins/cognition/index.js
# 确认 pre-step 调用 retrieve 时未传入 session/agent 过滤参数
rg -n 'retrieve\(store' plugins/cognition/index.js
# 需求侧：跨会话为显式验收
rg -n 'sourceSession|跨会话|5/5' reviews-site/raw/02-需求分析.md
```

### 2.2 过滤链（实现）

```
query（当前步最后一条真 user 消息）
  → embedQueryRaw（全 query 文本，无 scope 参数）
  → retrieve(store, qvec, cfg, inPlace)
       候选集 = 全部 active 记录（全 host store）
       排除：inPlace（本步已注入 / messages 已含文本片段，R-15）
       排除：embedModel/embedDim 不可比（批注 #10）
       保留：cosine ≥ scoreThreshold，取 topK
  → trimBudget → inject
```

**不按 session 过滤**：会话 B 可命中会话 A 写入且 `sourceSession` 指向 A 的记录 —— 这正是 R-COG-02「5/5 跨会话」验收设计（`02-需求分析.md` L69）。

**不按 agentId 过滤**：若 store 内存在多个 `agentId` 的 active 条，**均可被当前步 query 召回**（除非分数/可比性排除）。

### 2.3 复算结论（query 范围）

| 范围层级 | 是否作为检索边界 | 配置项 |
|----------|------------------|--------|
| 全局（host store 全量） | **是（当前默认且唯一）** | 间接：`storePath` |
| 同一 AG（agentId） | **否（未实现）** | 无 |
| 同一会话（sessionId） | **否** | 无 |
| 团队/租户 | **否（Out of Scope）** | 无 |

可配置部分仅限于 **召回质量与体量**：`topK`、`scoreThreshold`、`injectBudgetTokens`、`embedModel` 等（C5 冻结键），**不是层级 scope**。

---

## 3. 复算：「总裁交互」假设（#25）

### 3.1 复算命令

```bash
cd /home/cx/dptest
rg -n 'ctx\.on|agent/pre-step|总裁|president|chenfangsi|PRESIDENT' plugins/cognition/
rg -n '总裁交互|客户和使用场景' reviews-site/raw/01-OR-list.md
# DSH 挂点是否仅 cognition 使用 pre-step（认知层侧）
rg -n 'compaction|ctx\.on' plugins/cognition/index.js
```

### 3.2 复算结果

| 检查项 | 结果 |
|--------|------|
| 事件绑定 | **仅** `ctx.on('agent/pre-step', …)`（`index.js:718`） |
| 总裁专用 hook | **0 命中**（`plugins/cognition/` 内无 president/总裁字符串） |
| `ctx.compaction` | **未订阅**（仅注释/R-14 去重逻辑提及 compaction 摘要） |
| OR-COG-004 文案 | 「总裁交互式使用（每轮立即可用）」= **OR 表「客户和使用场景」栏**（`01-OR-list.md` L82），与 REQ-4 技术描述「每步 pre-step」并列 |

### 3.3 复算结论

- **机制适用范围**：凡 DSH 加载 `plugin:cognition` 且该步 `decision.kind === 'enter'` 的 **任意 agent loop**（交互式 GUI、headless、subagent 子会话），**同一 pre-step 召回/注入/写入路径均执行**；不区分是否总裁在场。
- **文档缺口**：OR/场景表以总裁为 **POC 用户** 书写，未单列「后台 AG / subagent / runtime-invoke 驱动实例」——属 **需求叙述范围** 问题，**不是实现只服务总裁**。
- **残留风险**：若某 DSH 实例 **未挂载** cognition 插件（生产 `.dsh-02` 曾测 `profiles/` 无 cognition），则该实例上 **任何角色**（含总裁）均无认知层 —— 与「是否总裁」无关，与 **部署/profile** 有关。

---

## 4. 粒度分层模型草案（供总裁裁决，非定稿）

### 4.1 分层定义（建议登记进 OR-COG-001 / 领域架构 CON-5 修订）

| 层级 | 标识 | 存储/可见性（目标态） | TR2 实态 | 典型场景 |
|------|------|------------------------|----------|----------|
| **L0 Host** | `DSH_HOME` + `storePath` | 单宿主一文件，进程内索引 | ✅ 已实现 | 本机 WSL2 单例 |
| **L1 Agent** | `agent.identity.id` | 检索 **hard filter**：仅 `rec.agentId === 当前 agentId`（或缺省策略） | ❌ 仅写字段，未过滤 | 陈小九 vs 其他 AG 不串记忆 |
| **L2 Team** | `teamId` / 组织单元 | 多 AG 共享池；需冲突策略与 ACL | ❌ Out of Scope（§2.2） | vcompany 多 AG 协作（未来） |
| **L3 Session** | `sessionId` | 可选 **软隔离**：仅本会话 + 显式「发布到 identity」的条 | ❌ 未实现；跨 session 为 R-COG-02 默认 | 噪声过大时的 ASM-2 降级 |

### 4.2 建议配置项（K15 → 需总裁 GO 后入 `config/cognition.json`）

| 键 | 枚举 | 默认（建议） | 语义 |
|----|------|--------------|------|
| `memoryScope` | `host` \| `agent` \| `session` | **`agent`**（对齐 CON-5 与 §2.2 Out） | 写入归属与检索候选池边界 |
| `retrieveScope` | `inherit` \| `agent` \| `session` \| `host` | **`inherit`**（= memoryScope） | 允许「写宽读窄」或 A/B |
| `defaultAgentId` | string | 空（强制宿主填 `identity.id`） | 取消静默默认 `chenxiaojiu`，避免误归因 |
| `storePath` | path | 现有 | `agent`  scope 时可扩展为 `$DSH_HOME/data/cognition/{agentId}.jsonl`（实现待 TR3+） |

### 4.3 验收判据（机械，待写入 R-COG 或 SR）

**R-Scope-01（L1 agent 隔离，对应 #23 闭环选项 A）**

- 前置：store 内植入 AG-A 与 AG-B 各 3 条可区分事实（不同 `agentId`，同 host）。
- 步骤：以 AG-A 身份 pre-step，query 仅命中 A 域话题。
- 判据：inject/recall 日志中 `hits` 的 memoryId 对应 store 行 **`agentId` 全部为 A**；B 域条 **`inject` 条数 = 0**。

**R-Scope-02（跨会话 within agent，保留 R-COG-02）**

- 在 `memoryScope=agent` 下：会话 1 写入 5 条 → 会话 2 同 agentId query → **5/5 inject** 且 `sourceSession` 指向会话 1。

**R-Scope-03（session 软隔离，可选）**

- `retrieveScope=session`：仅本会话写入条可命中；跨会话 **skip(no_hit)** 且 pool 计数仅含本会话 active 条。

**R-Scope-04（headless 同机制，对应 #25）**

- 非 GUI 触发的 agent turn（subagent 或 headless profile）加载 cognition 后：同 query 下 **recall/inject trace 字段集与 GUI 路径一致**（含 `sessionId`/`costMs`/`sourceSession`）；**不得**依赖总裁 user 角色才触发写路径（写路径仅依赖 query 非空 + pre-step）。

---

## 5. 拟答复（按批注，供总裁裁决，不自签）

### #23 · OR-COG-001 实体粒度

**问题复述**：是一个 AG、整个团队，还是可配置、分层级？

**拟答复**：

1. **TR2 已交付实态**：**host 单例 + 单 JSONL 全局池**；记录带 AG/会话/步溯源字段，**检索不按 AG 分池**。
2. **需求/架构意图**（`02-需求分析` + CON-5）：**同一 Agent 身份内共享**，**不跨身份**；**不是**「整个 vcompany 团队一张网」。
3. **可配置分层**：**当前不可配置**；建议采纳 §4 的 `memoryScope` / `storePath` 扩展，默认 **`agent`**，团队层留 Out of Scope 直至 SmartAG 编排域立项。
4. **待总裁裁定**：闭环走 **(A) 补 L1 过滤实现** 还是 **(B) 修订 CON-5 为 host 全局并登记多 AG 泄漏风险**。

### #24 · OR-COG-002 query 范围

**问题复述**：query 的范围是哪些层级，还是可配置？

**拟答复**：

1. **当前**：query 语义检索范围 = **该 host store 内全部 active 记忆**（跨 session；**不**跨 host）；过滤靠 **相关度阈值 + topK + 向量可比 + 去重**，**无层级 scope 开关**。
2. **与验收关系**：R-COG-02 要求 **跨会话** 命中，故 **session 不是默认边界**；若未来加 session 软隔离，须 **显式配置** 且 **黄金集分档验收**。
3. **建议**：新增 `retrieveScope`（§4.2），默认同 `memoryScope=agent`；文档 OR-COG-002「不带入无关会话内容」澄清为 **语义不相关而非 sessionId 硬隔离**（与黄金集 B 一致）。

### #25 · OR-COG-004 为何只写总裁交互

**问题复述**：agent 自己跑的时候也需要同样机制。

**拟答复**：

1. **实现上不区分总裁**：通用 **`agent/pre-step`** hook；**无**总裁专用事件。
2. **文档上**：OR 表「客户和使用场景」以总裁为 **首要用户故事**；**技术范围**应改为「**所有挂载 cognition 的 DSH agent loop**（含 subagent/headless）」——建议 OR-COG-004 该栏 **增补一行**「后台/子代理同 hook，不依赖 GUI 总裁在场」。
3. **部署前提**：实例须在 profile 中 **加载 cognition 插件**；未挂载则任何角色均无认知层（运维域，非 REQ-4 语义缺口）。

---

## 6. 缺口类型与未解风险

### 6.1 缺口类型（WO 分类）

| ID | 类型 | 描述 | 关联批注 |
|----|------|------|----------|
| **G1** | 文实不符 | `03-领域架构` CON-5 / `retrieve` 注释宣称 identity 隔离，**代码未 filter agentId** | #23 |
| **G2** | 叙述缺口 | OR 场景栏写「总裁交互」，未覆盖 headless/subagent 同机制 | #25 |
| **G3** | 配置缺口 | 无 `memoryScope` / `retrieveScope`；粒度不可配置 | #23 #24 |
| **G4** | 安全/隔离 | 多 AG 共 host 且共 `storePath` 时 **记忆交叉召回**（实测逻辑必然，除非补 G1） | #23 #24 |

### 6.2 未解风险（闭环前不得宣称「已满足 CON-5」）

1. **默认 `agentId='chenxiaojiu'`**：宿主缺 identity 时写入/溯源 **全部归一**，多 AG 并行时 **审计与隔离双重失真**（`index.js:734`）。
2. **「共享 memory recall」注入块文案**（`renderBlock` L521）暗示 **本 Agent 既往会话**，但 pool 实为 **host 全量** —— 模型侧语义与数据边界不一致，**误导风险**。
3. **团队/多租户**：若总裁期望「整个编制共享约束池」，与 §2.2 Out #5 **冲突** —— 需 **产品级裁决**，非 ENG 可自答。
4. **生产未挂载**：认知层未在目标 DSH profile 启用时，#25 所关心的「agent 自跑」**同样无机制** —— 属部署项，建议在 OR-COG-004 验收增 **profile 挂载检查**（grep cognition in profile）。

---

## 7. 待总裁确认闭环项（不自签清单）

1. **#23**：实体粒度定稿 = **L1 agent（补实现）** vs **L0 host 全局（改 CON-5）** vs **可配置（§4.2 默认值）**。
2. **#24**：`retrieveScope` 是否入 C5 冻结键；R-COG-02 是否 **永久禁止 session 硬隔离** 或允许配置档。
3. **#25**：是否采纳 OR-COG-004 文案修订（headless/subagent 明示）；是否将 R-Scope-04 纳入 TR3 验收。
4. **交叉项**：多 AG 同机部署策略（分 `storePath` vs 单池 + filter）—— **总裁/VP 产品裁决**，REQ 席仅备选型。

---

> 本件仅提供 REQ 席 **拟答复草稿** 与 **复算证据**，不代总裁作答、不自行闭环、不自签。
> 实现真源：`/home/cx/dptest/plugins/cognition/index.js`  
> 评审批注真源：`/home/cx/dptest/reviews-site/data/annotations.jsonl` seq 23–25
