---
name: vc-ipd-compose
description: Routes vcompany IPD work to atomic skills and named recipes; integrates OpenSpec, Superpowers, gstack, and VC IPD gates. Use for 立项/门径/交付件/问题单/工单, recipe selection, 四工具编排, or when unsure which vc-ipd-* skill to invoke. Start with docs/04-ops/IPD工作手册_V1.md and doctor. Global skill — VC workspace /home/cx/vcompany.
---

# VC IPD Compose

## 定位

**唯一编排入口**：读意图 / 工单 kind → 选 **recipe** → 注入 **inputBundle** → 按序调用原子 SKILL。  
**四工具在原子内部按需调用**（可选）；**你不必记 OpenSpec/Superpowers/gstack 名字**。

| 层 | 真源 |
|----|------|
| **工作手册（第一步）** | [`docs/04-ops/IPD工作手册_V1.md`](../../docs/04-ops/IPD工作手册_V1.md) |
| **四工具栈（§1.2）** | [four-tools.md](four-tools.md) — 自研骨架 + OpenSpec/Superpowers/gstack 可选 |
| Recipe 目录 | [recipes.md](recipes.md) |
| **运行时参数** | [input-bundle-schema.md](input-bundle-schema.md) |
| **交付访谈** | [compose-intake.md](compose-intake.md) — **Intake 未完成禁止 plan/dev/commit** |
| **人闸后推进（断链记录）** | [human-gate-advance.md](human-gate-advance.md) — ISSUE · 方案未裁定前勿改脚本 |
| 聊天→OR | `vc-ipd-or-from-dialogue` · recipe `R-or-from-dialogue` |
| 四工具（Agent 维护） | [four-tools.md](four-tools.md) |
| 工单字段映射 | [wo-mapping.md](wo-mapping.md) |
| Subagent 矩阵 | [subagent-matrix.md](subagent-matrix.md) |
| 机读路由 | `python3 /home/cx/vcompany/scripts/vc-ipd-compose.py` |
| **稳定性自检** | `python3 /home/cx/vcompany/scripts/vc-ipd-compose.py doctor` |
| **全局安装** | `~/.cursor/skills/vc-ipd-*` · 同步见 `scripts/sync-vc-ipd-skills-to-global.sh` |

## 四工具在本层的角色

| 工具 | 在 recipe 中的位置 |
|------|-------------------|
| **OpenSpec** | intake/propose · author/apply · submit/archive |
| **Superpowers** | author/TDD · verify/verification-before-completion |
| **gstack** | plan/review/verify（/autoplan · /plan-eng-review · /qa · /ship） |
| **IPD 自研** | 所有原子的 WO · gate · REV · CCB 真源 |

详表：[four-tools.md](four-tools.md)

## 原子 SKILL（10）

| 原子 | SKILL | 动词 |
|------|-------|------|
| compose | **本 skill** | 路由·拼链 |
| plan | `vc-ipd-plan` | 4R 规划 |
| intake | `vc-ipd-intake` | 登记 OR/ISSUE/deliverable/WO |
| author | `vc-ipd-author` | 写正文/代码/测试 |
| review | `vc-ipd-review` | 集成 REV 轮次 |
| verify | `vc-ipd-verify` | 机械 gate |
| submit | `vc-ipd-submit` | 状态跃迁·递交门径 |
| govern | `cursor-ccb` | CCB/变更/registry |
| wo-run | `vc-wo-run` | active WO 节点 |
| dispatch | `vc-ipd-dispatch` | Task subagent |

## 路由流程（主持 Agent）

```
- [ ] 0. Compose Intake（见 compose-intake.md）— **第零步交互模式** → 一次一问收 deliveryContext
      落盘 data/compose-intake/INTAKE-*.json · intakeStatus=complete
      validate-intake exit 0 · 否则停（不 commit / 不 writing-plans / 不 SDD）
- [ ] 0b. 人闸续跑（见 human-gate-advance.md）— 若有 runRef / 总裁待办已批：
      读 manifest + signoff + RUN step · 再 walk 下一步；**禁止**等人口头通知当正式机制
- [ ] 1. 解析意图：域(①–⑧) · 门径(CDCP/TR/PDCP/GA) · 对象(deliverableId/WO/ISSUE)
- [ ] 2. 读真源：deliverables-v1.json · active WO · issue JSON（若有关）
- [ ] 3. 匹配 recipe：recipes.md 表 · 或 compose.py resolve · 用户确认 recipeId
- [ ] 4. 检查前置：govern? · dependsOn 绿 · verification 未过则不可 submit
- [ ] 5. 按序执行原子链；每步后 cursor_agent_log
- [ ] 6. 收工：本 recipe 末步 verify/submit/wo-run --gate
```

**Superpowers 链**：Intake 完成后，将 `deliveryContext` 拷入 writing-plans Global Constraints；Task 1 前 `git branch` 须等于 `git.workBranch`。

## 意图 → Recipe 速查

| 用户说法 | Recipe |
|----------|--------|
| 立项/克隆项目 | `R-project-bootstrap` |
| 4R/主链规划 | `R-plan-charter` |
| 登记 OR/需求条目 | `R-or-intake` |
| **聊天讨论总结 OR** | `R-or-from-dialogue` + inputBundle.dialogue |
| 写交付件/设计说明书 | `R-author-close` |
| 提交交付件进 REV | `R-deliverable-submit-review` |
| REV 一轮 | `R-rev-round` |
| 跑工单/推进 WO | `R-wo-node` |
| 开发关单 | `R-dev-close` |
| 测试关单 | `R-test-close` |
| 门径材料包 | `R-gate-pack` |
| 门径正式递交 | `R-gate-submit` |
| 变更/pathScope | `R-change` |
| 问题单 | `R-issue-lifecycle` |
| GA 发布 | `R-ga-release` |

## 与 VC 工单系统

工单 JSON 字段 ↔ 原子映射见 [wo-mapping.md](wo-mapping.md)。  
**结论**：WO 的 `kind` + `verification[]` + `deliverables[]` 可直接驱动 recipe，无需第二套状态机。

## 禁止

- 口头「已完成」无 log / 无 gate exit
- 跳过 govern 改 pathScope/registry
- 在 recipe 外发明新验收标准（须来自 quality-plan / WO verification）

## 示例命令

```bash
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py list-recipes
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py resolve "设计工单关单"
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py walk R-author-close --wo WO-DESIGN-M0-GOV-CONSOLE-01
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py map-wo WO-DESIGN-M0-GOV-CONSOLE-01
python3 /home/cx/vcompany/scripts/vc-ipd-compose.py validate-intake data/compose-intake/INTAKE-....json
bash /home/cx/vcompany/scripts/sync-vc-ipd-skills-to-global.sh
```
