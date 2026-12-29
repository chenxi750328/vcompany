> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# IPD 样板任务 · 团建（Team Building）· 全员版

> **目的**：用 **OpenClaw 全员 AG** 走通一轮 IPD，证明 **全团队可用**、编排可观测、成本可控。  
> **编排**：**陈小二（PM+PO）** 主 orchestrate；VP 验收；**不要求** workflow-engine。  
> **门禁**：**TR1 立项通过后** 方可执行（含代码改动）；**不在 TR1 前** spawn 或改实现。

## 任务属性

| 项 | 值 |
|----|-----|
| 任务 ID | `TB-001` |
| 名称 | 团建 |
| 参演 AG | **全部** — 见 `docs/02-org/OpenClaw_AG全编制表.md`（23 agentId） |
| TOKEN 总 cap | **≤ ¥50**（总裁已批）；单 AG 探针建议 **≤ ¥2**，高成本 AG **须 Shell/本地优先** |
| Gemini IDE | 陈方无（`gemini`）**必须**承担市场洞察步；$199/年 订阅计入编制 |
| 陈小二 | **PM + PO**；OpenClaw `main`；模型 **DeepSeek V4 Pro**（非 Flash） |

## 与「建仓」的边界

| 阶段 | 谁写 vcompany 仓 | 谁调 AG |
|------|------------------|---------|
| **建仓** | 陈小五-VP（Cursor solo） | **不 spawn** |
| **团建 TB-001** | 陈小五设计/验收 | **陈小二 PO 调度 OpenClaw 全员** |

## IPD 阶段（映射到 AG）

| 阶段 | 交付物 | 主责 AG | 参演 |
|------|--------|---------|------|
| DCP0 概念 | 本任务单 + 总裁 Go | VP + 总裁 | PO 陈小二 |
| 市场 | 洞察摘要 | **陈方无**（Gemini IDE） | 陈正色 |
| 需求 | 需求 1 条 | 陈方端 | 陈正落 |
| 架构/设计 | 设计 1 段 | 陈方弦、陈正长 | 陈正水 |
| 开发 | 1 个可合并补丁 | 陈正飞 | 陈方筑 |
| 评审 | 审批 1 句 | 陈正孤 | 陈方锦 |
| 测试/QA | 用例 + QA 项 | 陈正齐、陈方瑟 | — |
| 运维/巡检 | infra 探针 | **陈正秋（仅 Shell）** | 陈正天 |
| 数据/PL | 指标/里程碑 | 陈正一、各 PL | 霞/共/与 |
| 管理 | 编排看板更新 | **陈小二 main** | 陈小七 |
| 结案 | `TB-001-结案.md` | VP | **VP-TB-001** |

## 看板（每人一行）

- agentId、江湖名、微任务、状态 🟢🟡🔴、本 AG ¥、累计 ¥、问题/风险  

## 出口（全员）

- [ ] **23/23** AG 在看板有终态（允许 🔴，但须登记原因）  
- [ ] 累计 TOKEN **≤ ¥50** 或总裁书面扩 cap  
- [ ] 陈正秋 **无 Sonnet infra** 违规  
- [ ] Gemini IDE 市场步有交付路径  
- [ ] VP 签字 **VP-TB-001**  

## 团建涉及的代码（TR1 上批准，通过后实施）

| 类型 | 路径 | 谁 |
|------|------|-----|
| 看板数据 | `dashboard/tb-001-roster.json` | VP/PO |
| 巡检 | `scripts/org-health.sh` | VP |
| 团建汇总 | `scripts/tb-001-status.sh` | VP |
| 运行时 | `vcompany-inbox/TB-001-charter.md` + PO spawn | 陈小二 |
| 可选代码补丁 | vcompany 仓内极小 diff | 陈正飞（微任务） |

## 修订

- `20260526` 全员团建；陈小二 PM+PO · DeepSeek V4 Pro  
- `20260526` 顺序纠正：团建 **在 TR1 之后**（总裁指正）  

