# AG 能力评价维度 · V1

> **与能力分类的关系**：`CAP-*` 词条描述 **专业技能**；本文定义 **如何打分/认证** 的横切维度。  
> **团建**：`TB-001-benchmark与评分_V1.md` 六维权重 · `data/tb-001-benchmark.json`  
> **修订**：2026-05-26 总裁：补 **执行性能**（延迟、吞吐）

---

## 1. 四维评价（横切）

| 维度 ID | 名称 | 测什么 | 主要指标 | 数据来源 |
|---------|------|--------|----------|----------|
| **SKILL** | 专业技能 | 任务是否做对、达标 | 质量分 Q、CAP 词条 | benchmark 验收、人工 |
| **COST** | 成本 | 钱与通道是否合规 | `costCny`、Sonnet 滥用 | roster、TOKEN 审计 |
| **PERF-LAT** | 完成延迟 | 多快交付 | `latencySec`、P95 | spawn→🟢 时间戳 |
| **PERF-THR** | 吞吐率 | 单位时间能做多少 | `tasksPerHour` | 团建窗口内完成数 |

**专业技能（SKILL）** = `docs/02-org/AG能力分类与认证规划_V1.md` 中 **8 域 32 词条**（`GOV`/`MKT`/…），不是第六个重复域。

---

## 2. 执行性能 · 定义

### 2.1 完成延迟（PERF-LAT）

| 项 | 定义 |
|----|------|
| **latencySec** | `doneAt - spawnAt`（秒），团建微任务 |
| **分级（微任务）** | ≤300s → 100 分；≤600s → 80；≤1200s → 60；&gt;1200s → 40 |
| **P95** | 同一 AG 连续 5 次任务的后 5% 延迟（Wave-2 起统计） |

**例外**：陈正秋 Shell 探针目标 ≤120s；陈方无 Gemini 市场步（3 条洞察）≤1800s。

### 2.2 吞吐率（PERF-THR）

| 项 | 定义 |
|----|------|
| **tasksPerHour** | 团建窗口内 **有效 🟢 微任务数** / 窗口小时数 |
| **分级（TB-001）** | ≥2/h → 100；≥1/h → 80；≥0.5/h → 60；&lt;0.5/h → 40 |
| **并发** | Wave-2 起记录 `maxConcurrent`（PO 编排） |

TB-001 每人 **1 个** benchmark → 吞吐 mainly 用于 **多轮 spawn** 或 **Wave-2**；单机单任务时 THR 默认 80 分（完成即达标）。

---

## 3. 团建六维评分（0–100）

| 代号 | 维度 | 权重 | 说明 |
|------|------|------|------|
| D | 交付 | 25% | 看板 🟢、路径有物 |
| Q | 质量/技能 | 25% | SKILL / acceptance |
| C | 成本 | 10% | ≤¥2/人、通道纪律 |
| S | 纪律 | 10% | 路由、Shell-only |
| **L** | **延迟** | **15%** | PERF-LAT |
| **T** | **吞吐** | **15%** | PERF-THR |

```text
score = 0.25×D + 0.25×Q + 0.10×C + 0.10×S + 0.15×L + 0.15×T
```

roster 字段：

```json
"scoreParts": {
  "delivery": 90, "quality": 85, "cost": 100, "discipline": 100,
  "latency": 80, "throughput": 80
},
"spawnAt": "2026-05-26T14:00:00+08:00",
"doneAt": "2026-05-26T14:04:30+08:00",
"latencySec": 270
```

---

## 4. 与能力等级（L0–L3）

| 等级 | SKILL | COST | PERF |
|------|-------|------|------|
| L1 | benchmark Q≥60 | C≥60 | L≥50 且 T≥50 |
| L2 | Q≥75 | 7 日 cap 合规 | P95 延迟达域内目标 |
| L3 | 生产门禁 | 自动熔断 | SLA 写入 spawn 路由 |

---

## 5. 业务匹配分析

`ag-capability-matrix.json` 增加可选字段（逐步填）：

- `requiredLatencyP95Sec`  
- `requiredThroughputPerHour`  

匹配时：专业技能看 `CAP` + `currentLevel`；性能看 `latencySec` / `tasksPerHour` 是否满足 BA。

---

## 6. 修订

- `20260526` V1：SKILL / COST / PERF-LAT / PERF-THR + 团建六维
