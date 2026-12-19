# TR1 · SmartAG 领域架构与运行时

> 落格依据：`vcompany/docs/05-arch/VC-V2-arch.md` §3.1–§3.3（5 层 × 3 面）
> 撰写者不自签（§15）。verdict 留空待 VP/QA。

## 1. 落格矩阵（5 层 × 3 面）

| 层 | SmartAG 组件 | 面 | 说明 |
|---|---|---|---|
| L1 决策治理 | 无（SmartAG 不自建 L1） | — | Go/No-Go 挂 vcompany `gate` 接口，不绕过门禁 |
| L2 经营管理 | 度量面板 `site/serve.py` | 管理 | 只读观测；不做调度决策（调度归 SCHEDULER，M0 §7） |
| L3 业务执行 | 无独立执行臂 | 数据 | 执行由派发层决定 |
| L4 能力资源 | `data/ag-capability-registry.json`、`data/artifact-registry.json` | 管理 | 能力与 artifact 注册走数据真源 |
| L5 运行基座 | `src/gateway`（runtime-adapter / route-selector）、`src/engine/verifier`（checker 纯函数） | 数据 + 控制 | 对上窄接口见 §2 |

**红线遵守**：不自建第二套 L1；层号不用目录名代替；契约 YAML 待提交（缺口见 §5）。

## 2. Adapter 接口（同步 / 异步）

| 接口 | 面 | 同/异步 | payload | fail-closed |
|---|---|---|---|---|
| `invoke` | 数据(+控制路由) | 异步 | task, persona, profile? → outboxRef | 不可达退避；超限 E1/E3 不伪造 |
| `capabilities` | 控制 | 同步读 | descriptor | 缺字段 → 保守降级 |
| `outbox` | 数据 | 异步文件 | route/start/finish/content/receipt | 缺字段 → FAIL |
| `health` | 管理 | 同步读 | status | 不可用 → 降级不静默 |
| `verify` | 控制 | **同步纯函数** | taskType, evidence → pass/reason | 白名单/时间差/未注册 → FAIL |

**已知偏离**：「model id = 路由」是第 5 个 L5 对上接口，超出白名单 4 个 → **须 CCB 登记**（`l5-interface-guard` 机判）。这是 SmartAG 接入前必须解决的前置条件。

## 3. 数据流 / 控制流 / 配置边（分轨）

```
数据面：任务文本 → 网关 → 后端 → 输出 → verify → 结果记录
控制面：tier 决定 → 路由选择 → 升级触发（须走 dispatch，INV-1）
管理面：策略表更新、artifact 审批（须 VP/CCB，INV-4）、面板观测
```

三条轨不混：面板不搬数据；网关不做调度决策；策略更新不绕过审批。

## 4. 不变量遵守声明

| INV | SmartAG 遵守方式 | 状态 |
|---|---|---|
| INV-1 单一派发 | 升级走 dispatch，无横向 AG 调用 | 设计声明；升级未实现 |
| INV-2 贵资源事件门控 | 分档决策缓存（400 字符 key）减少唤醒 | **部分**：仍是请求即唤醒，非事件门控 |
| INV-3 真源版本化机读 | registry/账本在 git；无验真脚本 | **缺口** |
| INV-4 演进须人控 | shadow → apply(approver) → active；自审批拒绝 | **已实现**，6 测试 |
| INV-5 fail-closed | 未知路由拒绝；无约束 → inconclusive | **已实现**，测试覆盖 |

## 5. 缺口（TR1 评审需明确）

1. 无契约 YAML `data/contracts/active/*.yaml` → 层/面归属未声明
2. 无 BOM 条目 → 「无 BOM 条目 = 未完成架构」
3. UsageEvent schema 不符（缺 eventId/business/actor/channel/dfx/traceId/retry）
4. wo_id 由适配器正则推断，违反 DFX §3.1（business 应由编排层生成）
5. 无 outbox 实现
6. 记忆接口在 vcompany 架构文档中未定义，需 CCB 定义
