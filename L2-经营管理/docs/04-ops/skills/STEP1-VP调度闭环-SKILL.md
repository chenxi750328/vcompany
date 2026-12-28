# STEP1 · VP 自己调度一个 TASK 并闭环（SKILL）

> **本文件唯一职责**：VP（陈小九-VP，`main` 分身）在自己会话里，按命令把一个 TASK 派出去、确认接单、拿到成果、走完闭环门禁。
> **不含**：接口设计（→ `STEP0-调度执行接口-SKILL.md`）、判据实现（→ `tools/criteria-0*.py`）、编制与职务（→ `config/dispatch/roster.json`）。
> **成立前提**：STEP0 已由 CTO 交付并验收（判据 ①–⑦ 机判可复算）。VP 不重复验证 STEP0 的机制，只验证**自己能不能用它**。

---

## 0 三分钟速查（每步都贴期望 rc）

| 步 | 目的 | 命令骨架 | 期望 rc |
|---|---|---|---|
| 1 | 查席位与忙闲 | `run-layer.py start --ag <短名> --task <task_id> --text … --dry-run` | 0 |
| 2 | 真派单 | 同上去掉 `--dry-run` | 0（rc=3 见 §1.3） |
| 3 | 确认接单 | `run-layer.py _ack-probe --session <sid> --needle <run_id>` | 0=真醒 / 3=没醒 |
| 4 | 等终态 | `run-layer.py wait <run_id>` | 0 完成 / 1 失败 / 2 超时 / 7 未接单 |
| 5 | 取成果 | `run-layer.py result <run_id>` | 0 |
| 6 | 核验（**必须换人**） | `check-receipt.py --task <task_id> --owner <执行席>` | 0 |
| 7 | 闭环 | `task-update.py --status closed …` | 0=关成 / 3=门禁拦 / 20=未双签 / 30=已关 |
| 8 | 收口 | `run-layer.py reap` | 0 |

**rc 一律直取，不接管道**：`cmd; echo rc=$?`。`cmd | tail` 拿到的是 `tail` 的码——今晚因此误判过一次。

---

## 1 派单

### 1.1 先查，别猜

```bash
python3 tools/org-query.py seat <短名>          # 短名 → ag_id / session / 是否在编
python3 tools/run-layer.py start --ag <短名> --task <task_id> --text '…' --dry-run ; echo rc=$?
```
`--dry-run` 不落 run、不唤醒，只回答「这个短名能不能唯一解析 + 目标忙不忙」。

### 1.2 真派

```bash
python3 tools/run-layer.py start --ag <短名> --task <TASK-ID> --sla 600 --text '【派单正文】
目标：…
验收：…（逐条可机判）
禁止：不改台账 / 不 commit / 不写 verified_by_ag
回报：一行 ACK + 结果文件路径' ; echo rc=$?
```
返回 `run_id`，并当场给出 `ack_by_turn / ack_turn`（10s 观察窗）。**没抓到不代表失败**，见 §3。

### 1.3 rc 表（不要自己发明含义）

| rc | 含义 | 你该做什么 |
|---|---|---|
| 0 | 已接单（真产生该 task 的 turn） | 继续 §4 |
| 3 | 目标已有一条未终结的同 task run（`duplicate_task`） | **别重派**，用返回的 `conflict_run_id` 去查那一条 |
| 4 | 短名无法唯一解析（歧义） | 换更精确的短名或 `--ag <ag_id>`；歧义是判据要求的行为，不是 bug |
| 5 | 会话链不匹配 | 席位会话被重建过，先 `org-query` 复核 |
| 6 | 会话已死 | 找编排席重建会话 |
| 7 | 未在窗口内观测到接单 | 见 §3，**先别判失败** |

---

## 2 队列派单（可选，与直投二选一）

```bash
python3 tools/dispatch-poll.py --enqueue --task <TASK-ID> --seat <短名> --note '…' ; echo rc=$?
python3 tools/dispatch-poll.py --once --delivery direct ; echo rc=$?
```
- `--enqueue` 重复同 task+同席 → **rc=3 `E_DUPLICATE_ENQUEUE`**（判据④）。
- 队列派单必须 `--delivery direct`；`defer` 会进摘要合并，**不等于已叫醒**。
- 投递是否真送达，只认 `--delivery-audit` 与 `chats.jsonl` 的 `state`，**不认**队列里写的 `ev=delivered`。

---

## 3 接单判定：晚醒 ≠ 失败

```bash
python3 tools/run-layer.py _ack-probe --session <sid> --needle <run_id> ; echo rc=$?
# rc=0 → {"acked": true, "turn": N, "how": "run_id", "at": "HH:MM:SS"}
# rc=3 → {"acked": false, "reason": "turn_not_found_in_tail", "task_id": ...}   ← 输出必须含 task_id
```

窗口内（默认 600s）`state=running` + `ack_pending=true` + `exit_code=None` 是**正常态**：既不判成功也不判失败。
超窗 → 终态 `ack_timeout`，`wait` 返回 **rc=7**。窗口外才补到 turn ⇒ 记 `ack_late`，**不改执行态**。

本地 27B 冷启动实测 running 位 +43s、turn +14s。**把 `ack_pending` 当失败处理 = 100% 假红。**

---

## 4 等终态与取成果

```bash
python3 tools/run-layer.py wait <run_id> ; echo rc=$?     # 0/1/2/7
python3 tools/run-layer.py result <run_id> ; echo rc=$?   # 结果文件内容
```
`completed` 但没有结果文件 ⇒ `result` 返回 **rc=66**（硬判据：干完没成果不算完成）。

---

## 5 闭环（这一步最容易假绿）

### 5.1 先自检门禁会怎么判（**注意：task-update 没有 `--dry-run`**）

`task-update.py` **写即改台账，没有演练档**（实测 `--help` 无 `--dry-run`；2026-12-01 E2E 席也撞过这条）。
所以在真关之前，**只用只读手段**预判：

```bash
python3 tools/criteria-05-06-closure-zombie.py --check ; echo rc=$?   # 门禁本身是否健康
python3 tools/check-receipt.py --task <TASK-ID> --owner <执行席> ; echo rc=$?  # C3
python3 tools/task-gate.py --seq <sid>:<seq> ; echo rc=$?             # C1/C2 引用的 seq 是否 ok
```

想在不写台账的前提下看自己在 C4 会被拦，只改 `in_progress` 状态那一段是安全的（`--status in_progress`
自签会**预检拒绝**：rc=3 `E_VERIFIER_NOT_INDEPENDENT`，零写入）。

### 5.2 真关（参数名照这个抄，别自拟）

```bash
python3 tools/task-update.py --id <TASK-ID> --status closed \
  --verify 'C1/C2 seq 实测 ok（<sid>:<seq> 派单与 <sid>:<seq> 核验）；C3 回执 rc=0；C4 核验人≠执行者；C5 交付物存在且在库' \
  --confirm-msg '<sid>:<seq>' \
  --reviewer-msg '<sid>:<seq>' \
  --reason-msg '<sid>:<seq>' \
  --deliverables '<路径1>@<commit>,<路径2>@<commit>' \
  --verified-by <核验席 ag_id> ; echo rc=$?
```

- 关闭时 `--verify` **必填**（门禁否决时用 `--clear-verified-by --reason` 清）。
- 核验人参数是 **`--verified-by`**（不是 `--verified-by-ag`）；理由核验走 `--reviewer-msg` / `--reason-msg` / `--confirm-msg`，三者都是 `<session_id>:<seq>` 形式，**机器会去会话日志里核对那条 turn 真的存在且文本非空**。
- `--deliverables` 是**逗号分隔的单参数**，逐项 `路径@commit`。

### 5.3 rc 表

| rc | 含义 | 处理 |
|---|---|---|
| 0 | 关成（台账 +1 行） | §6 |
| 3 | `CLOSURE_PREDICATE_FAILED`（C1–C7 有红） | 看输出点名的那条，补齐再关 |
| 20 | `E_NOT_DOUBLE_SIGNED`（未双签） | 让核验席在自己的 turn 里回一次，再关 |
| 30 | `E_DELIVERABLES_LOCKED_ON_CLOSED`（已关过，交付物不许改） | 不要再关，去查历史 |
| 1 | `E_CLOSED_NEEDS_DONE`（已是 closed 还想改状态） | 同上 |
| 27 | `E_ACTION_UNDECLARED`（动作未登记） | 报编排席，别绕过 |

### 5.4 三条硬红线

1. **`verified_by_ag` ≠ 执行者本人**（C4）。自己派自己验 = 门禁必拒。
2. **缺 deliverables 必 rc=3**（C5）；`data/`、`.git/` 这类目录**不算交付物**。
3. **重复关单必须零写入**：第二次关同一条，台账行数不许变。判据：
   ```bash
   wc -l < data/task-registry.jsonl ; # 关前
   wc -l < data/task-registry.jsonl ; # 关后，差 0
   ```

---

## 6 收口

```bash
python3 tools/run-layer.py reap ; echo rc=$?
python3 tools/run-layer.py status
# {"runs":N,"live":0,"zombies":N,"zombies_pending_reap":[...],"ack_pending":0}
```

**报数必须给五件**：`runs / live / zombies / 是否已 reap / 测量时刻`。
僵尸口径 = 已判定未回收（终态 ∪ unknown ∪ ack_timeout 且 `reaped_at` 空）。只抄一个 `zombies=0` 在异常态是空真。

---

## 7 VP 验收清单（自己勾，勾不上的写红）

| # | 判据 | 你的复算命令 | 通过标准 |
|---|---|---|---|
| 1 | 短名能派出去 | `run-layer.py start --ag <短名> … --dry-run` | rc=0 且解析到唯一会话 |
| 2 | 接单是真 turn | `_ack-probe --needle <run_id>` | rc=0 且 `turn` 是数字 |
| 3 | 未醒时 rc≠0 且带 task_id | `_ack-probe --needle TSK-NOSUCH-9999` | rc=3 且输出含该号 |
| 4 | 重复入队被拒 | `dispatch-poll.py --enqueue` 连发两次 | 第二次 rc=3 |
| 5 | 缺交付物关不掉 | `task-update.py --status closed`（不给 `--deliverables`） | rc=3 且点名 C5（**会改台账，别拿真卡试**） |
| 6 | 自签被拒 | `--verified-by <执行者本人>` | rc=3 且点名 C4 |
| 7 | 关成后台账 +1 | `wc -l data/task-registry.jsonl` 前后 | 差 1 |
| 8 | 终态都回收 | `run-layer.py status` | `zombies=0` 或 `zombies_pending_reap` 为空 |

八条全绿 → STEP1 可判 PASS。**任一条你自己没跑过就不许写绿。**

---

## 8 与 STEP0 的边界（别把责任混一起）

- STEP0 证明的是**机制存在且有反例自证**（CTO 交付）。STEP1 证明的是**VP 会用**。
- 判据件出问题（`criteria-*.py` 报错、rc 与结论不一致）→ 报 CTO，**VP 不修工具**。
- 席位、编制、会话不存在 → 报编排席，**VP 不重建会话**。
- 闭环门禁拦下你 → 补交付物/换核验人；**不许**改判据或跳过 `--verified-by-ag`。

---

## 9 踩过的坑（照抄即可避开）

1. `cmd | tail` 会吞掉 rc —— 今晚据此误判「`_ack-probe` 未接单也返回 0」。
2. `--delivery defer` 不是投递成功；摘要队列会合并、会判 `unresolvable_to` 记死信出队。
3. 裸 `session-id` 当收件人 ⇒ 死信。派单用**席位短名**，让工具去解析。
4. `cannot_start` / `duplicate_task` 被拒的行**不许占会话代次**，否则会把前一条真干完的 run 判成 `unknown`（已修，`counts_generation()`）。
5. 僵尸数是**活体**：`reap` 前后会变，报数必须带测量时刻。
6. 判据⑥在验收时刻红不红，取决于当时有没有未回收终态 run —— 所以验收包必须写清当时的三数。

---

## 10 STEP1 怎么被判（机判件，2026-12-01 22:20 新增）

STEP0 判的是**工具**（沙箱 + 注入故障），STEP1 判的是**一张真单走真链**。后者不能靠叙述，
所以给了独立判据件（只读生产台账，不写、不投、不关单）：

```bash
python3 tools/criteria-step1-vp.py --check --task <TSK-id>   # 判一张真单；rc=0 才算 STEP1 达成
python3 tools/criteria-step1-vp.py --negctl                  # 7 条反例（含 1 正控），self-证判据不是恒红
```

| 判据 | 绿的条件 | 红了说明什么 |
|---|---|---|
| S1 派过 | 该单有派发证据（`runs.jsonl` 的 RUN 行 或 `queue.jsonl` 的事件） | 卡是"凭空关掉"的：没有派单记录 |
| S2 收件人 | 席位短名能被 `seat-send --resolve` 解析到唯一会话；裸 sid 必须**会话真实存在** | 幽灵 sid / 占位符 / 解析不到的名字 |
| S3 接单 | 有 `ack_by_turn=true` 的 RUN 行（目标真产生了承载该单的 turn） | 只入队、没人醒 |
| S4 闭好 | `status=closed` + 交付物带 `path@commit` + `verified_by_ag` 非空且 ≠ 执行者 | 缺交付物 / 自签闭环 |
| S5 无僵尸 | 该单名下终态 RUN 全部有 `reaped_at` | 有 run 干完了没人回收 |

实测（2026-12-01 22:20）：

- `--check --task TSK-TEST-AC6-E2E-20261201-2135` → S1/S2/S3/S5 ✅、**S4 ❌（卡未登记）**，
  说明派单/唤醒/回收三段在**真链**上成立，缺的是"登记 + 关单"这一段。
- `--check --task TSK-DEL-0577` → S4/S5 ✅、**S1/S2/S3 ❌（无派发记录）**：
  那张卡是按⑤关单谓词造的，不是按调度派出去的 —— 两条短板正好互补，**没有一张卡同时满足五条**。
  这就是 STEP1 仍然没达成的机械证据（不是"我觉得没做完"）。
