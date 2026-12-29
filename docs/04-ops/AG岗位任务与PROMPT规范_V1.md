> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 岗位任务与 PROMPT 规范 V1

> **团队规范看板**：http://127.0.0.1:18766/dashboard/team-standards.html  
> **机读 PROMPT 目录**：`data/prompt-baseline/ag-task-prompts-v1.json`  
> **机读岗位注册**：`data/team-standards-registry.json`  
> **四工具+IPD 矩阵**：[`规范落地矩阵_V1`](规范落地矩阵_V1.md)

## VP 纪律（失职复盘 2026-06-11）

1. **禁止临时拼 PROMPT** — PM/`ag_dispatch`/bridge wake 只许 `promptRef` + `spawnHeader`（见目录 `id`）
2. **禁止补丁式验收** — 工单验收对照 `工单_*.md` + `交付件_*.md` 全文章节
3. **撰写∥签批分离** — 写文档任务不得同一单 `verdict=PASS`
4. **看板即规范** — 编制变更同步 `team-members.json` + 本注册表 + 看板可点读

## 工单 kind → PROMPT（基线）

| kind | PROMPT ID | 模版 | 主责岗位 |
|------|-----------|------|----------|
| req | `wo-req-tr1` | 工单_需求 · 交付件_需求分析 | 系统工程师 |
| design | `wo-design-tr1` | 工单_设计 · 交付件_架构设计 | 架构师 |
| dev | `wo-dev` | 工单_开发 · 契约 YAML | 开发 |
| qa | `wo-qa` | 工单_qa | QA |
| mgmt | `wo-mgmt` | 工单_管理 | PO/PL |
| issue | `wo-issue` | 工单_问题 · ISSUE-SCHEMA | 系统工程师+PO |

## 任务 taskType → PROMPT

| taskType | PROMPT ID | 主责 |
|----------|-----------|------|
| deep_review（架构） | `wo-design-tr1` / `task-arch-peer-review` | 陈方柱 / 陈方弦 |
| deep_review（需求） | `wo-req-tr1` | 陈方思 / 陈方端 |
| syseng_inspection | `task-syseng-inspection` | 陈方思 |
| market_insight | `task-market-inbox` | 陈方无 |
| routine（开发） | `wo-dev` | 陈正飞 / 陈方锦 |
| routine（测试） | `task-test-multilevel` | 陈正齐 / 陈方瑟 |

## 岗位职责 MD

| 岗位 | 职责宪章 |
|------|----------|
| PO | [roles/PO.md](roles/PO.md) |
| 架构师 | [roles/架构师.md](roles/架构师.md) |
| 系统工程师 | [roles/系统工程师.md](roles/系统工程师.md) |
| 开发 | [roles/开发.md](roles/开发.md) |
| 测试 | [roles/测试.md](roles/测试.md) |
| QA | [roles/QA.md](roles/QA.md) |
| CCB | [roles/CCB.md](roles/CCB.md) |
| 市场 | [roles/市场.md](roles/市场.md) |
| PL | [roles/PL.md](roles/PL.md) |
| 运维探针 | [roles/运维探针.md](roles/运维探针.md) |
| 文媒 | [roles/文媒.md](roles/文媒.md) |

## 派发示例（PM）

```json
{
  "memberId": "ag-chenfangzhu",
  "taskId": "wo-design-tr1-20260611",
  "taskType": "deep_review",
  "promptRef": "docs/templates/PROMPT_WO-DESIGN-TR1-架构师.md",
  "baselineId": "wo-design-tr1",
  "spawnHeader": "【陈方柱·架构师·design】PROMPT基线 wo-design-tr1"
}
```

## 修订

| 日期 | 说明 |
|------|------|
| 2026-06-11 | V1：团队规范看板、全岗位 PROMPT 基线、职责宪章 |
