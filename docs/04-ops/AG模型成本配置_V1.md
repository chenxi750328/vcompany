# AG 模型与成本配置 · V1

> **来源**：WO-BON-COST-01（BON AG成本模型配置设计）  
> **机读路由**：`data/model-routing-config.json`  
> **状态**：建议稿；**未改** `team-members.json` 通道字段，待 WO-IMPL-MODEL-ROUTE-01 验证后生效

## 1. 结论摘要

| 项 | 结论 |
|----|------|
| VP 会话 | 日常规划/巡检/heartbeat → **composer-2-fast**；验收/裁决/冲突 → **Sonnet**；VP 不用 Opus |
| 最大 ROI | ① VP 日常降级 ② 架构/系工 checklist 评审 → DS Pro ③ CCB 低风险变更 → DS Pro |
| 月成本（估） | ¥3,200–4,800 → ¥2,650–3,950（**↓15–25%**） |
| 不动 | 架构师正式 Opus、PO DS V4 Pro、开发 composer-fast |

## 2. 任务类型分级

| 级别 | `taskType` | 定义 |
|------|------------|------|
| Deep | `deep_review` | 原创设计、复杂推理、上下文 >8K |
| Standard | `standard_doc` | 需求分析终稿、评审、中等文档 |
| Routine | `routine` | 实现、格式化、巡检、简单判断 |
| Heartbeat | `heartbeat` | 打卡、状态汇总 |
| Probe | `probe` | 探针、固定格式采集 |

## 3. 岗位推荐（节选）

| 岗位 | 任务类型 | 推荐模型 | 成本变化 |
|------|---------|---------|---------|
| VP | Standard / Routine | composer-2-fast | ↓ 订阅配额 ~60% |
| VP | Deep（验收/裁决） | Sonnet 4.6 | 不变 |
| 架构师（正式） | Deep | Opus | 不变 |
| 架构师（评审） | Routine（checklist） | DS Pro | ↓ API ~40% |
| 系统工程师（正式） | Routine（§1-3） | DS Pro | ↓ API ~25% |
| 系统工程师（正式） | Standard（§4-6） | Sonnet | 不变 |
| QA | Standard（集成评审） | Sonnet | 按需 ↑ |
| CCB | Routine（文档/配置） | DS Pro | ↓ API ~50% |

## 4. 自动分流（实现要点）

1. **PO 打标**：spawn 时在 `scheduling-input` / `extra` 注入 `taskType`
2. **Gateway 路由**：读 `data/model-routing-config.json` → 选模型
3. **升级链**：routine 连续 2 次 fail → `standard_doc`；standard 连续 fail → `deep_review`
4. **配额保护**：订阅内 opus/sonnet 日上限，超限 fallback DS V4 Pro
5. **审计**：`{role, taskType, model, tokens}` 写入成本归档

## 5. 后续工单

| WO | 内容 | 验收 |
|----|------|------|
| WO-IMPL-MODEL-ROUTE-01 | `ag_dispatch` + Gateway 读路由表 | spawn 带 taskType 时模型正确 |
| WO-IMPL-MODEL-ROUTE-02 | 按表更新 `team-members.json` channel/costTier | 看板成本列与路由一致 |
| WO-IMPL-MODEL-ROUTE-03 | 跑 3 类任务质量回归 | 降级后 gate 仍 PASS |
