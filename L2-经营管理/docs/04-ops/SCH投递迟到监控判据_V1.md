# SCH 投递迟到监控判据 V1（2026-11-20，陈小九-CTO）

> 状态：**设计稿，尚未接入任何告警代码**。
> 复审：VP 2026-11-20 复核通过，提 3 条意见（splice 双格式/PARSE_ERROR 硬伤、状态门、DEGRADING 时间跨度），**全部已并入本节**。全文阈值在 `n<20` 的任务上只记录不判定。
> 起因：2026-11-19 夜至 11-20 凌晨，CTO 与 VP 就 DSH schedule 投递迟到做了 8 轮假设检验，
> 四个模型（等比 / 上限 / 常数 / 跨重启）全部被数据否掉。v1 阈值（≤300s 正常）是在
> 「典型迟到 5–20s」这个**后来被否掉的印象**上定的。

## 1. 为什么旧阈值不能上线（实证）

AP 例行桌面巡查（cron，每 2h，lead 固定 7200s，**n=55**，唯一有足够样本的任务）：

| 迟到区间 | 条数 |
|---|---|
| 0–5s | 3 |
| 5–10s | 2 |
| 10–20s | 1 |
| 20–40s | 1 |
| 40–70s | 3 |
| 70–100s | 6 |
| 100–150s | 8 |
| 150–250s | 9 |
| 250–400s | 4 |
| 400–620s | 18 |

- 中位 **204.2s**，p90 **518.5s**，max **611.3s**
- ≤20s 只占 **11%**
- 套旧阈值：`300–900s = 22/55 = 40%` 会被判 `LATE_LONG`

⇒ **一条健康的 2 小时 cron 会有 40% 的投递被标告警**。这种告警上线即被忽略，真异常也会一起被忽略。

## 2. 已知的机制结论（可以写死的部分）

1. **迟到不是 lead 的确定函数**：同一任务同一 lead(3600s) 连续两拍实测 238.6s 与 11.7s（差 20 倍）。
2. **迟到与目标会话忙不闲无关**：忙会话实测 5.9s（Test B）与 11.7s（VP，`splice→turn=107.154s` 而迟到仅 11.734s）两路同向。
3. **投递迟到 ≠ 开轮延迟**：splice→turn 可以是 0.002s，也可以是 107s，两者互不影响。
4. **形态是连续右偏 + 重尾，不是离散簇**（n=55 直方图，CTO 的「分簇」猜想被否）。
5. **无证据表明与重启相关**（跨重启样本 n=1；缺证据 ≠ 反证）。

## 3. 判据 V1（替代旧版）

### 3.1 绝对判据（不依赖分布，永远有效）

- `records=0` 且 `T+900s` 仍无 `agent/inbox/spliced` 行 ⇒ **SUSPECTED_LOST**（唯一必报项）
- **状态门（VP 复审 2026-11-20）**：仅在 `status=active`，或「该 occurrence 已过期且任务未被删除」时判定。
  一次性任务触发后变 `inactive` 属正常，**不判**；已删除/暂停任务不判。
- **解析状态三分（硬伤，VP 实测）**：`NO_SPLICE`（确实没有 splice 行）／`PARSE_ERROR`（有 splice 行但解析不了）／
  `FOUND`。**`PARSE_ERROR` 不得计入 `SUSPECTED_LOST`**，必须单独告警——否则采集器会造出假丢失。

### 3.2 相对判据（按任务自身历史分布，不设全局常数）

对每个 `schedule_id` 单独统计，要求 **n ≥ 20** 才允许判定：

| 条件 | 标记 | 动作 |
|---|---|---|
| 本次迟到 ≤ 该任务历史 p50 | NORMAL | 记录 |
| p50 < 本次 ≤ p90 | SLOW | 记录 |
| > p90 且 > p50×2 | SLOW_TAIL | 记录 + 计数（不告警） |
| 连续 3 次 > p90 **且跨度 ≤ 该任务周期 ×5** | DEGRADING | 告警 |
| 连续 3 次 > p90 但跨度超上限 | SLOW_TAIL 累积 | 记录（不同频率任务含义差 24 倍，不能同一判据） |
| 周中位 > 前一周中位 × 2 | DEGRADING_WEEKLY | 告警 |

### 3.3 样本量保护

- 该任务 `n < 20` ⇒ 一律只记录，`verdict=SAMPLE_INSUFFICIENT`，**不判定、不告警**
- 全局 `n < 20` ⇒ 同上（防止再用小样本推出"典型几秒"这类结论）

### 3.4 采集口径

- 主判据用 **splice**（`agent/inbox/spliced` 的 `occurrence_at` 对 splice 时刻），commit/`deliveredAt` 作为旁证
- **splice 文本有两种格式，采集器必须都认**（VP 2026-11-20 实测，只认第一种会整行漏采 ⇒ 误报 SUSPECTED_LOST）：
  - 批量：`reminders_json: [{"schedule_id": "...", "occurrence_at": "..."}]`
  - 单条：`schedule_id_json: "..."` + `occurrence_at: 2026-11-19T18:20:00.000Z`
  - 上线前**必须**用单条格式样本做一次回归（VP 侧 seq 4556 是现成回归样本）
- 两个口径实测差 **<0.15s（n=3：0.112 / 0.004 / 0.011）**，任一缺失时互为回退
- **禁止**用"迟到 ÷ lead"作判据（无确定关系）

## 4. 待办

- [ ] 接入采集脚本（读 `~/.dsh-02/storages/schedule.json` + 会话日志 splice 行）
      —— **接入前先落 `reports/change-ledger.jsonl`**（避免"接了但没人记得批过"）
- [ ] 「n<20 只记录不判定」建议提升为 AGENTS.md 级通用纪律（属改规则，须总裁批准，CTO/VP 均不代签）
- [ ] 首次上线时**只记录不告警**，跑满一周建立各任务基线后再打开 DEGRADING 告警
- [ ] 阈值调整属监控口径变更：改动前记录到 `reports/change-ledger.jsonl`

## 5. 数据出处

- `reports/evidence/sch-canary-result-1.json` / `-2.json`（八点表 + 预测对账）
- `reports/evidence/sch-timer-selftest.jsonl`（Test A/B/C 实验）
- `reports/change-ledger.jsonl`：`kind=verdict|observation|criteria-change|correction`
