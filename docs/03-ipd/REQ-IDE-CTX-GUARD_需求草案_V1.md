# REQ-IDE-CTX-GUARD · IDE 会话上下文守卫（需求草案 · VP 提陈方思）

> **状态**：draft · 待系统工程师分析设计  
> **提出**：陈小五-VP · 2026-06-22  
> **背景工单占位**：`WO-INFRA-CTX-GUARD-01`（规划 §0.4 / VP小脑 §5.6 · ⬜ 未建 WO JSON）  
> **关联 OR（拟）**：`OR-IDE-CTX-001` — IDE Composer 同窗上下文压缩与记忆落盘协同  
> **父 OR**：`OR-EVOL-001` / `OR-TOKEN-IO-001`（输入输出预处理、秘书压缩）

---

## 1. 问题陈述（总裁/V P 现场）

| 现象 | 影响 |
|------|------|
| VP IDE 单窗 transcript 过长（例：主窗 `5d6b9b71` 5900+ 行） | 每次 **Submit** 处理慢、偶发挂死 |
| Cursor **SUMMARY** 自动压缩 live 上下文 | 「感觉失忆」；与 `vp-go-queue.json` / 工单状态不一致（6/12 事故：已口试仍写待口试） |
| 被迫 **人工新开 Composer** 才能继续 | 新窗 **无法脚本自动化**（与 CLI/`agent -p` 新进程不同） |
| 现有 **`memory_consolidate`**（小脑 4h / sessionStart） | 仅 **transcript→磁盘** 蒸馏；**不缩短** IDE 内 live 上下文 |

**总裁裁定（2026-06-22 讨论）**：

- 「先归档、再允许变短」方向 **合理**，与 Cursor SUMMARY **同向**；
- 但 **不能把「开新窗」当主方案**——IDE 窗生命周期需人工，不可编排；
- 须在 **同一 IDE 窗** 内找到可 hook / 可机检的缓解路径。

---

## 2. 目标（TO-BE）

在 **不依赖人工新开窗** 的前提下：

1. **压缩前落盘（Pre-Compact Flush）**  
   Cursor 触发上下文压缩（`preCompact` 或等价时机）**之前**，自动把「不可丢裁定」写入机读真源 + 叙事记忆。

2. **同窗可恢复**  
   压缩后同窗下一轮 Agent 读盘即可接上（GO 队列、当前工单节点、总裁已反馈事件），**不重复问已答事项**。

3. **与现有机制分工清晰**  

   | 机制 | 职责 | 不做什么 |
   |------|------|----------|
   | `memory_consolidate` | 增量蒸馏 transcript → `memory/`、`近期记忆.md` | 不截断 live 上下文 |
   | `memory_recall` / wake enrich | 按 query 注入 ≤1200 字相关段 | 不替代全量 GO/工单同步 |
   | **CTX-GUARD（本需求）** | **压缩前 flush + 记忆健康机检** | 不替 Cursor 做 SUMMARY；不脚本开新窗 |
   | CLI / dispatch | 短进程探针、fallback | 不绑 IDE Composer 生命周期 |

4. **可验收**  
   有脚本门禁、有 SR 场景 IPO、有 AR 组件边界（hook / 小脑 tick / 秘书事件）。

---

## 3. 约束与非目标

### 3.1 约束

- **IDE vs CLI 双轨**：设计须显式区分 Composer 窗与 `cursor-agent` CLI；禁止假设「新窗 = 调度器可 spawn」。
- **真源优先**：flush 内容以 `vp-go-queue.json`、活跃工单 `executionState`、outbox verify 为准；聊天摘要仅作补充。
- **零默认 Cloud TOKEN**：小脑侧 flush / 健康巡检走脚本；LLM 摘要 optional 且须 VP 门控。
- **不扩 scope 改实现**：本阶段 **需求+AR 草案**；代码归属后续 `WO-INFRA-CTX-GUARD-01` 或 PO 派开发 WO。
- **接口会签**：涉及 hook 形态、Cursor 生命周期假设 → 陈方柱架构师会签。

### 3.2 非目标（M0 不做）

- 替 Cursor 产品改 SUMMARY 算法；
- 自动点击「New Chat / New Window」；
- 用 VP 代写 AG outbox 冒充探针；
- 恢复 jsonl 中 `[REDACTED]` 已脱敏正文。

---

## 4. 拟 flush 清单（草案 · 供思细化）

压缩前 **至少** 写入或更新：

| 优先级 | 内容 | 真源 |
|--------|------|------|
| P0 | GO 队列 progress / lastGo / 总裁已裁定事件 | `data/vp-go-queue.json` |
| P0 | 活跃工单 + Agent Executor 当前节点 | `cursor-active-work-order.json` + `wo-agent-execution-state/` |
| P1 | 当日叙事摘要段 | `shared_rag/private/陈小五/近期记忆.md` |
| P1 | 秘书待办：口试完成 / 总裁反馈 consumed | `human-vp/.secretary-todos.json` |
| P2 | M0 roster 进度一行 | `m0-roster-checklist.json` summary |

**记忆健康机检（黄/红）**（规划 §0.4 已有表）：

- 磁盘记忆 24h 未更新 → 黄；
- SUMMARY 后 VP 复述与 GO 矛盾 → 红；
- 巡检由小脑 tick TOP1 或独立 gate 脚本。

---

## 5. 交付件（请陈方思 outbox 回应）

| # | 交付 | 路径建议 |
|---|------|----------|
| D1 | **OR 七段式草案** `OR-IDE-CTX-001`（或并入 OR-TOKEN-IO 子节） | 写入 `VC-V1-需求分析和系统设计.md` 增量 + `tr1-or-list.json` 条目 |
| D2 | **SR 场景 IPO** ≥3 条（压缩前 flush / 压缩后恢复 / 健康红灯） | 同上 §SR 或独立 `docs/03-ipd/SR-IDE-CTX-001.md` |
| D3 | **AR 组件设计**（hook 接入点、小脑 tick、与 memory_consolidate 边界） | `docs/05-arch/AR-COMP-CTX-GUARD-001.md` |
| D4 | **IDE vs CLI 对比表** + 实施不可行项清单 | 含在 AR 或 D1 |
| D5 | **验收脚本清单** | 如 `scripts/ctx-guard-preflight.py`、`scripts/memory-health-gate.py`（可先 spec 后实现） |
| D6 | **outbox 回执** | `data/chenfangsi/outbox/req-ide-ctx-guard-20260622.json` + `complianceReceipt.gateResult=PASS` |

---

## 6. 验收标准（VP 判）

1. D1–D3 落盘且 `check_or_coverage.py` 不回归 FAIL（若新增 OR id）。
2. AR 明确写清：**preCompact hook 是否存在 / fallback 时机**（若 Cursor 无 hook，须给 B 方案：stop 续作前 flush、小脑 tick 阈值等）。
3. 与 `VP小脑与秘书机制参考_V1.md` §4.6 / §4.10 / §5.6 **无矛盾**；变更须提 doc diff 说明。
4. 陈方柱会签栏（或 issue 记录 defer 原因）。

---

## 7. 参考真源

- `docs/04-ops/VP小脑与秘书机制参考_V1.md` §4.6 wake enrich · §4.10 memory_consolidate · §5.6 CTX-GUARD
- `docs/04-ops/VP周期规划_当前.md` §0.4 记忆健康 · 6/12 事故
- `data/vp-cerebellum-config.json` → `memory_consolidate` / `memory_recall`
- `scripts/ag_memory_consolidate_lib.py` · `scripts/vp_memory_recall_lib.py`
- 总裁反馈 2026-06-22：新开窗不可自动化；SUMMARY 与归档顺序

---

*草案 · VP · 2026-06-22 · 待 ag-chenfangsi 分析设计*
