# 架构与系统设计 · 业界规范 CHECKLIST · V1

> **已并入全岗位体系** — 主入口：[AG岗位业界规范CHECKLIST总览_V1](AG岗位业界规范CHECKLIST总览_V1.md)  
> **架构师机读真源**：`data/role-standards/checklists/arch-v1.json`（原 `design-checklist-v1.json` 已指向此处）  
> **强制**：架构交付件 **§3.4 必须填写**；**集成评审必查**

---

## 1. 为何不是「AG 默认知道」

| 错误做法 | 正确做法 |
|----------|----------|
| 在 PROMPT 里泛泛写「遵循最佳实践」 | 真源 CHECKLIST + 交付件逐条勾选 |
| 评审人凭印象问「有没有分层」 | 对照 `follow/tailor/waive` 表 + 证据章节 |
| 裁剪无记录 | **tailor/waive 必须写理由**；`mandatory=true` 的 waive 须评审人确认 |

业界原则、模式、方法来自成熟实践（4+1、SOLID、ATAM、GoF 架构模式、SRE 质量战术等），**编入公司规范**，由架构师在交付件中**显式声明**符合性。

---

## 2. 落在四层规范的哪一层

| 层 | 放什么 |
|----|--------|
| **L2 角色** | 本 CHECKLIST 真源（全公司架构师/系统工程师共用） |
| **L3 项目** | `project-norms.json` 可引用；项目级预批准 waive 集（须 VP/CCB） |
| **L4 任务** | PROMPT DoD：§3.4 填完、mandatory 项不得空 |
| **交付件** | `§3.4 业界设计规范符合性 CHECKLIST` 实例表 |
| **评审** | 内容评审 + QA 过程审计：缺表 / mandatory waive 无理由 → FAIL |

---

## 3. 处置类型（三选一）

| 值 | 含义 | 必填 |
|----|------|------|
| **follow** | 本版遵守；正文已体现 | **证据章节**（如 §5.2、§8.2） |
| **tailor** | 裁剪/定制后遵守 | **理由** + 证据章节 |
| **waive** | 本期不适用 | **理由**；`mandatory=true` 须评审人勾选确认 |

---

## 4. 交付件 §3.4 填写格式（模版）

见 `docs/templates/交付件_架构设计说明书.md` §3.4。

每行对应机读清单 `items[].id`：

| 规范 ID | 类别 | 规范名称 | 处置 | 证据章节 | 理由（tailor/waive 必填） | 评审确认 |
|---------|------|----------|------|----------|---------------------------|----------|
| P-SEP-001 | 原则 | 关注点分离 | follow | §5.1 | — | |
| M-ATAM-LITE-001 | 方法 | ATAM 精简 | waive | — | TR1 范围小，§2.3 约束表替代 | ☐ |

---

## 5. 评审闸门

| 检查项 | 不通过条件 |
|--------|------------|
| G-CHK-01 | 交付件无 §3.4 表 |
| G-CHK-02 | `mandatory=true` 项 disposition 为空 |
| G-CHK-03 | `mandatory=true` 且 `waive` 无评审确认 |
| G-CHK-04 | `follow/tailor` 无证据章节 |
| G-CHK-05 | 证据章节 grep 不到对应设计要素（评审人抽检） |

---

## 6. 与四工具关系

| 工具 | 用法 |
|------|------|
| **gstack** `/plan-eng-review` | 评审时对照 §3.4 逐条问风险 |
| **OpenSpec** | `tailor` 涉及契约语义变更时须 propose |
| **Superpowers** `verification-before-completion` | 提交前自检 G-CHK-01~04 |
| **IPD 集成评审** | reviews 看板录入 §3.4 结论摘要 |

---

## 7. 清单维护

- 增删条目：OpenSpec 提案 → VP/CCB → 更新 `design-checklist-v1.json` + 本 MD
- 每项目不得私自删减 L2 真源；仅可在 L3 声明「已预批 waive 集」

---

*V1 · 2026-06-11 · 总裁意见：业界原则作规范 CHECKLIST，交付件必 CHECK，裁剪须说明并评审*
