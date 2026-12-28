# WO-REV-需求维度补全 + 检索语义定义 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：REQ 席不自签、不代答、不闭环）
> AG：chenxiaojiu（REQ 席受托）｜日期：2026-10-09（Asia/Shanghai）
> 对应评审批注：**#32**（§2.2「不含 LLM 摘要增强」/ 检索语义 / 结构化 / 外部注入）· **#33**（R 层依据 / COG vs SAG 范围）· **#34**（DFX 维度补全）
> 真源：`reviews-site/raw/02-需求分析.md` · 实现：`plugins/cognition/index.js` · IPD 章节映射：`reviews-site/serve.py` `CHAPTERS`（C2=需求分析，C6=可靠性/DFX）

---

## 0. 结论摘要（供总裁预审，非裁决）

| 批注 | 可复算结论（REQ 席） | 缺口类型 | 未解风险 |
|------|----------------------|----------|----------|
| **#32** | 「不含 LLM 摘要增强」= **写侧不做生成式摘要**；**读侧 query = 当前步用户文本 → 嵌入 → 进程内向量 top-K + cosine 阈值**，非精确字符串匹配，**无**知识图谱/本体论 | **文档语义缺口**（Out 一条未展开读路径）；**产品能力缺口**（无正式 ingest API / 外接 KB） | 总裁若理解成「全文只有检索、没有写入」会误判；外接 KB 需 CCB 定 ingest 契约 |
| **#33** | **R = TR1「功能需求」章节的编号习惯**（COG 用 `R-COG-xx`），对齐 vcompany `TR1-需求分析_V1.md` §4 的 `R-xx`；**非 IPD 额外层级**。本文档 **仅 COG**；SAG 需求在 `reviews-site/raw/smartag/TR1-需求分析.md`（OR 表 8 行，**无** `R-SAG-xx` 编号体） | **范围说明缺口**（评审站 C2 只挂 COG 件）；**命名不一致**（SAG 未建 R-SAG 表） | 合并评审时易以为「只有 COG」；SAG 记忆 emit 仍 **held**（接口未定义） |
| **#34** | 当前 §5 DFX **7 行**（性能/预算/可靠/成本/可观测/数据安全/可维护），缺总裁点的 **易用性、可扩展性、可演进性、操作安全**；vcompany 模板已有 **10+ DFX** 可参考（`vcompany-ref/03-ipd/VC-V1-需求分析和系统设计.md` §5） | **模板对齐缺口**（未按 TR1 检查单 / VC 集成评审扩展 DFX） | TR2 验收只覆盖已写维度；操作安全（误开/误配/误迁移）无编号 R/AR 兜底 |

---

## 1. 批注 #32 · 检索语义与「不含 LLM 摘要增强」

### 1.1 「不含 LLM 摘要增强」在需求原文指什么

- **Out of Scope §2.2 第 4 条**（`02-需求分析.md` L43–44）：沉淀默认 **抽取式**（从用户/助手原文切句段），**不在本期**用 LLM 做生成式摘要/精炼；也**不替代** `ctx.compaction` 的摘要职责。
- **与 query/检索的关系**：该条约束 **写路径（W1）**，不是定义 query 算法。读路径在 **In Scope §2.1**（L30–31）与 **R-COG-04**（L71）：`agent/pre-step` 内由 **当前步 query** 触发 **top-K 语义检索**。

### 1.2 复算：当前实现是精确匹配还是语义检索

**结论：向量语义检索（cosine 相似度 + topK + scoreThreshold），非精确匹配；无知识图谱/本体论。**

| 环节 | 代码位置 | 行为 |
|------|----------|------|
| Query 嵌入 | `embedQueryRaw` L239–256 | `POST {embedEndpoint}/api/embed`，模型 `cfg.embedModel`，单条 query 向量 |
| 检索 | `retrieve` L468–509 | 对 store **active** 行逐条 `cosine(qvec, rec.vec)`，保留 `score ≥ scoreThreshold`，排序后 **slice(0, topK)** |
| 阈值/TopK | `BUILTIN` L70–71；`config/cognition.json` | 发货档示例：`topK=4`，`scoreThreshold=0.65`，`embedModel=bge-m3` |
| 热路径超时 | L780、L826 | `retrieveTimeoutMs=200` → 超时 `skip(reason=timeout)` |
| 精确匹配 | — | **无** keyword/BM25/全文索引路径（仅 `no_vec` 分支注释「保守兜底」且默认 skip） |
| KG/本体 | — | **0 命中**（见 §1.4 命令） |

**「不含 LLM 摘要增强」在实现侧的可复算证据**：写侧 `extractFacts`（L267–303）仅规则切分 + 确定性 importance；**无** LLM API 调用路径（HLD CON-6 已对齐）。

### 1.3 原始数据结构化要求（store 契约）

- **形态**：append-only JSONL，`op:put` / `op:stale`（`makeStore` L306–365）。
- **写入内容**：`text`（8–240 字片段）、`hash`、`importance`、`locked`、`origin`（默认 `user`，R-14）、`vec` + **`embedModel`/`embedDim` 标签**（可比性，批注 #10）。
- **非结构化文本为主**；无 RDF/三元组/schema.org/实体链接字段。
- **结构化判据（机械）**：`jq -r 'select(.op=="put") | [.text, .vec, .embedModel] | @tsv' $STORE | head` 应见文本 + 向量数组 + 模型名；`grep -E 'ontology|@type|predicate' $STORE` 期望 **0**。

### 1.4 复算命令（检索语义 + KG）

```bash
cd /home/cx/dptest

# A. 热路径：embed → cosine → threshold（源码锚点）
rg -n 'function retrieve|async function embedQueryRaw|scoreThreshold|function cosine' plugins/cognition/index.js

# B. 当前配置（阈值/topK/模型）
jq '{topK, scoreThreshold, embedModel, retrieveTimeoutMs}' config/cognition.json

# C. 知识图谱/本体论（期望 0）
rg -i 'ontology|知识图谱|knowledge.?graph|neo4j|triple|sparql' plugins/cognition docs/cog || true
# 实测 2026-10-09：0 行

# D. 生成式摘要/LLM 写路径（期望仅注释/Out，无调用）
rg -n 'extractFacts|CON-6|摘要' plugins/cognition/index.js | head -20
rg -n 'llm|chat/completions|generate' plugins/cognition/index.js || true
# 实测：无 chat/completions 写路径
```

### 1.5 外部知识库注入（手工 / 自动）

**结论（复算）：**

| 方式 | 是否支持 | 证据 |
|------|----------|------|
| **自动（运行时）** | **仅对话抽取** | 步末 `extractFacts` → 异步 `drain` → `putWithMerge`（L889–904）；无爬虫/无 KB 连接器 |
| **手工/离线导入** | **有脚本、无产品 API** | `tools/cog-migrate-memory.py`：MEMORY.md → 嵌入 → 追加 `op:put` 行（R-COG-18）；`tools/cog-rev/reembed-store.py`：存量重嵌入 |
| **直接改 store** | **可行但非契约** | 手 append JSONL 须含合法 `vec`+`embedModel`+`embedDim`，否则 `vecComparable` → `unlabeled`/`model_diff` → **不注入** |
| **SmartAG emit → COG ingest** | **规划 held，未实现** | `smartag/submission/delivery-scope.json` `memory-interface` heldUntil CCB；`data/contracts/active/` **不存在**（2026-10-09 `ls` 失败） |
| **插件 HTTP ingest** | **否** | `rg ingest\|bulkImport\|importStore plugins/cognition` → **0** |

```bash
cd /home/cx/dptest
# 导入相关脚本（非运行时 API）
ls -la tools/cog-migrate-memory.py tools/cog-rev/reembed-store.py 2>/dev/null
rg -n 'ingest|bulkImport|importStore|/ingest' plugins/cognition tools/cog-migrate-memory.py docs/cog || echo 'NO_INGEST_API'

cd /home/cx/smartag
ls data/contracts/active 2>&1   # 期望：目录不存在 → 接口件未交付
rg -c 'memory_store|memoryStore' src || echo 'no_memory_store_in_src'
```

**拟答复要点（#32，待总裁确认）**：

1. 「不含 LLM 摘要增强」≠「只有检索」；完整闭环 = **抽取式写入 + query 向量检索注入**。
2. 检索 = **本地嵌入 + cosine 语义检索**，不是精确匹配，也不是 KG。
3. 外部 KB：**当前仅离线脚本/手改 JSONL**，无标准 ingest；若要做，建议 **CCB 登记 ingest 契约 + R-COG 或 OR 增补**（与批注 #36「索引可外接么」同议题）。

---

## 2. 批注 #33 · R 层依据与 COG / SAG 范围

### 2.1 「R 这一层」从哪来

| 来源 | 内容 |
|------|------|
| **IPD TR1 模板** | `vcompany-ref/03-ipd/TR1-需求分析_V1.md` **§4 功能需求（可衡量验收）** 使用编号 **`R-01`…`R-16`**（L63–82），即 **Requirement / 功能需求条** 的缩写习惯 |
| **COG 本文** | 同章标题 **§4 功能需求**，前缀 **`R-COG-xx`**（L64），每条挂 **OR-COG**（L66–87） |
| **术语表（公司级）** | `VC-V1-需求分析和系统设计.md` §5B：**OR** = Organizational Requirement；**R** 在 COG 文档中是 **OR 向下的可验收功能需求**，不是 OR/FT/SR/AR 之外的第五层 |
| **TR2 分解** | FEATURE → **SR** → **AR** 在 `05-TR2-分解表`；**R-COG** 是 TR1 功能需求编号，TR2 映射到 SR/AR（总裁批注 #40 已质疑 F 与 R 边界，另 WO） |

**好处（REQ 席说明，非裁决）**：OR 稳定、R 可机械验收、TR2 可追溯矩阵；与 vcompany TB-001 / VC 项目同一 TR1 骨架。

### 2.2 复算：COG vs SAG 需求条目数量

```bash
cd /home/cx/dptest

# COG：编号功能需求 R-COG-01..18（表内 ** 行）
rg -o '\*\*R-COG-[0-9]+\*\*' reviews-site/raw/02-需求分析.md | sort -u | wc -l
# 期望：18

# COG：OR 覆盖
rg -o 'OR-COG-[0-9]+' reviews-site/raw/02-需求分析.md | sort -u | wc -l
# 期望：7（含 OR-COG-007）

# SAG：独立需求分析（OR 表，非 R-SAG 编号）
rg -c '^\| OR-SAG-' reviews-site/raw/smartag/TR1-需求分析.md
# 期望：8

# SAG：全文 OR-SAG 提及（含校验段）
rg -c 'OR-SAG-' reviews-site/raw/smartag/TR1-需求分析.md
# 期望：11（2026-10-09 实测）

# 合并 OR 视图（评审站）
rg -c 'OR-SAG-|OR-COG-' reviews-site/raw/01-OR-list-merged.md
```

| 项目 | 功能需求编号体 | 条目数（复算） | 真源路径 |
|------|----------------|----------------|----------|
| **COG** | `R-COG-01`…`18` | **18** | `reviews-site/raw/02-需求分析.md` §4 |
| **COG** | OR | **7** | 同上 + `docs/ipd/TR1/01-OR-list.md` |
| **SAG** | **无 R-SAG-xx 表**；OR→验收列 | **8 OR** | `reviews-site/raw/smartag/TR1-需求分析.md` §2 |
| **合并** | OR-SAG **8** + OR-COG **7** | 15 OR | `docs/ipd/TR1/01-OR-list-merged.md` |

**拟答复要点（#33，待总裁确认）**：

1. R 层 = **IPD TR1 功能需求章节编号**，COG 用项目前缀 `R-COG`，**不是**编排层新发明。
2. **`02-需求分析.md` 仅 COG**（标题 L1、范围 L40）；SAG 需求在 **`smartag/TR1-需求分析.md`**，评审站 C2 需同时打开合并 OR 与 SAG 件（`serve.py` CHAPTERS C2 关键词「需求」会两类都归 C2）。

---

## 3. 批注 #34 · DFX 维度补全表（拟增补，待主编/总裁采纳）

> 现行 COG §5 共 **7 行**（L102–112）。下表为 **拟增补** 4 维度 + **可复算判据**；**未写入真源前不构成验收义务**。

| DFX 维度 | 拟要求（一句话） | 可复算判据（命令/字段） | 证据真源候选 |
|----------|------------------|-------------------------|--------------|
| **易用性** | 总裁/宿主 **零记忆命令**；配置改档位 **不改码**；失败 **skip 不弹错** | ① `grep -cE '记住\|记一笔\|/remember' <30轮日志>` = 0（R-COG-01）② 改 `config/cognition.json` 的 `injectBudgetTokens` 后 `git diff --stat plugins/cognition` 为空（R-COG-16）③ 停 OLLAMA 10 轮对话成功 10/10（R-COG-12） | `tools/cog-tr2/mech/scenario-30-full.log`；故障注入脚本 |
| **可扩展性** | 嵌入模型/store 路径/预算 **单文件配置**；换模型 **须标签可比** 或重嵌入，禁止静默失效 | ① `jq 'keys' config/cognition.json` 覆盖 `FROZEN_KEYS` 11 键（与 `index.js` L82 一致）② `model-label-test.py` T2/T3：`grep -c '"reason":"model_mismatch"' trace` ≥1 且 inject=0 当跨模型 ③ **无**外接索引插件：`rg 'plugin.*index' plugins/cognition` 仅进程内 Map | `plugins/cognition/index.js`；`tools/cog-tr2/mech/model-label-test.py` |
| **可演进性** | 存储 **append-only + stale**；迁移/回滚 **可审计**；演进提案 **不自动 apply**（对齐 IPD Hermes §8 精神） | ① 淘汰后 `grep '"state":"stale"' store` 条数 ≥1 且物理行数不减（R-COG-09）② `tools/cog-migrate-memory.py` 二次运行 store sha1 不变（R-COG-18 J1）③ `enabled=false` 一步 no-op：`grep 'enabled=false' 宿主日志` + 无 inject 事件 | `tools/cog-migrate-memory.py`；store/trace |
| **操作安全** | 防 **误操作**：无记忆 CRUD UI；并发写 **锁/原语**；降级 **fail-closed**（只 skip 不扩权）；迁移窗口 MEMORY **只读** | ① `rg -rEl 'memory(List\|Crud\|Editor)' plugins/cognition` 空（R-COG-03）② 并发脚本 4 条机械判据 PASS（R-COG-17）③ `enabled=false` / 嵌入不可用 / timeout 均 **无**未捕获异常且对话继续（R-COG-11/12）④ 迁移 `--readonly-window` 内 MEMORY.md 写次数 = 0（R-COG-18 J3） | `tools/cog-tr3/concurrency-*.py` 日志；`DEGRADE-CONTRACT.md` |
| **数据安全**（已有，保留） | store 不出本机 | 运行期出网记忆正文 = 0；store 路径在本地磁盘（§5 L111） | 抓包/白名单审计 |
| **操作安全 vs 数据安全** | 数据安全 = **保密性/不出网**；操作安全 = **误配/误删/误并发/误迁移** 的可控与可回滚 | 上表操作安全判据；数据安全判据不变 | — |

### 3.1 与 IPD 模版 / CHECKLIST 对齐建议（流程项，非代裁决）

| 参照 | 动作建议 |
|------|----------|
| `vcompany-ref/03-ipd/TR1-检查单_草案.md` 必过项 L27 | Charter / **DFX §4** / 架构 L1–L4 |
| `VC-V1-需求分析和系统设计.md` §5 | 扩展至 **10+ DFX**（含易用性 L315、可扩展性 L312） |
| `reviews-site/serve.py` **C6** | 增补后的 DFX 归 **C6 可靠性/DFX** 章评审 |
| COG 真源 | 采纳后由 **主编** 改 `reviews-site/raw/02-需求分析.md` §5 + `docs/ipd/TR1/02-需求分析.md` 同步 |

---

## 4. 缺口类型汇总

| ID | 缺口 | 类型 | 建议 WO/门 |
|----|------|------|------------|
| G-32a | §2.2 未显式写清「读=向量检索」 | 文档 | 主编补 1 段 In/Out 互参 |
| G-32b | 无标准外部 KB ingest | 产品/契约 | CCB + `memory-interface.yaml` |
| G-33a | SAG 无 R-SAG 编号表 | 文档一致性 | 可选：SAG 建 §4 R-SAG 或维持 OR 表但评审站显式链接 |
| G-34a | COG DFX 仅 7 行 | 模板对齐 | 采纳 §3 表写入 §5 |
| G-34b | 操作安全无独立 R 条目 | 追溯 | 可并 §5 DFX 或增 R-COG-19（需 OR 映射决策） |

---

## 5. 未解风险（REQ 席如实登记）

1. **语义检索质量依赖嵌入模型与阈值**（R-COG-02 改写型问法风险；发货档 nomic@0.65 曾 2/5，bge-m3@0.65 复算 5/5 —— **配置变更未闭环总裁裁决**）。
2. **外接手写 JSONL** 可绕过抽取纪律，**无 ingest 审计/trace** → 操作安全与溯源缺口。
3. **SmartAG emit → COG** 未定义时，OR-SAG-002 **无法终验**。
4. **DFX 增补未入真源前**，TR2 判定表 **不会**自动覆盖易用/可扩展/可演进/操作安全。

---

## 6. 评审 verdict（留空）

| 项 | verdict | 签字 |
|----|---------|------|
| #32 检索语义说明 | ☐ 采纳 ☐ 修改 ☐ 驳回 | ______ |
| #32 外部注入策略 | ☐ 仅离线 ☐ 做 ingest API ☐ 其它 | ______ |
| #33 R 层与文档范围 | ☐ 采纳 ☐ 修改 | ______ |
| #34 DFX 补全表 | ☐ 写入 §5 ☐ 裁剪 ☐ 延期 | ______ |

---

## 7. 复算命令速查（单块复制）

```bash
# === 检索语义 ===
cd /home/cx/dptest
rg -n 'function retrieve|embedQueryRaw|scoreThreshold|cosine' plugins/cognition/index.js
jq '{topK,scoreThreshold,embedModel,retrieveTimeoutMs}' config/cognition.json
rg -i 'ontology|知识图谱|neo4j' plugins/cognition docs/cog; echo "kg_hits=$?"

# === 外部注入 ===
rg -n 'ingest|bulkImport|importStore' plugins/cognition tools || echo NO_API
test -f tools/cog-migrate-memory.py && echo migrate_script=YES
ls /home/cx/smartag/data/contracts/active 2>&1

# === R 层 / 条目计数 ===
rg -o '\*\*R-COG-[0-9]+\*\*' reviews-site/raw/02-需求分析.md | sort -u | wc -l
rg -c '^\| OR-SAG-' reviews-site/raw/smartag/TR1-需求分析.md

# === DFX 现状行数 ===
rg -c '^\| \*\*' reviews-site/raw/02-需求分析.md | head -1
sed -n '/^## 5\. 非功能需求/,/^## 6\./p' reviews-site/raw/02-需求分析.md | rg -c '^\| \*\*'
# 期望 DFX 表数据行 ≈ 7（不含表头）
```

---

*文档结束 · 拟答复草稿，待总裁确认闭环*
