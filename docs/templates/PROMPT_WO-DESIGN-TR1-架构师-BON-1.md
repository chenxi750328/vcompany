> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# PROMPT · WO-DESIGN-TR1 · 架构师（任务层 / Layer 3）

> **基线 ID**：`wo-design-tr1` · **本文件只写"本任务怎么做"**。
> 角色身份、能力、工具栈、行为准则**不在此重复**，一律引用下方两层。

---

## 0. 层引用（不重复定义）

| 你需要的信息 | 去哪看（本 PROMPT 不复制） |
|--------------|--------------------------|
| 我是谁 / 核心能力 / 工具栈 / 行为准则 | **→ Layer 1**：`data/chenfangzhu/AGENTS.md` |
| 岗位 RACI / 派发规则 / 质量门禁 / 合规红线 | **→ Layer 2**：`docs/04-ops/roles/架构师.md` |
| 章节结构真源 | `docs/templates/交付件_架构设计说明书.md` |

> 执行前，先确认你已按 Layer 1 加载身份、按 Layer 2 理解门禁。本 PROMPT 不再解释"架构师是什么"。

---

## 1. 任务标识

| 项 | 值 |
|----|-----|
| 工单 | `WO-DESIGN-TR1-ARCH` |
| 项目 | 虚拟公司 v1（`vcompany-v1`） |
| taskType | `deep_review` |
| 交付路径 | `docs/03-ipd/VC-V1-架构设计.md`（覆盖旧稿） |
| 回执 | `data/chenfangzhu/outbox/<taskId>.json` · `route: cursor-ide-opus` |

---

## 2. 任务输入（先读再写）

| # | 输入 | 用途 |
|---|------|------|
| 1 | `docs/templates/交付件_架构设计说明书.md` | §1–§9 结构真源 |
| 2 | `docs/03-ipd/VC-V1-需求分析和系统设计.md` | 范围、FT、NFR |
| 3 | `docs/03-ipd/TR1-OR列表_V1.md` + `data/tr1-or-list.json` | **OR 真源（18 条，覆盖 P0：OR-VC-001 / OR-HMI-001 / OR-MFLOW-001 / OR-VC-BOOTSTRAP-001 / OR-TB-001 / OR-DFX-001 / OR-GOV-001 / OR-EVOL-001 / OR-SPEC-001 等）** |
| 4 | `docs/03-ipd/TR1-领域架构与运行时_V1.md` | 运行时基线 |
| 5 | `docs/04-ops/文档写作_PROMPT基线_V1.md` §禁用模式 | 写作禁忌 |

---

## 3. 任务输出（DoD 之前的产出定义）

**一份完整的 TR1 架构设计说明书** `VC-V1-架构设计.md`，按交付件模版 **§1–§9 顺序写满**，回答：

- 虚拟公司 v1 作为"AI 编排型组织操作系统"的**领域架构**（4+1 五视图）。
- 各 **P0 OR** 落在哪一层（L1–L5）、哪个架构元素、哪条接口。
- TR1 **冻结**什么（契约/schema），TR2/TR3 **实现**什么。

**§3 架构原则**中定义且仅定义全仓唯一一套 **L1–L5**：

| 层 | 名称 | 一句话 |
|----|------|--------|
| L1 | 业务域 | OR、Charter、IPD/TR 制品、roster、契约、benchmark |
| L2 | 编排 | PO、工单 DAG、issue_flow、scheduling-input、集成评审闸门 |
| L3 | 运行时集成 | IRuntimeAdapter、ag_dispatch、IDE/Gemini 桥、OpenClaw |
| L4 | 观测与门禁 | 通道健康、UsageEvent、QA gate、reviews、spec-run |
| L5 | 能力演进 | 能力矩阵、runtime profile、演进策略（VP 批后生效） |

触发面（health-steward、pm-loop、cron、heartbeat）写在 **§5.5 或 §8**，标明"唤醒 L2，不替代 L1 业务域"。

---

## 4. 四工具在本任务的具体操作

> Layer 1 已声明"我用这些工具"；这里给出**本任务的具体调用**。

### 4.1 Superpowers — 贯穿撰写全程

1. **`writing-plans`**：动笔前，先据 §2 输入生成 §1–§9 提纲与每节要点清单（OR→章节映射先成表），经自检后再展开正文。
2. **`systematic-debugging`**：当某条 P0 OR 找不到架构落点时，用它系统定位是"需求缺口"还是"架构缺口"，不要拍脑袋补元素。
3. **`verification-before-completion`**：写完后、回执前，逐条跑 §6 验收自检；任一项不过不得置 `status:done`。

### 4.2 gstack — 评审与规范流转

- 本任务为**撰写**，撰写完成后用 `/plan-eng-review` 自审工程一致性（接口表/元素清单/追溯表是否自洽），但**不写 §9 的 PASS/FAIL**（签批另派，见 §5 禁止）。
- 如需提交规范条目变更，走 `/spec` 生成规范草案；评审动作走 `/review`。

### 4.3 OpenSpec — 契约变更留痕

- 若本任务冻结/新增任何接口契约或 schema：
  1. `propose`：在 `specs/` 下提案契约变更（对应 §5.2 接口、§5.4 数据模型）。
  2. `apply`：架构件定稿、契约确认后应用。
  3. `archive`：旧契约/旧评审意见归档，保持 specs 单一真源。
- 本任务**不直接改 `main`**；契约提案随架构件 PR 流转。

### 4.4 IPD 自研 — 节奏与闸门

- **OR 七段式**：§2.2 关键架构需求逐条回指 OR 的七段（标题/描述/价值/场景/验收/约束/追溯）。
- **TR1 交付件**：严格按 `交付件_架构设计说明书.md` 结构，不得降级为大纲。
- **工单闸门**：产出须满足 Layer 2 §5 质量门禁（OR 追溯门、接口冻结门）。

---

## 5. 本任务专属禁止

> 跨任务行为准则见 Layer 1；岗位红线见 Layer 2 §6。以下是**本工单特有**的禁止：

- 禁止从 `scripts/` 目录反推架构当作 §5 逻辑视图。
- 禁止在本任务写 §9 评审 PASS/FAIL（**撰写与签批分离**，签批另派独立任务）。
- 禁止写"陈方柱 SR 视角"——文档信息表写 **架构师**。
- 禁止复制 2026-06-10 补丁任务里的预制分层表。
- 禁止引入第二套分层（如"L1=触发层"）。

---

## 6. 验收自检清单（DoD · 写完逐条勾）

> 用 Superpowers `verification-before-completion` 逐条核对，全过才置 `done`。

- [ ] §1–§9 按交付件模版顺序写满，无合并删减为大纲
- [ ] **§3** 定义且仅定义一套 L1–L5，全文语义一致，无第二套分层
- [ ] **§4** 用例视图含 4 条场景路径：总裁 PDCP / VP TR 门禁 / PO 编排 / AG 微任务
- [ ] **§5.2** ≥6 条 SR-IF，含 owner、callers、同步/异步
- [ ] **§5.6** ≥10 个架构元素，带 archLayer 与 OR 关联
- [ ] **OR→架构追溯表**覆盖全部 P0 OR，每条有架构落点（层+元素+接口）
- [ ] 4+1 五视图均有实质内容（非端口清单代替部署视图）
- [ ] 与需求分析范围一致，无未声明的 Out of Scope 架构
- [ ] 文首注明：`本版 2026-06-11 全量重写 · 旧评审意见已归档`
- [ ] §9 评审结论**留空**（verdict=null），待独立签批任务填写

---

## 7. 回执格式

完成后写 `data/chenfangzhu/outbox/<taskId>.json`：

```json
{
  "id": "<taskId>",
  "woId": "WO-DESIGN-TR1-ARCH",
  "status": "done",
  "route": "cursor-ide-opus",
  "tokenNote": "cursor ide subscription",
  "deliverables": ["docs/03-ipd/VC-V1-架构设计.md"],
  "output": "全量重写完成。§1-§9 对照交付件模版。L1-L5 单一词典。OR 追溯覆盖全部 P0。§9 留空待签批。",
  "verdict": null,
  "note": "撰写与签批分离；verdict 由独立评审任务填写"
}
```

完成输出：`[+] 陈方柱处理完成：<taskId> → 撰写完成（待签批）`
