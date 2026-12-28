# STEP0 派单/接单/回执/关单 接口设计 V2（返工重做，待总裁评审）

> V1 被打回两次：第一次「回执回了别的任务」暴露 ack 不是任务级；第二次被指「接口没定义清楚」。
> V2 只写**可实现的接口**，不写愿景。每条判据都对应一条现存命令 + 一个反例。
> 设计者：陈小九-CTO（DP）。评审：总裁；复核：陈正齐（测试席）。

## 1. 并发模型（接口的唯一前提）

- 会话（sid）内 **turn 串行**：一个 turn 结束才开始下一个。
- 任务（task_id）**可并发在途**：信箱可同时排多单，按到达顺序处理。
- 一单**绑定一个席位**；一单多席 = 拆成多个 task（扇出暂不支持，见 §8）。

推论（接口设计的硬约束）：
1. **分账键只能是 `task_id`**；`sid` 是通道、`chat` 是消息，都不能当任务身份。
2. "AG 同时干几件事" = 信箱在途单数，**不是**并行 turn 数。
3. ack 必须按 `task_id` 在 turn 内容里取证；"起了新 turn" 不算。

## 2. 状态机（三个对象，各自独立，不许互推）

### 2.1 task（台账 `data/task-registry.jsonl`，append-only 折叠）
```
open → in_progress → done → verified → closed
        └→ blocked
open/in_progress ──supersede──→ superseded
```
合法转移表（真源 `tools/task-update.py`）：

| from | to | 前置 |
|---|---|---|
| open | in_progress | — |
| in_progress | done | 用例逐条核验 + C2 系统证据 |
| done | verified | `verified_by_ag` 非空且 **≠ 执行者** |
| verified | closed | 回执齐（`check-receipt` rc=0） |
| open/in_progress | closed | **禁止**（`E_CLOSED_NEEDS_DONE`） |

### 2.2 run（执行 `run-*`）
`running → completed / failed / timeout / cancelled`，**再加 `reaped_at`**（回收戳）。
未回收的终态 run = 僵尸，必须在 `run-layer status --all` / `dispatch-poll --status` 可见。

### 2.3 ack（不落库，每次现算）
`not_acked(3) / acked_other(3) / acked_no_reply(2) / replied(0) / cannot_start(4)`

## 3. 接口面（4 个入口，字段级）

### 3.1 派单 `run_start`
输入：`task_id`* / `seat`|`sid`* / `text`* / `sla_sec`* / `spec_hash` / `mode`
- `text` 必须含 `task_id` 与页脚 `回执要求（不写 = 未完成）`（ack 取证靠这个签名）
- 短名解析到**唯一**会话；多义 ⇒ rc=4 cannot_start
输出：`run_id, ack_by_turn, ack_turn, ack_at, state`

### 3.2 接单核对 `task-ack-check --task <id> --seat <席>`
判定（两级，结构性优先——回应总裁「靠文本签名太脆」）：
1. **结构性取证**：run 台账 `data/dispatch/runs/*.json` 里存在 `task==<id>`、席位匹配、且 `ack_by_turn` 的 run ⇒ rc=0（打印 run_id + turn）
2. 取不到才退回**文本取证**：目标会话里存在 `type=user/message` 且同一条消息含 task_id + 页脚签名，且时间 ≥ 派单时间
rc：`0` 命中（打印 turn 号+正文片段）/ `3` 未接单（**输出必含 task_id**）/ `4` 取不到会话（同样含 task_id）

### 3.3 回执 `data/<ag>/outbox/<task_id>.json`
7 字段：`task_id / ag / status / deliverables / acceptance_selfcheck / staged_rulings / finished_ts`
- `task_id` 必须等于被关的单（防拿 A 单回执关 B 单）
- 执行者写完必须先 `task-update --status done`，否则 `check-receipt` 恒 rc=1（实测死锁）

### 3.4 关单 `task-update --status closed --verified-by <席>`
谓词 C1–C5 缺一即拒（rc=20）；`verified_by_ag` 为空或 == 执行者 ⇒ `C4` 红。
第二席签认 + 回执齐 ⇒ `check-receipt rc=0`。

## 4. 幂等与重试

| 场景 | 规则 | 判据 |
|---|---|---|
| 同单同席重复入队 | 按 `(task_id, seat, spec_hash)` 判重，rc=3 | ④ |
| 超时 | 到 `sla_sec` 写 `run_sla` 终态，不无限重试 | run-layer status |
| 重投 | 只有终态为 failed/timeout 才允许新指纹 | 队列 fold |
| 心跳类周期单撞上忙碌目标 | 记 `delivered + ack=deferred_busy`，**不记 failed** | S12；非周期仍 failed（S13） |

## 5. 失败恢复

| 失败 | 检测 | 恢复 |
|---|---|---|
| timer 停 | `dispatch-poll --open` 读 systemd 状态，非 active 即红 | 报红，不自动重启 |
| 登记表丢 | 换会话读 `schedule.jsonl` 重建 | 无需恢复动作 |
| 僵尸 run | 终态无 `reaped_at` 即计入 zombies | `run_reap` |
| 回执缺字段 | `check-receipt` rc=1 | 退回执行者补 |
| 目标会话在跑 | ack rc=3 + `session_state=alive` | 等下一 turn；周期单降噪 |

## 6. 容量与代价（预算，不是愿望）

- 一单一次执行 ≈ 1 个 run，实测 TSK-DEL-0537：in 20,223 / out 11,783 tokens，24 请求，2.7 分钟。
- 复核单实测：in 191,716 / out 27,369，37 请求，6.5 分钟（这类要预算单独批）。
- 扇出上限暂定 **1 单 1 席**；需要多席时拆单，不并发广播。

## 7. 判据映射（⑦：每条都带反例）

| # | 判据 | 命令 | 反例（必须红） |
|---|---|---|---|
| ① | 短名解析唯一会话 | `run_start --ag 陈正齐` | 未登记席 ⇒ rc=4 |
| ② | 登记表持久 + timer 停必红 | `dispatch-poll --open` | 注入死 timer ⇒ `E_TIMER_DEAD` |
| ③ | ack=该 task 的 turn | `task-ack-check` | 只被提及（TSK-DEL-0535）⇒ rc=3；起错轮 ⇒ `acked_other` |
| ④ | 同单同席重复入队 rc≠0 | `dispatch-poll --enqueue` ×2 | 第 2 次 rc=3 `E_DUPLICATE_ENQUEUE` |
| ⑤ | 缺 deliverables ⇒ rc=3；双签 | `task-update --status closed` | 自签 verified ⇒ rc=20 C4 |
| ⑥ | 僵尸可见 | `run-layer status --all` | 注入未回收 completed ⇒ `zombies=1` |
| ⑦ | 判据自身有区分力 | 各套件 `--selftest` | 变异注入 ⇒ 判据红（`check-dead-tests` C1/C2/C3） |

当前实测：`ft-gate` **187 条断言｜失败套件 0｜PASS**；陈正齐复核 5 PASS / 2 FAIL（③⑤-b）已修并双验。

## 8. 明确不支持（写清楚，避免假装有）

一单多席扇出、抢占与优先级、部分完成(partial)、退避阶梯、跨席位事务。
需要时按新需求单走，不在这版接口里偷偷加语义。
