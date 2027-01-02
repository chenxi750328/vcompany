> 📦 **已归档 · OpenClaw 期（2026 H1）文档**：本文件已从原路径移入历史归档，只作历史查阅，不构成现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# vcompany 与 OpenClaw · 分工（V1 实现方案）

> **一句话**：**vcompany 仓 = 公司宪法与产品真源**；**OpenClaw = v1 运行时**（派人、会话、网关、脑干小脑），**不是**业务 Workflow 仓库。

---

## 1. 两层结构

```text
┌─────────────────────────────────────┐
│  vcompany/（Git 真源）               │
│  章程 · 市场分析 · IPD · 看板设计    │
│  团建 Charter · 验收标准 · CI       │
└──────────────┬──────────────────────┘
               │ 发布 / 同步
               ▼
┌─────────────────────────────────────┐
│  OpenClaw（运行时 v1）               │
│  gateway · agents.list · spawn      │
│  main=陈小二 PM+PO · 23 AG 团建      │
│  脑干/小脑 → 唤醒 VP（Cursor）        │
└─────────────────────────────────────┘
```

| 层 | 放什么 | 不放什么 |
|----|--------|----------|
| **vcompany** | 文档、脚本、看板 HTML、TB-001 设计 | workflow-engine 业务 OR |
| **OpenClaw** | 执行团建编排、AG 会话、飞书/网关 | 公司战略正文（抄一份链接即可） |

**Workflow 老仓/引擎**：停项期 **不碰**；与 vcompany v1 **解耦**。

---

## 2. 「陈小二在 OpenClaw 发团建 Charter」是什么意思？

**不是**随口在聊天窗打一段话。

**标准动作（推荐）**：

| 步 | 谁 | 做什么 |
|----|-----|--------|
| 1 | 陈小五-VP | 在 **vcompany** 写好 `docs/03-ipd/TB-001-charter.md`，VP 签字 + 总裁 Go |
| 2 | 系统/PM | 把 Charter **同步到运行时收件箱**：`/root/.openclaw/workspace/vcompany-inbox/TB-001-charter.md` |
| 3 | 陈小二 **main** | 读收件箱文件 → 按 Charter **spawn 23 AG**（微任务清单）→ 更新看板数据 |
| 4 | 陈小五-VP | 只读验收看板 + TOKEN → **VP-TB-001** |

可选：main 会话再发一条 **短令**「执行 `vcompany-inbox/TB-001-charter.md`」，**真源仍是文件**。

**Charter = 产品发布物**；**OpenClaw = 执行引擎**。与「在 Workflow 里跑 OR」无关。

---

## 3. 总裁 / VP / PM+PO 在运行时里的位置

| 身份 | OpenClaw | Cursor |
|------|----------|--------|
| **陈菩提** 总裁 | 不注册为 AG | 批日计划、参加 PDCP/TR1 |
| **陈小五** VP | 无 agentId（文档身份） | **大脑**：建仓、验收、脑干唤醒后执行 |
| **陈小二** PM+PO | **main** · DeepSeek V4 Pro | 可被 @，但团建主编排在 OpenClaw |

---

## 4. 修订

- `20260526` V1 回应总裁：OpenClaw = vcompany 第一版实现运行时  
