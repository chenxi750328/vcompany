# TASK 定义：任务调度 FT · STEP0（V1.1，按总裁 17:58–18:01 三条批注返工）

> 批注来源：评审台 seq 75 / 76 / 77。改动点：①验收标准改为「单点用例 + FT 用例 + 前置条件」三段式；
> ②依赖与假设补齐并发与分层（task-layer / chat-layer）；③交付物补评审交付件。
> 评审人：总裁。提出人：陈小九-CTO（DP）。设计见 `STEP0_派单接口设计_V2.md`。

## 1. 目标

让**派单 → 接单 → 回执 → 关单**这条链在 CTO 自己身上先跑通，每一步可机判复算；STEP0 总裁验收后才做 STEP1（VP）、STEP2（自动化调度器）。

## 2. 范围

**做**：CTO 用真实单走完全链；7 条判据各配单点用例 + FT 用例 + 反例注入。
**不做**：一单多席扇出、抢占优先级、部分完成(partial)、退避阶梯、跨席位事务。
**不碰**：STEP1/2 实现；`/home/cx/vcompany`。

## 3. 交付物

| # | 交付物 | 位置 | 验收方式 |
|---|---|---|---|
| D1 | TASK 定义（本文） | `docs/05-design/TASK定义_任务调度FT_STEP0.md` | 总裁批注闭环 |
| D2 | 接口设计 V2 | `docs/05-design/STEP0_派单接口设计_V2.md` | 总裁批注闭环 |
| D3 | **用例表**（§4，含单点+FT+前置条件） | 本文 §4 | 每条用例有机判命令与期望 rc |
| D4 | 判据实现 | `tools/task-ack-check.py`、`dispatch-poll.py`、`run-layer.py`、`receipt-footer.py`、`task-update.py` | 自带 `--selftest` |
| D5 | **评审包**（评审台两个篇目 + 批注闭环表） | 评审台 `TASK定义_任务调度FT_STEP0` / `STEP0_派单接口设计_V2` | 批注逐条闭环 |
| D6 | **门禁报告** | `ft-gate` 输出（187 断言）+ 连跑两次同数 | rc=0 且两次一致 |
| D7 | **独立复核报告** | `reports/evidence/step0-independent-review-chenzhengqi.md` | 第二席签署，7 条逐条结论 |
| D8 | **验收记录** | `reports/evidence/ft-ready-for-acceptance-20261125.md` | VP/总裁签署，`verified_by_ag ≠ 执行者` |

## 4. 验收标准（单点用例 + FT 用例 + 前置条件）

### 4.0 前置条件（所有用例共用，缺一不得开跑）

| 项 | 要求 | 检查命令 |
|---|---|---|
| 环境 | DSH 3081 active、评审台 8300 active、`run-layer` 可调 | `systemctl --user is-active dsh-02-web.service` |
| 调度 | `dptest-dispatch-poll.timer` active | `dispatch-poll.py --open` 输出 `timer=dptest-dispatch-poll.timer=active` |
| 数据 | 任务台账无该 id、`data/<ag>/outbox/` 无同名回执 | `grep -c <task_id> data/task-registry.jsonl` 应为 0 或仅历史终态 |
| 席位 | 执行席在线（陈正齐）、核验席 ≠ 执行席 | `ag-status.py --seat 陈正齐` |
| 时间 | 在 SLA 内；派单时间戳记为 T0 | 用例记录 T0 与 turn 号 |

### 4.1 单点用例（一条判据一条最小用例）

| ID | 判据 | 前置 | 步骤（机判命令） | 期望 | 反例注入 |
|---|---|---|---|---|---|
| UT-01 | ① 短名派单 | 席未登记 | `run_start --ag 不存在的席位` | rc=4，输出含 task_id | 同上即为反例 |
| UT-02 | ① 短名派单 | 席已登记 | `run_start --ag 陈正齐 --task <id>` | rc=0 且 `ack_by_turn=true` | — |
| UT-03 | ② timer 存活 | timer active | `dispatch-poll.py --open` | 输出 `timer=…=active` | 停 timer ⇒ 输出 `E_TIMER_DEAD` 且 rc≠0 |
| UT-04 | ② 登记表可重建 | 有 `schedule.jsonl` | 换会话重读 `--open` | 两条周期单仍在列 | 删登记表 ⇒ 报 red |
| UT-05 | ③ ack 正例 | 已派单 | `task-ack-check --task <id> --seat 陈正齐` | rc=0，打印 run_id/turn | — |
| UT-06 | ③ ack 反例（提及≠接单） | 只在别的消息里被提到 | 同上（TSK-DEL-0535） | rc=3，输出含 id | 已实测 rc=3 |
| UT-07 | ④ 去重 | 已入队 | `dispatch-poll --enqueue` 同单同席再入 | rc=3 `E_DUPLICATE_ENQUEUE` | 第二次即为反例 |
| UT-08 | ⑤ 缺回执关单 | 回执缺 deliverables | `task-update --status closed` | rc=3 `CLOSURE_PREDICATE_FAILED` | — |
| UT-09 | ⑤ 自签 verified | 执行者=owner | `task-update --status verified --verified-by <执行者>` | rc=20，problems 含 C4 | 自签即反例 |
| UT-10 | ⑥ 僵尸可见 | 注入终态未回收 run | `run-layer status --all` | `zombies=1` | 注入即反例 |
| UT-11 | ⑥ 回收后清零 | 同上 | `run_reap` → 再查 | `zombies=0` | — |
| UT-12 | ⑦ 判据自证 | 各工具 `--selftest` | 逐个跑 | 全绿且含失败注入用例 | 变异注入后仍绿 ⇒ 判据失败 |

### 4.2 FT 用例（场景级串联，验收以此为准）

| ID | 场景 | 前置 | 步骤 | 期望（机判） |
|---|---|---|---|---|
| FT-01 | **全链闭环**（唯一必经用例） | §4.0 全满足；台账/回执干净 | ①`run_start` 派真实单 ②`task-ack-check` ③执行席写 outbox 7 字段 ④`task-update --status done` ⑤第二席 `--status verified` ⑥`check-receipt` ⑦`--status closed` ⑧`run_reap` | ②rc=0；④done 成功；⑤verified_by≠执行者；⑥rc=0；⑦closed；⑧`zombies=0` |
| FT-02 | **周期调度** | timer active + 周期单在册 | ①`--open` 看 timer ②`systemctl --user stop` timer ③再 `--open` ④恢复 timer ⑤再 `--open` | ①active ②③报 `E_TIMER_DEAD` rc≠0 ④⑤回 active；**必须先红后绿** |
| FT-03 | **并发同席多单** | 同席在线，3 个不同 task | 同时 `run_start` 3 单（不同 task_id） | 3 单各自 ack（3 个 run_id / 3 个 turn 号），turn 串行、无互相顶替；任一单的 ack 不得命中别的 task_id |
| FT-04 | **张冠李戴**（反例） | B 单在途 | 派 A 单，执行席用 B 单内容回话 | `task-ack-check --task A` rc=3（不许因“B 单被回复”判 A ack） |
| FT-05 | **自签闭环**（反例） | 执行者=owner | 执行者 `--status verified --verified-by 自己` | rc=20 C4 红；换他席后可 verified |
| FT-06 | **僵尸与回收** | 注入 completed 未回收 run | ①`run-layer status --all` ②`run_reap` ③再查 | ①`zombies≥1` ②reaped 数>0 ③`zombies=0` |
| FT-07 | **回执缺失/不齐** | 执行席只写部分字段 | ①`check-receipt` ②`--status closed` | ①rc=1 列缺字段 ②rc=3；补齐后 rc=0 才放行 |

**总闸**：FT-01 必过；FT-02..07 全部有「注入必红、恢复必绿」两段；`ft-gate` 187 断言 0 失败且连跑两次同数。

## 5. 双签（我不自签）

- 独立复核：陈正齐（第一轮 5 PASS / 2 FAIL 已修，**需第二轮复评**）
- 验收：VP 或总裁；`verified_by_ag ≠ 执行者`

## 6. 依赖与假设

### 6.1 分层依赖（回应批注 76-2：只 task-layer 还是也要 chat-layer？）

| 层 | 承担什么 | STEP0 是否必需 | 与任务的关系 |
|---|---|---|---|
| **task-layer**（台账 + outbox + 关单谓词） | 任务身份、状态机、回执校验 | **必需**（无它无任务语义） | `task_id` 是唯一分账键 |
| **run-layer**（`run_start`/`run_wait`/`run_reap`） | 真派单、ack 取 turn、僵尸回收 | **必需** | 一 run 绑定一 task_id |
| **chat-layer**（`ag-chat`） | 人与人式对话：问一句、确认口径 | 非必需（仅补充沟通） | **不带任务语义**：`chat_id` ≠ `task_id`，严禁用 chat 派单或判接单 |
| **scheduler**（周期登记 + timer） | 周期/定时触发 | STEP0 只做「登记 + 停必红」 | 触发后仍走 run-layer |

结论：**STEP0 = task-layer + run-layer（必需）+ chat-layer（可选补充）**；chat 不能替代 task，否则回到「回了话就算接单」的老坑。

### 6.2 并发假设（回应批注 76-1：有没有并发？）

| 维度 | 事实/假设 | 对接口的约束 |
|---|---|---|
| 会话内 | turn **串行**，一 turn 一任务处理 | ack 必须按 task_id 取证，turn 号只能做辅助 |
| 任务级 | **可并发在途**（信箱排队） | 队列键 `(task_id, seat)`，不是 seat |
| 同席并发上限 | 在途 ≤ **3**（暂定，待裁） | 超出排队，不拒单 |
| 全局 run 并发 | ≤ **4**（含 QW27B ≤2 的限制） | 派单前查 run 在跑数 |
| 冲突 | 同 task 同席重复入队 ⇒ rc≠0 | 见 FT-03/UT-07 |

## 7. 风险

| 风险 | 影响 | 缓解 |
|---|---|---|
| ack 文本签名脆弱 | 误判接单 | 已改 run 台账结构性取证优先 |
| 大会话起不了 turn | 假 not_acked | 与接口无关，单独治理（会话割接） |
| 判据自身假绿（已发生 3 次） | 验收失真 | 每条判据带注入反例 + `check-dead-tests` + ruff 进质量门 |
| 并发上限未裁 | 同席积压 | 先按 3/4 跑，超限排队，待总裁裁 |

## 8. 时限

总裁批注闭环 + 设计刷新后再评；通过后 **1 个工作日内**完成 FT-01..07 与双签。
