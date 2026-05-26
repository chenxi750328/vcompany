# TR1 检查单（草案 · **CDCP Go 后、PDCP 前**）

> **顺序**：[IPD门曲线与DCP-TR顺序_V1](IPD门曲线与DCP-TR顺序_V1.md)

## 签字栏

| 角色 | 签字 | 时间 |
|------|------|------|
| 总裁 | 待 | |
| VP TR1 | 陈小五 · 待 | VP-YYYYMMDD-___ |

## 准入（缺一不得开会）

- [ ] [TR1-OR列表_V1](TR1-OR列表_V1.md) + `data/tr1-or-list.json`
- [ ] [TR1-需求分析_V1](TR1-需求分析_V1.md)
- [ ] **[TR1-领域架构与运行时_V1](TR1-领域架构与运行时_V1.md)**（含 Adapter、同步/异步）
- [ ] **[TR1-方案备选与成本估算_V1](TR1-方案备选与成本估算_V1.md)**（支撑 PDCP）
- [ ] **[TR1-编排竞争分析与方案对比_V1](TR1-编排竞争分析与方案对比_V1.md)**（R-16；含 Workflow 反例与业界对标）
- [ ] `data/schemas/runtime-invoke-v1.schema.json`
- [ ] **[TR1-Workflow教训与反模式清单_V1](TR1-Workflow教训与反模式清单_V1.md)** §3 全勾

## 必过项

- [ ] Charter / M0=TB-001 / 可靠性 / DFX §4 / 团建代码包 / 成本 cap
- [ ] **架构**：L1–L4 + **§1.1 数据流** + **§1.2 动态执行/静态契约/状态带**；OpenClaw 异步 + Adapter sync 封装
- [ ] **Workflow 覆辙**：已对照 LESSONS #001/#004；**不** 绑 engine/OR 队列
- [ ] **能力自我演进**：[AG能力自我演进架构_V1](../05-arch/AG能力自我演进架构_V1.md) + `evolution-proposal-v1.schema.json`
- [ ] **Hermes 对照**：演进架构 **§8**（runtime→norm；禁止无 VP 自动 apply）
- [ ] **规范执行（演进执行臂）**：[TR1-规范注册与执行落地_V1](TR1-规范注册与执行落地_V1.md) · 归属 OR-EVOL · `data/spec-registry.json` · `scripts/spec-run.py plan`
- [ ] **团建 FLOW 场景全集**：[TB-001-FLOW场景与验收矩阵_V1](TB-001-FLOW场景与验收矩阵_V1.md) · 实现可 M0 简化，分析 TR1 锁定
- [ ] `data/tb-001-benchmark.json` 含 **verifyTier**（T0/T3）· `scripts/evolution-propose.py` 可 dry-run
- [ ] **方案**：TR1 级 A/B/C 成本表已填；选定方案勾选
- [ ] [TR1-评审记录_模板](TR1-评审记录_模板.md) 已填
- [ ] **不在 TR1 前** spawn / 改实现

## TR1 Go 后

1. 归档评审记录（VP 签字号）  
2. **PDCP**（[PDCP-一页纸](PDCP-一页纸_20260526.md)）— **必须引用 TR1 架构 + 成本结论**  
3. PDCP Go → PO spawn  

## TR1 No-Go

不开 PDCP；不 spawn。
