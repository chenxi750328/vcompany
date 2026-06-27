# B 档迭代契约 · OR / FT / SR / AR 模板

> **适用**：单次迭代、跨模块、名词易混（编排/调度/投递/生成 DAG vs 执行 DAG）。  
> **原则**：就算只有一条**迭代 OR**，也必须同时写清对应的 **FT → SR → AR**，避免架构分工和接口被误解。  
> **真源**：`data/contracts/active/<contract-id>.yaml`；稳定后 `/opsx:archive` → `openspec/specs/`。  
> **FT** = Feature（功能特性层）；与 `tr1-or-list.json` 里 TR1 大 OR 可并存（迭代 OR 用 `mapsToOr` 挂父 OR）。

---

## 四层各自回答什么（防误解）

| 层 | 问什么 | 谁主填 | 验收角度 | 典型工具 |
|----|--------|--------|----------|----------|
| **OR** | 业务目标达成了吗？总裁/UAT 怎样算过？ | PO + 总裁勾选 | UAT | 总裁走场景、gstack `/qa` |
| **FT** | 用户/总裁能感知到什么端到端能力？ | PO / 需求 | 系统/版本测试 | `team-channel-health`、探针单 |
| **SR** | 系统里谁干什么？几个接口？编排分工？ | 架构师 | 集成测试 | Superpowers `subagent-driven-development` |
| **AR** | 哪个模块、公开 API、禁止越界？ | 架构 + 开发 | 单元/集成 + 机读闸门 | Superpowers TDD、`contract_gate.py` |

**常见误解对照（必须在 SR/AR 写死）**

| 误解 | 应写在 |
|------|--------|
| 「发任务」和「通知处理」是两个对外 API | **SR**：对外一个 `dispatch_task`，内部分 persist → notify → drain |
| 「spawn」= 调度器派活 | **SR**：`spawn` 仅 OpenClaw 子会话；业务调度走 `dispatch_task` |
| 生成 DAG 和执行 DAG 是同一个 AG | **SR**：`planner=调度器`，`executor=flow_runner` |
| 问题单一定走 DAG | **OR/FT**：默认 direct；复杂才挂 flow |

---

## 落地节奏（你问我答 → VP 落 YAML → 闸门）

### 第 1 轮：OR（总裁 2 分钟）

VP/AI 念题，总裁只勾选或一句话：

| # | 问题 | 总裁答 |
|---|------|--------|
| O1 | **业务目标一句话？** | |
| O2 | **谁验收、在哪看结果？** | □ WebChat □ 飞书 □ 总裁台 □ 只看板 |
| O3 | **UAT 怎样算过？** | 例：health 绿 + 指定探针 ID 在聊天可见 |
| O4 | **签字方式？** | □ 仅异常 □ 每条勾一次 □ **委托 VP** |
| O5 | **挂哪个父 OR？**（可选） | 例：`OR-HMI-001`；无则填迭代 OR 自洽 |

### 第 2 轮：FT（PO + 总裁确认场景）

| # | 问题 | 答 |
|---|------|-----|
| F1 | **用户可见的端到端路径？** | Given / When / Then 一条即可 |
| F2 | **失败时总裁看到什么？** | 例：聊天无更新、看板仍旧状态 |
| F3 | **系统测试探针？** | 例：`ISSUE-xxx`、`PROBE-xxx` |

### 第 3 轮：SR（架构师 — 分工与接口，必答）

| # | 问题 | 答 |
|---|------|-----|
| S1 | **默认编排模式？** | □ direct □ 须调度器分诊 □ 复杂才 DAG |
| S2 | **谁生成 DAG、谁执行？** | planner= / executor= |
| S3 | **对外系统接口清单？** | 名称、owner、callers（表格） |
| S4 | **集成测试验什么？** | 模块 A → B 的数据流一条 |

### 第 4 轮：AR（架构 + 开发 — 模块边界）

| # | 问题 | 答 |
|---|------|-----|
| A1 | **模块与公开 API？** | path + `publicApi[]` |
| A2 | **业务模块只能调谁？** | 例：`issue_flow` 只调 `ag_dispatch` |
| A3 | **禁止项？** | import/调用/token 列表 → `contract_gate` 扫描 |
| A4 | **单元/集成测试锚点？** | AR-Ref 用例 ID |

### 第 5 步：看板评审 → 基线 → 执行

**任务契约看板**：`http://127.0.0.1:18766/dashboard/task-contracts.html`

| 阶段 | 谁 | 动作 |
|------|-----|------|
| `draft` 初稿 | VP/AI | 填 YAML 四层；SR 须含 `archLayers`（对齐 TR1 L2/L3） |
| `in_review` | 总裁/VP | OR/FT 意见（BLOCK/WARN/NOTE） |
| `sr_review` | **陈方柱·架构师**（IDE-opus 文件桥） | 审 SR；**须 outbox `verdict=PASS`** 后看板才可「核验签批」 |
| `ar_review` | **陈方思·系统工程师** | 审 AR + gate；**须 outbox `verdict=PASS`** 后才可签批 |
| `baseline` 基线 | VP | 双签 + `contract_gate` 绿 → `status→active` |
| `executing` 执行 | 自动 | redispatch 关联问题单 + `ag_dispatch --tick` |

架构锚点：`docs/03-ipd/TR1-领域架构与运行时_V1.md`

### 第 6 步：机读闸门

```bash
python3 scripts/contract_gate.py --contract <contract-id>
python3 scripts/team-channel-health.py --json
```

红灯禁止合并（除非 `waivers` 临时豁免）。

---

## YAML 填写说明

复制 `data/contracts/_template.yaml` → `data/contracts/active/<id>.yaml`。

必填块：`ipd.or` · `ipd.ft` · `ipd.sr` · `ipd.ar` · `acceptance.commands`。

四层 ID 链：`or.orId` ← `ft.mapsToOr` ← `sr.mapsToFt` ← `ar.mapsToSr`。

---

## 与 OpenSpec / Superpowers 分工

| IPD 层 | OpenSpec 产物 | Superpowers / gstack |
|--------|---------------|----------------------|
| OR | `proposal.md` + `specs/or/` 场景 | `/spec`、`/qa`（UAT） |
| FT | delta specs 系统场景 | `executing-plans`、health 脚本 |
| SR | `design.md` + `specs/system/` | `subagent-driven-development` |
| AR | `specs/modules/` + tasks | `test-driven-development`、`contract_gate` |

**本 YAML 模板** = B 档四层真源（轻于完整 OpenSpec change）；**不要**跳过 FT/SR 直接写 AR 代码。

---

## 微流程映射

| 阶段 | 微流程 |
|------|--------|
| 四轮问答 + YAML | `mf-solution-design`（C05） |
| SR 编排/DAG | `mf-flow-runner`（C20） |
| AR 实现 | `mf-dev` + Superpowers TDD |
| 归档 | `/opsx:archive` |

---

*2026-06-08 · 总裁口径：B 档也必须 OR/FT/SR/AR 四层齐全*
