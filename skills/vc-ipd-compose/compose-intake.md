# Compose Intake · 交付上下文访谈

> **不是 Gate。** Intake = 开工前向用户收参；**先选 IPD 入口**，再在该入口下问 2～4 题。  
> **机械 Gate** 仅在 verify/lint/submit。

## 何时必须 Intake

匹配 recipe、writing-plans、SDD、OpenSpec apply、commit **之前**。  
用户说 `/vc-ipd-compose`、「IPD」「从需求分析开始」→ **必须 Intake**。

**Intake 未完成** → 禁止 commit / plan / dev / 派 SubAG。

---

## 第一步：选 IPD 入口（必问）

| 入口 | 代号 | 典型 recipe / 原子 | 用户说法 |
|------|------|-------------------|----------|
| ① 需求讨论 | **①** | `R-or-intake` / `R-or-from-dialogue` | 聊需求、**登记 OR**、需求核对 |
| **计划制定** | **②** | `R-plan-charter` / `vc-ipd-plan` | 4R、主链、项目计划 |
| 建单·派发 | **③** | `vc-wo-orchestrate` → `vc-wo-dispatch-check` | 建 WO、lint、派活 |
| 执行·关单 | **④** | `R-wo-node` / `R-dev-close` / `R-test-close` | 跑节点、开发/测试关单 |
| CCB·变更 | **⑤** | `R-change` / `cursor-ccb` | pathScope、变更评审 |
| REV·门径 | **⑥** | `R-rev-round` / `R-gate-submit` | 集成 REV、门径递交 |
| Skill·流程体系 | **⑦** | compose + author + 上表组合 | 改 skill、VP 全流程规范 |

**横切大目标**（如「改进整条 B06 IPD skill」）→ 常从 **② 计划** 或 **⑦ 体系** 进；**交付轨与流程轨分离**时用 **V3 双轨**（见下）。

一次只确认 **一个主入口**；跨入口在后继 compose 会话再走。

---

## 各入口追问（一次一问）

### ① 需求讨论

1. 来源：`cursor-chat` / 会议 / 文档？  
2. 产出：OR 草稿 / 核对清单 / 两者？  
3. 追溯：对齐哪份 VP 计划或 WO？

### ② 计划制定

1. 产出档：**B1** 单特性 4R · **B2'** 版本+特性/分支（OR 输入，features[]）· **B3** 先 B1/B2' 再扩 WO DAG  
2. 与交付计划关系：**V1** 只读 V10+附录 · **V2** 新版 V11 · **V3** 双轨（推荐）  
3. 分支：`git.workBranch`（单特性）或 **`git.features[]`**（多特性，每项 featureId+workBranch+integration）  
4. 本会话执行：**P1** 仅 Intake · **P2** 只 4R · **P3** 完整 B2' · **P4** B2'+WO DAG  

### ③ 建单·派发

1. 正式 WO 还是 **DRYRUN**？  
2. `sourceRef` / 对齐 V10 或 4R 哪条 `next`？  
3. 允许派执行吗？（干跑必须 **否**）

### ④ 执行·关单

1. `woId`  
2. 只跑 `nextAction` 还是关单链？  
3. 禁止主会话手写 PASS（默认）

### ⑤ CCB·变更

1. 议题 / pathScope 范围  
2. 是否触总裁列席？  
3. `vp-inflow-process-gate ccb-baseline` 是否已绿？

### ⑥ REV·门径

1. 交付件 id / reviewId  
2. 签批是否人闸？（默认是，VP 不代签）

### ⑦ Skill·流程体系

1. 改哪些 skill 路径？  
2. 试点场景（如 B06）？  
3. 仓内镜像 + `sync-vc-ipd-skills-to-global.sh` 是否纳入？

---

## 第二步：deliveryContext（入口答完后写入 bundle）

| 字段 | 说明 |
|------|------|
| `intentSummary` | 一句话目标 |
| `ipdEntry` | `{ id, label, planPhase?, deliveryTrackRelation? }` |
| `planAlignment` | `in-wo` / `in-vp-plan` / `out-of-plan-meta` + refs |
| `git` | baseBranch · workBranch · allowCommitOnCurrentBranch |
| `openSpec.changeId` | change id 或 `none` |
| `toolchain.superpowers` | `brainstorm-only` / `plan-and-dev` / `none` |
| `integration` | `pr-to-main` / `merge-into-feature` / `local-only` |
| `recipeId` | 用户确认后的 recipe |

**禁止**在未选入口前单独堆问 openSpec/git/superpowers。

---

## V3 双轨（计划入口常用）

| 轨 | 真源 | 规则 |
|----|------|------|
| **交付轨** | `VP-PLAN-…-B06-REDEV-V10.json` | 只读；next/halt 以 V10 为准 |
| **流程轨** | `VP-4R-…-IPD-PROCESS-TRACK.json` → 待扩 B2 完整计划 | skill/VP 规范；**不 supersede V10** |

---

## 落盘与校验

```text
data/compose-intake/INTAKE-<YYYYMMDD>-<slug>.json
data/human-vp/outbox/VP-4R-*.json   # 计划入口 P2/P3 阶段一
```

```bash
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py validate-intake data/compose-intake/INTAKE-....json
```

## Intake 未完成 / Gate FAIL

| 情况 | 处置 |
|------|------|
| 缺入口或入口追问 | 继续问；不 commit |
| `allowCommitOnCurrentBranch=false` 且分支不对 | 切 `workBranch` |
| lint/verification 红 | 停；禁止刷绿；回 orchestrator 或 ISSUE |
| 与 V10 halt 冲突 | **halt 优先** |

## Superpowers 衔接

Intake 完成后若 `toolchain.superpowers` 非 `none`：  
将 `deliveryContext` 拷入 writing-plans **Global Constraints**；SDD Task 1 前 `git branch` = `workBranch`。
