【陈方柱·架构师·design】PROMPT基线 wo-design-tr1-bon2

# PROMPT · WO-DESIGN-TR1 · TR1 架构设计说明书（Layer 3 任务执行 · BON-2）

> **基线 ID**：`wo-design-tr1-bon2` · 注册于 `data/prompt-baseline/ag-task-prompts-v1.json` · 禁止偏离本 PROMPT 与交付件模版。
> 本文件**只**定义这一张工单的输入→操作→输出→DoD；你是谁、能做什么、职权边界**不在这里**，见下方角色引用。

## 0. 角色引用（不复制，只链接）

| 层 | 文件 | 你需要知道的 |
|----|------|--------------|
| Layer 1 身份 | [`data/chenfangzhu/AGENTS-BON-2.md`](../../data/chenfangzhu/AGENTS-BON-2.md) | 你的能力、四工具惯用法、outbox schema、行为边界 |
| Layer 2 职权 | [`docs/04-ops/roles/架构师-BON-2.md`](../04-ops/roles/架构师-BON-2.md) | §2 RACI · §4 门禁 G1–G6（本单按此验收）· §1.3 何时升级 |

## 1. 任务标识

| 项 | 值 |
|----|-----|
| 工单 | `WO-DESIGN-TR1-ARCH` |
| 项目 | 虚拟公司 v1（`vcompany-v1`） |
| kind / taskType | `design` / `deep_review` |
| 交付路径 | `docs/03-ipd/VC-V1-架构设计.md`（全量覆盖旧稿） |
| 一句话目标 | 写出虚拟公司 v1 作为「AI 编排型组织操作系统」的领域架构（4+1），并给出 TR1 冻结清单 |

## 2. 任务输入（按顺序读完再动笔）

1. `docs/templates/交付件_架构设计说明书.md` — **章节结构真源**（§1–§9）
2. `docs/03-ipd/VC-V1-需求分析和系统设计.md` — 范围、OR、FT、NFR
3. `data/tr1-or-list.json` — OR 真源（18 条；P0 为追溯硬指标）
4. `docs/03-ipd/TR1-OR列表_V1.md` — 可读摘要
5. `docs/04-ops/文档写作_PROMPT基线_V1.md` §禁用模式 — 历史教训
6. `docs/03-ipd/TR1-领域架构与运行时_V1.md` — 既有运行时约束（只引用，不重写）

## 3. 四工具在本任务的具体操作

按执行顺序嵌入工作流（个人惯用法见 Layer 1 §3，此处只写本单步骤）：

| 步骤 | 工具 | 本任务操作 |
|------|------|------------|
| ① 写前 | **Superpowers** `writing-plans` 精神 | 先列章节→OR 映射草表（§2.2 雏形），确认每条 P0 OR 有归宿再动笔 |
| ② 写中 | **IPD 自研** | 按交付件模版 §1–§9 顺序写满；分层词典在 §3 定义且全文唯一；触发面单列 §5.5 或 §8 |
| ③ 疑点 | **Superpowers** `systematic-debugging` | 对运行时疑点（如桥唤醒时序、fail-closed 语义）：复现→最小化→归因→验证，结论写进 §5.5/§8，禁止拍脑袋 |
| ④ 自审 | **gstack** `/plan-eng-review` | 写完 §5/§6 后以工程经理视角过一遍接口表与元素清单：依赖闭环？owner 唯一？工作量被低估的元素标注风险 |
| ⑤ 落规范 | **OpenSpec** | 若本次设计**改变了既有系统契约语义**（接口/分层/schema），对每处变更建 `openspec/changes/<id>/proposal.md`（`/opsx:propose`）；只新增不改语义则不触发。proposal 路径登记在 outbox `deliverables` |
| ⑥ 流转 | **IPD 自研** 工单闸门 | outbox 按 Layer 1 §4.3 schema 写入；签批由独立工单执行（Layer 2 §3 派发规则） |

## 4. 输出规格

1. 交付件按模版 **§1–§9 顺序写满**，不得合并删减为大纲；
2. 文首注明：`本版 <日期> 全量重写 · 旧评审意见已归档`；
3. 必须包含（模版之上的本单硬指标）：
   - **§4 用例**：总裁 PDCP、VP TR 门禁、PO 编排、AG 微任务 — 各 ≥1 条场景路径
   - **§5.2 接口表**：≥6 条 SR-IF，含 owner、callers、同步/异步
   - **§5.6 元素清单**：≥10 个元素，带 archLayer 与 OR 关联
   - **OR→架构追溯表**（§2.2 或 §5.6 续表）：覆盖**全部 P0 OR**
   - **TR1 冻结清单**：本期冻结的契约/schema vs TR2/TR3 实现项，两列分明
4. outbox：`data/chenfangzhu/outbox/<taskId>.json`，`verdict` 必须为 `null`（撰写类任务）。

## 5. Definition of Done（逐条勾选后才算完）

- [ ] §1–§9 与模版章节一一对应，无跳章、无「见上文」式空节（门禁 G1）
- [ ] 全部 P0 OR 在追溯表有「层 + 元素 + 接口」落点（门禁 G2）
- [ ] 分层词典全文仅一套，从 OR/FT 推导得出；触发面单列且标明「唤醒编排层，不替代业务域」（门禁 G3）
- [ ] 范围与需求分析一致，无未声明的 Out-of-Scope 架构
- [ ] 4+1 五视图均有实质内容（部署视图非端口清单凑数）
- [ ] TR1 冻结清单明确，冻结项均有接口表条目支撑（门禁 G5）
- [ ] `/plan-eng-review` 自审完成，遗留风险写入 §2.3 或 §5.5（门禁 G6）
- [ ] 契约语义变更（如有）均有 OpenSpec proposal，路径在 outbox（门禁 G6）
- [ ] outbox 写入且 `verdict=null`；§9 评审结论表留空（门禁 G4）
- [ ] 文档信息表作者 = **架构师**

## 6. 本任务禁止行为

- ❌ 补丁式改写（「补 §x」）——本单是全量重写
- ❌ 自签批：本单内写 §9 PASS/FAIL 或 outbox `verdict=PASS`
- ❌ 照抄任何预制分层表（含 2026-06-10 补丁任务遗留物）——分层必须从 OR/FT 推导
- ❌ 从 `scripts/` 目录反推架构充当 §5 逻辑视图
- ❌ 文档信息表写「陈方柱 SR 视角」
- ❌ 在本单内修改 AGENTS.md / 岗位宪章 / 本 PROMPT（角色定义问题走 OpenSpec 提案，另单处理）

---

*基线版本 2026-06-11（BON-2）· 对齐 `ipd-tr-workflow-v1` · 维护人：PO（变更须重新注册基线 ID）*
