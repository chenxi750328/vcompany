# 人闸后自动推进 · 已知断链与待设计

> **状态**：ISSUE · 仅文档记录；**禁止**在未过 CCB/方案评审前改 `president_todos_lib` 等脚本。  
> **真 RUN 实例**：`RUN-DRYRUN-NEURO-DEMO-2026` step 5（`ceo-neuro-demo-charter-approve`）总裁已批，编排未自动继续。

---

## 1. 现象

总裁在 **总裁桌面** 点「批准」后，用户预期 IPD 主链（4R → 建 WO → Subagent）应自动继续；实际须 **回到 Cursor 再说一声**，编排 Agent 才会读 manifest 并推进。

## 2. 根因（现网行为 · 只描述不改）

| 环节 | 现做什么 | 不做什么 |
|------|----------|----------|
| `dashboard/president-console.html` → `/api/president/todos/{id}/approve` | 调 `president_todos_lib.approve_todo` | 不通知 Cursor |
| `approve_todo`（通用 manifest 待办） | 写 `president-todos-manifest.json` 状态（如「总裁已阅」）+ journal 消息 | **不**改 IPD 状态、**不**派 WO、**不**唤醒 Agent |
| `vc-ipd-compose` 主持 Agent | 用户开口后 walk recipe | **无** manifest 变更订阅 |
| 机械 gate（`pre-dispatch` 等） | 可读 `president-signoff/` **若已落盘** | 总裁桌面批准 **默认不写** signoff |

代码注释已写明意图：`approve_todo` 对 TR1 类待办「记录批示，不自动改 IPD 状态」。

**特例（已有钩子、不可泛化）**：`neuro-ipd-qa-president-*`、`INTERVIEW_BUNDLE` 等在 `approve_todo` 内 **硬编码** 分支——属于个案，不是 IPD 通用人闸模型。

---

## 3. 设计原则（已定）

1. **人闸仍须人点**——钩子解决的是「人点完之后 WO 怎么 unlock」，不是 Agent 代签。  
2. **人证与机读分离**：manifest 批示 ≠ gate 人证；gate 真源仍是 `data/ops/president-signoff/`（见手册 §7.1）。  
3. **推进权在编排岗**——物化 WO DAG；`dependsOn` + dispatch-check 接下一单。  
4. **交互通道由 §1.1 裁定**——未交付默认 Agent/会议；已交付可选总裁台统一审批/问题单/评审；**禁止 Agent 即兴选通道**。

---

## 4. 门径人证 → WO（待 CCB 实现 · 非 RUN 平行状态机）

```text
总裁台 approve（已交付模式）或 Intake 对话确认（未交付模式）
        │
        ▼
  president-signoff（gate 人证）
        │
        ▼
  orchestrator 建 WO 链 / 解锁 dependsOn
        │
        ▼
  vc-wo-dispatch-check 派下一节点
```

**不再推荐**单独的 `ipd-runs/*-state.json` 运行时；RUN 剧本仅验收用。

---

## 5. 待办 manifest 扩展字段（方案草案 · 未实现）

未来可在 `president-todos-manifest` 条目增加 **`ipdOnApprove`**（名称待定），仅声明 **连到 A/B 的路径**，不在前端写业务逻辑：

```json
{
  "todoId": "ceo-neuro-demo-charter-approve",
  "runRef": "RUN-DRYRUN-NEURO-DEMO-2026",
  "ipdOnApprove": {
    "signoffTemplate": "charter",
    "runStatePath": "data/ops/ipd-runs/RUN-DRYRUN-NEURO-DEMO-2026-state.json",
    "advanceToStep": 6,
    "nextRecipe": "R-author-close"
  }
}
```

实现归属：**CCB + 架构** 评审后单独立项；本 skill **只引用字段语义**。

---

## 6. 主持 Agent interim 纪律

1. Intake **第零步**读 `interactionMode`（手册 §1.1）。  
2. 人闸完成后查 signoff + manifest；**物化/解锁 WO**，再 dispatch-check。  
3. **禁止**跨模式混用（未交付默认挂总裁待办；已交付总裁台模式用 Cursor OK 代签）。

---

## 7. 关联真源

| 文档 | 节 |
|------|-----|
| `docs/04-ops/IPD工作手册_V1.md` | §7.4 |
| `data/ops/ipd-acceptance/RUN-DRYRUN-NEURO-DEMO-2026.json` | step 5 |
| `scripts/president_todos_lib.py` | `approve_todo`（现网只 ack） |
