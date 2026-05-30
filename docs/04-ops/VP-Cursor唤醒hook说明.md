# VP Cursor 唤醒 hook 说明

## 问题

脑干/小脑只写 `/home/cx/vcompany/.vp-brain-wake`，**不会**自动打开 Cursor。

**真源脚本**：`vcompany/scripts/vp-cursor-wake.py` → 安装复制到 `~/.cursor/hooks/`（改仓内后须跑 `install-vp-cursor-hooks.sh`，否则仍是旧版）。

唤醒正文含 **思维规则**（`vp_brain_prompts.py`）+ 左右互搏议题；`stop` 每 wake **最多 1 次** followup，避免空转挂死。

## 安装（一次性）

```bash
/home/cx/vcompany/scripts/install-vp-cursor-hooks.sh
# 然后在 Cursor：Settings → Hooks 确认 Loaded，或重启 Cursor
```

真源：

- `~/.cursor/hooks.json`
- `~/.cursor/hooks/vp-cursor-wake.py`
- 仓内副本：`vcompany/.cursor/hooks.json`、`scripts/vp-cursor-wake.py`
- 规则兜底：`agentfuture/.cursor/rules/vp-brain-wake.mdc`

## 行为

| 事件 | 行为 |
|------|------|
| `sessionStart` | 若 wake 存在且非 12–14 休息 → `additional_context` + env `VP_BRAIN_WAKE=1` |
| `stop` | **仅 escalate 理由**且未 consumed → `followup_message`（loop_limit=**2**） |

**不烧 TOKEN 的原则**：`plan_approved_continue` 等日常态 **不写 wake、不 stop 续作**。

日志：`vcompany/data/vp-cursor-hook.log`

## 验收

```bash
echo '{"hook_event_name":"sessionStart"}' | ~/.cursor/hooks/vp-cursor-wake.py
# 应输出含 additional_context 的 JSON（wake 存在时）
```

## consumed

本回合 VP 干完一轮后，编辑 `.vp-brain-wake` 设 `cursor.consumed: true`，避免 stop 无限续作。
