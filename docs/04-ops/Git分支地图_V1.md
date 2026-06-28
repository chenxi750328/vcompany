# Git 分支地图 V1

> **机读真源**：[`data/git-branch-registry.json`](../../data/git-branch-registry.json)（从 WO `gitStrategy` 同步）  
> **M0 编排**：[`WO-MGMT-M0-STACK-01`](../../data/work-orders/WO-MGMT-M0-STACK-01.json) · **交付件注册**：[`deliverables-v1.json`](../../data/projects/vcompany-v1/deliverables-v1.json)

---

## M0 五栈 · FT/SR/AR 追溯表

| 合序 | 分支 | 架构元素 AR | FT / SR | WO 链 | GitHub PR | 状态 |
|------|------|-------------|---------|-------|-----------|------|
| — | `docs/tr1-deliverables` | deliverable-store | TR1 文档 | WO-REQ · WO-DESIGN · WO-SUBMIT | [#10](https://github.com/chenxi750328ai/vcompany/pull/10) | **已合** |
| 1 | `feature/president-console-core` | gov-console, vp-console, file-bridge | EXEC-* · DASH-04 | DESIGN→DEV→TEST gov-console | [#5](https://github.com/chenxi750328ai/vcompany/pull/5) | OPEN · **P0 crash** |
| 2 | `chore/gitignore-runtime-exclusions` | （hygiene） | DASH-07 | WO-CHORE-GITIGNORE-01 | [#3](https://github.com/chenxi750328ai/vcompany/pull/3) | OPEN |
| 3 | `feature/quad-sync-e2e-gates` | moderator, route-selector, runtime-adapter | FT-MEETING-001 | DESIGN→QUAD-SYNC→TEST meeting | [#6](https://github.com/chenxi750328ai/vcompany/pull/6) | OPEN |
| 4 | `feature/dashboard-pages` | dashboard | PROG-* · DASH-01~03 | DESIGN→DEV→TEST dashboard | [#7](https://github.com/chenxi750328ai/vcompany/pull/7) | OPEN |
| 5 | `feature/ag-memory-wo-executor` | wo-dag, checker | DAG-* | DESIGN→DEV→TEST wo-dag | [#8](https://github.com/chenxi750328ai/vcompany/pull/8) | OPEN |
| 6 | `feature/l5-runtime-bridge` | trigger-plane, daemon-comms, runtime-adapter | SC-DISP-* · SC-DISN-* | DESIGN→DEV→TEST trigger | [#4](https://github.com/chenxi750328ai/vcompany/pull/4) | OPEN · wake 前置 |

**M0 闭合**：#3–#8 全合 main + 各模块 mini-IPD 链 verification PASS + [`PDCP-QA裁剪表_vcompany-v1.md`](../03-ipd/PDCP-QA裁剪表_vcompany-v1.md) 已签。

```mermaid
flowchart TB
  subgraph m0 [M0 运行时]
    p5["#5 gov-console"]
    p6["#6 meeting"]
    p7["#7 dashboard"]
    p8["#8 wo-dag"]
    p4["#4 trigger-plane"]
  end
  p4 --> p5
  p4 --> p6
  p5 --> p7
  p6 --> p8
  p8 --> ok["M0 可运营"]
  p7 --> ok
```

---

## 集成层 · 总裁试用

| 分支 | 用途 | Worktree | 状态 |
|------|------|----------|------|
| `integration/m0-runtime` | M0 五栈集成 · M0-DEP/INT 验收 · 总裁试用 | `~/.cursor/worktrees/vcompany-m0-runtime` | **active** |
| `docs/m0-stack-registry` | M0 工单/registry/交付件注册（文档 PR） | — | 本地已 commit |

**集成 merge 序**（依赖序）：#3 → #4 → #5 → #6 → #7 → #8（见 WO `integrationMergeOrder`）  
**合 main 序**：#5 → #3 → #6 → #7 → #8 → #4（见 WO `mergeSequence`）

GitHub OPEN PR 当前为栈式 base 链（`main←#3←#4←#5←#6←#7←#8`）；试用走 `integration/m0-runtime`，禁止在 chore 枝 `git checkout --` 拼文件。

---

1. 顺序：**#5 → #3 → #6 → #7 → #8 → #4**（见 WO-MGMT-M0-STACK-01 mergeSequence）
2. 评审：对照各 WO `pathScope` + [`PR评审清单_M0栈_V1.md`](PR评审清单_M0栈_V1.md)
3. 合入：总裁 GitHub Approve + `scripts/merge-pr.sh`；**Agent 禁止 gh pr merge**
4. 禁止整枝 merge `archive/*` 或 `deprecated/*`

---

## 归档 / 废弃

| 名称 | 说明 |
|------|------|
| `fix/rename-loop-to-vcloop` | 历史 50 commit；仅 cherry-pick 单文件 |
| `feature/vc-salvage-no-vcloop` | **已废弃**；内容已拆上表各 PR 枝 |

---

*2026-06-29 · integration/m0-runtime 集成层登记*
