# 陈方柱 AG · OpenClaw ↔ Cursor IDE 任务契约 v0（prototype）

> 目标：OpenClaw 把"架构任务"派给陈方柱，按 token 成本分流：
> - **日常**走 headless `cursor-agent`（grok-4.3 等，订阅内，**0 opus token**，可并发）
> - **深审/互搏**才唤醒常驻 Cursor IDE 会话（opus，**按任务付费**）
>
> 监听/路由层为 **0-token**（纯 python 轮询，不调 LLM）；opus 仅在真有 deep 任务时被唤醒一次。

## 目录

| 路径 | 用途 |
|------|------|
| `data/chenfangzhu/inbox/<id>.json` | OpenClaw 投递的任务 |
| `data/chenfangzhu/outbox/<id>.json` | 执行结果（OpenClaw 回读） |
| `data/chenfangzhu/done/<id>.json` | 已处理的任务归档 |

## 任务 schema（inbox/<id>.json）

```json
{
  "id": "task-0001",
  "persona": "陈方弦",
  "taskType": "routine | deep_review | debate",
  "model_hint": "grok-4.3",
  "prompt": "请评审以下 OR 的架构合理性……",
  "cwd": "/home/cx/vcompany",
  "createdBy": "openclaw:main",
  "createdAt": "2026-06-06T08:50:00+08:00"
}
```

- `taskType=routine`（默认）→ 0-token 层直接跑 headless `--model model_hint`（默认 grok-4.3），**不唤醒 opus**。
- `taskType ∈ {deep_review, debate}` → 路由器 emit 哨兵 `AGENT_LOOP_WAKE_chenfangzhu` → 唤醒 opus IDE 会话处理。

## 结果 schema（outbox/<id>.json）

```json
{
  "id": "task-0001",
  "status": "done | error",
  "route": "headless:grok-4.3 | opus-ide",
  "model": "grok-4.3",
  "output": "……评审结论……",
  "startedAt": "...",
  "finishedAt": "...",
  "tokenNote": "headless cursor-agent: subscription, 0 opus token"
}
```

## 📅 2026-06 opus 降级说明
- **现在**：opus 超额 → deep 任务自动降级 `grok-4.3` headless。
- **灵芽应急**：任务标注 `"fallback_to_lingya": true` → 路由器挪到 `lingya-fallback/` 目录，**不自动调灵芽**（metered 烧钱，禁止自动），由人工/OpenClaw 手动 `sessions_spawn` 给 `chenfangxian`（灵芽 claude-sonnet）处理。
- **6/20**：opus 恢复后，deep 任务恢复哨兵→IDE-opus 路径。
- 路由器逻辑：`CFZ_OPUS_UNAVAILABLE=true` 启用降级；不设则正常 emit 哨兵。

## TOKEN 成本模型

| 状态 | 成本 |
|------|------|
| 空闲（无任务） | 0（路由器只 sleep+glob） |
| routine 任务 | 0 opus token（headless 订阅内） |
| deep 任务 | 1 次 opus 唤醒/任务 |

→ **opus 成本 = O(deep 任务数)，非 O(时间)**。省钱闸门（后续）：每日 opus 任务上限、批处理、工作时段闸。

## 组件

- `chenfangzhu-router.py` — 0-token 轮询路由器（routine→headless；deep→哨兵唤醒）
- `chenfangzhu-exec.py` — headless 执行器（调 `cursor-agent -p --model …`）

## 与终态（分身 OR）的关系

v1 = 独立 AG 陈方柱。终态：人格 `陈方弦` 与运行时 profile（灵芽-opus / cursor-ide-opus / headless-grok）解耦，OpenClaw spawn 按 `profileId` 选运行时——列为 OR 架构目标（`agent-runtime-profiles.json` 已具备人格/运行时分离基础）。
