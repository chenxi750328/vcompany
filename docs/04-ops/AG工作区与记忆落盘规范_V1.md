> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 工作区与记忆落盘规范 · V1

> **机读真源**：`data/ag-workspace-registry.json`  
> **看板**：http://127.0.0.1:18766/dashboard/team-standards.html  
> **问题**：工作目录散落在 OpenClaw / Cursor / VS Code Gemini / shared_rag — 如何不乱放？

---

## 1. 一条铁律

**凡可验收的交付、任务状态、项目记忆，真源只在 `vcompany` 仓。**

IDE 插件目录、OpenClaw workspace、Windows 桥接目录 = **运行时壳**；可以缓存、可以恢复会话，**不能**成为唯一 SoT。

---

## 2. 三层记忆 × 落盘位置（复习）

| 记忆层 | 真源路径 | Owner | 禁止 |
|--------|----------|-------|------|
| **任务记忆** | `data/<ag>/inbox|processing|outbox|done/` | bridge/ag_dispatch | 只在聊天里汇报不写 outbox |
| **AG 记忆** | `data/<ag>/memory/` + 可选 `shared_rag/private/<姓名>/` 镜像 | AG 主笔 | 项目 OR/交付件只放 RAG |
| **项目记忆** | `data/projects/<id>/memory.json` | PO/PL | 写进个人 AGENTS.md |

---

## 3. 各通道放什么

### 3.1 Cursor IDE 桥（陈方柱 / 陈方思）

| 放 vcompany | 放 IDE/Cursor 本地 |
|-------------|-------------------|
| `data/chenfangzhu/AGENTS.md` 身份 | `.cursor/rules` 仅 **指针**，不重复长篇规范 |
| `data/chenfangzhu/inbox|outbox` 任务 | 会话上下文（易失） |
| `docs/03-ipd/*` 交付件 | — |
| `cx-vp-chenfangzhu.code-workspace` 多根指向 vcompany | — |

唤醒：`AGENT_LOOP_WAKE_<ag>` 或 `.bridge-wake.json` → 读 **inbox/processing**，写 **outbox**。

### 3.2 Gemini VS Code（陈方无）

| 放 vcompany（WSL） | 放 Windows/扩展侧 |
|-------------------|------------------|
| `data/chenfangwu/GEMINI.md` 身份+SOP | Gemini 聊天历史（易失） |
| `data/chenfangwu/inbox|outbox` 真源 | pywinauto 仅 **投递** `/process-inbox` |
| 交付洞察 Markdown | — |

Windows 桥 `vcompany-bridge` **同步 outbox 回 WSL 真源**，不得在 Windows 单独维护一份「最终稿」。

### 3.3 OpenClaw CLI（陈小二 / 多数 AG）

| 放 vcompany | 放 OpenClaw |
|-------------|-------------|
| `scheduling-input.json`、工单 JSON | agent workspace 会话 |
| `ag_dispatch` 队列 | skills 可挂指针到 `vcompany/skills/` |
| 评审/编排结论写 data/ | 禁止 OR 清单只存在于 gateway 内存 |

### 3.4 VP / 总裁（人类 + Cursor）

| 放 agentfuture | 放 vcompany |
|----------------|-------------|
| `恢复记忆_陈小五.md`、日记忆流水 | 工单、评审、TR 交付件、注册表 |
| `shared_rag/private/陈小五` 恢复镜像 | **所有 AG 任务真源** |

---

## 4. 一致性保证（M0 已做 / 待加强）

| 机制 | 作用 |
|------|------|
| `ag-workspace-registry.json` | 每 AG 一行：identity / taskRoot / memory / workspace |
| `ag_dispatch` + `bridge_enqueue` | 任务只进注册表内的 `taskRoot` |
| `team-channel-health` | 巡检 inbox 滞留、通道可达 |
| `vp-doc-consistency-check` | 改代码提醒同步文档 |
| **待做** | spawn 时校验 `taskRoot` 与 registry 一致；outbox schema gate |

---

## 5. 派发检查清单（PO/VP）

1. 任务 JSON 是否写入 `data/<memberId>/inbox/`（或 ag_dispatch 等价）？  
2. `promptRef` 是否指向 `vcompany/docs/templates/`？  
3. 交付件路径是否在 `docs/03-ipd/` 或注册表约定处？  
4. 有无把交付只写在 IDE 聊天 / OpenClaw 会话而未 outbox？

---

*2026-06-11 · 总裁：防放错目录 · 与四层规范+三层记忆对齐*
