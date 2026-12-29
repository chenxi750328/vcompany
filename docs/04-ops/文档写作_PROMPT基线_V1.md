> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# 文档写作 PROMPT 基线 V1

> **已并入团队规范体系** — 主入口：[团队规范看板](http://127.0.0.1:18766/dashboard/team-standards.html) · [`AG岗位任务与PROMPT规范_V1`](AG岗位任务与PROMPT规范_V1.md)  
> **机读 PROMPT 全目录**：`data/prompt-baseline/ag-task-prompts-v1.json`（本文档级条目见 `wo-req-tr1` / `wo-design-tr1`）  
> **交付件模版**：`docs/templates/交付件_*.md` · `docs/templates/工单_*.md`

## 原则（禁止再瞎搞）

| 规则 | 说明 |
|------|------|
| **先模版后动笔** | 必须按 `交付件_*` 章节顺序写满，不得「补丁式填空」 |
| **禁止预填分层** | PROMPT 不得塞现成 L1–L5 让 AG 照抄；须从 OR/FT + 需求分析推导 |
| **角色不混** | 架构师 = 全项目领域架构（4+1）；系统工程师 = 需求分析 + AR 组件边界，不是「替架构师写 L1 触发层补丁」 |
| **签批分离** | 正文写完后 **另任务** 出 outbox PASS/FAIL；不得在同一 PROMPT 里「写完并自签 PASS」 |
| **派发真源** | PM/`ag_dispatch` 只许引用本基线 `promptRef`，不得临时拼 prompt |

## PROMPT 清单（供你评审）

| ID | 角色 | 工单 kind | 模版 PROMPT | 交付件 |
|----|------|-----------|-------------|--------|
| `doc-write-design-tr1` | 陈方柱 · 架构师 | `design` | [PROMPT_WO-DESIGN-TR1-架构师.md](../templates/PROMPT_WO-DESIGN-TR1-架构师.md) | `docs/03-ipd/VC-V1-架构设计.md` |
| `doc-write-req-tr1` | 陈方思 · 系统工程师 | `req` | [PROMPT_WO-REQ-TR1-系统工程师.md](../templates/PROMPT_WO-REQ-TR1-系统工程师.md) | `docs/03-ipd/VC-V1-需求分析和系统设计.md` |
| `doc-write-runtime-appendix` | 陈方柱 · 架构师 | `design`（附录） | [PROMPT_WO-DESIGN-运行时附录-架构师.md](../templates/PROMPT_WO-DESIGN-运行时附录-架构师.md) | `docs/03-ipd/TR1-领域架构与运行时_V1.md` |

## 验收（VP/PM 机读）

- [ ] 交付件章节与 `交付件_*` 模版 **一一对应**（不可跳过 §1 简介 / §4 用例）
- [ ] 文档信息表：作者写 **职务**，不写「SR 视角」等 IPD 缩写糊弄
- [ ] 统一分层词典见 `VC-V1-架构设计.md` §3.1（L1–L5 仅此一套；**触发面**单独 §5.5）
- [ ] OR→FT→架构元素追溯表 ≥ 本 TR 全部 P0 OR
- [ ] 旧集成评审意见已归档至 `data/reviews/archive/*-pre-rewrite*.json`

## 禁用 PROMPT 模式（历史教训）

以下写法 **不得再出现**（2026-06-10 `arch-design-update` 类任务）：

```
❌ 「补 §2.1 L1 触发层、§2.2 调度器 AR、§9 陈方柱签字」
❌ PROMPT 内嵌现成 L1=health-steward / L2=issue_flow 分层表
❌ 「SR 视角 PASS」与正文撰写同一任务
❌ 从 scripts/ 目录反推架构、跳过商业目标与用例
```

## 修订

| 日期 | 说明 |
|------|------|
| 2026-06-11 | V1 基线化；架构/需求交付件预重写；评审意见归档 |
