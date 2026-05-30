# PDCP · QA 裁剪表（Tailoring）· 模板

> **用途**：PDCP 会决定 **哪些地基 gate 在本项目永久 BLOCK**、哪些降级为 WARN/手跑。  
> **默认**：[`QA与工程门禁基线_V1.md`](QA与工程门禁基线_V1.md) 中 **tier=ci** 项 **不可删**，除非总裁+VP 联签。

| gateId | 默认 tier | 裁剪为 | 理由 | 签字 |
|--------|-----------|--------|------|------|
| G-SPEC-REGISTRY-PLAN | ci BLOCK | ☐ 保持 ☐ WARN ☐ 豁免 | | |
| G-SPEC-VERIFY-PREFLIGHT | ci BLOCK | ☐ 保持 ☐ WARN ☐ 豁免 | | |
| G-SPAWN-ACCESS | pre_spawn BLOCK | ☐ 保持 ☐ WARN ☐ 豁免 | | |
| G-BOM-L1 | ci BLOCK | ☐ 保持 ☐ WARN ☐ 豁免 | | |
| G-ARCH-SCHEMA-L0 | ci BLOCK | ☐ 保持 ☐ WARN ☐ 豁免 | | |
| G-ARCH-FIELD-DIFF | —（C20 默认） | ☐ 纳入 C10 ☐ 延至 C20 | | |

**总裁 · VP · PO**：________________ 日期 ______
