# TR1 · Workflow 项目教训与反模式清单 · V1

> **总裁要求**：需求分析与架构设计 **要重视**，**不要重蹈 Workflow 覆辙**。  
> **来源**：`agentfuture/workflow/docs/LESSONS.md` #001–#005、`集成研发规范.md` §0、停项期 quality/inspection 误报教训。  
> **用法**：TR1 **必检**；陈小二共创、陈正孤评审时逐条勾；VP 签字前不得省略。  
> **与 vcompany 关系**：**借鉴流程与教训**，**不** 绑定 Workflow 代码/OR 队列（见 [项目边界](../00-charter/项目边界与无关项_V1.md)）。

---

## 1. Workflow 覆辙 · 摘要（为何 TR1 必须加重）

| # | 教训 | Workflow 发生了什么 | vcompany 若重蹈 |
|---|------|---------------------|-----------------|
| **W1** | 方案缺 **数据流** | 各 stage 不传上游产出，评审 AG 无契约可审（LESSONS #001） | PO spawn 23 人各写各的，benchmark 无法验收 |
| **W2** | 需求/验收 **不可衡量** | 「完成即可」、口头 PASS | 团建 cap 烧光无交付物 |
| **W3** | TR **过轻 / 未召集** | 标「已通过团队评审」但 TR1 轻、TR2 无运维（#004） | 未立项先写码、PDCP 无成本依据 |
| **W4** | **伪造验收** | 手改 Redis `completed`、derivedFeatureIds 空仍绿（#004） | roster 改状态无 artifact |
| **W5** | **巡检误报** | inspection 乐观、quality-auditor 与事实冲突 | 总裁误判「全链路恢复」 |
| **W6** | 实现绕过设计 | 实现时发现缺 context 不反馈评审（#001） | Adapter 未实现仍报 TR1 过 |
| **W7** | 测试/自测盲区 | 模板内嵌 JS 语法错，未浏览器冒烟（#002） | dashboard 脚本无 smoke |
| **W8** | 范围蔓延 | OR 队列、bridge、engine 与「组织建仓」缠在一起 | 团建目标变成恢复业务 OR |

---

## 2. TR1 必做（对照 Workflow §0 交付件）

| Workflow §0 阶段 | vcompany TR1 落地 | 文档 |
|------------------|---------------------|------|
| 需求分析 | OR 列表 + **可衡量** R-xx + 失败标准 | [TR1-需求分析_V1](TR1-需求分析_V1.md) |
| 架构/方案 | **4+1 精简** + **端到端数据流** + Adapter 契约 | [TR1-领域架构与运行时_V1](TR1-领域架构与运行时_V1.md) |
| 方案评审 | 陈正孤抽检 + **本清单**全勾 + VP 签字 | 本文 §3 |
| 数据流（#001 补丁） | PO→Adapter→AG→**artifact 路径**→roster→DFX | 架构 §「数据流」 |
| 不做的 | Workflow engine / OR 队列 / bridge | [项目边界](../00-charter/项目边界与无关项_V1.md) |

---

## 3. TR1 评审勾选表（VP 签字前 · 缺一 No-Go）

### 3.1 需求分析

- [ ] 每条 OR 有 **orAnchor** 与 **acceptance[]**（可脚本或文件验）
- [ ] 每条 R-xx 有 **失败标准**（反例），非仅「完成即可」
- [ ] In/Out 与 CDCP 一致；**无**「恢复 Workflow OR」表述
- [ ] 陈小二已 **会签**需求章（编排、spawn 纪律、PO 职责）

### 3.2 架构设计

- [ ] **逻辑视图**：L1–L4 分层无异议
- [ ] **进程视图**：spawn 异步 + Adapter sync；yield/终态规则写明
- [ ] **数据流图**：至少 1 张「从 PO 发起到 artifact 落盘到 roster/DFX」**逐步**说明（防 W1）
- [ ] **接口契约**：`runtime-invoke-v1.schema.json`、`usage-event-v1.schema.json` 与架构一致
- [ ] **跨步传递**：上一步产出路径 = 下一步输入（TB-001 同 benchmarkId **固定路径**，防 W3 式「摘标题」）
- [ ] **可靠性**：E1–E5 在数据流上有挂载点（重试写哪、billable 写哪）

### 3.3 流程与验收（防 Workflow #004/#005）

- [ ] TR1 **不** 宣称团建完成；**不** spawn 23 人（待 PDCP）
- [ ] 验收证据类型已定义：**文件 + JSON + UsageEvent**，禁止仅 Redis/口头
- [ ] VP 验收规则：与 Workflow 切割 — **vcompany 只看本仓路径与脚本**，不看 `/api/ors`
- [ ] 巡检：团建期用 `org-health.sh` + `tb-001-benchmark-check.py`，**不** 引用 inspection 乐观句

### 3.4 资源（总裁 2026-05-26）

- [ ] TR1-Claude ≤¥50 **仅** 需求/架构/评审，有 `taskId=TR1-ARCH` 记账约定
- [ ] 团建 cap ¥50 **未** 在 TR1 阶段动用

---

## 4. 反模式 · 禁止清单（写进 PO/VP 纪律）

| 禁止 | 正确做法 |
|------|----------|
| 无数据流直接 spawn | 先 TR1 数据流 + 固定 artifact 路径 |
| 无 artifact 改 roster 为 green | `artifactOk` + 脚本 PASS |
| 抄 Workflow OR/bridge 进 vcompany In | 仅 TB-001 OR |
| TR1 未过报「全链路恢复」 | 仅报 TR1 文档状态 + 证据路径 |
| 实现时发现缺设计只绕开不返工 | 开 LESSONS 条目，TR1 **修改后再审** |
| 用 inspection 代替 quality/本仓脚本 | 以 `tb-001-benchmark-check.py` 为准 |

---

## 5. 修订

- `20260526` V1：总裁「勿蹈 Workflow 覆辙」；TR1 强制清单
