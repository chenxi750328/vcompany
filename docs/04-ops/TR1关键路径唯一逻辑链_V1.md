# TR1 关键路径 · 唯一逻辑链 · V1

> **真源**：`data/workflows/ipd-tr-workflow-v1.json` · 谈话清单 [`VP-关键路径四问谈话清单_V1.md`](VP-关键路径四问谈话清单_V1.md)  
> **纪律**：只有一条主链；基线0 不过 → `WO-MGMT-TR1-SUBMIT` 不得双批

---

## 1. 总裁视图

```mermaid
flowchart TD
    A["N0 总裁裁定"] --> B["N1 WO-MGMT-TR1-PREP done"]
    A --> C["N2 基线0 + G-CHK"]
    B --> D["N3 WO-REQ-TR1-ANALYSIS"]
    D --> E["N4 REV 需求 PASS"]
    E --> F["N5 WO-DESIGN-TR1-ARCH"]
    F --> G["N6 签批链 PASS"]
    G --> H["N7 REV 架构 PASS"]
    C --> I["N8 WO-MGMT-TR1-SUBMIT"]
    H --> I
    E --> I
    I --> J["N9 VP+总裁双批"]
```

## 2. 节点（输入 → 输出 → Owner → 证据）

| 节点 | Owner | 验收证据 |
|------|-------|----------|
| N0 | 陈菩提 | `总裁裁定_TR1关键路径_V1.md` 签批栏 |
| N1 | VP | `WO-MGMT-TR1-PREP.json` status=done |
| N2 | 总裁批+VP监控 | `team-standards#full-baseline-index`；G-CHK 绿 |
| N3 | 陈方思 | outbox + 交付件；WO status=done |
| N4 | 陈正孤 peer | `REV-document-VC-V1-需求分析和系统设计.json` closure.verdict=PASS |
| N5 | 陈方柱 | outbox + `VC-V1-架构设计.md` 签署稿 |
| N6 | 陈方弦+陈方思 | `reviewResults.*.verdict`=PASS |
| N7 | 陈正孤 | `REV-document-VC-V1-架构设计.json` closure.verdict=PASS |
| N8 | VP | `WO-MGMT-TR1-SUBMIT.json` status=done |
| N9 | VP+总裁 | `president-todos` TR1 双批关闭 |

## 3. 资源

**关键路径（可派主链）**：陈方思、陈方柱、陈小二、陈正孤（+陈方弦/陈方瑟 评审）

**冻结 TR1 主链新票**：其余 AG 至 N9 完成

## 4. 当前断点（2026-06-11）

- N0/N2：待总裁批全量基线 + 裁定页  
- N3/N7：集成评审 open  
- N5：交付件 awaiting_author  
- N8：已启动但**不得关门**直至 N2+N4+N7 全绿

---

*BON-3 · 2026-06-11*
