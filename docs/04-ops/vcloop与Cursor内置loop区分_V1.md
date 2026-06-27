# vcloop 与 Cursor 内置 `/loop`

> **真源**：[`VP小脑与秘书机制参考_V1.md`](VP小脑与秘书机制参考_V1.md) **§4.8.0–§4.8.6** · [`.cursor/commands/vcloop.md`](../../.cursor/commands/vcloop.md)

## 一句话

- **LOOP 轨（消费小脑 wake）= Cursor 内置 `/loop`**（loop Skill + 本主会话 notify）。  
- **A 层（小脑写 wake）= 项目脚本**（`vp-cerebellum.py`、router 等）。  
- **`scripts/*-loop-bridge.py` ≠ 内置 `/loop`** — 遗留脚本，**禁止**写入 Recovery SOP。

## 快速跳转

| 主题 | 位置 |
|------|------|
| 强制要求 | §4.8.0 |
| 用户 `/loop` 示例 | §4.8.2 · `vcloop.md` 步骤 LOOP |
| 禁止 loop-bridge 冒充 | §4.8.6 |
| HOOK + LOOP 双轨 | §4.5 · §4.9 |
