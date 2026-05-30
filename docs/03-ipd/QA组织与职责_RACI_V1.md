# QA 组织与职责（RACI）· V1

> **一句话**：**VP 对质量结果负责**；**QA 执行由专职 AG + 评审 AG + 机读 gate 分工**；**PO 只保证流程触发，不代替 QA 签字**。

---

## 1. 角色总表

| 角色 | 谁 | RACI | 做什么 |
|------|-----|------|--------|
| **总裁** | 陈菩提 | **A** 裁量 / 例外 | TR1/PDCP Go-NoGo；裁剪表联签；**不**手跑 gate |
| **VP · 质量负责人** | 陈小五（人类 + vp-agent） | **A** 质量策划 · **R** 门禁基线 | 定 `qa-gate-baseline`、缺陷密度目标、TR1 质量签字；互搏定案；看板与 `qa-routine-sync` |
| **PO** | 陈小二（main） | **R** 流程 · **C** QA | spawn 前跑 `spawn-access-check`；收束团建；**不**自报「QA PASS」 |
| **QA 检查 AG** | 陈方瑟（chenfangse） | **R** 检查项/清单 | TB-001 `QA-02` 微交付；检查单条目；缺陷登记 |
| **评审 AG（文档/架构/代码）** | 陈正孤（claude-agent） | **R** 同行评审 | `arch_review` / `or_format`；TR1 文档与 schema 评审；spawn 路由见 agentfuture |
| **测试 AG** | 陈正齐（llama-agent） | **R** 测试验证 | `test_verify`；vitest/探针；**非** QA 策略 owner |
| **开发 AG** | 陈正飞（cursor-agent） | **R** 实现 · **I** 被评 | 补丁作者；须过 CR + CI，不兼 QA 签字 |
| **机读 gate** | CI / scripts | **R** 客观验收 | `qa-baseline-run`、`qa-delivery-scope-check`；失败 BLOCK |

**A**=问责 **R**=执行 **C**=协商 **I**=知情

---

## 2. TR1 阶段谁干什么

| 工作项 | 主责 (R) | 问责 (A) | 说明 |
|--------|----------|----------|------|
| QA 计划 / 缺陷密度目标 | VP | 总裁 | 本文 + `qa-defect-baseline.json` |
| TR1 文档评审（需求/架构/检查单） | claude-agent | VP | 输出评审意见 → `qa-defect-log` |
| TR1 schema/地基 scripts 代码评审 | claude-agent | VP | 与 `tr1RequiredReviews` 清单一致 |
| 机读门禁维护 | VP（陈正飞可 PR 实现） | VP | CI BLOCK |
| 交付范围登记 | VP | 总裁 | `delivery-scope-v1.json` |
| 缺陷登记与密度观测 | 陈方瑟 + VP | VP | 建立期，不造假基线 |

---

## 3. 团建 / C10 以后

| 工作项 | 主责 | 说明 |
|--------|------|------|
| 每日构建 / CI | 平台（陈方筑类）+ VP 看护 | GitHub Actions |
| benchmark 验收 QA 条 | 陈方瑟 | PO spawn，VP 记分 |
| AG 缺陷基线 v1 | VP 发布 | 团建 `tb-001-summary` + defect log |
| 发布门禁签字 | VP | PDCP 裁剪表 + qa-baseline 全绿 |

---

## 4. 明确「不是 QA」的事

| 角色 | 不是 QA 的原因 |
|------|----------------|
| 总裁 | 决策，不执行检查 |
| PO | 编排；PM 自报 PASS 无效（副总裁章程） |
| cursor-agent | 作者，不能自审合并 |
| quality-auditor（agentfuture 巡检） | 运维/全链路视角，**不替代** vcompany TR1 文档/代码评审 |

---

## 5. spawn 路由（执行 QA 任务时）

| taskType | agentId |
|----------|---------|
| `arch_review` / `or_format` | `claude-agent` |
| `test_verify` | `llama-agent` |
| `engine_code` | `cursor-agent`（实现，非 QA） |

QA 清单类任务：`chenfangse` 或 VP 指定 prompt 模板。

---

## 6. 修订

| 日期 | 说明 |
|------|------|
| 20260529 | 首版 RACI，回应「谁来干 QA」 |
