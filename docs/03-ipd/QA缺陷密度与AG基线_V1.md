# QA 缺陷密度与 AG 基线 · V1

> **总裁口径（2026-05-29）**  
> 1. **不允许不一致**；**只允许未交付**——已交付版本是架构设计的**子集**，且子集内必须一致。  
> 2. **QA 从 TR1 开始**：文档、代码均须评审；缺陷密度须定目标；AG 缺陷基线暂无则**观测期建立**。  
> 3. **谁干 QA**：见 [`QA组织与职责_RACI_V1.md`](QA组织与职责_RACI_V1.md)。

**机读**：[`data/qa-defect-baseline.json`](../../data/qa-defect-baseline.json) · [`data/delivery-scope-v1.json`](../../data/delivery-scope-v1.json) · 缺陷登记 `python3 scripts/qa-defect-log.py`

---

## 1. 交付一致性（≠ 全量实现）

| 状态 | 含义 | 与架构关系 | 门禁 |
|------|------|------------|------|
| **delivered** | 已纳入当前构建/发布/文档承诺 | 必须是架构的**子集**且**一致** | `qa-delivery-scope-check.py` **BLOCK** |
| **undelivered** | 计划内尚未交付（TR2/TR3/C20…） | 允许与全量愿景有差距 | 须在 `delivery-scope-v1.json` **登记**，禁 silent drift |
| **held** | 显式裁剪/延期（`held_until` + `ipdGateIds`） | 与 CCB/PDCP 一致 | `spec-verify-held-gates.py` |

**禁止**：已标 `delivered` 的组件/接口/脚本与架构 md、schema、registry **矛盾**（例如文档写同步 invoke、代码只有异步且无 Adapter 登记为 undelivered）。

**允许**：架构描述 L3 Adapter，交付范围标 `undelivered` → L3 gate 对**未交付项**不报 FAIL，报 **未交付（登记 OK）**；一旦改为 `delivered` 则全量 L3 + 实现检查 BLOCK。

---

## 2. QA 从 TR1 起做什么

| 活动 | 起点 | 执行 | 证据 |
|------|------|------|------|
| **文档评审** | TR1 准入材料齐套后 | 架构/需求/检查单：VP 组织，`claude-agent` 同行评审 | 评审记录 + 缺陷 id |
| **契约/代码评审** | TR1 地基 scripts + schema 冻结前 | `claude-agent`（arch_review）；变更 PR 同行 | PR / `qa-defect-log` |
| **机读门禁** | TR1 地基合入起 | CI `qa-baseline-run --tier ci` | Actions + 看板 |
| **缺陷密度统计** | TR1 起观测 | `qa-defect-log.py` 汇总 | `data/qa-defect-log.jsonl` |
| **AG 基线标定** | **暂无历史** | TB-001 benchmark + 返工计数 | C10 GA 发布 `agAgentBaseline` v1 |

TR1 检查单必勾：[`TR1-检查单_草案.md`](TR1-检查单_草案.md) §「QA · TR1 起」。

---

## 3. 缺陷密度目标（建立期）

> **诚实**：AG 尚无历史缺陷密度统计；首版用 **观测 + 临时上限**，TB-001 后改为正式目标。

| 指标 id | 含义 | 单位 | TR1～PDCP | C10 GA 目标（草案） |  enforcement |
|---------|------|------|-----------|---------------------|--------------|
| `GATE-FAIL-MERGE` | 合入主干的 CI 失败 | 次 | **0** | **0** | BLOCK |
| `ARCH-INCONSISTENCY` | **已交付**与架构不一致 | 次 | **0** | **0** | BLOCK |
| `DOC-REVIEW-FINDING` | 文档评审未关闭项 | 条/文档 | 观测 ≤3（临时） | ≤2 | TR1 签字前 VP 清零 P0 |
| `CODE-REVIEW-FINDING` | 代码评审未关闭项 | 条/KLOC | 观测 ≤2.0（临时） | ≤1.0 | 合入前 CR 清零 P0 |
| `AG-TASK-REWORK` | AG 任务返工 | 次/100 任务 | 观测 | 首版基线后定 | benchmark 关联 |

**AG 缺陷基线（按 agent）**：`data/qa-defect-baseline.json` → `agAgentBaseline.agents` 在 **C10 团建评分汇总后**写入，字段示例：

```json
"chenfangse": {
  "tasksScored": 12,
  "reworkRate": 0.08,
  "defectsPerTask": 0.25,
  "calibratedAt": "2026-07-01"
}
```

校准步骤见 §4。

---

## 4. AG 基线建立路线（没有就慢慢建）

```text
TR1（现在）
  → qa-defect-log 记文档/gate/评审缺陷（不分 agent 也可）
  → 不伪造「行业基线」数字
TB-001 团建
  → 每条 benchmark 关联 defectIds、是否返工
  → PO 收束 tb-001-summary.json
C10 GA
  → VP 发布 agAgentBaseline v1（按 agentId × 主责 cap）
  → PDCP 裁剪表可引用正式 targetMax
```

**禁止**：在无数据时写死「AG 缺陷率 1%」并当 PASS 依据。

---

## 5. 与看板 / 门禁的关系

- 例行状态：[`dashboard/qa-routines.html`](../../dashboard/qa-routines.html)
- 交付范围：`delivery-scope-v1.json` + `qa-delivery-scope-check.py`
- 架构 L0–L3：仅对 **delivered** 范围执行严格一致；**undelivered** 走登记而非 FAIL

---

## 6. 修订

| 日期 | 说明 |
|------|------|
| 20260529 | 首版：总裁三条口径落盘 |
