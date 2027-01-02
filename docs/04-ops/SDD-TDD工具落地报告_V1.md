> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# SDD / TDD 工具落地报告 · vcompany V1

> **作者**：陈小五-VP · 2026-06-08  
> **背景**：陈小二整理 openspec / superworkers(Superpowers) / gst(gstack) 工具清单后，与总裁对齐如何在 VC 项目落地。  
> **结论前置**：这三类工具覆盖的不是单一层级，而是与 IPD 的 OR/Feature/SR/AR **多层验收体系**天然对应，需要分层使能，而非只在模块开发层接入。

---

## 1. 核心认知修正

### 1.1 过去的误区

之前的讨论把 OpenSpec 和 TDD 只放在"AR → 代码"这一层，这是不完整的。  
总裁的补充是正确的：**OR / Feature / SR / AR 每一层都有自己的验收目标、验收方式和验收角度**，工具也需要分层映射。

### 1.2 多层验收体系

```
需求层级          验收目标                验收角度
─────────────────────────────────────────────────────────
OR / Feature  →  用户/业务目标达成？    → 用户验收测试 (UAT)
SR            →  系统行为满足规格？     → 系统测试 / 版本测试
AR            →  模块接口满足分配？     → 集成测试
代码实现       →  函数/类行为正确？      → 单元测试
```

TDD 的"测试"不是只有单元测试，而是从下到上四层都要覆盖：

| TDD 层 | 测试类型 | 谁写 | 何时 |
|--------|----------|------|------|
| 代码层 | 单元测试 | AG 开发者 | 写代码前 |
| AR 层 | 组件/接口集成测试 | AG + 系统工程师 | AR 实现前 |
| SR 层 | 系统/版本测试 | QA AG | PDCP 后 |
| OR 层 | UAT / 用户场景验收 | PO + 总裁 | TR3 前 |

---

## 2. 工具本质（不绕弯）

### 2.1 OpenSpec

**技术实质**：
- **CLI**（`npx @fission-ai/openspec`）：创建目录结构、校验 spec 格式，不生成代码
- **Markdown 模板**：proposal / design / tasks / delta-specs，有固定章节格式
- **Cursor slash 命令**：`/opsx:propose` 等，本质是给 AI 的提示词，指导 AI 填模板

**它给你的**：一套在版本控制里追踪"变更意图 → 实施证据"的文件约定。

**它不给你的**：不自动跑测试、不生成业务代码、不替代 OR/SR 文档。

### 2.2 Superpowers

**技术实质**：**100% Markdown 提示词文件**，无可执行代码，无 CLI，无自动化钩子。

它的价值是**经过大量项目验证的、有效的 AI 提示词模板集合**，覆盖多个层级：

| Superpowers Skill | 对应测试层 | 对应 IPD |
|-------------------|-----------|---------|
| `test-driven-development` | 单元测试 (RED-GREEN-REFACTOR) | AR 层实现 |
| `subagent-driven-development` | 集成测试（子代理分工验证） | SR 层 |
| `executing-plans` | 系统级计划执行与验证 | Feature/SR 层 |
| `verification-before-completion` | 版本/发布前全量验证 | TR3 / 版本测试 |
| `requesting-code-review` | AR 代码评审 | PDCP 代码审查 |

**它不是一层，是纵向贯穿多层的提示词体系。**

### 2.3 gstack（gst）

**技术实质**：大部分是 Markdown slash 命令（提示词），**`/qa` 命令有真实浏览器自动化**（Playwright）。

| gstack 命令 | 对应 IPD 层 | 技术手段 |
|------------|------------|---------|
| `/spec` | OR → SR：模糊需求变精确规格 | 提示词 |
| `/autoplan` | SR：多角色评审链 | 提示词（CEO/设计/工程三视角） |
| `/plan-eng-review` | SR/AR：工程评审 | 提示词 |
| `/qa` | Feature/版本测试：真浏览器点击 | **Playwright 自动化** |
| `/ship` | TR3/发布前：coverage + checklist | 提示词 |

---

## 3. 分层落地方案（vcompany）

### 3.1 整体架构

```
IPD 层级          工具组合                        vcompany 资产
───────────────────────────────────────────────────────────────
OR / Feature    openspec /spec + gstack /autoplan   tr1-or-list.json
                                                    OpenSpec proposal.md
                                                    (OR 验收场景写入 specs/or/)

SR              gstack /plan-eng-review             TR1-领域架构与运行时_V1.md
                Superpowers executing-plans         OpenSpec specs/system/
                                                    (SR 验收写入 delta specs)

AR              Superpowers subagent-driven-dev     OpenSpec specs/modules/
                Superpowers test-driven-dev         (AR 接口约定写入 specs)

代码实现         Superpowers test-driven-dev         单元测试文件
                Superpowers verification-before-completion  
                gstack /qa (Web UI 模块)
```

### 3.2 OpenSpec 在各层的使用方式

**OR 层**（需求变更触发）
```
触发：新 OR 或 OR 变更
动作：/opsx:propose "OR-XXX 标题"
产物：openspec/changes/or-xxx/
  proposal.md  ← OR 的"为什么"和用户验收场景
  specs/or/    ← OR 验收 spec（Given/When/Then 格式）
  tasks.md     ← 拆解到 SR/AR 的子任务链
回写：tr1-or-list.json 的 evidencePaths 字段
```

**SR 层**（架构决策触发）
```
触发：架构评审决定后
动作：/opsx:propose "sr-xxx 系统行为约定"
产物：openspec/changes/sr-xxx/
  design.md   ← 系统架构方案
  specs/system/ ← SR 验收（接口约定、集成约定）
  tasks.md    ← 拆解到各 AR
```

**AR / 代码层**（开发任务触发）
```
触发：AG 接到开发任务
动作：/opsx:apply（按 tasks.md 逐项实施）
纪律：Superpowers TDD（先测试后代码）
验证：/opsx:validate 格式 + 测试全绿
归档：/opsx:archive → delta 合并进 specs/
```

### 3.3 TDD 在各层的落地

**代码层（单元测试）**
> 在 AGENTS.md / spawn prompt 加：

```
编码纪律（Superpowers TDD）：
1. 先写失败的单元测试（描述函数/方法预期行为）
2. 写最少代码让测试通过
3. 整理代码
禁止无测试直接提交。
```

**AR 层（集成测试）**
> 在任务 prompt 加：

```
加载 Superpowers subagent-driven-development：
- 先定义模块间接口 spec（AR 验收基准）
- 子代理各自实现，集成后跑接口测试
- 测试全绿才标记 AR 完成
```

**SR 层（系统/版本测试）**
> PDCP 后在 PO spawn 里加：

```
加载 Superpowers verification-before-completion：
- 对照 SR 验收场景逐项核验
- 跑系统级冒烟（dashboard、文件桥端到端）
- 输出版本测试报告
```

**OR / Feature 层（UAT）**
> TR3 前，总裁/PO 手工走验收场景 + 可用 gstack `/qa` 做 Web UI 自动验收：

```bash
# 对总裁台 Web UI 做 UAT
# gstack 已安装后，在 Cursor 里：
/qa 验证总裁台 http://127.0.0.1:18766 的 bridge_inbox 功能
```

---

## 4. 现有 VC 资产与工具的关系（无需重写）

| 现有资产 | 层级 | 工具角色 |
|---------|------|---------|
| `docs/03-ipd/TR1-OR列表_V1.md` | OR | OpenSpec proposal.md 引用它，不替代 |
| `data/tr1-or-list.json` | OR | 新增 `evidencePaths` 字段链到 change-id |
| `docs/03-ipd/TR1-领域架构与运行时_V1.md` | SR | OpenSpec specs/system/ 与其对齐，是更细粒度的补充 |
| `data/micro-flow-catalog.json` | AR | OpenSpec tasks.md 按微流程触发 |
| `data/chenfangzhu/AGENTS.md` | 代码层 | 加入 TDD 纪律段落即可 |

---

## 5. 立即可做（不挡 TR1）

### 优先级 P0 — 今天

**给三个 AG 的 AGENTS.md 补 TDD 纪律**（陈方柱 / 陈方思 / 编码类任务 AG）：

```markdown
## 编码纪律（多层 TDD）
- **单元层**：先写失败测试，再写实现，再重构
- **集成层**：先定义接口契约（写入 openspec/specs/），再集成实现
- **验证层**：提交前用 Superpowers verification-before-completion 核验
禁止无测试层级对应的测试直接提交。
```

### 优先级 P1 — PDCP 前

- 为每个进入实施的 OR 创建 OpenSpec change（`/opsx:propose "OR-XXX"`）
- OR 的验收场景写入 `openspec/changes/<id>/specs/or/` 的 Given/When/Then 格式
- `tr1-or-list.json` 每条 OR 加 `"openspecChangeId"` 字段

### 优先级 P2 — M0 后

- 安装 gstack（`hermes skills install garrytan/gstack`）
- 总裁台 UI 用 `/qa` 做 Feature 层 UAT 自动化
- 建立 `openspec/specs/system/` 作为 SR 基线

---

## 6. 工具价值总结

| 工具 | 不是 | 是 |
|------|------|----|
| OpenSpec | OR/SR 文档替代品 | 跨层变更追踪系统（OR→SR→AR→代码的意图+证据链） |
| Superpowers | 单一层的 TDD | 纵向贯穿 4 层的测试纪律提示词体系 |
| gstack | 代码工具 | 多角色评审链 + Web UAT 自动化（`/qa`） |

**核心价值**：三类工具加在一起，补的是"从 OR 到代码，每一层的意图和验收证据都有版本控制追踪"。VC 现有 IPD 文档体系是需求层，这些工具是执行层的补充，二者上下对齐，不存在替代关系。
