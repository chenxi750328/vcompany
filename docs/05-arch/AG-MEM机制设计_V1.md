> **现行口径（2026-12-29）**：本文的抽象分层与治理结构继承；默认运行适配器已由 OpenClaw 换为 **DSH 0.2**（Web 3081 / reviews-site 8300）。现行平台约束见 [`平台约束_V2-DSH.md`](平台约束_V2-DSH.md)；文内 OpenClaw 期内容仅作历史查阅。

# AG-MEM 机制设计 · V1

> **状态**：draft（总裁免工单 2026-06-27；待陈方思写入系统设计 + 架构追溯）  
> **OR 真源**：`data/tr1-or-list.json#OR-MEM-001`  
> **父 OR**：`OR-CONTEXT-001`（session 下卸）· `OR-RUNTIME-001`（L5 运行时）  
> **机读 registry**：`data/ag-memory-consolidate-registry.json`  
> **能力描述符**：`data/runtime-capabilities.json#memory`  
> **L5 边界**：详设 `docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md` §2.3（对上仍 4 接口）

---

## 1. 问题陈述（TR1 集成评审漏项 closure）

| 漏项 | 后果 |
|------|------|
| 语义检索归 L5 还是 OpenClaw？ | OpenClaw `memory-core` 成为影子 L5 |
| consolidate 与 vector index 是否同一机制？ | 三套并行（ops / grep / sqlite） |
| L5 四接口对 MEM 是否够用？ | 未列入集成评审 CHECKLIST |
| `capabilities.memory.*` 未声明 | 路由/health 无法感知 degraded |

本设计 closure：**MEM 是 L5 内部子系统 + capabilities 字段**；不新增第 5 个 L5→上接口。

---

## 2. 定位与边界

```text
L2（dispatch / route-selector）
  │  invoke · capabilities · outbox · health
  ▼
L5 · AG-MEM（内部，不对上暴露 search API）
  ├── narrative   ag-memory-ops（consolidate / restore / save）
  ├── index       ag-memory-index（chunk + embed + sqlite-vec）
  ├── search      ag-memory-search（语义检索 + FTS 降级）
  └── adapter     OpenClaw memory-core / IDE hook 消费 VC 真源
```

**In**

- 全 AG 叙事记忆 consolidate/restore（已有 `ag-memory-ops`）
- 分 memberId 向量索引与语义检索（待实现 CLI）
- OR-CONTEXT-001 session 关闭链：`consolidate → index → recent.md`
- capabilities 声明 + G-MEM 门禁

**Out**

- 项目记忆（`data/projects/<id>/memory.json`）索引
- 任务记忆（inbox/outbox）向量库
- 对 L2 暴露 `memorySearch()` 接口

---

## 3. 双真源（叙事 + 索引）

| 层 | 真源路径 | Owner |
|----|----------|-------|
| **叙事 SoT** | `data/<ag>/memory/`（`recent.md`、`lessons.jsonl`、`journal/`） | AG 主笔 |
| **索引 SoT** | `data/<ag>/.vector/index.sqlite` | L5 AG-MEM |
| **恢复镜像** | `agentfuture/shared_rag/private/<姓名>/` | 只读 mirror；consolidate 后同步，禁止唯一真源 |

Registry 字段（`ag-memory-consolidate-registry.json` 扩展）：

- `memoryDir` → 默认 `data/<memberId>/memory/`
- `vectorIndexPath` → 默认 `data/<memberId>/.vector/index.sqlite`
- `openclawAgentId` → adapter 映射（见 `team-members.json`）

---

## 4. 内部四动词（非 L5 对上接口）

| 动词 | CLI | 触发 |
|------|-----|------|
| consolidate | `ag-memory-ops consolidate` | transcript / session / OR-CONTEXT 阈值 |
| index | `ag-memory-index --member <id>` | consolidate 成功后；或 nightly |
| search | `ag-memory-search --member <id> --query "…"` | runtime adapter 会话内 |
| restore | `ag-memory-ops restore` | 冷启动；输出 `read_order` + `vectorRuntime` |

---

## 5. capabilities 字段（`runtime-capabilities.json`）

```jsonc
"memory": {
  "narrative": {
    "restoreCli": "scripts/ag-memory-ops.py restore",
    "consolidateCli": "scripts/ag-memory-ops.py consolidate",
    "sotPattern": "data/<memberId>/memory/"
  },
  "semanticSearch": {
    "enabled": true,
    "indexCli": "scripts/ag-memory-index.py",
    "searchCli": "scripts/ag-memory-search.py",
    "embed": { "provider": "ollama", "model": "nomic-embed-text", "dims": 768 },
    "indexPolicy": "on_consolidate"
  },
  "leakRef": "L5-LEAK-MEM-1"
}
```

上层只读字段判断可用性；**不调 search**。

---

## 6. 受控泄漏 · L5-LEAK-MEM-1

迁移期 OpenClaw 仍可能有 `~/.openclaw/memory/<agent>.sqlite`：

- capabilities 声明 `leakRef`
- health 报 `index_drift` / `embed_model_mismatch`
- 目标：索引源对齐 VC narrative SoT；embed 锁 Ollama `nomic-embed-text`

---

## 7. 运行时消费（三端一致）

| 通道 | 冷启动 | 会话中检索 |
|------|--------|------------|
| Cursor IDE | `restore` → read_order | hook 调 `ag-memory-search`（逐步替代 VP-only grep） |
| OpenClaw | adapter 读 VC index | `memory-core` 降为 adapter，不独占 sqlite 真源 |
| 总裁台 | macro → `ag-memory-ops restore` | 不暴露 search 给调度器 |

关键词回灌（`ag_memory_recall_lib`）过渡期作 **FTS 降级**，非语义真源。

---

## 8. 门禁 G-MEM（补 TR1 集成评审）

| ID | 检查 |
|----|------|
| G-MEM-01 | 叙事 SoT 在 `data/<ag>/memory/` 或 registry 显式路径 |
| G-MEM-02 | 注册 AG 有 index 或 `indexPolicy: manual` |
| G-MEM-03 | embed 模型与 index metadata 一致 |
| G-MEM-04 | `restore` 含 `vectorRuntime` 指向 VC 路径 |
| G-MEM-05 | `runtime-capabilities.json#memory` 与探针一致 |

脚本：`scripts/ag-memory-ops-gate.py`（已有）+ `scripts/ag-memory-index-gate.py`（index 落地后）。

---

## 9. 与三层记忆关系

| 记忆层 | AG-MEM |
|--------|--------|
| AG 记忆 | **主战场** |
| 项目记忆 | spawn 注入 brief，不并入 AG 向量库 |
| 任务记忆 | outbox 完成后可选 lesson 进 consolidate |

---

## 10. 实施相位

| Phase | 内容 | 状态 |
|-------|------|------|
| P0 | 本文 + OR-MEM-001 + capabilities 骨架 + 命名统一 ag-* | 进行中 |
| P1 | consolidate 写 `data/<ag>/memory/` | 待做 |
| P2 | `ag-memory-index` / `ag-memory-search` | 待做 |
| P3 | OpenClaw adapter 对齐 + embed 锁 | 待做 |
| P4 | IDE search hook；shared_rag 只读 mirror | 待做 |

---

## 11. 追溯（陈方思补稿入口）

系统设计须补：

- SR-AG-MEM-001：L5 内部 AG-MEM 与 OR-CONTEXT-001 衔接
- AR-AG-MEM-001：四动词 CLI 契约 + registry 字段
- 集成评审 G-MEM-01～05 入 arch/QA CHECKLIST

架构设计须补：

- §5.7 L5 下钻：AG-MEM 子系统指针
- OR §9 映射行：`OR-MEM-001`

---

*2026-06-27 · 总裁免工单 · Cursor Agent 起草 · owner 系统设计：陈方思*
