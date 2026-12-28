# STEP0 调度 / 执行接口 · SKILL（AG 用）

> 面向：任何要**派单、判接单、判重复、判闭环、收僵尸、换调度器**的 AG。
> 每条都给**可复算命令 + 期望 rc**；每条判据都要求**有反例**（注入故障 ⇒ 判据必须报红）。
> 真源水位：2026-12-01 20:5x 现场实测（命令与 rc 都在本机跑过，未跑过的会明写"未实跑"）。
> 机制背景见 `docs/04-ops/调度分层_STEP0-1-2_口径_V1_陈小九DP_20261124.md`；
> 判据跑批器见 `tools/step0-acceptance-7.py`（本 skill §7）。

---

## 0 三十秒速查表

| 你要做什么 | 命令（最短形态） | 期望 rc | 红了说明什么 |
|---|---|---|---|
| 派一张单（短名） | `python3 tools/dispatch-poll.py --enqueue --task TSK-X --seat 陈正齐 --note "正文"` | `0` | 见 §1.2 错误码表 |
| 看积压 / 僵尸 | `python3 tools/dispatch-poll.py --status` | `0` | 僵尸数 > 0 ⇒ 有 run 干完没人收 |
| 判接单（结构口径） | `python3 tools/task-ack-check.py --task TSK-X --seat 陈正齐` | `0` 已接单 / `3` 未接单 | 见了面没接单、或只被文本提了一嘴 |
| 判接单（投递口径） | `python3 tools/dispatch-poll.py --wakes --window 60 --strict` | `0` 全接 / `1` 有未醒或未接 | `--strict` 把"读不到"也算失败 |
| 判重复 | 同 task+同 seat 再入队一次 | `3` `E_DUPLICATE_ENQUEUE` | 第二次竟 rc=0 ⇒ 去重判据坏了 |
| 关单（谓词 C1–C5） | `python3 tools/task-update.py --id TSK-X --status closed …` | `0` 写 / `3` 谓词拒 / `20` 部分早退分支 | 见 §4.2（**3 与 20 都有**） |
| 收僵尸 | `python3 tools/run-layer.py reap --all` | `0` + 打印回收数 | 回收后僵尸数必须归零 |
| 换调度器 | `python3 tools/scheduler-designate.py --show` | `0` | 见 §6（只总裁/VP 能 `--set`） |
| 跑判据 ①–⑦ | `python3 tools/step0-acceptance-7.py` | `0` 全绿 / `1` 有红 / `2` 有跳过 | **有跳过 = 不可判 ≠ 通过** |

---

## 1 派一个 TASK（最小命令序列，短名即可，不必手填 session id）

### 1.1 先确认这张单存不存在（派单必须写清"已建单 / 未建单"）

```bash
grep -n 'TSK-DEL-XXXX' data/task-registry.jsonl | tail -1     # rc=0（有）／空输出=没这单
```

- **已建单**：派单时必须附 `task_id`，接单方直接认领，**不得重复建单**。
- **未建单**：接单方自行判断，走 `task-register` 建单（`dedup_key` 用派单给的那个，别自拟）。

### 1.2 入队（把单投给某个席；短名自动解析到唯一会话）

```bash
python3 tools/dispatch-poll.py --enqueue --task TSK-DEL-XXXX --seat 陈正齐 --note "一句派单正文（必填）"
# 期望 rc=0，输出形如：→ 陈正齐（session=session-10bc88c7-7481-4011-b55a-c552253742f8）
```

| 观测 | rc | 含义 / 处置 |
|---|---|---|
| `→ 陈正齐（session=session-…）` | `0` | 入队成功；**session_id 是完整 id**（短名只是输入形态） |
| `E_NOTE_REQUIRED` | `2` | 缺 `--note`（空正文会投出空壳派单）——**实测 2026-12-01 20:47** |
| `E_SEAT_UNRESOLVED` | `3` | 席位名/ag_id 解析不到活会话；先查编制表（`tools/org-query.py seat <姓名>`） |
| `E_SEAT_AMBIGUOUS` | `3` | 短名命中多个会话 ⇒ 换 ag_id 或 `--session` |
| `E_TARGET_UNRESOLVED` | `3` | 目标会话不存在/已归档（**不会投进死信箱**） |
| `E_DUPLICATE_ENQUEUE` | `3` | 同单同席位已有未清项 ⇒ 用 `--nudge` 催，别重复入队（§3） |

**演练先走 `--dry-run`**：它把校验全跑完、**只在写之前刹车**（实测 rc=0 且 `data/dispatch/queue.jsonl` 行数 742 → 742 不变）：

```bash
python3 tools/dispatch-poll.py --enqueue --task TSK-DEL-0000 --seat 陈正齐 --note "演练" --dry-run   # rc=0，队列不变
```

### 1.3 run 层直派（STEP0 的"人肉调度"口径：指定 AG + 指定 task 起一次 run）

```bash
python3 tools/run-layer.py start --ag 陈正齐 --task TSK-DEL-XXXX --text "补派说明（必填）" --sla 600
python3 tools/run-layer.py status <run_id>      # rc=0，state ∈ completed/failed/timeout/cannot_start/running
python3 tools/run-layer.py result <run_id>      # completed 但无结果文件 ⇒ exit_code 66
```

- `--text` 必填（缺它 run 起来没有指令正文）。
- `cannot_start` 一定带 `reason`：`session_busy` / `duplicate_task` / `not_running_in_window`。
- **SLA 按目标会话体积定**，不是随手 600：< 5MB ⇒ 600；5–20MB ⇒ 1200；> 20MB ⇒ 1800 起。
- `timeout` = "等结果超时"，**不是**"叫他停"，也不代表他没做：收单要看晚到结果，**且这条 run 仍要 reap**（否则按定义是僵尸）。

> **反例（判据必须有反例）**：派单判据必须能红 —— 用不存在的席位派一次，`rc=3 E_SEAT_UNRESOLVED`；
> 若它也 rc=0，说明"短名解析"根本没在判。

---

## 2 接单判定：**只有真产生该 task 的 turn 才算 ack**

三种状态必须分开，**不许混**：投递成功 ≠ 接单；接单 ≠ 有正文；有正文 ≠ 照办了。

```bash
# ① 结构口径（首选）：run 行里有 task=<该单> 且 ack_by_turn 才算接单
python3 tools/task-ack-check.py --task TSK-DEL-XXXX --seat 陈正齐       # rc=0 命中 / rc=3 not_acked
python3 tools/task-ack-check.py --selftest                             # rc=0（实测 19/19 向已判，rc=0）

# ② 投递口径：投出去之后这个席到底醒没醒、接没接
python3 tools/dispatch-poll.py --wakes --window 60 --strict            # rc=0 全接 / rc=1 有问题
```

`--wakes` 的三种状态（后两种都 `rc=1`，输出点名 task_id；实测 20:51 现场）：

| 输出 | 含义 |
|---|---|
| `✅ 已接单` | 目标会话**为这个 task** 转过一轮（消息点名 task_id，或 RUN 表里有该 task 的 run） |
| `💤 已投未醒` | 投递后**零新增对话** —— 消息到了，人没被叫醒 |
| `💤 醒了没接单` | 有新增对话但**一次没提这个 task_id** —— 人在干别的，这单没进他的手 |
| `❔ 无法判定` | 读不到会话文件；`--strict` 下算失败（默认只报"无法判定"） |

**口径要点**

- **结构优先**：`runs.jsonl` 里有该 task 的 run 且 `ack_by_turn` 为真才算 ack；文本里提到 task_id 只作**降级证据**（`task-ack-check.py:61/118`）。
- `ack_by_turn` 非 bool（`"false"` / `1` / `"0"`）一律不算命中（`bool("false")==True` 陷阱）。
- 缺字段 = 不知道，**不是** false 也不是 true。
- 席位隔离：run 属于陈方弦 ⇒ 查陈正齐必须是 None（不许张冠李戴）。

> **反例**：`--negctl` 里必须有一条"换一张真单的 id ⇒ 不得误报接单（rc=3）"，
> 以及一条"反例的反例：同会话真单仍 rc=0"（证明判据不是恒红）。

---

## 3 去重口径：**同 task + 同 seat 第二次入队必须 rc≠0**

```bash
python3 tools/dispatch-poll.py --enqueue --task TSK-DEL-XXXX --seat 陈正齐 --note "第一次"   # rc=0
python3 tools/dispatch-poll.py --enqueue --task TSK-DEL-XXXX --seat 陈正齐 --note "第二次"   # rc=3 E_DUPLICATE_ENQUEUE
```

- 去重键 = **task + seat**（不是"task"）：同 task 换席位**要放行**（`NEG-4-2` 就是这么证伪"一刀切去重"的）。
- 已投未醒 = `--nudge`（只补一条投递事件，不新增队列项）：`rc=3 E_NO_SUCH_TASK` = 这单还没入队。
- run 层也有同名保护：`start` 返回 `cannot_start` + `reason=duplicate_task`（rc=3）。

> **反例**：`criteria-03-04-ack-dedupe.py --negctl` 的 `N4-1`（同 task+seat 连发两次 ⇒ 第二次 rc≠0）
> 与 `N4-2`（同 task 换席位 ⇒ 放行）。

---

## 4 闭环口径：缺 `deliverables` ⇒ rc=3；`verified_by_ag` ≠ 执行者

### 4.1 标准序列（open → done → verified → closed）

```bash
# ① 置 done（双签：建单方 + 执行方各一条带正文的对话消息）
python3 tools/task-update.py --id TSK-XXX --status done \
  --reason-msg session-<uuid>:<seq> --confirm-msg session-<uuid>:<seq>

# ② 关单（C1–C5 全齐才写）
python3 tools/task-update.py --id TSK-XXX --status closed \
  --verify "验证说明" \
  --confirm-msg  session-<uuid>:<seq> \
  --reviewer-msg session-<uuid>:<seq> \
  --deliverables "reports/xxx.md@$(git rev-parse --short HEAD)"
```

### 4.2 谓词与 rc（**rc 不是只有 3**，实测读码 2026-12-01）

| 谓词 | 判什么 | 红线 |
|---|---|---|
| C1 | 引用是**带正文的对话消息** | 指向工具调用/事件行 ⇒ 红 |
| C2 | 双签是两条不同消息 | 同一条 ⇒ 视为自签 |
| C3 | `data/<ag>/outbox/<task>.json` 存在且 `check-receipt.py` rc=0 | 台账状态必须已 done/verified |
| C4 | `verified_by_ag` 非空且 **≠ 执行者** | 空 / 自签 ⇒ 红 |
| C5 | `deliverables` 每条 path 存在 + commit 在库 | 空 ⇒ 红（实测提示：`无 deliverables 证据（路径/commit）`） |

| 观测 | rc | 说明 |
|---|---|---|
| 写入成功 | `0` | — |
| `CLOSURE_PREDICATE_FAILED`（C1/C2/C3/C5 任红） | `3` | 台账**一行都不写** |
| C4 为空 / C4 == 执行者（两条**早退**分支） | `20` | **代码实际是 20，不是 3**（`task-update.py:2010/2021`） |
| `E_CLOSED_NEEDS_DONE`（open 直跳 closed） | `1` | 先置 done |
| `TASK_GATE_BLOCKED`（缺发起者身份 `DSH_SESSION_ID`） | `20` | 脱开会话直接跑脚本 ⇒ 必红，须经 DSH 工具调用发起 |
| 缺 `--verify` | 非 0 + `MISSING_VERIFY` | — |

> **判据怎么写**：按 **code 字段**判（`CLOSURE_PREDICATE_FAILED` + `failed[].predicate`），
> **不要只认 rc=3** —— 否则 C4 的两种自签会被读成"不是闭环拒绝"。

> **反例**：缺 deliverables 的夹具必须得到 rc=3 且 `failed=[{"predicate":"C5"}]`；
> 把 `verified_by_ag` 写成执行者本人必须被拒；两者都绿 ⇒ 判据没接上。

---

## 5 僵尸回收：终态未回收**必须可见**（数量 + 名字）

```bash
python3 tools/dispatch-poll.py --status        # 期望 rc=0，输出含：🧟 僵尸 run（终态未回收）=0
python3 tools/run-layer.py status --all        # 期望 rc=0，{"runs":105,"live":2,"zombies":0,...}
python3 tools/run-layer.py reap --all          # 回收；rc=0，打印 {"reaped": n}
```

- **僵尸定义**：run 到了终态但 `reaped_at` 为空 ⇒ 调度器看不见成果。
- 终态包括 `completed / failed / timeout / cancelled / cannot_start / ended_no_output` ——
  **timeout 也是终态**，不 reap 同样是僵尸（旧实现只数 completed，timeout 静默变僵尸）。
- 回收后再跑两条命令，僵尸数必须**同时**归零（两条口径不许一个 0 一个 N）。
- **已知口径差**：`criteria-05-06` 对「终态未回收」立即算僵尸；`run-layer status` 对 `cannot_start` 有宽限窗
  ⇒ 会短时出现「⑥红而 status 绿」。报数必须写明用哪套口径（§9 U9）。

> **反例**：造一条 `completed` 且 `reaped_at=null` 的 run（在 `/tmp` 副本上动），
> `--status` 与台账口径都必须点出**那条 run_id**；不红 ⇒ 判据是橡皮章。

---

## 6 换调度器：`tools/scheduler-designate.py`（**只总裁/VP 能改**）

```bash
python3 tools/scheduler-designate.py --show        # rc=0：打印当前调度器 + 是否在编制表内 + 会话是否可解析
#   （实测：陈小九-CTO / ag=chenxiaojiu / sid=session-f601be3a… / 在编制表内 ✅ / 会话可解析 ✅ / 结论 rc=0）

python3 tools/scheduler-designate.py --set 陈小九-VP --by 总裁 --reason "STEP1 起 VP 自调度"
#   期望 rc=0（换成功）；--by 只认总裁/VP，其他席 ⇒ rc=4 拒改（工具自报门槛，本席未实跑，怕碰 config）

python3 tools/scheduler-designate.py --emit-event --task TSK-XXX --dry-run   # rc=0：只打印 argv 与正文，不投不唤醒
python3 tools/scheduler-designate.py --emit-event --task TSK-XXX             # rc=0：真投给 active_scheduler
```

- **唯一真源**：`config/dispatch/scheduler.json`；换调度器 = 改这个文件 = **只允许总裁/VP 令**。
- 走 `--set` 会自动备份 + 追加 `data/dispatch/scheduler-changes.jsonl` 留痕；**手改不落台账，视为违规**。
- 调度事件走 `tools/ag-chat.py send`，`--delivery defer`（进摘要队列合并投，不打断对方一轮）。
- AG 日常只有 `--show` 与 `--emit-event`；`--set` 需要 `--by <总裁/VP>` + `--reason`（缺一个就拒）。
- 换完必须复算：`--show` 结论行 `✅ 可调度（rc=0）`，否则等于没换（调度事件发不出去）。

> **反例**：把 `--by` 写成一个普通席的名字 ⇒ 必须 rc=4 且 `scheduler.json` 不变（`sha256` 前后一致）。

---

## 7 用判据 ①–⑦ 跑批（判据自身也要有判据）

```bash
python3 tools/step0-acceptance-7.py            # 人读表（含分母：总判据 7 / 绿 N / 红 M / 跳过 K）
python3 tools/step0-acceptance-7.py --json     # 单行 JSON：{criterion, tool, exists, rc, verdict, evidence} ×7
python3 tools/step0-acceptance-7.py --only 7   # 只跑反例闸门（会自动带上 ①–⑥ 作为判据对象）
python3 tools/step0-acceptance-7.py --timeout 600   # ①的 --negctl 实测 2~4min，网络慢/并发多时抬超时
python3 tools/_test-step0-acceptance-7.py      # 跑批器自证：rc=0 才可信
```

| rc | 含义 | 处置 |
|---|---|---|
| `0` | 七条全绿且**无 SKIP** | 可以往 STEP1 走 |
| `1` | 任一红 | 先修红的那条，别跨层 |
| `2` | 有 SKIP（工具还没落地 / 空文件） | **不可判 ≠ 通过**：等工具落地再跑，不许手写 PASS |
| `3` | 用法错误 | — |

> 全量跑一次约 **3–6 分钟**（主要耗在 ① 的 `--negctl` 网关/会话探活，与 ⑤ 的端到端夹具）；
> 同参数只真跑一次（③④、⑤⑥ 共用工具不会重复调用）。

### 7.1 判据⑦：反例自证闸门（本 runner 的硬要求）

对 ①–⑥ 每一条，runner 真跑对方工具的 `--negctl`（注入故障），断言**至少一个**成立：

1. `rc ≠ 0`；或
2. 输出里每条负控的 **efficacy 字段**为真（`pass` / `ok` / `negctl_ok` / `codes.negctl_*_rc≠0` /
   `negctl_summary.failed==0`）。

不成立就判 ⑦ FAIL 并**点名是哪一条**：

| code | 含义 | 修法 |
|---|---|---|
| `MISSING_FLAG` | 工具没实现 `--negctl`（argparse 不认） | 补负控入口 |
| `GREEN` | 注入了故障，判据仍然是绿的 | 改判据（这条是恒真式） |
| `NO_RED` | 有 `--negctl`，但无任何"报红"证据 | 让工具输出可机的负控结论 |
| `CRASH` | 崩了（Traceback）且无负控结论 | 崩溃不证明判对，修异常路径 |
| `RED_OK` / `RED_BY_RC` | 拿到反例证据（结构化 / 仅 rc） | — |

### 7.2 新增一条判据时，工具必须满足的契约

1. **无参（或 `--check`）= 判定模式**，`rc=0` 绿 / `rc≠0` 红，并输出可判 JSON（`verdict: PASS|RED`）。
2. **`--negctl`**：注入故障 ⇒ 判据必须报红，并输出**负控是否有效**的可机字段。
3. **每条负控一条记录**：`{id|name, ok|pass, expect_verdict, actual_verdict}`（字段名不统一时见 §9）。
4. 多判据共用工具：要么支持 `--criterion N`，要么一条一行 JSON 且每行带 `criterion`（如 `"STEP0-5"`）。
5. 可选但推荐：`--json-only`（只打 JSON，人读表另走 stderr）。

---

## 8 判据必须有反例（四形态 + 自证）

判据失效不是一种，是四种，**四种都表现为"看起来正常"**：

| 形态 | 表现 | 检出法 |
|---|---|---|
| 不跑 | 用例写了但没进执行序列 | `grep` 用例是否真在执行序列里 |
| 永不红 | 条件永远不命中 | 构造必红输入（`--negctl`） |
| 永远绿 | 恒真式，从没红过 | 先做正样本 R0，再验反例 R1–R3 |
| 过宽 | 有时红但漏很多 | **变异测试**：把被测行为改坏，看它红不红 |

执行纪律：

1. 每条判据**自带** `--negctl`；没有负控入口的判据，跑批记 **FAIL**（不是 SKIP）。
2. 负控的取值**只由被测判据决定**：跑构造夹具，不跑生产语料（语料一红，负控就假失败）。
3. **崩溃 ≠ 判据有效**：Traceback 说明"表达式被执行了"，不说明"判对了"。
4. 负控里 `verdict=PASS` 的含义是**"注入后判据确实报红"**，不是"判据绿了" —— 别按字面判（见 §9）。

---

## 9 已知接口不一致（2026-12-01 20:5x 现场，逐个可复算）

| # | 现象 | 复算 | 影响 / 处置 |
|---|---|---|---|
| U1 | ③④、⑤⑥ 是**多判据共用工具**：一次跑输出**多行 JSON** + **一个聚合 rc**（⑤红⑥绿时整体 rc=1） | `python3 tools/criteria-05-06-closure-zombie.py --check; echo rc=$?` | 跑批器必须按 `criterion` 分派每一行，**不能拿聚合 rc 判每条**（否则⑥会被⑤带红） |
| U2 | 负控结论字段**四套写法**：② `pass/expect_verdict/actual_verdict`；③④ `ok`；⑤ 只有 `codes.negctl_open_rc`；⑥ `negctl_ok` + `items[].ok` | 各跑一次 `--negctl` 对比 | 跑批器只认 efficacy 字段，不认 `PASS` 字面 |
| U3 | 负控里 `verdict` 语义相反：⑥ 负控 `verdict=RED`（判据正确报红）；③④ 负控 `verdict=PASS`（负控通过） | `criteria-05-06 --negctl` vs `criteria-03-04 --negctl` | 按 `PASS` 字面判会把有效负控读成假绿（本 runner 第一版就踩了） |
| U4 | 闭环 rc 不一致：文档写"缺一即拒 rc=3"，但 **C4 空 / C4 自签**两条早退分支是 **rc=20** | `sed -n '2010p;2021p;2051p' tools/task-update.py` | 判据按 `code` 判，不按固定 rc |
| U5 | `--enqueue` 的 `--note` **必填**（缺 ⇒ `rc=2 E_NOTE_REQUIRED`），老文档的最小命令没写 | `dispatch-poll.py --enqueue --task X --seat 陈正齐`（不带 --note） | 按 §1.2 的完整命令写；`rc=2` 不是 `rc=3`，别混进"席位解析"排障 |
| U6 | ② 的 `--check` 当前**现场红**（13/13 timer `inactive`+`disabled`），原因是自动化暂停（`reports/automation-stopped-20261201.md`），**不是判据坏** | `python3 tools/criteria-02-schedule-registry.py --check; echo rc=$?` → rc=1，`C4_UNIT_LIVENESS` 未过 | 别把环境红当判据坏；恢复 timer 前 ② 会一直红 |
| U7 | `--criterion` **只有 ① 实现**（`--criterion 1`）；②③④⑤⑥ 都不认，跑批器按「无 --criterion ⇒ 一次跑完、多条共用」处理 | `python3 tools/criteria-01-resolve-dispatch.py --help`（搜 `--criterion`） | 多判据工具要么补 `--criterion`，要么保证「一行一个 JSON 且每行带 criterion」 |
| U9 | **僵尸口径两套**：`criteria-05-06` 把「终态但未回收」立即算僵尸（21:18 实测点出 `run-20261201-210639-2294ff`（cannot_start，12m13s 未回收）），而 `run-layer.py status --all` 同一时刻报 `zombies: 0 / live: 3`（`cannot_start` 有宽限窗） | `criteria-05-06-closure-zombie.py --check` vs `run-layer.py status --all` | ⑥ 红而 status 绿不是矛盾、是**两套口径**；对外报数必须写明是哪一套，别混着比 |
| U8 | ⑤ 的端到端子用例需要 `DSH_SESSION_ID`：纯 shell 跑 ⇒ `TASK_GATE_BLOCKED`（rc=20，`缺发起者身份`） | `criteria-05-06-closure-zombie.py --check` 里 `c.e2e` 段 | 跑批要在 DSH 工具调用里发起，或由工具降级并注明；否则⑤ 必红 |

---

## 10 交接 / 复算清单（贴给第二席）

```bash
python3 tools/dispatch-poll.py --status                   # rc=0，僵尸数 + 队列三态
python3 tools/run-layer.py status --all                   # rc=0，live / zombies 与上一条一致
python3 tools/task-ack-check.py --selftest                # rc=0
python3 tools/scheduler-designate.py --show               # rc=0，结论行 ✅ 可调度
python3 tools/step0-acceptance-7.py; echo rc=$?           # 0 全绿 / 1 有红 / 2 有跳过
python3 tools/_test-step0-acceptance-7.py; echo rc=$?     # 跑批器自证 rc=0
```

判据面三句话：

1. **缺失不许当绿**：工具没落地记 `SKIP(not_built)`，整体 `rc=2`。
2. **不红不算判据**：每条都要有 `--negctl` 且真能弄红。
3. **台账只读**：跑批不写台账；要演练加 `--dry-run`（校验全跑、写前刹车）。

---

## 11 2026-12-01 21:xx 增补（当次改动带来新口径，旧条目仍有效）

### 11.1 僵尸与接单：新增字段与退出码（`tools/run-layer.py`）

```bash
python3 tools/run-layer.py status
# {"runs":N,"live":N,"zombies":N,"zombies_core":N,"zombies_by_state":{...},
#  "zombies_pending_reap":[{"run_id","state","reason","ended_at"}],"ack_pending":N,"states":{...}}
```

- `zombies` 口径 = **已判定未回收**（`TERMINAL ∪ unknown ∪ ack_timeout` 且 `reaped_at` 为空）。
  旧口径只数 4 个终态，会漏掉 `cannot_start` / `unknown` ⇒ 异常态下报 0 是**空真**。
- 对外报数必须给五件：`runs / live / zombies / 是否已 reap / 测量时刻`。
  **判据⑥ 是活体**：有未回收终态 run 就红，`reap` 后转绿；只抄一个 PASS 没有意义。
- 接单：`ack_pending` 是显式字段。
  - 窗口内（`RUN_ACK_TIMEOUT_SEC`，默认 600s）：`state=running` + `ack_pending=true` + `exit_code=None`
    ⇒ **既不判成功也不判失败**；
  - 超窗：落明确终态 `ack_timeout`（`exit_code=None`、`reason=ack_not_observed`），`run-layer wait` 返回 **rc=7**；
  - 窗口外才补到本单 turn：补记 `ack_by_turn / ack_late / ack_turn`，不改执行态。
- 反例：晚醒不是失败。若把 `ack_pending` 当失败处理，本地 27B 冷启动（running 位 +43s）会 100% 假红。

### 11.2 投递：`delivered` 必须有真凭据（`tools/dispatch-poll.py`）

```bash
python3 tools/dispatch-poll.py --delivery-audit ; echo rc=$?
# rc=0 全部有凭据 / rc=1 有红行（红行点名 chat_state / why）
```

- 判定来源是 `data/dispatch/chats.jsonl` 同 chat_id 最后一行的 `delivered_real`（真源），
  没有该行才退回 ag-chat 协议回执；**不许**按 `rc∈{0,2}` 直接写 `delivered`。
- `defer` / 被合并 ⇒ 队列写 `ev=deferred` + `delivered_real=false` + `delivery=defer` + `digest_queue`。
- 真投走 `--delivery direct`（或 `DISPATCH_DELIVERY=direct`）。
- **最大的坑（23:xx 前一直存在）**：`--to` 传**裸 session-id** ⇒ `ag-chat-digest-flush.py` 判
  `unresolvable_to` ⇒ **死信出队，目标永远不醒**。实测台账 43 条死信 / 39 条 `to` 是裸 sid
  （`session-f601be3a…` 34 条、`任何席` 4 条、`session-f610f467…` 2 条、`session-10bc88c7…` 2 条、`session-4ba92647…` 1 条）。
  ⇒ 投递前必须把 sid 反查成**可解析席位名**；审计里 `dead_letters` 字段会点出历史死信（只报不改）。
- 只有 `run-layer.py start`（直连 dsh-rpc prompt）在 D-1 修复前是**唯一可靠唤醒路径**；
  队列那条路修完前不得声称"已投递即已叫醒"。

### 11.3 代次：拒单不许毒化前一条 run（`run-layer.py`）

`counts_generation()` 在 `next_session_gen()` 与 `newer_run_exists()` 双点过滤：
`dry_run` / `cannot_start`（尤其 `duplicate_task`）**不占代次**。
反例（修前实录）：`run-…-2bb007` 真干完、结果文件在（448B），被后到 `run-…-2294ff`(duplicate_task/gen3)
判成 `unknown / ambiguous_session_shared / exit_code=null` —— **"测去重"这个动作会把被测 run 的终态毁掉**。

### 11.4 判据跑批：runner 不再只信自报（`tools/step0-acceptance-7.py`）

- 结构核对：`SELFCOUNT_MISMATCH`（自报条数≠实列）/ `ITEM_SCHEMA`（缺 id+ok）/ `NO_EVIDENCE`（只有 verdict 字样）/
  `NO_VERDICT` / `FAILED_CHECK_UNDER_PASS` / `GREENWASH_RC_VERDICT`（rc≠0 却写 PASS）/
  `FATAL_LEG_FAILED`（名字含 e2e/closed 的腿 rc≠0 或 incidents 非空）。
- 负控按**判据分开计**（③=3 条、④=2 条；顶层合并的大数不算数），0 条即 `NO_NEGCTL_ITEM`。
- **已知边界（写成断言，不假装能拦）**：结构自洽的假工具（checks+n_checks+negctl 齐全）仍能拿 7/7 绿。
  能拦的是「空壳 PASS」与「失败腿降级成 incident」这两类真实装绿路径。
- 自测：`python3 tools/_test-step0-acceptance-7.py ; echo rc=$?` 应 rc=0（A1–A10 + B1–B15）。

### 11.5 调度事件（`--enqueue` 现在会真发给调度器）：两条必踩的坑

2026-12-01 21:48 起 `dispatch-poll --enqueue` / `--once` 周期触发会向 **`config/dispatch/scheduler.json`
的 `active_scheduler`** 投一条 `[调度事件]`（收件人从登记表现读，不硬编码；路由不通 ⇒ rc=71..75 且**队列零变化**）。

- **坑 1：调度器本人派单 ⇒ ag-chat rc=10 `self_addressed`，一度被判 rc=75「派单不完成」**，
  于是"第一次入队 rc=0"这条判据当场假红（实测 ④ C4-A-FIRST）。
  口径：**自我寻址是 no-op 不是失败** —— 记 `state=self_addressed`、`rc=0`、不投递（`ag-chat` 也必拒）。
  注意 `--no-deliver` / `DISPATCH_SCHED_EVENT_DRY=1` **不走这条捷径**：那两个口用来核"将要投给谁"。
- **坑 2：`--no-deliver` 的语义就是"不落 chats 行"**，拿 chats 行当"投出去了"的证据会永久拿不到
  （0358 的 A15 曾因此恒红）。核收件人请读 `dispatch-poll` 自己打的那行 `[sched-event] <task> → <seat>（…）`。
- 判据件：`tools/criteria-08-scheduler-route.py --check`（C3 无生产台账证据时为 `W` 不是 ✅）
  / `--negctl`（4 注入 + 1 正控）/ 自测 `tools/_test-criteria-08.py`（16 断言，含 A16 自我寻址反例）。
