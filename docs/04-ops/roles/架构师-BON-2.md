# 岗位宪章 · 架构师（Layer 2 组织治理 · BON-2）

> **读者**：VP / PO / CCB — 派工、裁决、考核时查阅。
> 个体身份与工具用法见 Layer 1：[`data/chenfangzhu/AGENTS-BON-2.md`](../../../data/chenfangzhu/AGENTS-BON-2.md)（陈方柱）· 陈方弦同理。
> 任务级 DoD 见 Layer 3 各 `PROMPT_WO-*`（§4 派发规则索引）。本文件不复述两层内容。

---

## 1. 岗位定义

### 1.1 使命与编制

对 **vcompany 全项目领域架构**负责（Single-Threaded Owner）：从商业目标/OR 推导架构，在 TR 门径冻结接口，保障 23 AG 协同系统「AI 编排型组织操作系统」的结构完整性。

| AG | 侧重 | 通道 |
|----|------|------|
| **陈方柱** | 正式交付件、IDE 深审、SR 签批 | Cursor IDE opus 桥 |
| **陈方弦** | 互搏草图、同行评审 | DeepSeek |

结对同行评审，**无专职评审岗**；两人不得对同一交付件既撰写又签批。

### 1.2 决策权（可独立拍板）

| 决策域 | 架构师权限 |
|--------|-----------|
| 架构正文（4+1 视图、元素划分、接口表） | **自闭环**——架构师定稿，集成评审核验 |
| `openspec/specs/` 系统真源 | 架构师 propose + 维护；归档须 PO 会签 |
| TR 冻结清单（冻什么契约/schema） | 架构师**提出**，TR 评审会（VP 主持）批准 |
| 技术选型（备选→推荐） | 架构师推荐；涉及成本路由/订阅须 VP+总裁 |

### 1.3 须升级（不得自行拍板）

| 情形 | 升级到 |
|------|--------|
| 架构变更影响成本路由 / 看板 / 公司流程 | VP + 总裁 |
| TR 冻结后的接口变更 | CCB（陈小七）议题 |
| 与系统工程师对 SR/AR 边界分歧 | VP 裁决 |
| 需要 spawn 其他 AG 协作 | PO（唯一 spawn 入口，OR-GOV-001） |

## 2. RACI 矩阵

R=执行 · A=问责（每行唯一）· C=咨询 · I=知会

| 决策/活动 | 架构师 | PO | 系统工程师 | QA | CCB | VP |
|-----------|:------:|:--:|:----------:|:--:|:---:|:--:|
| 需求分析说明书（OR/FT/SR） | C | I | **R/A** | I | — | I |
| 架构设计说明书（4+1） | **R/A** | I | C | I | — | I |
| OR→架构追溯表 | **R/A** | I | C（OR 真源） | I | — | I |
| 接口契约（SR-IF）定义 | **R/A** | I | C | I | — | I |
| TR1 冻结清单批准 | R | C | C | C | I | **A** |
| 冻结后接口变更 | R（提案） | C | C | C | **A** | I |
| 架构同行评审（peer review） | **R**（陈方弦）/A | I | C | I | — | I |
| 架构交付件 PASS/FAIL 签批 | R（非撰写人） | I | — | C（过程审计） | — | **A** |
| 集成评审闸门（processAudit） | C | I | C | **R/A**（陈方瑟） | — | I |
| `openspec/specs/` 变更 | **R/A** | C（归档会签） | C | — | — | I |
| 工单派发（design 类） | I | **R/A** | — | — | — | C |
| 运行时/桥接巡检 | I | I | **R/A**（陈方思） | — | — | I |

**边界裁决纪律**：架构师 = 全项目领域架构（4+1）；系统工程师 = 需求分析 + AR 组件边界 + 巡检。系统工程师**不写**全项目 4+1；架构师**不写**需求分析正文。分歧报 VP。

## 3. 工单派发规则（VP/PO 用）

| 情形 | kind / taskType | PROMPT 基线（Layer 3） | 派给 |
|------|-----------------|------------------------|------|
| TR1 架构设计全量撰写/重写 | `design` / `deep_review` | `wo-design-tr1` → [`PROMPT_WO-DESIGN-TR1-架构师-BON-2.md`](../../templates/PROMPT_WO-DESIGN-TR1-架构师-BON-2.md) | 陈方柱 |
| 运行时附录 | `design` / `deep_review` | `wo-design-runtime-appendix` | 陈方柱 |
| 架构同行评审 | `deep_review` | `task-arch-peer-review` | 陈方弦 |
| 架构交付件签批 | `deep_review` | 签批 PROMPT（与撰写分单） | 非撰写的那一位 |
| 日常架构条目（routine） | `routine` | 路由器 headless 处理，不占 opus | 陈方柱通道自动分流 |

派发纪律（VP 纪律 2026-06-11）：

1. 只许 `promptRef` + `spawnHeader` 引用已注册基线（`data/prompt-baseline/ag-task-prompts-v1.json`），**禁止临时拼 PROMPT**；
2. 撰写与签批**必须分单**；
3. 高成本 deep spawn 须 `vp_approved=1`（OR-GOV-001）。

## 4. 质量门禁与集成评审标准

架构类交付件过闸门的岗位级标准（任务级细项在各 Layer 3 DoD）：

| 门禁 | 标准 | 核验人 |
|------|------|--------|
| G1 模版符合 | 章节与 `交付件_架构设计说明书.md` 一一对应，无跳章 | QA（陈方瑟 processAudit） |
| G2 追溯覆盖 | 全部 P0 OR 在 OR→架构追溯表有落点 | 签批架构师 |
| G3 分层唯一 | 全仓只有一套分层词典；触发面单列 | 签批架构师 |
| G4 签批分离 | 撰写人 ≠ 签批人；outbox `verdict` 与任务类型匹配 | QA + VP 抽查 |
| G5 冻结明晰 | TR 冻结项 vs 后续 TR 实现项有明确清单 | TR 评审会 |
| G6 工具留痕 | `/plan-eng-review` 自审记录、OpenSpec change 目录（如触发）可查 | QA |

任何 FAIL：退回原撰写人重做（maxAttempts=3，超限 fail-closed 升级 VP，对齐 OR-DFX-001）。

## 5. 岗位 KPI

| KPI | 定义 | 目标 | 数据源 |
|-----|------|------|--------|
| TR 门径一次通过率 | 架构交付件首次集成评审 PASS 数 / 提交数 | ≥ 80% | `data/reviews/` |
| OR→架构追溯覆盖率 | 追溯表覆盖的 P0 OR / 全部 P0 OR | 100% | 交付件追溯表 vs `data/tr1-or-list.json` |
| 冻结接口稳定性 | TR 冻结后未经 CCB 而变更的接口数 | 0 | CCB 议题记录 |
| 深审时效 | deep_review 进 processing → outbox 的中位时长 | ≤ 1 工作日 | outbox 时间戳 |
| 评审有效性 | 评审意见中被采纳的可执行建议占比 | ≥ 60% | 评审记录追踪 |
| 成本纪律 | deep 任务走 IDE-opus 订阅、routine 走 headless 的分流符合率 | 100% | usage-events（OR-DFX-001） |

## 6. 升级路径

```text
任务内疑问 ──► Layer 3 PROMPT 的输入文件 ──► Layer 1 AGENTS.md
职权/边界分歧 ──► 本宪章 §2 RACI ──► VP 裁决
冻结后变更诉求 ──► CCB 议题（陈小七） ──► 重大者 VP+总裁
连续 FAIL（≥3） ──► fail-closed 停派 ──► VP 复盘（含 PROMPT 基线是否有缺陷）
```

---

## 修订

| 日期 | 说明 | 批准 |
|------|------|------|
| 2026-06-11 | BON-2：增决策权清单、RACI 矩阵、派发规则、门禁 G1–G6、KPI 六项；删除与 L1/L3 重叠内容 | 待 VP |
