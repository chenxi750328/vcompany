# 四工具在 IPD Compose 中的位置

> **总裁裁定 · 已定义**：**混合栈**——IPD 自研骨架 **始终**；OpenSpec / Superpowers / gstack **按 Intake 与 recipe 可选**。  
> **手册 §1.2** · 详版：`docs/04-ops/SDD-TDD工具使能_V1.md` · `docs/04-ops/规范落地矩阵_V1.md`  
> **原则**：四工具在**原子 skill 内部**按需调用；Compose 只选 recipe，不必死记工具名。

---

## 总表

| 工具 | 类型 | IPD 中何时用 | 典型 recipe 步骤 |
|------|------|-------------|------------------|
| **OpenSpec** | SDD | 新 OR/feature 范围冻结 | intake `/opsx:propose` → author `/opsx:apply` → submit `/opsx:archive` |
| **Superpowers** | TDD + 计划纪律 | 开发/修 bug/多步实施 | `R-dev-close` · Intake 后 `writing-plans` + `executing-plans` |
| **gstack** | SDD + 多角色评审 | C10 复杂规划/REV | `R-plan-charter` `/autoplan` · `R-rev-round` `/plan-eng-review` |
| **IPD 自研** | WO · gate · REV · CCB | **始终** | 全部 `vc-ipd-*` · `vc-wo-*` · `role_gate.py` |

---

## Intake 字段 → 工具

| `deliveryContext.toolchain.superpowers` | 行为 |
|----------------------------------------|------|
| `none` | 不走 Superpowers 链 |
| `brainstorm-only` | 仅讨论，禁止自动 SDD |
| `plan-and-dev` | Intake 完成后 `writing-plans`；Task 1 前 `git branch` = `workBranch` |

| `deliveryContext.openSpec.changeId` | 行为 |
|-------------------------------------|------|
| 具体 id | WO `processRef` / author apply 对齐该 change |
| `none` | 不启 OpenSpec |

---

## 场景速查

| 场景 | 首选 | VC AG |
|------|------|-------|
| 新 OR / feature | OpenSpec propose | 陈方端 / 陈小二 |
| 复杂产品决策 | gstack autoplan | 陈小二发起 |
| 写代码修 bug | Superpowers TDD | 陈正飞 |
| 登记 OR（已对齐） | IPD intake | VP 驱动 |
| 机械 gate | IPD verify | checker / role_gate |

---

## 与 Compose 的边界

- Compose **不替代** `wo-verify-command-lint` / `role_gate` / `vp-acceptance-gate`
- Superpowers **不替代** 编排器建单
- OpenSpec **不替代** `tr1-or-list.json` 机读 OR 真源（登记仍写 IPD data）
- gstack **不替代** VP 4R 落盘路径 `data/human-vp/outbox/VP-4R-*.json`

---

## 落地状态（机检，非阅读推断 · 2026-07-27 陈方思核实）

| 工具 | 版本/commit | 落地位置 | 覆盖 | 备注 |
|------|-------------|----------|------|------|
| **OpenSpec** | CLI 1.6.0（`openspec update` 确认最新） | `openspec/` + `.cursor/commands/opsx-*.md` | 全 | 无需刷新 |
| **Superpowers** | v6.2.0（`3dcbd5c`，2026-07-27 从 `github.com/obra/superpowers` 重新同步） | `~/.cursor/skills/superpowers-*`（14 个） | 全 14 技能 | 此前本机缓存为 ~5 月版本，已过期；本次内容级刷新，非仅目录名对齐（如 `test-driven-development` 的 `testing-anti-patterns.md` 已被上游重构为 `writing-good-tests.md`） |
| **gstack** | `a325940`（与 2026-07-21 装机时一致，**上游未变**） | `~/.cursor/skills/gstack-*`（51 个，2026-07-27 从 6 个扩容） | **物理已装 51 个，本文档只正式挂钩 2 个**（`/autoplan` `/plan-eng-review`） | 扩容后的 45 个均已带「VC 落地注记」（禁自动 commit CLAUDE.md）；**未在本文档登记正式挂钩**，视为已装未启用，需 recipe 显式引用才走 |

**刷新纪律**：Superpowers/gstack 无 npm 版本号，不能只查目录名判断"有没有新增补"——目录名不变不代表内容没变（本次即实例）；须定期用 `git ls-remote` 对比 pinned commit，或直接内容 diff。
