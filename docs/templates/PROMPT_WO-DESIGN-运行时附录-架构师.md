> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# PROMPT · WO-DESIGN-TR1 · 运行时与 Adapter 附录（陈方柱）

> **基线 ID**：`doc-write-runtime-appendix`  
> **定位**：主交付件 `VC-V1-架构设计.md` 的 **附录**，不是第二份「领域架构」

---

## 任务标识

| 项 | 值 |
|----|-----|
| 主交付件 | `docs/03-ipd/VC-V1-架构设计.md`（分层 §3.1 为唯一真源） |
| 附录路径 | `docs/03-ipd/TR1-领域架构与运行时_V1.md` |
| 角色 | 架构师 |

## 必读输入

1. `docs/03-ipd/VC-V1-架构设计.md` — **必须先存在且 §3.1 已定稿**
2. `data/schemas/runtime-invoke-v1.schema.json`
3. `docs/05-arch/DFX与TOKEN接口解耦_V1.md`

## 附录只写这些（不得扩权）

| 章节 | 内容 |
|------|------|
| 1 | 声明：本文件是主交付件附录；TR1 冻结 Adapter 契约 |
| 2 | `IRuntimeAdapter` 职责、边界、与 L3 关系 |
| 3 | 同步/异步语义（OpenClaw spawn 实测结论） |
| 4 | IDE-opus / Gemini 文件桥（实现面，引用 ops 文档） |
| 5 | UsageEvent 与 L4 衔接 |
| 6 | TR2/TR3 实现边界 |

## 禁止

- **禁止**再画一套 L1–L5 域图（尤其禁止 L1=触发层）
- 禁止把附录写成 scripts 清单
- 禁止复制已归档评审 BLOCK 当正文结构

## 输出

覆盖 `TR1-领域架构与运行时_V1.md`，文首：

> **附录** · 从属于 [VC-V1-架构设计](VC-V1-架构设计.md) · 分层见主文档 §3.1
