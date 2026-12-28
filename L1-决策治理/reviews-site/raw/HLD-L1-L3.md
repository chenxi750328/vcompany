# 认知层（COG）高层设计 HLD · L1 机制 / L2 契约 / L3 数据 / L4 部署与运行时拓扑

> **文件名说明**：文件名 `HLD-L1-L3.md` 是历史标识（已被 QA 缺陷记录与闭环记录引用，改名会断追溯链）。内容自 2026-10-06 起覆盖 **L1–L4**，基线 gate G-ARCH-L1 的 L4 缺口已补齐（见 §4）。

> **定位**：评审批注 **#12**（总裁：TR2 应从 OR 分解出 FEATURE、SR/AR，**还有架构设计**——评审包似乎没看到；是不需要还是应申请裁剪？）答复路径 (a)「补齐分解表 + HLD」中的**架构设计件**。对应缺陷：`QA-TR2-010`（open，`/home/cx/smartag/data/qa-defect-log.jsonl:22`）。
> **TR2 状态（2026-10-26）**：CCB 裁决 `RUL-CCB-UNRULED-20261026-222733` = **A（认）**，本件追认为 TR2 架构设计件（总裁签字 2026-10-26T22:31:44+08:00，留痕 `reviews-site/data/ruling-signs.jsonl:75`；`ruling_note`：「认 HLD-L1-L3.md 为 TR2 架构件，需补完 6 项判据」）→ 补完与判据状态见 §7（probe 席机械对照）。
> **架构师席补完（2026-10-27）**：**§8 接口契约（TR2 SR/接口稿）** + **§9 架构师复核记录与 TR2 架构齐套自检**（编制约束：TR2 SR/接口/架构主责 = 架构师席，本节为架构师席交付，非 probe/编排席产出）。
> **编制**：陈小九-ENG（chenxiaojiu@vcompany.local）· 2026-10-06
> **引用真源（行号以此版本为准，指纹已落档）**
> - `plugins/cognition/index.js` — **行号锚点以 820 行 / sha1 `5f73ce94de638c0e8004590e85c6719e399829e3`（2026-10-06 03:36 工作区版本）为准**。该文件正在被并发修改：05:00 复核时已是 **826 行 / sha1 `f32a948f2994a606e014daff2ead750bea7553a4`**（挂点从 L638 → L640、`finish` L677 → L679、`model_mismatch` L712 → L714）。故每条引用同时给**函数名锚点**，行号漂移时以函数名为准。
> - `config/cognition.json` — **18 行，sha1 `94fc21a460e8b44242d5c29313655b092cb1a37d`**
> - 上游冻结件：`docs/ipd/TR1/03-领域架构.md`（C1–C6）、`docs/ipd/TR2/02-FEATURE-SR-AR分解表.md`
> **证据纪律**：每条断言给「文件:行号」或函数名；未运行的推论标注 **[静态推论]**；无证据的写「证据不足」。

---

## 0. 四层总览（一图）

```text
L1 机制层   agent/pre-step 挂点 ──► decision(enter) ──► R2 query embed ──► R3 retrieve ──► R4 trim ──► R5 inject
                                                     (召回先于写入：本步写入不遮蔽本步召回)
                                                     └──► W1 写路径（异步 drain，批 8，重试 3）──► store / evict
L2 契约层   decision 契约(kind/messages) + trace 事件契约(write/recall/inject/skip/evict) + skip reason 枚举 + 预算档位
L3 数据层   $DSH_HOME/data/cognition.jsonl（append-only，op:put / op:stale 两原语） + $DSH_HOME/logs/cognition/trace-YYMMDD.jsonl
L4 部署层   挂点进程（node pid 661 · dsh web :3081）→ 嵌入端点 127.0.0.1:11434（bge-m3）→ store/trace 文件；
            资源约束：strata RSS 24.0–28.3 GiB / GPU free 938 MiB / PSI some avg10 0.60–5.73 → 内存与显存争用降级（§4）
```

### 0.1 逻辑视图 · gate 关键词对照（G-ARCH-L1）

> 基线 gate `vcompany/scripts/qa-arch-doc-l1.py` 的 REQUIRED 关键词逐条对照。**该 gate 的载体是 vcompany monorepo 文档**（脚本 `ROOT = Path(__file__).resolve().parents[1]` 硬编码指向 vcompany），因此它**不读本件** —— 即 QA-TR1-001 根因。本表是为了让 COG 侧裁剪手跑时有可核对的对应物，不是声称该 gate 已自动通过。

| gate 关键词 | 本件对应 | 真实含义（不虚构） |
|---|---|---|
| **L1 域** | §L1 机制层 | 认知层的域边界 = store / trace / embedding / 降级信号四块；域外（宿主 agent loop、模型推理）不在本层 |
| **L2 编排** | §L2 契约层 + §0 总览 | 每步编排顺序：挂点取 decision → 召回（R2 embed → R3 retrieve → R4 trimBudget）→ 注入 → 写路径（W1 drain，批 8 / 重试 3）→ finish 落 trace；**召回先于写入** |
| **L3 运行时 Adapter** | §L3 数据层 + §4 部署拓扑 | 插件作为 DSH plugin adapter：挂点 `agent/pre-step`（唯一）、config 三候选加载链、fail-closed 语义 |
| `IRuntimeAdapter` | §4.2 | **认知层不实现 `IRuntimeAdapter`**。它是 DSH plugin（`plugins/cognition/package.json` 的 `dsh.plugin.name: "cognition"`），挂 `ctx.on('agent/pre-step')`，不实现 runtime adapter 接口 |
| `invokeAsync` | §4.2 | **认知层不调用 `invokeAsync`**。嵌入调用走 `fetch(embedEndpoint)` 带 `AbortSignal.timeout`；写路径走进程内 `drainChain` 串行 |
| `runtime-invoke` | §6.4 | 认知层是 runtime-invoke 契约的**消费方（被运行时驱动），不是实现方**：插件内 grep `IRuntimeAdapter`/`invokeAsync`/`runtime-invoke` = **0**（实测）。真源**两份并存**且字段集不一致：vcompany `data/schemas/runtime-invoke-v1.schema.json`（gate 脚本真源，required `agentId/prompt/business/traceId`）与 SmartAG `/home/cx/smartag/submission/runtime-invoke-v1.schema.json`（required `taskId/traceId/business/task/actor`）→ 详见 §6.4 项 4 |
| 逻辑 / 开发 | §0 / §4 | 逻辑视图 = §0 四层总览；开发视图 = §4 挂点进程与端点拓扑 |

### 0.2 §1.1 数据流

```text
MEMORY.md（一次性迁移源，只读）
   └─ tools/cog-migrate-memory.py ─► store.jsonl（op:put，带 embedModel/embedDim 标签）
      实测状态：run log 末行 "RESULT: DRY-RUN-REPORT（有变更，未写入）"，entries=555 / store_lines_before=0
      → 迁移通道存在但**未落盘**（详见 §6.5）
宿主每步 agent/pre-step
   ├─ R2 query embed ─► 嵌入端点 127.0.0.1:11434（bge-m3, dim 1024）
   ├─ R3 retrieve ─► vecComparable 过滤（model_diff/dim_diff/unlabeled/no_vec）→ topK 排序
   ├─ R4 trimBudget ─► 软顶 4096 token
   ├─ R5 inject ─► decision.messages 追加 [COG 块]
   └─ W1 writeQueue ─► drain（批 8 / 重试 3 / 队列上限 64）─► store.jsonl append + maybeEvict
旁路信号
   ├─ trace-YYMMDD.jsonl（write/recall/inject/skip/evict）
   └─ degrade.jsonl（连续 no_hit ≥ noHitHintThreshold 时写 hint）
```

### 0.3 §1.2 动态执行 / 静态契约 / 状态带

| 维度 | 内容 | 证据 |
|---|---|---|
| **动态执行** | 每步：embed → retrieve → trim → inject；写路径异步 drain，不阻塞本步 | §L1 §1.2；`drainChain` 串行链 |
| **静态契约** | `config/cognition.json` 键集冻结（13 键，含 `noHitHintThreshold`/`noHitHintEnabled`）；store 行字段契约；`runtime-invoke-v1.schema.json`（SmartAG 侧） | `config/cognition.json`；`index.js` BUILTIN 兜底键集 |
| **状态带** | 行级 `state`（实测取值只有 `active`/`stale`；`superseded` 是 **staleReason** 不是 state 值）、`locked`（红线事实不可淘汰）、`origin`（插件写侧恒 `user`；迁移工具写 `migration`；无 `normal`）、`embedModel`/`embedDim` 可比性标签；进程内 `degradeState.consecutiveNoHit`（宿主重启归零） | `index.js:415`（active）/`327`,`358`（stale）/`396`（superseded 作 reason）/`416`（locked）/`417`（origin）/`420-421`/`574`；`tools/cog-migrate-memory.py:462` → 详见 §6.6 |

---

## L1 · 机制层

### 1.1 挂点（唯一，且不越红线）

| 断言 | 证据（真实代码位置） |
|---|---|
| 认知层**唯一挂点**是 `agent/pre-step` 瀑布 handler | `plugins/cognition/index.js:638`（当前版本 **L640**，见 §4 指纹）`ctx.on('agent/pre-step', async (payload, next) => {`；全文件 `ctx.on(` **grep 实测 = 1 处** |
| 不触碰 `llm/stream` / `agent/request` 消息改写红线 | 同文件 grep `llm/stream\|agent/request` **实测 = 0 命中**（红线声明见 `index.js:26-27`） |
| 挂点语义：先取宿主 decision，非 `enter` 原样放行 | `index.js:642` `decision = await next()`；`index.js:646` `if (!decision \|\| decision.kind !== 'enter') return decision;` |
| 宿主 decision 异常不吞（A1 基线行为） | `index.js:643-645` `throw e` |
| 插件加载即预热嵌入端点（冷启动成本落在步内 200ms 窗口之外） | `index.js:569-589`（`AbortController` 1500ms，失败不阻断） |

### 1.2 注入路径（读侧 R2→R5）与写路径（W1）

| 步骤 | 代码位置 | 语义 |
|---|---|---|
| query 提取 | `index.js:659-675` | 取最后一条 `role==='user'` 且 `source.kind ∈ {null,'user'}` 的消息；`runtime-context` / `plugin:cognition` 均排除 |
| R2 查询嵌入（同步、不重试、硬顶） | `index.js:688` → `embedQueryRaw` `index.js:230-248`；硬顶 `AbortSignal.timeout(deadlineMs)` `index.js:238` | 超时 → `skip(timeout)`；端点不可用 → `skip(embedding_unavailable)`（`index.js:690-691`） |
| 空库短路 | `index.js:695-698` | `store.recs.size === 0` → `skip(no_hit, pool:0)` |
| 在场去重（R-15） | `index.js:699-707` | 进程内 `injectedIds` + 消息文本前 40 字包含匹配 → 排除 |
| R3 检索 | `index.js:708` → `retrieve` `index.js:459-495` | 阈值 `cfg.scoreThreshold`（L460）、topK（L461）、score 降序（L493）、返回 ≤ topK（L494） |
| R4 预算裁剪 | `index.js:728` → `trimBudget` `index.js:524-540` | 见 L2 §2.4 |
| 时延门（检索后二次判定） | `index.js:730-732` | `Date.now()-t0 > retrieveTimeoutMs` → `skip(timeout, why:'gate_after_retrieve')` |
| R5 注入块渲染 | `index.js:735` → `renderBlock` `index.js:502-522` | 每条命中附 `(score \| src session/step)` |
| 注入消息构造 | `index.js:737-742` | `role:'user'`，`source: sourceShape()`（`index.js:545-547` → `{kind:'plugin:cognition', form:'recall'}`） |
| 交回宿主 | `index.js:775` | `return { kind:'enter', messages: [...msgs, newMsg] }`（**追加在消息尾部**，不改写既有消息） |
| 引用回温 | `index.js:768-771` | 注入过的条目 `rec.lastQuote = ts`（喂 W4 衰减） |
| **W1 写路径（召回之后、返回之前）** | `index.js:787-802` | 同 query sha1 去重（L791-792）→ 入 `writeQueue`（L794，队列上限 64，L795）→ `drainChain` 异步 drain（L796）→ **10s 封顶等待自己的 drain**（L797-800），超时转后台尽力、本步不阻断 |
| 写侧批处理 | `drain` `index.js:597-636` | 批大小 8（L599）；嵌入批 `embedBatchRaw` `index.js:204-228`：重试 3 次、退避 `150 * 2**(attempt-1)`（L224）；嵌入失败**丢弃该条**不抛宿主（L613-616） |
| 抽取式沉淀（禁生成式摘要，CON-6） | `extractFacts` `index.js:258-294` | 片段 8–240 字（L274）；红线词 `必须\|红线\|禁止\|不得\|严禁\|不许`（L255）→ `locked=true, importance=0.9`（L283-289）；其余确定性赋 0.3–0.9（L280-284） |

**顺序纪律（可机械核验）**：召回（`index.js:684-776`）在写入（`index.js:791-802`）之前执行，注释与代码顺序一致 → 本步写入不遮蔽本步召回。

### 1.3 遗忘淘汰

| 机制 | 代码位置 | 规则 |
|---|---|---|
| 同 hash 静默去重 | `putWithMerge` `index.js:376-378` | 已在 active → 不写（防自引用写风暴） |
| **新者胜** | `index.js:380-397` | 同 embedModel 内 `cosine ≥ 0.92` → 旧条 `markStale('superseded')` + `trace('evict')`（L389-394）；跨模型向量不可比 → 不得 stale（L384-385） |
| 水位淘汰 | `maybeEvict` `index.js:427-453` | active > `highWater`(64) 时，淘汰 `effImp < 中位数` 且非 locked 的条目，直到 ≤ `lowWater`(48)（L434-441） |
| 红线免疫 | `index.js:437` | `.filter((r) => !r.locked && ...)` |
| 有效重要度衰减 | `effImp` `index.js:364-371` | `imp + 0.3 * 0.5**(小时数/6)` —— **0.3 与 6 是硬编码**；`evictionPolicy.quoteBoost` / `boostHalfLifeH` 键存在（`index.js:69`、`config/cognition.json:13-14`）但**代码未读取** → **[静态推论] 改这两个键不生效**（未运行验证 → 证据不足，见 §4 缺口 2） |
| 淘汰 ≠ 删除 | `markStale` `index.js:346-354` | 只 append `op:stale` 行；物理行保留（R-09 可审计） |
| 触发时机 | `index.js:633`（drain 末尾） | 写侧异步，不在热路径 |

### 1.4 config 单入口（C5）

| 断言 | 证据 |
|---|---|
| 解析链三候选 | `loadConfig` `index.js:80-102`：`$COG_CONFIG` → `$DSH_HOME/config/cognition.json` → `/home/cx/dptest/config/cognition.json`（L81-85） |
| 11 冻结键 | `BUILTIN` `index.js:60-72`；`FROZEN_KEYS = Object.keys(BUILTIN)` `index.js:73` |
| 缺键 → warn + 内置兜底，不阻断宿主 | `index.js:90-94`；解析失败 → warn 继续下一候选 `index.js:97-99`；全缺 → `Object.assign({}, BUILTIN, {__path:'(builtin)'})` `index.js:101` |
| 改值生效方式 | `cfg = loadConfig(...)` 在 `apply()` 内（`index.js:560`）→ 插件加载时读一次；与 C5「改值 → 重启宿主」一致 |
| `enabled=false` → 静默 no-op，不产生任何 trace | `index.js:561-564` |

**内置基线 vs 发货配置不一致（真实矛盾，需修注释）**

| 键 | `config/cognition.json` | `BUILTIN`（index.js:60-72） | 文件头注释（index.js:15-17） |
|---|---|---|---|
| topK | **4**（L5） | 8（L64） | 写「topK=8」 |
| scoreThreshold | **0.65**（L6） | 0.7（L65） | 写「0.70」 |
| embedModel | **bge-m3**（L8） | nomic-embed-text（L67） | 写「nomic-embed-text」（L15） |

→ 发货值（4 / 0.65 / bge-m3）是 TR2 寻参 + TR3 换模型决策的产出（证据：`tools/cog-tr2/golden/RESULT-golden.json`、`tools/cog-tr3/RESULT-golden-tr3-final.json`）；**注释与 BUILTIN 落后于发货配置**，属文档债，不是运行时矛盾（运行时以 `loadConfig` 结果为准）。

---

## L2 · 契约层

### 2.1 decision 契约

| 字段 | 位置 | 语义 |
|---|---|---|
| `decision.kind` | `index.js:646` | 仅 `enter` 参与认知层；其它 kind 原样返回 |
| `decision.messages` | `index.js:659` | 读侧输入（数组） |
| 返回 `{kind:'enter', messages:[...]}` | `index.js:775` | 追加注入消息，不改写既有消息 |
| 注入消息 `id` | `index.js:738` | `'cog-inject-' + Date.now().toString(36)` |
| 注入消息 `role` | `index.js:739` | `'user'` |
| 注入消息 `content` | `index.js:740` | `[{type:'text', text: 可信来源提示 + [COG…] 块}]` |
| 注入消息 `source` | `index.js:545-547` | `{kind:'plugin:cognition', form:'recall'}`（0.2 v4 producer-owned；0.1 旧形见注释 L543） |

### 2.2 trace 事件契约（C6 五事件流）

基础字段（每条事件强制）：`index.js:129-140` → `ts / event / eventId / sourceStep / score / injectedTokens`（无关值 = null / 0）。

| 事件 | 位置 | 字段 |
|---|---|---|
| `write` | `index.js:416-423` | eventId, sourceStep, sessionId, textLen, locked, superseded |
| `evict` | `index.js:389-394`（superseded） / `index.js:443-448`（trim） | eventId, sourceStep, reason, newId / importance |
| `recall` | `index.js:744-755` | eventId, sourceStep, **score**, topK, threshold, **hits**, pool, sessionId, query, costMs |
| `inject` | `index.js:756-766` | **eventId**, sourceStep, **score**, **injectedTokens**, **sourceSession**, query, **hits**, costMs, ts |
| `skip` | `index.js:679`（正常降级） / `index.js:783`（兜底 catch） | reason, sessionId, queryLen + extra |

**任务要求的 5 字段落位核对**：`injectedTokens`(L760) / `hits`(L763) / `score`(L759) / `eventId`(L757) / `sourceSession`(L761) —— 全部在 `inject` 事件内；`recall` 事件**不含** `injectedTokens`（静态事实，非缺陷，但契约文档若写「每条事件含 injectedTokens」则与 L129-140 的默认 0 语义需区分）。

### 2.3 skip reason 枚举（代码实际 5 值）

| reason | 触发条件 | 位置 |
|---|---|---|
| `no_hit` | 空 query / 空库 / 无命中 / 预算裁剪后为空 | `index.js:685, 697, 724, 729` |
| `timeout` | 查询嵌入超顶；检索后二次时延门 | `index.js:691`（isTimeout 分支）、`index.js:731` |
| `embedding_unavailable` | 嵌入端点不可用/返回空 | `index.js:691` |
| `store_error` | 任何未预期异常兜底（原样放行宿主 decision） | `index.js:783` |
| `model_mismatch` | active 池内全部向量不可比（换模型/换维度/存量无标签） | `index.js:710-722`（批注 #10/#11 落地） |

**不一致**：文件头「降级契约」`index.js:30-33` 只列 4 个 reason（无 `model_mismatch`）→ 注释落后于代码。

### 2.4 预算档位

| 断言 | 证据 |
|---|---|
| 唯一生效键 `injectBudgetTokens` | `config/cognition.json:3` = 4096；`index.js:62`；消费点 `index.js:728` `trimBudget(ret.hits, Number(cfg.injectBudgetTokens) \|\| 4096)` |
| 裁剪算法 | `index.js:524-540`：header 估算（L527）+ 逐条估算（L529）；**单条超预算仍保留**（L531-535）→ 预算是「软顶」，不是硬截断 |
| token 估算口径 | `estTokens` `index.js:177-192`：CJK ≈ 1 字/token，其余 ≈ 4 字/token；非真 tokenizer → 预算判定存在系统误差（实测 marathon 顶值 4073 vs 配置 4096，见 `tools/cog-tr2/TDCP-TR2.md` §三） |
| 档位上限 8192 | **代码中无 8192 常量**（grep 实测 = 0 命中）→ 8192 是 TR1 R-COG-07 冻结档位，证据靠实测（`tools/cog-tr2/mech/RESULT-marathon.json`：baseline 4073 / hardcap 8125）；当前代码只保证「≤ 配置值」 |
| `budgetProfile`（config:4） | 代码中仅出现在 `BUILTIN` `index.js:63`，**无任何读取点** → **[静态推论] 档位切换靠数值，profile 键当前无功能**；证据不足（未运行验证） |

---

## L3 · 数据层

### 3.1 store 行 schema（实测行，构造点 `putWithMerge` `index.js:398-414`）

| 要求字段 | 实际字段名 | 位置 | 说明 |
|---|---|---|---|
| id | `eventId` | `index.js:399`（`randomUUID()` L374） | UUID，不是行序号 |
| ts | `createdAt` | `index.js:405` | ISO 8601 |
| text | `text` | `index.js:402` | 抽取式片段 8–240 字 |
| vec | `vec` | `index.js:410` | 写入时刻向量；无向量则 `null` |
| importance | `importance` | `index.js:404` | 0.3–0.9（`extractFacts` L280-284）；红线条 = 0.9 |
| state | `state` | `index.js:406` | `'active'`；`'stale'` 由 `op:stale` 折叠（`index.js:316-321`） |
| origin | `origin` | `index.js:408` | 恒 `'user'`（R-14：origin ≠ compaction-summary） |
| （额外） | `op` / `sessionId` / `stepId` / `hash` / `locked` / `agentId` / `embedModel` / `embedDim` / `lastQuote` | `index.js:343, 400-401, 403, 407, 409, 411-412, 413` | stale 行另带 `staleReason` / `staleAt`（`index.js:319-320`） |

实测样本行（仓内唯一真实 store）：`tools/cog-tr2/smoke/home-s3/data/cognition.jsonl`（1 行，`vec` 维度 768 = nomic 时代，**无 `embedModel`/`embedDim` 标签**）。

### 3.2 真源路径

| 项 | 声明 | 解析 | 本机实测 |
|---|---|---|---|
| store | `config/cognition.json:16` `"$DSH_HOME/data/cognition.jsonl"` | `HOME = process.env.DSH_HOME \|\| ~/.dsh`（`index.js:75`）+ `resolveTok`（`index.js:76-78`） | 本会话 `DSH_HOME=/home/cx/.dsh-02` → `/home/cx/.dsh-02/data/cognition.jsonl` **不存在**（`ls` 实测）；`/home/cx/.dsh/data/cognition.jsonl` 亦不存在 → **当前存量 = 0** |
| trace | `config/cognition.json:17` `"$DSH_HOME/logs/cognition"` | `makeTracer.fileFor` `index.js:113-125` → `trace-YYMMDD.jsonl`（按本地日期分文件，目录自动 mkdir） | `/home/cx/.dsh-02/logs/cognition` **不存在**（`ls` 实测）→ 该宿主未加载认知插件，无运行 trace |

> 「存量 = 0」结论只对 `DSH_HOME=/home/cx/.dsh-02` 成立；仓内 smoke home 有样本行（见 3.1）——与 `QA-TR2-018` 的口径一致，不能写成「全机无存量向量」。

### 3.3 append-only 纪律

| 断言 | 证据 |
|---|---|
| 唯一写原语是 append | `makeStore.append` `index.js:328-331`（`appendFileSync`，无 `writeFileSync`/truncate） |
| 两原语：`op:put` / `op:stale` | `index.js:343`（put）；`index.js:352`（stale）；折叠重放 `reload` `index.js:302-327` |
| 无删除路径 | 全文件 grep `delete\|unlink\|remove\|truncate` **实测 = 0 命中** |
| 单行损坏不判死 | `index.js:322-324`（catch 跳过该行） |
| 物理保留 = 可审计（R-09） | 淘汰只置 state（`index.js:346-354`）；实测「物理消失 = 0」见 `tools/cog-tr2/TDCP-TR2.md` §三「淘汰」行 |
| trace 同样 append-only | `index.js:141` `appendFileSync(fileFor(ts), ...)`；写失败只 warn 不阻断（`index.js:142-144`） |

### 3.4 向量可比性契约（批注 #10/#11 落地，当前代码）

| 断言 | 证据 |
|---|---|
| 写侧落 `embedModel` / `embedDim` | `index.js:411-412` |
| 读侧判定不可比 | `vecComparable` `index.js:153-161`（无标签 → `unlabeled`；模型不同 → `model_diff`；维度不同 → `dim_diff`） |
| 不可比行计数留痕 | `index.js:464, 472-477, 492` |
| 全部不可比 → 不注入并留痕 | `index.js:710-722` `skip(model_mismatch)` |
| 跨模型不得 stale 旧条 | `index.js:384-385` |

**缺陷 → 已修复（留痕，两版本对照）**
- 在 03:36 版本（`5f73ce94`）：`drain()` 传给 `putWithMerge` 的 meta（`index.js:620-625`）**不含 `embedModel`/`embedDim`** → `index.js:411` 落 `embedModel: null` → 按 `index.js:155` 判定为 `unlabeled` → 新写入行不可召回，若池内全部如此则走 `skip(model_mismatch)`（`index.js:710-722`）。探针 `/tmp/cog-hld-probe.mjs`（drain 形态 meta 调 `_internal.putWithMerge`）实测落盘行：`"embedModel":null,"embedDim":3`。
- 在 05:00 版本（`f32a948f`，826 行）：meta 已补 `embedModel: cfg.embedModel`（`index.js:625`）、`embedDim: dim != null ? dim : vec.length`（`index.js:626`）。复测探针 `/tmp/cog-hld-probe2.mjs` → 落盘 `"embedModel":"bge-m3","embedDim":3` ✅。
- **未跑端到端**：探针只验证写侧标签落盘，读侧 `skip(model_mismatch)` 路径与真实嵌入端点（bge-m3 @11434）的端到端行为未验证 → 证据不足项见 §4。

---

## 4. L4 · 部署与运行时拓扑

> **编号说明**：本节为新增 L4；原 §4「未决缺口」顺延为 **§5**。
> **本节指纹（实测）**：`plugins/cognition/index.js` 在 L4 补写过程中被并发修改两次 —— 05:46 版本 **826 行 / sha1 `fe46a45f56523c0fe4a967364acf61e8c2f1ec92`**（本节行号锚点以此版本实测），07:25 复测已是 **835 行 / sha1 `eb74060a974c11991988015868f4deb3807c21a7`**（mtime 2026-10-06 07:25:12）。关键锚点漂移：挂点 L640 → **L710**；`retrieveTimeoutMs` 消费 L690 → **L760**；`AbortSignal.timeout` L238 → **L247**；`model_mismatch` L714 → **L784**；`trimBudget` 调用 L730 → **L812**；`appendFileSync(path…)` L330 → **L339**；`enabled === false` L561 → **L631**。故每条引用同时给**函数名锚点**，行号漂移时以函数名为准（§5 缺口 7）。实测时间戳统一为 **2026-10-06 06:49–07:28 CST**。
> **纪律**：每条断言给「来源命令」或「文件:行号」；未跑验证的写 **[静态推论]**；无法实测的写「不可实测」（见 §4.7）。

### 4.1 拓扑总览（实测进程图）

```text
                        ┌─ 挂点进程：node pid 661  dsh web :3081（RSS 117.0 MiB @07:04）
                        │    ctx.on('agent/pre-step')  index.js:640（grep -c 'ctx.on(' = 1）
   会话 / 多 agent ─────┤    读侧：1× query embed（同步，硬顶 200 ms）
                        │    写侧：drainChain 串行 → 批 8 → 重试 3（退避 150/300/600 ms）
                        ├─► 127.0.0.1:11434  ollama pid 444 → bge-m3（dim 1024）      [GPU]
                        ├─► $DSH_HOME/data/cognition.jsonl      appendFileSync（无锁）
                        └─► $DSH_HOME/logs/cognition/trace-YYMMDD.jsonl（mkdir 自动）

   共享资源：GPU 24,564 MiB（free 938 MiB @07:04）│ RAM 35.23 GiB（available 2.21 GiB）│ swap used 8.10 GiB
   推理侧：  strata pid 4741 RSS 24.0–28.3 GiB ──► python pid 4731 :8080 /props total_slots=1（单序列 FIFO）
```

### 4.2 挂点进程与 config 加载路径（实测）

| 断言 | 实测值 | 来源命令 / 行号 | 时间戳 |
|---|---|---|---|
| 挂点唯一、不越红线 | `ctx.on('agent/pre-step', ...)` 全文件 `grep -c "ctx.on("` = **1**；`grep -c "llm/stream\|agent/request"` = **0** | `plugins/cognition/index.js:640`；复算 `grep -c 'ctx.on(' plugins/cognition/index.js` | 07:03 |
| 挂点所在进程 | node **pid 661** `dsh web --host 127.0.0.1 --port 3081 --no-open --trusted-host auth.agent-jianghu.online`，RSS 119,952 KB = **117.0 MiB**；同机另有 pid 634 `dsh web --port 3080`（RSS 12,232 KB = 11.9 MiB） | `ps -o pid,rss,cmd -p 661,634`；`ss -ltnp \| grep 3081` → `node pid=661 fd=21` | 07:04:52 |
| **插件当前未加载到任何宿主** | 生效 profile `/home/cx/.dsh-02/profiles/web/cordis.patch.yml` 只 insert 3 个插件：`./plugins/cursor-provider.js`（L9）、`./plugins/lossless-input-compress.js`（L15）、`@vcompany/dsh-tool-media`（L21）；`grep -rn cognition /home/cx/.dsh-02/profiles/` = **0 命中**；`grep -c cognition /home/cx/.dsh-02/web.log` = **0**；`/home/cx/.dsh-02/logs/cognition` 不存在 | 上述命令（实测输出） | 06:55 |
| 插件有身份但未挂 profile | `plugins/cognition/package.json`：`@vcompany/cognition` `0.2.0-tr2`，`main: ./index.js`，`dsh.plugin.name: "cognition"` | `cat plugins/cognition/package.json` | 06:55 |
| config 实际命中候选 | 三候选（`index.js:90-93`，835 行版本）：`$COG_CONFIG` → `$DSH_HOME/config/cognition.json` → `/home/cx/dptest/config/cognition.json`。实测 pid 661 env **无 COG_CONFIG**；`ls /home/cx/.dsh-02/config` → **No such file** ⇒ 若加载，生效 = **第 3 候选 `/home/cx/dptest/config/cognition.json`**（复测 **20 行 / sha1 `1fd08c0993c60a3d950b9e696a335d74b8af36f3`**，mtime 07:28:05；本件起草时 18 行 / `94fc21a4…`） | `tr '\0' '\n' < /proc/661/environ \| grep COG_CONFIG`（无命中）；`ls -la /home/cx/.dsh-02/config`；`sha1sum config/cognition.json` | 06:52 / 07:28 |
| config 键数与 BUILTIN 漂移 | 复测 `BUILTIN` = **13 键**（`index.js:66-80`，新增 `noHitHintThreshold: 3` L79、`noHitHintEnabled: true` L80）；`config/cognition.json` 现含 13 键（含 `noHitHintThreshold: 3` / `noHitHintEnabled: true`）→ 实测 `grep -c noHitHint config/cognition.json` = **2** ⇒ 当前无 missing-key warn。若 config 落后于 BUILTIN，`loadConfig` 走「warn + 内置兜底」（`index.js:99-102`） | `grep -n "noHitHint" config/cognition.json`；`sed -n '66,80p' plugins/cognition/index.js` | 07:28 |
| HOME 解析 | pid 661 env `DSH_HOME=/home/cx/.dsh-02`；`HOME = process.env.DSH_HOME \|\| ~/.dsh`（`index.js:75`），`resolveTok` 替换 `$DSH_HOME`（`index.js:76-78`） | `tr '\0' '\n' < /proc/661/environ \| grep DSH_HOME` | 06:52 |
| 改值生效方式 | `cfg = loadConfig(...)` 只在 `apply()` 内读一次（`index.js:560`）→ 改 config 需重启宿主 pid 661；重启断当前会话（同类口径见 `PERF-incident-appendix.md` §6.1「生效需改 preset + 重启 3081」） | 静态 + 附录 §6.1 | — |

### 4.3 嵌入端点（实测）

| 项 | 实测值 | 来源命令 | 时间戳 |
|---|---|---|---|
| endpoint | `http://127.0.0.1:11434`（`config/cognition.json:7`）；`ss -ltnp` → `LISTEN 127.0.0.1:11434 users:(("ollama",pid=444))` | `ss -ltnp \| grep 11434` | 06:49 |
| 端点版本 | Ollama **0.33.2** | `curl -s http://127.0.0.1:11434/api/version` | 06:49 |
| 模型 | `bge-m3`（`config/cognition.json:8`）；`/api/ps`：`bge-m3:latest` 566.70M / F16 / size 664,000,265 B = **633.2 MiB**，`size_vram` 同值（全量常驻显存），`context_length 8192` | `curl -s http://127.0.0.1:11434/api/ps` | 06:49 |
| 同时常驻的嵌入模型 | **2 个**：bge-m3 633.2 MiB + `nomic-embed-text:latest` 323,150,151 B = **308.2 MiB**（两者 `size_vram` = `size`）→ 声明显存合计 **941.4 MiB** | 同上 | 06:49 |
| 向量维度 | bge-m3 → **1024**；nomic-embed-text → **768**（直接决定 §3.4 可比性：跨模型行不可比） | `curl -s .../api/embed -d '{"model":"bge-m3","input":"x"}' \| python3 -c "import sys,json;print(len(json.load(sys.stdin)['embeddings'][0]))"` | 06:52 |
| 单条 query embed 延迟 | 连续 3 次：**213 ms → 104 ms → 43 ms**（warm-up 递减）；批 8：**202 ms** | `curl -s -o /dev/null -w "%{time_total}s\n" .../api/embed -d '{"model":"bge-m3","input":"认知层检索查询"}'` | 06:52 |
| 显存余量 | GPU total 24,564 MiB / used 23,201 MiB / **free 938 MiB** / util 0% | `/usr/lib/wsl/lib/nvidia-smi --query-gpu=memory.total,memory.used,memory.free,utilization.gpu --format=csv,noheader` | 07:04 |

**运行时结论（可机械核验，不是推论）**
1. 声明常驻显存 941.4 MiB > 当前 GPU free 938 MiB ⇒ 嵌入端点与 256K 推理（expert cache 12.73 GiB VRAM，`PERF-incident-appendix.md` §2.4）争用同一 GPU，**余量已耗尽**。
2. 首条 embed 213 ms > `retrieveTimeoutMs` 200 ms（`config/cognition.json:9` → `index.js:690` → `AbortSignal.timeout` `index.js:238`）⇒ 半冷端点下 D3-a 的 200 ms 门会触发 `skip(timeout)`（`index.js:692-693`）。实测延迟与配置门**几乎等宽**，这是 L4 的核心硬约束。

### 4.4 store / trace 真实路径与存量（实测）

| 项 | 声明 | 解析后绝对路径 | 实测 | 来源命令 |
|---|---|---|---|---|
| store | `config/cognition.json:16` `$DSH_HOME/data/cognition.jsonl` | `/home/cx/.dsh-02/data/cognition.jsonl` | **不存在 → 当前存量 0 行**；父目录 `/home/cx/.dsh-02/data` 亦不存在；首次写入时 `mkdirSync(dirname(path), {recursive:true})`（`index.js:329`）会创建 | `ls -la /home/cx/.dsh-02/data/cognition.jsonl` → `No such file or directory` |
| trace | `config/cognition.json:17` `$DSH_HOME/logs/cognition` | `/home/cx/.dsh-02/logs/cognition/trace-261006.jsonl`（`fileFor` `index.js:113-125`，按本地日期分文件，`mkdirSync` L122） | **不存在 → 无运行 trace**（与 §4.2「未加载」一致） | `ls -la /home/cx/.dsh-02/logs/cognition` → `No such file or directory` |
| 兜底路径 | `HOME = DSH_HOME \|\| ~/.dsh`（`index.js:75`） | `/home/cx/.dsh/data/cognition.jsonl` | `/home/cx/.dsh` 存在，但 `data/` 与 `logs/cognition` 均不存在 → 兜底宿主**存量亦 0** | `ls -la /home/cx/.dsh/data` → `No such file or directory` |
| 降级信号文件（新增运行时产物） | `tracePath` 目录下 `degrade.jsonl`（`degradeFile` `index.js:575-576`；写点 `index.js:611-614`，`mkdirSync` + `appendFileSync`） | `/home/cx/.dsh-02/logs/cognition/degrade.jsonl` | **不存在 → 存量 0**（与「未加载」一致）。触发条件：进程内连续 `no_hit` ≥ `noHitHintThreshold`（复测 BUILTIN L79 = 3；config 现含该键 = 3）；计数为**进程内**状态，宿主重启归零（`degradeState` `index.js:566`） | `ls -la /home/cx/.dsh-02/logs/cognition`；`grep -n "degradeFile\|degradeState" plugins/cognition/index.js` | 07:28 |
| 仓内唯一真实样本 | `tools/cog-tr2/smoke/home-s3/data/cognition.jsonl` | **1 行**（`wc -l` 实测），vec dim 768（nomic 时代），无 `embedModel`/`embedDim` 标签 | 若该 home 被用作 `DSH_HOME`：读侧按 `vecComparable`（复测 `index.js:162-170`）判 `unlabeled` → 不可比 → 全池不可比则 `skip(model_mismatch)`（复测 `index.js:784`） | `wc -l tools/cog-tr2/smoke/home-s3/data/cognition.jsonl` |

> 「存量 0」的成立范围：`DSH_HOME=/home/cx/.dsh-02` 与兜底 `~/.dsh` **两个路径都实测为 0**；不能写成「全机无存量向量」（仓内 smoke home 有 1 行样本，见 §3.1）。

### 4.5 运行时资源约束与争用降级（实测数字）

| 约束 | 实测值 | 来源 | 时间戳 |
|---|---|---|---|
| strata 主进程 RSS | **24.0 – 28.3 GiB** 动态波动（同一进程 20 分钟差 4.3 GiB）；本会话复测 26,220,856 KB = **25.0 GiB** | `PERF-incident-appendix.md` §2.1（10 个采样）；复算 `ps -o rss,cmd -C strata` | 附录 03:19–04:13；复测 07:04:52 |
| 系统内存 | total **35.23 GiB** / used 32.32 / free 0.69 / **available 2.91 GiB** / swap used **8.58 GiB** | 附录 §2.2（`free -b`） | 04:13:44 |
| 本会话复测 | total 35.23 GiB / used 33.02 / **available 2.21 GiB** / swap used **8.10 GiB** | `free -b` | 06:49 / 07:04 |
| 内存压力 PSI | `some avg10 0.60 – 5.73`（附录 §2.2 三采样）；复测 `some avg10 3.79 / avg60 6.99 / avg300 7.22`，`full avg10 3.41` | 附录 §2.2；复测 `cat /proc/pressure/memory` | 07:04 |
| GPU | total 24,564 / used 22,427 / **free 1,712 MiB**（附录 §2.3）；复测 used 23,201 / **free 938 MiB** | 附录 §2.3；复测 nvidia-smi | 04:13 / 07:04 |
| 推理并发 | `total_slots = 1`（单序列 FIFO，非真并行）；`n_ctx 262144`；`model_alias qwen3.8-flash-next-q2_0` | `curl -s http://127.0.0.1:8080/props`（附录 §2.4 同口径）；本会话复测 | 06:49 |
| 认知层自身内存增量 | **[静态推论]** active 池 ≤ `highWater` 64（`config/cognition.json:11`）× 1024 dim × 8 B ≈ **512 KB** 向量 + JSON 行；宿主 pid 661 RSS 117 MiB ⇒ 认知层增量在 MB 量级，不是内存主因 | `index.js:427-453`（水位）+ config:11；**未实测**（插件未加载） | — |

**争用风险链（实测 → 结论）**

1. **显存**：bge-m3 常驻 633.2 MiB（`/api/ps` `size_vram`）与 strata 256K 推理（expert cache 12.73 GiB VRAM + `--vram-reserve-mib 700`，附录 §2.4）争用同一 GPU；当前 free 仅 938 MiB，而 `/api/ps` 声明两个嵌入模型合计 941.4 MiB ⇒ 余量已耗尽。再加载第三个模型或 27B 换载即复现附录 §2.6 的「变体互踢」（Oct 3 全天 `-c 98304` **51** 次 / `-c 65536` **50** 次）。
2. **内存**：available 仅 2.21–2.91 GiB，swap 已用 8.10–8.58 GiB，PSI `full avg10 3.41` ⇒ 任何常驻增量都落在压力区；store 是 append-only 无压缩（§3.3），reload 读整文件（`index.js:302-335` `readFileSync`）→ 行数增长使 reload 成本线性上升 **[静态推论]**。
3. **时延**：嵌入实测 43–213 ms 与 200 ms 门几乎等宽 ⇒ 高负载时段读侧大概率 `skip(timeout)`，认知层退化为「该步不注入」，宿主语义不变（降级契约 `index.js:31-33`）。

**已实现的降级策略（逐条给行号，均为代码事实）**

| 策略 | 机制 | 位置 |
|---|---|---|
| 读侧硬顶 | `retrieveTimeoutMs` 200 ms → `AbortSignal.timeout(deadlineMs)` | `config/cognition.json:9` → `index.js:690` → `index.js:238` |
| 检索后二次时延门 | `Date.now()-t0 > retrieveTimeoutMs` → `skip(timeout, why:'gate_after_retrieve')` | `index.js:732-733` |
| 端点不可用 | `skip(embedding_unavailable)`，不抛宿主 | `index.js:693` |
| 写侧异步、非热路径 | 批 8（`index.js:599` `splice(0,8)`；切片 `index.js:607-608`）；重试 3 退避 150/300/600 ms（`index.js:224`）；嵌入失败**丢弃该条**不抛宿主（`index.js:612-614`） | — |
| 队列上限 | `writeQueue > 64` 截断 | `index.js:799` |
| 本步等待封顶 | `Promise.race([drainChain, setTimeout(10000)])` → 超时转后台，本步不阻断 | `index.js:801-805` |
| 冷启动外置 | 加载时 keep-warm 预热（`AbortController` 1500 ms，失败不阻断） | `index.js:572-589`（`ctrl` L575，`timer` L576） |
| 运行时熔断 | `enabled=false` → 静默 no-op，不产生任何 trace | `index.js:561-564` |
| 预算软顶 | `injectBudgetTokens` 4096 → `trimBudget`；单条超预算仍保留（`index.js:532`） | `config/cognition.json:3` → `index.js:730` → `index.js:524-540` |

**未实现、建议项（标注为建议，非代码事实，未跑验证）**：GPU free < 1 GiB 时显式 unload 其一嵌入模型（当前 `/api/ps` 显示 bge-m3 + nomic 同时常驻，而 config 只用 bge-m3）；或临时 `enabled=false` 熔断（`index.js:561-564`）。

### 4.6 单实例 / 多会话：并发写风险来源（实测）

| 断言 | 实测证据 |
|---|---|
| 推理侧单实例 | `curl -s http://127.0.0.1:8080/props` → `"total_slots": 1`（复测 06:49；附录 §2.4 同值）⇒ 多会话在推理侧串行 |
| 宿主侧存在两个 dsh web 实例 | `ps -o pid,rss,cmd -p 634,661`：pid 661（:3081，RSS 117.0 MiB，env `DSH_HOME=/home/cx/.dsh-02`）、pid 634（:3080，RSS 11.9 MiB，env 中**无** `DSH_HOME` → 按 `index.js:75` 兜底 `~/.dsh`）⇒ 若两者都加载认知插件，写路径指向**不同** store（`.dsh-02/data/…` vs `.dsh/data/…`）；实测两者都不存在 → 各自存量 0。「同一 store 被两进程写」需同一 `DSH_HOME` 才成立（未实测） |
| 进程内状态无会话隔离 | `lastExtracted` Map / `injectedIds` Set / `writeQueue` / `store.recs` 均为模块级单例（`index.js:592-595`、`index.js:301`）⇒ 同一宿主进程内多会话共享同一池与同一去重集 |
| 同进程内写是串行 | `drainChain = drainChain.then(() => drain(log))`（`index.js:800`）→ 同一进程内写为串行链，不是并发写 |
| 无文件锁 | `appendFileSync(path, ...)`（`index.js:330`）无 flock；跨进程并发写实测：`tools/cog-tr3/concurrency-write-safety.py` 6 份 run 日志（`concurrency-run*.log`），**C1–C4 全部 PASS，脚本 exit 0**（复算 `tail -1 tools/cog-tr3/concurrency-run.log` → `exit_code = 0`；独立校验 AG live 复跑亦 exit 0）。**回改留痕**：本句早期版本写「C1 与 C4 FAIL，exit 1」，源于脚本早期版本把行数等式计入 C4；2026-10-06 05:53 版本后 c4_pass 定义为「锁测试退出码全 0 + 锁测试内 C2/C3」，行数等式归 C1 单独留痕 → 该句已失实，已回改 |
| 结论 | 认知层并发写风险 = **跨宿主进程 / 跨实例** 的 append 交错，而非同进程内；当前因插件未加载 + 存量 0，该风险**未实际发生**（实测无 store、无 trace） |

### 4.7 不可实测项（如实报告）

1. **插件加载后的真实 RSS / 延迟增量**：插件未挂到任何 profile（§4.2）→ 无法实测，只能给静态推论。
2. **端到端召回**（真实 bge-m3 @11434 + 真实 store + 真实宿主挂点）：未跑 → 证据不足（§5 缺口 4 仍未闭环）。
3. **单进程显存归因**：WSL `nvidia-smi --query-compute-apps` 返回 `[N/A]`（附录 §2.3 / §3 FAIL 项）→ 只能报总量。
4. **嵌入端点在 strata 高负载下的延迟分布**：只测 warm 3 次（43–213 ms），未测并发/高负载 p90。
5. **宿主会话并发度**：`total_slots=1` 是推理前端 `/props` 口径，不等于宿主 agent-loop 的并发步数；后者未实测。
6. **store 增长后的 reload 成本**：静态推论（`index.js:302-335` 整文件 `readFileSync`），无真实存量可测。

---

## 5. 未决缺口 / 证据不足清单（如实报告）

1. **`budgetProfile` 无消费**：键存在（`config/cognition.json:4`、`index.js:63`），无读取点 → 「档位」目前只有数值口径，无代码语义。**证据不足**（未运行验证）。
2. **`evictionPolicy.quoteBoost` / `boostHalfLifeH` 未被 `effImp` 读取**：`index.js:368` 硬编码 `0.3` 与 `6`；grep 实测这两个键在代码中除 BUILTIN 定义外无引用 → 改配置不生效 **[静态推论]**，未跑 A/B。
3. **8192 硬顶无代码常量**：grep `8192` = 0 命中；上限靠实测（marathon 8125）→ 契约文档若写「硬顶」需注明是「配置值上限」而非代码常量。
4. **embedModel 标签缺陷已修复，但端到端未验证**：写侧标签落盘已实测（探针 2：`bge-m3`/dim 3）；读侧 `skip(model_mismatch)` 与真实嵌入端点（bge-m3 @11434）的召回行为未跑 → **证据不足**。
5. **真源 store/trace 目录本机不存在** → 「当前真源行数」= **0**（实测：`/home/cx/.dsh-02/data/cognition.jsonl` 与兜底 `/home/cx/.dsh/data/cognition.jsonl` 均不存在，见 §4.4）；不能写成「全机无存量向量」（仓内 smoke home 有 1 行样本，§3.1）。
6. **并发写原子性已验证**：`appendFileSync`（`index.js:330`）无文件锁；`tools/cog-tr3/concurrency-write-safety.py` 已交付并含两组锁测试（real-locked 走真实写路径 + chunked-locked 对照），6 份 run 日志末行均为 `exit_code = 0`，C1–C4 PASS；独立校验 AG live 复跑亦 exit 0 → R-COG-17 判定转 ✅（待总裁逐条确认）。**残留**：压力轮 4×50 中锁测试内行数 delta=201（put=200 + stale=1），说明「行数 = 前值 + 写入数」需按 `op:put`/`op:stale` 原语分解，该口径已回写 `docs/ipd/TR2/02-FEATURE-SR-AR分解表.md` SR-14。
7. **行号漂移风险**：`plugins/cognition/index.js` 正在被并发修改（本件起草时 820 行 / `5f73ce94…`，05:00 复核 826 行 / `f32a948f…`）。L4 补写时复测 = **826 行 / sha1 `fe46a45f56523c0fe4a967364acf61e8c2f1ec92`（mtime 2026-10-06 05:46:19）**，挂点 L640、`model_mismatch` L714。后续引用需重新核对，以函数名锚点为准。
8. **L4（部署/运行时拓扑）已补齐**：见 **§4**（2026-10-06 补写，每条断言带「来源命令」或行号）。基线要求 L1–L4（`vcompany-ref/03-ipd/TR1-检查单_草案.md:28` 必过项「架构：L1–L4」；`vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:99` G-ARCH-L1 关键词表）→ 该条从「未写」变为「已写、待评审」。仍遗留：§4.2 实测「插件未挂到任何 profile」⇒ §4 描述的是**声明拓扑**，运行时端到端行为未实测（§4.7 项 1/2）。`docs/cog/PDCP-裁剪表.md` 第 9 行（G-ARCH-L1）与 §未决缺口第 1 行「只到 L3」需同步更新（本任务范围只改 HLD，未改裁剪表）。
9. **G-ARCH-L1 关键词缺口已补齐（2026-10-06 08:0x）**：见新增 **§6**（L1 域 / L2 编排 / L3 运行时 Adapter + §1.1 数据流 / §1.2 动态执行·静态契约·状态带），逐条带行号与实测 grep。§0.1–0.3 是口径对照表，§6 是**代码事实级**落位；两处口径冲突见 §6.8（已校正）。**残留（不可消除，如实报告）**：gate 脚本 `qa-arch-doc-l1.py` 的 `ROOT` 硬编码指向 vcompany monorepo，扫描对象是 `docs/03-ipd/TR1-领域架构与运行时_V1.md`，本 HLD 不在其扫描路径 → 本节的关键词补齐**不能**使该脚本对本文件生效（QA-TR1-001 根因未变）；脚本实际输出见 §6.7。

---

## 6. Gate 关键词落位 · 逻辑视图 L1 域 / L2 编排 / L3 运行时 Adapter（含 §1.1 数据流 / §1.2 动态执行·静态契约·状态带）

> **为什么补**：独立校验 AG 实测 G-ARCH-L1 的 REQUIRED 关键词在本 HLD 中 grep = 0（记录见 `docs/cog/PDCP-裁剪表.md:65`）；检查单必过项还要求「§1.1 数据流 + §1.2 动态执行/静态契约/状态带」（出处 `docs/ipd/TR1-检查单_草案.md:28`）。本节用**真实代码事实**逐条落位，不为了关键词虚构实现（见 §6.4）。
> **本节锚点指纹（实测）**：`plugins/cognition/index.js` = **929 行 / sha1 `8e8f46789de309139b5a25dfba003dd98860a153`**（mtime 2026-10-06 07:31:01）。该文件仍在被并发修改，行号漂移时**以函数名为准**（同 §4 口径）。
> **编号说明**：§1.1/§1.2 已被「挂点」「注入路径」占用且被 QA 缺陷记录引用，改名会断追溯链；本节以「检查单口径映射」形式补齐，对应关系见 §6.5/§6.6。

### 6.1 L1 域 · 认知层的域边界（四个子域 + 边界外清单）

| 子域（L1 域内） | 职责 | 真实代码锚点（函数名 + 行号） | 域边界（明确不做） |
|---|---|---|---|
| **store 域**（持久记忆） | append-only JSONL 折叠重放、active 池、stale 折叠 | `makeStore` `index.js:308-365`；`reload` `311-336`；`append` `337-340`；`active` `341-343`；`put` `351-354`；`markStale` `355-363` | 无物理删除：grep `delete\|unlink\|remove\|truncate` **实测 = 0**；无 `writeFileSync`（**实测 = 0**） |
| **trace 域**（事件留痕） | C6 五事件流落盘 `trace-YYMMDD.jsonl` | `makeTracer` `index.js:119-153`；`fileFor` `122-134`；`trace` `135-153`；基础字段 `138-145`；`appendFileSync` `150`；写失败仅 warn `151-152` | 不阻断宿主步；不读 store |
| **embedding 域**（向量端点调用） | 读侧单条同步 embed（硬顶）、写侧批 embed（重试 3） | `embedQueryRaw` `index.js:239-257`（`AbortSignal.timeout` L247）；`embedBatchRaw` `213-237`（重试循环 L215、退避 L233）；`vecComparable` `162-171`；`cosine` `172-186` | 读侧不重试（L239 无循环）；不生成式摘要（CON-6） |
| **降级域**（可观测信号） | 进程内连续 `no_hit` 计数 → `degrade.jsonl` 一行信号 | `degradeState` `index.js:574`；`degradeThreshold` `576-579`；`degradeEnabled` `580-582`；`degradeFile` `583-585`；`resetNoHitStreak` `587-592`；`noteNoHit` `595-625`（写失败仅 warn `622-624`） | 只写文件，不注入、不阻塞宿主步（INV-5 fail-closed，注释 `index.js:39`） |
| **抽取域**（写侧内容来源） | 句段切分 8–240 字；红线词 → `locked` | `extractFacts` `index.js:267-303`；`REDLINE` `264`；`locked: redline` `298`；`importance` 0.3–0.9 `288-293` | 不调用模型生成摘要（无 LLM 调用路径） |

**域边界外（实测 grep 证据，均为 0 命中）**：不触碰消息改写红线挂点 `llm/stream` / `agent/request`；不实现 `IRuntimeAdapter` / `invokeAsync`（见 §6.4）；插件运行时不读 `MEMORY.md`（grep `MEMORY` = **0**，迁移通道见 §6.5）。

### 6.2 L2 编排 · 挂点编排顺序（逐条带行号 / 函数名）

编排 = 单一挂点内的**瀑布顺序**，顺序即代码顺序，可机械核验：

| # | 编排步骤 | 锚点（`plugins/cognition/index.js`） | 语义 |
|---|---|---|---|
| 0 | 挂点注册（唯一） | `ctx.on('agent/pre-step', ...)` **L718**；全文件 `grep -c "ctx.on("` = **1** | 认知层只挂 `agent/pre-step` |
| 1 | 取宿主 decision | `decision = await next()` **L722**；异常 `throw e` **L724** | 宿主语义不吞（A1 基线） |
| 2 | kind 门 | **L726** `if (!decision \|\| decision.kind !== 'enter') return decision;` | 非 `enter` 原样放行 |
| 3 | 会话/步身份 | **L729-734** | `sessionId` / `stepId` / `agentId` |
| 4 | query 提取 | **L739-755** | 最后一条真 user 消息；`runtime-context` / `plugin:cognition` 排除 |
| 5 | skip 收口函数 | `finish(reason, extra)` **L757-774** | `no_hit` 分支写 trace + 降级计数（L760-767）；其它 reason 仅 trace（L770）；返回原 `decision`（L773） |
| 6 | **retrieve**（读侧） | `runRecall` **L776** → `embedQueryRaw` **L780** → 空库短路 **L787-790** → 在场去重 **L791-799** → `retrieve` **L800**（函数 `retrieve` L468-512） | 池内全部不可比 → `finish('model_mismatch')` **L802-815**；无命中 → `finish('no_hit')` **L816-820** |
| 7 | **trimBudget** | `trimBudget(ret.hits, Number(cfg.injectBudgetTokens) \|\| 4096)` **L824**（函数 L541-557） | 预算软顶；裁剪后为空 → `finish('no_hit', why:'budget')` **L825** |
| 8 | 时延门（检索后二次判定） | **L826-828** | `> retrieveTimeoutMs` → `skip(timeout, why:'gate_after_retrieve')` |
| 9 | 命中归零 + **inject** | `resetNoHitStreak` **L831**；`renderBlock` **L834**；注入消息构造 **L836-841**；`trace('recall')` **L843-857**；`trace('inject')` **L858-868**；引用回温 **L870-873**；交回宿主 **L877** | 追加在消息尾部，不改写既有消息 |
| 10 | 兜底 catch | **L884-887** | 任何意外 → `skip(store_error)` + 原 `decision` |
| 11 | **drain**（写侧，返回之前） | `sha1(query)` **L893**；同 query 去重 **L894-895**；`writeQueue.push` **L896**；队列上限 64 **L897**；`drainChain = drainChain.then(() => drain(log))` **L898**；`Promise.race([...], 10000)` **L899-902**；超时仅 warn **L903** | 召回先于写入 → 本步写入不遮蔽本步召回 |
| 12 | 返回 | **L905** `return result;` | 宿主语义不变 |

> **与校验口径的措辞差异（如实标注）**：口径写「pre-step → retrieve → trimBudget → drain → finish」。代码事实是 `finish()` 是 **skip 收口函数**（L757-774），在召回分支内提前返回原 decision；写侧 `drain` 位于 `return result`（L905）之前、以 10 s 封顶等待自己的 drain（L899-902）。顺序语义一致，函数名与位置如上。

### 6.3 L3 运行时 Adapter · 插件作为 DSH plugin adapter 的契约

认知层不是 vcompany 架构里的 `IRuntimeAdapter`（见 §6.4），但它**是** DSH 运行时（宿主 agent-loop）的一个 plugin adapter，其契约逐条可实测：

| 契约项 | 真实事实 | 来源（可复现） |
|---|---|---|
| **挂点契约** | handler 签名 `(payload, next)`，payload = `{agent, messages, turn, step, signal}`，`next: () => Promise<PreStepDecision>`，dispatch 模式 = **waterfall** | `plugins/cognition/index.js:718`；类型真源 `/home/cx/.local/dsh-02/node_modules/@deepseek-ai/dsh-agent/lib/types/runtime-types.d.ts:304-310`（`@mode waterfall`） |
| **宿主侧调用方** | `this.dispatch.waterfall("agent/pre-step", {messages, ...position, signal}, () => Promise.resolve({kind:"enter", messages:[...claimed, context]}))` | `/home/cx/.local/dsh-02/node_modules/@deepseek-ai/dsh-agent-loop/lib/index.js:911-916`（实测读取） |
| **插件身份契约** | 导出 `apply` / `inject` / `name` / `_internal`；`package.json` `dsh.plugin.name = "cognition"`，`version 0.2.0-tr2`，零依赖 | `index.js:929`；`cat plugins/cognition/package.json`（实测） |
| **config 加载链** | 三候选按序：`$COG_CONFIG` → `$DSH_HOME/config/cognition.json` → `/home/cx/dptest/config/cognition.json`；缺键 → warn + 内置兜底；解析失败 → warn 继续下一候选；全缺 → `Object.assign({}, BUILTIN, {__path:'(builtin)'})` | `loadConfig` `index.js:89-111`（候选 L90-94，缺键 L99-103，解析失败 L106-108，兜底 L110）；`HOME` L84；`resolveTok` L85-87 |
| **冻结键集（静态契约）** | `BUILTIN` 13 键 `index.js:66-81`；`FROZEN_KEYS = Object.keys(BUILTIN)` `index.js:82` | `sed -n '66,81p' plugins/cognition/index.js`；发货配置实测 20 行 / sha1 `1fd08c0993c60a3d950b9e696a335d74b8af36f3` |
| **fail-closed 语义** | ① `enabled === false` → 静默 no-op，不产生任何 trace（`639-642`）；② 宿主 decision 异常不吞（`724`）；③ 内部任何异常 → `skip(store_error)` + 原 decision（`884-887`）；④ trace 写失败仅 warn（`151-152`）；⑤ degrade 写失败仅 warn（`622-624`）；⑥ 写侧嵌入失败 → 丢弃该条不抛宿主（`691-694`）；⑦ store 单行损坏 → 跳过该行不判死（`331-333`） | 逐条行号（同一 929 行版本） |
| **冷启动外置** | 加载时 keep-warm 预热（`AbortController` 1500 ms，失败不阻断） | `index.js:650-667`（`ctrl` L653，`timer` L654） |

### 6.4 `IRuntimeAdapter` / `invokeAsync` / `runtime-invoke`：关系是**消费方（被运行时执行）**，不是实现方

**实测（命令见 §6.7，全部 0 命中）**：`plugins/cognition/index.js` 中 `IRuntimeAdapter` = 0、`invokeAsync` = 0、`runtime-invoke` = 0。

**如实结论（不得虚构实现）**：

1. **认知层不实现 `IRuntimeAdapter`**：没有 `spawn/cancel/health` 接口，也没有 `invokeAsync(req: InvokeRequest): Promise<RunHandle>` 的任何代码路径。实现方是 vcompany 架构中的 OpenClaw spawn 侧（真源 `docs/03-ipd/TR1-领域架构与运行时_V1.md:113-129`：`interface IRuntimeAdapter { … invokeAsync(req: InvokeRequest): Promise<RunHandle> }`；机读契约 `data/schemas/runtime-invoke-v1.schema.json`，其 `description` 逐字为「TR1 frozen: IRuntimeAdapter invokeAsync/invokeSync contract」，`required` = `agentId, prompt, business, traceId`）。
2. **认知层不调用 `invokeAsync`**：它被宿主运行时**调用**——宿主 `agent-loop` 的 `preStep()` 通过 waterfall 派发 `agent/pre-step`（`dsh-agent-loop/lib/index.js:911`），认知层 handler 在该瀑布里返回/透传 `PreStepDecision`。从 vcompany 分层看：认知层是 **L1 域内组件，由 L3 运行时（宿主）执行** → 它是 runtime 契约的**下游消费方（被运行时驱动）**，不是实现方。
3. **它也不消费 `runtime-invoke-v1.schema.json` 的字段**：插件读的是挂点 payload（`agent.session.id` / `step`，`index.js:729-733`），与 schema 的 `agentId/prompt/business/traceId` 无映射；grep 该 schema 路径在认知层代码中 = 0 命中。→ 当前关系是**分层语义上的消费方，代码层无契约耦合**（如实标注，不写成「已对接」）。
4. **两份 runtime-invoke 真源并存（实测）**：vcompany 侧 `data/schemas/runtime-invoke-v1.schema.json`（draft-2020-12，required `agentId/prompt/business/traceId`）与 SmartAG 侧 `/home/cx/smartag/submission/runtime-invoke-v1.schema.json`（draft-07，title「runtime-invoke-v1 (SmartAG adapter)」，required `taskId/traceId/business/task/actor`，`additionalProperties: false`）。两者字段集不一致 → 认知层若将来对接需先裁决哪份为真源。**这是缺口，不是现状**。
5. **可核验的对接建议（非代码事实，未实现）**：若 TR3 需要认知层进入 runtime-invoke 口径，应由宿主把 `traceId` 透传到挂点 payload，认知层在 trace 事件里落 `traceId`（现落 `sourceStep`/`sessionId`，`index.js:138-145`）。

### 6.5 §1.1 数据流（检查单口径映射）

```text
【离线一次性通道（存在，未写入）】
  memory/MEMORY.md（实测 176,691 B，mtime 2026-10-06 07:58）
     └─ tools/cog-migrate-memory.py（DEFAULT_MEMORY 硬编码该路径，脚本 L39；写 put 行，origin:"migration" L462；
        额外落 embedModel/embedDim，与插件 vecComparable 契约一致）
     └─► store.jsonl（op:put）
     实测状态：tools/cog-migrate-memory-run.log 末行 = "RESULT: DRY-RUN-REPORT（有变更，未写入）"，
               entries=555 / store_lines_before=0 / store_sha1=da39a3…（空文件）→ **未落盘**

【运行时主通道（代码事实）】
  宿主 agent-loop preStep() ─► pre-step payload messages   (dsh-agent-loop:911 → index.js:718)
     ├─ 读侧：query 提取(739-755) → embedQueryRaw(780/239) → retrieve(800/468)
     │        → trimBudget(824/541) → renderBlock(834/519) → inject user 消息(836-841)
     │        → trace recall(843) / inject(858) → 引用回温 lastQuote(870-873)
     ├─ 写侧：extractFacts(893-896 → 函数 267-303) → writeQueue(896，上限 64 L897)
     │        → drainChain/drain(898 → 函数 675-716) → embedBatchRaw(687 → 213-237)
     │        → putWithMerge(695 → 382-434) → store append(337-340)
     │        → maybeEvict(713 → 436-462) → markStale(355-363)
     └─ 可观测：store.jsonl（op:put / op:stale 两原语，L324/L325 折叠重放）
                + trace-YYMMDD.jsonl(150) + degrade.jsonl(621，连续 no_hit ≥ 3)
```

| 环节 | 真实落点 | 实测状态 |
|---|---|---|
| 数据流起点（运行时） | 宿主 `pre-step` payload messages（`index.js:739`） | 代码事实 |
| MEMORY.md 的角色 | **离线迁移源**，不是运行时输入：grep `MEMORY` 在 `plugins/cognition/index.js` = **0**；AG 的 `memory/MEMORY.md` 与认知层 store 是两条独立通道 | 如实标注：检查单口径「MEMORY.md → 抽取」在运行时层不成立，成立的是迁移通道（工具存在，dry-run 未写入） |
| store 真源 | `$DSH_HOME/data/cognition.jsonl`（`config/cognition.json:16`） | 本机 `DSH_HOME=/home/cx/.dsh-02` → 文件不存在 → 存量 0（§4.4 实测） |
| trace 真源 | `$DSH_HOME/logs/cognition/trace-YYMMDD.jsonl` | 目录不存在 → 无运行 trace（§4.4 实测） |
| 降级信号 | `logs/cognition/degrade.jsonl`（`degradeFile` `index.js:583-585`；写点 `621`） | 不存在 → 存量 0（§4.4 实测） |

### 6.6 §1.2 动态执行 / 静态契约 / 状态带（检查单口径映射）

TR1 编排原则出处：`docs/03-ipd/TR1-领域架构与运行时_V1.md:100`「**动态执行 + 静态契约 + 可 replay 的状态带**」。认知层对应实现：

| 原则 | 认知层的真实实现 | 锚点 |
|---|---|---|
| **动态执行**（运行时分支，不写进契约） | 每步跑「retrieve + inject」运行时分支；5 个 skip 分支（`no_hit` L777/789/816/825、`timeout` L783/827、`embedding_unavailable` L783、`model_mismatch` L804、`store_error` L885）；进程内状态决定下一步行为（`injectedIds` L671、`lastExtracted` L670、`degradeState` L574） | 挂点 handler `index.js:718-906` |
| **静态契约**（改契约走流程，不在 inner loop 改规则） | ① config 冻结键集：`BUILTIN` 13 键（`index.js:66-81`）+ `FROZEN_KEYS`（`82`），改值需重启宿主（`cfg = loadConfig(...)` 只在 `apply()` 内读一次，`638`）；② store 行字段契约（`407-422`）；③ runtime 契约真源两份并存（§6.4 项 4，认知层是消费方不是实现方）；④ 降级契约文档 `docs/cog/DEGRADE-CONTRACT.md`（注释 `index.js:35-39`） | 逐条行号 + 文件路径 |
| **状态带（可 replay）** | ① store 行字段带：`state`（`415`；折叠 `325-329`）、`locked`（`416`；淘汰免疫 `index.js:446`）、`embedModel`/`embedDim`（`420-421`）、`lastQuote`（`422`）、`createdAt`/`hash`（`412-413`）；② trace 事件带：`ts/eventId/sourceStep/score/injectedTokens`（`138-145`）；③ 降级信号带：`consecutiveNoHit` + `hint`（`609-617`） | 全部 append-only，物理行保留 → 可重放（§3.3） |

**状态带三要素（enabled / locked / state）逐条实测**：

| 字段 | 定义位置 | 语义 | 可实测性 |
|---|---|---|---|
| `enabled` | `config/cognition.json:1` = `true`；`BUILTIN` `index.js:67`；消费点 `index.js:639` | 运行时熔断开关；false → 静默 no-op，不产生 trace | 代码事实（插件未加载 → 运行时行为未实测，§4.7 项 1） |
| `locked` | `extractFacts` `index.js:298`（红线词 `264`）；store 行 `416`；淘汰免疫 `index.js:446` | 红线记忆免疫淘汰（R-08） | 代码事实；探针实测见 §3.4 |
| `state` | store 行 `415`（`'active'`）；折叠 `325-329`（`'stale'`）；`active()` 过滤 `341-343` | 逻辑删除 = 状态迁移，不是物理删除（R-09 可审计） | 代码事实；仓内样本 `tools/cog-tr2/smoke/home-s3/data/cognition.jsonl`（1 行，`wc -l` 实测） |

### 6.7 关键词 grep 逐条实测（补齐前 → 补齐后）

补齐前实测（`grep -c -- "<needle>" docs/cog/HLD-L1-L3.md`，2026-10-06 08:02）：`L1 域`=0、`L2 编排`=0、`L3 运行时 Adapter`=0、`IRuntimeAdapter`=0、`invokeAsync`=0、`runtime-invoke`=0、`逻辑`=0、`动态执行`=0、`静态契约`=0、`状态带`=0。

补齐后复算（同一命令，实测 2026-10-06 08:35，复算时文件指纹 **562 行 / sha1 `3a7d59a63980979e867a14a10ec05f0e8093d3f0`**；本件仍在被并发编辑，复算时以 `wc -l` + `sha1sum` 现值为准）：

| needle | 补齐前 | 补齐后（实测 `grep -c`） |
|---|---|---|
| `L1 域` | 0 | **10** |
| `L2 编排` | 0 | **8** |
| `L3 运行时 Adapter` | 0 | **8** |
| `IRuntimeAdapter` | 0 | **12** |
| `invokeAsync` | 0 | **12** |
| `runtime-invoke` | 0 | **14** |
| `逻辑` | 0 | **8** |
| `动态执行` | 0 | **11** |
| `静态契约` | 0 | **12** |
| `状态带` | 0 | **12** |
| `数据流` | 0 | **8** |

gate REQUIRED 逐条落位（本文件内）：

| REQUIRED needle（`qa-arch-doc-l1.py:11-19`） | 落位 |
|---|---|
| `L1 域` | §6.1 标题「L1 域 · 认知层的域边界」 |
| `L2 编排` | §6.2 标题「L2 编排 · 挂点编排顺序」 |
| `L3 运行时 Adapter` | §6.3 标题「L3 运行时 Adapter · 插件作为 DSH plugin adapter 的契约」 |
| `IRuntimeAdapter` | §6.4（如实：不实现，插件内 grep 实测 0 命中） |
| `invokeAsync` | §6.4（如实：不调用；真源 `TR1-领域架构与运行时_V1.md:129`） |
| `逻辑` | §6 标题「逻辑视图」 |
| `runtime-invoke` | §6.4 / §6.6（真源两份，见 §6.4 项 4） |
| 检查单「§1.1 数据流」 | §6.5 |
| 检查单「§1.2 动态执行/静态契约/状态带」 | §6.6 |

### 6.8 与 §0.1–0.3 的口径校正（同文件内，已回改）

§0.1–0.3 是对照表，三处措辞与代码事实不符，已按实测回改：

| 原措辞 | 代码事实 | 锚点 |
|---|---|---|
| 「行级 `state`（active/superseded）」 | `state` 取值只有 `'active'` / `'stale'`；`superseded` 是 **staleReason**，不是 state 值 | `index.js:415`（active）、`327`/`358`（stale）、`396`（`markStale(..., 'superseded', ...)`） |
| 「`origin`（migration/normal）」 | 插件写侧恒 `'user'`；迁移工具写 `'migration'`；不存在 `'normal'` | `index.js:417`；`tools/cog-migrate-memory.py:462` |
| 「`runtime-invoke-v1.schema.json` 属于 SmartAG 网关侧」 | **两份并存**：vcompany `data/schemas/runtime-invoke-v1.schema.json`（gate 脚本真源）与 SmartAG `submission/runtime-invoke-v1.schema.json`；字段集不一致 | §6.4 项 4 |

### 6.9 gate 脚本实际输出（如实记录，未改 vcompany）

命令：`python3 /home/cx/vcompany/scripts/qa-arch-doc-l1.py` → **输出 `PASS arch-doc L1 logical view keywords 7`，exit code 0**（实测 2026-10-06 08:02）。

**为什么 PASS 与本 HLD 无关**（脚本真源逐行核对，只读未改）：
- `ROOT = Path(__file__).resolve().parents[1]`（`qa-arch-doc-l1.py:8`）→ `/home/cx/vcompany`；
- `ARCH = ROOT / "docs/03-ipd/TR1-领域架构与运行时_V1.md"`（`:9`）→ 扫描对象是 vcompany 的 TR1 架构件，**不是** `docs/cog/HLD-L1-L3.md`；
- 该 TR1 文件已含全部 7 个 needle（例：`TR1-领域架构与运行时_V1.md:28` `IRuntimeAdapter → OpenClawSpawnAdapter`、`:129` `invokeAsync(req: InvokeRequest)`、`:45` `data/schemas/runtime-invoke-v1.schema.json`）→ 脚本 PASS 是**该文件达标**，不能推出本 HLD 达标。

**COG 侧手跑等价判据（可复现，不依赖 vcompany ROOT）**：把 `REQUIRED` 列表套到本文件复算，例如

```bash
python3 - <<'PY'
from pathlib import Path
REQ=[("L1","L1 域"),("L2","L2 编排"),("L3","L3 运行时 Adapter"),("Adapter","IRuntimeAdapter"),
     ("invoke","invokeAsync"),("逻辑","逻辑"),("开发","runtime-invoke")]
t=Path("/home/cx/dptest/docs/cog/HLD-L1-L3.md").read_text(encoding="utf-8")
miss=[l for l,n in REQ if n not in t]
print("hand-run G-ARCH-L1:", "PASS" if not miss else "FAIL", "keywords:", len(REQ), "missing:", miss)
PY
```

该手跑判据的实测输出（2026-10-06 08:32，复算两次一致）：

```text
hand-run G-ARCH-L1: PASS keywords: 7 missing: []
```

**残留风险不变**：gate 载体脚本硬编码 ROOT（QA-TR1-001 根因），COG 仓无法让该脚本扫本文件 → 只能按 PDCP 裁剪口径手跑，本节即为手跑证据。

---

## 7. TR2 架构件补完记录（2026-10-26 · 裁决 A 执行留痕）

> **编制**：陈小六-probe（chenxiaoliu@vcompany.local，身份未在 `vcompany-ref/AGENTS.md` 映射表登记——登记缺口，见 §7.5）· 2026-10-26
> **补完性质声明（红线自查）**：本节是**机械对照 + 台账状态复算 + 判据状态记录**，交叉核对既有两件（分解表 ↔ 本件）与既有台账；**不产生任何新架构设计决策、新阈值、新接口**（编制约束：TR2 SR/接口/架构主责 = 架构师席；本席为 probe，只做探针/复算类工作）。若本节任何锚点与架构师席（陈方弦）口径冲突，以架构师席复核为准，本席不自裁。
> **签字纪律**：本件不代总裁签字、不代其他席签字、不把同一个人的自查写成独立复核（§15 / AGENTS.md 红线 #8：`verified_by_ag` 不得等于执行者本人）。

### 7.1 TR2 包定位与登记状态

| 件 | 路径 | TR2 角色 | 行数（2026-10-26 实测） |
|---|---|---|---|
| 需求分解 | `docs/ipd/TR2/02-FEATURE-SR-AR分解表.md` | OR→FEATURE→SR/AR（7/16/7） | 159 |
| 决策报告 | `docs/ipd/TR2/TDCP-TR2.md` | 五点目标结论 + 呈决 | 57 |
| 验收判定 | `docs/ipd/TR2/VERDICT-TR2.md` | R-COG 逐条判定 + 勘误 | 55 |
| **架构设计** | `docs/cog/HLD-L1-L3.md`（本件） | L1–L4 架构 + gate 判据落位 | 562（补完前） |

- **登记状态（复算）**：`reviews-site/data/tr2-artifacts.json` 共 18 件，**含本件路径**，`missing_count=0`（复算命令与输出：`reports/reply-review-2026-10-12.jsonl` seq=12 `ran_commands`；2026-10-26 实测确认本件路径在列）→ 独立质检席 2026-10-10 报告 F1「HLD 不在包内/未登记」缺口**已解决**（登记层面）。
- **残留（本件范围外）**：该台账 18 件的 `role` 字段均为空——「哪件承担架构设计角色」尚无机器可读映射；台账由 `tools/tr2-artifact-audit.py` 覆写生成，本席未运行该脚本（避免覆写，与质检席 2026-10-10 报告 §1 同纪律）。属 QA/编排席动作。

### 7.2 SR/AR → 架构落点追溯矩阵（16 SR + 7 AR 全量对照）

> **口径**：需求侧真源 = 分解表（其「验收证据（实测）」列为准，本矩阵不重复证据、不改任何验收结论）；R-COG 覆盖按分解表 §0 总览的 FEATURE 级口径转抄（R-COG 18/18、无孤条）；本表只回答「该需求在本件架构的落点」。

| SR/AR | 需求（缩） | OR | HLD 架构落点 | 锚点说明 / 证据件 |
|---|---|---|---|---|
| SR-01 | 自动抽取式沉淀 | OR-COG-001 | §1.2 W1 写路径、§0 总览「召回先于写入」、§2.2 write 事件 | `extractFacts→writeQueue→drain`（行号锚见 §1.2/§6.5）；证据 VERDICT R-COG-01 |
| SR-02 | 跨会话共享 | OR-COG-001 | §3.1 store 单真源、§1.2 读路径、§2.2 sourceSession/sourceStep | 新会话走同一 R2–R5 路径；证据 VERDICT R-COG-02 |
| AR-01 | 零手动成本 | OR-COG-001 | §1.2 自动写路径、§1.4 config 单入口、§6.4（无 tool/command 面） | 无记忆 CRUD/命令面；证据 VERDICT M-01/M-03 |
| SR-03 | topK 语义检索 | OR-COG-002 | §1.2 R2–R5、§2.4 预算档位（topK=4） | hits ≤ topK、score ≥ 阈值；证据 VERDICT R-COG-04 |
| SR-04 | 不相关不注入且留因 | OR-COG-002 | §2.3 skip reason 枚举（no_hit）、§1.2 阈值过滤 | reason 字段齐全；证据 VERDICT R-COG-06 |
| SR-05 | 注入四字段溯源 | OR-COG-002 | §2.2 trace 事件契约（inject）、§1.2 R5 | injectedTokens/hits/score/eventId/sourceSession；证据 VERDICT R-COG-05 |
| AR-02 | 中文语义质量 | OR-COG-002 | §3.4 向量可比性契约、§2.3 model_mismatch、§4.3 嵌入端点（bge-m3） | 模型上限与标签；证据 VERDICT 勘误 10/11 |
| SR-06 | 淘汰可审计 | OR-COG-003 | §1.3 遗忘淘汰（maybeEvict/markStale）、§3.3 op:stale | 物理消失 = 0；证据 VERDICT R-COG-09 |
| SR-07 | 红线锁定 | OR-COG-003 | §1.3 红线免疫（`!r.locked` 过滤）、§3.1 locked 字段 | locked 0 淘汰；证据 VERDICT R-COG-08 |
| SR-08 | 预算硬顶 4–8K | OR-COG-003 | §2.4 预算档位、§1.2 R4 trimBudget | 4096/8192 双档（8192 为 TR1 R-COG-07 冻结档，§2.4 如实标注）；证据 VERDICT R-COG-07 |
| AR-03 | 预算档可配 | OR-COG-003 | §1.4 config 单入口、§2.4 唯一生效键 | 改配置不改码；证据 VERDICT 马拉松双档 |
| SR-09 | 唯一挂点与时序 | OR-COG-004 | §1.1 挂点机制、§0 总览「召回先于写入」 | agent/pre-step 唯一；证据 VERDICT R-COG-10 |
| SR-10 | 降级五态 | OR-COG-004 | §2.3 skip reason 枚举（5 值）、§6.3 fail-closed 语义①–⑦ | no_hit/timeout/embedding_unavailable/model_mismatch/store_error；证据 VERDICT R-COG-12 |
| AR-04 | 热路径时延 | OR-COG-004 | §2.3（timeout 降级）、§6.3 冷启动外置（1500 ms 保活） | costMs P95 ≤ 3ms、350ms→skip(timeout) 宿主步完成；证据 VERDICT R-COG-11 |
| SR-11 | 跨 compaction 同源 id | OR-COG-005 | §2.2（sourceStep/sourceSession）、§3.1 origin 恒 `user`、§0.3 状态带 | 唤起源 = 原始步骤；证据 VERDICT R-COG-13/14 |
| SR-12 | config 单入口 | OR-COG-006 | §1.4 config 单入口（C5）、§4.2 config 三候选加载链 | 11 键；证据分解表 SR-12 行 |
| SR-13 | 三域职责分工 | OR-COG-006 | §6.1 域边界（四子域 + 域外清单：宿主 agent loop、模型推理）、§0.1 L1 域行 | 认知/宿主/模型分工；证据分解表 SR-13 行 |
| SR-16 | 向量可比性标签 | OR-COG-006 | §3.4 向量可比性契约、§2.3 model_mismatch、§6.5（迁移落 embedModel/embedDim） | 批注 #10 落实；证据分解表 SR-16 行 |
| AR-05 | 零代码场景迁移 | OR-COG-006 | §1.4（单入口）、§3.4（换模型带标签、插件零改动） | 换嵌入 = 改 `embedModel` 一行配置；证据 TDCP-TR2 §二.3、VERDICT 勘误 4 |
| AR-07 | 换模型不得静默失效 | OR-COG-006 | §2.3（model_mismatch 显式 skip，非静默）、§3.4 vecComparable 守卫 | 批注 #11 落实；证据分解表 AR-07 行 |
| SR-14 | 并发写安全 | OR-COG-007 | §3.3 append-only 纪律（`appendFileSync`、单行损坏跳过）、§4.6 并发写风险来源 | 锁测试 real-locked/chunked-locked C1–C4；证据分解表 SR-14 行（含 201 行 delta 口径回写） |
| SR-15 | MEMORY.md 迁移保护 | OR-COG-007 | §6.5 数据流（离线迁移通道：dry-run 未落盘）、§0.2 数据流 | 幂等/dry-run/只读窗/回滚；证据 OR-COG-007 验收用例、分解表 SR-15 行 |
| AR-06 | 回滚硬门 | OR-COG-007 | §6.5（迁移通道实测状态：`RESULT: DRY-RUN-REPORT`，store_lines_before=0）、§3.3（stale 可审计 = 回滚验证基础） | 硬门本体在 `tools/cog-migrate-memory.py`（本件范围外）；证据分解表 AR-06 行 |

**机械核对（复算命令，2026-10-26）**：
- 本矩阵行数：`grep -cE '^\| (SR|AR)-[0-9]{2} ' docs/cog/HLD-L1-L3.md` → **23**（SR 16 + AR 7，无孤条）
- 分解表侧：`grep -oE '\*\*SR-[0-9]{2}\*\*' docs/ipd/TR2/02-FEATURE-SR-AR分解表.md | sort -u | wc -l` → **16**；AR 同法 → **7**（复算命令原文见分解表 §0.1，2026-10-06 落格）

### 7.3 6 项判据状态表（判据源：`reports/reply-review-2026-10-12.jsonl` seq=12 · `rr_criteria`）

| # | 判据（摘要） | seq=12 时状态 | 2026-10-26 复算状态 | 责任人 / 红线 |
|---|---|---|---|---|
| RR-01 | 答复草稿存在 + `replies.jsonl` 有 (doc,target) 记录 | ✅ pass | 仍成立：`dev-verify/closure-model/data/replies.jsonl`（doc=TR2-IPD-review-package, target=12）seq 12 / 50 两条在档 | — |
| RR-02 | severity=高 闭环（总裁签字） | ❌ fail（签字缺口） | **总裁裁决已留痕**：`ruling-signs.jsonl:75`（2026-10-26T22:31:44，choice=A，`ruling_note` 即本件补完指令）；批注 #12 的最终闭环确认 = **总裁本人动作**，本席不代签（红线：不代总裁签字；§15 不自签） | 总裁 |
| RR-03 | 草稿含复算命令与实测输出（closure_evidence 候选） | ✅ pass | 仍成立：本件 §7.1/§7.2 复算命令 + `qa-arch-doc-cog.py` 实测（见 §7.4） | — |
| RR-04 | 草稿有明确判定/采纳方向 | ✅ pass | 成立：`ruling_note`「认 HLD-L1-L3.md 为 TR2 架构件，需补完 6 项判据」= 认 + 补 | — |
| RR-05 | close 记录有 `verified_by_ag`（独立复核落格） | ❌ fail（无独立复核） | 台账末行（`reviews-site/data/closes.jsonl`，2026-10-26T22:38:28，action=verify）已落第二席（probe 席）；核验实质 = 本件 §7 补完 + §7.4 门禁复算。**独立复核席（ipd-verifier）的结论由该席自行落格，本件不代写**（红线：不把同一个人的自查写成独立复核；AGENTS.md 红线 #8） | 第二席 / 独立复核席 |
| RR-06 | 答复引用真源文件存在且与声称一致 | ✅ pass | 2026-10-26 复实测：分解表 159 行 / TDCP 57 行 / VERDICT 55 行 / 本件补完前 562 行，全部存在 | — |

**小结**：RR-01/03/04/06 成立；RR-02 总裁裁决签字已留痕、批注最终闭环待总裁本人确认动作；RR-05 第二席（probe）核验实质已落（本件 §7），独立复核席结论待该席落格。本席对 6 项判据**只陈述状态，不写 PASS 判定、不自签**。

### 7.4 门禁与质检复算（2026-10-26，probe 席实跑）

- **架构门禁**：`python3 /home/cx/smartag/scripts/qa-arch-doc-cog.py /home/cx/dptest/docs/cog/HLD-L1-L3.md` → `PASS cog-arch-doc: files=1 keywords=11 layers=4`（补完后复跑，见回报）
- **插件装载 / 存量复测**（F5 关联项，2026-10-26 复实测，与 §4.2/§4.4 状态一致）：`grep -rn cognition /home/cx/.dsh-02/profiles/` = **0**；`$DSH_HOME/logs/cognition/` 目录**不存在**；`$DSH_HOME/data/cognition.jsonl` **不存在** → 生产挂点仍未生效、存量 0 仍为事实
- **降级契约**（F5 关联项）：`docs/cog/DEGRADE-CONTRACT.md:59`「## 5. verdict（留空）」仍留空 → 待 VP + 总裁会签，本席不代签
- **机读 OR 账**（F4 关联项）：`docs/ipd/TR1/ors.json` = **7 条**（含 OR-COG-007，`missing_dueAt=0`）；`01-OR-list.md:125-135` OR-COG-007 九字段明细在档 → 机读缺口已解决
- **合并 OR 列表**（F3 关联项）：`01-OR-list-merged.md` `dueAt` 计数仍 = **0** → 该缺口未解决（syseng 席范围，本件不代改）

### 7.5 编制与身份留痕（如实报告）

1. **席位冲突标记**：按 2026-10-26 编制约束（AGENTS.md「IPD 流程与编制约束」红线 #3：架构设计 = 架构师席的活；probe 席「仅探针类」），本件 §7 由 probe 席执行属**派单口径冲突**——本席已按探针/复算口径执行（仅机械对照与状态记录，无新架构决策），**建议编排席将 §7.2 追溯矩阵呈架构师席（陈方弦）复核认账**；本席不认领架构师席产出。
2. **身份登记缺口**：`chenxiaoliu` 未见于 `vcompany-ref/AGENTS.md` 提交作者映射表与 `/home/cx/vcompany/data/vcompany-git-authors.json`；本席提交按仓内既有惯例 `<姓名>-<席位> <pinyin>@vcompany.local` 落格，映射表补登属编制整理席范围。
3. **红线自查**：未写 `/home/cx/vcompany`；未代总裁签字；未代其他席落格；未把自查写成独立复核；台账（`closes.jsonl`/`tr2-artifacts.json`）本席只读未写。

---

## 8. 接口契约（TR2 SR/接口稿 · 架构师席）

> **编制**：陈方弦-ARCH（chenfangxian@vcompany.local）· 2026-10-27
> **性质**：架构师席 TR2「SR/接口」阶段交付。把本件 §1.1/§2.1/§2.2/§3.1/§4.2/§4.3/§4.5 散落的接口事实归一成统一接口契约集（I1–I5），逐条给方向、协议、契约要点、错误语义、版本/冻结状态。**全部为既有代码事实与本件既有实测锚点的归并，不新增阈值、不新增机制、不改任何验收结论**；锚点与 §1–§7 表述冲突时，以本件既有证据锚点（函数名优先）为准。
> **冻结状态**：TR2 门 = **REV（评审）**。本集为**接口稿**；冻结动作在 REV 通过后由 CCB/总裁走变更流程，本席不自行冻结、不代签。
> **证据纪律**：沿用本件头注——每条断言给「文件:行号」或函数名锚点；未运行的推论标注 **[静态推论]**；无证据的写「证据不足」。

### 8.0 接口集总览

| # | 接口 | 方向 | 协议/载体 | COG 角色 | 外部角色 | 契约锚点 |
|---|------|------|-----------|----------|----------|----------|
| **I1** | 宿主挂点 `agent/pre-step` | 宿主运行时 → COG → 宿主运行时 | 进程内 waterfall handler（DSH plugin） | **消费方**（被驱动），不实现 `IRuntimeAdapter`（§6.4 实测 0 命中） | 宿主 `dsh-agent-loop`（实现方） | §6.3（payload/decision 形状）；挂点唯一性 `grep ctx.on` = 1 |
| **I2** | 嵌入端点 | COG → 嵌入服务 | HTTP `POST {embedEndpoint}/api/embed`（本机 `127.0.0.1:11434`，bge-m3） | 调用方 | Ollama 端（服务方，外部真源） | §4.3 实测命令与输出 |
| **I3** | store 文件 | COG ⇄ 文件 | JSONL，append-only，`op:put`/`op:stale` 两原语 | 写方 + reload 读方 | 无（文件即接口） | §3.1 行字段表 / §3.3 append-only 纪律 |
| **I4** | trace / 降级信号 | COG → 决策层 | JSONL：`trace-YYMMDD.jsonl` + `degrade.jsonl` | 写方 | 决策层（编排/路由）读方；**无运行时推送**（§6.4 项 3 如实） | §2.2 事件契约；`docs/cog/DEGRADE-CONTRACT.md` §2/§6.1 |
| **I5** | config | COG → 文件（apply 期一次性读） | JSON，13 键冻结集 | 读方 | 运维/总裁改值（值生效 = 宿主重启） | §1.4；`config/cognition.json`（2026-10-27 实测 13 顶层键） |

> **域外声明（接口边界）**：宿主 `agent-loop` 的 compaction 调度、LLM 推理、`llm/stream`/`agent/request` 挂点**不在本接口集**（红线：grep `llm/stream|agent/request` 在 `plugins/cognition/index.js` = 0，§6.3 实测）。`runtime-invoke-v1.schema.json` 两份真源并存且字段集不一致 = **未对接**（§6.4 项 4），本集不虚构对接。

### 8.1 I1 · 宿主挂点契约（agent/pre-step）

| 项 | 契约内容 | 证据锚点 |
|---|----------|----------|
| 触发 | 宿主每步 `preStep()` 经 waterfall 派发 `agent/pre-step`；挂点唯一 | `dsh-agent-loop/lib/index.js:911`（§6.3 转引）；`grep ctx.on` = 1（§6.3 实测） |
| 入参 | payload `{agent, messages, turn, step, signal}` + `next: () => Promise<PreStepDecision>`；COG 仅读 `decision.kind`/`decision.messages`（数组） | 类型 `agent-loop.d.ts:304-310`（§6.3 转引）；`index.js:659`（§6.2 锚） |
| 参与条件 | 仅 `kind === 'enter'` 参与；其余 kind 原样透传 | §6.2/§6.3（fail-closed 语义②） |
| 出参 | `return {kind:'enter', messages:[...msgs, newMsg]}`——**追加末尾，不重写既有消息**；注入消息字段 `id='cog-inject-'+ts36` / `role='user'` / `content=[{type:'text',text}]` / `source={kind:'plugin:cognition', form:'recall'}` | §2.1（0.2 版 producer-owned） |
| 错误语义 | 宿主 decision 异常不吞（`throw e`）；插件内部异常 → `skip(store_error)` + 返回原 decision；`enabled=false` → 静默 no-op（无 trace） | §6.3 fail-closed ①–⑦（逐条行号锚见该表） |
| 版本 | 挂点形状跟随 DSH runtime-types（外部真源，本层不定义、不修改）；注入消息 `source.form` 为认知层侧版本位（0.2 = recall） | §2.1；§6.4 项 2（分层关系） |

### 8.2 I2 · 嵌入端点契约（HTTP）

| 项 | 契约内容 | 证据锚点 |
|---|----------|----------|
| 端点/请求 | `POST {embedEndpoint}/api/embed`，请求体 `{model, input}`；端点与模型 = 配置键 `embedEndpoint`/`embedModel`（13 键冻结集内） | §4.3 实测 `curl -s …/api/embed -d '{"model":"bge-m3","input":"…"}'`；`config/cognition.json` `embedEndpoint`/`embedModel` 行（2026-10-27 实测在档） |
| 响应 | `{embeddings: [float[]]}`；bge-m3 向量 **dim 1024** | §4.3 实测输出（`dim = 1024` 解析命令） |
| 读侧语义 | 单条同步、**无重试**、硬超时 `AbortSignal.timeout(retrieveTimeoutMs=200ms)`；超时/失败 → `skip(timeout)` / `skip(embedding_unavailable)` | `embedQueryRaw`（函数锚，929 行版 L239）；`config/cognition.json:retrieveTimeoutMs` |
| 写侧语义 | 批 8、重试 3 次、退避 150/300/600ms；最终失败**丢弃该条、不抛宿主** | `embedBatchRaw`（函数锚，929 行版 L213）；§6.3 fail-closed ⑥ |
| 可比性 | 模型切换必须带 `embedModel`/`embedDim` 标签，`vecComparable` 守卫不兼容向量（model_diff/dim_diff/unlabeled/no_vec 过滤） | §3.4 向量可比性契约；`vecComparable`（函数锚，L162）；SR-16/AR-07 |
| 观测端点 | `/api/version`、`/api/ps` 仅 L4 资源实测用，**非契约接口** | §4.3 实测命令（如实标注） |
| 版本/冻结 | 接口形状跟随 Ollama API（外部真源）；模型身份 = `embedModel` + `embedDim` 标签（换模型 = 改一行配置，插件零改动 = AR-05） | §3.4；§1.4（SR-12） |

### 8.3 I3 · store 文件契约（JSONL）

| 项 | 契约内容 | 证据锚点 |
|---|----------|----------|
| 路径 | `$DSH_HOME/data/cognition.jsonl`（本机 `DSH_HOME=/home/cx/.dsh-02` → `/home/cx/.dsh-02/data/cognition.jsonl`） | `config/cognition.json:storePath`；§4.4 实测（当前**不存在**，存量 0） |
| 原语 | 仅 `op:put` / `op:stale` 两原语；**append-only、无物理删除**（`grep delete\|unlink\|remove\|truncate` = 0） | §3.3；`makeStore`/append（函数锚，`index.js:330` `appendFileSync`） |
| 行 schema | 字段集见 §3.1（eventId/createdAt/text/vec/importance/state/origin/locked/hash/embedModel/embedDim/lastQuote/sessionId/stepId/agentId）；`op:stale` 行带 `staleAt` | §3.1 行字段表 |
| 读契约 | reload 折叠重放；**单行损坏跳过不判死** | §6.3 fail-closed ⑦（`index.js:331-333` 锚） |
| 并发语义（如实） | 进程内 `drainChain` 串行；**无文件锁**；跨进程写交错风险已实测（C1–C4 锁测试 PASS，delta 口径见分解表 SR-14 行）。当前部署假设 = 单宿主进程写；**跨进程互斥未承诺**（[静态推论]：多宿主并发写需独立方案，属 TR3 候选） | §4.6 并发写风险来源；§6.5 写侧锚；分解表 SR-14 行 |
| 版本（缺口） | 行 schema **无版本号字段** → 契约演进无锚。**登记为 gap（G-3，见 §9.5），不自行加字段** | 本表即锚（缺口声明）；§3.1 字段表无 version 列 |

### 8.4 I4 · trace / 降级信号契约（可观测）

| 项 | 契约内容 | 证据锚点 |
|---|----------|----------|
| 路径 | `$DSH_HOME/logs/cognition/trace-YYMMDD.jsonl`（按日切）+ 同目录 `degrade.jsonl` | `config/cognition.json:tracePath`；`degradeFile`（函数锚，L583） |
| trace 事件 | 5 事件流 `write/recall/inject/skip/evict`；基字段 `ts/eventId/sourceStep/score/injectedTokens`；`inject` 事件含溯源字段集（`injectedTokens/hits/score/eventId/sourceSession`，§2.2 五字段口径） | §2.2 契约表；`makeTracer`（函数锚，L119） |
| skip reason 枚举 | `no_hit \| timeout \| embedding_unavailable \| model_mismatch \| store_error`（5 值，冻结） | §2.3；SR-10 验收（VERDICT R-COG-12） |
| 降级信号 | `consecutiveNoHit ≥ 3` → 写 `degrade.jsonl` 行：嵌套 `{"recall":{status,pool,threshold,why,consecutiveNoHit,hint}}`（权威字段 `recall`）+ 顶层镜像字段；**写失败仅 warn，不注入不阻塞**（INV-5 fail-closed） | `docs/cog/DEGRADE-CONTRACT.md` §2 契约 + §5 A1–A5 实测 + §6.1 勘误留痕（镜像字段口径） |
| 消费方 | 决策层（编排/路由）**读文件**；插件不推送、无运行时耦合（§6.4 项 3 如实标注：代码层无契约耦合） | §6.4 项 3；DEGRADE-CONTRACT §2 规则 3 |
| 版本/未决 | 事件枚举 5 值 = 冻结（SR-10）；streak 语义两口径（进程内 vs 持久化）**待 VP 定口径**（DEGRADE-CONTRACT §6.2，本席不裁决）；verdict 签字栏留空（待总裁/VP 会签，本席不代签） | DEGRADE-CONTRACT §6.2/§5 |

### 8.5 I5 · config 契约（单入口）

| 项 | 契约内容 | 证据锚点 |
|---|----------|----------|
| 加载链 | 三候选：`$COG_CONFIG` → `$DSH_HOME/config/cognition.json` → `/home/cx/dptest/config/cognition.json`；**apply 期一次性读**（值变更 = 宿主重启生效） | `loadConfig`（函数锚，L89）；§4.2 config 三候选加载链 |
| 键集 | **13 键冻结集**（`BUILTIN`）：`enabled/injectBudgetTokens/budgetProfile/topK/scoreThreshold/embedEndpoint/embedModel/retrieveTimeoutMs/evictionPolicy/storePath/tracePath/noHitHintThreshold/noHitHintEnabled`；缺键 → warn + 内置兜底；解析失败 → 下一候选；全缺 → BUILTIN | `BUILTIN`（函数/常量锚，929 行版 L66-81）；§4.2；`config/cognition.json` 2026-10-27 实测（顶层 13 键，与 BUILTIN 一致） |
| 语义 | `enabled=false` → 静默 no-op；其余键按 §1.2/§1.3/§2.4 语义生效 | §6.3 fail-closed ①；§2.4 预算档位 |
| 版本/冻结 | 键集冻结（SR-12：改配置不改码 = AR-05）；**键集扩缩 = 变更流程**（CCB），本席不自行扩键 | SR-12/AR-05（分解表 F-COG-06 行）；§1.4 |

> **SR/接口对照（TR2 阶段职责）**：I1 承载 SR-09/SR-10（挂点唯一 + 降级五态）、I2 承载 SR-03/SR-16/AR-02/AR-07（检索质量 + 可比性 + 换模型）、I3 承载 SR-01/SR-02/SR-06/SR-07/SR-14/SR-15（沉淀/共享/淘汰/锁定/并发/迁移）、I4 承载 SR-04/SR-05/SR-11/AR-01/AR-04（留因/溯源/同源 id/零手动/热路径）、I5 承载 SR-08/SR-12/AR-03/AR-05（预算/单入口/可配/零代码迁移）。16 SR + 7 AR 的落点行级映射以 §7.2 矩阵（probe 席机械对照，本席复核确认见 §9.1）为准，本节不重复。

---

## 9. 架构师复核记录与 TR2 架构齐套自检（架构师席）

> **编制**：陈方弦-ARCH（chenfangxian@vcompany.local）· 2026-10-27
> **性质**：架构师席对总裁裁决 A（`RUL-CCB-UNRULED-20261026-222733`）执行留痕的**复核 + 齐套自检**。复核对象含 probe 席 §7（该席已在 §7.5 明确请求架构师席复核 §7.2 追溯矩阵并声明席位冲突）。**本席不写 PASS 判定、不自签、不代总裁/独立复核席落格**（红线 #8：闭环禁止自我核验）。

### 9.1 对 probe 席 §7 的复核（逐条）

| probe 席 §7 小节 | 架构师席复核 |
|---|---|
| §7.1 TR2 包定位与登记状态 | 与 `reviews-site/data/tr2-artifacts.json`（18 件，missing_count=0，seq=12 `ran_commands` 复算）及本件头注一致，**认**。`role` 字段空 = QA/编排席动作，认 probe 席的归属判定，本席不越界。 |
| §7.2 SR/AR → 架构落点追溯矩阵（23 行） | **逐行核对本件 §1–§6 锚点，落点与锚点一致，架构师席认账（确认）**。发现 2 处**措辞级**差异（均不改任何验收结论，报责任席对齐，本席不代改分解表——分解表为 syseng 交付件）：<br>**F-1**：分解表 SR-05 行口径「四字段（sourceSession/query/score/injectedTokens）」vs 本件 §2.2 口径「五字段对照（injectedTokens/hits/score/eventId/sourceSession）」——两者皆为实际 `inject` 事件字段集的子集，**非矛盾**，但字段集口径未统一；建议 syseng 席对齐措辞。<br>**F-2**：§7.2 SR-12 行「11 键」为分解表编制时点键集；现行 `BUILTIN` = **13 键**（`noHitHintThreshold`/`noHitHintEnabled` 后增，本件 §4.2 实测、`config/cognition.json` 2026-10-27 实测一致）；建议分解表 SR-12 行同步键集口径。 |
| §7.3 6 项判据状态表 | 与 `reports/reply-review-2026-10-12.jsonl` seq=12 原始数据核对：`rr_criteria` 共 **6 项**（RR-01…RR-06），其中 **RR-02（severity=高 未闭环，签字缺口）与 RR-05（close 记录无 `verified_by_ag`）不成立**，RR-01/03/04/06 成立。probe 席「只陈述状态、不写 PASS、不自签」的口径**正确**。架构师席补正一处表述：触发 note 中「6 项判据不成立」应读作「**6 项判据中 2 项不成立**」（以 seq=12 原始 JSON 为准，本席不替质检席改写其结论）。RR-02 闭环动作 = **总裁本人确认**；RR-05 落格 = **独立复核席**（`verified_by_ag` ≠ 执行者）——两者均非架构师席可完成项。 |
| §7.4 门禁与质检复算 | 门禁脚本本席**独立复跑**（§9.4，非引用 probe 席输出）；其余 F3–F5 关联项为 syseng/QA/VP 席范围，认其归属判定。 |
| §7.5 编制与身份留痕 | 认 probe 席「席位冲突标记 + 不自裁」的处置。本席（架构师席）按编制约束承接 §7.2 复核认账 + §8 接口契约交付；probe 席身份登记缺口（`chenxiaoliu` 未入映射表）= 编制整理席动作，本席不代改。 |

### 9.2 五视角齐套自检（架构设计视角）

| 视角 | 本件落点 | 状态 |
|---|---|---|
| **域边界** | §6.1（4 子域 + 抽取域 + 域外清单：宿主 agent loop、模型推理）；§0.1 L1 域行；§8.0 域外声明 | ✅ 在档（2026-10-06）+ §8 补边界声明 |
| **接口契约** | **§8（I1–I5，本席 2026-10-27 新交付）**；此前仅散落 §2.1/§2.2/§4.2/§4.3 | ✅ 本次补完（TR2「SR/接口」阶段件） |
| **数据流** | §0.2（离线迁移通道 + 运行时主通道）+ §6.5 检查单口径映射 | ✅ 在档 |
| **部署拓扑** | §4（L4：§4.1 进程图 / §4.2 配置链 / §4.3 嵌入端点实测 / §4.4 存量实测 / §4.5 降级 / §4.6 并发 / §4.7 边界） | ✅ 在档 |
| **降级策略** | §4.5 已实现降级 9 项 + 建议项；§2.3 skip 枚举（5 值冻结）；`docs/cog/DEGRADE-CONTRACT.md`（契约 + 实测 A1–A5 + streak 语义 B1–B6） | ✅ 在档（契约件 verdict 签字栏留空 = 待 VP+总裁会签，本席不代签） |

### 9.3 arch-delivery-gate-v1 对照（如实，不虚构达标）

1. **机读规范缺失（gap，非本席可自补）**：`/home/cx/vcompany/data/role-standards/gates/` 实测（2026-10-27）仅 `vp-acceptance-gate-v1.json`，**`arch-delivery-gate-v1.json` 不存在**；`role_gate.py` 存在但无该 gate 定义 → 与 DEBT-08（chenfangzhu 记忆 `recent.md:53`：「该 gate 不可执行…建单走编排器，撰写侧不自补脚本」）一致。→ **报编排器建单**（规范补齐属 QA/dev 席），本席不自补脚本、不手写 PASS。
2. **COG 侧可执行 gate**：`/home/cx/smartag/scripts/qa-arch-doc-cog.py`（关键词表逐条抄自 vcompany `qa-arch-doc-l1.py` + TR1 检查单 4 必过项 + L1–L4 层级标题）→ 本席独立复跑，结果见 §9.4。
3. **TR1 检查单必过项**（`vcompany-ref/03-ipd/TR1-检查单_草案.md:28`：「架构：L1–L4 + §1.1 数据流 + §1.2 动态执行/静态契约/状态带」）：L1=§1、L2=§2、L3=§3、L4=§4、数据流=§6.5、动态执行/静态契约/状态带=§6.6 → 逐条有落点。
4. **design-v1.json `DESIGN-LAYER-01`**（FT/SR/AR 分层在交付件可检索）：FEATURE（分解表 F-COG-01..07）、SR（16）、AR（7）在「本件 §7.2 矩阵 + §8.5 SR/接口对照 + 分解表」中可检索 → 满足（跨件组合，如实标注：单件内检索依赖 §7.2 矩阵在档）。
5. **vcompany gate 描述「§1–§10 齐全、§3.4 填满、§9 全 OR 非空」**（`vcompany-ref/03-ipd/VC-V1-架构设计.md:868`）为 **VC-V1 架构设计件的结构要求**，非 COG HLD 自身结构；COG 侧等价判据 = 本条 2 + 3（如实标注，不声称满足 vcompany 文档结构）。

### 9.4 门禁执行记录（架构师席独立复跑，2026-10-27）

- **命令（任务指定口径）**：`python3 /home/cx/smartag/scripts/qa-arch-doc-cog.py /home/cx/dptest/docs/cog/HLD-L1-L3.md`
- **输出（实测 2026-10-27 00:2x +08:00）**：`PASS cog-arch-doc: files=1 keywords=11 layers=4 scanned=/home/cx/dptest/docs/cog/HLD-L1-L3.md`（退出码 **0**）
- **默认双件口径（附带复跑）**：`python3 /home/cx/smartag/scripts/qa-arch-doc-cog.py`（= HLD + `docs/ipd/TR1/03-领域架构.md`）→ `PASS cog-arch-doc: files=2 keywords=11 layers=4 scanned=/home/cx/dptest/docs/cog/HLD-L1-L3.md, /home/cx/dptest/docs/ipd/TR1/03-领域架构.md`（退出码 **0**；03-领域架构.md 侧未 FAIL）
- **执行时文件指纹（防并发漂移）**：`wc -l` = **779 行**；`sha1sum` = **12376fd8eb8284d140f746dccfa85ff4f7e7140b**（2026-10-27 00:2x 实测；本件仍处并发编辑环境，引用行号以本指纹版本为准）
- **口径说明**：脚本 PASS = 关键词/层级形体判据过（§6.7 已如实声明其边界）；**不能推出**「架构设计内容达标」，内容达标以 §9.2 五视角自检 + §9.3 对照 + REV 评审为准。

### 9.5 残留 gap 清单（逐条带责任席，本席不代做）

| # | gap | 责任席/动作 |
|---|-----|------------|
| G-1 | `arch-delivery-gate-v1.json` 机读规范缺失（DEBT-08） | 编排器建单 → QA/dev 席补齐；补齐前 gate 只能手跑 + 本件 §9.3 口径 |
| G-2 | RR-02 批注 #12 最终闭环签字 = **总裁本人确认动作** | 总裁（本席不代签） |
| G-3 | store 行 schema 无版本号字段（I3 契约演进无锚）；跨进程并发写互斥未承诺 | TR3 AR 候选；架构师席出稿、CCB 变更流程（本稿不自行加字段） |
| G-4 | 分解表措辞对齐 F-1（SR-05 字段集口径）/ F-2（SR-12 键集 11→13） | syseng 席（分解表责任席） |
| G-5 | `runtime-invoke-v1.schema.json` 两份真源字段集不一致（§6.4 项 4） | CCB 裁决（既有 gap，非本次新增） |
| G-6 | 端到端未实测（真模型 + 真 store + 真宿主；§4.7 项 1/2；需 OLLAMA 空闲窗） | dev/QA 席执行 + 总裁确认排期 |
| G-7 | degrade streak 两口径未定（DEGRADE-CONTRACT §6.2）+ 契约 verdict 签字栏空 | VP 定口径 + 总裁/VP 会签（本席不代签） |
| G-8 | 生产挂点未生效（`grep -rn cognition /home/cx/.dsh-02/profiles/` = 0，§7.4 复实测）；存量 0 | 运维/编排席（挂点接入）+ 总裁确认 |
| G-9 | `tr2-artifacts.json` 18 件 `role` 字段空（哪件承担架构设计角色无机读映射） | QA/编排席（§7.1 已判定归属） |
