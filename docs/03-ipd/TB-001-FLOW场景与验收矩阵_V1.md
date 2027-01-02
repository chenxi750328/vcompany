> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# TB-001 · 单条团建 FLOW · 场景分析与验收矩阵 · V1

> **总裁/VP 口径（2026-05-26）**：一条团建 FLOW 要分析 **很多场景**；**实现可以简化，分析不能遗漏**——任一遗漏都可能冲击 L1～L5 架构。  
> **定位**：TR1 **必读过路**；PDCP 锁范围；M1 FlowRunner **按本矩阵实现**，M0 **按子集执行 + 显式人工节点**。  
> **配套**：[TB-001-团建执行流与IPD映射_V1](TB-001-团建执行流与IPD映射_V1.md) · [TB-001-可靠性异常与重试_V1](TB-001-可靠性异常与重试_V1.md) · [TR1-领域架构与运行时_V1](TR1-领域架构与运行时_V1.md) · [编排演进与复用分析_V1](../05-arch/编排演进与复用分析_V1.md)

---

## 1. 原则：分析全集 vs 实现子集

**TR1 编排收口（总裁确认）**：**动态执行 + 静态契约 + 可 replay 状态带** —— 类 PyTorch 动态图的是 **运行时分支**；Charter/benchmark/Tier 是 **静态图契约**；`traceId`/`artifactOk`/roster 是 **tape**。CCB/总裁只改契约，见 §4.10。

| | 要求 |
|--|------|
| **场景分析（本文件）** | **全集**：正常/异常/边界/环境/人工/成本/纪律；每条映射架构层与验收 Tier |
| **M0 实现** | **子集**：PO Hub + 已有脚本 + VP 队列；允许 **不实现** 自动化，但 **不得假装已分析** |
| **M1 实现** | 在 Tier T0/T1 上 **强制** `spawn → await → verify → artifactOk` |
| **禁止** | 为省 TOKEN 删掉场景分类；用「团建简单」跳过 verifyTier |

```text
  场景全集（本文） ──► 架构约束（L1～L5）
         │
         ├──► M0：人工兜底 + 最小脚本
         └──► M1：FlowRunner 只实现已分析且 Tier≤T1 的自动化
```

---

## 2. 「一条团建 FLOW」指什么

在 vcompany 语义下，**一条 FLOW** = 对 **单个 benchmark 行**（`benchmarkId` + `agentId`）从进入到终态的 **完整编排**，不是「23 人一口气跑完」。

```text
FLOW-TB-001-{benchmarkId}:
  enter → dispatch → run → verify → score → (retry|escalate|close)
```

**23 人团建** = **23 条并行 FLOW 实例** + **1 条团队汇总 FLOW**（`tb-001-score.sh` + VP-TB-001）。

团队级 FLOW 额外场景：cap 破线、参与率、meanScore、L1 门槛——见 §4.8。

---

## 3. 场景维度（分析轴 · 不可删）

分析任一条 `FLOW-TB-001-*` 时，**逐轴打勾**，缺轴即 TR1 风险。

| 轴 | 问什么 | 架构影响 |
|----|--------|----------|
| **A 正常路径** | spawn 成功、产出路径正确、验收 PASS | L2 编排、L3 Adapter、artifact 契约 |
| **B 运行时** | 异步终态、超时、cancel、并发批 | L3 invokeAsync/await、§3 同步封装 |
| **C 产出** | 空输出、格式不符、路径错、部分完成 | L1 acceptance、delta prompt |
| **D 验收 Tier** | T0 脚本 / T1 API / T2 LLM-judge / T3 人审 | L2 是否可自动 green |
| **E 异常 E1–E5** | 网关/模型/纪律/环境/cap | L4 billable、重试策略 |
| **F 重试** | attempt、退避、retry 池、green 后禁跑 | L1 roster 字段、可靠性 §4 |
| **G 环境与拓扑** | WSL vs Windows、Gemini、OpenClaw 可达 | Adapter 路由、E4 skip |
| **H 成本与 DFX** | 单人不超 ¥2、团队 ¥50+¥10、billable 门 | L4 UsageEvent、L5 成本演进 |
| **I 纪律** | Shell-only、禁 Sonnet、禁 AG 横向 | spawn-routing、E3 |
| **J 编排角色** | PO spawn、VP 签字、总裁 skip | 权限边界，非 FLOW 自动 |
| **K 数据流** | 无 stage 传递、仅文件/roster | LESSONS #001 |
| **L 演进与规范** | artifactOk → score → EvolutionProposal | L5、spec-run 同构 |
| **M 升级/CCB** | 改基线 vs 可重试失败 | 见 §4.10；**多数异常不进 CCB** |
| **N 外部 Review 触发** | PR/CI/Codex/人 CR 作为 **Signal** | 见 §4.11；**与单条 benchmark 内循环分离** |

---

## 4. 场景目录（全集清单）

### 4.1 正常路径（A）

| ID | 场景 | 期望终态 | verifyTier |
|----|------|----------|------------|
| A1 | 一次 spawn，产出满足 acceptance | `green`, `artifactOk=true` | T0/T1 |
| A2 | PO 分批（4～6）全部完成 | 23 行均 green | 汇总 T0 |
| A3 | 团队 score 达标 | `teamPass.allOk` | T0 脚本 |

### 4.2 运行时（B）

| ID | 场景 | 编排行为 | M0 | M1 |
|----|------|----------|----|----|
| B1 | spawn 立即返回 runId | 记录 `running` | PO | Adapter |
| B2 | 子会话超时 `timeoutRunningSec` | E1，退避重试 | PO 盯 | Flow 自动 |
| B3 | PO 未 yield 即报全员完成 | **流程违规** | 纪律 | 门禁 |
| B4 | 并行批部分先完 | 先验先 `artifactOk`，不等待批内他人 | PO | awaitAll 分项验 |

### 4.3 产出与验收（C + D）

| ID | 场景 | 处理 | 当前团建 gap |
|----|------|------|----------------|
| C1 | 文件不存在 | FAIL，E2 或重试 | mkt-01 可机读 |
| C2 | 字段不足（如 insight 仅 2 条） | delta prompt，非全文重写 | 需 PO |
| C3 | eng-01 只 commit 无 diff | FAIL | **checker 缺口** |
| C4 | manual 项「写得不好」 | **T3**，调度器 **不得** 标绿 | 17/23 manual |
| C5 | ops-01 占位恒 PASS | **分析识别为假自动** | 须改 T3 或真脚本 |
| D1 | T0 脚本 FAIL | `failed` → 重试策略 | 仅 5 类 checker |
| D2 | T1 需 GitHub/CI | 团建 **未要求 PR**；若未来要，须 Adapter+token | 架构预留 |
| D3 | T2 LLM 评审 | 可选、单独 cap | 不在 M0 |
| D4 | T3 VP 批 | `skipped` 或 VP 代签 | 允许 ≤1 🔴 |

### 4.4 异常 E1–E5（E）

| 代码 | 场景 | FLOW 动作 | 架构字段 |
|------|------|-----------|----------|
| E1 | 5xx/超时 | 退避重试 ≤2 | `lastErrorCode`, attempt++ |
| E2 | 空/格式错 | 缩短 prompt 重试 1 次 | delta |
| E3 | 纪律（如 Sonnet 做 infra） | **不重试**，🔴 | discipline=0 |
| E4 | Gemini/WSL 不通 | 不盲目 spawn；Windows/人工 | skip + 证据 |
| E5 | 超 cap | **停止**该 AG/全队 | VP 批扩容 |

### 4.5 重试与幂等（F）

| ID | 场景 | 规则 |
|----|------|------|
| F1 | 已 `artifactOk` 仍 spawn | **禁止**（R4） |
| F2 | 失败 attempt | `billable=false` 默认 |
| F3 | `attemptCount >= maxAttempts` | `failed_final` |
| F4 | 部分产出可验收 | 只重试 **未过验收段** |

### 4.6 环境与拓扑（G）

| ID | 场景 | 分析结论 |
|----|------|----------|
| G1 | 市场步 Windows Gemini | 验收读 **文件路径**，不验 WSL spawn |
| G2 | OpenClaw 网关 down | E1/E4；**不**绑 Workflow `/api/ors` 当业务验收 |
| G3 | redis/预算 frozen | ops 探针可读；与团建 spawn 门禁分离 |

### 4.7 成本与 DFX（H）

| ID | 场景 | 分析结论 |
|----|------|----------|
| H1 | 成功路径 ≤¥50 | PDCP 承诺 |
| H2 | 重试吃预备池 ≤¥10 | 失败 attempt 默认不计主账 |
| H3 | 无 UsageEvent 仍标绿 | **违规**；M1 补采集 |
| H4 | artifactOk=false 仍 billable | **违规**；R1 |

### 4.8 团队汇总（23 条实例之上）

| ID | 场景 | 验收 |
|----|------|------|
| T1 | 参与率 <95% | teamPass 失败 |
| T2 | meanScore <70 | teamPass 失败 |
| T3 | ≥22 人 L1（score≥60） | Charter 目标 |
| T4 | VP 无签字 | TB-001 **未结案** |

### 4.9 权限与角色（J）

| 角色 | 在 FLOW 中 |
|------|------------|
| PO | 唯一 spawn；写 roster；**不能**代替 T3 语义验收 |
| VP | T3 批、teamPass、VP-TB-001；可读脚本输出 |
| **陈小七** | CCB/站会 **组织者**；团建微交付 BM-GOV-02（议题 1 条），**不**代替 PO spawn |
| 总裁 | Go/扩容 cap；PDCP 承诺破口；CCB 无法一致时终裁 |

### 4.10 升级阶梯与 CCB（M · 易复杂处）

> **复杂感来源**：同一条 FLOW 上叠了 **重试、VP 验收、CCB、总裁** 四条线。  
> **收口原则**：**可恢复失败**走 PO；**改基线**才进 CCB；**动承诺**才找总裁。  
> 公司级 CCB 真源（agent江湖仓，供 RACI 对齐）：`agentfuture/docs/CCB决策流程.md` — vcompany **不绑**其业务队列，团建仅 **轻量站会 CCB**。

```text
  E1/E2 可重试 ──► PO（退避 / delta prompt）
  E3 纪律 ───────► VP（不重试，🔴）
  E4 环境 ───────► PO skip/人工 或 VP 代验（默认不进 CCB）
  E5 超 cap ─────► 先 VP；需破 PDCP 承诺 ► CCB 议题 ► 总裁
  改 Charter/benchmark/OR/架构基线 ──► CCB（必）
  teamPass 失败且要改目标 ────────────► CCB ► 总裁
```

| 升级级 | 谁 | 典型触发 | **不**触发（避免 PyTorch 化） |
|--------|-----|----------|-------------------------------|
| **L0 编排** | PO | 单次超时、格式不对、attempt&lt;max | — |
| **L1 验收** | VP | T3 语义批、`failed_final` 是否算 🔴、纪律 E3 | 每条 green 都过 VP |
| **L2 CCB** | 陈小七组织 · PO 主席 · 成员见江湖 CCB  doc | 见下表 **CCB-*** | 单次 spawn 失败、单人 🔴 |
| **L3 总裁** | 陈菩提 | cap&gt;¥60、团建 No-Go、CCB 僵局 | 日常重试 |

**团建期 · 须走 CCB 议题（分析必列，执行可站会 15min）**

| ID | 场景 | 为何不是 PO 能定 |
|----|------|----------------|
| CCB-1 | 修改 TB-001 **成功标准**（23/22、meanScore、cap） | 改 Charter/PDCP 基线 |
| CCB-2 | 新增/删除 benchmark 或换 **agentId 编制** | 资源与范围变更 |
| CCB-3 | 团队 **spent &gt;¥50** 且要用预备池 **&gt;¥10** 或总破 **¥60** | 成本承诺 |
| CCB-4 | **≥2 人** `skipped`/环境豁免 导致参与率或 L1 目标需改 | 团队指标破口 |
| CCB-5 | 引入 **新验收方式**（如团建必做 PR/CI） | 架构/流程变更 |
| CCB-6 | 纪律 **系统性**（非单人）如路由大面积 Sonnet | 治理变更 |

**团建期 · 明确不进 CCB（仅 PO/VP）**

| 场景 | 处理 |
|------|------|
| E1/E2 单人失败、重试未用尽 | PO |
| 单人 `failed_final`（Charter 允许 ≤1 🔴） | VP 记入 summary |
| Gemini 单人 Windows 交付 | E4 + VP 验文件 |
| ops-01 探针失败 | PO 重试或 VP skip |

**与 BM-GOV-02 关系**：团建不要求开 **正式 CCB 全会**；要求 **至少 1 条 CCB 议题进纪要**（演练治理槽位）。若团建中触发 CCB-1～6，由陈小七 **追加议题**，PO 主持，VP 列席，**记录决议号** 写入 `data/tb-001-summary.json` 的 `ccbRefs[]`（字段 TR1 可选，M0 可手填）。

**架构含义（L2）**：FlowRunner/M1 只需识别 `escalation: none|vp|ccb|ceo`，**不**实现 CCB 辩论逻辑；CCB 是 **人治节点**，与 T3 同级但管 **基线** 而非 **单条产出质量**。

### 4.11 外部 Review 作为触发源（N · 总裁关切）

> **问题**：不是「Review 评论内容」本身，而是 **有人/有 bot 做 Review** 会在编排里 **新开一条边** —— 和 spawn、verify 并列的 **触发源**，类似动态图里多一个 `backward` 钩子。  
> **实例**：GitHub PR #1 上 `chatgpt-codex-connector` 自动 review（见 `docs/04-ops/问题记录_20260526_Codex-PR1.md`）。

```text
  [代码/文档变更] ──push──► [打开/更新 PR]
                                │
            ┌───────────────────┼───────────────────┐
            ▼                   ▼                   ▼
      vcompany-ci          Codex review          人 CR / VP
      (T0 脚本)            (T2 可选)             (T3)
            │                   │                   │
            └─────────┬─────────┴─────────┬─────────┘
                      ▼                   ▼
              await_merge_gate?      可能 re-run verify
                      │
                      ▼
                 merge → 下游 FLOW 才继续
```

| 触发源 | 事件 | 编排上算什么 | 默认谁付费 | 当前 TB-001 |
|--------|------|--------------|------------|-------------|
| **CI** (`vcompany-ci`) | `pull_request` / `push` | T0 验收 Signal | GitHub Actions 分钟 | PR 文档批 **会跑**；**不**进 23 人 roster |
| **Codex bot** | PR open / ready / `@codex review` | T2 建议性 Signal | **开通 Codex 的 ChatGPT 账号** | PR #1 已触发；**不**阻塞团建 |
| **人 CR** | `pull_request_review` approved | T3 或 merge 门禁 | 人时 | 团建 benchmark **未要求** |
| **VP/TR 签字** | 域内文件 + 签字号 | T3（域流程） | — | TB-001 结案用 VP-TB-001，**非** GitHub PR |

**对 WORKFLOW 架构的影响（要点）**

| # | 影响 |
|---|------|
| 1 | **多调度器** — PO spawn 一条线，GitHub/Codex/CI 又一条线；若不建模会 **抢终态**（以为 merge=团建 green） |
| 2 | **状态须拆分** — `artifactOk`（单任务产出）≠ `prReviewOk`（合并前门）≠ `vpSignOk`（域结案）；**禁止混在一个 status** |
| 3 | **动态图变长** — 每次 `git push` 可重触发 CI + Codex → 新 attempt 式消耗（TOKEN/分钟），要在 L2 设 **防抖/仅 draft→ready 评一次** |
| 4 | **M0 团建** — 23 人 FLOW **不绑 PR**；文档 PR 的 Review **平行发生**，不改变 benchmark 定义 |
| 5 | **M1+** — 若 ENG 走 PR，Flow 须显式节点：`verify → open_pr → await_checks(T0+T1) → optional_codex(T2) → await_human(T3) → merge` |
| 6 | **与 CCB 关系** — Review 改 **实现** 一般不进 CCB；Review 暴露要 **改 cap/范围** → CCB（§4.10） |

**团建 WORKFLOW 结论（当前 v1）**

- **Codex/人 Review 不是 TB-001 的必经节点**；团建闭环仍是 roster + VP-TB-001。  
- **作为触发源的影响**：只作用于 **「文档/代码进 main」那条支路**；若 PO 误把「PR 合并」当「团建完成」，则 **流程违规**（与 W4 伪造验收同型）。  
- **要在意的是架构**：日后任何带 PR 的 benchmark，必须把 Review 登记为 **独立 Signal**，写入 tape（谁评、哪 commit、结论），不能藏在 chat 里。

**M1 字段建议（可选）**：`prUrl`、`lastReviewAt`、`reviewGate: ci|codex|human|none`、`mergeAllowed`。

---

## 5. 验收 Tier（架构绑定）

| Tier | 含义 | 调度器能否自动 green | 团建现状示例 |
|------|------|----------------------|--------------|
| **T0** | 本地脚本/schema/文件 | **必须能**（M1） | mkt-01, eng-01, gov-01, ops-02 |
| **T1** | 外部 API（curl、gh checks） | **能**，需集成 | ops-01（应升级或改 T3） |
| **T2** | LLM-as-judge | 可选，独立预算 | 未用 |
| **T3** | 人审（VP/PO 语义） | **不能**；仅 `awaiting_vp` | 多数 PRD/ARCH/QA 条 |

**架构风险（当前）**：benchmark 标 `manual` 但未标 **T3**，易被 PO **直接 green** → 违反 R-12。

**TR1 要求**：`tb-001-benchmark.json` 每条增 `verifyTier`（本文件发布后纳入检查单）。

---

## 6. 场景 → 架构层影响（速查）

| 层 | 由哪些场景倒逼 |
|----|----------------|
| **L1** | roster 状态机字段、acceptance、benchmark 幂等路径 |
| **L2** | 强制 verify 步骤、批调度、重试/升级、禁止跳步 |
| **L3** | 异步/同步、cancel、多环境路由 |
| **L4** | UsageEvent、billable↔artifactOk、cap 告警 |
| **L5** | 仅 artifactOk 的 score 进入 EvolutionProposal |
| **规范臂** | spec-run 与 TB-001 **同构**：publish → run → verify |

---

## 7. 实现简化策略（分析仍全做）

| 能力 | M0（团建） | M1 |
|------|------------|-----|
| 23 条 FLOW 全自动 | 否 | 是（T0/T1） |
| T3 人工队列 | PO+VP 表格/看板 | `awaiting_vp` 状态 |
| FlowRunner 代码 | 无 | 有 |
| 场景分析文档 | **本文全集** | 不删场景，只加自动化 |
| PR/CI 验收 | **不在团建** | 可 SPEC-RUN / TR3 |

---

## 8. TR1 / PDCP 检查（新增）

- [ ] 本文件 §4 全表已在 TR1 评审过「无遗漏争议」
- [ ] 每条 benchmark 将映射 `verifyTier`（可后补 JSON，原则 TR1 锁）
- [ ] M0 明确：哪些场景 **人工兜底**、哪些 **禁止假装自动**
- [ ] PDCP 引用：团建 FLOW 场景全集 **分析完成**；实现 **M0 子集**

---

## 9. 修订

- `20260526` V1：总裁 — 团建 FLOW 场景分析不可省略；实现可分期  
- `20260526-2` 增 §4.10 升级阶梯与 CCB 触发（多数异常不进 CCB）  
- `20260526-3` 增 §4.11 外部 Review（PR/Codex/CI）为编排触发源
