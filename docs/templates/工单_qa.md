# QA / 运维工单模版 · qa

## 前置条件

- 被检查的系统/功能对应 dev 工单已 `status=done`
- `data/task-type-registry.json` 中 dag 节点的 `taskType` 已注册且经 QA 验收
- 调度器（陈小二）在线，`openclaw_gateway` 健康

## 目标

执行**质量检查**或**运维任务**，输出每次可追溯的检查结果；失败节点自动触发问题单。

## 理念原则（来自 GSD / Superpowers / gstack）

- **场景驱动验收**：验收须逐条走用户场景（given/when/then），不允许只看日志说「看起来正常」（GSD verify-work 理念）
- **完成前验证**：每个节点完成前必须通过自验证清单，不允许自报完成（Superpowers verification-before-completion 理念）
- **只出结论不写实现**：QA 工单只输出检查结论和根因，不写修复代码（gstack /qa-only 理念）
- **机械可重现**：所有验收步骤须可由他人在相同环境重现，不依赖执行者主观判断（GSD must-haves 理念）

## 计划

| 字段 | 说明 |
|------|------|
| `schedule.cadence` | `daily` / `weekly` / `on_demand` |
| `schedule.localHour` | 触发小时（本地时区） |
| `plan.costBudgetCny` | 单次执行 LLM 成本上限（日度工单建议 < ¥1） |

## 流程

`open` → `in_progress`（调度器派发，DAG 节点按序执行）→ `done`（全节点 Checker PASS）/ `failed`（有节点失败并已建问题单）

> **只能由调度器自动派发**，不得人工代投。  
> 每节点 Checker 按 `data/task-type-registry.json` 定义自动验收。  
> 失败节点自动建问题单，系统工程师跟进。

## DAG 节点格式（`workflow.dag[]`）

```json
{
  "id": "节点ID",
  "taskType": "data/task-type-registry.json 中已注册的 ID",
  "members": ["ag-xxx"],
  "dependsOn": [],
  "prompt": "任务 prompt（含可验证完成标志）"
}
```

## 交付物

- [ ] 检查结果文件（`data/ops/<slug>-<date>.json`），含每节点 `status` + 根因
- [ ] `links.deliverable` 已填写且文件存在
- [ ] 失败节点已关联问题单（`links.issueId`）

## 负责人

- owner：调度器（陈小二）或系统工程师（陈方思）
- QA 执行：各 AG 按 dag 节点（只出结论不写修复）
- Checker 验收：WO 执行器自动（TaskType Registry）
- 异常升级：陈方思（系统工程师）

## 验收标准（可机器验证或可直接复现）

- [ ] `status = done`，`links.deliverable` 文件存在
- [ ] 交付件 `fail = 0`；或所有失败节点已有对应问题单
- [ ] `python3 scripts/team-channel-health.py --json` 无 P0 失败
- [ ] 每个验收场景可由他人在相同环境重现通过
