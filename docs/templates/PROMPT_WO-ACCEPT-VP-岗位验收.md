# PROMPT · WO-ACCEPT-VP · 岗位验收（L4 任务）

> **L4 唯一职责**：VP 做**一次岗位交付验收**的操作步骤 + DoD。身份见 L1 `data/vp-cursor/AGENTS.md`，岗位职权见 L2 `docs/04-ops/roles/副总裁.md`，**不重复**。
> 机读 ID：`wo-accept-vp`。**机判门禁**：`vp-acceptance-gate-v1`。
> **核心纪律**：撰写∥签批分离——VP 只验收/签批，绝不替 AG 撰写。

---

## 任务标识

| 项 | 值 |
|----|-----|
| 工单 | `WO-ACCEPT-VP-<被验收taskId>` ｜ taskType `acceptance` |
| 验收对象 | 任一 AG 交付（架构师 / 系统工程师 / 其它岗） |
| 产出 | `data/reviews/ACCEPT-<被验收taskId>.json` |

## 输入（验收前先取齐）

1. 被验收 AG 回执：`data/<ag>/outbox/<taskId>.json`
2. 交付件路径（取自回执 `deliverables[0]`）
3. 对应交付 gate：架构 `arch-delivery-gate-v1` / 系统 `syseng-delivery-gate-v1`

## 验收步骤（机判，不读散文下结论）

**步骤 1 — 复跑 AG 交付 gate**（独立复核 AG 自检，防止 AG 谎报 PASS）：

```bash
python3 scripts/role_gate.py --gate <AG交付gate> \
  --var deliverable=<交付件> --var outbox=<AG回执> --strict --json
```

**步骤 2 — 跑 VP 验收 gate**（校验回执完整性 + 撰写≠签批 + 验收留痕）：

```bash
python3 scripts/role_gate.py --gate vp-acceptance-gate-v1 \
  --var outbox=<AG回执> --var deliverable=<交付件> \
  --var acceptance=data/reviews/ACCEPT-<taskId>.json --strict
```

**步骤 3 — 写结论**到 `data/reviews/ACCEPT-<taskId>.json`：

```json
{
  "taskId": "<taskId>", "verdict": "PASS",
  "gateId": "vp-acceptance-gate-v1",
  "agDeliveryGate": "<AG交付gate>",
  "failuresByOwnerLayer": {},
  "evidence": ["<交付件>", "<AG回执>"],
  "complianceReceipt": {
    "layersRead": ["L2", "L4"],
    "gateId": "vp-acceptance-gate-v1", "gateResult": "PASS"
  }
}
```

## DoD（机判）

- 步骤 1 与步骤 2 两个 gate **均 exit 0** → `verdict=PASS`。
- 任一 FAIL → `verdict=FAIL`，把 `failuresByOwnerLayer` 原样写入，**按 owner 层退回**：
  - `L1` → 改 `data/<ag>/AGENTS.md`（身份/回执协议）
  - `L2` → 改 `docs/04-ops/roles/<岗>.md`（门禁/红线）
  - `L4` → 改 `docs/templates/PROMPT_WO-*.md`（任务要求/DoD）
  退回时附 FAIL 检查 ID 与 fix，定位见《AG质量问题根因定位手册_V1》。
- **禁止**：无 gate PASS 证据签 PASS；gate FAIL 强行放行；替 AG 改交付件。
