# AG 能力自我演进 · 架构目标 · V1

> **总裁架构目标（2026-05-26）**：AG 的能力能够 **自我演进**，包括 **技能（Skill）**、**性能（Performance）**、**成本（Cost）**。  
> **TR1 冻结**：目标、闭环、接口；**M0** 半自动；**M1+** 策略化。  
> **配套**：[AG能力分类与认证规划](../02-org/AG能力分类与认证规划_V1.md) · [AG能力评价维度](../02-org/AG能力评价维度_V1.md) · [DFX与TOKEN接口解耦](DFX与TOKEN接口解耦_V1.md) · [编排演进与复用分析](编排演进与复用分析_V1.md)

---

## 1. 架构目标（一句话）

在 **可观测、可衡量、有人类门禁** 的前提下，让组织能根据任务结果 **持续更新** 每个 AG 的 **技能等级、执行性能画像、成本路由策略**，使下一次派活 **更匹配、更快、更省**。

**规范执行（spec-run）** 是演进体系的 **执行臂**：把分散在多文件的规范 **发布 → 派 AG 落地 → 脚本验收**，其 PASS/FAIL 与 TOKEN 数据 **反哺** 三维演进（总裁认定：亦属 AG 自我演进提升的一部分）。

**不是**：无验收的「自治进化」、手改 roster 冒充升级、绑定 Workflow engine。

---

## 2. 三维演进

| 维度 | 演进什么 | 输入信号 | 输出动作 | M0 | M1+ |
|------|----------|----------|----------|-----|-----|
| **技能 Skill** | CAP 词条、L0→L3、SKILL.md | benchmark Q、验收、认证波次 | 更新 `ag-capability-matrix`；补/修 SKILL | 团建后 VP 批矩阵 | 脚本建议 + VP 批 |
| **性能 Perf** | PERF-LAT、PERF-THR | `latencySec`、P95、tasks/h | 任务超时阈值；并行度；慢 AG 降优先级 | roster 字段 | Flow 路由权重 |
| **成本 Cost** | 通道/模型、单任务 ¥ | UsageEvent、`costCny`、cap 使用率 | 改 `channelTb001`；禁高成本路由；重试 billable | 纪律 E3 + 人工 | 策略表自动选 DeepSeek/Shell |

```text
         ┌─────────────────────────────────────────┐
         │  L5 能力演进（Capability Evolution）      │
         │  IEvolutionPolicy · 人类门禁（VP/总裁）   │
         └───────────────────┬─────────────────────┘
                             │ 读/写
         ┌───────────────────▼─────────────────────┐
         │  L4 DFX（UsageEvent、score、artifactOk）  │
         └───────────────────┬─────────────────────┘
                             │
         ┌───────────────────▼─────────────────────┐
         │  L1 域：matrix · catalog · roster · CAP   │
         └─────────────────────────────────────────┘
```

---

## 3. 闭环（Observe → Evaluate → Decide → Act）

| 阶段 | 做什么 | 真源 | 防 Workflow 覆辙 |
|------|--------|------|------------------|
| **Observe** | 采集 TOKEN、延迟、验收、纪律 | `usage-events/*.jsonl`、roster、`tb-001-summary.json` | 必须 `artifactOk` 才进技能/成本正向演进 |
| **Evaluate** | 六维 score、四维评价、🟢🟡🔴 匹配 | `ag-capability-gap.py`、评价维度 V1 | 无数据不升级 |
| **Decide** | 升级/降级/改路由/补训建议 | `EvolutionProposal`（JSON） | **VP 批** 或总裁例外；禁自动 L2+ |
| **Act** | 写 matrix、改 spawn 路由、SKILL 补丁 | matrix.json、spawn 策略、OpenClaw 配置 | 变更可审计、可回滚 |
| **Act′（规范臂）** | 按发布清单派 AG **落实规范** | `spec-run.py` → SPEC-RUN spawn | 见 §3.1 |

### 3.1 规范执行 = 演进的「落实与再观测」

| 项 | 说明 |
|----|------|
| **定位** | [TR1-规范注册与执行落地_V1](../03-ipd/TR1-规范注册与执行落地_V1.md) 是 L5 的 **子能力**，不是另一套无关 PM 工具 |
| **对 Skill** | 规范落地 spawn → 产出评审/补丁 → 作为 CAP 达标或补训证据 |
| **对 Perf/Cost** | SPEC-RUN 的 UsageEvent、verify 结果进入 Evaluate，影响路由与等级 |
| **闭环** | 规范修订 **publish** → **spec-run** → AG 落地 → PASS 后 matrix/路由才允许升级 |

```text
  SpecRelease ──► spec-run ──► AG 落地 ──► verify PASS
                                    │
                                    └──► 并入 Observe（score/事件）
                                              └──► Evaluate → EvolutionProposal
```

**OR 关系**：`OR-SPEC-001` 归 **`OR-EVOL-001`** 子项（非并列第二套目标）。

```text
  TB-001 / 日常任务
        │
        ▼
   UsageEvent + roster
        │
        ▼
   Evaluate (score, gap)
        │
        ▼
   EvolutionProposal ──► VP PASS? ──► Apply matrix / route / skill
        │                      │
        └──── FAIL ────────────┴──► 保持 L0 / 降权 / 纪律分 0
```

---

## 4. 技能演进（Skill）

| 项 | 规则 |
|----|------|
| **词条** | 8 域 32 CAP；主/次能力见 matrix |
| **等级** | L0 当前 → L1 团建（score≥60）→ L2/L3 按 Wave-2/3 |
| **SKILL 文件** | OpenClaw `skills/` 与 vcompany 能力说明 **对齐**；演进 = 修订 SKILL + 矩阵同步 |
| **触发** | benchmark PASS；或 VP 指定补训 micro-task |
| **禁止** | 无验收升 L2；无 CAP 对应乱标专家 |

---

## 5. 性能演进（Performance）

| 指标 | 演进策略 |
|------|----------|
| **PERF-LAT** | P95 超阈 → 降并发、缩短 prompt、换 Flash |
| **PERF-THR** | Wave-2 统计 tasks/h → PO 批 spawn 优先快 AG |
| **可靠性** | E1 重试过多 → 不升 perf 权重，先修环境 |

团建 M0：latency 写入 roster；M1：Flow Runner 按 matrix 中 `perfWeight` 排序（待 M1 字段）。

---

## 6. 成本演进（Cost）

| 项 | 规则 |
|----|------|
| **信号** | `billable` costCny、通道违规、cap 占比 |
| **动作** | 高成本 AG 任务改 DeepSeek；infra **仅 Shell**；失败 attempt 不计主 cap |
| **演进** | 连续 3 次任务 COST 维满分 → 可扩路由；违规 → **冻结**该 AG 高成本通道至 VP 解禁 |
| **与编排** | L3 Adapter 读 **路由策略表**（M1），非写死 spawn |

---

## 7. 接口（TR1 冻结 · M1 实现）

### 7.1 IEvolutionPolicy（逻辑）

```text
propose(evidence: EvolutionEvidence): EvolutionProposal[]
apply(proposalId, approver: vp|ceo): ApplyResult   // 仅审批后
rollback(proposalId): void
```

### 7.2 EvolutionEvidence（机读）

| 字段 | 来源 |
|------|------|
| `agentId` | roster / event |
| `taskId` | TB-001 / TR1-ARCH |
| `score`, `scoreParts` | tb-001-score |
| `skill` | Q、CAP 命中 |
| `perf` | latencySec, tasksPerHour |
| `cost` | costCny, channel, disciplineOk |

**Schema（TR1）**：`data/schemas/evolution-proposal-v1.schema.json`

### 7.3 与 PyTorch 类比（TR1 收口 · 概念移植，非移植代码库）

| PyTorch | 能力演进 |
|---------|----------|
| forward + tape | spawn/verify → UsageEvent、roster、`artifactOk` |
| loss | score 低、gap、超 cap、纪律违规 |
| gradient（方向） | `evolution-propose.py` 输出 `proposed` 提案 |
| optimizer.step | **仅** VP/总裁 `apply` 后改 matrix/路由 |
| learning rate | 每波只动一级（如 L0→L1）；CCB 改「网络结构」 |

**离散参数**（等级、agentId、通道）→ 更像 bandit/策略更新；PyTorch 作 **思维框架**，不作 runtime。

### 7.4 人类门禁

| 变更 | 审批 |
|------|------|
| L0→L1（团建） | VP-TB-001 批量规则（≥21 人 score≥60） |
| L1→L2、路由策略 | **VP 逐条或批** |
| L2→L3、新 CAP 词条 | **总裁或 VP+总裁** |
| 降权/纪律冻结 | VP 可立即 |

---

## 8. 与 M0 / M1 / M2 路线图

| 阶段 | 编排（见编排演进） | 能力演进 |
|------|-------------------|----------|
| **M0** | PO Hub | 团建 → 矩阵手更 + `ag-capability-gap.py`；提案 JSON 人工 |
| **M1** | Flow Runner | `propose` 脚本周更；VP 批 `apply`；路由表随 Cost/Perf |
| **M2** | 受控 Handoff | 按 BA 自动 **建议** 最优 AG；仍 VP 批 L2+ |

---

## 9. TR1 交付（本文档）

- [x] 架构目标三维定义  
- [x] L5 演进层与 DFX/L1 关系  
- [x] 闭环 + 人类门禁  
- [x] TR1：`scripts/evolution-propose.py`（**只 propose，不 apply**；团建后有 roster/score 再用）  
- [ ] matrix 增 `perfWeight`、`costTier`（可选字段，M1）

---

## 10. 相关 OR

| OR | 关系 |
|----|------|
| OR-EVOL-001 | 总目标：技能/性能/成本演进 |
| OR-SPEC-001 | **子项**：规范注册表 + spec-run（演进执行臂） |
| OR-CAP-001 | 团建 benchmark → 首波 L0→L1 数据 |
| OR-TB-001 | 首波 Observe 数据来源 |

## 11. 修订

- `20260526` V1：总裁增架构目标「AG 能力自我演进」  
- `20260526-2` 纳入 spec-run 规范执行作为演进子能力（总裁确认）  
- `20260526-3` §7.3 PyTorch 类比；`evolution-propose.py` TR1 dry-run
