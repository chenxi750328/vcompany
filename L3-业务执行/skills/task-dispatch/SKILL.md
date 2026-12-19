---
name: task-dispatch
description: |
  任务调度（0-token 调度算法 · VP 周期任务执行口径）。当需要「把台账里该动没人动的任务真正推给 owner」时用本 skill：
  周期唤醒（TSK-GRV-181838 / 181850）、TODO 刷新、阻塞核查、"巡检发现停滞"、"该派给谁"、"为什么不推进"。
  算法与 0token 调度器一致：触发→决策→投递→回执 四件套 + 六道闸（周期上限/去重/等待回应/14天triage/裁决类/可投递性）。
  反例：不要用本 skill 做"看一眼写回执"的巡检；不要用它替总裁裁决；不要绕过 dispatch-gate.py 直接 session_send 一批单。
allowed-tools: Bash(python3:*), Read, Edit, Write
---

# task-dispatch —— 任务调度算法（与 0-token 调度器同构）

> 一句话：**巡检产出的是"我看过了"，调度产出的是"我让谁去动了"。**
> 本 skill 把「该不该投、投哪几条、投给谁、怎么算完成」写成机判算法，VP 周期任务按此执行，不得自创口径。
> 数据层实现在 `tools/dispatch-gate.py`；投递层仍是 `dispatch-qos`→`session_send`；本 skill 不重复实现投递。

## 0. 四件套（与 `docs/05-design/0token任务调度器_机制需求与设计提案_V1.md` §1 一致）

| 件 | 内容 | 落地 |
|---|---|---|
| 触发 | 谁该被调度 | 台账 SLA + 周期唤醒 |
| 决策 | 投 / 不投 / 推迟 / 排队 | `dispatch-gate.py` 六道闸 |
| 投递 | 送到 owner 会话 | `dispatch-qos` → `session_send`（**本 skill 不碰**）|
| 回执 | 怎么算送到、算做完 | `data/dispatch/sent.jsonl` + 台账状态变化 |

## 1. 触发：什么算「该动而没动」

```
SLA（超期即候选）        open > 48h ｜ pending > 48h ｜ blocked > 24h ｜ proposed > 72h
不在此列（不是候选）     in_progress / verified / accepted（在动或在等验收）
终止态（永不投）         closed / done / canceled / ruled / rejected / stale
```

计算：`python3 tools/dispatch-gate.py --dry-run`（只算不落盘，输出 overdue_total / selected / deferred / skipped / triage）

## 2. 决策：六道闸，顺序固定，任一命中即出列

| 闸 | 规则 | 结果字段 |
|---|---|---|
| ④ triage | `age > 14 天` 一动不动 | 不投，写 `data/dispatch/triage.jsonl`（`reason=stale_over_14d`，`adjudication=pending`）等 VP 裁定 |
| ⑤ 裁决类 | `category = DEC`（等总裁签字，已在台上） | `skipped`，`blocked_on=awaiting_ruling` |
| ⑥ 可投递性 | owner 归一不到会话（`陈正飞`/`chenzhengfei`/`陈小九（VP）` 三种写法） | `skipped`，`blocked_on=no_session`；无 owner ⇒ `unassigned` |
| ② 去重窗口 | 同 `task_id` 24h 内已投 | `skipped`，`reason=gate2_dedupe_24h` |
| ③ 只投能动的 | owner 24h 内被投过且会话 mtime 未晚于该任务 `updated_ts` | `skipped`，`blocked_on=waiting_response` |
| ① 周期上限 | 每周期最多 5 条（按 `over_sla_h` 降序） | 其余 `deferred`，`reason=gate1_cycle_limit` |

**为什么有 ④：按超期降序必然先选最老的，而最老的往往"其实早做完了只是忘了关"。**
**为什么有 ⑤：裁决类投给 owner 只是把总裁台上的东西复制一份到会话里，纯噪音。**

## 3. 投递：调度单模板（VP 2026-11-21 定版，不再改第二版）

```json
{
  "task_id": "TSK-...",
  "owner": "<seat_id>",
  "why_now": "SLA 超期 N 小时（task_id，状态 X，最后更新 T）",
  "next_action": "一句话可执行动作，≤40 字",
  "deadline": "次一工作日 09:00+08:00",
  "acceptance": "台账出现该任务的状态变化或回执，且写明下一步",
  "run_id": "dispatch-<UTC ts>-<seq>",
  "source": "TSK-GRV-181838|<周期时间>",
  "dedupe_key": "<task_id>@<YYYY-MM-DD>"
}
```

落地：`data/dispatch/outbox/<task_id>-<date>.json`（一单一件）+ 一行索引 `data/dispatch/sent.jsonl`（append-only，含 run_id/owner/cycle/sent_at）。

**`next_action` 按状态取值（不许空泛）**：

```
open      → 认领并给出下一步（含预计完成时间）
pending   → 确认是否仍需做，不需要则关闭并写原因
blocked   → 回答卡在谁/什么，解卡后立刻回执
proposed  → 确认提案是否需要：需要转执行，不需要作废
```

## 4. 回执：怎么算做完（机判，不接受自由文本）

一轮调度**只有**满足以下全部才算完成：

```
① reports/dispatch-cycle-<ts>.json 存在本轮记录，且 selected ≤ 5
② deferred / skipped 可复算：条数与原因字段齐全（blocked_on 是枚举值，不是散文）
③ 每条 selected 都能在 data/dispatch/sent.jsonl 找到 run_id
④ 本周期至少投出 1 条，或给出「全部不可投递」的机判原因分布（不允许写"无变化"）
⑤ 「投 0 条」必须是**显式结论**：`selected=0` 且 `selected_reason` 写明本轮无可投（工具已输出该字段）。
   禁止用"没输出 selected"来表达 0 —— 漏跑与真 0 条必须可区分
```

**以下产出视为未执行**：`已核查`｜`无变化`｜`TODO 已刷新`｜只改 timestamp｜把 triage 桶当已处理。

## 5. 执行序列（VP 周期任务照此跑）

```bash
# 1) 复算（永远先干跑，不落盘）
python3 tools/dispatch-gate.py --dry-run

# 2) 落 triage 桶（不投递；14 天不动的进桶等裁，不直发）
python3 tools/dispatch-gate.py --triage-only

# 3) 生成本周期的调度单 + 索引 + cycle 记录（仍不投递）
#    --limit 是**上限**不是配额：VP 每周期可低于上限，差额记 deferred，并在回执写明「本周期为何只发 N 条」
#    （例：明早裁定只发 2 条 → --limit 2，其余 3 条进 deferred，不是全发 5 条）
python3 tools/dispatch-gate.py --commit --limit 5

# 4) 逐条投递（投递层，dispatch-qos→session_send；失败进 retry，不许静默）
#    for f in data/dispatch/outbox/*-$(date +%F).json; do … dispatch-qos …; done

# 5) 回执（本 skill §4 四条）
```

参数：`--limit N` 改周期上限（**上限，不是配额**）｜`--stale-days N` 改 triage 阈值（默认 14）｜`--stats` 复算历史投放/重复率。

**上限 ≠ 配额**：`--limit 5` 只表示"最多 5"；VP 可按当轮裁定发更少（如 `--limit 2`），差额进 `deferred`，
回执须写明「本周期为何只发 N 条」。判据：**能做的但没排上 → deferred；投了也做不了/做了没意义 → triage。**

## 6. 红线

1. **不自签**：调度单的完成只能由台账状态变化或 owner 回执证明，不能由投递方自己判"已推进"。
2. **不代答**：owner 卡在哪、要不要做，由 owner 说，调度方只投单、只升级。
3. **不碰投递层语义**：改动 `dispatch-qos` 的投递决策需要单独批准（P0 影子已 staged 为 `TSK-DEC-0410`）。
4. **不刷屏**：任何情况下单周期投递 > 5 条即违规；同一 task 24h 内出现两次即 FAIL。
5. **升级路径**：任务连续 3 个周期被投且未执行 ⇒ 上台（`stage-president-item.py`），不许无限重投。

## 7. 与其它件的关系

```
台账 data/task-registry.jsonl   数据真源（只读；状态变化走 task-update.py）
dispatch-gate.py                决策层（本 skill 的算法实现）
dispatch-qos.py                 投递层（cerebellum 决策→投递之间；当前无生产调用点）
cerebellum.py                   触发源（定时 + 事件；task-aging 事件源尚未实现）
wake_core.py                    回执层（注意：现只验 wake_id+verdict，不验步骤覆盖）
```

**已知缺口（本 skill 不掩盖）**：`cerebellum` 目前只发周期唤醒，没有 task 事件源；`wake_core.check_close` 不验步骤覆盖 ⇒ 跳步仍可记 executed。修这两条属于机制变更，走 `flow-gov-change`。

## 轮询兜底（2026-11-22 新增，总裁 20:01）

**先看积压，再投递**，不要凭记忆：

```bash
python3 tools/dispatch-poll.py --status    # 应投/已投/失败/死目标/滞留
python3 tools/dispatch-poll.py --once      # 幂等投一次（已投的不重投）
```

- timer `dptest-dispatch-poll.timer` 每 15min 自动跑 `--once`；**人只需看告警**。
- 输出 `应投 N / 实投 M / 失败 K / 新增死目标 J`；K 或 J > 0 ⇒ 退出码 1。
- 目标会话 archived/missing ⇒ 标 `dead_target`，**不重试到死**、不静默。
