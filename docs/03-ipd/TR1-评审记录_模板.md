# TR1 评审记录 · 虚拟公司 v1

> **填完后**归档为 `TR1-评审记录_YYYYMMDD.md`；**VP 签字号**写入纪要。  
> **正式过点（含 QA 结论）**：请用 **[`TR1-评审记录_华为模版_V1.md`](TR1-评审记录_华为模版_V1.md)** — 华为 IPD TR1 分项 + §4.4 QA 签字。

---

## 会议信息

| 项 | 内容 |
|----|------|
| 日期 | |
| 结论 | ☐ 通过 ☐ 修改后再审 ☐ 不通过 |
| VP 签字 | VP-YYYYMMDD-___ |
| 总裁 | ☐ 知悉 ☐ 列席 |

## 准入核对（缺一无效）

- [ ] [TR1-OR列表_V1.md](TR1-OR列表_V1.md) / `data/tr1-or-list.json`
- [ ] [TR1-需求分析_V1.md](TR1-需求分析_V1.md)
- [ ] [TR1-领域架构与运行时_V1.md](TR1-领域架构与运行时_V1.md)
- [ ] [TR1-方案备选与成本估算_V1.md](TR1-方案备选与成本估算_V1.md)
- [ ] [TB-001-可靠性异常与重试_V1.md](TB-001-可靠性异常与重试_V1.md)
- [ ] [TR1-检查单_草案.md](TR1-检查单_草案.md) 必过项全勾
- [ ] 必选参与者齐备（PM Gate + VP + 评审 + PL/兼任市场或测试视角）

## spec-run plan 指纹（TR1 必粘 · 禁口头 PASS）

| 字段 | 值 |
|------|-----|
| releaseId | `tr1-20260527` |
| registrySha256 | `（python3 scripts/spec-run.py plan --release tr1-20260527 --write 输出）` |
| planSha256 | `（同上 plan JSON 内 planSha256 字段）` |
| itemCount | |
| plan 文件 | `data/spec-runs/plan-tr1-20260527.json` |

生成命令：

```bash
cd /home/cx/vcompany
python3 scripts/spec-run.py plan --release tr1-20260527 --write
python3 scripts/spec-plan-gate.py --release tr1-20260527 --expect-from 本文件.md
```

> 会后改 `spec-registry.json` 而未更新上表 → **签字无效**，须勘误重跑 plan。

## benchmark 尺锚指纹（TR1 必粘 · 禁口头定尺）

| 字段 | 值 |
|------|-----|
| benchmarkVersion | `（须与 roster 顶栏、tb-001-benchmark.json 一致）` |
| benchmarkFileSha256 | `（全文件 sha256）` |
| benchmark 文件 | `data/tb-001-benchmark.json` |

生成命令：

```bash
cd /home/cx/vcompany
python3 scripts/benchmark-file-gate.py
python3 scripts/roster-t3-gate.py
```

> 会后改 benchmark 内容而未 bump `benchmarkVersion` / 未更新 sha256 → **签字无效**。

---

## TR1 结论摘录（供 DCP2 / 方案 PDCP 引用）

| 项 | 结论 |
|----|------|
| 范围 | |
| 成本 | 基准 ¥___；cap ¥___；预备池 ¥___（来自 TR1 成本表） |
| 架构/运行时 | ☐ L3 Adapter 无异议；☐ 异步+sync 封装 |
| **QA（正式）** | ☐ 通过 ☐ 有条件 ☐ 不通过 — 详见华为模版 §4.4 |
| 团建代码包 | ☐ 批准 ☐ 修改 |
| 开放问题 Q1–Q3 | |

## 遗留项

| # | 描述 | Owner | DDL |
|---|------|-------|-----|
| 1 | | | |

---

**副总裁签字**：陈小五 · _______________ · 日期 __________
