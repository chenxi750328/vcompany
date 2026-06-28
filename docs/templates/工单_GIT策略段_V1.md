# 工单 · Git 策略段（机读 `gitStrategy`）

> 每个 WO **必须**填写 `gitStrategy`（JSON 字段），与 `verification[]` 同级。  
> Agent 收工：代码改动须落在 `pathScope` 内；**禁止**把 `excludePaths` / `outOfScope` 当本 WO 交付。

## 字段说明

| 字段 | 必填 | 说明 |
|------|------|------|
| `baseBranch` | 是 | 基线，通常 `origin/main` |
| `featureBranch` | 否 | 本 WO 代码所在 feature 分支名 |
| `mergePolicy` | 是 | `pr-only`（禁止直推 main）· `hotfix-with-ceo-approval` |
| `pathScope` | 是 | 允许改动的路径前缀/glob 列表 |
| `excludePaths` | 否 | 本 WO **禁止**入库的路径（如 vcloop 栈） |
| `prSlice` | 否 | 对应哪条 PR / commit 切片（如 `PR2 feature/quad-sync-e2e`） |
| `commitPolicy` | 是 | 如：`禁止 git add .` · `每切片跑 verification command` · `commit 首行含 [WO-ID]` |
| `outOfScope` | 否 | **本 WO 不负责**的验收/运行时（避免与 verification 混淆） |
| `relatedVerifyIds` | 否 | 与本 WO 代码相关的门禁 id 列表 |
| `registryRef` | 否 | 指向 `data/git-branch-registry.json` 的 branch id（如 `docs/tr1-deliverables`） |
| `canonicalHistoryBranch` | 否 | 文档/代码从历史枝恢复时的源分支名 |
| `canonicalCommit` | 否 | 历史枝上的 commit（short hash） |
| `branchRecovery` | 否 | 对象：`notContentRewrite`（true=版本管理非重写）、`restoredCommit`、`resolution` |

### branchRecovery 示例

```json
"branchRecovery": {
  "problem": "交付件在 archive 枝，salvage 漏拣",
  "resolution": "cherry-pick 至 docs/tr1-deliverables → PR → main",
  "notContentRewrite": true
}
```

## 与 `verification[]` 的关系

| 层 | 验什么 | 例子 |
|----|--------|------|
| **Git / 代码** | 改动是否进对分支、路径、PR | `gitStrategy.pathScope` |
| **verification[]** | 行为是否过关（脚本/人工） | QUAD-V3 pytest、QUAD-V0 live gate |

**代码入库 PASS ≠ live E2E PASS。** 若某门禁依赖运行时（loop、IDE 消费 wake），须在 `outOfScope` 写清，并另开 WO。

## 示例（WO-MGMT-TR1-QUAD-SYNC）

见 [`data/work-orders/WO-MGMT-TR1-QUAD-SYNC.json`](../../data/work-orders/WO-MGMT-TR1-QUAD-SYNC.json) 的 `gitStrategy` 字段。

## Agent 纪律

1. 开工读 WO `gitStrategy` + `verification[]`
2. 只 stage `pathScope` 内文件；`excludePaths` 永不 add
3. 收工跑 **本 WO** `verification[].command`；`outOfScope` 门禁不得冒充 PASS
4. Plan todo 完成以 verification 为准（见 `plan-must-bind-wo-verification` rule）
