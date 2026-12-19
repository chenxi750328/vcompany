# WO-REV-AG分工与身份 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：不自签、不代答、不闭环）
> 起草：ORG 席（总裁助理 **陈方笑** 席位，主线代笔）｜复算执行：chenxiaojiu（ENG INF-03 受托）｜日期：2026-10-09
> 对应评审批注：**#41**（`IPD角色与AG分工` · 后端规划 + 陈小九定位）· **#28**（`01-OR-list-merged` · 两个「陈小九」提交人）
> 真源：`docs/ipd/IPD角色与AG分工_V1.md` · `docs/ipd/TR1/01-OR-list-merged.md` · `reviews-site/data/annotations.jsonl` · `reviews-site/data/ag-capability-registry.json`（57 条）· `/home/cx/vcompany/docs/02-org/OpenClaw_AG全编制表.md`（只读）· `smartag/src/gateway/gateway.py` · `smartag/src/router/lib/index.js`

---

## 0. 结论摘要（一页）

| 批注 | 总裁问题（摘要） | 复算结论 | 缺口类型 |
|------|------------------|----------|----------|
| **#41-①** | 后端要重新规划：固定还是 SmartAG 自动？ | **当前是分层混合，不是单一开关**：显式 model id → **固定路由表**（fail-closed）；`vc-auto`/`auto` → **启发式 + 可选本地 LLM 分档**；DSH `route_advice` → **建议层**，不强制；`subagent_model` → **会话策略 + 可选显式 provider/model** | **G1 双账本** · **G2 建议未强制** · **G3 规划未签** |
| **#41-②** | 陈小九在哪？是否代替陈小五？像 VP？ | **编制表内 VP 仍是陈小五（人类/Cursor）**；**陈小九不在 OpenClaw 23 人机读名单**，为 TB-001/本项目 **扩展 AG（编排器 + ENG）**；**不替代 VP**，职责与 VP 门禁/签字链不同 | **G4 编制真源分裂**（openclaw.json vs 现场 preset） |
| **#28** | 两个「陈小九」提交人区别？同一人？ | **同一 AG 身份 `chenxiaojiu`**；写法差异 = **SmartAG 轨短名「陈小九」8 条** vs **COG 轨 Git 署名「陈小九-ENG <email>」6+1 条** | **G5 字段未归一**（非两人） |

**拟答复立场（非裁决）**：建议在总裁签的「后端规划」中写清 **三层**：① 主会话/网关 **默认固定档 + 显式改 model**；② SmartAG **`vc-auto` 自动分档**（可观测、可关）；③ 子代理 **`route_advice` 建议 → `subagent_model` 显式采纳**，避免「自动」与「固定」混在一个 UI 文案里。

---

## 1. 复算：陈小九 vs 陈小五（编制与职责）

### 1.1 复算命令

```bash
# 机读全编制表（vcompany 真源，只读）
grep -E '陈小五|陈小九|chenxiaojiu|VP' /home/cx/vcompany/docs/02-org/OpenClaw_AG全编制表.md

# 本项目 IPD 落位（dptest 真源）
grep -n '陈小九\|陈小五\|编排器\|VP' /home/cx/dptest/docs/ipd/IPD角色与AG分工_V1.md

# 评审批注原文
jq -c 'select(.seq==41 or .seq==28)' /home/cx/dptest/reviews-site/data/annotations.jsonl
```

### 1.2 复算表：是否同时存在

| 江湖名 | AG ID / 身份键 | 在 OpenClaw 全编制表 | 角色（文档口径） | 与本次项目落位 |
|--------|----------------|----------------------|------------------|----------------|
| **陈小五** | 人类 VP（非 `agents.list` 条目） | ✅ 编制外表「VP · Cursor IDE」 | 副总裁：执行枢纽、TR 主席、质量签字、关单验收问责 | `IPD角色与AG分工_V1.md` §2：**VP = 陈小五 / claude-agent（陈正孤 PASS/FAIL）** · ⏳ 评审台未接入 |
| **陈小九** | `chenxiaojiu`（DSH preset `@vcompany/dsh-preset-vcompany-chenxiaojiu`） | ❌ **不在** 23 人 `agents.list` | TB-001 扩展：**本地模型/推理/微调（INF-03）** + 现场 **编排器** | 同文档 §2：**编排器 = 陈小九** · ✅ 已运行 |

### 1.3 职责对照（回答「是否代替陈小五 / 是否像 VP」）

| 维度 | 陈小五（VP） | 陈小九（chenxiaojiu） |
|------|--------------|------------------------|
| 决策/签字 | TR 主席、VP 质量签字、合并 main 问责链 | **不得**自签 PASS、不得代总裁裁决（§15） |
| 日常执行 | Cursor IDE 人类 + vp-agent 文档链 | DSH 编排、WO 派发、ENG 交付、评审材料代录 |
| 团建编制 | 建仓不 spawn；团建设计/验收 | OpenClaw 参演微任务（模型部署/推理优化） |
| 「像 VP」观感来源 | — | 同时出现在 **OR 提交人**、**IPD 落位表主编**、**多会话 IM 昵称前缀**，易被误读为「二 VP」 |

**拟答复 #41-②**：陈小九是 **独立职责的扩展 AG**（编排 + ENG），**不是**陈小五的替代品；VP 编制与 RACI 仍以陈小五为准。若需消除「像 VP」误解，应在 OR/评审 UI **显式标注席位**（见 §4 归一表）。

---

## 2. 复算：annotations / OR「提交人」写法

### 2.1 字段说明

- `annotations.jsonl` 使用字段 **`proposer`**（提出人），**无** `submittedBy`。
- OR 合并表 / 九项明细使用 **`submittedBy`**（及汇总表列「提交人」）。

### 2.2 复算命令与计数

```bash
cd /home/cx/dptest

# 评审批注提出人（全量 43 条，2026-10-09 复算）
jq -r '.proposer' reviews-site/data/annotations.jsonl | sort | uniq -c | sort -rn

# 含「陈小九」的 proposer（批注侧）
jq -r 'select(.proposer|test("陈小九")) | .proposer' reviews-site/data/annotations.jsonl | sort | uniq -c

# OR 合并表 · 汇总表「提交人」列（15 行 OR）
awk -F'|' '/^\| \*\*OR-/{gsub(/^ +| +$/,"",$4); print $4}' docs/ipd/TR1/01-OR-list-merged.md | sort | uniq -c | sort -rn

# OR 九项明细 submittedBy（明细块）
grep -oP 'submittedBy\s*\|\s*\K[^|]+' docs/ipd/TR1/01-OR-list-merged.md | sed 's/^ //;s/ $//' | sort | uniq -c | sort -rn
```

### 2.3 复算结果

**annotations.jsonl · `proposer`**

| 计数 | proposer |
|------|----------|
| 29 | 总裁 |
| 6 | 陈方源（需求席） |
| 3 | 陈方瑟（QA席） |
| 3 | 陈小九（ENG席） |
| 2 | 陈方弦（架构席） |

**01-OR-list-merged · 汇总表「提交人」**

| 计数 | 提交人显示 |
|------|------------|
| 8 | 陈小九 |
| 6 | 陈小九-ENG \<chenxiaojiu@vcompany.local\> |
| 1 | 陈小九-ENG |

（8 条对应 **OR-SAG-001～008**；6+1 条对应 **OR-COG-001～007**，其中 COG-007 为短写「陈小九-ENG」。）

### 2.4 「两个陈小九」区分口径（拟答复 #28）

| 写法 | 出现位置 | 含义 | 是否同一人 |
|------|----------|------|------------|
| **陈小九** | SmartAG OR（SAG 轨）汇总表 | 产品/OR 负责人 **显示名**（未绑 Git Author 后缀） | ✅ 同一 **`chenxiaojiu`** |
| **陈小九-ENG \<chenxiaojiu@vcompany.local\>** | COG OR、九项 `submittedBy`、`ors.json` | **工程轨 + 可 Git 署名** 的公司身份 | ✅ 同上 |
| **陈小九（ENG席）** | 评审批注 `proposer` | 评审运行时 **席位标签**（代录/ENG 视角） | ✅ 同上 |
| **陈小九-QWFN / 陈小九a/b/c/d** 等 | DSH 会话名、飞书机器人 | **通道/实例/昵称**（多后端并行），非第二个 AG 编制 | ❌ 不是「第二个提交人」，是 **实例后缀** |

**拟答复 #28**：是 **同一个人（同一 AG ID）**；差异来自 **未归一的展示字段**，不是两个编制。建议合并表统一为：`陈小九 · chenxiaojiu · ENG/编排` 或统一带 Git Author 一行。

---

## 3. 复算：后端路由 — 固定 vs SmartAG 自动

### 3.1 复算命令

```bash
# 网关：固定表 + auto 分档
rg -n 'BACKENDS|ALIASES|resolve_route|decide_route|vc-auto' /home/cx/smartag/src/gateway/gateway.py

# DSH 插件：route_advice（建议层）
rg -n 'route_advice|heuristicTier|pickBackend|DECISIONS_FILE' /home/cx/smartag/src/router/lib/index.js

# 决策账本行数（双路径）
wc -l /home/cx/dptest/reviews-site/data/routing-decisions.jsonl \
      /home/cx/smartag/data/routing-decisions.jsonl

# 能力注册表是否含路由 hint（57 AG）
jq 'length' /home/cx/dptest/reviews-site/data/ag-capability-registry.json
rg -n 'chenxiaojiu|陈小九' /home/cx/dptest/reviews-site/data/ag-capability-registry.json || echo 'NO chenxiaojiu row'
```

### 3.2 机制对照表（当前生效逻辑）

| 层级 | 入口 | 默认行为 | 自动？ | 账本 |
|------|------|----------|--------|------|
| **SmartAG Cursor 网关** | HTTP `model` 字段 | 已知 id → `BACKENDS` **固定**映射；未知 → **400**（不回退） | 仅 **`vc-auto` / `auto` 别名**：`decide_route()` = 启发式 → 歧义则 Strata LLM → 映射 `TIER_ROUTE` | append **`smartag/data/routing-decisions.jsonl`** |
| **DSH `route_advice` 工具** | 子代理调用工具 | 同构启发式 + 歧义 LLM；返回 **tier + 建议 provider/model** | **建议**，描述明确要求「Advisory: pass to **subagent_model**」 | 插件写 **`reviews-site/data/routing-decisions.jsonl`**（实现曾整文件覆盖，历史截断风险见 MEMORY） |
| **DSH `subagent_model`** | 委派子代理 | 会话 **subagent-model-selection 策略**；可显式 `provider`/`model`；`model: auto` = harness **健康感知升级策略** | 部分自动（auto 策略），与 SmartAG 网关 **非同一套代码** | 会话事件 / `subagent-routes.json` 观测 |
| **ag-capability-registry.json** | 文档/默认 hint | 每 AG `route_hint`（如 deepseek-flash） | **非运行时强制路由** | 无 |

### 3.3 复算快照（2026-10-09）

- `reviews-site/data/routing-decisions.jsonl`：**0 行**
- `smartag/data/routing-decisions.jsonl`：**1 行**（含 early stub 决策；样本不足以算份额/升级率）
- `ag-capability-registry.json`：**57 条**；**无 `chenxiaojiu` 行**（编排席缺注册）

### 3.4 拟答复 #41-①（规划选项，待总裁签）

| 选项 | 含义 | 现状贴合度 |
|------|------|------------|
| **A. 固定为主** | 主会话、WO 默认写死 `route_hint` / gateway model id；auto 仅实验室 | 与「未知 model → 400」一致；需补全 registry |
| **B. SmartAG 自动为主** | 默认 `vc-auto` + 子代理默认 `subagent_model` auto | 代码已有，但 **账本分裂、样本空、建议未强制** |
| **C. 混合（拟推荐写进规划）** | **固定默认档** + **机械验收失败触发升级**（OR-SAG-005 叙述）+ **子代理显式采纳 route_advice** | 与现有 OR 方向一致；需 **单一 routing 真源 + wo_id 字段**（WO-TR2-SR-012 仍 open） |

---

## 4. AG 身份归一表（草案）

> 说明：OpenClaw 机读表仅 23 AG + 编制外总裁/VP；下表 **★** 为现场扩展/未入 openclaw.json 条目。能力域取自 `ag-capability-registry.json` 的 `capability` 枚举（8 域子集）。

| AG ID | 显示名 | 席位/角色 | 能力域（CAP） | 备注 |
|-------|--------|-----------|---------------|------|
| — | 陈菩提 | 总裁（人类） | — | 唯一评审 |
| — | 陈小五 | VP | qa / 治理 | 编制外；非 AG spawn |
| main | 陈小二 | PO/PM | orchestration | 团建编排 |
| chenxiaojiu ★ | 陈小九 | **编排器 + ENG** | **INF-03 / eng**（现场）；registry **缺行** | OR 提交人双写法见 §2.4 |
| chenfangxiao ★ | 陈方笑 | 总裁助理 | assistant | registry 有行；飞书账号待绑 |
| chenfangduan | 陈方端 | 需求 | req | |
| chenfangsi | 陈方思 | 系统工程师 | syseng | |
| chenfangxian | 陈方弦 | 架构 | arch | |
| chenfangse | 陈方瑟 | QA | qa | |
| cursor-agent | 陈正飞 | 开发 | dev | |
| claude-agent | 陈正孤 | 审批 PASS/FAIL | qa | VP 链辅助 |
| … | （其余 23 表内 AG） | 团建微任务 | 见全编制表 | 略 |

**实例后缀（非独立 AG ID）**

| 模式 | 含义 |
|------|------|
| `陈小九-QWFN`、`陈小九-CS-BRG` | DSH **会话/后端实例**（Qwen / Cursor 桥等） |
| `陈小九a/b/c/d` | 飞书 **机器人凭据**（回帖身份分会话） |
| `陈小九（ENG席）` | 评审 **proposer 席位标签** |

---

## 5. 拟答复正文（可复制到评审台，待总裁改措辞）

### 5.1 对 #28

合并 OR 表中的「陈小九」与「陈小九-ENG \<chenxiaojiu@vcompany.local\>」是 **同一 AG（chenxiaojiu）** 的两种 **提交人展示**：SmartAG 八条用短名，COG 七条用 Git 可署名格式。**不是两个人。** 后续将归一为单一 `submittedBy` 模板（显示名 + AG ID + 邮箱），并在 UI 增加 AG ID 列避免再混淆。

### 5.2 对 #41

1. **后端规划**：当前实现为 **混合**——显式 model **固定路由**；`vc-auto` **自动分档**；子代理 **`route_advice` 仅建议**。拟在 TR2 规划中单列「路由真源 + 默认档 + 何时自动升级」，收敛 `routing-decisions.jsonl` 路径并补 `wo_id`。
2. **陈小九定位**：在 `IPD角色与AG分工` 已落位为 **编排器**；**陈小五仍为 VP**，陈小九 **不替代** VP 签字与门禁问责。OpenClaw 机读表未收录陈小九，属 **编制真源滞后**，将申请同步到副本/总裁签批表。

---

## 6. 缺口类型汇总

| ID | 类型 | 描述 |
|----|------|------|
| G1 | 数据真源 | `routing-decisions.jsonl` 双路径（dptest vs smartag），样本空 |
| G2 | 机制 | `route_advice` 与网关 auto **未统一**；建议未强制到子代理 |
| G3 | 流程 | 总裁问的「固定 vs 自动」**尚无已签规划单** |
| G4 | 组织 | OpenClaw 23 人表 **缺 chenxiaojiu** vs 现场 preset/OR 大量使用 |
| G5 | 字段 | OR `submittedBy` **三种写法**未归一 |
| G6 | 注册 | `ag-capability-registry.json` **57 条无 chenxiaojiu** |

---

## 7. 未解风险（如实）

1. **审计**：路由决策账本几乎为空，无法复算「本地份额 / 升级率 / 越权贵模型」。
2. **插件历史**：`route_advice` 曾整文件覆盖账本（MEMORY 已记）；重启后 **reviews-site 侧 0 行**，与 SmartAG 侧不一致。
3. **身份误读**：陈小九兼 **编排 + OR 主提交 + 多 IM 实例**，在未归一前，总裁/外部读者易当成 **第二 VP 或两个提交人**。
4. **VP 链未上评审台**：陈小五/QA/CCB 无独立入口（`IPD角色与AG分工` G1），分工文档 **无法闭环到 VP 签字**。

---

## 8. 红线声明

- 本文仅为 **拟答复草稿**；**不代表总裁裁决**，**不构成 VP/QA 签字**。
- 未修改 `/home/cx/vcompany`（只读引用）；落盘路径仅 `/home/cx/dptest/tools/cog-rev/`。

*—— 复算：chenxiaojiu · ORG 席代笔结构 · 2026-10-09*
