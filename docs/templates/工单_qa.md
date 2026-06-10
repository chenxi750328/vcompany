# QA / 运维工单模版 · qa

## 目标

执行**质量检查**或**运维任务**（巡检、健康检查、周期性验收等），输出可验证的检查结果。

## 交付物

- [ ] 检查结果文件（`data/ops/<slug>-<date>.json`），含 `status: done|fail`
- [ ] 每个检查项记录：通过/不通过 + 根因
- [ ] 失败项触发问题单（`data/issues/` 或 `links.issueId`）

## 执行字段说明

| 字段 | 说明 |
|------|------|
| `schedule.cadence` | `daily` / `weekly` / `on_demand` |
| `schedule.localHour` | 触发小时（本地时区） |
| `workflow.dag` | 节点列表，每节点含 `taskType`（来自 TaskType Registry）|
| `links.deliverable` | 交付结果文件路径 |

## 工作流

`open` → `in_progress` → `done` / `failed`

## 完成标准

- `status = done` 且 `links.deliverable` 文件存在
- 所有节点 `completionCheck` 通过（Checker 验收）
- 失败节点已有对应问题单

## 注意

- qa 工单由调度器自动派发，不得人工代投
- 执行方由 `owner` 字段指定，执行工具读 `workflow.dag` 驱动
