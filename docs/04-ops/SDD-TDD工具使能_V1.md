> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# SDD / TDD 工具在 vcompany 的使能指南 · V1

> **落地报告（含多层 TDD 与 IPD 对齐）**：[`SDD-TDD工具落地报告_V1.md`](SDD-TDD工具落地报告_V1.md)  
> **维护**：陈小二（PO）整理工具清单；VP 落盘与 IPD 门禁对齐。  
> **关联**：[`工具速查表`](工具速查表.md) · [`micro-flow-catalog.json`](../../data/micro-flow-catalog.json) · OpenSpec 目录 `openspec/`

---

## 1. 名词对齐（陈小二清单 → 实际工具）

| 口头说法 | 实际工具 | 类型 | 一句话 |
|----------|----------|------|--------|
| **openspec** | [OpenSpec](https://github.com/Fission-AI/OpenSpec) | **SDD** | 变更前写 spec（proposal / design / tasks），编码后归档到真源 |
| **superworkers** | 多为 **[Superpowers](https://github.com/obra/superpowers)** | **TDD** | RED→GREEN→REFACTOR、子代理分工、计划执行纪律 |
| **gst** | **[gstack](https://github.com/garrytan/gstack)**（Garry Tan Stack） | **SDD+评审+TDD** | 23 角色技能：`/autoplan` `/qa` `/ship` 等产品级流水线 |
| **bulletproof** | vcompany **概念管线**（12 阶段） | **TDD 门禁** | 仓内尚无独立 skill 包；用 Superpowers TDD + gstack `/qa` 落地 |

---

## 2. 在 VC 里各自解决什么问题

```mermaid
flowchart LR
  subgraph SDD["SDD · 先对齐再写码"]
    OS["OpenSpec<br/>/opsx:propose"]
    GS["gstack<br/>/spec /autoplan"]
  end
  subgraph TDD["TDD · 先测后码"]
    SP["Superpowers<br/>test-driven-development"]
    BP["bulletproof 12 阶段<br/>（spawn 提示词）"]
  end
  subgraph IPD["vcompany IPD"]
    TR1["TR1 锁需求"]
    PDCP["PDCP 锁方案"]
    MF["微流程 C05/C10"]
  end
  OS --> TR1
  GS --> TR1
  GS --> PDCP
  SP --> MF
  BP --> MF
```

| 场景 | 首选工具 | 微流程映射 |
|------|----------|------------|
| 新 OR / 新 feature，要和总裁对齐范围 | **OpenSpec** `/opsx:propose` | `mf-req-analysis` → `mf-solution-design` |
| 复杂产品决策、多角色评审 | **gstack** `/autoplan` | `mf-solution-review` · `mf-tr-review`（C10） |
| 写代码 / 修 bug | **Superpowers TDD** skill | `mf-dev` · `mf-test` |
| AG 编码前自检（12 阶段简版） | spawn 加 **bulletproof** 提示 | `mf-dev` 入口 |
| 看谁在干啥 | **Hermes Kanban** | 与 SDD/TDD 正交，管进度 |

---

## 3. OpenSpec（SDD）— 已初始化

**状态（2026-06-08）**：已在 `vcompany/` 执行 `openspec init --tools cursor`。

```
vcompany/
  openspec/
    config.yaml      # 项目上下文（给 AI 读）
    specs/           # 系统真源 spec（归档后合并进来）
    changes/         # 进行中的变更
      archive/       # 已完成变更
  .cursor/
    commands/opsx-*.md
    skills/openspec-*/
```

### 3.1 日常用法（Cursor）

1. 在 Cursor 聊天输入：`/opsx:propose "简短变更描述"`  
   → 生成 `openspec/changes/<change-id>/`（proposal、design、tasks、delta specs）
2. 评审通过后：`/opsx:apply` — AG 按 tasks 实施
3. 验收后：`/opsx:archive` — 合并 delta 到 `openspec/specs/`，变更进 archive

```bash
# 看进度（终端）
cd vcompany && npx @fission-ai/openspec view
npx @fission-ai/openspec list
npx @fission-ai/openspec validate <change-id> --strict
```

### 3.2 与 IPD 门禁

| IPD 门 | OpenSpec 动作 |
|--------|----------------|
| **TR1 前** | 用 `/opsx:propose` 把 OR 增量落成 change；proposal 链到 `data/tr1-or-list.json` 条目 |
| **PDCP 前** | design.md 对齐架构真源 `docs/03-ipd/`；tasks 含验证命令 |
| **TR3 / 发布** | `/opsx:archive` 后 `openspec/specs/` 即 living doc，可进 TR 材料包 |

### 3.3 谁用

| 角色 | 动作 |
|------|------|
| 陈小二 / PO | 提 propose、维护 change 列表、Hermes 建卡链到 change-id |
| 陈方柱 / 陈方无 | apply 阶段在各自 IDE（Cursor / Gemini）执行；收件箱任务首行注明 `openspec change: <id>` |
| 总裁 | 评审 proposal.md / 总裁台待办；**不**直接跑 apply |

---

## 4. Superpowers（TDD）— Cursor / Codex / Hermes

**superworkers** 在团队语境里通常指 **Superpowers** 插件（非仓内自研包）。

### 4.1 Cursor（推荐）

在 Agent 对话中说：

> 实施本任务前加载 **test-driven-development** 纪律：先写失败测试，再写最少实现，再重构。

或把 Superpowers 的 TDD skill 拷到项目（可选，便于 `@` 引用）：

```bash
# 一次性（本机已有 Codex 插件缓存时）
mkdir -p vcompany/.cursor/skills/superpowers-tdd
cp ~/.codex/.tmp/plugins/plugins/superpowers/skills/test-driven-development/SKILL.md \
   vcompany/.cursor/skills/superpowers-tdd/
```

相关技能（按任务选用）：

| Skill | 何时 |
|-------|------|
| `test-driven-development` | 所有 mf-dev / bugfix |
| `writing-plans` | 大 feature 拆任务 |
| `executing-plans` / `subagent-driven-development` | 多文件、长任务 |
| `verification-before-completion` | 合并前 |

### 4.2 OpenClaw / Hermes spawn

在 `sessions_spawn` 的 `task` 首行加：

```
【TDD·Superpowers】加载 superpowers:test-driven-development；禁止无测试提交生产代码。
```

Hermes 已支持 `plugin:skill` 限定名（如 `superpowers:writing-plans`），需本机已装 Superpowers 插件。

### 4.3 与 bulletproof 12 阶段

[`工具速查表`](工具速查表.md) 中的 **bulletproof** 是 **流程清单**，不是独立 npm 包。建议映射：

| bulletproof 阶段 | 落地工具 |
|------------------|----------|
| Research → Spec | OpenSpec propose **或** gstack `/spec` |
| Plan + Challenge | gstack `/autoplan` **或** Superpowers `writing-plans` |
| Test → Code | Superpowers TDD |
| Verify → Documentation | gstack `/qa` + OpenSpec archive |
| Deploy → Monitor → Retro | vcompany 脚本 + 日闭环 |

小任务可 **skip 到子集**（工具速查表已说明：bug fix ≈ 6 阶段，feature ≈ 10 阶段）。

---

## 5. gstack（gst）— 多角色 SDD / 评审 / 发布

gstack 适合 **产品视角** 的全链路（CEO 评审 → 设计 → 工程 → QA → ship），补足 OpenSpec 偏「单仓 spec 文件」、Superpowers 偏「编码纪律」之间的空隙。

### 5.1 安装（二选一）

**A. Hermes Skills Hub（OpenClaw 侧）**

```bash
hermes skills browse          # 确认有 garrytan/gstack
hermes skills install garrytan/gstack --yes
```

Hermes 默认 tap 已含 `garrytan/gstack`（见 `skills_hub.py`）。

**B. 克隆到本机 skills 目录（Cursor 直接读）**

```bash
git clone --depth 1 https://github.com/garrytan/gstack.git ~/.cursor/skills/gstack
cd ~/.cursor/skills/gstack && ./setup    # 按仓库说明选 Cursor 配置
```

### 5.2 在 VC 的推荐命令

| 命令 | VC 场景 |
|------|---------|
| `/office-hours` | 团建 TB-001 产品 framing |
| `/spec` | 模糊需求 → 可执行 spec（可并行 OpenSpec propose） |
| `/autoplan` | TR1 前多角色评审链（CEO/设计/工程） |
| `/plan-eng-review` | `mf-arch-design` 工程评审 |
| `/qa` | `mf-test`：浏览器实测 + 回归测试 |
| `/ship` | PDCP 后发布前 coverage / 发布检查 |

### 5.3 与 OpenSpec 分工（避免双轨打架）

| 做法 | 说明 |
|------|------|
| **推荐** | **OpenSpec 为仓内真源**（`openspec/specs/`）；gstack 产出粘贴进 proposal/design **或** 作为 propose 输入 |
| **不推荐** | 同一 feature 同时在两处维护独立 spec 而不 sync |
| **合并点** | gstack `/spec` 输出 → 作为 `/opsx:propose` 的上下文；`/qa` 报告 → attach 到 change 文件夹再 archive |

---

## 6. 端到端示例（一条 OR 走完全链）

**OR**：`OR-BRIDGE-003` 总裁台接 `bridge_inbox`

1. **陈小二**：`/opsx:propose "president-console bridge_inbox routing"` + Hermes 建卡  
2. **陈方柱**（Cursor）：`/opsx:apply` + Superpowers TDD 实现路由  
3. **陈方无**（Gemini）：inbox 任务 `openspec change: president-console-bridge-inbox`，做互搏评审  
4. **可选 gstack**：`/qa` 跑总裁台 HTTP 冒烟  
5. **陈小二**：`/opsx:archive`；更新 `tr1-or-list.json` 证据路径  
6. **日闭环**：`docs/04-ops/日闭环/YYYY-MM-DD.md` 链 change-id

---

## 7. 当前缺口与待办

| 项 | 状态 | 负责人建议 |
|----|------|------------|
| OpenSpec 初始化 | ✅ 2026-06-08 | — |
| `openspec/project.md` 填 VC 技术栈 | ⏳ | 陈方弦补一版 |
| `skills/proc-meta/SKILL.md` | ❌ 缺失（OR 要求） | 陈小二 + VP |
| bulletproof 独立 skill 包 | ❌ 仅文档 | 可不做包，维持 §4.3 映射 |
| 总裁台一键选 SDD/TDD 模板 | ❌ M1 | PO 需求进 OR |
| 向陈小二确认 **superworkers** 是否另有特指 repo | ⏳ | 总裁 / PO |

---

## 8. 快速决策表

| 我想… | 做这一件事 |
|-------|------------|
| 锁需求、留 living spec | `/opsx:propose` |
| 开写代码 | 先说 Superpowers TDD，再 `/opsx:apply` |
| 要多角色拍板 | gstack `/autoplan` |
| 要真浏览器 QA | gstack `/qa` |
| 管卡片进度 | `hermes kanban` |
| 看仓里 spec 全景 | `npx @fission-ai/openspec view` |
