# TR1 · OR 需求模版 · V1

> **机读真源**：`data/tr1-or-list.json`（字段名见下表）  
> **校验**：`python3 scripts/spec-verify-tr1-or.py`  
> **禁止**：仅有 `orId`+一句话、无验收用例、无提交人/时间的「占位 OR」。

---

## 必填字段（九项）

| 字段 | JSON 键 | 说明 |
|------|---------|------|
| **需求标题** | `title` | 一句话，可检索 |
| **需求描述** | `description` | 做什么、边界 In/Out、交付物 |
| **需求价值** | `value` | 对总裁/客户/项目的可衡量价值 |
| **客户和使用场景** | `customerAndScenarios` | 谁用、何时用、典型路径 |
| **验收用例** | `acceptanceCases` | 可测试条目（人读）；机读 ID 放 `acceptance` |
| **规格约束** | `specConstraints` | 章程/架构/门禁/依赖 OR/禁止项 |
| **提交人** | `submittedBy` | 公司身份，如 `陈小五-VP` |
| **提交时间** | `submittedAt` | ISO 日期 `YYYY-MM-DD` |
| **希望完成时间** | `dueAt` | ISO 日期或里程碑名 |

---

## Markdown 单条模版（复制填写）

```markdown
### {OR-ID} · {需求标题}

| 字段 | 内容 |
|------|------|
| **需求标题** | |
| **需求描述** | |
| **需求价值** | |
| **客户和使用场景** | |
| **验收用例** | 1. … 2. … |
| **规格约束** | |
| **提交人** | |
| **提交时间** | |
| **希望完成时间** | |
| **orAnchor** | `docs/...`（可选） |
| **状态** | draft / in_review / approved |
```

---

## 新增 OR 流程

1. 在 `data/tr1-or-list.json` 的 `ors[]` 追加完整九项  
2. 运行 `python3 scripts/spec-verify-tr1-or.py`  
3. 同步摘要到 `TR1-OR列表_V1.md`（或运行 `python3 scripts/or-render-list.py`）  
4. TR1 评审材料引用 `orId`

---

*2026-05-29 · 总裁口径统一*
