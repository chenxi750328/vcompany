# VP IPD Skill · B06 规划手册 V1

| 项 | 内容 |
|----|------|
| 读者 | 陈小五（human-vp） |
| 入口 | 始终先 `vc-ipd-compose`，再进原子 skill |
| 计划真源 | `data/human-vp/outbox/VP-PLAN-20260721-C10-B06-REDEV-V10.json` |
| 设计规格 | `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md` |
| 对照表 | `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md` |

## 1. 意图 → Recipe 速查（B06 常用）

> **全公司 IPD 工作手册**：[`IPD工作手册_V1.md`](IPD工作手册_V1.md) — 先 `doctor`，再 Intake。

| 你想做的事 | Recipe | 下一原子 |
|------------|--------|----------|
| 刷新主链/下一拍规划 | `R-plan-charter` | `vc-ipd-plan` |
| 登记/补 OR | `R-or-intake` | `vc-ipd-intake` |
| 写交付件/设计/用例正文 | `R-author-close` | `vc-ipd-author`（测试用 `vc-test-*`） |
| 跑单个 WO 节点 | `R-wo-node` | `vc-wo-run` |
| 开发关单 | `R-dev-close` | wo-run → author → verify |
| 测试关单 | `R-test-close` | author(`vc-test-*`) → verify |
| 问题单 | `R-issue-lifecycle` | intake → dispatch → wo-run |
| 变更/pathScope | `R-change` | `cursor-ccb` → submit |
| 门径材料/递交 | `R-gate-pack` / `R-gate-submit` | verify → submit |

细节真源：`~/.cursor/skills/vc-ipd-compose/recipes.md`（勿在此复制全表）。

## 2. 禁区（halt 优先）

1. 签批仍禁；唯总裁真身。
2. 陈克劳只走 inbox；禁止 VP 写克劳 outbox verdict；禁止把克劳当 SubAG。
3. 禁止主会话手写 PASS；建单→lint→校验器/编排器→执行器。
4. 质量轨绿 ≠ B06 交付计划放行（V7-R2 SPLIT）。
5. `WO-TEST-SYS-COV-FULL-01` 无总裁批件不得派发执行。
6. 不改 V10 裁定正文当「规划」；规划产出是 4R/`next` 摘要。

## 3. 场景卡 P — 规划刷新

1. Read V10 的 `halt`、`next`、`askPresident`。
2. 调用 compose → `R-plan-charter` → `vc-ipd-plan`。
3. 写出并落盘 4R：`purposeStack` / `chain` / `owners` / `gates` / `gaps` / `next`（`next` 只写主链下一断点）。
4. 默认对照文件：`data/human-vp/outbox/VP-4R-YYYYMMDD-B06-….json`。
5. 若与 `halt` 冲突 → 以 halt 为准，冲突写入 `gaps`。

## 4. 场景卡 D — 派活至可派发前

1. 场景卡 P 的 `next` 已明确（例如建 F-011 双重编译修复 WO）。
2. **Task** 派 `vc-wo-orchestrator`（读 `vc-wo-orchestrate` skill）；主会话不写 verification。
3. 试验单 id 必须含 `DRYRUN`（例：`WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01`）。
4. `links.sourceRef` 指向 V10 或本手册/4R 路径。
5. 跑 `wo-verify-command-lint.py --gate`，tee 到 `data/ops/wo-lint/<woId>-lint.txt`。
6. 需要时跑 dispatch-check **预检**到「可派发」判定；**禁止**派执行器 SubAG 改代码/合 main。
7. 收工：WO `status=cancelled`，note=`B06-IPD-SKILL dry-run; not executed`。

## 5. 撞墙怎么办

| 情况 | 怎么做 |
|------|--------|
| 不确定下一步 | 先场景卡 P |
| 试验单 lint 红 | 记对照表缺口；禁止手改 verification 刷绿 |
| SubAG 起不来 | 查 Models 启用；不绕过改 executionState |
| 误碰主链正式 WO | 立即停 |
| 与 halt 冲突 | halt 优先 |
| 想顺便签批/交付轨 | 拒绝 |

## 6. 一句话口令（可粘贴进对话）

- 规划：`按 VP-IPD-Skill-B06规划手册 场景卡 P，对照 V10 出 4R next`
- 派活干跑：`按手册场景卡 D，编排 WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01，lint 后停，不派执行`
