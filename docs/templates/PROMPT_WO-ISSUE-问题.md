# PROMPT · 问题单 · issue

> **基线 ID**：`wo-issue` · OR-ISSUE-001

## 任务

| 项 | 值 |
|----|-----|
| 真源 | `data/issues/ISSUE-SCHEMA.json` |
| 模版 | `docs/templates/工单_问题.md` |

## 要求

- 分级 P0–P3；状态机 open→triage→in_fix→verify→closed
- 修复 WO 必须 `dependsOn` Issue
- P0 写 `vp-escalation-queue.jsonl`（CEO 上报）

## spawn 首行

```
【陈方思·问题单】PROMPT wo-issue · ISSUE-
```
