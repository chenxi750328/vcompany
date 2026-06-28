# PROMPT · WO-DESIGN-TR1 · 架构师（L4 任务）

> **L4 唯一职责**：本工单**做什么 + DoD + gate**。身份见 L1 `data/chenfangzhu/AGENTS.md`，岗位职权见 L2 `docs/04-ops/roles/架构师.md`，**不重复**。
> 机读 ID：`wo-design-tr1`（`data/prompt-baseline/ag-task-prompts-v1.json`）。派发**真源**，`ag_dispatch` 必须 `promptRef` 指向本文件。
> **机判门禁**：`arch-delivery-gate-v1`。

---

## 任务标识

| 项 | 值 |
|----|-----|
| 工单 | `WO-DESIGN-TR1-ARCH` ｜ 项目 `vcompany-v1` ｜ taskType `deep_review` |
| 交付路径 | `docs/03-ipd/VC-V1-架构设计.md`（覆盖旧稿） |

## 必读输入（先读再写 → 记入回执 layersRead）

1. **L2** `docs/04-ops/roles/架构师.md`（岗位契约/门禁/红线）→ layersRead 记 `L2`
2. **本文件 L4** → layersRead 记 `L4`
3. `docs/templates/交付件_架构设计说明书.md`（章节结构真源）
4. `docs/03-ipd/VC-V1-需求分析和系统设计.md` + `data/tr1-or-list.json`（OR 真源）
5. `data/role-standards/checklists/arch-v1.json`（§3.4 业界 CHECKLIST）

## 你要产出什么

一份完整 TR1 架构设计说明书，按交付件模版 **§1–§9 写满**：

- §3.4 CHECKLIST：`arch-v1.json` follow/tailor/waive 填满
- §4 用例：每条 ≥5 步场景路径
- §5 逻辑：子系统图 + ≥2 序列图；SR-IF 每条补 payload 要点 + fail-closed
- §5.6 元素清单 ≥10，写清调用关系
- §6 开发：依赖图 + 禁止项 + Gates（命令+通过条件）
- §7 部署拓扑；§8 运行时架构 + 打卡时序
- §9 OR→架构追溯：全 P0 OR，禁空
- §10 评审：**撰写任务 `verdict` 必须 null**

## 禁止

- 从 `scripts/` 反推架构当 §5；写「陈方柱 SR 视角」；引第二套 L1–L5；一次性补 §x。

## DoD（机判 · gate=`arch-delivery-gate-v1`）

完成后**自跑 gate，PASS 才提交**：

```bash
python3 scripts/role_gate.py --gate arch-delivery-gate-v1 \
  --var deliverable=docs/03-ipd/VC-V1-架构设计.md \
  --var outbox=data/chenfangzhu/outbox/<taskId>.json --strict
```

outbox 回执（按 L1 协议，必含 `complianceReceipt`）：

```json
{
  "id": "<taskId>", "woId": "WO-DESIGN-TR1-ARCH", "status": "done",
  "route": "cursor-ide-opus",
  "deliverables": ["docs/03-ipd/VC-V1-架构设计.md"],
  "verdict": null,
  "complianceReceipt": {
    "layersRead": ["L2", "L4"],
    "gateId": "arch-delivery-gate-v1",
    "gateResult": "PASS"
  }
}
```

gate exit 0 = 可交 VP 验收；FAIL 项 `ownerLayerOnFail` 指向要修的文件，不靠猜。
