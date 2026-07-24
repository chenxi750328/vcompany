# VP IPD Skill · 完备度对照 B06 V1

| 项 | 内容 |
|----|------|
| 计划真源 | `VP-PLAN-20260721-C10-B06-REDEV-V10` |
| 手册 | `docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md` |
| 状态码 | 够用 / 弱 / 缺 |

## 1. 动作 × Skill 矩阵

| 动作行 | 主要 recipe/原子 | 文档对照 | 干跑结论 | 状态 | 证据 |
|--------|------------------|----------|----------|------|------|
| 规划刷新 | `R-plan-charter` / `vc-ipd-plan` | recipes.md：`R-plan-charter`＝原子 `plan`；`vc-ipd-plan/SKILL.md` 定义 4R 输出字段（purposeStack/chain/owners/gates/gaps/next）与真源 `VP规划_主链与4R.md` + `vp-plan-review.py`；明令「plan 代替 verification」为禁止项。 | 干跑通过：4R 落盘且字段齐全（purposeStack/chain/owners/gates/gaps/next），`next` 未越权改 V10 正文，`haltHonored=true` | 够用 | `data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json` |
| 建 DEV 修复 WO | `vc-wo-orchestrate` | `vc-wo-orchestrate/SKILL.md` 步骤 0-5 完整：真源门禁 `role-l2-truth-source-gate.py` → 锚定上游 sourceRef → 实例化 verification（禁自编命令）→ 生成 WO JSON → `wo-verify-command-lint.py --gate` → commit；明令执行者须 `Task` 派 SubAG `vc-wo-orchestrator`，VP 主会话不得代跑写 verification。 | 干跑通过：DRYRUN WO 建单齐全（sourceRef/verification/pathScope），lint `--gate` exit=0，终态 `cancelled`，未派执行 | 够用 | `data/work-orders/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01.json`（status=cancelled）+ `data/ops/wo-lint/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01-lint.txt`（`ok:true`, exit 0；仅 pathScope 告警非阻断） |
| 派质量单 | `vc-wo-dispatch-check` | `vc-wo-dispatch-check/SKILL.md` 步骤 0-6：真源门禁 → 派发前置校验（`wo-lint` 存在 + `vp-inflow-process-gate.py --mode pre-dispatch`）→ 派节点任务（禁 9 字段简化包）→ 收回执（只认盘不认转述）→ 逐条 verification 落 `wo-verify` → 流转 + commit；执行者 SubAG `vc-wo-checker`，主会话不得代判 PASS。 | 本期未干跑 | 够用 | 文档对照结论；未执行「派节点任务」环节，本轮 DRYRUN 强制不派执行，终态 cancelled |
| TE 撰写 SYS-COV | `R-test-close` / `vc-test-*` | recipes.md：`R-test-close`＝`wo-run → author(vc-test-*) → verify → wo-run`，kind 须为 `test`（勿用 qa 冒充）；`vc-test-plan-author` 与 `vc-test-case-author` 均明令正文/追溯矩阵必须由 Subagent `chen-zhengqi-te` 撰写，主 Agent 只允许派发/登记 REV/log；完备度公式要求覆盖率 ≥ 100%（§9 行数 + registry debt + publicApi + forbidden 负路径为分母）。 | 本期未干跑 | 够用 | recipes.md L18；vc-test-plan-author/case-author SKILL.md 执行纪律段 |
| 收窄关 | `R-wo-node` / verify | `vc-wo-run/SKILL.md`：只跑 active WO 的 `nextAction`，步骤 1-5（读 active→只做 nextAction→每批 log→跑 verification[].command→更新 executionState），禁止跳过 verification 写 done；`vc-ipd-verify/SKILL.md` 定义来源优先级（WO `verification[].command` 为权威，不过不可 submit）与逐条执行+记录 exitCode 流程。 | 本期未干跑 | 够用 | vc-wo-run/SKILL.md 开工纪律段；vc-ipd-verify/SKILL.md 流程段 |
| 问题单 | `R-issue-lifecycle` | recipes.md：`R-issue-lifecycle`＝`intake → dispatch → wo-run → verify → submit`，kind=issue，出口机械证据＝`ISSUE status=closed + log`；`vc-ipd-intake/SKILL.md` 定义登记路径 `data/issues/ISSUE-*.json`；`vc-ipd-submit/SKILL.md` 定义 ISSUE `verify → closed` 状态跃迁，P0 须同时写 `vp-escalation-queue.json`。 | 本期未干跑 | 够用 | recipes.md L23/L48；vc-ipd-intake §真源表；vc-ipd-submit §status 跃迁表 |
| CCB/pathScope | `R-change` / `cursor-ccb` | recipes.md：`R-change`＝`govern → submit(onPass) → …`；`cursor-ccb/SKILL.md` 给出完整流程 1-6（读 topic JSON verdict=PENDING → 列席 Subagent 并行 Task 立场 → `chenxiaoqi` 汇总裁决 → `chenxiaoer` PO 互审 → 落盘）；总裁底线段明令：触及验收语义降级须总裁书面批准或亲自列席，无列席/批准的 PASS 裁决无效，且写 PASS 前须 `vp-inflow-process-gate.py --mode ccb-baseline --gate` exit=0。 | 本期未干跑 | 够用 | cursor-ccb/SKILL.md §总裁底线（硬门）段 + §CURSOR-CCB 流程 |
| 门径/签批 | `R-gate-submit` | recipes.md：`R-gate-submit`＝`verify(依赖) → submit → wo-run(mgmt)`，末步机械证据＝`mgmt WO verification + 人签登记`；`vc-ipd-submit/SKILL.md` 步骤 4 明令「登记待签：VP/总裁字段留空或 pending（不伪造签字）」，禁止「代总裁/VP 签字或改 planRef 为 approved」。skill 只能验证 WO 状态机与格式是否齐备，PRES-SIGNOFF 人签仍是唯一有效签批路径，skill 不可代替总裁签批。 | 本期未干跑 | 弱或人闸 | PRES-SIGNOFF/人签；skill 不代替总裁 |

## 2. 文档对照填写规则

对每一行：Read 对应 skill/recipe 后，在「文档对照」写一句（例：`recipes.md 有 R-plan-charter；plan skill 含 4R 字段`）。状态暂填「够用」或「弱」（缺连贯说明则「弱」）。干跑前「干跑结论」列写 `待干跑`。

## 3. 干跑记录（Task 3/4 后填）

### 3.1 规划干跑 P

- 4R 路径：`data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json`
- next 摘要：`编排器建 WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01（对齐 F-011），lint 后停，不派执行`
- 与 V10 halt 是否冲突：无冲突；`haltHonored=true`，`note` 明记「dry-run only; does not supersede V10」，未改 V10 裁定正文

### 3.2 派活干跑 D

- WO id：`WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01`
- lint 路径与 exit：`data/ops/wo-lint/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01-lint.txt`，`python3 scripts/wo-verify-command-lint.py --wo ... --gate` exit=0（`ok:true`，仅 pathScope 告警非阻断）
- 是否派执行：否（强制）
- 终态：cancelled

## 4. 缺口 backlog（C）

| ID | 现象 | 建议改动 | 优先级 | 证据 |
|----|------|----------|--------|------|
| G-02 | compose 未一页写清 VP→orchestrate→dispatch-check 全链路 | **已解决**：`IPD工作手册_V1.md` + `wo-mapping.md` + `subagent-matrix.md` + `doctor` | 已关闭 | 2026-07-22 |
| G-03 | `vc-ipd-compose.py` 的 `VC` 写死 `/home/cx/vcompany`：非该检出（worktree/落后主分支）跑 `doctor` 会读错位置，且 `role_l2_truth_source` import 失败被 `except Exception` 静默降级为一条 `L2_GATE_ERROR`，导致 fail-closed 的 L2 契约逐条检查被整体跳过（陈方思 2026-07-24 独立复测发现，非文档自称） | **已解决**：`VC` 改为 `Path(__file__).resolve().parent.parent`（可选 `VCOMPANY_ROOT` 覆盖）；修后 `doctor` 在任意 cwd/worktree 均能正确解析仓根，L2 检查恢复生效，并**新发现真实缺口**：`docs/04-ops/roles/编排器.md`、`docs/04-ops/roles/执行器.md` 两个岗位契约文件确实不存在（`vc-wo-orchestrate`/`vc-wo-dispatch-check` 声明必需） | 已关闭（路径 bug）；**新缺口待办**（两份角色契约文档） | 2026-07-24 |

## 5. 验收勾选

- [x] 矩阵 8 行均有文档对照与状态
- [x] §3 两次干跑已填
- [x] §4 至少 1 条缺口
