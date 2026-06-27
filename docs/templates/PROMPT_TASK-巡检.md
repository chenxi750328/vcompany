# PROMPT · 系统工程师巡检

> **基线 ID**：`task-syseng-inspection` · `data/chenfangsi/AGENTS.md`

三层：存活 → 通路(inbox→outbox) → 一致性(route)。

每行 `[OK|WARN|FAIL] 组件`；**heartbeat** 须 POST `/api/heartbeat/ping`。
