> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# DFX 与 TOKEN 接口 · 与 AG 后端解耦 · V1

> **问题**：DFX（含 TOKEN）能否与 OpenClaw/具体 AG 后端解耦？TOKEN 能否与 **业务调用方**（BA、任务、项目）对齐？  
> **原则**：**观测面** 独立；**执行面** 可换；事件带 **业务上下文**，不按「哪个进程调了 API」记账。  
> **编制**：陈小五-VP · 2026-05-26

---

## 1. 为什么要解耦

| 现状痛点 | 目标 |
|----------|------|
| TOKEN 散落在各通道账单、难对齐「团建/TB-001」 | 按 **businessId / taskId / BA** 汇总 |
| 看板若直连 spawn 实现，换运行时就要重写 | 看板只读 **DFX API** |
| DFX 检查混在 AG 会话里 | DFX = **旁路采集** + 门禁脚本 |

---

## 2. 两层接口（执行 vs 观测）

```text
  业务调用方                编排层                 运行时适配器
 (PO/FlowRunner)          (vcompany)            (OpenClaw…)
       │                        │                        │
       │  startTask(ctx)        │  spawn(adapter,…)     │
       ├───────────────────────►├───────────────────────►│
       │                        │                        │
       │                        │     UsageEvent ───────┼──┐
       │                        │◄───────────────────────┘  │
       │                        ▼                             │
       │                   DFX Collector                      │
       │                   (本仓/Redis/文件)                   │
       │                        │                             │
       ▼                        ▼                             │
  dashboard / VP 报告 ◄── Query API (按 business 过滤) ◄────┘
```

| 接口 | 职责 | 依赖 AG 后端？ |
|------|------|----------------|
| **IRuntimeAdapter** | spawn、cancel、health | **是**（可插拔实现） |
| **IDfxCollector** | 收事件、聚合、告警 | **否** |
| **IDfxQuery** | 看板/报表查询 | **否** |

---

## 3. UsageEvent 事件模型（核心契约）

**文件真源（M0/M1）**：`data/usage-events/{YYYY-MM-DD}.jsonl`  
**后续可迁**：Redis Stream / 小 HTTP 服务 — **schema 不变**。

```json
{
  "eventId": "uuid",
  "ts": "2026-05-26T15:00:00+08:00",
  "type": "token.usage",
  "business": {
    "projectId": "vcompany",
    "activityId": "BA-03",
    "taskId": "TB-001",
    "flowId": "tb-001-wave1",
    "stepId": "BM-QA-01",
    "beatId": "optional-pm-beat"
  },
  "actor": {
    "callerType": "human|po|flow_runner|vp",
    "callerId": "main",
    "agentId": "llama-agent",
    "agentName": "陈正齐"
  },
  "channel": {
    "supplier": "DeepSeek",
    "model": "deepseek-chat",
    "route": "proxy|cursor|shell|local"
  },
  "usage": {
    "promptTokens": 1200,
    "completionTokens": 400,
    "estimatedCostCny": 0.08
  },
  "dfx": {
    "latencyMs": 4500,
    "outcome": "ok|fail|timeout",
    "disciplineOk": true
  },
  "traceId": "tb-001-run-20260526-001"
}
```

### 3.1 与业务调用方对齐

| 字段 | 谁填 | 对齐什么 |
|------|------|----------|
| `business.activityId` | 编排层 | **BA-03** 团建、**BA-05** 巡检 |
| `business.taskId` | 编排层 | **TB-001**、未来 TR1-xxx |
| `business.stepId` | Flow Runner | benchmarkId / flow step |
| `business.beatId` | PM | 执行令、站会节拍 |
| `actor.callerId` | 调用栈 | PO main vs 自动 Flow |

**规则**：任何 spawn **之前** 由编排层生成 `traceId` + `business` 块；适配器 **原样附带** 上报，AG 后端 **不得** 自造 businessId。

---

## 4. DFX 统计范围（含可靠性 · 非正常路径）

| 类别 | 指标 | 来源 | 与业务对齐 |
|------|------|------|------------|
| **成本** | `billable` costCny、cap 使用率 | UsageEvent | taskId；**失败尝试单独列** |
| **性能** | latencyMs、P95 | UsageEvent.dfx | stepId、agentId |
| **可靠** | outcome、**attemptNumber**、**errorCode E1–E5** | roster + 事件 | [TB-001 可靠性](../03-ipd/TB-001-可靠性异常与重试_V1.md) |
| **重试** | 重试次数、重试 TOKEN、**green 后误重跑=0** | UsageEvent `billable` | 防浪费审计 |
| **纪律** | disciplineOk | 策略引擎 | E3 不重试 |
| **可用** | gateway、代理 | org-health | E4 |
| **质量** | score、grade、artifactOk | benchmark-check | 先验收后计费 |

### 4.1 事件扩展（重试/异常）

```json
"retry": {
  "attemptNumber": 2,
  "maxAttempts": 3,
  "retryOfEventId": "uuid-prev",
  "billable": false,
  "errorCode": "E1|E2|E3|E4|E5"
}
```

| `billable` | 含义 |
|------------|------|
| `true` | 计入 cap（通常最后一次成功 attempt） |
| `false` | 记入 DFX 报表，**默认不计入** ¥50 主账；累加超过 **重试预备池 ¥10** 须 VP 告警 |

**DFX Query API（逻辑接口，M1 可实现为 Python CLI）**：

```bash
# 按业务任务汇总 TOKEN
python3 scripts/dfx-query.py --task-id TB-001 --group-by agentId

# 按 BA 汇总
python3 scripts/dfx-query.py --activity-id BA-03

# VP 日检
python3 scripts/dfx-query.py --date 2026-05-26 --over-cap
```

看板 `dashboard/index.html` **只调 Query**，不读 OpenClaw 内部状态。

---

## 5. 与 AG 后端的边界

| AG 后端（OpenClaw）只做 | DFX 层做 |
|------------------------|----------|
| 执行 spawn、返回会话结果 | 定义 schema、存事件 |
| （可选）回传 raw token 数 | 换算 costCny、写 business |
| 网关、模型路由 | cap 门禁、告警、看板 |

**适配器伪代码**：

```text
onInvokeAsync(req):  // OpenClaw: sessions_spawn → 立即 runHandle
  assert req.business.taskId
  emit UsageEvent(pending, ...)
  handle = openclaw.sessions_spawn(req.agentId, req.prompt)
  return handle

onAwait(handle):       // yield / poll / event
  result = openclaw.await_terminal(handle)
  emit UsageEvent(final, usage=result.tokens, outcome=result.outcome)
  return result

onInvokeSync(req, timeout):  // M0 PO 串行批
  h = onInvokeAsync(req)
  return onAwait(h, timeout)
```

换 **非 OpenClaw** 后端 → 只换适配器；**Collector + Query + dashboard 不变**。

---

## 6. 可复用与借鉴（非耦合）

| 来源 | 借鉴什么 | 是否依赖 |
|------|----------|----------|
| 历史 `token-audit` 思路 | per-agent、per-day、通道分栏 | **仅字段设计**，不引代码 |
| `tb-001-roster.json` | spentCny、per-agent 行 | **升级为** flow-run + 事件流 |
| `org-health.sh` | 零 TOKEN 探针 | 写入 `type=infra.probe` 事件 |
| 能力矩阵 CAP/BA | `activityId` 枚举真源 | vcompany 域层 |

---

## 7. M0 立即可做（不大改架构）

1. PO spawn 前写 `traceId` + `business` 到 `data/runs/{traceId}.json`  
2. 手工或脚本把 TOKEN 填入 `usage-events.jsonl`（与 roster `costCny` 对齐）  
3. `dfx-query.py` 验证 TB-001 总花费 ≤ cap  
4. 团建结案：`tb-001-summary.json` + 事件流 **双证据**  

M1 再把 (2) 自动化进适配器。

---

## 8. 修订

- `20260526` V1 首版
