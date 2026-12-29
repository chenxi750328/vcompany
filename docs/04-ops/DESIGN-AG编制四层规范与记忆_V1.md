> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 编制 · 四层规范 + 三层记忆 · 设计稿 V1

> **状态**：总裁/VP 评审修订稿（2026-06-11）  
> **承接**：BON-1/2/3 三路成果 + 总裁四点意见  
> **看板**：http://127.0.0.1:18766/dashboard/bon-role-doc-review.html

---

## 0. 总裁四点 → 设计回应

| # | 意见 | 设计回应 |
|---|------|----------|
| 1 | 陈方柱为何绑在 VC？换项目怎么办？ | **身份层不写项目名**；项目归属在 **项目编制（roster）**；能力可跨项目复用 |
| 2 | 要有项目级 / 角色级 / 任务级规范 | 原 BON「三层」缺 **项目层**；现改为 **四层规范**（见 §1） |
| 3 | AG记忆、项目记忆、任务记忆在哪？ | 补 **三层记忆** 真源路径与 Owner（见 §2）；**不是** AG 一人全管 |
| 4 | 记忆是否 AG 自己管理？ | **分 Owner**：AG 管个人记忆；PO/PL 管项目记忆；系统管任务记忆生命周期 |
| 5 | 业界原则/模式/方法当规范还是默认 AG 会？ | **当 L2 规范 CHECKLIST**；交付件 §3.4 必 CHECK；follow/tailor/waive + 评审 |

---

## 1. 四层规范（文档 / 纪律）

类比 Spotify：**Chapter（职能）× Squad（项目编队）× Story（工单）** 正交。

```text
Layer 1  身份层     data/<ag>/AGENTS.md              「我是谁」— 架构师能力，不含 vcompany-v1
Layer 2  角色层     docs/04-ops/roles/<岗位>.md      「组织怎么管这个岗」— RACI/门禁，跨项目
Layer 3  项目层     data/projects/<projectId>/         「这个项目怎么干」— OR/门径/交付路径/项目纪律
Layer 4  任务层     PROMPT 编制基线（ag-task-prompts-v1 + PROMPT_WO-*.md）  「这张票怎么干」— 派发真源，非空壳模版
```

### 1.1 各层回答什么问题

| 层 | 核心问题 | 稳定性 | 典型读者 |
|----|----------|--------|----------|
| **L1 身份** | 我是谁？会什么？用什么工具？ | 极高（换项目不变） | AG 冷启动 |
| **L2 角色** | 组织赋予什么职权？与谁 RACI？ | 高（岗位不变则不变） | VP / PO |
| **L3 项目** | 我在**哪个项目**？项目 OR/门径/交付件放哪？ | 中（每项目一份） | PO / PL / 项目 AG |
| **L4 任务** | 本工单输入输出与 DoD？ | 低（每票不同） | 派发器 / AG |

### 1.2 陈方柱 × 项目：正确写法

**错误（BON 稿中的问题）**：

- `AGENTS.md` 写「对 vcompany 全项目领域架构负责」→ 把**项目**写进了**身份**
- `PROMPT` 里重复定义「你是架构师」→ 把**角色**写进了**任务**

**正确**：

```text
AGENTS.md（陈方柱）
  → 我是架构师；能力 = 4+1、OR→架构追溯、TR 冻结接口；工具 = gstack/OpenSpec/…
  → 不出现 projectId、不出现「虚拟公司 v1」

roles/架构师.md
  → 架构师岗 RACI：对「所承担项目」的领域架构负 A；与系统工程师边界…
  → 不出现具体 OR 列表

data/projects/vcompany-v1/project-norms.json（新建）
  → projectId、当前门径 TR1、OR 真源 tr1-or-list.json、架构交付件路径、成本帽…
  → 陈方柱在本项目的编制：arch · 签批 SR

PROMPT_WO-DESIGN-TR1-架构师.md
  → spawnHeader + 引用 L1/L2/L3 + 本票 DoD
  → 只写 TR1 架构设计这一票的执行步骤
```

**陈方柱参与新项目 `foo-v2` 时**：

| 文件 | 是否更换 |
|------|----------|
| `data/chenfangzhu/AGENTS.md` | **不换** |
| `docs/04-ops/roles/架构师.md` | **不换** |
| `data/projects/foo-v2/project-norms.json` | **新建** |
| `data/projects/foo-v2/roster.json` | **登记** 陈方柱 = arch |
| `PROMPT_WO-DESIGN-TR1-架构师.md` | 可复用模版，spawn 时注入 `projectId=foo-v2` |

### 1.3 项目层真源（拟新增）

| 路径 | 内容 |
|------|------|
| `data/projects/<projectId>.json` | 已有：工单列表、ipdGraph、plan |
| `data/projects/<projectId>/project-norms.json` | **拟新增**：项目纪律、OR 引用、门径、交付件路径、四工具在本项目的用法约束 |
| `data/projects/<projectId>/roster.json` | **拟新增**：本项目 AG 编制（memberId + orgRole + 职责摘要） |
| `data/projects/<projectId>/memory.json` | **拟新增**：项目记忆（快照、决策、未闭环议题） |
| `docs/03-ipd/<项目>-*.md` | 项目交付件正文 |

### 1.4 四工具在四层中的分布

| 工具 | L1 身份 | L2 角色 | L3 项目 | L4 任务 |
|------|---------|---------|---------|---------|
| OpenSpec | 我会 propose/apply | 变更须 CCB/VP 的门禁 | 本项目 active specs 路径 | 本票是否触发 propose |
| Superpowers | 我惯用哪些 skill | 岗位强制 skill（如 TDD） | 本项目 verify 层级 | 本票逐步 skill 调用 |
| gstack | 我授权哪些命令 | 岗位推荐命令 | 本项目 gate 命令 | 本票逐步命令 |
| IPD | 我理解七段式 | TR 签批职权 | 本项目门径/OR 真源 | 本票交付件章节 DoD |

### 1.5 业界设计规范 CHECKLIST（L2 真源）

**不假设 AG 默认掌握** SOLID、4+1、ATAM、架构模式、SRE 质量战术等。

| 制品 | 路径 |
|------|------|
| 机读清单 | `data/arch-standards/design-checklist-v1.json` |
| 治理说明 | `docs/04-ops/架构与系统设计规范CHECKLIST_V1.md` |
| 交付件嵌入 | `交付件_架构设计说明书.md` **§3.4**（实例表） |

每条规范处置：

- **follow** — 遵守，填证据章节（§5.x / §8.x）
- **tailor** — 裁剪/定制，填理由
- **waive** — 本期不适用，填理由；`mandatory=true` 须评审人确认

**集成评审必查** G-CHK-01~05（见 CHECKLIST 文档 §5）。

### 1.6 引用方向（防混层）

```text
L4 任务 ──引用──► L3 项目 ──引用──► L2 角色 ──引用──► L1 身份
         禁止反向复制正文；只允许链接 + spawn 注入 projectId / promptRef
```

---

## 2. 三层记忆（运行时 / 证据）

规范（文档）≠ 记忆（运行态证据）。记忆有独立真源与 Owner。

```text
AG 记忆      长期 · 跨项目 · 个人风格与教训
项目记忆     中期 · 单项目 · 快照/决策/风险
任务记忆     短期 · 单工单 · inbox→outbox 生命周期
```

### 2.1 真源路径与 Owner

| 记忆层 | 真源路径 | 谁写 | 谁审 | 加载时机 |
|--------|----------|------|------|----------|
| **AG 记忆** | `data/<ag>/memory/`（`recent.md`、`lessons.jsonl`）<br>兼：`agentfuture/shared_rag/private/<姓名>/`（恢复用） | **AG 主笔**（outbox 沉淀、background review） | VP 抽检；禁止写项目机密到跨项目记忆 | 会话冷启动；deep_review 前 |
| **项目记忆** | `data/projects/<projectId>/memory.json`<br>兼：`data/scheduling-input.json` 内 `brief` / 项目快照 | **PO / PL** | VP | spawn 时注入 `projectContextRef`；唤醒文案【项目快照】 |
| **任务记忆** | `data/<ag>/inbox|processing|outbox|done/<taskId>.json`<br>兼：`data/work-orders/<WO>.json` | **系统**（bridge/ag_dispatch）+ AG 写 outbox | QA 过程审计 | 仅当前任务；完成后归档 done |

### 2.2 不是 AG 一人全管

| 记忆 | AG 自主权 | 说明 |
|------|-----------|------|
| AG 记忆 | 高 | 个人教训、评审风格；**不得**擅自改项目基线 |
| 项目记忆 | 低（建议权） | 架构结论进 **交付件 + project memory**，由 PO 记入 `memory.json` |
| 任务记忆 | 中 | AG 写 outbox；**状态机**（inbox→done）由 bridge 管，AG 不可手改 WO 状态 |

### 2.3 spawn 注入顺序（派发纪律）

```text
1. 读 L1 AGENTS.md（身份）
2. 注入 L3 projectContext（project-norms + project memory 摘要）
3. 注入 L4 PROMPT（promptRef + spawnHeader）
4. 按需查 L2 roles/*.md（越权/签批时）
5. 按需加载 AG 记忆（recent.md 前 N 行）
```

`ag_dispatch` / bridge wake 的 `extra` 字段应含：

```json
{
  "projectId": "vcompany-v1",
  "projectNormsRef": "data/projects/vcompany-v1/project-norms.json",
  "projectMemoryRef": "data/projects/vcompany-v1/memory.json",
  "promptRef": "docs/templates/PROMPT_WO-DESIGN-TR1-架构师.md",
  "baselineId": "wo-design-tr1"
}
```

---

## 3. 对 BON 合并稿的修正清单

合并正式文件前，必须按本稿修正：

1. **AGENTS-BON-***：删除所有 `vcompany` / `vcompany-v1` / 「全项目领域架构」→ 改为「架构师」通用能力表述  
2. **roles/架构师-BON-***：「全项目」改为「所承担项目」；RACI 不变  
3. **新增 L3**：为 `vcompany-v1` 起草 `project-norms.json` + `roster.json`（不把 VC 写进陈方柱身份）  
4. **PROMPT-BON-***：`项目` 段落迁到 L3 引用；任务层只保留本票 DoD  
5. **记忆**：在团队规范看板增加「记忆三层」索引；各 AG 目录补 `memory/README.md` 说明纪律  

---

## 4. 与现有资产对齐

| 已有 | 对应层 |
|------|--------|
| `data/chenfangzhu/AGENTS.md` | L1（待按本稿重写） |
| `docs/04-ops/roles/架构师.md` | L2 |
| `data/projects/vcompany-v1.json` | L3 部分（缺 norms/roster/memory） |
| `docs/templates/PROMPT_WO-*` | L4 |
| `data/scheduling-input.json` | 项目记忆（运行态快照） |
| `agentfuture/shared_rag/private/陈方柱/` | AG 记忆（恢复） |

---

*待总裁确认后：更新 BON 合并稿 → 替换正式四文件 → 注册 spec-run 混层检查*
