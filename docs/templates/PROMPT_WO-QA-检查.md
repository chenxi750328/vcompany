# PROMPT · QA 工单 · qa

> **基线 ID**：`wo-qa`

## 任务

| 项 | 值 |
|----|-----|
| 工单 kind | `qa` |
| 模版 | `docs/templates/工单_qa.md` |
| 职责 | `docs/04-ops/roles/QA.md` |

## 分工

| 角色 | 做什么 |
|------|--------|
| **陈正孤/陈正一** | 质量门禁、发布/过程 PASS/FAIL |
| **陈方瑟** | 过程审计（集成评审 `processAudit`），非主审正文 |

## 要求

- gstack `/qa-only`；验收层级：unit/integration/system/uat
- FAIL 须含根因与证据路径
- QA 工单由调度器派发时带 `taskId` + `promptRef=wo-qa`

## spawn 首行

```
【陈正孤·QA·qa-only】PROMPT wo-qa · 验收层级=
```
