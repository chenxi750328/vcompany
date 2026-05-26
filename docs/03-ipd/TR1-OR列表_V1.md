# TR1 · OR 列表（虚拟公司 v1）· V1

> **机读**：[`data/tr1-or-list.json`](../../data/tr1-or-list.json)  
> **规范**：《集成研发规范》§9 TR1 准入 — OR 已录入看板  
> **说明**：本表为 **vcompany 项目 OR**，与 Workflow 仓 `/api/ors` **无关**。

---

## 1. 总览

| OR ID | 标题 | 优先级 | 阶段 | TR1 状态 | 负责人 |
|-------|------|--------|------|----------|--------|
| **OR-VC-001** | 虚拟公司 v1 组织与 IPD 样板建仓 | P0 | 概念→M0 | 评审中 | 陈小五-VP |
| **OR-TB-001** | 团建 TB-001：23 AG benchmark + 评分 | P0 | M0 | 评审中 | 陈小二 PO |
| **OR-GOV-001** | PO Hub 编排与 spawn 纪律 | P0 | M0 | 评审中 | 陈小二 |
| **OR-DFX-001** | M0 可靠性/重试/TOKEN 可观测 | P0 | M0 | 评审中 | 陈小五-VP |
| **OR-MKT-001** | 市场洞察（TB-001 交付步） | P1 | M0 | 评审中 | 陈方无 gemini |
| **OR-CAP-001** | AG 能力 L0→L1 认证（团建副产品） | P1 | M0 | 评审中 | 陈小五-VP |
| **OR-EVOL-001** | AG 能力自我演进（技能/性能/成本） | P0 | M0→M2 | 评审中 | 陈小五-VP |
| **OR-SPEC-001** | 规范 spec-run（**OR-EVOL 子项** · 演进执行臂） | P0 | TR1 设计 M1 实现 | 评审中 | 陈小五-VP |

---

## 2. OR 明细

### OR-VC-001 · 虚拟公司 v1

| 项 | 内容 |
|----|------|
| **来源** | 总裁战略：组织 IPD 样板 + OpenClaw 23 AG |
| **In** | `vcompany` 仓、章程、市场、看板、IPD 文档、团建 | 
| **Out** | Workflow 引擎、业务 OR 队列、AG 横向互聊 |
| **验收** | DCP1 Go 纪要；TR1 VP 签字；仓库可 CI |
| **orAnchor** | `docs/00-charter/公司章程_V0.md` |

### OR-TB-001 · 团建

| 项 | 内容 |
|----|------|
| **来源** | OR-VC-001 分解 |
| **验收** | 23/23 看板终态；meanScore≥70；cost≤cap；VP-TB-001 |
| **orAnchor** | `docs/03-ipd/TB-001-charter.md`、`data/tb-001-benchmark.json` |
| **前置** | **TR1 Go** 后方可 spawn |

### OR-DFX-001 · 可靠性

| 项 | 内容 |
|----|------|
| **来源** | 总裁 F6；TR1 必过 |
| **验收** | E1–E5 策略文档化；roster 字段齐；失败 attempt `billable=false` |
| **orAnchor** | `docs/03-ipd/TB-001-可靠性异常与重试_V1.md` |

### OR-GOV-001 · PO Hub

| 项 | 内容 |
|----|------|
| **验收** | PO 分批 spawn；无 AG 横向；`.pm-response` 纪律（OpenClaw 运行时） |
| **orAnchor** | `docs/03-ipd/TB-001-团建执行流与IPD映射_V1.md` |

### OR-MKT-001 · 市场洞察

| 项 | 内容 |
|----|------|
| **验收** | `docs/01-market/tb-001-insight.md` ≥3 条含 URL |
| **备注** | Windows 本机 Gemini；E4 环境失败走 skip/人工 |

### OR-CAP-001 · 能力认证

| 项 | 内容 |
|----|------|
| **验收** | ≥21 人 score≥60；能力矩阵更新 |
| **orAnchor** | `docs/02-org/AG能力等级认证说明_V1.md` |

### OR-EVOL-001 · 能力自我演进

| 项 | 内容 |
|----|------|
| **来源** | 总裁架构目标 2026-05-26 |
| **子 OR** | **OR-SPEC-001**（spec-run 规范执行臂） |
| **验收** | L5 闭环文档化；`evolution-proposal` schema；团建后 ≥1 批 VP 批演进提案（可手填） |
| **orAnchor** | `docs/05-arch/AG能力自我演进架构_V1.md` |

### OR-SPEC-001 · 规范注册与执行（演进子项）

| 项 | 内容 |
|----|------|
| **父 OR** | **OR-EVOL-001**（能力自我演进） |
| **来源** | 总裁：规范发布后自动化执行 + 派 AG 落地；**亦属演进提升** |
| **验收** | `spec-registry.json`；`spec-run plan/publish`；设计文档定稿；PASS 数据可进 EvolutionProposal |
| **orAnchor** | `docs/03-ipd/TR1-规范注册与执行落地_V1.md` |

---

## 3. 看板对应

| 系统 | 路径 |
|------|------|
| 团建 roster | `dashboard/tb-001-roster.json` |
| Benchmark | `data/tb-001-benchmark.json` |
| TR1 OR 机读 | `data/tr1-or-list.json` |

---

## 4. 修订

- `20260526` V1：TR1 准入补齐
