# IPD 工作手册 V1

> **用途**：任何人/AG 做 IPD 工作的**第一步只读本文**；禁止无入口的 Grep 拼流程。  
> **Agent 如何找到本文**：用户触发 **`vc-ipd-compose` skill** → Read 本手册 → `doctor`  
> **机读自检**：`python3 scripts/vc-ipd-compose.py doctor`  
> **编排入口**：`vc-ipd-compose` → Intake → recipe → 原子 skill  
> **B06 试点 overlay**：`docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md`（不替代本文）

---

## 1. 固定顺序

```text
① 打开 vcompany 工作区
② python3 scripts/vc-ipd-compose.py doctor          # 真源在盘
③ 读 compose-intake.md → **交互模式** → 选 IPD 入口 ①–⑦ → 落盘 INTAKE-*.json
④ python3 scripts/vc-ipd-compose.py validate-intake <bundle>
⑤ resolve / walk recipe → 按 subagent-matrix 派 Task
⑥ 涉及建 WO → vc-wo-orchestrate（Subagent vc-wo-orchestrator）
⑦ 机械验收 → vc-ipd-verify / role_gate / wo-verify-command-lint
```

**Intake 未完成** → 禁止 commit / plan / dev / 派 SubAG。

---

## 1.1 总入口 · 交互模式（总裁裁定 · 2026-07-22）

> **在选 IPD 入口 ①–⑦ 之前**，先定 **项目是否已交付** + **本阶段主交互通道**。  
> 真源字段：`deliveryContext.interactionMode`（见 `compose-intake.md` · `input-bundle-schema.md`）。

### 项目阶段

| 阶段 | 含义 | 典型信号（满足其一即可声明，Intake 落盘） |
|------|------|------------------------------------------|
| **pre-delivery · 未交付** | VC 项目仍在建仓/TR/试运行，未 GA 运营 | 无 GA 放行 · TR 门径未过 · `workType=dry-run-wo` · 探索/立项 |
| **delivered · 已交付** | VC 项目已 GA/运营，走正式运维与演进 | GA/`R-ga-release` 已过 · 交付件 baseline · 总裁/VP 声明「已交付运营」 |

### 交互通道怎么选

| 项目阶段 | 默认主通道 | 适用范围 |
|----------|------------|----------|
| **未交付** | **Agent 对话框** · **会议**（`cursor-meeting`）· 口头发起 | 需求讨论、Intake 收参、OR 草稿对齐、4R 草案、同行澄清 |
| **已交付** | **可选** 统一走 **总裁台** | **审批**（计划/门径/双批）、**问题单** escalation、**集成评审** 待签 |

**已交付 ≠ 禁止 Agent**：VP/岗位仍可在 Cursor 写稿；**已交付** 表示总裁对 **审批 / 问题单 / 评审** 类人闸 **可以** 要求全部经总裁台 + 待办/signoff，不再依赖 Cursor 口头 OK。

**未交付 ≠ 不要总裁**：`work-order-approval-policy.json` 四类双批、TR 门径、halt/askPresident 仍须总裁真身；只是 **日常交互与范围澄清** 默认不在总裁台排队。

### 与 WO 的关系

交互模式只定 **人怎么说话/批**；执行仍物化为 **WO DAG**（`dependsOn` + dispatch-check）。  
总裁台批了 → 写 signoff/待办 → 对应 WO 的 verification 可读 → 下一 WO 自然解锁（见 §7.4 · `human-gate-advance.md` WO 化方向）。

### Agent 纪律

- Intake **必须先问** `interactionMode`，再问入口 ①–⑦。  
- **禁止**在未交付项目里默认把 OR 草稿确认、Charter 草案扔总裁台（除非用户显式选 `president-console`）。  
- **禁止**在已交付项目且用户选了总裁台模式时，用 Cursor「OK」代替 manifest/signoff 人证。

---

## 1.2 四工具栈（已定义 · 混合，非全自研）

> **详表**：`skills/vc-ipd-compose/four-tools.md` · `docs/04-ops/SDD-TDD工具使能_V1.md`  
> **原则**：**IPD 自研是骨架，始终在线**；OpenSpec / Superpowers / gstack 是 **Intake 可选增强**，按 recipe 与 `deliveryContext` 字段启用。

### 三层分工

| 层 | 是什么 | 何时用 | 真源 / 开关 |
|----|--------|--------|-------------|
| **L0 · IPD 自研（必用）** | `vc-ipd-*` · `vc-wo-*` · `role_gate` · WO/REV/CCB/gate 数据 | **所有** IPD 活动 | 本手册 · `data/` · `scripts/*-gate*.py` |
| **L1 · OpenSpec（可选）** | SDD：propose → apply → archive | **新 OR / 新 feature** 要冻结变更范围时 | `deliveryContext.openSpec.changeId`；`none` = 不启 |
| **L2 · Superpowers（可选）** | TDD · writing-plans · executing-plans | **多步开发/修 bug**；Intake 后实施纪律 | `deliveryContext.toolchain.superpowers`：`none` / `brainstorm-only` / `plan-and-dev` |
| **L3 · gstack（可选）** | 多角色 `/autoplan` · `/plan-eng-review` · `/qa` · `/ship` | **C10 复杂规划**、集成 REV 加强评审 | recipe 步骤显式选用；**不替代** VP-4R 落盘 |

### 默认行为（Intake 未显式开工具时）

```text
openSpec.changeId = none
toolchain.superpowers = none（或 recipe 写明 plan-and-dev 时再开）
gstack = 不自动调用
→ 纯 IPD 自研链：compose → intake/plan/author/verify → WO → gate
```

### 禁止混淆

| 工具 | 不替代 |
|------|--------|
| OpenSpec | `tr1-or-list.json` OR 登记真源 |
| Superpowers | 编排器建 WO · verification 手写 PASS |
| gstack | VP-4R 落盘 · `vp-plan-review.py` 机读 gate |
| 任一外部工具 | IPD 自研 gate（doctor · role_gate · wo-lint · pre-dispatch） |

### 场景默认（Agent 不必猜）

| 场景 | L0 自研 | 常开可选 |
|------|---------|----------|
| 登记 OR / Intake | ✓ | OpenSpec 仅当新 feature 要 opsx |
| 4R / Charter | ✓ | gstack `/autoplan` 仅 C10 复杂版 |
| 写交付件 / 开发关单 | ✓ | Superpowers `plan-and-dev` + TDD |
| 机械验收 / 派发 | ✓ only | — |

---

## 2. 真源层级（冲突时优先级）

| 层 | 路径 | 管什么 |
|----|------|--------|
| L0 机读路由 | `scripts/vc-ipd-compose.py` | recipe 列表 / map-wo / doctor |
| L1 Compose | `skills/vc-ipd-compose/`（同步到 `~/.cursor/skills/`） | Intake · recipes · wo-mapping · subagent-matrix |
| L2 岗位契约 | `docs/04-ops/roles/*.md` | 谁干什么 · RACI · 红线 |
| L3 工作流 | `data/workflows/ipd-tr-workflow-v1.json` | TR1/TR2/TR3 步骤 ↔ WO pattern |
| L4 工单 | `data/work-orders/WO-*.json` | 实例化任务 + verification |
| L5 质量目标 | `data/role-standards/checklists/*-v1.json` | qualityGoalId + verificationRule |
| L6 模版 | `docs/templates/工单_*.md` · `交付件_*.md` · `PROMPT_*.md` | 字段契约 · DoD |
| L7 数据真源 | `data/tr1-or-list.json` · `git-branch-registry.json` · deliverables-v1 | OR · 分支 · 交付件注册 |

---

## 3. OR 收到之后 → 谁干 → 拆哪些 WO

| 阶段 | 活动 | 主责 | Recipe | 标准 WO | Gate |
|------|------|------|--------|---------|------|
| 登记 | OR 七段式入 tr1-or-list | VP 驱动 intake · syseng 正文 | `R-or-intake` | — | `spec-verify-tr1-or.py` |
| TR1 | 需求分析 | 系统工程师 | `R-author-close` | `WO-REQ-TR1-ANALYSIS` | `syseng-delivery-gate-v1` |
| TR1 | 架构设计 | 架构师 | `R-author-close` | `WO-DESIGN-TR1-ARCH` | arch gate |
| TR1 | 门径 | PO/VP | `R-gate-submit` | `WO-MGMT-TR1-SUBMIT` | 总裁+VP |
| TR2 | OR→FT→SR | 系统工程师 | `R-author-close` | `WO-REQ-TR2-DECOMPOSE` | 追溯矩阵 |
| TR2 | SR/接口 | 架构师 | `R-author-close` | `WO-DESIGN-TR2-SR-*` | REV |
| TR3 | AR 分解 | syseng+arch | `R-author-close` | `WO-DESIGN-TR3-AR-*` | 会签 |
| TR3 | 开发 | 开发 | `R-dev-close` | `WO-DEV-*` | `dev-v1.json` |
| TR3 | 测试 | TE Subagent | `R-test-close` | `WO-TEST-*` | `test-v1.json` |
| 全程 | 建单/派发 | 编排器 | orchestrate→dispatch-check | — | `wo-verify-command-lint` |
| 关单 | 验收问责 | VP | verify | — | `vp-acceptance-gate-v1` |

复杂版本在 TR2 前加 VP **B2'**：`features[]` + `git-branch-registry.json`（见 `compose-intake.md` 入口②）。

---

## 4. Skill 索引（原子）

| Skill | 动词 | 契约真源 |
|-------|------|----------|
| `vc-ipd-compose` | 路由 | 本手册 + recipes.md |
| `vc-ipd-intake` | 登记 | deliverables-v1 · tr1-or-list |
| `vc-ipd-plan` | 4R | `VP规划_主链与4R.md` |
| `vc-wo-orchestrate` | 建 WO | `roles/编排器.md` |
| `vc-wo-dispatch-check` | 派发 | `roles/编排器.md` + `roles/执行器.md` |
| `vc-ipd-author` | 写正文 | 各岗 roles + 交付件模版 |
| `vc-ipd-verify` | 机械 gate | WO verification[] |
| `vc-ipd-submit` | 状态跃迁 | 门径规则 |
| `vc-wo-run` | 跑节点 | active WO nextAction |
| `cursor-ccb` | 变更 | CCB 流程 |

Subagent 对照：`skills/vc-ipd-compose/subagent-matrix.md`

---

## 5. 常用命令

```bash
# 自检（稳定性）
python3 scripts/vc-ipd-compose.py doctor
python3 scripts/role-l2-truth-source-gate.py --gate

# 路由
python3 scripts/vc-ipd-compose.py list-recipes
python3 scripts/vc-ipd-compose.py resolve "登记 OR"
python3 scripts/vc-ipd-compose.py walk R-or-intake
python3 scripts/vc-ipd-compose.py map-wo WO-REQ-TR1-ANALYSIS

# Intake
python3 scripts/vc-ipd-compose.py validate-intake data/compose-intake/INTAKE-....json

# 建 WO 后
python3 scripts/wo-verify-command-lint.py --wo data/work-orders/<woId>.json --gate

# OR
python3 scripts/spec-verify-tr1-or.py

# 同步 skill 镜像
bash scripts/sync-vc-ipd-skills-to-global.sh
```

---

## 6. 禁止（halt）

1. 无 Intake 就 commit / SDD / 派活  
2. 主会话写 verification / 手写 PASS  
3. 无 checklist rule 自编验收命令  
4. VP 代写交付件 / 代总裁签批  
5. 质量轨绿 = 交付计划放行（V7-R2）  
6. 跳过 `doctor` 红项继续编排  

---

## 7. 人工干预点（人闸 · 不可被 skill 替代）

> **原则**：机械 gate 绿 ≠ 人闸完成。Agent **禁止**代签、代裁决、写克劳 outbox verdict。  
> **重要**：人闸**没有统一「弹窗」**——靠 **待办清单 / REV 看板 / Cursor 对话 / 签批 JSON** 等人来操作；机读 gate 只在**缺人证时 FAIL**。

### 7.1 交互通道（人在哪操作）

> **通道由 §1.1 交互模式裁定**，下表为各通道能力；不是「每步 Agent 自己猜」。

| 通道 | 路径 / URL | 用于 |
|------|------------|------|
| **Cursor Intake 对话** | `compose-intake.md` 一次一问 | **未交付**默认：需求讨论、收参、OR 草稿、计划对齐 |
| **会议** | `cursor-meeting` · 纪要/transcript | **未交付**默认：口头发起、多角色讨论 |
| **总裁桌面** | `dashboard/president-console.html` · `data/president-todos-manifest.json` | **已交付可选**：审批、问题单 escalation、评审待签 |
| **工单人话段** | WO `presidentBrief.yourAction[]` | 总裁可读「您要做的」 |
| **REV 评审台** | `dashboard/reviews.html` · `REV-*.json` | 集成 REV、用例/方案评审轮次 |
| **CURSOR-CCB** | Cursor Task 列席 · `data/ccb-topics/*.json` | CCB 裁决（非 VC inbox 会议） |
| **VP 验收** | `data/reviews/ACCEPT-*.json` | WO 关单机判问责 |
| **总裁书面批准** | `data/ops/president-signoff/` | CCB/pathScope/版本放行 |
| **VP 计划 halt** | `VP-PLAN-*.json` 的 `halt` / `askPresident` | 需总裁裁定项 |

全链路 RUN 模拟（含每步人闸）：`data/ops/ipd-acceptance/RUN-DRYRUN-NEURO-DEMO-2026.json`

### 7.2 干预点清单（手册规定 · 必须人工）

| # | 干预点 | 谁 | 交互通道 | Recipe / 脚本 |
|---|--------|-----|----------|---------------|
| 1 | **需求讨论 / OR 确认** | 总裁/VP · syseng | **未交付**：Intake ① 对话/会议 · **已交付可选**：总裁台 | `R-or-from-dialogue` → `R-or-intake` |
| 2 | **计划评审 / Charter** | 总裁 | **未交付**：Intake ② + 对话确认 · **已交付可选**：总裁台 | `R-plan-charter` |
| 3 | **4R / halt / askPresident** | 总裁 | VP 计划 JSON · 待办 | overlay B06 手册 §2 |
| 4 | **集成 REV（需求/设计）** | peer + processAudit + closure | REV 看板 | `R-rev-round` |
| 5 | **用例/方案评审** | 陈正孤+架构+syseng+陈方瑟 | REV + `vc-test-deliverable-review` | `R-test-close` + REV |
| 6 | **TR 门径签批** | 总裁 ± VP | ipd-gate 待签批 · president-signoff | `R-gate-submit` |
| 7 | **CCB / pathScope** | 陈小七 + 列席 ± 总裁 | CURSOR-CCB · topic JSON | `R-change` · `ccb-baseline` |
| 8 | **问题单 P0** | VP escalation | `vp-escalation-queue` | `R-issue-lifecycle` |
| 9 | **派发前** | peer 留痕 · checker | pre-dispatch | `vc-wo-dispatch-check` |
| 10 | **WO 关单** | VP 机判问责 | ACCEPT JSON | `vp-acceptance-gate-v1` |
| 11 | **版本/build 验收** | 总裁 | 总裁桌面 · release-preflight | `R-ga-release` |

**纯机读（非人闸）**：`doctor` · `role_gate` · `wo-verify-command-lint` · `spec-verify-tr1-or` — 绿了也只表示「可提交人审」，不等于人已签。

### 7.3 原 §7 简表（Recipe 对照）
|--------|-----|----------------|----------|------|
| **计划评审 / Charter** | 总裁批 VP 日计划；复杂 C10 可选 gstack `/autoplan` | `R-plan-charter` · `vc-ipd-plan` | `vp-plan-review.py` | VP 改 V10 裁定当规划 |
| **4R / halt** | 总裁 `halt` / `askPresident` | 场景 overlay（B06 手册 §2） | VP 计划 JSON | 与 halt 冲突仍推进 |
| **集成 REV** | 内容 peer + 过程 audit | `R-rev-round` · `vc-ipd-review` | REV JSON 轮次 | 撰写∥签批同单 PASS |
| **CCB 变更** | 陈小七主席 + 列席 + PO 互审 | `R-change` · `cursor-ccb` | `vp-inflow-process-gate --mode ccb-baseline` | 无总裁列席写 PASS（`requiresPresident`） |
| **pathScope 扩容** | CCB + 必要时总裁批准 | 同上 | CCB topic JSON | 编排器自行扩 scope |
| **问题单 P0** | VP 决策 escalation | `R-issue-lifecycle` | `vp-escalation-queue.jsonl` | ISSUE 绕过 WO |
| **派发前审计** | checker 触发 | `vc-wo-dispatch-check` | `pre-dispatch`（peer + CP-1 spotcheck） | 主会话代判 PASS |
| **过程审计** | 陈方瑟 QA | `R-qa-close` | processAudit outbox | 与 TE test kind 混淆 |
| **内容门 / closure** | 陈正孤 QA | `R-rev-round` closure | integrationVerdict | CR 代写 closure |
| **WO 关单** | VP 机判问责 | verify → VP ACCEPT | `vp-acceptance-gate-v1` | 无 gate 证据主观 PASS |
| **版本/build 待签批** | 总裁 | `R-gate-submit` | `release-preflight` | 登记 manifest 代签 |

Intake 入口对照：`compose-intake.md` **⑤ CCB**（三问）· **⑥ REV**（签批是否人闸）

验收目录（机读）：`data/ops/ipd-acceptance/AC-IPD-v1.json`

### 7.4 已知断链：人闸批了 ≠ WO 链自动续（ISSUE · 待设计）

**现象**（真 RUN）：总裁台批 Charter 后 WO 链未建/未 active，须回 Cursor 说一声。

**根因**：门径人证未物化为 WO；`approve_todo` 只改 manifest（见 `human-gate-advance.md`）。

**裁定方向（WO 底层）**：人证 → signoff → **建/解锁 WO** → `dependsOn` 接下一单；**交互模式见 §1.1**。

详案：`skills/vc-ipd-compose/human-gate-advance.md`

---

## 8. 修订

| 日期 | 说明 |
|------|------|
| 2026-07-22 | V1.5：§1.2 四工具栈（混合：自研骨架 + 三工具可选） |
| 2026-07-22 | V1.4：§1.1 总入口交互模式 |
| 2026-07-22 | V1.3：§7.4 人闸→WO 续链 ISSUE |
| 2026-07-22 | V1.2：§7.1 交互通道 · §7.2 完整人闸清单 · RUN 模拟 |
| 2026-07-22 | V1.1：§7 人工干预点；验收目录 AC-IPD-v1 |
| 2026-07-22 | V1：初版（原 IPD-确定性入口与真源索引，更名为 IPD工作手册） |
