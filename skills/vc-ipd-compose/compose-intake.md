# Compose Intake · 交付上下文访谈

> **不是 Gate。** Intake = 开工前向用户收参（像 brainstorming 一次一问）；**机械 Gate** 仅在 verify/lint/submit 步骤。

## 何时必须 Intake

主持 Agent 在 **匹配 recipe、调用 writing-plans / subagent-dev / OpenSpec apply 之前** 必须完成 Intake，当满足任一：

- 会改 git（任何 commit）
- 会走 Superpowers（brainstorm / writing-plans / SDD）
- 会改 `~/.cursor/skills/vc-ipd-*` 或仓内 skill 镜像
- 会建/改 WO、OpenSpec change、门径材料
- 用户说「compose」「IPD」「从需求分析开始」

**Intake 未完成** → 禁止 commit、禁止派 SubAG 执行、禁止 invoke writing-plans。

## 一次一问（顺序固定）

| # | 字段 | 问用户 | 选项/格式 |
|---|------|--------|-----------|
| 1 | `intentSummary` | 一句话目标？ | 自由文本 |
| 2 | `workType` | 工作类型？ | `docs-only` · `code` · `skill` · `wo` · `dry-run-wo` · `mixed` |
| 3 | `planAlignment` | 是否在 VC/B06/WO 计划内？ | `in-wo` + woId · `in-vp-plan` + planRef · `out-of-plan-meta` |
| 4 | `git.baseBranch` | 从哪条分支开？ | 默认 `main` / `origin/main` |
| 5 | `git.workBranch` | 新分支名？ | kebab-case；**禁止**在未确认时沿用无关 feature 分支 |
| 6 | `git.allowCommitOnCurrentBranch` | 能否在当前分支 commit？ | `true` / `false`（默认 `false` 若 planAlignment=out-of-plan-meta） |
| 7 | `openSpec.changeId` | OpenSpec change？ | change id · 或显式 `none`（docs-only 须写 `none` 并 notes 理由） |
| 8 | `toolchain.superpowers` | 走 Superpowers 链吗？ | `brainstorm-only` · `plan-and-dev` · `none` |
| 9 | `integration.strategy` | 合入策略？ | `pr-to-main` · `merge-into-feature` + featureBranch · `local-only` |
| 10 | `recipeId` | 路由到哪条 recipe？ | 见 recipes.md；Agent 可推荐，**用户确认** |

答完 → 写入 `inputBundle`（含 `deliveryContext`）→ 落盘 → `validate-intake`。

## 落盘路径

```text
data/compose-intake/INTAKE-<YYYYMMDD>-<slug>.json
```

slug 示例：`G03-COMPOSE-DELIVERY`、`B06-IPD-SKILL-HANDBOOK`

## Intake 未完成 / 用户拒答

| 情况 | 处置 |
|------|------|
| 缺必填字段 | 继续问该项；不进入 plan/dev |
| 用户说「先做着看」 | 停；说明 Intake 为 VC 硬纪律；可只读分析，不 commit |
| `allowCommitOnCurrentBranch=false` 且当前分支不匹配 | 建/切 `workBranch` 后再执行 |
| `planAlignment=out-of-plan-meta` 且 `merge-into-feature` | 警告；推荐 `pr-to-main` 或独立分支 |

## 机械 Gate FAIL（Intake 之后）

| FAIL | 处置 |
|------|------|
| lint / verification 红 | 停；禁止主会话刷绿；回 orchestrator 或记 ISSUE |
| 无 sourceRef | 回 Intake 补 woId 或建 WO |
| 签批/批件缺 | 停；记 askPresident；不 submit |

## 与 Superpowers 衔接

Intake 完成后，若 `toolchain.superpowers` 非 `none`：

1. 将 `deliveryContext` **全文拷贝**进 writing-plans 的 **Global Constraints**
2. brainstorming 设计规格落盘路径须与 `integration.strategy` 一致
3. subagent-driven-development **Task 1 前** 须 `git branch` 与 bundle 一致

## 校验

```bash
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py validate-intake data/compose-intake/INTAKE-....json
```
