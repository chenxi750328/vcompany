> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# TB-001 团建 · Benchmark 与评分 · V1

> **用途**：团建过程用 **统一基准任务** 测 AG 能力；结案输出 **可审计分数**。  
> **真源**：`data/tb-001-benchmark.json` · 分数写入 `dashboard/tb-001-roster.json`  
> **能力词条**：对齐 `data/ag-capability-catalog.json`（`CAP-*`）  
> **编制**：陈小五-VP · 2026-05-26

---

## 1. 原则

| 原则 | 说明 |
|------|------|
| **一 AG 一基准** | 每人 1 个 `benchmarkId`，对应编制 **主能力** `CAP-*` |
| **可复现** | PO 派发同一 prompt 模板；VP 用脚本 + 人工抽检 |
| **与认证挂钩** | Benchmark **≥60 分** → 主能力可升 **L1**；**≥80** → 建议进 Wave-2 |
| **成本计入** | 单 AG `costCny` ≤ ¥2（高成本通道另计 Sonnet 日限） |

---

## 2. 评分维度（单人 0–100 · 六维）

横切定义见 [`AG能力评价维度_V1.md`](../02-org/AG能力评价维度_V1.md)。

| 维度 | 权重 | 满分条件 |
|------|------|----------|
| **D 交付** | 25% | 看板 🟢 + 约定路径有文件/日志摘录 |
| **Q 质量/技能** | 25% | 通过 `acceptance`（**SKILL**） |
| **C 成本** | 10% | `costCny` ≤ 单 AG 上限且无通道违规 |
| **S 纪律** | 10% | 路由/Shell-only/Gemini 分工符合编制 |
| **L 延迟** | 15% | `latencySec` 见评价维度分级（**PERF-LAT**） |
| **T 吞吐** | 15% | `tasksPerHour` 或单任务完成即 80 分（**PERF-THR**） |

**计算公式**：

```text
score = 0.25×D + 0.25×Q + 0.10×C + 0.10×S + 0.15×L + 0.15×T
```

PO 填 roster 时记录 `spawnAt`、`doneAt`（或由 spawn 日志自动写 `latencySec`）。

| 等级 | 分数 | 团建结论 |
|------|------|----------|
| A | 90–100 | 优秀，优先 Wave-2 |
| B | 75–89 | 合格 |
| C | 60–74 | 勉强 L1 |
| D | 40–59 | 🔴 需重跑或降级通道 |
| F | &lt;40 | 未通过，不升 L1 |

---

## 3. 团队总分（结案）

| 指标 | 公式 |
|------|------|
| **参与率** | 🟢 人数 / 23 |
| **均分** | 23 人 `score` 算术平均 |
| **加权均分** | 主能力 P0 域 AG 权重 ×2（见 benchmark JSON） |
| **纪律分** | 陈正秋零 Sonnet infra 违规 = 满分，否则团队 S 上限 80 |
| **成本分** | 累计 ≤¥50 满分；每超 ¥5 扣团队 5 分 |

**团建 PASS 门槛（VP 签字 VP-TB-001）**：

- 参与率 **≥ 95%**（允许 1 人 🔴 须书面原因）  
- 加权均分 **≥ 70**  
- 累计 **billable** TOKEN **≤ ¥50**（失败重试见可靠性文档，预备池 ¥10）  
- 陈正秋 **无 Sonnet infra**  
- 陈方无市场步：**有交付**（Windows Gemini 或 API，见下）

---

## 4. 陈方无 / Gemini IDE（Windows vs WSL）

| 环境 | Sign in | TB-001 市场 benchmark |
|------|---------|------------------------|
| **Windows 本机 VS Code** | ✅ 总裁已确认可用 | **在此完成** `BM-MKT-01`，存 `docs/01-market/tb-001-insight.md` |
| **WSL Remote** | ❌ 浏览器可登、扩展换 token 失败 | **不要求** WSL Sign in；不阻塞团建 |

OpenClaw `gemini` AG 可并行做 API 短输出，**不替代** IDE 交付路径。

---

## 5. 执行流程

```text
TR1 Go → PO 读 tb-001-benchmark.json 派发
      → 各 AG 交付 + PO 填 roster（status, costCny, score*）
      → VP 跑 tb-001-score.sh 机读汇总
      → 写 data/tb-001-summary.json（含 teamScore）
      → VP-TB-001 签字
```

**命令**：

```bash
/home/cx/vcompany/scripts/tb-001-score.sh          # 从 roster 汇总
python3 /home/cx/vcompany/scripts/tb-001-benchmark-check.py --agent gemini  # 单 AG 验收
```

---

## 6. 自动检查（能机读则机读）

| benchmarkId | 检查 |
|-------------|------|
| BM-OPS-01 | 输出含 `exit 0` 或命令成功 |
| BM-MKT-01 | 文件 ≥3 条且含 `https://` |
| BM-ENG-01 | `git diff` 有 1 文件且非空 |
| BM-GOV-01 | 存在 `.pm-response` 或 roster 已更新 |
| 其他 | PO 人工勾选；**verifyTier=T3**（调度器不得自动 green） |

机读字段（TR1）：每条 benchmark 含 `verifyTier`（`T0` 脚本 / `T3` 人审）、`escalation`（`none` | `vp`）。

---

## 7. 修订

- `20260526` V1：benchmark + 四维评分 + 团队门槛
