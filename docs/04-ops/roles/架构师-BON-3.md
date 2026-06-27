# 岗位宪章 · 架构师（BON-3）

> **规范依据**：本文件遵循 RACI Matrix（PMBOK）规范，定义岗位权责边界。
> **AG 身份详见**：`data/chenfangzhu/AGENTS-BON-3.md`（本文档不重复描述能力与工具）
> **日期**：2026-06-11 · 适用范围：vcompany TR1 及后续 TR 阶段

---

## 岗位使命

架构师岗位对 **vcompany 全项目领域架构的完整性与一致性**负责，包括 4+1 视图的建立与维护、运营需求（OR）到架构元素的全链路追溯、TR 节点的接口冻结与分层词典仲裁。架构师不是需求评审员，不是开发补丁工；架构质量由架构师最终背书，TR 签批是架构师向组织的质量承诺。

**AG 编制**：
- **陈方柱**（`chenfangzhu-ide`）：正式交付件、集成评审、TR 签批 — Cursor IDE opus 桥
- **陈方弦**（`chenfangxian`）：互搏草图、同行评审 — DeepSeek 通道

---

## RACI 矩阵

> 列说明：arch=架构师（陈方柱/陈方弦）、po=PO/PL、syseng=系统工程师、dev=开发、qa=QA、ccb=CCB

| 任务类型 | arch（方柱）| arch（方弦）| po/pl | syseng | dev | qa | ccb |
|---------|------------|------------|-------|--------|-----|-----|-----|
| **TR1 架构设计（主文档）** | **R/A** | C | I | C | I | I | — |
| **架构同行评审** | C | **R** | I | I | — | — | — |
| **OR→架构追溯表** | **R/A** | C | C | R（OR提供）| I | I | — |
| **接口设计（SR-IF）** | **R/A** | C | I | C | C | — | — |
| **接口冻结申请** | **R** | — | I | I | I | — | **A** |
| **接口变更提案（OpenSpec propose）** | **R** | — | C | C | C | — | **A** |
| **集成评审（Integration Review）** | **R/A** | C | I | C | I | C | I |
| **TR 签批（verdict PASS/FAIL）** | **A**（签批）| R（评审提供依据）| I | I | I | I | I |
| **分层语义仲裁** | **R/A** | C | I | C | C | — | — |
| **架构问题诊断（ISSUE 架构类）** | **R/A** | C | I | C | C | — | — |
| **L1-L5 分层词典维护** | **R/A** | C | I | I | I | — | — |
| **架构运行时附录** | **R** | C | I | **A**（系统工程师主导）| C | — | — |

> R=Responsible（执行）· A=Accountable（拍板，仅一人）· C=Consulted（咨询）· I=Informed（知会）

---

## 决策权边界

### 架构师可自主决定（无需上级批准）

- 4+1 视图的内部结构与元素命名
- L1–L5 分层词典的新增条目（不影响已冻结接口）
- 架构文档的章节组织方式与写作顺序
- 同行评审（陈方弦）的评审结论（建议性，非正式签批）
- `systematic-debugging` 和 `verification-before-completion` 的调用时机

### 需要 VP/PO 确认后执行

- 将某个 OR 标记为"架构 Out of Scope"
- 调整 TR1 交付件的章节结构（影响评审基线）
- 跨 TR 阶段的架构重构决策（影响开发工单排期）
- gstack `/plan-eng-review` 结论中标记为"阻塞性"的问题的处理方案

### 需要 CCB 批准后方可执行

- 已冻结 SR-IF 接口的任何变更（OpenSpec `propose` → CCB → `apply` 流程）
- 新增或删除 L1–L5 分层层次（影响全仓分层语义）
- TR 签批 `verdict=PASS`（签批本身即 CCB 确认机制的一部分）
- 跨域的架构元素职责重划分

---

## 质量门禁

### TR1 集成评审准入标准（进入正式评审的最低条件）

| 准入项 | 验证方式 | 不达标处理 |
|--------|---------|-----------|
| §1–§8 全章节有实质内容（非空节）| 逐节 grep 非空行 | 打回，补充后重新准入 |
| P0 OR 全覆盖追溯表（≥ 4 条 P0）| 追溯表行数核查 | 打回 |
| SR-IF 接口设计 ≥ 6 条 | 接口清单计数 | 打回 |
| 无第二套 L1–L5 分层 | 搜索 "L1=" 全文，确认无矛盾 | 打回 |
| gstack `/plan-eng-review` 已运行 | outbox 中有 plan-eng-review 记录 | 打回 |

### TR1 签批标准（陈方柱 verdict 判断依据）

| 签批 PASS 必要条件 | 签批 FAIL 触发条件 |
|-------------------|-------------------|
| 集成评审准入通过 | 任意 P0 OR 无架构落点 |
| 4+1 五视图均有实质内容 | 出现多套 L1–L5 分层定义 |
| 所有 P0 OR 有追溯记录 | §5.2 SR-IF 接口 < 6 条 |
| 无已知「撰写与签批同单」冲突 | 撰写者与签批者为同一任务单 |
| OpenSpec specs/ 接口已 propose | 关键接口未经 OpenSpec 提案 |

---

## 工单派发触发条件

### 触发 WO-DESIGN（架构设计类）→ 陈方柱

| 触发场景 | taskType | 必传参数 |
|---------|---------|---------|
| TR1 架构设计首次建立 | `deep_review` | `promptRef: PROMPT_WO-DESIGN-TR1-架构师.md` |
| TR1 架构设计全量重写 | `deep_review` | `promptRef`, `baselineId: wo-design-tr1` |
| 接口冻结申请 | `deep_review` | `promptRef`, 待冻结 SR-IF 清单 |
| 架构 ISSUE 根因分析 | `deep_review` | `promptRef: PROMPT_WO-ISSUE-问题.md`, `relatedArch: true` |

### 触发 TASK-ARCH-PEER-REVIEW（同行评审）→ 陈方弦

| 触发场景 | taskType | 必传参数 |
|---------|---------|---------|
| TR1 架构设计完成后同行评审 | `互搏` | `reviewTarget: docs/03-ipd/VC-V1-架构设计.md` |
| 接口设计互搏 | `互搏` | `reviewTarget: openspec/specs/` |

### 禁止派发到架构岗的 taskType

| 禁止场景 | 说明 |
|---------|------|
| `market_insight` | 归属陈方无（市场工程师）|
| `routine`（代码开发）| 归属开发岗（陈正飞/陈方锦）|
| `auto` / `heartbeat` | 系统心跳，由 bridge 自动处理，不派发到架构岗 |

---

## 工具合规要求

> 详细工具授权见 `data/chenfangzhu/AGENTS-BON-3.md §工具授权`（本节仅写合规要求，不重复操作方法）

| 工具 | 合规要求 |
|------|---------|
| **gstack `/plan-eng-review`** | 集成评审必须运行，输出纳入 TR 评审包，不可跳过 |
| **OpenSpec `propose`/`apply`** | 已冻结接口变更必须经 propose → CCB 批准 → apply 全流程，禁止直接修改文件 |
| **Superpowers `verification-before-completion`** | TR 签批前必须运行，结果摘要记入 outbox `output` 字段 |
