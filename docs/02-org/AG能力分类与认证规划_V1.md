> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 能力分类与认证规划 · V1

> **用途**：分析 **AG 能力 ↔ 公司业务** 匹配度；排期 **认证计划**（非仅 L0/L1 标签）。  
> **真源**：能力词条 `data/ag-capability-catalog.json` · 匹配矩阵 `data/ag-capability-matrix.json`  
> **等级定义**：见 [`AG能力等级认证说明_V1.md`](AG能力等级认证说明_V1.md)  
> **评价维度**（技能/成本/延迟/吞吐）：见 [`AG能力评价维度_V1.md`](AG能力评价维度_V1.md)  
> **自我演进**（总裁架构目标）：见 [`AG能力自我演进架构_V1`](../05-arch/AG能力自我演进架构_V1.md)  
> **编制**：陈小五-VP · 2026-05-26

---

## 1. 两套概念（勿混）

| 概念 | 符号 | 含义 | 例子 |
|------|------|------|------|
| **能力分类** | `CAP-*-*` | 能做什么（职能域 + 词条） | `ENG-01` 代码补丁 |
| **能力等级** | `L0`–`L3` | 做到什么深度（认证结果） | TB-001 后 `L1` |
| **业务活动** | `BA-*` | 公司要交付什么 | `BA-03` 团建 TB-001 |
| **匹配度** | 🟢🟡🔴 | 当前等级是否满足业务要求 | L0 vs 需要 L2 → 🔴 |
| **评价维度** | SKILL / COST / PERF | 横切打分，见评价维度文档 | 延迟、吞吐 |

**分析公式**：

1. 对每个 `(BA, CAP)`，比较 `requiredLevel` 与 `currentLevel` → 技能缺口。  
2. 对每个 `(BA, AG)`，比较 `latencySec`、`tasksPerHour` 与 BA 性能基线 → 执行性能缺口。

---

## 2. 能力分类体系（8 域 · 32 词条）

### 2.1 域总览

| 域 ID | 名称 | 公司业务关联 | v1 优先级 |
|-------|------|--------------|-----------|
| **GOV** | 治理与编排 | IPD、spawn、成本 cap | P0 |
| **MKT** | 市场与对外 | PDCP 材料、竞品、文案 | P0 |
| **PRD** | 产品与规划 | 需求、PL、约束 | P0 |
| **ARCH** | 架构与设计 | TR1 包、跨项评审 | P1 |
| **ENG** | 工程交付 | 文档仓、补丁、看板字段 | P0 |
| **QA** | 质量与合规 | 审批、测试、风险 | P0 |
| **OPS** | 运维与巡检 | Shell 探针、30min 巡检 | P0 |
| **DATA** | 数据与类脑 | 指标、Tiger、类脑 M0 | P1（类脑 M2） |

### 2.2 词条清单（CAP）

<details>
<summary>GOV 治理与编排</summary>

| 词条 | 名称 | L1 验收要点 | L2 验收要点 |
|------|------|-------------|-------------|
| GOV-01 | 项目编排 | 1 次 spawn + `.pm-response` | 契约 JSON + 3 步闭环 |
| GOV-02 | 会议/CCB | 1 条站会/CCB 纪要 | 连续 4 周纪要归档 |
| GOV-03 | IPD 门禁 | 说出 PDCP/TR1 顺序 | 门禁脚本 PASS 摘录 |
| GOV-04 | 成本意识 | 声明 TOKEN cap | 日报告不超 cap |

</details>

<details>
<summary>MKT 市场与对外</summary>

| 词条 | 名称 | L1 | L2 |
|------|------|----|----|
| MKT-01 | 行业/竞品洞察 | 3 条含 **外部 URL** | 1 份可进 PDCP 的 § |
| MKT-02 | 需求条目 | 1 条 INVEST 风格 | 5 条 + 验收标准 |
| MKT-03 | 推广文案 | 1 句 | 1 篇短文案 A/B |
| MKT-04 | 范围/Charter | 1 段 In/Out | Charter 评审通过 |

</details>

<details>
<summary>PRD 产品与规划</summary>

| 词条 | 名称 | L1 | L2 |
|------|------|----|----|
| PRD-01 | 需求分解 | 1 条用户故事 | 史诗→故事树 |
| PRD-02 | PL/里程碑 | 1 行里程碑 | 甘特级 3 里程碑 |
| PRD-03 | 系统约束/NFR | 1 条约束 | 约束表 5 条 |

</details>

<details>
<summary>ARCH 架构与设计</summary>

| 词条 | 名称 | L1 | L2 |
|------|------|----|----|
| ARCH-01 | 架构草图 | 1 段文字 C4-L1 | 组件图 + 接口 |
| ARCH-02 | 跨项评审 | 1 条评审意见 | TR 评审记录 1 份 |

</details>

<details>
<summary>ENG 工程交付</summary>

| 词条 | 名称 | L1 | L2 |
|------|------|----|----|
| ENG-01 | 代码补丁 | 1 文件 diff | PR + CI green |
| ENG-02 | 构建/CI | 1 条检查项 | 改本仓 CI 1 处 |
| ENG-03 | 技术文档 | 1 段 Markdown | 1 篇完整 doc |
| ENG-04 | 看板/Workflow | 1 条字段建议 | JSON 字段 PR 合并 |

</details>

<details>
<summary>QA 质量与合规</summary>

| 词条 | 名称 | L1 | L2 |
|------|------|----|----|
| QA-01 | 测试用例 | 1 条 | vitest 1 个 green |
| QA-02 | QA 检查项 | 1 条清单项 | 检查单 10 项 |
| QA-03 | 审批门禁 | PASS/FAIL 1 句 | 10 次与路由一致 |
| QA-04 | 风险识别 | 1 条风险 | 风险登记 3 条 |

</details>

<details>
<summary>OPS 运维与巡检</summary>

| 词条 | 名称 | L1 | L2 |
|------|------|----|----|
| OPS-01 | Shell 探针 | 1 条命令输出 | 7 日无 Sonnet 滥用 |
| OPS-02 | 巡检脚本 | 1 次摘要 | 接入 30min cron |
| OPS-03 | Infra 变更 | **v1 禁止** | M2 起评估 |

</details>

<details>
<summary>DATA 数据与类脑</summary>

| 词条 | 名称 | L1 | L2 |
|------|------|----|----|
| DATA-01 | 指标定义 | 1 数字+说明 | 看板 3 指标 |
| DATA-02 | 数据探针 | 1 条探针结果 | 日报 7 日 |
| DATA-03 | 类脑 M0 | 1 条检查 | M1 硬件就绪后再认证 |

</details>

完整机读列表：`data/ag-capability-catalog.json`。

---

## 3. 公司业务活动（BA）与能力需求

vcompany **V0 章程** 范围内的业务活动：

| BA ID | 业务活动 | 主导部门 | 关键能力（须达到） | v1 要求等级 |
|-------|----------|----------|-------------------|-------------|
| BA-01 | PDCP 概念决策支撑 | 市场部 | MKT-01, MKT-04, GOV-03 | L1（材料）/ L2（定稿） |
| BA-02 | TR1 立项包 | 管理部+研发 | PRD-02, ARCH-01, QA-04, ARCH-02 | L1 / L2 |
| BA-03 | 团建 TB-001 全员微交付 | 全员 | 各人 **主能力** 词条 | **L1** |
| BA-04 | vcompany 仓文档与看板 | VP+PO | ENG-03, ENG-04, GOV-01 | L2（VP 人类 L3） |
| BA-05 | 质量/项目巡检 | 管理部 | OPS-02, QA-03 | L2 |
| BA-06 | TOKEN/成本红线 | 管理部 | GOV-04, DATA-01 | L1 / L2 |
| BA-07 | AG/设备/通道选型 | 市场部 | MKT-01, ARCH-02 | L2 |
| BA-08 | 团建样板代码 | 研发 | ENG-01, QA-01 | L1 / L2 |
| BA-09 | Workflow 字段建议（不改引擎） | 研发 | ENG-04 | L1 |
| BA-10 | 类脑/Tiger 远期 | 研发 | DATA-02, DATA-03 | **M1 Out** |

---

## 4. AG ↔ 能力映射（主/次）

| AG | 主能力（CAP） | 次能力 | v1 业务主绑 |
|----|---------------|--------|-------------|
| main 陈小二 | GOV-01, GOV-03 | GOV-02, GOV-04, MKT-04 | BA-03, BA-04, BA-06 |
| chenxiaoqi 陈小七 | GOV-02 | GOV-03 | BA-02, BA-05 |
| gemini 陈方无 | MKT-01 | MKT-04 | BA-01, BA-07 |
| chenfangduan 陈方端 | PRD-01, MKT-02 | PRD-03 | BA-01, BA-02 |
| chenfangxian 陈方弦 | ARCH-01 | ARCH-02 | BA-02, BA-07 |
| chenfangsi 陈方思 | PRD-03 | ARCH-01 | BA-02 |
| chenfangjin 陈方锦 | ARCH-02 | QA-03 | BA-02, BA-07 |
| chenfangzhu 陈方筑 | ENG-02 | ENG-01 | BA-08 |
| chenfangse 陈方瑟 | QA-02 | QA-01 | BA-05, BA-08 |
| claude-agent 陈正孤 | QA-03 | ARCH-02 | BA-05 |
| cursor-agent 陈正飞 | ENG-01 | ENG-02 | BA-08 |
| llama-agent 陈正齐 | QA-01 | ENG-01 | BA-08 |
| chenzhengluo 陈正落 | PRD-02 | GOV-01 | BA-02 |
| chenzhengshui 陈正水 | ENG-04 | GOV-01 | BA-09 |
| chenzhengxia 陈正霞 | QA-04 | QA-03 | BA-02, BA-05 |
| chenzhenggong 陈正共 | DATA-03 | ARCH-01 | BA-10 |
| chenzhengyu 陈正与 | DATA-02 | DATA-01 | BA-06, BA-10 |
| chenzhengchang 陈正长 | ENG-03 | MKT-03 | BA-04 |
| chenzhengtian 陈正天 | OPS-02 | OPS-01 | BA-05 |
| chenzhengyi 陈正一 | DATA-01 | GOV-04 | BA-06 |
| chenzhengqiu 陈正秋 | OPS-01 | OPS-02 | BA-05 |
| chenzhengqiu-flash | OPS-01 | — | BA-05 |
| qwen 陈正色 | MKT-03 | MKT-01 | BA-01 |

机读矩阵：`data/ag-capability-matrix.json`（含 `requiredForBa`、`currentLevel`、`match`）。

---

## 5. 匹配度分析（怎么用）

### 5.1 三色规则

| 标记 | 条件 | 动作 |
|------|------|------|
| 🟢 | `currentLevel` ≥ `requiredLevel` | 可承担该 BA 下该 CAP |
| 🟡 | 差 1 级（如要 L2 现 L1） | 列入 **下一认证波次** |
| 🔴 | 差 ≥1 级且为 **P0 BA** | 阻塞或改派 VP/人类 |

### 5.2 v1 基线缺口（2026-05-26 · 全员 L0）

| 业务 | P0 缺口摘要 | 负责认证波次 |
|------|-------------|--------------|
| BA-03 团建 | 23/23 主能力需 L1，现均 L0 | **Wave-1** |
| BA-04 文档仓 | ENG-03/04 需 L2；仅 VP 达标 | Wave-2 |
| BA-05 巡检 | OPS-02、QA-03 需 L2 | Wave-2 |
| BA-01 PDCP | MKT-01 需 L2 定稿；陈方无 L0 | Wave-1→2 |
| BA-08 代码 | ENG-01 需 L2；陈正飞 L0 | Wave-2 |
| BA-10 类脑 | 章程 **Out**；陈正共/与 🟡 维持 L0/L1 即可 | 不阻塞 v1 |

**结论（v1）**：当前 **匹配度整体 🔴** 属预期（未团建）；**Wave-1** 目标是把 BA-03 相关主能力拉到 **L1**，使「全编制可用」可验收。

### 5.3 分析命令

```bash
# 匹配度摘要（读 JSON，输出缺口计数）
python3 /home/cx/bin/ag-capability-gap.py

# 或只看矩阵
jq '.summary' /home/cx/vcompany/data/ag-capability-matrix.json
```

---

## 6. 认证计划（四波）

```text
Wave-0 基线 ──► Wave-1 团建 ──► Wave-2 主业 ──► Wave-3 生产
 (今日)          (TR1后)         (M1)            (M2+)
 分类+矩阵       L1 主能力       L2 关键路径      L3 流水线
 全员 L0         23/23           8～10 AG         3～5 AG
```

| 波次 | 时间（建议） | 对象 | 目标等级 | 验收 |
|------|--------------|------|----------|------|
| **Wave-0** | PDCP～TR1 前 | 分类+矩阵落盘 | 登记 L0 | 本文 + 2 个 JSON |
| **Wave-1** | TR1 后 TB-001 | **23 AG** 各自主能力 | **L1** | benchmark **score≥60** + roster 🟢 |
| **Wave-2** | M1（立项后 4～6 周） | 关键路径 8 AG（见下表） | **L2** | 分项证据目录 |
| **Wave-3** | M2+ | 生产三员 | **L3** | spawn 路由 + CI 审计 |

**Wave-2 关键路径 AG（与 P0 业务绑定）**

| AG | 目标 L2 词条 | 服务 BA |
|----|--------------|---------|
| main | GOV-01, GOV-04 | BA-04, BA-06 |
| gemini | MKT-01 | BA-01, BA-07 |
| cursor-agent | ENG-01 | BA-08 |
| claude-agent | QA-03 | BA-05 |
| chenzhengqiu | OPS-01 | BA-05 |
| chenzhengtian | OPS-02 | BA-05 |
| chenfangse | QA-02 | BA-08 |
| chenzhengshui | ENG-04 | BA-09 |

**Wave-3 生产认证（草案）**

| AG | L3 条件 |
|----|---------|
| cursor-agent | 合并进 `main` 的 PR ≥3，无 hook 失败 |
| claude-agent | TR 签字 20+ 次零误报 |
| chenzhengqiu | 30 日 infra 任务 100% Shell |

---

## 6.5 能力自我演进（总裁架构目标）

| 维度 | 认证（Wave） | 演进（持续） |
|------|--------------|--------------|
| **技能** | L0→L1→L2 波次 | CAP 矩阵、SKILL 补丁 |
| **性能** | 团建 L/T 维 | `perfWeight`、超时策略（M1） |
| **成本** | COST 维、纪律 | 通道路由、costTier（M1） |

闭环与门禁：[AG能力自我演进架构_V1](../05-arch/AG能力自我演进架构_V1.md) — **Observe→Evaluate→Decide→Act**，L2+ 与路由变更 **须 VP 批**。  
**规范执行臂**：`spec-run.py` + [TR1-规范注册与执行落地](../03-ipd/TR1-规范注册与执行落地_V1.md) — 把多文件规范 **落实为 AG 行为与验收数据**，反哺三维演进。

---

## 7. 治理

| 事项 | 负责人 |
|------|--------|
| 能力词条增删 | VP 提案 → 总裁批准 |
| Wave-1 执行与看板 | PM+PO 陈小二 |
| Wave-1 客观验收 | VP 陈小五 |
| 矩阵 JSON 更新 | PO 每团建步 `touch`；VP 日检 |

---

## 8. 相关文档

| 文档 | 关系 |
|------|------|
| `AG能力等级认证说明_V1.md` | L0–L3 定义 |
| `OpenClaw_AG全编制表.md` | 23 人名单 |
| `市场分析_V1.md` | 业务/通道选型 |
| `dashboard/tb-001-roster.json` | Wave-1 执行态 |
| `AG能力自我演进架构_V1.md` | 技能/性能/成本演进 |

## 9. 修订

- `20260526` V1 首版：8 域 32 词条 + BA 映射 + 四波认证  
- `20260526-2` §6.5 能力自我演进（总裁架构目标）
