> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# VC-V1-架构设计 · 附录A · 运行时与 Adapter · V1

> **附录A** · 从属于 [VC-V1-架构设计](VC-V1-架构设计.md) · **非独立集成评审交付件**  
> **分层真源** · 主交付件 **§3.1**（L1–L5）；本文 **不** 再定义第二套分层  
> **用途** · TR1 冻结 **IRuntimeAdapter**、同步/异步语义、IDE 桥接实现面  
> **实现** · M1+ / TR2–TR3；TR1 只冻结契约与 schema  

---

## 1. 与主架构的关系

| 主题 | 主交付件 | 本附录 |
|------|----------|--------|
| 领域架构 4+1 | `VC-V1-架构设计` §1–§8 | 不重复 |
| L1–L5 词典 | §3.1 | 仅引用 |
| 触发面 | §5.5 | 运行细节 §4 |
| Adapter 契约 | §5.2 SR-IF-04 | §2 展开 |
| IDE 桥 | §5.3 | §4 |

---

## 2. IRuntimeAdapter（L3 · TR1 冻结）

### 2.1 职责边界

| 层 | 做 | 不做 |
|----|-----|------|
| **L2 编排** | traceId、business.*、选 agentId、重试策略 | 直连 HTTP/WS |
| **L3 Adapter** | 映射「执行一次 AG 任务」到 OpenClaw/未来 SDK | 算总账、写看板 |
| **L4 观测** | 收 UsageEvent | 决定编排分支 |

### 2.2 逻辑契约

机读：`data/schemas/runtime-invoke-v1.schema.json`

核心字段（摘要）：

```text
InvokeRequest: agentId, prompt, taskId, business{taskId, traceId, ...}
InvokeResult: runId, status, artifactRefs[], terminalReason
```

TR1 实现：`OpenClawSpawnAdapter (v1)` · Mock · 未来 SDK。

---

## 3. 同步 vs 异步（OpenClaw v1 实测）

| 事实 | vcompany 策略 |
|------|----------------|
| OpenClaw spawn **异步** | Adapter 提供 **同步语义** 便于 M0 PO 串行验收 |
| 并行批 | 多 `invokeAsync` + `awaitAll`（M1）；M0 建议串行 sync 控 cap |

结论写入 PDCP 成本行时 **只引用** 本节 + 主文档 §5.3.2，不在 PDCP 新写 Adapter。

---

## 4. 运行时通道（L3 实现面）

### 4.1 OpenClaw Spawn

- Gateway `127.0.0.1:18789`  
- 编排经 `ag_dispatch` 唯一门面（preflight 后）

### 4.2 IDE 订阅桥（OR-RUNTIME-001）

| 桥 | AG | 机制 |
|----|-----|------|
| Cursor IDE-opus | 陈方柱 | inbox/outbox + notify 哨兵 |
| Gemini IDE | 陈方无 | 同构 + `/process-inbox` |

详述：`docs/04-ops/陈方无GeminiIDE文件桥与process-inbox_V1.md`

**纪律**：IDE 会话主动信号（heartbeat ping）> 文件特征推断（OR-VERIFY-001）。

### 4.3 TaskType Registry + Checker（OR-VERIFY-001）

- Registry（L2 数据）：`task-type-registry.json`  
- Checker（L3 纯函数）：按 taskType 验证 evidence，**fail-closed**  
- 完成裁决：主文档 §5.3.3 双信号  

### 4.4 触发面运行细节

health-steward / pm-loop **只唤醒 L2**（heartbeat WO、scheduling-input 刷新），纪律见主文档 §5.5。

---

## 5. 端到端数据流（编排 ↔ Adapter）

```text
[L1 benchmark/Charter]
        │
        ▼
[L2 PO] traceId + business + artifactRefs 意图
        │
        ▼
[L3 Adapter] invoke → OpenClaw / IDE 桥
        │
        ▼
[固定路径产出] docs/* · data/* · roster 行
        │
        ▼
[L4] autoCheck 脚本 · UsageEvent · team-channel-health
```

跨 AG 规则（M0）：

1. 禁止 AG↔AG 传话；仅 PO→AG + 共享文件  
2. 下一 AG 不依赖上一会话；PO 给 **路径引用**（delta prompt）  
3. 等价 Workflow `stageOutputs[]`：**artifactRefs + roster**

---

## 6. 与 TR2 / TR3 的边界

| TR | 本附录 |
|----|--------|
| TR1 | 冻结 schema + 语义 + 桥接纪律 |
| TR2 | Registry/Checker/issue_flow **代码**与 CI gate |
| TR3 | FlowRunner 声明式编排、FLOWTEST 全链 |

---

## 7. 修订

| 日期 | 说明 |
|------|------|
| 2026-06-11 | **附录化重写**；废止独立 L1–L5 域图；分层并入主交付件 |
| 2026-06-10 | §6.8 TaskType Registry（已并入主文档 §5） |
| 2026-05-26 | V1 首版 Adapter/同步异步 |

---

*附录 · 对齐 [VC-V1-架构设计](VC-V1-架构设计.md) · 2026-06-11*
