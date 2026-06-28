# 工单 · Git 策略段（机读 `gitStrategy`）

> 每个 WO **必须**填写 `gitStrategy`（JSON 字段），与 `verification[]` 同级。  
> Agent 收工：代码改动须落在 `pathScope` 内；**禁止**把 `excludePaths` / `outOfScope` 当本 WO 交付。  
> **流程真源**：[`VC-V1-全项目流程与质量目标_草案.md`](../03-ipd/VC-V1-全项目流程与质量目标_草案.md) §4–§6 · `data/projects/vcompany-v1/deliverables-v1.json`

## 字段说明

| 字段 | 必填 | 说明 |
|------|------|------|
| `baseBranch` | 是 | 基线，通常 `origin/main` |
| `featureBranch` | 否 | 本 WO 代码所在 feature 分支名 |
| `mergePolicy` | 是 | `pr-only`（禁止直推 main）· `hotfix-with-ceo-approval` |
| `pathScope` | 是 | 允许改动的路径前缀/glob 列表 |
| `excludePaths` | 否 | 本 WO **禁止**入库的路径（如 vcloop 栈） |
| `prSlice` | 否 | 对应 GitHub PR URL |
| `commitPolicy` | 是 | 如：`禁止 git add .` · `每切片跑 verification command` · `commit 首行含 [WO-ID]` |
| `outOfScope` | 否 | **本 WO 不负责**的验收/运行时（避免与 verification 混淆） |
| `relatedVerifyIds` | 否 | 与本 WO 相关的 verification id 列表 |
| `registryRef` | 否 | 指向 `data/git-branch-registry.json` 的 branch id |
| `processRef` | 否 | IPD 流程引用，如 `data/workflows/ipd-tr-workflow-v1.json#TR1` |
| `ftCoverage` | 否 | FT id 列表（追溯 REQ/ARCH） |
| `srCoverage` | 否 | SR id 列表 |
| `arElements` | 否 | 架构元素名（ARCH §6.5） |
| `dependsOnMerge` | 否 | 本 WO live 验收依赖的先合 PR 号列表 |
| `mergeSequence` | 否 | **仅父工单**（如 WO-MGMT-M0-STACK-01）：合 main 顺序 |
| `mergeGate` | 否 | 合入门禁说明，如 `scripts/merge-pr.sh` |
| `canonicalHistoryBranch` | 否 | 文档/代码从历史枝恢复时的源分支名 |
| `canonicalCommit` | 否 | 历史枝上的 commit（short hash） |
| `branchRecovery` | 否 | 版本管理恢复元数据 |

## verification[] 与 IPD 流程

每条 `verification[]` **须**映射 §4 矩阵一行：

| 字段 | 必填 | 说明 |
|------|------|------|
| `id` | 是 | 本 WO 内唯一 |
| `qualityGoalId` | 是 | 如 `Q-DEV-001` · `Q-TST-003` · `Q-GATE-TR1-001` |
| `deliverableId` | 推荐 | 须来自 `deliverables-v1.json` |
| `checklistRef` | 推荐 | 如 `dev-v1.json#section2` |
| `processRef` | 否 | 流程域说明（需求/设计/开发/验证/交付/部署） |
| `command` | 推荐 | 机读 gate；人工项可为 null |
| `evidence` | 是 | 路径或 REV id |
| `expect` | 是 | PASS 条件 |

**禁止**：自创 `tier=unit/integration/system` 当顶层验收分类；verification 无 `qualityGoalId`；口头「看起来 OK」。

## 与 `verification[]` 的关系

| 层 | 验什么 | 例子 |
|----|--------|------|
| **Git / 代码** | 改动是否进对分支、路径、PR | `gitStrategy.pathScope` |
| **verification[]** | IPD 流程是否过关 | Q-DEV-001 CI · Q-TST-003 gate · Q-GATE-TR1 REV |

**代码入库 PASS ≠ live E2E PASS。** 依赖运行时须在 `outOfScope` / `dependsOnMerge` 写清。

## 示例

- TR1 quad：[`WO-MGMT-TR1-QUAD-SYNC.json`](../../data/work-orders/WO-MGMT-TR1-QUAD-SYNC.json)
- M0 父工单：[`WO-MGMT-M0-STACK-01.json`](../../data/work-orders/WO-MGMT-M0-STACK-01.json)

## Agent 纪律

1. 开工读 WO `gitStrategy` + `verification[]` + `deliverables-v1.json` 注册
2. 只 stage `pathScope` 内文件；`excludePaths` 永不 add
3. 收工跑 **本 WO** `verification[].command`；`outOfScope` 门禁不得冒充 PASS
4. M0 裁剪见 `PDCP-QA裁剪表_vcompany-v1.md`；mandatory 交付件不可 waive
