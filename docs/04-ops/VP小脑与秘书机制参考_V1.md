> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# VP 小脑与秘书机制参考 · V1

> **读者**：其他 AI / 自动化代理 / 运维脚本  
> **项目**：虚拟公司 v1（`/home/cx/vcompany`）  
> **编制**：陈小五-VP · 2026-06-14  
> **关联 OR**：`OR-VP-ROUTINE-001` · `OR-EVOL-001` · `AR-COMP-VP-CONSOLE-001`  
> **架构元素**：经营控制与巡检台 = **vp-console**（L2 管理面）；本稿「小脑」= 该元素的 M0 实现口语。脚本名 `vp-cerebellum.py` 保留，**不是**公司级元素 id。  
> **调度边界**：DAG 推进 / `auto_vp_m0` / `wo_advance` / `m0_roster` 归 **AR-COMP-SCHEDULER-001**（见 `M0-调度方案组件设计_V1.md` · ISSUE-20260621-003）。vp-console **只读 scheduler 快照 + escalate + write_wake**。  
> **工单**：`WO-OR-CEREBELLUM-SEC-01`

---

## 1. 一句话

**脑干**（零 TOKEN）感知环境 → **小脑**（零 TOKEN）规则巡检与过滤 → 必要时写 **wake** 唤醒 **大脑**（Cursor，有 TOKEN）；**秘书**（本地 Ollama，零 metered）在小脑每轮异步做语义只读审核，写待办、**不唤醒大脑**。

---

## 2. 三层架构

```text
┌─────────────────────────────────────────────────────────────┐
│  大脑（Brain）· Cursor IDE 会话 · 陈小五-VP                  │
│  触发：用户消息 / stop-hook 读 .vp-brain-wake / debate_tick   │
│  成本：Cursor 订阅 TOKEN                                      │
└───────────────────────────▲─────────────────────────────────┘
                            │ .vp-brain-wake（升级时才写）
┌───────────────────────────┴─────────────────────────────────┐
│  小脑（Cerebellum）· scripts/vp-cerebellum.py  ← 元素 vp-console   │
│  每 poll_interval_sec 读 stem → 例行巡检 → 调 scheduler tick → 读快照 │
│  → 秘书 tick → 过滤 → 必要时 write_wake                             │
│  成本：0 云 TOKEN                                             │
└───────────────────────────▲─────────────────────────────────┘
                            │ data/.vp-stem-state
┌───────────────────────────┴─────────────────────────────────┐
│  脑干（Brainstem）· scripts/vp-brainstem.sh                  │
│  每 900s 写 stem（gateway/日计划/互搏队列/GO 队列/Ollama）    │
│  成本：0 TOKEN                                                │
└─────────────────────────────────────────────────────────────┘

侧挂：秘书（Secretary）· vp_secretary_lib + Ollama qwen2.5:7b
      挂在小脑 tick 内，只写 .secretary-todos.json
```

| 层 | 进程/脚本 | 真源配置 | 输出 |
|----|-----------|----------|------|
| 脑干 | `vp-brainstem.sh` | — | `data/.vp-stem-state` |
| 小脑 | `vp-cerebellum.py` | `data/vp-cerebellum-config.json` | `data/vp-cerebellum.log`、可选 `.vp-brain-wake` |
| 秘书 | `vp_secretary_lib.py` | 同上 `secretary.*` | `data/human-vp/.secretary-todos.json` |
| 大脑 | Cursor Agent | `docs/恢复记忆_陈小五.md` 等 | 会话 + 落盘交付 |

---

## 3. 脑干（Brainstem）

**路径**：`scripts/vp-brainstem.sh`  
**日志**：`data/vp-brainstem.log`  
**周期**：900 秒（15 分钟）

### 3.1 采集项

| 字段 | 含义 |
|------|------|
| `plan_file` / `plan_status` | 日计划文件与「已批」状态 |
| `gateway` | OpenClaw gateway（systemctl + `:18789/health` 兜底） |
| `ollama_ok` | 本地 Ollama `:11434/api/tags` 是否可用 |
| `charter_vcompany` / `charter_inbox` | Charter 是否在仓内 / inbox |
| `vcompany_docs_mtime` | `docs/` 最新 mtime |
| `debate_queue` | `vp-debate-queue.jsonl` pending 摘要 |
| `go_queue` | **完整嵌入** `data/vp-go-queue.json`（小脑读 GO 真源） |

### 3.2 纪律

- **不写 wake**（日计划「已批」只 touch `.vp-plan-approved-seen-YYYYMMDD`，交给小脑 `plan_newly_approved` 过滤一次）
- 总裁休息 `12:00–14:00` 跳过 plan 相关 wake 标记

---

## 4. 小脑（Cerebellum）

**路径**：`scripts/vp-cerebellum.py`  
**配置**：`data/vp-cerebellum-config.json`  
**PID**：`data/.vp-cerebellum.pid`  
**日志**：`data/vp-cerebellum.log`  
**上次指纹**：`data/.vp-cerebellum-last.json`

### 4.1 每轮 tick 顺序

1. `purge_invalid_wake` / `reclaim_stale_unconsumed_wake` / `reconcile_stale_wake`
2. 读 `data/.vp-stem-state`
3. `vp-milestone-sync.py`（门径同步）
4. **`vp_routine_lib.tick`** — 团队健康、规范、进展、调度器探针（0-LLM，**不**推进 DAG）
5. **scheduler 边界（M0）** — subprocess `wo-agent-executor-tick.py`（agent_executor + auto_vp_m0）；`wo_advance` / `m0_roster` **目标迁出**至 SCHEDULER（ISSUE-003）。vp-console 读 `data/ops/wo-agent-executor-last-tick.json` 的 `needs_wake`
6. **`probe_wo_and_scheduler`** — spawn_fail、超期 WO 等**观测**（与 wo_advance 推进分离）
7. **`tick_vp_secretary`** — 秘书层（见 §5）
8. 判定是否 **escalate** → 写 `.vp-brain-wake` 或 `debate_tick`

### 4.2 唤醒大脑的理由（`brain_wake_reasons`）

| reason | 优先级 | 含义 |
|--------|--------|------|
| `gateway_down_escalate` | 100 | Gateway 非 active |
| `president_order` | 98 | 总裁直令（非小脑写） |
| `tier0_p0` | 95 | P0 升级 |
| `debate_tick` | 80 | 互搏队列 pending |
| `charter_inbox_synced` | 70 | Charter 进 inbox |
| `plan_newly_approved` | 50 | 日计划新批 |
| `agent_executor_wake` | 91 | scheduler 快照 `needs_wake`（非 vp-console 内嵌 tick） |
| `wo_scheduler_anomaly` | — | 调度 spawn 持续失败 / WO 超期 |
| `vp_routine_stall` | — | 活跃工单长时间无进展 |
| `vp_daily_routine` | — | 每日/周期巡检项需 VP |

### 4.3 冷却与防刷屏

| 配置项 | 默认 | 作用 |
|--------|------|------|
| `poll_interval_sec` | 300 | 小脑轮询间隔 |
| `min_brain_wake_sec` | 1800 | 两次大脑唤醒最短间隔 |
| `president_rest_hours` | [12,13] | 午休不 escalate（gateway 除外） |
| `routine.stall_hours` | 0.5 | 无进展阈值 → `vp_routine_stall` |
| `debate.min_interval_sec` | 3600 | 同一互搏议题唤醒间隔 |
| `debate.stale_unconsumed_min` | 20 | 未消费 wake 自动回收 |

**未消费 wake 回收**：归档到 `data/.vp-brain-wake.done.jsonl`，删除 `.vp-brain-wake`，避免 stop-hook 空转。

### 4.4 互搏（debate_tick）

- 读 `data/vp-debate-queue.jsonl` 第一条 `status=pending`
- 可选 Ollama 生成「左脑质疑」（`debate.ollama_enabled`）
- wake payload 含 `debate.instruction`（仅处理该议题，禁止发散）
- VP 收工：`python3 scripts/vp-debate-queue.py done <id> --note …`（自动 consume wake）

### 4.5 双轨 loop wake + IDE 通道绑定

**原则**：VP 小脑 wake **只进 human-vp 会话**；陈方思/柱各自窗口，互不串线。

| 轨 | 产物 | 绑定方式 | 注入事件 |
|----|------|----------|----------|
| **HOOK** | `.vp-brain-wake` | focus + **本 Agent 会话 env** | **`stop` 续作**（`/home/cx` 根不靠 sessionStart 注 wake） |
| **LOOP** | wake 真源 +（可选）sentinel jsonl | **仅** Cursor **内置 `/loop`**（loop Skill + 本主会话 `notify_on_output`） | stdout `AGENT_LOOP_WAKE_<role>` + notify → 唤醒**同一条** Composer |

**LOOP 轨不是项目脚本**：`*-loop-bridge.py` 等 **不得**当作 Recovery 的 LOOP 实现（见 §4.8.0）。

全 AG 唤醒栈、vcloop 完整初始化、Cursor `/loop` 与 CLI 边界 → **§4.8**；**会话锚定（不随聊天偏移）** → **§4.9**。

**使能（Recovery / 首次 · 二选一）**

1. **口令**（推荐）：在本 VP 聊天说 **`恢复小脑`** / **`启动 VP 小脑`** → AG 跑 `vp-enable.py`（= focus + hook sync + vp-loop）
2. **脚本**：`python3 scripts/vp-enable.py --roots /home/cx` 或 `python3 scripts/vp-ide-focus.py`

**会话建立（sessionStart）**

- 已有 focus 时：hook **刷新绑定** + 给**本 Agent 会话**打 `VP_BRAIN_CHANNEL=human-vp`（仅本会话后续 stop 可收 wake）
- 纯 `/home/cx` 根：**不在 sessionStart 注 wake 全文**（靠 stop + LOOP）

**真源文件**：`data/.vp-ide-focus.json`（含 `workspace_roots`）

**禁止项（2026-06-20 事故复盘）**

| 已否定 | 原因 |
|--------|------|
| `beforeSubmitPrompt` 注工单 wake | 跟**活动聊天**走，串会话 |
| 全局 focus 无 session 声明 | 任意聊天 stop 误收 wake → 已加 `vp_session_not_claimed` 门禁 |
| 收窄 scope 为 vcompany-only | 总裁 `/home/cx` hook 全 skip |
| `.cursor/rules/vp-cerebellum.mdc` | **索引 only**（~10 行）；机制真源在本文，勿在 mdc 堆细节 |

Cursor 命令：`.cursor/commands/启动VP小脑.md`（对标 `桥接小脑.md`）。

### 4.6 Wake 记忆 enrich（2026-06-20 · 正道）

**问题**：Cursor 大脑**不会**自动读 `近期记忆.md` / `MEMORY.md`；会话 SUMMARY 压缩后易「感觉失忆」。在 hook 侧或聊天 Rule 里补救均不可靠。

**结论**：在**小脑写 wake 时**（已知即将注入的 `reason` / `instruction` / 互搏 `topic` / 总裁令 / `agent_executor` 节点），先检索记忆库，命中则写入 wake 正文，大脑被 hook 注入时**自带记忆**。

```text
vp-cerebellum 构造 payload
  → vp_memory_recall_lib.enrich_wake_with_memory()   # write_wake 前
       · build_wake_query(payload)
       · 关键词检索：近期记忆 / MEMORY / agentfuture/memory/2026-*.md
       · 可选 Ollama 秘书精炼（stem.ollama_ok + memory_recall.use_ollama）
  → payload.memoryRecall.block
  → vp_brain_prompts.format_wake_message() 追加【小脑·相关记忆】
  → .vp-brain-wake → HOOK/LOOP → 大脑
```

| 组件 | 路径 |
|------|------|
| 检索库 | `scripts/vp_memory_recall_lib.py` |
| 接入点 | `scripts/vp_wake_store.py` → `write_wake()` |
| 正文拼装 | `scripts/vp_brain_prompts.py` → `format_wake_message()` |
| 配置 | `data/vp-cerebellum-config.json` → `memory_recall.*` |

**配置摘要**

| 字段 | 默认 | 含义 |
|------|------|------|
| `enabled` | true | 写 wake 前是否 enrich |
| `max_chars` | 1200 | 注入记忆段上限 |
| `use_ollama` | true | 秘书对候选片段做 relevance 摘要（失败则回退原文 Grep） |
| `paths` | 陈小五 `近期记忆.md` + `MEMORY.md` | 叙事记忆真源 |
| `daily_glob` | `agentfuture/memory/2026-*.md` | 日流水，最近 N 份 |

**与秘书 tick 的分工**

| 能力 | 秘书 tick（§5） | 记忆 enrich（本节） |
|------|-----------------|---------------------|
| 触发 | 小脑每轮，冷却 3600s | **每次** `write_wake` |
| 输入 | GO 队列 + VP 周期规划 | **本 wake 任务全文** |
| 输出 | `.secretary-todos.json` findings | `memoryRecall` → wake 正文 |
| 唤醒大脑 | **否** | **是**（随 wake 注入） |

**短 followup vs 全文**：hook `format_wake_followup` 仍一行确认；记忆段在 `.vp-brain-wake` 与 hook 重组的 `additional_context` 全文里。

**手工试跑**

```bash
python3 scripts/vp_memory_recall_lib.py '{"reason":"agent_executor_wake","instruction":"…"}'
```

**聊天输入轨（2026-06-20+）**

| 触发 | 条件 | 注入 |
|------|------|------|
| 你**正常打字发消息** | VP 会话已 `sessionStart` 声明（`VP_BRAIN_CHANNEL`）+ `memory_recall.on_chat_submit=true` | hook **`beforeSubmitPrompt`** 按**本条输入**检索 → `additional_context`【小脑·相关记忆·本句输入】 |
| 小脑写 wake | 小脑 tick escalate | `write_wake` → wake 正文【小脑·相关记忆】 |

**纪律**：beforeSubmitPrompt **只注记忆、不注 wake**（跟活动聊天走，wake 仍走 stop+LOOP）。

关聊天检索：`memory_recall.on_chat_submit=false`。

### 4.7 工单 Agent 执行器（agent_executor_wake）

**组件边界（总裁 2026-06-21 · M0 组件设计 V1.2）**：

| 层 | 元素 / AR | M0 脚本 | 做什么 |
|----|-----------|---------|--------|
| 调度 | AR-COMP-SCHEDULER-001 | `wo-agent-executor-tick.py` → `cursor_agent_run_lib.tick_agent_executor` | 读 active WO + DAG；`auto_vp_m0`；verify/advance；写 `needs_wake` 到快照 |
| 巡检 | AR-COMP-VP-CONSOLE-001 | `vp-cerebellum.py` | subprocess scheduler tick → 读 `data/ops/wo-agent-executor-last-tick.json` → `write_wake` |

**机制（不变）**：

- Agent 写 `data/cursor-agent-run-status.json`：`in_progress` / `done` / `need_human` / `need_dag_change`
- `need_human` → STALL + 总裁待办；`in_progress` → scheduler 只验 verify，不重复 wake
- `done` → scheduler 跑 `verify.command`，过了才 `_advance_state`
- wake reason：`agent_executor_wake`（优先级 91；与 debate 同级候选，**debate 不得抢先 return**）

**待迁出 vp-console（ISSUE-20260621-003）**：`wo_advance_lib.tick_all_active_wos`、`m0_roster_tick_lib.tick_m0_roster` 应并入统一 scheduler tick，不得留在 vp-console import。

试跑：`WO-TEST-AGENT-RUNNER-01`。正式：`WO-MGMT-M0-ROSTER-01`（真源 `data/m0-roster-checklist.json`）。

**添加工单 ≠ 改脚本**：DAG/verify 只改 `data/work-orders/<woId>.json`；脚本仅机制本身要修时才动（须 WO）。

---

## 4.8 唤醒机制：vcloop、Cursor 内置 `/loop` 与 CLI（全 AG）

> **读者**：运维 / 其他 AI · 适用于 VP、PO、桥接 AG  
> **命令真源**：`.cursor/commands/vcloop.md` · registry：`data/ag-cerebellum-registry.json`  
> **文案链路**：[`小脑唤醒文案从哪来_V1.md`](小脑唤醒文案从哪来_V1.md)

### 4.8.0 强制要求（Recovery / 恢复唤醒 · 先读）

**消费小脑 wake 的 LOOP 轨 = Cursor 内置 `/loop`**，真源：`~/.cursor/skills-cursor/loop/SKILL.md`。

| 必须 | 说明 |
|------|------|
| 在本 AG **主 Composer 会话** arm loop | 用户输入 **`/loop [interval] <prompt>`**，或 Agent **严格按 loop Skill** 起 monitored background shell + `notify_on_output` |
| 哨兵与 notify 正则一致 | 如 `^AGENT_LOOP_WAKE_vp` / `_po` / `_chenfangsi` / `_chenfangzhu` |
| 完整 Recovery = **A + LOOP** | A：`vp-enable` / `bridge-enable` / `ag-cerebellum-boot`（小脑 daemon）；LOOP：**内置 `/loop`**（不是下面「遗留脚本」） |

**禁止**以下做法并声称「唤醒机制已恢复」（易歧义、易偏移）：

| 禁止 | 原因 |
|------|------|
| **裸** `while sleep; echo AGENT_LOOP_*`（无 idle 判断） | 浪费 TOKEN；无法发现长 idle / 小脑误判；**禁止** |
| `*-loop-bridge.py` / `bridge-vcloop-loop.sh` **单独 nohup**、未在本会话 arm **notify** | notify 不绑本 Composer；聊天无反应 |
| 把 registry 字段 `cerebellum.loop`（脚本路径）当成 LOOP 轨实现 | 该字段指 **A 层遗留/检测用路径**；LOOP 轨 **只能是** 内置 `/loop` |
| 只完成 A、不 arm 内置 loop，却报「vcloop 完成」 | 须明确 **`LOOP=pending`**，并提示用户在本会话输入 `/loop …` |
| 把 A 层 poller（`vp-cerebellum.py`、router）叫作「loop」 | A = 0-token 小脑；LOOP = IDE 会话层 |

**遗留脚本（仅运维 fallback · 非文档 Recovery 路径）**：`vp-loop-bridge.py`、`pm-loop-bridge.py`、`bridge-loop-bridge.py` — 见 §4.8.6。新 Recovery **不要**再教用户手跑这些替代 `/loop`。

### 4.8.1 三层分工（TOKEN）

```text
小脑（0-token）     → 写 wake 真源（文件 + sentinel jsonl）     【A 层 · 项目脚本】
内置 /loop（IDE）   → 监视 wake / 定时 tick，notify 唤醒 Composer 【LOOP 轨 · 唯一合法实现】
大脑（IDE hook）    → 读 wake、注入、续作、处理 inbox
```

| 层 | 实现 | 做什么 |
|----|------|--------|
| **A · 小脑** | `vp-cerebellum.py`、`issue_flow`、`vp-bridge-router.py` 等 | 巡检、写 `.vp-brain-wake` / `.bridge-wake.json` / jsonl |
| **LOOP 轨** | **Cursor 内置 `/loop`**（loop Skill · watcher + `notify_on_output`） | 把小脑 wake **转成** 本 Composer 唤醒；**禁止**用项目 loop 脚本代替 |
| **大脑 · HOOK** | `vp-cursor-wake.py`、`bridge-cursor-wake.py`、`pm-cursor-wake.py` | stop 续作、读 wake 全文 |

**`/vcloop` = A 小脑 + 在本会话 arm 内置 `/loop`**（§4.8.4）。**不是**「再跑一个 `*-loop-bridge.py`」。

### 4.8.2 Cursor 内置 `/loop`（LOOP 轨 · arm 方式）

**真源**：`~/.cursor/skills-cursor/loop/SKILL.md`（Recovery 时 Agent **必须**按此 Skill **arm**：本主会话 `notify_on_output` + 后台 shell）。

**tick 策略真源**（用户手敲 `/loop` 与 Agent 等价 arm **必须一致**）：`scripts/bridge-vcloop-loop.sh`（桥接 AG）或各仓等价脚本（如类脑 `neuro-loop-bridge.py`）。

| 条件 | stdout | 是否 notify 唤醒 |
|------|--------|------------------|
| 未消费 wake **或** inbox/processing 积压 | `AGENT_LOOP_WAKE_<role> {… reason: work_pending …}` | ✅ |
| 短 idle（默认 &lt; **1h**） | `[vcloop-B] idle … pending=0 idle_sec=…` | ❌ |
| 长 idle（≥ **`IDLE_HEALTH_SEC=3600`**） | `AGENT_LOOP_WAKE_<role> {… reason: idle_health_check …}` | ✅（健康复核） |

**禁止**：loop Skill 里的裸 `while true; sleep; echo` **不得**作为 Recovery 终态；须调用带 idle 判断的 tick 脚本。

**思/柱 arm 示例**（Agent 在本会话 Shell `block_until_ms:0`）：

```bash
cd /home/cx/vcompany && exec bash scripts/bridge-vcloop-loop.sh 1800 chenfangsi
# notify: ^AGENT_LOOP_WAKE_chenfangsi
```

**用户入口（推荐 · 最不易歧义）**：在**本 AG 主 Composer** 输入：

```text
/loop 30m 小脑wake
```

或更短：`/loop 小脑wake`（间隔默认 30m）。展开见 **§4.8.7**。

**Agent 入口（用户未打 `/loop` 但要求恢复唤醒时）**：等价于帮用户 arm 内置 loop —— 在本会话按 Skill **Dynamic Schedule**：

1. **立即**执行一次 wake 处理 prompt（Skill 要求先跑一遍）。
2. 可选：background watcher 盯 wake 文件 / sentinel 新行 → `echo 'AGENT_LOOP_WAKE_<role> …'` + `notify_on_output`。
3. fallback 心跳：`sleep <interval>` → 同上 echo（interval 由用户指定，如 `30m`）。

**证据边界**（不声称未验证的产品行为）：论坛称 `/loop` skill pattern 已 ship；**未**声称 Cursor 内核 spec 或 CLI 有 `/loop`。

### 4.8.3 Cursor CLI：**无**等同的 B 层

| 能力 | IDE Composer | Cursor CLI（`agent`） |
|------|--------------|------------------------|
| `/loop` + loop Skill 武装 watcher | ✅ Skill 描述的路径 | ❌ [CLI 文档](https://cursor.com/docs/cli/using) **未写** `/loop`、`notify_on_output` |
| 小脑脚本（A 层） | ✅ | ✅ 同样可 `python3 scripts/...` |
| `agent -p` 非交互 | — | ✅ 一次 prompt 一次退出，**无**「后台 echo 再唤醒同一会话」 |
| `agent resume` / SDK `send` | — | ✅ 程序侧续聊，**不同机制** |

**结论**：LOOP 轨 **仅** IDE Composer + 内置 `/loop`；CLI **不能**替代 notify 唤醒同一会话（只能 A 小脑或外挂 `agent -p`）。

### 4.8.4 vcloop 主链（`/vcloop` 命令 · A + 内置 `/loop`）

```text
/vcloop（或用户说「恢复小脑 + 恢复唤醒」）
  ├─ A. 启动小脑（0-token · 项目脚本）
  │     ag-cerebellum-boot / vp-enable / bridge-enable
  │     → wake 真源落盘
  │
  └─ LOOP. 本主会话 arm Cursor 内置 /loop（§4.8.2）
        用户: /loop 30m <读 wake 并处理的 prompt>
        或 Agent 按 loop Skill 等价 arm notify
        → 被唤醒 → 读 wake / hook → 处理 → re-arm
```

| 角色 | A · boot | wake 真源 | LOOP · 用户怎么说 | notify |
|------|----------|-----------|-------------------|--------|
| VP | `vp-enable` | `.vp-brain-wake` | `/loop 30m 读 .vp-brain-wake …` | `^AGENT_LOOP_WAKE_vp` |
| PO | `pm-enable` | `data/.pm-brain-wake.json` | `/loop 30m 读 .pm-brain-wake.json …` | `^AGENT_LOOP_WAKE_po` |
| 桥·思 | `bridge-enable chenfangsi` | `data/chenfangsi/.bridge-wake.json` | `/loop 30m 读 data/chenfangsi/.bridge-wake.json …` | `^AGENT_LOOP_WAKE_chenfangsi` |
| 桥·柱 | `bridge-enable chenfangzhu` | `data/chenfangzhu/.bridge-wake.json` | 同上 `_chenfangzhu` | `^AGENT_LOOP_WAKE_chenfangzhu` |

registry 字段 **`cerebellum.loop`**：遗留脚本路径，供 boot **检测/兼容**；**不等于** LOOP 轨。Recovery 文档 **只写内置 `/loop`**。

### 4.8.5 命令对照

| 命令 | 归属 | 用途 |
|------|------|------|
| **`/loop`** | **Cursor（Skill）** | **LOOP 轨唯一实现**；消费小脑 wake、定时 tick |
| `/vcloop` | vcompany | Recovery：**A + 在本会话 arm `/loop`** |
| `启动VP小脑` / `vp-enable` | vcompany | 仅 **A**（小脑 + hook + focus）；**还须** `/loop` 才是完整唤醒 |
| `桥接小脑` / `bridge-enable` | vcompany | 仅 **A**；**还须** `/loop` |

### 4.8.6 遗留 `*-loop-bridge.py`（禁止写入 Recovery SOP）

| 脚本 | 现状 | 文档态度 |
|------|------|----------|
| `vp-loop-bridge.py` | 仓库内仍存在 | **不得**作为 Recovery 步骤；不得称为「内置 loop」 |
| `pm-loop-bridge.py` | 同上 | 同上 |
| `bridge-loop-bridge.py` | 同上 | 同上 |

仅当 **LOOP=pending**（用户暂无法 arm `/loop`）且 **VP/总裁 hotfix 授权** 时，可临时手跑遗留脚本并 **stdout 勿重定向**；须同时标注 **未满足 LOOP 轨**，尽快改回内置 `/loop`。

**实现状态（2026-06-23）**

| 步骤 | 状态 |
|------|------|
| A 小脑 boot | ✅ |
| wake 真源 | ✅ |
| **LOOP · 内置 `/loop`** | **强制要求**（§4.8.0）；步骤见 `.cursor/commands/vcloop.md` |
| `*-loop-bridge.py` | 遗留；**禁止**写入 Recovery |
| 会话锚定 SOP | §4.9 |

架构决策 D4（双轨过渡）：见 `docs/03-ipd/VC-V1-架构设计.md` · INV-2 事件门控。

### 4.8.7 Recovery 口令（精简 · 2026-06-23）

**三个口令就够**（本 AG 主 Composer）：

| 口令 | 做什么 |
|------|--------|
| **`恢复小脑`** | 仅 **A 层**：`*-enable` / boot → router、hook、focus |
| **`/loop [间隔] 小脑wake`** | 仅 **LOOP 轨**：内置 `/loop` 消费 wake（间隔默认 **`30m`**） |
| **`恢复小脑wake`** | **A + LOOP**：先 A，再在本聊天 **`/loop 30m 小脑wake`**（或 Agent 按 Skill 等价 arm） |

**示例（陈方思）**

```text
恢复小脑wake
```

或分两步：

```text
恢复小脑
/loop 30m 小脑wake
```

更短：

```text
/loop 小脑wake
```

（= `/loop 30m 小脑wake`）

---

**`小脑wake` 展开（Agent 读此表，用户不必写路径）**

| 角色 | 读到什么 · 做什么 |
|------|-------------------|
| VP | `.vp-brain-wake`、`data/.vp-loop-sentinel.jsonl` → 有未消费 wake 则处理 |
| PO | `data/.pm-brain-wake.json` → 处理积压 |
| 桥·思 | `data/chenfangsi/.bridge-wake.json`、`processing/`、`inbox/` → 按 `AGENTS.md` 写 outbox |
| 桥·柱 | 同上，`chenfangzhu` |

notify（Agent arm 时用，用户口令里**不用写**）：`^AGENT_LOOP_WAKE_vp` · `_po` · `_chenfangsi` · `_chenfangzhu`

---

**Agent 收工一行**

```text
[+] <角色> A=<ok> LOOP=<ok|pending>
```

`LOOP=pending` 时只补一句：`请输入 /loop 30m 小脑wake`

**禁止**：Recovery 文案里出现 `*-loop-bridge.py`、nohup 自建 loop；**禁止** A 完成却报「唤醒已恢复」。

Cursor 命令：`/vcloop` · `/启动VP小脑`（=恢复小脑）· `/桥接小脑`（=恢复小脑）


### 4.9 会话锚定：哪些机制可以不随聊天偏移

> **「偏移」**：wake / 续作 / notify 进了**非目标 Composer 窗口**、**新建聊天**，或后台 shell 的 notify 绑到了**错误会话**。  
> **目标**：每个 AG（VP / PO / 桥接）有**一条主会话**消费 wake；小脑产 wake **不绑**具体聊天，但**消费侧必须锚定**。

#### 4.9.1 机制对照表

| 机制 | 是否绑「某条 Composer」 | 能否不偏移 | 锚定方式（怎么做） | 偏移时典型症状 |
|------|-------------------------|------------|-------------------|----------------|
| **A · 小脑 daemon**（`vp-cerebellum.py` 等） | ❌ 不绑 | ✅ **天然不偏移** | systemd / `ag-cerebellum-boot` 全局进程；只写磁盘 wake | 无（除非 daemon 未跑） |
| **wake 真源**（`.vp-brain-wake`、jsonl） | ❌ 全局文件 | ⚠️ 文件本身不偏移；**谁先消费谁偏移** | 单一 write 路径 + `cursor.consumed` 归档 | 错误窗口先 stop 消费 wake |
| **HOOK · stop 续作** | ✅ 绑**当前收 stop 的那条会话** | ✅ **可锚定**（VP 已门禁） | `sessionStart` 注入 `VP_BRAIN_CHANNEL`；`stop` 时 `vp_session_not_claimed` 拒收 | 未声明通道的 VP 聊天误收 stop followup |
| **HOOK · sessionStart** | ✅ 每条新聊各声明一次 | ✅ **各窗口独立 env，不互抢声明** | 返回 `env.VP_BRAIN_CHANNEL` / `BRIDGE_CHANNEL` / `PM_WAKE` | 误以为「全局只有一个 VP 会话」 |
| **HOOK · beforeSubmitPrompt** | ✅ **跟活动聊天** | ❌ **刻意不锚 wake** | 仅 `memory_recall.on_chat_submit` 记忆 enrich；**禁止注 wake**（§4.5 事故） | 记忆出现在你正在打字的那窗（设计如此） |
| **LOOP · 内置 `/loop`** | ✅ 绑**武装 notify 的那条 Composer** | ✅ **可锚定** | 仅主会话：`/loop …` 或 Agent 按 loop Skill arm；pattern `^AGENT_LOOP_WAKE_<role>` | notify 绑错窗；或误用遗留 loop 脚本 |
| **遗留 · `*-loop-bridge.py` 手跑** | ❌ 不绑 Composer notify | ❌ **禁止 Recovery** | 见 §4.8.6 | 终端有哨兵、聊天无反应 |
| **CLI · `agent -p` / SDK send** | ✅ 显式 session id | ⚠️ **不同机制** | 程序指定会话；**不能**复制 IDE notify 同源续作 | 新会话处理 wake，与 IDE 主会话脱节 |

#### 4.9.2 推荐主链（不偏移）

```text
┌─────────────────────────────────────────────────────────────┐
│  A 小脑（0-token，全局 daemon）                               │
│  → 写 wake 文件 + sentinel jsonl（不绑 Composer）            │
└───────────────────────────┬─────────────────────────────────┘
                            │ 磁盘真源
        ┌───────────────────┴───────────────────┐
        ▼                                       ▼
  HOOK 轨（stop）                          LOOP 轨（notify）
  绑：sessionStart 声明 env 的            绑：本会话武装的
      那条 VP/PO/桥会话                        background shell
  VP：vp_session_not_claimed 门禁          pattern ^AGENT_LOOP_WAKE_<role>
  桥：resolve_channel + focus 文件         处理完 re-arm watcher
```

**每 AG 一条主会话 SOP**

| 步骤 | VP | PO | 桥接 |
|------|----|----|------|
| 1. 指定窗口 | 总裁 `/home/cx` 根 Composer | PO 专用窗 | 陈方思/柱各一窗 |
| 2. Recovery | `恢复小脑` / `vp-enable.py --roots /home/cx` | `pm-enable.py` | `bridge-enable` / sessionStart |
| 3. 通道声明 | hook `sessionStart` → `VP_BRAIN_CHANNEL=human-vp` | `PM_WAKE=1` | `BRIDGE_CHANNEL=<ch>` |
| 4. focus 真源 | `data/.vp-ide-focus.json` | vcompany workspace | `data/.bridge-ide-focus.json` |
| 5. LOOP 轨 | 本主会话 **`/loop 30m 读 .vp-brain-wake …`**（或 `/vcloop` 等价 arm） | 同左 | 同左 |
| 6. 禁止 | 多窗重复 arm；`beforeSubmitPrompt` 推 wake | 随机窗等 PO wake | **禁止**用 `*-loop-bridge.py` 代替 `/loop` |

#### 4.9.3 各轨「如何做到不偏移」（操作清单）

**HOOK 轨（stop 续作）**

1. 在**目标主会话**开聊或发首条消息 → 触发 `sessionStart`，确认出现 `[VP小脑·human-vp] 本会话已声明 VP 通道…` 类上下文。
2. 跑 `python3 scripts/vp-ide-focus.py`（或 `vp-enable.py`）绑定 `data/.vp-ide-focus.json`。
3. 小脑写 wake 后，由**同一会话**内 Agent **正常收工（stop completed）** 触发 followup；其它未 claim 的 VP 聊天会被 `vp_session_not_claimed` 跳过（见 `scripts/vp-cursor-wake.py`）。
4. **不要**在 `/home/cx` 根依赖 sessionStart 注 wake 全文（§4.5）；长链路靠 **stop + LOOP**。

**LOOP 轨（内置 `/loop` · notify_on_output）**

1. 用户在本主会话输入 **`/loop [interval] 小脑wake`**（推荐），或 Agent 按 loop Skill **在本会话** arm：`notify_on_output` + 后台 shell。
2. **tick 实现**（策略一致）：`bash scripts/bridge-vcloop-loop.sh <interval> <channel>`（思/柱）；**禁止**裸 `while echo`。
3. 被 notify 唤醒后：读 wake → 有活则处理 → 无活则 idle 一行；**长 idle 1h** 仍会通过 `idle_health_check` 再唤醒。
4. **禁止** nohup 单独跑 tick 脚本且未绑本聊天 notify（§4.8.0）。

**A 层（小脑）**

- 与 Composer 无关；`vp-cerebellum` / `issue_flow` / router 用 boot 脚本或 systemd 常驻即可。
- 验收：`pgrep -f vp-cerebellum`、`.vp-cerebellum.pid`、`data/vp-cerebellum.log`。

#### 4.9.4 仍会偏移或断链的情况

| 情况 | 影响 | 处置 |
|------|------|------|
| 关 IDE / 杀 background shell | notify 链断 | 主会话重开 → 再输入 **`/loop …`** 或 `/vcloop` |
| 同一 AG **多个聊天**都 sessionStart | 各自有 env claim；wake **文件全局** | 只保留一个主会话处理 wake；其余关聊或勿 arm |
| 长 interval background shell 被 IDE 回收 | notify 不再触发 | fallback 短心跳 + stop 轨兜底；见 loop Skill 已知限制 |
| notify 命中但聊天 UI 无新气泡 | Agent 层可能已处理，或 **只回 tick 计数未读 wake** | 用**磁盘验收**（§4.9.5）；查 wake `consumed`、execution log |
| PO hook 无 `vp_session_not_claimed` 同级门禁 | vcompany 窗内多聊可能争 stop | 约定 PO 单主会话；后续可补 `PM_BRAIN_CHANNEL` claim |

#### 4.9.5 磁盘验收（不依赖聊天 UI）

**notify 机制说明**：`notify_on_output` 在 **arm 该 background shell 时**写入 Shell 任务参数（正则 pattern），**不是**运行时动态配置。同一聊天 arm 的 shell 只要存活且 stdout 匹配 pattern，**应**触发 notify。若终端已有哨兵而「像没处理」，优先查：**Agent 是否只 ack tick 未执行 wake**、wake 是否已 `consumed`、是否 **换了聊天窗口**（旧 shell 的 notify 绑旧 task，与新窗无关）。

| 用途 | 路径 / 命令 |
|------|-------------|
| notify 链路 | `bash scripts/verify-notify-wake.sh 8` → `data/.notify-verify/shell-fired.log` + `agent-woken.txt` |
| hook 决策 | `data/vp-cursor-hook.log`（`vp_session_not_claimed` / `has_wake` / `out_keys`） |
| wake 消费 | `.vp-brain-wake` 内 `cursor.consumed`；归档 `data/.vp-brain-wake.done.jsonl` |
| loop 桥 offset | `data/.vp-loop-bridge.state` |

步骤见 `.cursor/commands/vcloop.md` ·「notify 文件验证」。

#### 4.9.6 与 §4.5 / §4.8 的关系

- **§4.5 双轨**：HOOK = stop；LOOP = **内置 `/loop`**（不是 loop-bridge 脚本）。
- **§4.8**：A 小脑 + **本主会话 arm `/loop`** = 完整 Recovery。
- **beforeSubmitPrompt 记忆**：故意跟活动聊天，**不属于** wake 锚定问题。

---

## 4.10 VP IDE 初始化 · 历史记忆整理（免工单 · 2026-06-22）

**目的**：把 `agent-transcripts` 增量蒸馏进叙事记忆真源，供 `memory_recall` / 人工恢复读取；**不替代**总裁「保存记忆」时的原则写入。

| 项 | 说明 |
|----|------|
| **脚本** | `scripts/vp-memory-consolidate.py` · 库 `vp_memory_consolidate_lib.py` |
| **一键** | `scripts/vp-ide-init.py` = `vp-enable` + 整理 + 读序摘要 |
| **配置** | `data/vp-cerebellum-config.json` → `memory_consolidate.*` |
| **状态** | `data/human-vp/.vp-memory-consolidate-state.json` |
| **产物** | `agentfuture/memory/YYYY-MM-DD.md` 追加段 · `shared_rag/private/陈小五/近期记忆.md` 当日摘要 |
| **限制** | assistant `[REDACTED]` 跳过；每轮上限 `max_new_entries_per_run`（首跑 120） |

**触发（免工单）**

| 时机 | 行为 |
|------|------|
| 新 Composer **`sessionStart`** | `session_start_always=true` → 增量整理 |
| **`vp-enable` / 恢复小脑** | `on_vp_enable=true` → 整理 |
| **小脑 tick** | `if_stale` · 默认 `interval_sec=14400`（4h） |
| **口令** | `VP IDE 初始化` · `/VP-IDE初始化` · Cursor 命令 `VP-IDE初始化.md` |

**纪律**：transcript **不能**当唯一真源；整理后仍须读 `恢复记忆_陈小五.md` + GO 队列 + 工单 JSON。

**全 AG 全局 Skill**：`~/.cursor/skills/ide-memory-init/SKILL.md` · 脚本 `ag-ide-init.py` / `ag-memory-consolidate.py` · registry `data/ag-memory-consolidate-registry.json`

---

## 5. 秘书（Secretary）· 阶段 1

**授权**：总裁 2026-06-12 GO · `WO-OR-CEREBELLUM-SEC-01` track「VP 秘书」✅

### 5.1 组件

| 文件 | 角色 |
|------|------|
| `scripts/vp_secretary_lib.py` | 秘书 tick 入口（小脑每轮调用） |
| `scripts/ollama_secretary_lib.py` | Ollama HTTP + findings 解析 + 写 todos |
| `data/human-vp/ollama-secretary-prompt-v1.md` | 秘书系统 prompt |
| `data/human-vp/.secretary-todos.json` | 审核发现与 review 历史 |
| `data/.vp-secretary-state.json` | 冷却状态（mtime + last_run_ts） |

### 5.2 触发条件

```python
# 逻辑摘要（vp_secretary_lib.tick_vp_secretary）
secretary.enabled == True
stem.ollama_ok == 1
距上次运行 >= min_interval_sec（默认 3600）
或 vp-go-queue / VP周期规划 mtime 变化
```

### 5.3 输入上下文

1. `data/vp-go-queue.json` — queue / parallelGov / parallelInfra / progress / lastGo  
2. `docs/04-ops/VP周期规划_当前.md` — 前 3500 字摘要

### 5.4 输出格式

秘书只输出 **JSON 数组** `findings`：

```json
[
  {
    "id": "FIND-001",
    "severity": "WARN|FAIL|INFO",
    "area": "go_queue|plan_drift|gov|skill_baseline|infra",
    "finding": "一句话问题",
    "suggest": "可执行下一步"
  }
]
```

写入 `data/human-vp/.secretary-todos.json` 的 `findings[]` 与 `reviews[]`（各保留最近 50/30 条）。

### 5.5 纪律（给其他 AI）

- **不唤醒大脑**，不消耗 Cursor TOKEN  
- **不替 VP 签批**，不 `bridge_enqueue` 给其他 AG  
- 改进建议须可登记 ISSUE 或走调度器  
- 模型默认：`qwen2.5:7b` @ `http://127.0.0.1:11434`

### 5.6 演进路线

| 阶段 | 名称 | 状态 |
|------|------|------|
| 1 | 秘书 · Ollama 只读审核 GO/plan | ✅ VP 侧已集成 |
| 1+ | **Wake 记忆 enrich** · 写 wake 前检索叙事记忆 | ✅ 2026-06-20 · `vp_memory_recall_lib` |
| 1 | 思秘书 · outbox 后 CHECKLIST 对照 | ⬜ SR-IF-15 待开发 |
| 2 | 巡检助手 · scheduling-input 语义 | 规划 |
| 2 | **CTX-GUARD** · preCompact hook + 记忆新鲜度巡检 | ⬜ `WO-INFRA-CTX-GUARD-01` |
| 3 | 徒弟 · 低裁决任务试跑 | 须 ≥6 周数据 + 总裁裁定 |

**记忆策略裁定（2026-06-20）**：防聊天失忆的主路径是 **§4.6 wake enrich**，不是小脑日常 tick 全读 MEM；CTX-GUARD 为补充，未落地前勿假设 preCompact 已生效。

---

## 6. 真源与双写

| 用途 | 机读 | 可读 |
|------|------|------|
| GO 队列 | `data/vp-go-queue.json` | `docs/04-ops/VP周期规划_当前.md` |
| 父工单 DAG | `data/work-orders/WO-MGMT-BASELINE-GATE-01.json` | 规划 §2 |
| 小脑配置 | `data/vp-cerebellum-config.json` | **本文** §4–§5 |

**变更 GO 队列必须双写**；小脑 stem 内嵌完整 `go_queue`，秘书也读同一文件。

---

## 7. 运维：恢复小脑

```bash
cd /home/cx/vcompany

# 1. 确认脑干
pgrep -af vp-brainstem.sh || nohup bash scripts/vp-brainstem.sh >> data/vp-brainstem.log 2>&1 &

# 2. 重启小脑
OLD=$(cat data/.vp-cerebellum.pid 2>/dev/null || true)
[ -n "$OLD" ] && kill "$OLD" 2>/dev/null || true
pkill -f "python3.*vp-cerebellum.py" 2>/dev/null || true
sleep 1
nohup python3 scripts/vp-cerebellum.py >> data/vp-cerebellum.log 2>&1 &
echo $! > data/.vp-cerebellum.pid

# 3. 冒烟
python3 scripts/vp-cerebellum.py --once
tail -5 data/vp-cerebellum.log
```

**健康判据**：

- `data/.vp-cerebellum.pid` 对应进程存在  
- `data/vp-cerebellum.log` 每 `poll_interval_sec` 有 `tick ok` 或 `escalate:`  
- `data/.vp-stem-state` `ts` 在 15 分钟内更新  
- Ollama 可用时日志偶现 `secretary review findings=N`

---

## 8. 给其他 AI 的接入清单

若你要**复用或对接**本机制：

1. **只读 stem**：`data/.vp-stem-state` → 获知 gateway、GO 队列、互搏 pending  
2. **读秘书发现**：`data/human-vp/.secretary-todos.json` → 勿重复审计已记 FIND-*  
3. **勿写 wake**：除非你是总裁通道或 `vp_wake_store.write_wake` 正式路径  
4. **降频改 config**：`data/vp-cerebellum-config.json`，不要改小脑代码  
5. **记忆真源**：会话截断后读 `vp-go-queue.json` + 工单 JSON；**wake 已 enrich 的记忆在 `.vp-brain-wake` 的 `memoryRecall`**，勿重复 Grep 同一教训  
6. **互搏收工**：`vp-debate-queue.py done <id>`，不要手改 `cursor.consumed`  
7. **VP 通道**：总裁 `/home/cx` 窗口须 `vp-ide-focus.py` 绑定；**勿**用 beforeSubmitPrompt 推工单 wake

---

## 9. 文件索引

```
scripts/vp-brainstem.sh
scripts/vp-cerebellum.py
scripts/vp_secretary_lib.py
scripts/ollama_secretary_lib.py
scripts/vp_routine_lib.py
scripts/vp-milestone-sync.py
scripts/vp-debate-queue.py
scripts/vp-wake-consume.py
scripts/vp_wake_store.py
scripts/vp_memory_recall_lib.py
scripts/vp-cursor-wake.py
scripts/vp-enable.py
scripts/vp-ide-focus.py
scripts/vp-loop-bridge.py
scripts/cursor_agent_run_lib.py
data/vp-cerebellum-config.json   # memory_recall.*
data/.vp-ide-focus.json
data/.vp-loop-sentinel.jsonl
data/.vp-stem-state
data/.vp-cerebellum.pid
data/vp-cerebellum.log
data/human-vp/.secretary-todos.json
data/human-vp/ollama-secretary-prompt-v1.md
data/.vp-secretary-state.json
.vp-brain-wake
data/.vp-brain-wake.done.jsonl
data/vp-debate-queue.jsonl
.cursor/commands/启动VP小脑.md
```

---

## 10. 修订

| 日期 | 说明 |
|------|------|
| 2026-06-23 | §4.8.7 精简口令：`恢复小脑` / `/loop 小脑wake` / `恢复小脑wake` |
| 2026-06-23 | §4.8.0：**强制** LOOP 轨 = Cursor 内置 `/loop`；禁止 Recovery 写 `*-loop-bridge.py` |
| 2026-06-22 | §4.10 VP IDE 初始化 · memory_consolidate（免工单 transcript→memory）；§4.9 会话锚定 |
| 2026-06-22 | §4.8：vcloop 目标主链（A 小脑 + B 内置 loop）、Cursor `/loop` 用法与证据边界、CLI 无 B 层；§4.5 LOOP 轨指向 §4.8 |
| 2026-06-21 | V1.1：vp-console 与 SCHEDULER 边界；§4.7 agent_executor 改 subprocess+快照；ISSUE-20260621-003 登记 wo_advance/m0_roster 迁出项 |
| 2026-06-20 | §4.5 通道绑定 SOP（vp-enable/sessionStart/stop 门禁）；废止 vp-cerebellum.mdc |
| 2026-06-14 | V1：脑干/小脑/秘书机制对外参考稿；含恢复 SOP 与给其他 AI 的接入纪律 |
