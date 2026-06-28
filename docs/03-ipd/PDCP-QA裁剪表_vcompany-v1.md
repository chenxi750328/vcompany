# PDCP · QA 裁剪表（Tailoring）· vcompany-v1 实例

> **真源模版**：[`PDCP-QA裁剪表_模板.md`](PDCP-QA裁剪表_模板.md)  
> **关联工单**：`WO-MGMT-M0-STACK-01` · **质量目标**：Q-GATE-PDCP-003  
> **总裁口径**：M0 可申请简化，**不能没有流程**；模块开发设计说明书 **mandatory，不可 waive**。

## M0 运行时栈裁剪（2026-06-28）

| 全项目要求 | M0 处置 | 理由 | 签字 |
|------------|---------|------|------|
| TR3 UAT 完整签字 | **延至 TR3** | M0 仅运营闭环，非 GA | VP 陈小五 |
| B 档契约 yaml 全量 | **tailor**：模块级 `m0-design/*-开发设计_V1.md` + WO `pathScope` 代替部分 yaml | TR1/M0 脚本栈，契约排 TR2 | VP 陈小五 |
| test-v1 四层独立文档 | **tailor**：单页测试方案 + gate 命令 | 陈正齐 owner 确认简化 | VP 陈小五 |
| **模块开发设计说明书** | **保持 mandatory** | 总裁：模块设计须有流程 | — |
| ci tier 地基 gate（G-BOM/G-SPEC 等） | **保持 BLOCK** | 裁剪表不可删 | — |
| TR1 集成 REV ×2 | **保持** | M0 系统关门引用 TR1 门径或裁剪理由 | — |
| PR 合 main | **pr-only** + `merge-pr.sh` | Agent 禁止代 merge | — |

## 地基 gate 明细（默认保持 BLOCK）

| gateId | 默认 tier | 裁剪为 | 理由 | 签字 |
|--------|-----------|--------|------|------|
| G-SPEC-REGISTRY-PLAN | ci BLOCK | ☑ 保持 | M0 仍须注册表一致 | |
| G-SPEC-VERIFY-PREFLIGHT | ci BLOCK | ☑ 保持 | WO verification 真源 | |
| G-SPAWN-ACCESS | pre_spawn BLOCK | ☑ 保持 | AG 派发安全 | |
| G-BOM-L1 | ci BLOCK | ☑ 保持 | 组件登记 | |
| G-ARCH-SCHEMA-L0 | ci BLOCK | ☑ 保持 | 架构 schema | |
| G-ARCH-FIELD-DIFF | C20 默认 | ☑ 延至 C20 | M0 不引入新 AR 字段 | |

**总裁 · VP · PO**：________________ 日期 ______
