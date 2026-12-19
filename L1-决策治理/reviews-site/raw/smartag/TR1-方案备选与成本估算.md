# TR1 · SmartAG 方案备选与成本估算

> 支撑 PDCP。数据来自实测，单价须用当前合同价格填入（未伪造）。

## 实测基线（2026-10-05）

30 真实任务 × 3 后端 = 90 次调用：

| 后端 | 平均延迟 | 总输出 token | 可判定结论通过率 |
|---|---|---|---|
| local（Strata Qwen3.8 Flash-Next Q2_0） | 9.6 s | 14,160 | 33% (3/9) |
| deepseek-flash | 2.68 s | 12,349 | 62% (5/8) |
| deepseek-pro | 7.05 s | 16,414 | 62% (5/8) |

DSH 当日用量：

| provider | 请求 | 输入 token | 输出 token |
|---|---|---|---|
| strata | 111 | 4.40 M | 75.7 K |
| deepseek-official | 1,888 | 4.24 M | 1.60 M |
| ollama | 4,684 | 130.1 M | 3.84 M |
| cursor | 18 | 852 K | 43.6 K |

本地容量 ≈ 360K 输出 token/小时 ≈ 8.6M/天。瓶颈是单序列串行，不是容量。

## 方案 A：全远端

- 成本：全部走 deepseek，按合同单价 × token。**单价未落格** → 无法给出 ¥ 数字；可复算式 `Σ estimatedCostCny`，但 `estimatedCostCny` 字段未实现（QA-TR1-004），故当前成本 = **不可计算**
- 质量：分档不可靠（启发式 63.3%）
- 风险：额度耗尽即停摆（Cursor Ultra 已耗尽，10 月切 DeepSeek）
- 编排者倾向：**不推荐** —— **待 VP 裁决**（无签字，按 §15 不自签）

## 方案 B：静态分档（当前实现）

- 成本：trivial→local，standard→flash，complex→pro。可复算的实测项：本地 Strata decode p50 **81.6 tok/s**（n=1875，`--max-context 262144 --kv int8 --spec 4 --mtp rt`）；小任务本地 9.6 s vs flash 2.68 s（慢 2.8 倍）；本地边际成本 **¥0**（硬件已投入），远端单价未落格
- 质量：分档准确率 63.3%，升级率未知
- 风险：分档错误导致返工，返工成本 > 节省（返工成本未测）
- 编排者倾向：**可作过渡，不可作终态** —— **待 VP 裁决**（无签字）

## 方案 C：经验校准 + 触发式升级

- 成本：便宜后端执行；机械验收失败才升级。可复算项：升级率 = escalation 事件数 / 总决策数，实测 `data/routing-decisions.jsonl` **不存在** → 升级率不可计算；返工率 = fail/(pass+fail)，`verdicts.log.jsonl` 仅 14 条来自 git 历史，SmartAG 自身 verdict = 0
- 质量：可度量（返工率、每条被接受 WO 的成本）
- 前置条件：建单强制验收标准（OR-SAG-004）
- 风险：验收标准提取粗糙（实测 6 条 none-pass 是提取错误）→ 需迭代
- 编排者倾向：**候选推荐** —— **待 VP 裁决**（无签字）。三方案成本数字均未落格，裁决前无法算出可比成本

## 成本归因公式

```
每条被接受 WO 的成本 = Σ(该 WO 所有路由请求成本) / pass 数
返工率 = fail 数 / (pass + fail)
升级率 = escalation 事件数 / 总决策数
```

**当前状态：公式已定义，数据未落。** `verdicts.log.jsonl` 只有 14 条来自 git 历史，SmartAG 自身产生的 verdict 为 0。

## 延迟代价的诚实说明

「尽量用本地算力」不是免费的：小任务上本地比 flash 慢 2.8 倍（9.6 s vs 2.68 s）。RAM 也是约束：35 GiB 总量，strata 占 31 GiB，可用 2.2 GiB；若 Ollama 加载 27B（~16 GB）会超限。
