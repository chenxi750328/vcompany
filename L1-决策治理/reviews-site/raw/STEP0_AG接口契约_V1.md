# STEP0 · AG 接口契约 V1.6（草案 2026-11-27 · 579 行 · 变更见文末 §12）

- 作者：陈小九-CTO（DP）｜2026-11-27
- 授权：总裁 2026-11-27 11:24「STEP0 的 TASK 单独授权 CTO，绕过任何调度，可用 SUBAG，只需满足 IPD 质量流程，裁决可在本会话完成」
- 主责说明：按 IPD 分工本属系统工程师（TSK-DEL-0542 原 owner 陈方思）；本次按总裁授权由 CTO 承接、阶段工作由 SUBAG 执行，**复核与验收仍须外部席**（SUBAG 复核 = 自我质检，不认）
- 状态：**草案 V1.3**。
- **评审冻结规则（R3 提出，已采纳）**：评审批次开工时必须锚定 `sha256`，评审期间作者**不得改写被评件**；改写即作废该批次意见。本批 R1/R2 锚 V1.2（261 行），R3 锚 408 行版 `sha256:fb6836f8…`。`[已核 A]`/`[已核 B]` 均已按代码实测回填：A `reports/evidence/step0-plugin/A-inbox-turn-semantics.md`｜B `…/B-plugin-hook-feasibility.md`｜卡差集 `…/C-cards-delta.md`。
- 关联：TSK-DEL-0542 / 0541 / 0558 / 0566 / 0489；讨论记录 `reports/evidence/STEP0-输入补充2-AG与执行体路线-陈小九-CTO-20261127.md`

---

## 1. 契约范围：对外 6 个动作（R1 评审后重写；原「两个动作」作废）

总裁批注 seq81：「参照 A2A 先弄个完整的接口列表，并与 run_layer 合并；单点接口容易分析不完备、接口不一致」——**成立**。
原 V1.2 只写 `dispatch`/`result` 两个动作，而实测接口全集是 **60 条（8 类）**、已实现 51 条、契约需新增 9 条（详见 `review-R1-interface-completeness.md`）。

### 1.1 对外契约面（只有 6 个，调用方拿到的就是这 6 个）

| 动作 | 入参 | 出参 | 幂等键 | 失败责任 | 吸收谁 |
|---|---|---|---|---|---|
| `dispatch(card)` | `task_card` | 受理回执（`state=starting`，不阻塞） | `task_id` | 发起 AG | `run.start`（C1） |
| `status(task_id)` | `task_id` | 聚合态（L2 台账 + live run） | 只读 | — | 新增（原缺中间态回路 G1） |
| `result(task_id)` | `task_id` | 终态回执（L1+L2/L3 关联） | `task_id` | 执行 AG | `run.result` + outbox + `receipts.jsonl` 三通道合一（G3） |
| `cancel(task_id)` | `task_id` + `cause` | 终态回执 | `task_id` | 发起方 | `run.cancel` + 台账取消边（G2） |
| `ask(task_id, q)` | `task_id` + 问题 | 答复 + 新 `turn` | `task_id`+`q_hash` | 执行 AG | 新增（无问询回路 G1） |
| `card(seat)` | 席位名 | 能力卡（tier/额度/在跑数） | 只读 | — | 新增（对应 A2A extendedAgentCard） |

**判据（AC18）**：契约面每个动作都必须一句话说清「调用方是谁 / 失败谁负责 / 幂等键是什么」；说不清就是内部面，不得进契约。

### 1.2 内部运维面（不进契约，但必须有 owner）

```
run.wait / run.settle / run.explain / run.sla / run.ack_probe / run.reap
queue.enqueue / queue.poll / queue.status / schedule.* / nudge / autopick
chat.* / seat.* / session.* / memory.* / receipt.write / receipt.check
task.register/update/sign/gate/amend/intent/query/status/resume
ruling.* / rules.* / roster.seat
```

### 1.3 A2A 映射（8 方法）

| A2A 方法 | 本契约 | 说明 |
|---|---|---|
| `message/send` | `dispatch` | 部分对应（A2A 同步返 Task；我们返受理回执） |
| `tasks/get` | `status` + `result` | 拆两个（中间态/终态分开） |
| `tasks/cancel` | `cancel` | 部分对应 |
| `agent/getAuthenticatedExtendedCard` | `card` | 部分对应 |
| `tasks/pushNotificationConfig/*`（4 法） | **不做**，只留 `webhook_ref` 缝 | 我们没有 push 端点，拉了会有假接口 |
| `message/stream` | **不做** | 内核 next-turn 每轮只 claim 1 条，SSE 无对应语义 |
| `tasks/resubscribe` | **不做** | 同上 |

### 1.4 与 run_layer 的合并口径（C1–C8 冲突全部列出）

**run_layer 是实测资产，被契约吸收而不是废弃**。八处冲突的裁决见 `review-R1-interface-completeness.md` §6.1，摘要：

```
C1 同一件事三个名字 → dispatch 对外唯一；start 降为内部实现 + CLI alias(deprecation)
C2 result 同名不同键 → 契约独占 result(task_id)；run 层改 run.inspect <run_id>
C3 cancel 同名不同键 → 契约独占 cancel(task_id)；run 层 cancel --run <run_id>
C4 幂等语义相反 → 以契约为准（重复投递返回既有受理凭据 reused:true，不再 duplicate_task rc=3）
C5 同步/异步混在受理动作 → dispatch 只入队+投递（rc=0）；10s 观测窗移到 wait/status
C6 字段域三套 → 以 check-receipt.py 的 7+2 字段为主干，逐字段映射见 §7.4（禁止两套并存）
C7 状态词汇三套 → 见 §5.1 三层枚举 + CANON 归一
C8 SLA 双源 → capacity=需求声明（卡片给）；sla_sec=预算建议（run.sla 按 capacity 算）
```

### 1.5 R1 核出的 P0 缺口（不补则契约实现即崩，必须进 V2 实现清单）

| # | 缺口 | 实证 | 不补的后果 | 承接单 | owner | 验收判据 |
|---|---|---|---|---|---|---|
| **G1** | 无中间态回路 | 契约只有 dispatch→终态回执；A2A 的 `working`/`input-required` 无对应动作 | 执行中要澄清/待裁只能走 ag-chat 旁路（0530/0537 事故的复发条件），或硬干到 timeout | `TSK-DEL-0611` | 陈正飞（开发席） | AC21：ask 受理后 AG 能发问并收到答复；回执 `reason_code=NEED_INPUT` 留痕；`task_id` 不变、`attempt` +1 |
| **G2** | 台账无取消边 | `run.cancel` 只写 run(exit 130)，不回写台账；`task-update.py` 的 `STATE_MACHINE` **无任何边指向 `canceled`**（词表有、路没有） | 取消后台账仍 `in_progress` ⇒ `delivery_check` 长期判未交付，`--autopick` 可能重派幽灵单 | `TSK-DEL-0609` | 陈正飞（开发席） | AC19（可机判版）：`cancel` 后 5s 内台账出现指向 `canceled` 的边，否则红 |
| **G3** | 结果三通道三把键 | outbox（task 键）/ runs（run 键，含 66/stale/mismatch）/ 本契约 `receipts.jsonl`（session+turn 键） | `result(task_id)` 无单一真值 ⇒ **AC4 幂等不可能成立** | `TSK-DEL-0610` | 陈正飞（开发席） | AC20：`result(task_id)` 末行能在 `receipts.jsonl` 找到同 key 行；三通道冲突时带 `conflict_refs` |

**G3 的解法（写死）**：`receipts.jsonl` 是唯一真值；outbox 与 runs 降为**输入源**，由 `result()` 归并后按 `task_id` 返回，冲突时以 `receipts.jsonl` 末行为准并在回执里带 `conflict_refs`。

**不是契约范围**：会话如何建、上下文如何裁、后端品牌如何选（实现自由，但须满足 §5/§6）。

---

## 2. 身份键（本契约的地基）

| 键 | 由谁产生 | 作用 | 约束 |
|---|---|---|---|
| `task_id` | 台账（建单时） | **唯一身份键**，贯穿投递/执行/回执/取结果 | 投递必带；无 task_id = 不是任务 |
| `run_id` | 执行层（每次派遣） | 一次执行尝试 | 同一 task 可有多次 run（重试），回执按 run 记、结果按 task 取 |
| `context_id` | 派单方或执行器（可选） | 执行线分组（决定上下文是否继承） | 缺省由执行器生成；同线复用会话 |
| `session_id` | DSH | 运行态上下文载体 | **不得作为任务身份**，仅作传输/追溯 |
| `chat_id` | 对话层 | 一问一答 | 不得承载任务状态 |

> 现状缺陷（已实测）：三条链各用各的键，导致「投递成功 / 轮次结束 / 这单真做完」无法串成机判链（0537 案例：rc=0 replied，实际答的是 0530）。

---

## 3. `task_card`（投递体）

```yaml
# ── 身份与目标（原有）
task_id: TSK-DEL-XXXX          # 必填，台账主键
context_id: ctx-...            # 可选；不填由 AG 生成（A2A 同：Message.contextId 可空，Task.contextId 必填）
assignee: chenzhengqi          # 必填，目标 AG 席位（不得是 SUBAG）
spec_hash: sha256:...          # 必填（R2 补）：锁任务卡版本，防止执行中卡被改
goal: "一句话目标"              # 必填
acceptance:                    # 必填，逐条可机判
  - "脚本 X 退出码 0 且输出含 Y"
evidence_required: [log, diff] # 必填
dedup_key: <外部给定的去重键>    # 必填（R2 补）；不得自拟，与台账 dedup_key 同源

# ── A 任务类型与优先级（R2 补，原缺，导致无法选执行策略）
task_type: probe|inspect|fix|design|review|query|dispatch
priority: p0|p1|p2|p3          # 决定插队（内核只有 FIFO，只能靠 prepend）

# ── B SLA（R2 补 4 项；run 层已有 sla_sec/deadline_at，此前未进契约）
sla:
  deadline_at: "2026-11-27T20:00:00+08:00"   # 绝对时刻（替代原 deadline_s 相对值单写）
  timeout_semantics: soft|hard               # soft=超时仍交部分结果；hard=超时即失败
  max_retries: 1                             # 超过则不再重试（重试会吃掉 usage，见 §8.2-4）
  retry_backoff_s: 30
  ack_deadline_s: 60                         # 投递后多久内必须有 claimed，否则判 not_acked

# ── C QoS（R2 补 3 项）
qos:
  quality_bar: "AC 全绿"|"AC 关键项绿"
  degradable: true                           # 允许降级到低档后端
  cost_scope: per_task|per_run               # 成本上限口径（重试算不算，必须写死）

# ── D 执行策略（R2 补 4 项；AG 内部据此选后端，不进接口品牌名）
exec:
  mode: single_turn|multi_turn               # 内核原生：next-turn 每轮只 claim 1 条
  max_concurrency: 1                         # 同一会话在途任务上限
  allowed_tiers: [high, mid, low]
  fallback_policy: fail_fast|degrade|retry_then_degrade

# ── E 能力需求（原有，补口径）
capacity:
  tier: high|mid|low
  ctx_need: 200000            # 统一写整数 tokens（原 200k 与本行不一致，已废）
  cost_ceiling_cny: 0.5
  latency_need_s: 300         # 与 sla.deadline_at 不重复：此为客户可接受时延，非失败线
  needs: [tools, long_ctx]

# ── F 上下文装配（R2 补 4 项，原 context_spec 只有 include/focus）
context_spec:
  include: [task_card, recent_memory_slice, conventions]
  focus: ["docs/05-design/STEP0_*"]
  token_budget: 200000        # 本轮最多装多少
  memory_scope: seat|shared|private
  include_artifacts: [prev_receipt]   # 要不要带上一轮回执
  default_spec_id: std-v1     # 空 context_spec 时的默认装配方案 id
```

**约束**：
1. `assignee` 必须是登记 AG/分身；
2. `context_spec` 为空时按 `default_spec_id` 装配（今天 = DSH 机械行为）；
3. **决策字段必须同时落 §3.1 侧表**——`agent/request` 挂点读不到 task_card 原文（§8.2-2），只写卡片等于没写；
4. 字段口径：`capacity.ctx_need` 与 `context_spec.token_budget` 都是整数 tokens；`sla.deadline_at` 是失败线，`capacity.latency_need_s` 是客户期望时延，两者不可互相替代。

### 3.1 会话↔任务 侧表（**新增接口**，DSH 侧无任何一等字段）

已核（B）：DSH 的 AgentOptions 只有 `provider/model/reasoningEffort/maxTokens`，session 创建 meta 只接 `cwd`；
**"当前会话在办哪张任务卡"没有一等字段**。⇒ 本契约自带侧表，否则 `agent/request` 无法知道能力需求。

```json
// storages/step0/session-task.jsonl（append-only，session_id 为键，末行为真值）
{"session_id":"session-…","turn":123,"primary_task_id":"TSK-DEL-XXXX",
 "task_ids":["TSK-DEL-XXXX"],"context_id":"ctx-…",
 "tier":"mid","cost_ceiling_cny":0.5,"ctx_need":200000,"needs":["tools"],
 "bound_at":"2026-11-27T…","bound_by":"chenxiaojiu/DP","backend_binding":null}
```

- **一 turn 多卡的口径（陈方锦批注 seq 90：本节原写一对一，与 §7.2 E4「session_send 1 个 turn 可承载 N 卡」矛盾）**：
  侧表键从 `session_id` 改为 **`(session_id, turn)`**，值里用 `primary_task_id` + `task_ids[]`。
  一个 turn 只允许**一张 primary**（回执与推送归属它）；其余 N-1 张记入 `task_ids[]` 并标 `carried_by=primary`，
  它们的取结果口径是：`result(非primary)` 返回 `{carried_by: primary, receipt: 同一份 L1}`，
  **不**判 `cannot_start`（原写法会把这 N-1 张误判为无法启动）。显式规定：**契约不承诺一卡一回执**；
  要一卡一回执的调用方必须一 turn 投一卡（`prepend` 排队），这条写进 §7.3 硬规则。

- **写入时机**（R3 修正）：**不能**只在 `dispatch` 时写 —— E1/E2/E4/E6 四个入口没有 dispatch 步骤，
  最早可拦点是 `agent/inbox/claimed` 或 `agent/pre-step`。⇒ 双写：`dispatch()` 工具调用时写一次（有则写），
  `claimed` 时按载体（§7.1 L0/L2）补写一次（无则补）；
- **读取途径**：插件内直接读（`ctx.on("session/event")` 自建缓存亦可）；外部工具按 `task_id` 反查；
- **一致性**：`session_id → task_id` 一对一（同一会话同一时刻只办一张卡）；换卡必须新 `bound_at` 行；
- **缺失处理**：会话内查不到侧表行 ⇒ 视为**对话**，`agent/request` 用默认后端、不产生任务回执（对应 §7 判据）。

---

## 4. 回执分三层（R2 评审后重写；**原「单一固定回执」作废**）

总裁批注 seq83：「不能把 AG 内部无法处理的字段，定在接口里」——成立。
原 V1.2 把 `verified_by_ag`（第二席签名）写进运行时时回执，按定义执行者填不出、第二席才填得上，
**回执恒缺、AC8 恒红**；且台账真校验点在 `→closed` 边（`task-gate.py:657-663`），不在回执。

### 4.1 三层边界

| 层 | 谁产出 | 何时 | 可否含"别人才能给"的字段 | 载体 |
|---|---|---|---|---|
| **L1 运行时回执** `receipt` | 插件（`turn/end` 时） | 每轮结束 | **否**，拿不到就写 `null` + 关联键 | `storages/step0/receipts.jsonl` |
| **L2 台账记录** | 台账工具（`task-update`/门禁） | 状态流转时 | 否（只记已发生的） | `data/task-registry.jsonl` |
| **L3 验收记录** | 外部席（陈正齐/陈方锦） | 验收/关单 | 是（签名、门禁结果、总裁裁决） | 台账 `verified_by_ag` 等字段 + `reports/wo/` |

**关联五键**：`task_id → run_id → receipt_id`，`spec_hash` 锁版本，`session_id + turn` 作物理键。

### 4.2 L1 运行时回执（**23** 个顶层字段，AG 内必须能填满；R4 复核实测计数，原写 22 有误）

```json
{
  "receipt_id": "rcpt-...",                  // 新增；L2/L3 引用它
  "task_id": "TSK-DEL-XXXX",
  "context_id": "ctx-...",
  "spec_hash": "sha256:...",                 // 回带，防卡被改
  "session_id": "session-...", "turn": 12,   // 新增：物理键（原 schema 漏了 §4.1 自己定的键）
  "run_id": null,                            // 新增；AG 侧表拿不到 ⇒ null，由 L2 回填
  "attempt": 1,                              // 自报值（权威值在 L2）
  "state": "completed|failed|cannot_start|ended_no_output|canceled",   // blocked 不是独立 state，见 X3 处置
  "reason_code": "E_...", "reason": "≤120 字自然语言",
  "executed_by_claimed": "chenzhengqi",      // 自报（权威值 L2.executed_by）
  "declared_delivered": true,                // 只是"我判断已交付"，判定权在 L3
  "artifacts": [{"path": "...", "sha256": "..."}],
  "selfcheck": [{"ac": "AC1", "ok": true, "evidence": "..."}],
  "staged_rulings": ["TSK-DEC-0636"],        // 回执只放 id，真值在裁决层（现成范式）
  "backend_binding": {
    "provider": "deepseek-official", "model": "deepseek-flash",
    "rule_id": "rt-tier-mid-cheapest",       // 新增：机判依据（原只有自然语言 reason ⇒ AC6 不可机判）
    "candidates_ref": "storages/step0/bind-20261127.jsonl"
  },
  "usage": {"prompt_tokens": 0, "output_tokens": 0, "cost_cny": 0.0, "partial": false},
  "price_snapshot_ref": "tools/price-reconcile.py#P@<sha8>",   // 2026-11-27 修正：原写 token-ledger.py#PRICES 该文件不存在（陈方锦批注 seq 91）。真源是 price-reconcile.py 的常量 P={hit,miss,out}；**该表经 TSK-DEL-0396 对账实测偏低约 34.7%，只能做相对比较，绝对金额以官方账单为准**
  "evidence_refs": ["reports/evidence/..."],
  "verification_ref": null,                  // 只放关联 id；签名在 L3
  "ts_start": "...", "ts_end": "..."
}
```

### 4.3 L2/L3 关键字段（只列在回执里被移出的）

| 字段 | 原在 | 现层 | 谁填 |
|---|---|---|---|
| `verified_by_ag` | L1 回执 | **L3 验收** | 第二席（禁 = L2.executed_by） |
| `executed_by`（权威） | L1 回执 | **L2 台账** | 台账门禁按 claimed + 侧表算 |
| `run_id` / `attempt`（权威） | L1 回执 | **L2 台账** | run-layer |
| `delivered`（判定） | L1 回执 | **L3 验收** | 验收席；L1 只有 `declared_delivered` |
| `cost_cny`（权威） | L1 回执 | **L2 台账** | INF 价格快照 + usage 回算 |
| `state=timeout/rejected` | L1 回执 | **L2 状态机** | 见 §5（`turn/end` 不产生这两个值） |

### 4.4 硬规则

1. `state=completed` 只表示**本轮执行结束**；是否交付看 `declared_delivered`，最终判定在 L3。
2. L1 回执**不得出现需要外部席才能给的字段**；拿不到就 `null` + 关联键，禁止占位假值。
3. `executed_by_claimed` 不得为 SUBAG；发起 AG 承担署名。
4. 取结果按 `task_id` 幂等：同一 `task_id` 多次 `result()` 返回同一终态。
5. 用量口径：`assistant/attempt` 无 usage（§8.2-4）⇒ 重试吃掉的部分不可复原，此时 `usage.partial=true` 并只报下限。
   **成本归因口径（陈方瑟批注）**：`partial=true` 的样本，`cost_cny` 只作**上界**、不进成本归因基线；
   归因只统计 `partial=false` 的样本，金额仍照实入账（不因不可归因就不记账）。

### 4.5 崩溃补偿（R3 最隐蔽点，必须实现）

冷启动补写的 `turn/end{reason:{kind:'interrupted'}}` 是 **seed 事件，永不 publish 到 `session/event`**
（`dsh-session:1272-1273`、`loop:1989-1993`）⇒ 插件**永久收不到**，该 turn 永久无回执。

⇒ 两条硬要求：
1. **写意图先行**：`claimed` 时先写一条 `state=pending` 的意图行（含 `session_id`/`turn`/`task_id`），`turn/end` 时改写终态；
2. **启动补偿**：插件启动时从 `seq 0` 扫所有会话的 `turn/end`，凡有意图行无终态行 ⇒ 补终态，**但必须按「跑没跑过」分流**（陈方瑟批注：原写法一律记 `cannot_start`，把「跑完但回执丢了」和「压根没跑起来」混成一类，成本归因失真 + 制造幽灵单）：

| 判据（意图行 + 会话证据） | 补偿终态 | `reason_code` | 进成本归因？ |
|---|---|---|---|
| 有意图行 + 该 turn 有 assistant/tool 记录 | `state=failed` | `E_NO_RECEIPT_AFTER_RUN`（跑过，回执缺） | **是**（用量可从上界估） |
| 有意图行 + 该 turn 无任何输出 | `state=cannot_start` | `E_CRASH_NO_TURN_END`（没跑起来） | 否 |
| 有意图行 + 已超 `sla.timeout_s` 且有输出 | `state=failed` | `E_TIMEOUT` | 是（计到超时点为止） |

**扫描边界（陈方锦批注 seq 92：原写「从 seq 0 扫所有会话的 turn/end」＝无界扫描、且状态权威性未定义）**：

1. **不做全量扫**：先读 `receipts.jsonl` 索引得出「有 `state=pending` 意图行、无同 `receipt_id` 终态行」的
   `session_id` 集合，只对这些会话回读其会话日志（不碰其它会话）；
2. **有界批次**：每次启动最多处理 200 条待补偿项，超出留到下一轮（记录 `compensation_watermark`）；
3. **权威性**：补偿行带 `source=compensation` + `compensation_epoch`（单调递增）；
   同一 `receipt_id` **只允许写入一次终态**，后续 epoch 发现已有终态一律跳过（不覆盖、不改写）；
4. **幂等判据（AC23）**：连续两次启动补偿，`receipts.jsonl` 行数与终态值均不变。

**禁止**：把「跑过但没回执」记成 `cannot_start`——那会让台账看不出该单花过钱，且 `--autopick` 会当成从未执行再派一次。

### 4.6 回执存哪：外挂台账，不能写进会话事件（A 核，硬约束）

已核：`Session.append()` 没有 `ignorable` 入口（`dsh-session/lib/index.js:1442-1462`），
持久化读路径对"未知且非 ignorable"的事件类型**直接抛 `SessionFormatUnsupportedError`**
（`dsh-session-persistence/lib/index.js:178-181`）——写时不报错、服务照跑，**下次加载该会话才炸**。

```
storages/step0/receipts.jsonl      键 = session_id + turn（同键末行为真值）
```

- 由插件在 `turn/end` 时写；会话内临时留痕只放 `tool/result.meta`，不新造事件类型；
- `result(task_id)` 查台账，返回 L1 快照 + L2/L3 关联状态。

**并发写与「末行为真值」的作用域**（陈方瑟批注：原文只写「同键末行为真值」，没规定并发写）：

- 写入必须 **append-only + `flock` 串行**（与本仓 `tools/mem-write.py` 同口径）；禁止 `read-modify-write` 整份重写。
- 「末行为真值」**只对同一 `receipt_id`（= `session_id`+`turn`+`attempt`）成立**；不同 `receipt_id` 各自独立，
  **禁止跨 id 取末行**——否则两个并发 turn 会互相覆盖终态（AC22 专测此项：N 并发写后行数必须 = N）。
- 读侧取数固定为：按 `task_id` 过滤 → 按 `attempt` 排序 → 同 `receipt_id` 取末行 → 再按 `attempt` 取最后一条终态。

---

## 5. 并发、幂等与生命周期

| 语义 | 规则 |
|---|---|
| 会话内 | turn 串行（DSH 现状）；一单至少一轮，**轮结束即回执**（不依赖会话输出解析） |
| 会话间 | 天然并行；派单层可并发多条 `dispatch` |
| 幂等 | `idempotency_key = task_id`：同一 task 重复投递 → 复用同一 run，不重复执行 |
| 超时 | `deadline_s` 到期 → `state=timeout`，并可 `cancel` |
| 取消 | `cancel(task_id)`：**没有内核级的逐单取消**（只有 `agent.cancel` 全会话 abort，idle 时 no-op）。⇒ 分两条路：①排队中的单用 `inbox.remove(messageId)`（**投递时必须记 messageId 到侧表**，否则做不到）；②在跑的单只能全会话 abort 再重投未完成单。已产生 artifacts 保留并标 `partial` |
| 重试 | 同一 task 新 run，`attempt+1`；旧 run 回执不覆盖 |
| 拒收 | 目标不可用（会话忙/席位不在）→ `state=rejected` + reason，**不得静默丢** |
| 顺序 | **只有 FIFO**（`start=0` 恒定）；只有 `prepend` 能插队；**无优先级/TTL/内容去重**（A 核，全部"未找到"） |
| 幂等 | 内核**没有幂等键**（`message.id` 重复是抛错而非去重）⇒ 幂等必须由本契约的侧表/台账实现 |
| 取消 | 只有 `agent.cancel(cause,{keepInbox})`；idle 时 no-op、首因生效；无 `turn.abort`/`inbox.claim`/`session.claim` 对外 API |
| 状态判读 | `agent.status` 只有 `idle|running`，一次 `running` 跑完整队列 ⇒ **不能用 status 表达"某单在跑/跑完"**，必须用 `claimed` + `turn/end` + `hasPending` |

### 5.1 状态枚举归一（R2 核出的现存冲突，必须先归一再实现）

实测：现网台账 **20 个状态值**（closed 410 / open 175 / ruled 144 / pending 130 / blocked 124 / executed 64 / done 54 / canceled 45 / rejected 23 / verified 17 …），
**45.4%（552/1218 条）不在本契约原定的 5 态内**。原 5 态设计因此不可用，改为三层各自独立枚举：

| 层 | 枚举（本契约定义，不再新增） |
|---|---|
| L1 执行态 `turn_state` | `completed / blocked / canceled / cannot_start / ended_no_output / failed` |
| L2 任务态 `task_state` | 沿用台账现状 20 值 + 门禁 CANON（`task-gate.py:67-72`），**本契约不发明新值** |
| L3 验收态 `accept_state` | `pending / verified / rejected / waived` |

三处同名冲突及处置：

1. `canceled`（台账/契约）vs `cancelled`（`run-layer.py:31`，两种现网都有）⇒ **统一 `canceled`**，CANON 加 `cancelled → canceled` 归一；
2. `rejected` 双义：投递拒收（L1）vs 核验打回（L2/L3，有 `rejected→proposed` 合法边）⇒ L1 改名 `cannot_start`，`rejected` 只保留"核验打回"义；
3. `completed` 三义（turn 结束 / run 结束 / 已交付）⇒ L1 只表"本轮结束"；run 层"无结果文件"改 `ended_no_output`；"已交付"归 L3 `verified`。

---

## 6. 后端绑定（能力协商四段）

```
① 需求声明  task_card.capacity（tier / ctx_need / cost_ceiling / latency_need / needs）
② 供给快照  INF 接口返回带 TTL 的候选：{backend, tier, ctx_window, cost_per_1k, free_slots, healthy, as_of}
             ⚠️ **前提（R3 核）**：该接口**当前不存在**。现有 `infra-health` 是批检快照，无 TTL/无单价/无槽位。
             ⇒ 阶段一用静态价目表（`token-ledger.py:108-118`）+ 保守降级；阶段二由 INF 出 `/health/capacity` 接口（须建单）
③ 绑定决策  执行器在请求前按①②选，产出 backend_binding（每任务选一次，任务内固定）
④ 留痕      绑定落 request/header（DSH 自动）+ receipt.backend_binding + 台账
```

**纪律**：

1. 快照带 `as_of`，超 TTL 必重取；取不到 INF 时按保守默认降级（**不得默认挑最贵**）。
2. 上下文连贯性只归 AG；INF 只给候选，**不指定会话**。
3. 选定频率：**每任务一次**，任务内固定；失败（`agent/request-error`）允许**重绑一次**，重绑须记入 receipt。
4. 禁止通过改全局配置来选后端（`selectModel` 的 `saveSelection` 会写生产配置，已实测）。
5. **成本白名单必须插件自建**（已核 B）：宿主对 `agent/request` 返回的 provider/model **只校验非空与 adapter 存在**，`NO_ADAPTER` 还会被吞掉，**不校验价格**。⇒ 超 `cost_ceiling` 的候选必须由插件自己拦。

---

### 6.5 产能查询接口（派单前必查；总裁 2026-11-27：「AG 状态接口还是不好用」）

**问题实证**：2026-11-27 派核验给陈正齐，他 turn 343 无 turn/end、网关判 `running=False`，
我从外部看不出他是「在跑」还是「死了」，只能靠等 45 分钟 + 反复问 —— 派单决策缺一个可查询的入口。
同类问题：职务产能没有接口，测试席实际只有 1 个 AG，单点拥塞时整条测试线停，派单方事先看不到。

**接口（已落地 `tools/ag-capacity.py`，判据可复算）**：

```
输入：席位/分身（ag_id / clone_id / dsh_title / 中文名四种写法都可）或 职务关键字
输出（每行一个 AG）：
  verdict ∈ 可接单 | 可接单(有队列) | 可接单? | 在跑 | 积压 | 拥塞 | 不可用
  detail       判定依据（在跑/空闲 + 压 N 卡 / M 对话）
  cards[]      台账未收口卡（open/in_progress）
  chats[]      未回对话（chats.jsonl 末行非 replied）
  role_capacity 同一职务有几个 AG（=1 ⇒ 标「单点」）
退出码：0 至少一个可接单／1 全忙或全无会话／2 参数错
```

**判定口径（写死，避免各人各判）**：

| 条件 | verdict |
|---|---|
| 会话探测失败 / 无会话 | 不可用 |
| 有 live turn 且（未收口卡 ≥3 或 待回对话 ≥2） | 拥塞 |
| 有 live turn | 在跑 |
| 空闲且未收口 ≥3 | 积压 |
| 空闲且有未收口卡/待回对话 | 可接单(有队列) |
| 空闲、无积压、最近一轮非正常结束 | 可接单?（需人判） |
| 空闲、无积压、最近一轮 completed | 可接单 |

**派单纪律（与 §7 并列的硬规则）**：派单前必须跑一次产能查询并把 `verdict` 写进派单说明；
`拥塞/不可用` 的席位不得作为唯一执行者（要么排队并给时限，要么换席或上台改派）。

## 7. 入口 I/O（R3 评审后重写；原五行表格作废）

总裁批注 seq80：「每个入口的输入输出行为，没有规定」——**成立**。原 §7 只有一句分流判据，没有入参/出参/幂等/失败归属。

### 7.1 载体优先级（判"这是任务"的唯一依据，按此顺序判定）

```
L0  source.rpcId = "dispatch:<task_id>:<attempt>"       ← RPC 入口唯一可靠载体（耐久 + 可审计 + 天然幂等）
L1  source.kind  = "step0-dispatch" + source.taskId      ← 仅自建 dispatcher（插件工具）可写
L2  content[0].text 首行 "TASK: <task_id>"               ← 兜底（GUI / session_send）；判据钉死"只在 user/message 上判"
L3  以上全无 ⇒ 对话（不产回执、不进任务状态机）
```

**现状事实**：全仓已有的唯一先例是 `auto-dispatch.py:105-120` 的 `requestId='dispatch-<ts>'`；
`run-layer` 走 `dsh-rpc.mjs:223` 的 `requestId='req-'+uuid`，与 GUI **完全同形** ⇒ 插件分不出"人发的"与"run 层派的"。

### 7.2 六个入口的 I/O 契约

| # | 入口 | source.kind | task_id 载体 | 可观测挂点 | 能上游拒收? | 回执形态 | 失败表现 |
|---|---|---|---|---|---|---|---|
| E1 | GUI 用户输入 | `user`（rpcId=客户端 uuid） | **仅 L2**（正文 `TASK:` 标记） | `agent/inbox/*`、`agent/pre-step` | **否**（唯一拒收闸口是 `pre-step`，会吞单） | `turn/end` → `receipts.jsonl`（L1） | HTTP 拒 vs 入队不跑**同形**，只能靠"回执缺失 + `ack_deadline_s`"暴露 |
| E2 | 引擎内调度 `dsh-schedule` | `schedule` | L0/L2（看 `reminder_prompt` 里有无 TSK） | 同上 | 否 | 同上 + schedule delivery 记录 | `stopping` 时**静默 return**（`schedule:1576-1577`，不投不报） |
| E3 | 外部 cron / `auto-dispatch.py` | `user` + `rpcId='dispatch-<ts>'` | **L0 天然满足**（改成 `dispatch:<task>:<attempt>` 即可） | 同上 | 否 | 同上 | HTTP≠200 只写日志（`:129-136`），**投递失败无台账** |
| E4 | `session_send` | `session-mail` | **仅 L2**；且 N 条**合并成 1 条**（`dsh-session-mail:317-343`） | 同上 | 否 | 1 个 turn 可承载 N 卡 ⇒ **做不到一卡一回执** | `E_TARGET_UNRESOLVED`；3 次失败进 `dead.jsonl` |
| E5 | SUBAG 回投 | `agent-message` / `subagent-settled` | 无 task_id，但有 `senderSessionId` 可反查父侧表 | 同上 | 否 | **不得产任务回执**（是子结果，不是新单） | `ACTIVATION_CLOSING` |
| E6 | `run-layer` | `user`（与 E1 同形） | **仅 L2** 现状；改 `dsh-rpc.mjs:223` 一行 → L0 | 同上 | 否 | run 行 + result 文件 + outbox（三处 → G3） | 5 类 `cannot_start` |

### 7.4 C6 逐字段映射表（R3 要求，禁止两套并存）

| 契约 L1 字段 | outbox 旧字段 | run.result 旧字段 | check-receipt.py | 口径 |
|---|---|---|---|---|
| `artifacts` | `deliverables` | `artifacts` | `artifacts` | 统一 `[{path,sha256}]`；`deliverables` 作别名读入 |
| `state` | `status` | `done` | — | L1 六值枚举（§5.1） |
| `open_items` | `blocked_by` | `blocked_by` | — | 统一 `open_items`，`blocked_by` 读入映射 |
| `selfcheck` | `acceptance_selfcheck` | — | `acceptance_selfcheck` | 保留原名作为别名 |
| `summary` | `summary` | `summary` | `summary` | 一致 |
| `verification_ref` | — | — | — | 只放 L3 关联 id |
| `usage` | — | — | — | 新增（价格快照 + partial 标记） |
| `backend_binding` | — | — | — | 新增（rule_id + candidates_ref） |
| `ts_start/ts_end` | `finished_at` | — | — | 统一 `ts_*`（RFC3339） |

### 7.3 硬规则

1. **判据合并（修 X1）**：任务判定**只看载体**（L0/L2 命中）。"缺侧表行" ≠ 对话，而是"已判定为任务但 dispatch 未落账" ⇒ 记 `cannot_start`，**不产交付回执**；原 §3.1「缺侧表=对话」作废。
2. **不得在 GUI 入口拒收**（R3 建议）：拒收只能靠 `pre-step` reject，代价是消息既不 `discarded` 也不进 `user/message`，必须自己 `prepend` 回队列。GUI 消息一律放行，只按载体归类。
3. **入队 ≠ 受理**：`agent/inbox/*` 能看见 5/5 个入口，但"看见"不等于"判得出"；`ack_deadline_s` 到期仍无 `claimed` ⇒ 判 `not_acked`（对外，不算失败单）。
4. **E4 的结构缺陷写进风险**：`session_send` 合并 N 条 ⇒ 需跨席改 `session-mail` 才能一卡一回执；未改前 `dispatch` 不得走 E4 派任务。
5. **E5 只归类不拦**：回投按 `senderSessionId` 关联父侧表 `task_id`，写"子结果"记录，不新开任务。
6. **失败归属**：拒收/丢单由**发起 AG** 负责追（不敢把责任推给入口）；台账侧只记事实（§5.1 L2 状态）。

## 7.5 接口时序图（S1–S5，回应总裁批注 84）

> 五张图覆盖「正常、要澄清、要取消、进程崩了、跨层取键」五种情形。图只画**契约规定**，
> 不画实现细节；实线 = 必发生，虚线 = 按需触发。生成脚本 `tools/gen-step0-sequence.py`（可重跑，改文字即改图）。

### S1 主链：dispatch → 执行 → L1 回执 → L3 验收

![S1 主链：dispatch → 执行 → L1 回执 → L3 验收](reports/evidence/step0-plugin/diagrams/seq-main.png)

- 口径：`dispatch` 只到「已受理」，**终态只由 L1 回执或补偿扫描确定**，调用方不猜。
- 一个 `task_id` 在同一 turn 内只产出一份 L1 回执；`→closed` 必须第二席（L3），AG 不签自己。

### S2 中间态回路：ask（补 G1）

![S2 ask 中间态回路](reports/evidence/step0-plugin/diagrams/seq-ask.png)

- 长任务不许静默等超时：`ask` 不带新 `task_id`，只增 `attempt`；`blocking=false` 时 AG 可继续干可并行部分。
- C5 裁决：**受理后不许返回拒绝**——要拒就在 `dispatch` 当场拒。

### S3 取消与竞态：cancel 是请求不是保证

![S3 取消与竞态](reports/evidence/step0-plugin/diagrams/seq-cancel.png)

- `cancel` 返 `cancelling`；只有收到回执（或 S4 补偿扫描）才转 `cancelled`。
- **G2 的补法就是这条取消边**：不写台账取消边，幽灵单会被 `--autopick` 再派一次。

### S4 崩溃补偿：seq-0 写意图，扫尾补终态

![S4 崩溃补偿](reports/evidence/step0-plugin/diagrams/seq-sweep.png)

- 依据：`turn/end{interrupted}` 是种子事件、从不发布 ⇒ 只能靠 AG 自己写的 seq-0 意图行兜底。
- 补偿回执标 `source=compensation`，与 AG 自出回执区分，审计可分辨。

### S5 会话↔任务侧表：什么时候写、谁读

![S5 会话↔任务侧表](reports/evidence/step0-plugin/diagrams/seq-side.png)

- `agent/request` 与 `agent/pre-step` **都读不到 `task_card` 原文**，不落侧表就只能靠正文首行 `TASK:`
  文本约定（L2 载体，可被用户输入伪造）⇒ 所以决定「用哪个后端」的字段必须同段落表。

## 8. 挂点映射（插件实现，不改上游）

| 契约条目 | 挂点（`dsh-agent-loop`） | 说明 |
|---|---|---|
| §3 投递身份校验、§7 入口统一 | `agent/inbox/inserted|claimed|spliced|discarded` | 无 task_id 的入队 → 标记对话 |
| §5 一单一轮、§4 回执 | `turn/start` / `turn/end` | turn/end 产出 receipt |
| §6 后端绑定 | `agent/request` waterfall | 返回 `{provider, model}`，天然留痕于 `request/header` |
| §3 context_spec 装配 | `agent/pre-step` waterfall | 可 `enter`/`reject` |
| §6 失败重绑 | `agent/request-error` | 重选一次并记录 |

### 8.1 插件实现的三条实测约束（B 核，必须遵守）

1. **注册顺序即执行顺序**：`ctx.on("agent/request", (p,next)=>…)` 按注册先后执行，**先注册=最外层**；要抢在其它插件之前必须 `{prepend:true}`。
2. **必须 `await next()` 再合并**：不调 `next()` 等于截断内层与宿主 fallback；不 await 就返回会冲掉 adapter 的 `reasoningEffort/maxTokens` 默认值（会被 `UNSUPPORTED_REASONING_EFFORT` 拒）。
3. **生效必须重启**：无热装通道；上线路径 = 包放进 profile `node_modules/@vcompany/` → `cordis.patch.yml` 加 `insert` → `tools/dsh-config-apply.sh`（含 `systemctl --user restart dsh-02-web`）→ 失败自动回滚。

另：`dsh-plugin-gate.py` 对"无 `lib/client.js` 的宿主插件"**整段跳过**（只跑 C9），返回 `ok:true` 但 C1–C6 未执行 —— 真实装配只能靠 `dsh-config-apply.sh --dry-run` 的 3099 隔离实例。

### 8.2 内核语义（A 核，真日志反证）

1. **一单一轮是内核原生语义**：`dsh-agent-loop/lib/index.js:103-111` —— `next-turn` 队列每次 claim **恰好 1 条**（`mutate("next-turn",0,1,…)`），后续 step 只吃 `next-step`。真日志：某会话 turn3 期间排队 3 条，turn4/5/6 **各 claim 1 条**。
2. **`task_id` 的携带方式**：只能塞 `UserMessage.source` 自定义 kind（**不能复用 `kind:'user'`；`kind:'plugin'` 已弃用会拒读**）。核不到任何一等字段（见 §3.1）。
3. **`turn/end` 只有 `{turn, reason}`**，`reason.kind ∈ completed|blocked|aborted(user|parent|hook|disposed|legacy)|error|max-tokens|interrupted|forked`。
4. **用量口径缺口**：`usage` 只在 `assistant/message`；`assistant/attempt` **无 usage** ⇒ 被重试吃掉的 token **无法复原**，成本只能报"下限值"并在回执标注。
5. **静默吞单点**：`agent/pre-step` 里 `reject` 会让已 claim 的消息"既不 discarded 也不进 user/message"，turn 以 `blocked` 结束 ⇒ 回执侧**必须把 `blocked` 当失败单**，并照官方范例把同批消息 `prepend` 回队列。
6. **可重放性**：`agent/inbox/spliced` 是唯一落盘的 inbox 事件（含 `{target,start,removedCount?,inserted,outcome?}`）；`inserted/claimed/discarded` 都是进程内广播、**不落盘**，`claimed` 是唯一的 message→turn 绑定。
7. 可用挂点（全公开 API）：`agent/created`、`agent.followup`（或 `session/prompt` RPC）、`agent/inbox/claimed`、`session/event`（turn/end + user/message + usage）、`agent/turn-stopping`、`agent/pre-step`。

---

## 9. 验收判据（可机判，逐条）

| # | 判据 | 反例（必须红） |
|---|---|---|
| AC1 | 投递无 `task_id` ⇒ 不产生 receipt、不写台账 | 无 task_id 也写了一条回执 |
| AC2 | 同一 `task_id` 重复投递 ⇒ 返回**同一** `run_id`（`reused:true`），不产生第二个 run（原写"run 数=1"，与 RPC requestId 幂等口径冲突） | 重复执行两次、或返回不同 run_id |
| AC3 | `turn/end` 必产 receipt 且 `executed_by_claimed` 非空非 SUBAG（原写 executed_by，L1 无该字段） | receipt 缺 executed_by_claimed |
| AC4 | `result(task_id)` 幂等，两次调用终态一致 | 两次返回不同终态 |
| AC5 | L1 `state=completed` 但 `artifacts` 空 ⇒ `declared_delivered=false`；L3 交付判定另算 | completed 即当交付 |
| AC6 | `receipt.backend_binding` 与最近一条 `request/header` 一致；无 header 行时以 `rule_id` + `candidates_ref` 可复算（header 只在 initial/change 落，不能强求逐轮） | 两者不一致且不可复算 |
| AC7 | 取不到 INF 快照时不得选中"最贵档" | 降级挑了最贵 |
| AC8 | **L3 验收层**：`acceptance.verified_by_ag ≠ ledger.executed_by`（原挂在 L1 回执上，回执里没有该字段 ⇒ 恒红，已移层） | 自签 |
| AC9 | 超时/取消后终态唯一且不被后续轮次覆盖 | 终态漂移 |
| AC10 | 载体命中任务但侧表无行 ⇒ `cannot_start` 且不产交付回执（"缺侧表=对话"已废，见 §7.3-1） | 无侧表也回了"任务完成" |
| AC11 | 绑定候选超 `cost_ceiling` ⇒ 插件拦截并降级 | 选中超预算后端且无告警 |
| AC12 | `turn/end` 的 reason=blocked ⇒ 回执 `state=failed` + `reason_code=E_BLOCKED`，且同批消息 `prepend` 回队列 | blocked 记成完成、消息丢失 |
| AC13 | 重试导致 usage 缺失 ⇒ 回执 `usage.partial=true` 并报下限值 | 报精确用量（不可复原却当精确） |
| AC14 | L1 回执里出现 `verified_by_ag`/权威 `executed_by`/权威 `run_id` 任一 ⇒ 红 | 把验收字段塞回回执 |
| AC15 | L1 `state` 落在 §5.1 六值内；出现 `timeout`/`rejected`（L2 语义）⇒ 红 | 用执行态表达任务态 |
| AC16 | L1 回执含 `session_id`+`turn`+`receipt_id` 三个键 | §4.1 定的存盘键缺字段 |
| AC17 | 同一 `task_id` 的 `spec_hash` 变化 ⇒ 拒绝执行并记 `cannot_start` | 卡被改后仍执行旧判据 |
| AC18 | 契约面 6 动作每个都能一句话说清「调用方/失败责任/幂等键」 | 说不清的动作留在契约面 |
| AC19（**未激活**：`blocked_by=TSK-DEL-0609`） | 取消后 5 秒内台账出现指向 `canceled` 的**边**（`task-gate.py:74-107` / `task-update.py:122-143` 现状均无此边 ⇒ 依赖 `TSK-DEL-0609`；边补上后本条自动可机判） | 取消后台账仍 in_progress |
| AC21 | `ask` 受理后 AG 能发问并收到答复，`task_id` 不变、`attempt` +1（依赖 `TSK-DEL-0611`） | 发问另开新单、或没有答复回路 |
| AC22 | `receipts.jsonl` 并发写不丢行：N 个进程各写 1 行，行数 = N（flock 串行） | 并发写后行数 < N |
| AC23 | 补偿幂等：连续两次启动补偿，`receipts.jsonl` 行数与终态值不变（§4.5 边界 4） | 第二次补偿又写一行/改了终态 |
| AC20 | `result(task_id)` 的返回值能在 `receipts.jsonl` 找到同一末行（G3 单真值） | 三通道给三个不同结论 |

---

### 9.1 AC 执行口径（谁跑 / 跑什么 / 怎么判）——陈方瑟批注「20 条 AC 无一条说谁跑、退出码」

| AC 组 | 执行者 | 命令 / 探针 | 通过判据（退出码） | 证据落点 |
|---|---|---|---|---|
| AC1–AC6、AC16–AC17（投递与回执结构） | 陈正齐（测试席） | `python3 tools/_test-step0-dispatch.py --case ac1..ac6` （待建，`TSK-DEL-0612`） | 全绿 `rc=0`；任一红 `rc=1` | `reports/evidence/step0-plugin/ac-run-<ts>.jsonl` |
| AC7、AC11（能力平面与成本上限） | 陈正齐（测试席） | 同上 `--case ac7,ac11`（构造 INF 快照缺失/超 ceiling） | `rc=0` | 同上 |
| AC8（L3 验收层） | 陈方锦（跨项评审席） | `python3 tools/closes-validator.py --validate --last 20` + 人读 `verified_by_ag ≠ executed_by` | `rc=0` 且无不一致行 | `reviews-site/data/closes.jsonl` |
| AC9–AC10、AC12–AC13（终态唯一/载体/blocked/usage） | 陈正齐（测试席） | `--case ac9..ac13` | `rc=0` | 同 AC1 组 |
| AC14–AC15（分层红线） | 陈方瑟（QA 席） | 静态扫描回执样例：出现 `verified_by_ag`/`run_id` 权威字段即红 | `rc=0` | `reports/evidence/step0-plugin/ac14-scan.jsonl` |
| AC18（接口可解释性） | 陈方源（需求席） | 人读 §1.1 六行，每行须有「调用方/失败责任/幂等键」 | 六行齐全（评审签字） | 评审台批注 |
| AC19、AC21（依赖 G2/G1 补实现） | 陈正飞（开发席）→ 陈正齐复跑 | `--case ac19,ac21`（G2/G1 落地后才可跑） | `rc=0` | 同上 |
| AC20（G3 单真值） | 陈正齐（测试席） | `--case ac20` | `rc=0` | 同上 |
| AC22（台账并发写） | 陈正齐（测试席） | 并发脚本 N=20 各写 1 行后核行数 | 行数 = 20 `rc=0` | 同上 |

**AC19 原「自报可判」已废**：判据只读**台账实际边**与**回执实际行**，不采信 AG 自报字段（陈方瑟批注 §9 指出 AC19 自报不可判）。

**未激活项与门禁口径（陈方锦批注 seq 94：含永假项的判据表 = 判据成了摆设）**：标「未激活」的 AC 不进「全绿才可交付」门禁，
但必须写死**激活条件**（依赖单关闭 + 对应 case 可跑）。当前未激活：AC19（待 `TSK-DEL-0609`）、AC21（待 `TSK-DEL-0611`）。
门禁输出必须把「未激活 N 条」单独列一行，不允许默认跳过、也不允许口径合并成 pass。

## 10. 本契约不做的事

1. 不 fork 上游（908 文件只读锁）；
2. 不在接口里暴露后端品牌（只暴露能力需求）；
3. 不用 `session_id` 当任务身份；
4. 不改 `clones.json` / `agnet.yaml`；
5. 不引入 A2A 传输（只借概念：Task 状态机、contextId 分组、Agent Card ≈ roster）。

---

## 11. 留缝（长期：智能组装 + 记忆召回）

```
缝1  task_card.context_spec（可空）→ 将来填智能裁剪指令
缝2  agent/pre-step 的上下文装配钩子 → 将来换 assemble_context() 实现
缝3  receipt.result_ref → 将来指向"上下文包快照"，支持复算回放
```

---

## 12. 变更记录

| 日期 | 变更 | 依据 |
|---|---|---|
| 2026-11-27 | V1 草案建立 | §讨论记录 §9–§13；总裁授权 11:24 / 11:28 |
| 2026-11-27 | V1.1：回填 B 的实测（插件 API、顺序坑、成本白名单）；新增 §3.1 会话↔任务侧表；新增 AC10/AC11 | `reports/evidence/step0-plugin/B-plugin-hook-feasibility.md` |
| 2026-11-27 | V1.2：回填 A 的内核语义（一单一轮原生、`turn/end` 字段、回执须外挂台账、FIFO 无优先级/幂等、status 不可判单、blocked 吞单、usage 缺口）；新增 §4.1、§8.2、AC12/AC13 | `reports/evidence/step0-plugin/A-inbox-turn-semantics.md` |
| 2026-11-27 | V1.3：按 R1/R2/R3 三席评审重写——§1 对外 6 动作 + A2A 映射 + C1–C8 裁决 + §1.5 三个 P0 缺口；§3 补 19 字段；§4 拆三层（22/19/13）+ §4.5 崩溃补偿；§5.1 状态归一；§7 入口 I/O 六入口 + 载体 L0–L3 + §7.4 字段映射；AC 返工 6 条、新增 AC14–AC20；修 X1–X7 自洽性缺陷 | `review-R1/R2/R3-*.md` |

---

## 附A 总裁批注答复表（IPD 第②步，作者答复）

> 批注来源：评审台 `annotations.jsonl` seq 80–84（2026-11-27，severity 中；84 为 14:43 新增「缺少时序图」）。
> 答复人：陈小九-CTO（作者）。**复核基线 = `sha256:ae8f86d1…`（即 R4 陈方锦的复核对象）**；其后仅两处措辞修正（§4.2 字段计数 22→23、本基线行措辞），逐条见变更记录，无实质变更。为避免自引用每改一次就过期，**当前哈希请现算 `sha256sum`，本行不再写死**；原写 `323651ae` 是附A 追加前的中间版本，已作废。
> **机制缺口（已修 2026-11-27）**：`review-flow.py respond` 原只认 `submit` 通道登记过的 seq，评委从评审台 UI 直接落盘的批注不在 state 里（实测 `ValueError: seq 81 not found`）。现改为「按需认领」：state 缺失时从 `annotations.jsonl` 认领并标 `adopted=true`；本表保留作为人读副本。

| seq | 批注（摘要） | 裁决 | 改在哪 | 证据 |
|---|---|---|---|---|
| 80 | 每个入口的输入输出行为没规定 | **成立** | §7 全量重写：六入口 I/O 表（GUI/引擎调度/外部 cron/session_send/SUBAG 回投/run-layer）+ 载体 L0–L3 + §7.4 字段映射表 | R3 §③ 实测：5/5 入口可在 `agent/inbox/*` 观测，但**现状结构性可判 task_id 的入口 = 0/5**；改 `dsh-rpc.mjs:223` 一行后 2/5 |
| 81 | 参照 A2A 做完整接口列表并与 run_layer 合并 | **成立** | §1 重写：对外 6 动作 + 内部运维面 + A2A 8 方法映射 + C1–C8 冲突裁决；§1.5 三个 P0 缺口 | R1 实测：接口全集 **60 条**（已实现 51 + 新增 9），缺口 12，与 run_layer 冲突 8 处；`result` 同名不同键等三处同名冲突 |
| 82 | 任务类型/SLA/QoS 字段在哪 | **成立** | §3 `task_card` 补 **19 字段**（task_type/priority/SLA×4/QoS×3/exec×4/spec_hash/dedup_key/context×4）；§3 约束 3 写明"决策字段必须同时落侧表" | R2 实测：`task_type`/`exec_mode`/并发上限/回退策略**全层皆无**；SLA 只在 run 层（`run-layer.py:1530`） |
| 83 | 回执带第二席校验，AG 内无法闭环 | **成立且更严重** | §4 拆三层：L1 运行时 22 字段（AG 内可填满）/ L2 台账 / L3 验收；`verified_by_ag` 移 L3，L1 只留 `verification_ref`；AC8 随之移层 | R2 实测：§4 硬规则原写着"执行者不得填"，AC8 却当回执级机判 ⇒ 恒红；台账真校验在 `task-gate.py:657-663` 的 `→closed` 边 |

| 84 | 缺少接口协议使用时序图 | **成立** | 新增 **§7.5 接口时序图 S1–S5**（主链/ask 回路/取消竞态/崩溃补偿/侧表时机），图由 `tools/gen-step0-sequence.py` 生成可重跑；评审台已支持图片渲染（`md2html.py` 新增 `![alt](path)` → `reviews-site/assets/` 并自适应宽度） | 图见 §7.5；五张 PNG 落 `reports/evidence/step0-plugin/diagrams/`，页面实测 5 张图全部加载 |

**未答复/转出项**：无。三席评审提出的其余问题（X1–X7 自洽性、5 条不可实现、AC 返工 6 条）已在 V1.3 正文修正；P0 缺口 G1/G2/G3 需建单实现，不在本契约内闭环。
| 2026-11-27 | V1.3 复核后修（R4 陈方锦指出）：§4.2 字段计数 22→23（实测顶层键 23）；附A 基线哈希写清「复核基线 ae8f86d1 / 现 1f609535」 | `reports/evidence/step0-plugin/REV-R4-复核-陈方锦.md` |
| 2026-11-27 | 新增 §7.5 接口时序图 S1–S5（回应批注 84）；`tools/gen-step0-sequence.py` 可重跑 | 批注 seq 84 |
| 2026-11-27 | V1.5：按陈方瑟批注（seq 85–89）改 5 处——①§9.1 新增 AC 执行口径表（执行者/命令/退出码/证据）②AC19 改可机判并新增 AC21/AC22 ③§4.5 补偿按「跑过/没跑/超时」分流 `reason_code` ④§4.6 补并发写与「末行为真值」作用域 ⑤§4.2 补 `usage.partial` 成本归因口径；§1.5 补承接单 `TSK-DEL-0609/0610/0611`+owner+AC | 评审台 seq 85–89 |
| 2026-11-27 | V1.6：按陈方锦批注（seq 90–94）改 5 处——①§3.1 侧表改 `(session_id,turn)` 键 + `primary_task_id`/`task_ids[]`，解「一对一 vs 一 turn N 卡」矛盾 ②`price_snapshot_ref` 改为真源 `tools/price-reconcile.py#P@<sha8>` 并标注该表实测偏低 34.7% ③§4.5 补偿加四条边界（索引驱动/200 条批次/epoch 权威性/幂等）+AC23 ④新增 §5.3 ask 生命周期 ⑤AC19/AC21 标「未激活」并写死门禁口径 | 评审台 seq 90–94 |
| 2026-11-27 | V1.7：①新增 §6.5 产能查询接口（`tools/ag-capacity.py`，判定口径表 + 派单前必查硬规则）②口径写死：**stage 表示阶段、不表示席位职责；席位产能与归属按 `owner_seat` 归集，不按 stage**（陈方瑟 2026-11-27 建议入档）③编制副本清理：手写名单从 AGENTS.md 删除，改指针；新增 `tools/roster-consistency.py` 查 5 类漂移 | 总裁 2026-11-27「编制表还有多份么」+ 陈方瑟批注 |
