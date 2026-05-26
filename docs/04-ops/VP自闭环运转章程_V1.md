# VP 自闭环运转章程 · V1

> **总裁要求**：不要等窗口踢屁股；**日计划你先报、我批**；你自闭环干；**PDCP/TR1 我参加**，方案提前约时间。

---

## 0. 总裁不必管启停

**脑干 / 小脑** 是 VP 自闭环基础设施（零或近零 TOKEN），**不需要总裁批准日计划条目**。  
总裁只批 **《日计划》内容**；批后由脑干写 `.vp-stem-state`、小脑维持 `.vp-brain-wake`，**大脑（本 Cursor 会话）** 被唤醒后执行，无需总裁催。

启停：`systemctl --user enable --now vp-brainstem vp-cerebellum`（单元见 `deploy/systemd/`）。

---

## 1. 三层（VP 专用）

```text
脑干 vp-brainstem.sh     →  vcompany/.vp-stem-state（零 TOKEN）
小脑 vp-cerebellum.py    →  vcompany/.vp-brain-wake（Ollama 过滤，可选）
大脑 陈小五 Cursor        →  读 wake + 日计划「已批」→ 执行 → 写回证据
```

| 层 | 频率 | 做什么 |
|----|------|--------|
| **脑干** | 15min | 日计划是否已批、TB-001 进度、gateway、ollama、看板 mtime |
| **小脑** | **30min** | **仅实质变化**（gateway 挂、日计划新批、Charter 进 inbox）→ WAKE；**不**刷「已批仍继续」 |
| **大脑** | 唤醒或日计划块 | 改 vcompany、验收、提交；**不**为刷存在感调 Sonnet |

与旧 PM 脑干的区别：**不依赖 workflow-engine**；盯 **vcompany/** + **vcompany-inbox/**。

---

## 2. 日循环（默认北京时间）

| 时刻 | 动作 | 总裁参与 |
|------|------|----------|
| **09:00 前** | VP 发 **《日计划》** `docs/04-ops/日计划/YYYY-MM-DD.md`，状态 `待批` | **≤5 分钟** 批复「批准/改项」 |
| **09:30–18:00** | VP 按已批计划自闭环；脑干/小脑驱动 | **否**（除非 WAKE=升级） |
| **12:00–14:00** | **总裁休息禁区**：不评审、不催办、小脑不刷 wake | **总裁休息** |
| **18:00** | VP 发 **《日闭环》** 摘录：完成项 + 证据路径 + 明日预告 | 扫一眼即可 |
| **预约块** | PDCP/TR1/方案评审 | **总裁到点**（见评审日历） |

---

## 3. 日计划格式（真源）

路径：`docs/04-ops/日计划/YYYY-MM-DD.md`

```markdown
# 日计划 YYYY-MM-DD
- 状态: 待批 | 已批
- 批注: （总裁填写）

## ⚠️ 预置条件与约束（含费用 · 置顶）
| # | 类型 | 条件 | 未满足时 |
（费用门禁、cap、通道余额、IPD顺序、服务、总裁时刻）

## 目标（≤3）
## 任务表
| ID | 任务 | 产出路径 | 时段 | 需总裁 |
## 评审预约
| 事项 | 时间 | 材料路径 |
```

**未批不执行**（紧急 P0 除外：脑干 tier-0 写 wake）。

---

## 4. 唤醒 VP（Cursor）的合法入口

```text
脑干/小脑 → 写 .vp-brain-wake（action=vp_execute, cursor.consumed=false）
         → Cursor hook vp-cursor-wake.py
              · sessionStart：注入 additional_context（新会话）
              · stop：followup_message 链式续作（同会话 agent 停后）
         → 规则兜底：agentfuture/.cursor/rules/vp-brain-wake.mdc
```

| # | 入口 | 说明 |
|---|------|------|
| 1 | `.vp-brain-wake` | 小脑/脑干写入；**须已装 hook** |
| 2 | 总裁消息 | 显式 @ 或对话 |
| 3 | `~/.cursor/hooks.json` | 安装：`scripts/install-vp-cursor-hooks.sh` |

**局限**：无活跃 Agent 会话时，hook 不能凭空开窗口；需 **stop 链** 或 **你发一条消息** 触发。  
**禁止**：靠 `.pm-alert` 每 30s 刷屏（旧教训）。

### 4.1 左右互搏（无新消息时仍给大脑「输入」）

**问题**：Cursor 大脑 **无 wake 不会自转**；旧小脑只盯 gateway/日计划变更，**不产生新思路**。

**解法**：小脑读 **`data/vp-debate-queue.jsonl`**（大脑或 VP 预置议题），按间隔写 `reason=debate_tick` 的 wake：

```text
大脑（Cursor）──add──► debate-queue（topic + challenge）
小脑（零云 TOKEN）──读 pending──► .vp-brain-wake + debate.{topic,left_challenge}
hook stop 链 / sessionStart ──► 大脑：支持→反对→TR1 结论 → vp-debate-queue.py done
可选左脑：Ollama 本地（config debate.ollama_enabled=true，仍零云 TOKEN）
```

| 角色 | 组件 | TOKEN |
|------|------|-------|
| **左脑·质疑** | 队列 `challenge` 或 Ollama | 0 云 |
| **右脑·裁决** | Cursor 本会话 | 仅唤醒时 |
| **调度** | `vp-cerebellum.py` · `debate.min_interval_sec`（默认 1h） | 0 |

命令：`python3 scripts/vp-debate-queue.py list|add|done`  
配置：`data/vp-cerebellum-config.json` → `debate.enabled`、`brain_wake_reasons` 含 `debate_tick`。

**与总裁休息**：12:00–14:00 小脑 **不写** debate wake（与 escalate 同）；大脑可在会前静默改文档。

**思维规则**：凡小脑/ hook 唤醒，注入 `scripts/vp_brain_prompts.py` 中 **【思维规则 - 强制发散&自我驱动】**（总裁 2026-05-26）。

**排障（唤醒无效 / stop 空转）**：

| 现象 | 原因 | 处理 |
|------|------|------|
| debate 不触发 | `~/.cursor/hooks/vp-cursor-wake.py` **未同步** 仓内脚本 | `scripts/install-vp-cursor-hooks.sh` |
| stop 反复无输出 | 已完成议题 wake 未 `consumed` | 小脑 `reconcile_stale_wake`；或手动 `consumed=true` |
| 小脑逻辑旧 | systemd 未重启 | `systemctl --user restart vp-cerebellum` |

---

## 5. 总裁保留场次（必参加）

见 `总裁评审日历_PDCP-TR1.md`：

- **PDCP1** 概念 Go/No-Go  
- **TR1** 立项评审  

VP 提前 **≥24h** 把材料路径写入日计划「评审预约」。

---

## 6. 修订

- `20260526` V1 总裁裁定自闭环  
- `20260526-2` §4.1 左右互搏：debate-queue + debate_tick wake  
