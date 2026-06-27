# VP · BON 分级委派 · V1

> **机读**：`data/bon-tier-routing.json`  
> **总裁裁定**：IDE 模型不手工切换；高等级由 VP 自动 spawn BON。

## 原则

| 谁 | 用什么 | 做什么 |
|----|--------|--------|
| **总裁 / VP 本会话** | Cursor **AUTO**（或 composer） | 工单、巡检、跑 gate、派 BON |
| **BON 子代理** | 按 A/B/C 选模型 | 设计、分析、收敛——**后台 Task** |

VP **不在本会话里**硬扛 Opus/Fable 级任务；需要时 `Task` 委派，等子代理完成再验收落盘。

## 分级

| 级 | 模型 | 典型任务 |
|----|------|----------|
| **A** | `claude-fable-5-thinking-high` | 多路 BON 收敛、组织/治理方案、总裁裁定材料 |
| **B** | `claude-opus-4-8-thinking-high` | go/no-go、冲突裁决、验收终审、TR1 深审分析 |
| **C** | `claude-4.6-sonnet-medium-thinking` | 单路 BON、结构化规划、问卷/清单；纯表格可降级 `composer-2.5-fast` |
| **D** | 本会话 AUTO | 工单先行、状态汇总、机判验收、**发起** BON |

## 升级链

```
C ──(连续2次不达标)──► B ──(仍不达标)──► A
```

## 与 AG 成本路由的关系

- 本文只管 **VP 会话 + BON 委派**。
- 各 AG 岗位通道见 `AG模型成本配置_V1.md` / `model-routing-config.json`（`WO-IMPL-MODEL-ROUTE-01` 实装）。

## 例外

- **Kimi K2.5**：IDE/`agent` CLI 可用，Task spawn 列表暂无 slug → 需 IDE 手动会话或等 Cursor 开放。
- **架构正式 Deep**：归陈方柱 Opus 岗，不归 VP BON。
