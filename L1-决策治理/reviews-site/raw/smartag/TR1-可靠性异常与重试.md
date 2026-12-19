# TR1 可靠性、异常与重试 · SmartAG

> 撰写者：陈小九。对齐 `vcompany/docs/03-ipd/TB-001-可靠性异常与重试_V1.md`（只读引用，不修改 vcompany）。
> 用途：TR1 准入第五件。非正常路径必须可执行、可观测、可预算。

## 1. 异常分类与默认策略

| 代码 | 类型 | SmartAG 实例 | 默认策略 | 可观测证据 |
|---|---|---|---|---|
| **E1** 瞬时 | 网关 5xx / 超时 | Strata 256K 解码超时 | 退避重试 ≤2，每次记 attempt | `data/gateway-log.jsonl` `attempt` 字段 |
| **E2** 模型 | 空输出 / 格式不符 | LLM 裁判返回非 JSON | 缩短 prompt 重试 1 次；仍失败 → 降级 heuristic | `routing-decisions.jsonl` `by=heuristic-fallback` |
| **E3** 纪律 | 越权调用贵模型 | 小任务走 PRO | **不重试**，标记 + 纪律分 0 | `routing-decisions.jsonl` tier 与任务 tier 不符 |
| **E4** 环境 | 本地引擎不可用 | Strata RSS 31GiB / 35GiB 溢出 | 不重试 spawn；切 OLLAMA 或人工 | `PERF-strata-256k.md` |
| **E5** cap | 单人/团队预算破 | 单 WO 成本 > cap | 停止该 AG；VP 批扩容 | UsageEvent `estimatedCostCny` |

## 2. 状态机

```text
pending → running → green
        ↘ failed → retry_wait → running → …
        ↘ failed_final（超过 maxAttempts）
        ↘ skipped（VP 批准免测）
```

| 字段 | 说明 | 当前实现 |
|---|---|---|
| `status` | 六态 | 部分（缺 `retry_wait`） |
| `attempt` | 第几次尝试 | 未实现 → 缺陷 |
| `maxAttempts` | 上限 | 未实现 → 缺陷 |
| `dfx` | 异常代码 E1–E5 | 未实现 → 缺陷 |

**缺口如实记录**：UsageEvent 未实现 `attempt` / `dfx` / `estimatedCostCny` 字段。这是缺口，不是偏离。缺陷编号见 `data/qa-defect-log.jsonl`（质检 AG 产出）。

## 3. 防 TOKEN 浪费的硬规则

1. 重试 = 续跑，不是整任务重跑。已产出 80% 不得从零开始。
2. 贵资源（PRO/27B）必须事件门控（INV-2），不得无条件调用。
3. 降级必须显式：`no_hit` / `timeout` / `budget` 三种降级契约走 P7 trace，不得静默。
4. 未知 model → 400 fail-closed（INV-5），不得默认兜底。

## 4. 可复现验证命令

```bash
# fail-closed
curl -s -X POST http://127.0.0.1:8100/v1/chat/completions \
  -H 'Content-Type: application/json' \
  -d '{"model":"gpt-99","messages":[{"role":"user","content":"hi"}]}'
# 期望：HTTP 400

# 降级契约可见性
grep -c 'heuristic-fallback' /home/cx/dptest/reviews-site/data/routing-decisions.jsonl
```

## 5. 评审 verdict（留空）

| 项 | verdict | 签字 |
|---|---|---|
| 异常分类覆盖 E1–E5 | ☐ Go ☐ No-Go | ______ |
| 重试不浪费 TOKEN | ☐ Go ☐ No-Go | ______ |
| 缺口如实记录 | ☐ Go ☐ No-Go | ______ |
