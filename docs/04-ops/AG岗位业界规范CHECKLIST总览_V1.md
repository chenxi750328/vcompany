> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# AG 岗位 · 业界规范 CHECKLIST 总览 · V1

> **机读目录**：`data/role-standards/catalog-v1.json`  
> **纪律**：**所有 AG 岗位**均不假设「默认就会」；正式产出必须含 CHECKLIST 节，**follow / tailor / waive** 三选一，**集成评审或岗位门禁必查**。

---

## 1. 全岗位一览

| orgRole | 岗位 | 清单真源 | 产出模版 | CHECKLIST 节 |
|---------|------|----------|----------|--------------|
| `arch` | 架构师 | `checklists/arch-v1.json` | `交付件_架构设计说明书.md` | §3.4 |
| `syseng` | 系统工程师 | `syseng-v1.json`（需求）+ `syseng-design-v1.json`（系统设计） | `交付件_需求分析和系统设计说明书.md` · `交付件_需求分析和特性设计说明书.md` | 第一篇 §3.3 · 第二篇 CHECKLIST |
| `dev` | 开发 | `checklists/dev-v1.json` | `交付件_开发完成记录.md` | §2 |
| `qa` | QA | `checklists/qa-v1.json` | `交付件_QA检查记录.md` | §2 |
| `test` | 测试 | `checklists/test-v1.json` | `交付件_测试报告.md` | §2 |
| `pm_po` | PO/调度 | `checklists/po-v1.json` | `交付件_管理产出.md` | §2 |
| `pl` | PL | `checklists/pl-v1.json` | `交付件_管理产出.md` | §2 |
| `ccb_chair` | CCB | `checklists/ccb-v1.json` | `交付件_CCB议题记录.md` | §2 |
| `market` | 市场 | `checklists/market-v1.json` | `交付件_市场洞察.md` | §2 |
| `ops` | 运维探针 | `checklists/ops-v1.json` | `交付件_探针原始记录.md` | §2 |
| `media` | 文媒 | `checklists/media-v1.json` | `交付件_文媒内容.md` | §2 |

路径前缀：`data/role-standards/` · 模版前缀：`docs/templates/`

---

## 2. 处置类型（全岗位统一）

| 值 | 含义 |
|----|------|
| **follow** | 遵守；填证据位置（章节/outbox 字段/脚本路径） |
| **tailor** | 裁剪/定制；**必填理由** |
| **waive** | 本期不适用；**必填理由**；`mandatory=true` 须评审人确认 |

---

## 3. 评审闸门（全岗位）

| ID | 不通过 |
|----|--------|
| G-CHK-01 | 产出无 CHECKLIST 节 |
| G-CHK-02 | mandatory 项未填 disposition |
| G-CHK-03 | mandatory + waive 无评审确认 |
| G-CHK-04 | follow/tailor 无证据 |
| G-CHK-05 | 抽检证据不成立 |

---

## 4. 与四层规范关系

| 层 | CHECKLIST 角色 |
|----|----------------|
| L2 角色 | 本目录 + `roles/*.md` 引用对应 `checklists/*-v1.json` |
| L3 项目 | `project-norms.json` 可声明预批 waive 集 |
| L4 任务 | PROMPT DoD：CHECKLIST 节填完 |
| 产出 | 各岗位交付件模版嵌入实例表 |

---

## 5. 看板

- **团队规范看板**：岗位 × CHECKLIST 矩阵  
- **点读**：http://127.0.0.1:18766/dashboard/team-standards.html  

---

## 6. 产出归属（总裁 2026-06-11 裁定）

| 角色 | 职责 |
|------|------|
| **BON 团队** | **唯一产出方**：11 岗位机读 CHECKLIST + 本总览 + 与交付件模版节号对齐；须标注条目出处（ISO 42010、IEEE 1220、Kruchten、SOLID 等）。 |
| **VP** | **监控验收**：像总裁审阅一样对照结果；条目不全、出处不明、与第二篇/§3.4 脱节 → **返工 BON**。**不得代写 CHECKLIST 条目。** |
| **总裁 / CCB** | 冻结 mandatory 集；集成评审查 follow/tailor/waive 与证据。 |

### 当前状态

| 项 | 状态 |
|----|------|
| `data/role-standards/checklists/*-v1.json` | **VP 占位稿 · 非正式基线** · 待 BON 整体替换 |
| BON 看板 | `dashboard/bon-role-doc-review.html` |
| 交付件 CHECKLIST 节 | 模版已预留嵌入位；**正式条目以 BON 产出为准** |
| TR1 现稿实例表 | 未填；BON 清单冻结 + 基线批后由岗位作者重写 |

---

*V1 · 2026-06-11 · §6 按总裁裁定：CHECKLIST 归 BON 产出，VP 只监控返工*
