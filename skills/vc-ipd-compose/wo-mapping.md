# WO 字段 ↔ Recipe / 原子 / 质量目标

> **机读**：`python3 scripts/vc-ipd-compose.py map-wo <woId>`  
> **真源层级**：本表 → `recipes.md` → 各原子 SKILL → `docs/04-ops/roles/*.md` → `data/role-standards/checklists/*-v1.json`

---

## kind → 默认 Recipe

| kind | 中文 | 默认 recipe | 主责岗位 | L2 契约 | checklist 真源 | 交付件模版 |
|------|------|-------------|----------|---------|----------------|------------|
| `req` | 需求 | `R-or-intake` → `R-author-close` | 系统工程师 | `roles/系统工程师.md` | `syseng-v1.json` · `syseng-design-v1.json` | `交付件_需求分析和系统设计说明书.md` |
| `design` | 设计 | `R-author-close` → `R-deliverable-submit-review` | 架构师 | `roles/架构师.md` | `arch-v1.json`（若有） | `交付件_架构设计说明书.md` |
| `dev` | 开发 | `R-dev-close` | 开发 | `roles/开发.md` | `dev-v1.json` | `交付件_开发设计说明书.md` · `交付件_开发完成记录.md` |
| `test` | 测试 | `R-test-close` | 测试（TE） | `roles/测试.md` | `test-v1.json` | `交付件_测试方案.md` · `交付件_测试用例.md` · `交付件_测试报告.md` |
| `qa` | QA 过程 | `R-qa-close` | QA | `roles/QA.md` | `qa-v1.json` | `交付件_QA检查记录.md` |
| `mgmt` | 管理 | `R-plan-charter` / `R-gate-submit` | PO/PL | `roles/PO.md` · `roles/PL.md` | `po-v1.json` | `交付件_管理产出.md` |
| `issue` | 问题 | `R-issue-lifecycle` | PO + 系统工程师 | `roles/PO.md` | — | `data/issues/ISSUE-*.json` |

> **编排建单**：不论 kind，建单必经 `vc-wo-orchestrate`（编排器契约）；`verification[]` **禁止自编**，须从 checklist `verificationRule` 实例化。

---

## WO 字段 → 原子触发

| 字段 | 触发原子 | 说明 |
|------|----------|------|
| `verification[].command` | `verify` | 逐条跑 command，证据落 `data/ops/wo-verify/` |
| `deliverables[] + links.path` | `author` | 写交付件正文/代码 |
| `templateRef` | `intake` | 登记/对齐模版字段 |
| `dependsOn[] 未绿` | `wo-run`（等待） | 依赖未 satisfied 不得派发 |
| `gitStrategy.pathScope 扩展` | `govern`（`R-change`） | pathScope 变更须 CCB |
| `owner.memberId` | `dispatch` | 派发前 lint + pre-dispatch |
| `processRef` | `plan` / `intake` | 对齐 OpenSpec change 或 Intake |
| `status in_review/draft` | `review` | 集成 REV 轮次 |
| `status done` | `submit` | 关单链末步（mgmt 门径） |

---

## TR 工作流 → 标准 WO 链

真源：`data/workflows/ipd-tr-workflow-v1.json`（步骤 `workOrderPattern`）

| phase | 顺序 | workOrderPattern | owner 岗位 |
|-------|------|------------------|------------|
| TR1 | 1 | `WO-MGMT-TR1-PREP` | PO/PL |
| TR1 | 2 | `WO-REQ-TR1-ANALYSIS` | 系统工程师 |
| TR1 | 3 | `WO-DESIGN-TR1-ARCH` | 架构师 |
| TR1 | 4 | `WO-MGMT-TR1-SUBMIT` | PO/VP |
| TR1 | 5 | `WO-TR1-REVIEW` | REV 线 |
| TR2 | 1 | `WO-REQ-TR2-DECOMPOSE` | 系统工程师 |
| TR2 | 2 | `WO-DESIGN-TR2-SR-*` | 架构师 |
| TR3 | 1 | `WO-DESIGN-TR3-AR-*` | 系统工程师 + 架构师会签 |
| TR3 | 2 | `WO-DEV-*` | 开发 |
| TR3 | 3 | `WO-TEST-*` | 测试（TE Subagent） |

启动：`PO` 发 `WO-IPD-PHASE-START`（约定）或 VP `R-plan-charter` 后编排器按 phase 建依赖链。

---

## verification 实例化规则（编排器 G3）

| 步骤 | 规则 |
|------|------|
| 1 | 读 WO `owner.role` 或 `kind` → 选 checklist |
| 2 | 取 mandatory `qualityGoalId` + 可选项（或 WO 明示列表） |
| 3 | 拷贝 `verificationRule.commandTemplate`，替换 `<woId>` `<module>` `<testPaths>` |
| 4 | 写 `qualityGoalId` + `checklistRef` + `evidence` 路径 |
| 5 | 无 rule → WO `blocked_on_ccb`，禁止派发 |

---

## 工单 JSON 必填字段（G1）

| 字段 | 说明 |
|------|------|
| `id` | `WO-<KIND>-<SLUG>` |
| `kind` | req/design/dev/test/qa/mgmt/issue |
| `title` | 中文标题 |
| `goal` | 可验收目标（禁止空泛） |
| `owner` | `{ memberId, displayName, role? }` |
| `deliverables[]` | 路径 + 说明 |
| `verification[]` | 从 checklist 实例化 |
| `dependsOn[]` | DAG 前驱 |
| `status` | open/draft/executing/done/cancelled/… |
| `links.sourceRef` | 上游 OR/计划/REV 路径 |
| `templateRef` | `docs/templates/工单_<kind>.md` |
| `gitStrategy` | 见 `docs/templates/工单_GIT策略段_V1.md` |

可选：`presidentBrief`（`工单_总裁可读段_V1.md`）、`peerReviewer`、`dryRun`、`dispatchHold`。
