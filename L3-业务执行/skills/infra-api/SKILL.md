# 基础设施接口集（agi v1）

> 总裁 2026-11-23 14:5x：「基础设施的接口集合，应该是一个**固定的工具集或者 SKILL**，不是这样一条一条散乱的，
> 以后基础设施更新升级，也只是接口内部升级或增加，AG 行为不变。」
> 状态：v1 草案（CTO 建面），待守则台批准后成为**所有 AG 的唯一调用面**。

## 1. 一句话

AG 只记 **`agi <名词> <动作>`**；底层脚本是内部实现，可拆可换，**AG 记住的命令不变**。

```bash
python3 /home/cx/dptest/tools/agi.py <名词> <动作> [参数]
```

## 2. 稳定接口表（v1，只增不改）

| 名词 | 动作 | 作用 | 底层（可换） |
|---|---|---|---|
| `seats` | — | 列席位 + 可用会话 | seat-send.py --list |
| `send` | `--to <席位> --text …` | 按**席位名**发消息，自动解析 id 并验"醒没醒" | seat-send.py |
| `task` | `show <id>` | 看单（状态/owner/branch/AC/签名） | 台账读 |
| `task` | `set-status <id> <状态> --msg …` | 推状态 | task-update.py |
| `task` | `set-branch <id> <分支> [--reason …]` | 登记分支（FT 分支须 reason） | task-set-branch.py |
| `task` | `set-ac <id> --to … --reason …` | 改验收标准（须重签） | task-amend.py |
| `receipt` | `<id>` | 回执校验（rc=0 才叫完成） | check-receipt.py |
| `wt` | `new --branch …` / `list` / `done --branch …` | 一分支一工作树 | wt.py |
| `watch` | `[--all]` | 看我在途单"有没有动" | watch-dispatches.py |
| `rules` | `list` | 守则提案状态 | ag-rules-apply.py |
| `stage` | （透传） | 上台（裁决类） | stage-president-item.py → 写台账 task-registry.jsonl（唯一真源）；queue 仅兜底；pending-rulings.json 是生成物，禁止手改 |
| `version` | — | 返回 `agi_api` 版本号 | — |

### 2.1 数据源口径（2026-11-27 总裁令：三处必须一致）

一次上台只写**一个**地方，读的地方有两个（真源 + 产物）：

```
stage-president-item.py  →  data/task-registry.jsonl        （唯一真源，append-only）
auto-president-todo.py   →  reviews-site/data/pending-rulings.json （生成物，只有它能写）
serve.py /api/president-todo ← 读生成物                          （两个前端壳都调它）
```

- **禁止**手写 `reports/president-pending-queue.jsonl`（兜底流：仅当台账完全没有该 id 时生成器才据此建卡，并打 `source=legacy_queue`）。
- **禁止**手改 `reviews-site/data/pending-rulings.json`（要改卡内容就改台账行，再跑生成器）。
- 判据：`python3 tools/_test-board-source-precedence.py`（台账优先 + queue 兜底 + mutation 变红）。
- 口径全文：`docs/02-org/总裁裁决台数据源单一真源_V1.md` §2/§3.1。

## 3. 版本契约（“AG 行为不变”的机械保证）

```
· 加能力 = 加**新名词/新动作**（向后兼容）
· 改内部 = 只换底层脚本，接口表一字不动
· 改签名（必填参数增加/语义变化）= 必须 AGI_API +1，并在本文件写迁移说明 + 通知全体席位
· 判据：agi version 输出的 agi_api 与本文件 §2 一致；不一致即视为未同步
```

## 4. 为什么要有这一层（今天就踩的坑）

```
· 会话 id 手工拼 → 死信箱 26 个邮箱/39 条未送达（19 个短 id 敲错），我本人是第 20 个
· 派单/催办/看单/建工作树/校验回执各自一个脚本，AG 每次都要现查脚本名和参数
· 换实现（如 dispatch-poll 重写）会让"AG 记住的命令"失效
⇒ 固定面 + 内部可换 = AG 行为不随基础设施升级而变
```

## 5. 边界

- 本 skill **只定义调用面**，不定义业务规则（规则在守则台 `rules/registry.json`）。
- 不是所有工具都该进来：一次性诊断脚本（如 `dfx-session-doctor.py`）保留为工具，不进稳定面。
- 进稳定面的判据：**多个 AG 反复用 + 参数稳定 + 换实现时 AG 无需改记忆**。

## 6. 待办

- [ ] 守则台批准"AG 发消息一律走 `agi send`，禁止手拼会话 id"
- [ ] 把 §2 表格生成到总裁看板（可点验"接口是否活着"）

## token 统计（每个 AG / TASK / RUN / 会话 四维）

| 命令 | 用途 |
|---|---|
| `agi token day [--day YYYY-MM-DD]` | 当日四维汇总：RUN/TASK 桶 + 会话入口桶（非任务）+ 成本 |
| `agi token run <run_id>` | 某次 RUN 的 token（in/out/requests/¥） |
| `agi token task <单号>` | 某张单累计（多 run 相加） |
| `agi token ag <席位>` | 某席位累计 |

真源：`reviews-site/data/subagent-routes.json`（宿主插件实计数，每 session 累计 in/out/requests），
**不读会话文件**。分桶互斥、可加总：

```
run     = run_start 时记 token_base，终态时算 delta（run-layer 自动写）
session = 该 session 当日增量 − 当日已归属 run 增量（人机对话、巡检、非任务入口）
```

账本：`data/dispatch/token-ledger.jsonl`（append-only）；基线：`data/dispatch/token-baseline.json`
（`token-snapshot.timer` 每 5 分钟 + 日切首见记基线，单位：systemd user timer）。
成本口径：local（ollama/strata/flash-next）计 0；cursor 订阅计 0；deepseek 输入按 miss 价计（**上限**）。

## 任务调度（F-INF-06）：派单即执行 + 调度链健康

```bash
agi send --to 陈正飞 --task TSK-DEL-0442 --text "…"    # 派单即执行：自动建 RUN（带 --task 即触发）
agi send --to 陈正飞 --text "…"                        # 纯投递，不建 RUN（旧口径）
agi sched run --task TSK-X --to 陈正飞 [--goal "完成判据"]   # 显式建 RUN（带 goal 更稳）
agi sched health                                       # 一条命令判定调度链健康（红项全列/黄项汇总）
agi run status|result|reap|settle                      # RUN 表；settle = 一次性结算所有非终态
```

判据与语义（2026-11-23 定）：

```
等待预算 ≠ 超时判决：run wait --timeout N 到点返回 running + waiting_expired（rc 5）
  → 只有 SLA（deadline_at）真的过期且会话还在跑，才判 timeout（timeout_kind=over_sla）
完成判据 = 会话停止 + observed_running；缺结果文件 ⇒ exit_code 66
goal（可选）：run start --goal "<一句话完成判据>" ⇒ prompt 注入 [本 RUN 的 GOAL]，
  要求开工先 create_goal；结果回报带 goal_id/goal_reached；
  done=true 但 goal_reached=false ⇒ goal_mismatch（调度器判，不自动罚）
settle：每 5 分钟随 sched-health.timer 跑一次，把超 SLA/会话已停的 RUN 推进到终态
```

八条调度判据（`agi sched health`）：NO_RUN / RUN_STUCK / NO_RESULT / QUEUE_STUCK（红）；
ZOMBIE / DONE_NO_DELIV / OPEN_STALE / BLOCKED_STALE（黄）。
