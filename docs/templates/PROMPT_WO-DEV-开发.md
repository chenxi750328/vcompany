# PROMPT · 开发工单 · dev

> **基线 ID**：`wo-dev` · **真源**：`data/prompt-baseline/ag-task-prompts-v1.json`

## 任务

| 项 | 值 |
|----|-----|
| 工单 kind | `dev` |
| 模版 | `docs/templates/工单_开发.md` |
| 纪律 | `skills/dev-tdd/SKILL.md` · Superpowers TDD · OpenSpec apply |

## 必读

1. 契约 `data/contracts/active/<contractRef>.yaml`（AR 边界）
2. 上游设计工单 `status=done` 且双签 PASS
3. `docs/04-ops/roles/开发.md`

## 要求

- RED-GREEN-REFACTOR；提交含 **可运行** 测试命令与结果
- 改动可追溯到 OR（OpenSpec apply 理念）
- 代码评审意见：`AR/SR/OR` 层级 + `BLOCK/WARN/NOTE`
- **禁止**「完成了」无机器验证

## spawn 首行

```
【陈正飞·开发·dev-tdd】PROMPT wo-dev · 契约=<contractRef>
```
