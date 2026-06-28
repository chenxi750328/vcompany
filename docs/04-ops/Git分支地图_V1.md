# Git 分支地图 V1

> **机读真源**：[`data/git-branch-registry.json`](../../data/git-branch-registry.json)  
> **工单字段**：每个 WO 的 `gitStrategy`（见 [`工单_GIT策略段_V1.md`](../templates/工单_GIT策略段_V1.md)）  
> **纪律**：`main` 仅 PR 合并；禁止整枝 merge 归档枝。

---

## 一张图（TR1 主链 + PR 栈）

```mermaid
flowchart TB
  main["origin/main 基线"]

  subgraph active ["活枝 · 各开 1 个 PR"]
    pr0["chore/gitignore-runtime-exclusions"]
    pr1["feature/president-console-core"]
    pr2["feature/quad-sync-e2e-gates"]
    pr4["feature/dashboard-pages"]
    pr5["feature/ag-memory-wo-executor"]
    docsTr1["docs/tr1-deliverables"]
  end

  subgraph archived ["归档 · 只读备份"]
    archiveFix["archive/pre-salvage-rename-loop-20260627\n= fix/rename-loop-to-vcloop"]
    deprecatedSalvage["deprecated: feature/vc-salvage-no-vcloop\n已拆，勿再用"]
  end

  main --> pr0
  main --> pr1
  main --> pr2
  main --> pr4
  main --> pr5
  main --> docsTr1
  pr0 --> main
  pr1 --> main
  pr2 --> main
  pr4 --> main
  pr5 --> main
  docsTr1 --> main
  archiveFix -.->|"cherry-pick 文档 only"| docsTr1
```

---

## 活枝一览

| 分支 | 干什么 | 关联 WO | PR |
|------|--------|---------|-----|
| `docs/tr1-deliverables` | TR1 需求+架构交付件、`tr1-or-list` | WO-REQ-TR1-ANALYSIS、WO-DESIGN-TR1-ARCH | PR6 |
| `feature/president-console-core` | 总裁台、single-chat gate | WO-MGMT-TR1-QUAD-SYNC（部分） | PR1 |
| `feature/quad-sync-e2e-gates` | 四方会 gate、代发/@ | WO-MGMT-TR1-QUAD-SYNC | PR2 |
| `feature/dashboard-pages` | 看板 HTML 页 | — | PR4 |
| `feature/ag-memory-wo-executor` | AG 记忆、工单 executor | WO-TEST-AGENT-RUNNER-01 | PR5 |
| `chore/gitignore-runtime-exclusions` | `.gitignore` 运行时规则 | — | PR0 |

---

## 归档 / 废弃（勿 merge 整枝）

| 名称 | 说明 |
|------|------|
| `fix/rename-loop-to-vcloop` | 历史 50 commit 大杂烩（loop rename + TR1 + heartbeat）。**仅** cherry-pick 单文件；tag `archive/pre-salvage-rename-loop-20260627` |
| `feature/vc-salvage-no-vcloop` | **已废弃**。6/27 临时集成枝名（salvage=拣文件入库，no-vcloop=不带 loop 栈）。内容已拆到上表各 PR 枝 |
| `docs/tr1-data-sync` | 被 `docs/tr1-deliverables` 取代（曾漏拣 REQ 3713 行正文） |

---

## TR1 文档「不是重写，是版本管理」

| 事实 | 说明 |
|------|------|
| 正文在哪 | 曾在 `fix/rename-loop-to-vcloop@383b3ed`（3713 行） |
| 为何看起来没了 | salvage 从 `main` 拣文件时漏拣已 commit 正文，只拣了 3 行跳转页 |
| 正确动作 | `docs/tr1-deliverables` PR 合进 `main`；余下 OR-MEM-001 等 **增量**，非全文重写 |

---

## Agent / VP 开工前

1. 读目标 WO 的 `gitStrategy.featureBranch`
2. 读 [`data/git-branch-registry.json`](../../data/git-branch-registry.json) 确认枝仍 `active`
3. 禁止在 `deprecated` / `archived` 枝上继续开发
