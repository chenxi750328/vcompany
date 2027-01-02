> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 编制 · 四层对照、BON 差异与缺口 · V1

> **看板**：[团队规范](http://127.0.0.1:18766/dashboard/team-standards.html) · [BON 评审](http://127.0.0.1:18766/dashboard/bon-role-doc-review.html)  
> **机读**：`data/ag-identity-registry.json` · `data/bon-role-doc-review-registry.json`

---

## 1. 四层 + 三层记忆 · 去哪找

| 层 | 回答什么 | 真源路径 | 看板入口 |
|----|----------|----------|----------|
| **L1 身份** | **编制基线实例**（非母版） | `data/<ag>/AGENTS.md` · 规范见 `L1_AGENTS编制规范_V1.md` | 团队看板 · L1 实例登记 |
| **L2 角色** | 组织职权、RACI、CHECKLIST | `docs/04-ops/roles/<岗>.md` | 团队看板 · 岗位宪章列 |
| **L3 项目** | 本项目 OR、门径、交付件、**编制** | `data/projects/vcompany-v1/` | 团队看板 · L3 区 |
| **L4 任务** | **PROMPT 编制基线**（派发真源） | `PROMPT_WO-*` + `ag-task-prompts-v1.json` | 见 `编制基线与交付件模版区分_V1.md` |
| M1 AG记忆 | 个人教训 | `data/<ag>/memory/` | registry |
| M2 项目记忆 | 项目快照 | `data/projects/.../memory.json` | L3 |
| M3 任务记忆 | inbox/outbox/done | `data/<ag>/inbox|...` | bridge |

### L3 文件（vcompany-v1）

| 文件 | 内容 |
|------|------|
| `data/projects/vcompany-v1/project-norms.json` | 门径、交付件路径、CHECKLIST 节、分层词典引用 |
| `data/projects/vcompany-v1/roster.json` | **谁在本项目**任什么职（陈方柱=arch，不写进 AGENTS） |
| `data/projects/vcompany-v1/memory.json` | 项目级决策、openIssues 摘要 |

---

## 2. 为何 L1 正式稿和 BON 差这么大？

| 维度 | 正式 `AGENTS.md`（现状） | BON-2 稿 | 总裁裁定 |
|------|-------------------------|----------|----------|
| 篇幅重心 | **小脑/SOP/队列**（运行时） | **五项能力+四工具+输出格式**（身份） | **都要**，但分节：§2–§5 能力，§6 基础设施 |
| 项目绑定 | 部分写「vcompany 架构岗」 | 错写「全项目 vcompany」在 L1 | **项目进 L3 roster**，L1 只写岗位能力 |
| L2 关系 | 未显式指针 roles | 显式「越权才读 roles」 | L1 头部链到 L2 |
| 合并状态 | 仅 3～4 份 L1 | 陈方柱三份 BON | **待总裁批**后合并；模版已出 `L1_AGENTS身份模版.md` |

**小脑去哪了？** → **L1 §6 运行时基础设施**，不放进 L2 岗位宪章（L2 写「用 IDE 桥」即可，不写 router 命令）。

---

## 3. L1 缺口（23 AG）

机读：`data/ag-identity-registry.json`

| 状态 | 含义 |
|------|------|
| `complete` | 符合 L1 模版（能力+小脑） |
| `runtime_only` | 仅有小脑/SOP，缺 BON 能力节 |
| `missing` | 无 AGENTS/GEMINI |
| `bon_draft` | 仅有 BON 稿未合并 |

**2026-06-11**：仅陈方柱/陈方思/陈正裘等少数有 L1；**多数 AG 缺 L1** — 团队 MD 优化待办项。

---

## 4. 交付件模版缺口（已补 / 待补）

| 岗位 | 模版 | 状态 |
|------|------|------|
| 开发 | `交付件_开发设计说明书.md` | **2026-06-11 新建** |
| 开发 | `交付件_开发完成记录.md` | 已有 |
| 测试 | `交付件_测试方案.md` · `交付件_测试用例.md` | **2026-06-11 新建** |
| 测试 | `交付件_测试报告.md` | 已有（执行后摘要） |

---

## 5. 合并 BON → 正式 · 建议顺序（等总裁拍板）

1. 陈方柱 `AGENTS.md` ← BON-2 能力节 + 现有 §6 小脑（**删除** L1 内 projectId）
2. `roles/架构师.md` ← BON-2 charter（「所承担项目」）
3. 其余 AG 按 `L1_AGENTS身份模版.md` 批量起草
4. **不**在未批前删 BON 稿

---

*2026-06-11 · 全量基线索引见 `data/ag-baseline-registry.json` · 团队看板 `#full-baseline-index`*
