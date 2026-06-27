# PROMPT · WO-REQ-TR1 · 系统工程师（L4 任务）

> **L4 唯一职责**：本工单**做什么 + DoD + gate**。身份见 L1 `data/chenfangsi/AGENTS.md`，岗位职权见 L2 `docs/04-ops/roles/系统工程师.md`，**不重复**。
> 机读 ID：`wo-req-tr1`（`ag-task-prompts-v1.json`）。派发真源，非空壳模版。
> **机判门禁**：`syseng-delivery-gate-v1`。

---

## 任务标识

| 项 | 值 |
|----|-----|
| 工单 | `WO-REQ-TR1-ANALYSIS` ｜ taskType `deep_review` |
| 交付件 | 需求分析和系统设计说明书 → `docs/03-ipd/VC-V1-需求分析和系统设计.md` |
| **总裁指令（2026-06-15）** | **重写第二篇系统设计**（§1–§8）；第一篇可修订但 OR 须 19/19 七段式；**禁止** VP 机读合并稿冒充思交付 |

## 步骤 0（必做·优先于一切）完整性现状扫描

```bash
python3 scripts/check_or_coverage.py
```

输出作为本次任务 **baseline**：`[FAIL]` 条目全部纳入本次交付范围，无论 prompt 是否提及。
覆盖率检查 PASS 后才可提交 outbox。

---

## 必读输入（先读再写 → 记入回执 layersRead）

1. **L2** `docs/04-ops/roles/系统工程师.md` → layersRead 记 `L2`
2. **本文件 L4** → layersRead 记 `L4`
3. `docs/templates/交付件_需求分析和系统设计说明书.md`
4. `data/tr1-or-list.json`；`docs/05-arch/系统设计与架构设计分工_V1.md`
5. `data/role-standards/checklists/syseng-v1.json` + `syseng-design-v1.json`

## 你要产出什么

**第一篇 需求分析**（§1–§9）：OR/FT/SR、NFR、追溯，§3.3 CHECKLIST follow/tailor/waive。

**第二篇 系统设计**（§1–§8 + §9 评审）：

| § | 内容 |
|---|------|
| 1 | 方案分析：**备选 A/B/C** + 总体方案 + 约束 + 开源框架 |
| 2 | FT→SR→场景，每场景 输入·处理·输出 |
| 7 | 子系统间接口一览表 |
| 8 | **AR 列表 + OR–FT–SR–AR 追溯矩阵** |

## 边界 / 禁止

| 你做 | 你不做 |
|------|--------|
| §1–§8 系统方案、AR 列表 | **4+1 五视图、L1–L5 词典**（架构师） |
| §7 系统视角接口 | 架构师 §5.2 全量 SR-IF |

- 第二篇**不得**出现「逻辑/开发/部署/运行视图」或 Kruchten 4+1 结构。
- 撰写任务 `verdict=null`，不替架构师签 PASS。

## DoD（机判 · gate=`syseng-delivery-gate-v1`）

完成后**自跑 gate，PASS 才提交**：

```bash
python3 scripts/role_gate.py --gate syseng-delivery-gate-v1 \
  --var deliverable=docs/03-ipd/VC-V1-需求分析和系统设计.md \
  --var outbox=data/chenfangsi/outbox/<taskId>.json --strict
```

outbox 回执（按 L1 协议，必含 `complianceReceipt`）：

```json
{
  "id": "<taskId>", "woId": "WO-REQ-TR1-ANALYSIS", "status": "done",
  "route": "cursor-ide-auto",
  "deliverables": ["docs/03-ipd/VC-V1-需求分析和系统设计.md"],
  "verdict": null,
  "complianceReceipt": {
    "layersRead": ["L2", "L4"],
    "gateId": "syseng-delivery-gate-v1",
    "gateResult": "PASS"
  }
}
```

gate exit 0 = 可交 VP 验收；FAIL 项 `ownerLayerOnFail` 指向要修的文件。
