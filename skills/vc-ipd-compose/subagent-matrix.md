# Subagent 矩阵 · Recipe / 活动 → Task 派谁

> **铁律**：正文撰写、verification 编排、checker 判定 — **主会话不得代跑**；须 `Task` 派下表 Subagent。  
> **派发规格**：任务包 = `woId` + `promptRef`（L4 PROMPT）+ `spawnHeader`；禁 9 字段简化包（编排器 G4）。

---

## IPD 主链

| 活动 | Recipe / 入口 | Subagent type | 岗位 | 禁止 |
|------|---------------|---------------|------|------|
| 编排建 WO | `vc-wo-orchestrate` | `vc-wo-orchestrator` | 编排器代岗 | VP 主会话写 verification |
| 派发+节点验收 | `vc-wo-dispatch-check` | `vc-wo-checker` | checker | 主会话手写 PASS |
| 需求分析/OR 分解 | `R-author-close` · req | `chenfangsi` / `chenfangduan` | 系统工程师 | VP 代写交付件 |
| 架构设计 | `R-author-close` · design | `chenfangzhu` / `chenfangxian` | 架构师 | 系统工程师写 4+1 |
| 开发实现 | `R-dev-close` | `chenzhengfei` / `chenfangjin` | 开发 | 跳过 TDD/CR |
| 测试方案 | `R-test-close` | `chenzhengqi` | TE | 主 Agent 写测试正文 |
| 测试用例 | `R-test-close` | `chenzhengqi` | TE | 同上 |
| QA 过程审计 | `R-qa-close` | `chenzhenggu` / `chenfangse` | QA | 与 test kind 混淆 |
| 集成 REV | `R-rev-round` | 按 reviewId 指派 | 多角色 | 撰写∥签批同单 |
| CCB 变更 | `R-change` | `chenxiaoqi` + 列席 Subagent | CCB | 无总裁列席写 PASS |
| 代码 CR | dev 链内 | `chenfangjin` / `code-reviewer` | 评审 | — |
| WO DAG 设计 | 编排前 | `vc-wo-dag-generator` | 编排器 | 手写 dependsOn 无 lint |

---

## Compose / 规划

| 活动 | Subagent | 说明 |
|------|----------|------|
| VP 4R 多角色 | gstack `/autoplan` 或 `vc-ipd-plan` | 主会话可出 4R 骨架；复杂 C10 用 autoplan |
| 聊天→OR 草稿 | `R-or-from-dialogue` | author(orDrafts) → 人确认 → intake |
| B06 VP 场景 | 读 `VP-IPD-Skill-B06规划手册_V1.md` | 场景卡 P/D；非全公司总规程 |

---

## 机读 agent 定义

| Subagent | 定义文件 |
|----------|----------|
| `vc-wo-orchestrator` | `~/.cursor/agents/vc-wo-orchestrator.md` |
| `vc-wo-checker` | `~/.cursor/agents/vc-wo-checker.md` |
| `vc-wo-dag-generator` | `~/.cursor/agents/vc-wo-dag-generator.md` |
| 具名 AG | `~/.cursor/agents/<memberId>.md` |

 roster 真源：`data/team-members.json` · PROMPT 目录：`data/prompt-baseline/ag-task-prompts-v1.json`

---

## 验收三层（编排器只触发）

| 层 | 判定者 | Subagent |
|----|--------|----------|
| 节点 verification | checker 脚本 | `vc-wo-checker` |
| WO 关单 | VP 机判 | human-vp（不代写 AG 回执） |
| 门径签批 | 总裁/VP 人闸 | 禁止 Agent 伪造 |
