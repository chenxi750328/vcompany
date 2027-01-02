> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 能力等级认证 · V1

> **用途**：**L0–L3** 等级定义与验收口径。  
> **能力分类、业务匹配、认证排期** → 见 [`AG能力分类与认证规划_V1.md`](AG能力分类与认证规划_V1.md)  
> **评价维度（技能/成本/延迟/吞吐）** → [`AG能力评价维度_V1.md`](AG能力评价维度_V1.md)  
> **机读矩阵** → `data/ag-capability-matrix.json`  
> **修订**：`20260526` 总裁 PDCP1；`20260526-2` 与分类规划拆分

---

## 等级定义

| 等级 | 名称 | 含义 | 典型验收 |
|------|------|------|----------|
| **L0** | 未认证 | OpenClaw 有配置，**未**完成约定微任务 | 仅登记 |
| **L1** | 团建认证 | 主能力 **L1** + 六维 **score≥60**（含延迟/吞吐各≥50） | TB-001（Wave-1） |
| **L2** | 专项认证 | 主能力词条 **L2 标准** 达成 | M1（Wave-2，8 AG） |
| **L3** | 生产认证 | 可进流水线指定 stage，有 CI/审计 | M2+（Wave-3，3 AG） |

各词条 L1/L2/L3 具体标准见规划文档 **§2.2** 与 `data/ag-capability-catalog.json`。

---

## 认证波次（摘要）

| 波次 | 何时 | 谁 | 目标 |
|------|------|-----|------|
| Wave-0 | PDCP～TR1 | VP | 分类+矩阵基线 |
| Wave-1 | TR1 后 TB-001 | 23 AG | 主能力 **L1** |
| Wave-2 | M1 | 8 关键路径 AG | 主能力 **L2** |
| Wave-3 | M2+ | 飞/孤/秋 | **L3** |

---

## 编制表字段

| 字段 | 说明 |
|------|------|
| `capabilityLevel` | 当前等级 L0–L3 |
| `certStatus` | `pending_tb001` / `l1_pass` / `l2_*` / `revoked` |
| `certWaveNext` | 下一认证波次 |
| `primary` / `secondary` | 能力词条 ID（见 catalog） |

团建前全员默认 **L0**；PO 验收微任务 🟢 后升为 **L1**。

---

## 匹配度分析

```bash
python3 /home/cx/bin/ag-capability-gap.py
```

🟢 达标 · 🟡 差一级 · 🔴 P0 业务阻塞级缺口。
