> 📦 **已归档 · OpenClaw 期（2026 H1）文档**：本文件已从原路径移入历史归档，只作历史查阅，不构成现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# OpenClaw Harness 文件 · 与 vcompany 四层规范对照 · V1

> **问题**：除 `docs/templates/*.md` 外，还有 `SOUL.md`、`IDENTITY.md`、`MEMORY.md` 等一整套 —— 各是什么？和 `AGENTS.md`、角色 MD 是否重复？  
> **结论**：Harness 文件 = **运行时冷启动注入**（OpenClaw/Gemini 会话壳）；四层规范 = **可验收编制真源**（vcompany 仓）。**允许并存，禁止混用 SoT。**

---

## 1. 两套体系一览

```text
┌──────────────────────────────────────────────────────────────┐
│  A. vcompany 四层规范（编制 · 可评审 · Git 真源）              │
│  L1 身份  data/<ag>/AGENTS.md | GEMINI.md                     │
│  L2 角色  docs/04-ops/roles/<岗>.md                           │
│  L3 项目  data/projects/<id>/project-norms.json               │
│  L4 任务  docs/templates/PROMPT_WO-*.md                       │
│  记忆     data/<ag>/memory/ · projects/.../memory.json        │
│  交付件   docs/03-ipd/* · docs/templates/交付件_*             │
└──────────────────────────────────────────────────────────────┘
                              │
                    指针 / 摘要同步（非反向真源）
                              ▼
┌──────────────────────────────────────────────────────────────┐
│  B. OpenClaw Harness（会话 bootstrap · 易失通道友好）          │
│  AGENTS.md SOUL.md IDENTITY.md USER.md MEMORY.md            │
│  TOOLS.md HEARTBEAT.md BOOTSTRAP.md memory/YYYY-MM-DD.md     │
└──────────────────────────────────────────────────────────────┘
```

---

## 2. Harness 文件逐项定位

| Harness 文件 | OpenClaw 用途 | vcompany 对应 | 是否重复 | 纪律 |
|--------------|---------------|---------------|----------|------|
| **AGENTS.md** | 工作区操作规则、记忆纪律、standing orders | **L1** `data/<ag>/AGENTS.md` | **高** — 内容应一致或以 vcompany 为母本 | 真源在 vcompany；OpenClaw workspace 只放 **摘要+链接**，不长篇复制 L2/L3 |
| **SOUL.md** | 语气、人格、立场（voice） | **无正式层** | 低 — 公司编制不要求 | 可选；**不得**写 OR/分层/交付路径 |
| **IDENTITY.md** | 名字、头像、emoji、creature | L1 文档信息表 · roster 显示名 | 中 — 展示元数据 | 机读真源：`team-members.json` + roster |
| **USER.md** | 人类用户是谁、偏好 | 总裁/VP 上下文（非 AG） | 低 | 仅主会话；不进子 agent |
| **MEMORY.md** | 长期记忆（主会话） | **AG 记忆** `data/<ag>/memory/` + `shared_rag/.../MEMORY.md` 镜像 | **高** — 最易双写 | 可写摘要；**交付件/OR 只能引用 vcompany 路径** |
| **memory/YYYY-MM-DD.md** | 日记忆流水 | `data/<ag>/memory/` 或 agentfuture 日记忆 | 中 | 流水可镜像；任务结论必须 **outbox** |
| **TOOLS.md** | 工具/MCP 说明 | L1 AGENTS 工具段 · L4 PROMPT 步骤 | 中 | 工具清单以 PROMPT+角色为准 |
| **HEARTBEAT.md** | OpenClaw **定时自检**提示词 | **≠** heartbeat-wo 特性！ | 易混淆 | 特性设计见 `docs/03-ipd/heartbeat-wo-特性设计_V1.md` |
| **BOOTSTRAP.md** | 首次启动引导 | 无 | 无 | 首次用后删除；一次性 |

---

## 3. 本仓库实际落点（防放错）

| 主体 | Harness / 身份 | 真源路径 |
|------|----------------|----------|
| 陈方柱 | Cursor 桥 | `vcompany/data/chenfangzhu/AGENTS.md` |
| 陈方思 | Cursor 桥 | `vcompany/data/chenfangsi/AGENTS.md` |
| 陈方无 | Gemini 扩展 | `vcompany/data/chenfangwu/GEMINI.md`（**等同 L1**，非 OpenClaw 全套） |
| 陈小二 | OpenClaw main | OpenClaw agent workspace + **任务真源** `vcompany/data/scheduling-input.json` |
| 陈小五 VP | Cursor | `agentfuture/` 根目录 OpenClaw 模版 + `恢复记忆_陈小五.md` |
| 恢复镜像 | RAG | `agentfuture/shared_rag/private/<姓名>/MEMORY.md` — **仅恢复，非 SoT** |

机读：`data/ag-workspace-registry.json` · 说明：`AG工作区与记忆落盘规范_V1.md`

---

## 4. 与「四层规范」是否重复？

| 若把 Harness 当 SoT | 后果 |
|---------------------|------|
| 在 SOUL.md 写架构分层 | 评审找不到；与 L2/L3 冲突 |
| 在 MEMORY.md 写 OR 清单 | 与 `tr1-or-list.json` 分叉 |
| OpenClaw AGENTS.md 与 vcompany AGENTS.md 各改各的 | 同人不同人格/纪律 |
| IDE 聊天里写完不 outbox | 任务记忆丢失 |

**正确关系**：

1. **编制、交付、评审** → 只认 vcompany 四层 + `docs/03-ipd/`  
2. **Harness** → 冷启动时 **注入指针**：「读 `data/chenfangzhu/AGENTS.md`」「本票 PROMPT `PROMPT_WO-DESIGN-TR1-架构师.md`」  
3. **MEMORY / shared_rag** → 个人教训、会话恢复；引用交付件用 **路径**，不粘贴全文  

---

## 5. 推荐收敛（M0）

| 动作 | 说明 |
|------|------|
| 每个 AG **一份** L1 母本 | `vcompany/data/<ag>/AGENTS.md` 或 `GEMINI.md` |
| OpenClaw workspace **不**维护第二套岗位规范 | 从母本同步 2KB 摘要 |
| 删除或空置重复 Harness | `SOUL.md` 可保留极简；`IDENTITY` 与 roster 对齐 |
| spawn 必带 `promptRef` + `projectNormsRef` | L4+L3 注入，不靠 MEMORY 回忆项目名 |
| `HEARTBEAT.md` 改名或加注 | 避免与「打卡工单化特性」混淆 |

---

## 6. 快速对照表（给总裁）

| 你想管什么 | 看哪里 | 别看哪里 |
|------------|--------|----------|
| 岗位职权 | `roles/*.md` | SOUL.md |
| 我是谁（AG 能力） | `data/<ag>/AGENTS.md` | OpenClaw 会话历史 |
| 项目 OR/交付件路径 | `project-norms.json` | MEMORY.md |
| 这张工单怎么写 | `PROMPT_WO-*.md` | TOOLS.md 长篇 |
| TR1 架构分层 | `L1-L5运行时分层词典_V1.md` | Harness 任意文件 |
| 系统/架构设计分工 | `系统设计与架构设计分工_V1.md` | 聊天里口头约定 |

---

*2026-06-11 · OpenClaw 参考：bootstrap 注入 AGENTS/SOUL/IDENTITY/USER/MEMORY/TOOLS/HEARTBEAT*
