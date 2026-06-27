# VP 统一桥 · OpenClaw ↔ IDE 任务契约 v1

> 目标：OpenClaw / VP 把任务派给 IDE 驻留 AG（Cursor、Gemini），按 token 成本分流。
> 监听/路由层为 **vp-bridge-router.py**（0-token，纯 python 轮询，不调 LLM）。
>
> **陈方无详述**（`/process-inbox` 溯源、团队复盘）：[`docs/04-ops/陈方无GeminiIDE文件桥与process-inbox_V1.md`](../../docs/04-ops/陈方无GeminiIDE文件桥与process-inbox_V1.md)

## 通道

| 通道 | AG | IDE | 执行方式 | 唤醒 |
|------|----|-----|----------|------|
| `chenfangzhu` | 陈方柱 | Cursor IDE Ultra | routine→headless grok；deep→哨兵 opus | 哨兵 |
| `chenfangwu` | 陈方无 | **Gemini IDE 订阅聊天** | pywinauto UI 自动化 | `/process-inbox` |

## 陈方无 · Gemini IDE 订阅聊天（pywinauto）

**不是 API Key，不是 A2A Agent，不是 DS 顶替** — 走 VS Code 里 Gemini **聊天面板**（$199/年 IDE 订阅）。

### 前置条件（Windows）

1. **至少**打开 `chenfangwu-gemini.code-workspace` 这一个 VS Code 窗口（Remote-WSL）
   - **可以同时开别的 VS Code / Cursor / 浏览器** — 脚本按标题 `chenfangwu-gemini` 精确找窗，不会误操作别的窗口
   - 若该工作区没开 → 脚本报错，不会乱发按键
2. Gemini 扩展已登录
3. **Gemini 聊天面板保持打开，光标在输入框**（脚本盲打，不自动开面板）

### 数据流

```
VP/OpenClaw → data/chenfangwu/inbox/<id>.json
    → vp-bridge-router.py (WSL, 0-token)
    → chenfangwu-ui-exec.py
    → Windows: chenfangwu-ui-wake.py (pywinauto)
    → Gemini 聊天面板执行 GEMINI.md /process-inbox
    → outbox/<id>.json + done/
```

### 投任务（WSL）

```bash
cat > /home/cx/vcompany/data/chenfangwu/inbox/task-xxx.json << 'EOF'
{ "id": "task-xxx", "persona": "陈方无", "taskType": "market_insight",
  "prompt": "……", "createdBy": "vp-陈小五" }
EOF
# 路由器 10s 内自动派发；或手动：
python3 tools/chenfangzhu/chenfangwu-ui-exec.py data/chenfangwu/inbox/task-xxx.json
cat data/chenfangwu/outbox/task-xxx.json
```

### 关键文件

| 文件 | 作用 |
|------|------|
| `C:\Users\chenx\vcompany-bridge\chenfangwu-ui-wake.py` | Windows pywinauto 唤醒（极简盲打） |
| `data/chenfangwu/GEMINI.md` | 持久指令（/process-inbox） |
| `tools/chenfangzhu/chenfangwu-ui-exec.py` | WSL 侧执行器 |

### 已知阻塞

- Gemini 聊天输入框在 webview 内，UIA 树看不到内部元素
- 若聊天面板未打开或焦点不在输入框，盲打会失败
- 待用户提供 Gemini 聊天面板快捷键后，可升级为「自动开面板 + 聚焦」

## 陈方柱 · Cursor IDE（Ultra 恢复 2026-06-08）

- `deepEnabled: true` — deep 任务走哨兵唤醒 IDE opus
- 日预算 ¥50（见 `ag-cost-config.json` → `cursor-ide.dailyBudgetCny`）
- 仅 `quotaExceeded: true` 时降级 DS Pro headless

## taskType 路由（`vp-bridge-router.py` · `DEEP_TYPES`）

| taskType | 路由 | 说明 |
|----------|------|------|
| `routine` | headless CLI（grok 等） | 绿区/CLI 区内自动执行 |
| `auto` / `heartbeat` | IDE 轻量唤醒 | 须 IDE 会话 POST ping API，禁止 headless 冒充 |
| `deep_review` / `debate` / `互搏` / `market_insight` | deep → IDE 哨兵 | 架构深审/互搏 |
| `syseng_inspection` / `bridge_health` | deep → IDE 哨兵 | 三层巡检（存活→通路→一致性）；`bridge_health` 重点验路由器+三通道端到端 |

真源：`tools/chenfangzhu/vp-bridge-router.py` 的 `DEEP_TYPES` / `IDE_LIGHT_TYPES`。

## 任务 schema（inbox）

```json
{
  "id": "task-xxx",
  "persona": "陈方无",
  "taskType": "routine | market_insight | deep_review | bridge_health | syseng_inspection",
  "prompt": "……",
  "createdBy": "vp-陈小五"
}
```

## 结果 schema（outbox）

```json
{
  "id": "task-xxx",
  "status": "done",
  "route": "gemini-ide-chat",
  "model": "gemini-2.5-pro",
  "output": "……",
  "tokenNote": "gemini ide subscription (pywinauto)"
}
```

## inbox / outbox 与调度（全 VC 统一纪律）

**outbox = 本任务闭环产物**（对应同一 `id` 的处理结果）。AG 写完 outbox 并归档 `inbox→done` 即**本条任务结束**，不等于自动派下游。

**禁止 AG↔AG 点对点乱发**（TR1 §1.2 / OR-GOV-001）。若处理结果需要触发新流程：

| outbox 类型 | 谁读 | 下一步 |
|-------------|------|--------|
| `status: done`，无下游 | PO / 调用方 | 读 outbox 验收即可 |
| `needsDispatch: true` + `dispatchHint` | **陈小二 PO** | PO 仲裁后 spawn 下一 AG 或 `bridge_enqueue.py` 写目标 inbox |
| `kind: issue`（`ISSUE-*`） | **PO 分派队列** | 登记 `data/issues/` → 按组件指派责任 AG |
| P0 / 总裁令 / CCB | **VP** | 写 `.vp-brain-wake` 或总裁台；非常规日常调度 |

角色分工：

- **调度器 = 陈小二（PO，`ag-main`）**：选 agentId、写 delta prompt（artifactRefs 路径，非全文转发）、spawn / bridge_enqueue。
- **VP（陈小五）**：治理、互搏、P0 拍板；**不是**每条 outbox 的日常路由器。
- **vp-bridge-router.py**：0-token **传输层**（inbox→执行→outbox），只服务文件桥通道（陈方柱/陈方无/陈方思），**不做编排仲裁**。

OpenClaw spawn 路径：`PO → sessions_spawn → AG 执行 → 结果回 PO`（无 AG 横向传话）。  
文件桥路径：`PO/总裁 → bridge_enqueue → inbox → 路由器 → AG IDE → outbox → **PO 读回**。
