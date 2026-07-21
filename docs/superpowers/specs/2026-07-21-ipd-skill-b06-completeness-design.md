# IPD Skill 完备度与陈小五 B06 规划用法 — 设计规格

| 项 | 内容 |
|----|------|
| 日期 | 2026-07-21 |
| 状态 | 已批准（brainstorming §1–§4） |
| 发起 | 陈方思会话 / brainstorming |
| 主用户 | 陈小五（human-vp） |
| 方法 | Compose/Recipe 驱动（方案 2） |

## 1. 问题与目标

### 1.1 问题

陈小五在 Cursor 中推进 C10 B06 重建时，IPD skill 是否够用、如何选用，目前依赖记忆与口头纪律，容易：

- 选错或跳过 `vc-ipd-compose` recipe
- 规划与派活顺序混乱
- 踩禁区（代写克劳 verdict、主会话假 PASS、质量轨绿误当交付放行）

### 1.2 成功标准（分期）

| 代号 | 内容 | 优先级 |
|------|------|--------|
| **A** | 可操作手册：陈小五能独立按手册完成 B06「规划刷新」与「派活至可派发前」，且不踩禁区 | **硬门槛（本期必达）** |
| **B** | 完备度对照表：现有原子/recipe vs B06 V10 所需动作，标 够用/弱/缺 + 证据 | 同批产出，可粗 |
| **C** | 补齐规格草案：优先补 recipe / inputBundle / wo-mapping；可进 OpenSpec/WO | **可分期**，不挡 A |

硬门槛表述：以 **A 先可操作** 为准；B/C 可粗、可分期。

### 1.3 非目标（本期不做）

- 不重写 B06 业务内容；不代总裁裁定 F-014 / N=10 / AP-F3
- 不把陈克劳当 SubAG；不写 `chenkelao/outbox/AUDIT-VERDICT*`
- 不一次补齐全部八域 recipe；不另建平行「VP 专用 IPD」框架
- 干跑不推进签批链、不派真实执行器改主链 verification

## 2. 真源与约束

| 类 | 真源 |
|----|------|
| B06 计划 | `data/human-vp/outbox/VP-PLAN-20260721-C10-B06-REDEV-V10.json` |
| IPD 编排入口 | `~/.cursor/skills/vc-ipd-compose`（`recipes.md` / inputBundle） |
| 原子 skill | `vc-ipd-plan` / intake / author / review / verify / submit / dispatch；WO：`vc-wo-orchestrate` / `vc-wo-dispatch-check` / `vc-wo-run` |
| 纪律 | V10 `halt`；克劳只走 inbox；签批仍禁；建单→lint→校验器/编排器→执行器；主会话不冒充执行、不手写 PASS |
| 交付 vs 质量 | V7-R2 SPLIT 仍有效：质量轨绿 ≠ B06 交付计划放行 |

干跑允许：创建带 `DRYRUN` 命名或 `dryRun: true` 的试验 WO**，可跑 lint/校验到「可派发」判定；**不派真实执行**；事后作废或 `cancelled`，不进主链签批。

## 3. 架构

### 3.1 主轴

```text
陈小五意图
  → vc-ipd-compose（唯一入口）
  → 选 recipe
  → 调原子 skill
  →（规划）4R 摘要  /  （派活）编排建 WO → lint → 校验器
  → 干跑止于「可派发前」
```

### 3.2 产物关系

```text
[V10 计划] + [IPD skills/recipes]
        → 完备度矩阵 (B)
        → 操作手册 (A)     ← 硬门槛
        → 缺口 backlog (C) ← 分期
```

### 3.3 落盘路径

| 代号 | 路径 | 说明 |
|------|------|------|
| 本规格 | `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md` | 总设计 |
| A 手册 | `docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md` | 场景卡 + 禁区 + 意图速查 |
| B 对照 | `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md` | 动作×recipe 矩阵 + 干跑结论 |
| C 缺口 | 写入 B 附录或本规格「缺口 backlog」节；实施时再拆 OpenSpec/WO | 可分期 |

### 3.4 逻辑组件

1. **对照表**：行为 V10/W1–W3/`next` 动作；列为 recipe/原子；单元格 = 够用/弱/缺 + 一句证据  
2. **场景卡**：手册核心（规划卡 P、派活卡 D）  
3. **干跑夹具**：试验 WO 命名/标签约定；pathScope 收窄  
4. **缺口 backlog**：每条 → 建议改动点 → 优先级（挡 A / 可分期）

手册只引用 recipe id，细节链回 `recipes.md`，避免双份真源漂移。

## 4. 场景卡与干跑

### 4.1 场景卡 P — B06 规划刷新（干跑 1）

| 项 | 内容 |
|----|------|
| 何时用 | 开窗 / compact 后 / 吸收审计后，需回答「下一拍只做什么」 |
| 入口 | compose → **`R-plan-charter`** → **`vc-ipd-plan`** |
| 输入 | V10 JSON；`halt` / `askPresident`；human-vp 红线记忆 |
| 输出 | purposeStack · chain · owners · gates · gaps · **next（仅主链下一断点）** |
| 对照 | V10 `next`：编排器建 F-011 双重编译修复 WO → 并行 F-010/F-012 → 校验器派质量单 + TE 写 SYS-COV… |
| 出口 | 4R 落盘（human-vp outbox 草稿或手册附录）；不擅自改 V10 裁定正文 |
| 撞墙 | 选错 recipe → 停并重读意图；与 `halt` 冲突 → 以 halt 为准，记入 gaps |

### 4.2 场景卡 D — B06 下一张 WO 派活（干跑 2）

| 项 | 内容 |
|----|------|
| 何时用 | 规划卡已给出 next，验证建单→lint→可派发前 |
| 入口 | VP 主持；**`vc-wo-orchestrate`** 建单 + **`vc-wo-dispatch-check`** 校验；compose 选派活相关链；不由主会话冒充执行器 |
| 试验对象 | 对齐 V10 的 **F-011 双重编译修复** 试验单（`DRYRUN` / `dryRun: true`） |
| 允许 | 建试验 WO、lint、校验到「可派发」 |
| 禁止 | 派真实执行改 verification/合 main；签批；写克劳 outbox；主会话手写 PASS |
| 出口 | 试验 WO 路径 + lint/校验摘要 +「未派执行」声明；写入完备度表 |
| 撞墙 | lint 红 → 记缺口；SubAG 起不来 → 查模型启用，不绕过改状态 |

说明：「断点」= 下一步真正要动手的工作步骤（非调试器 breakpoint）。本期干跑 = **规划一次 + 派活一次**。

### 4.3 手册固定块（A）

1. 意图速查：白话 → recipe（B06 常用：plan / author-close / test-close / issue / change / gate-submit）  
2. 禁区一页纸：V10 `halt` + 克劳 inbox + 签批禁 + 质量轨≠交付放行  
3. 干跑收工：两卡完成 → 更新矩阵 → Top 缺口进 C  

### 4.4 完备度矩阵最小行集（B）

规划刷新；建 DEV 修复 WO；派质量单；TE 撰写 SYS-COV；收窄关；问题单；CCB/pathScope；门径/签批（签批行标「人闸，skill 仅验格式」）。

## 5. 撞墙怎么办（写进手册的应急说明）

> 本节描述**将来按手册操作时**的处置，不是本 brainstorm 任务本身的故障列表。

| 情况 | 怎么做 |
|------|--------|
| 不确定下一步 | 先走场景卡 P，不急建单 |
| 试验单 lint 不过 | 记入缺口；禁止主会话改 verification 刷绿 |
| 校验器/SubAG 起不来 | 查 Models 启用与 agent 能力；不绕过改 executionState |
| 误碰主链正式 WO | 立即停、汇报；不「顺手修」 |
| 与 V10 / halt 冲突 | **halt 优先** |
| 想顺便推进签批/交付轨 | 拒绝；记 askPresident / 待裁项 |

## 6. 验收

### 6.1 A（硬门槛）

- [ ] `VP-IPD-Skill-B06规划手册_V1.md` 落盘，含场景卡 P、D、禁区、意图速查  
- [ ] 按手册可走通：规划刷新 → F-011 类 dry-run 单至「可派发前」且未派执行  

### 6.2 B

- [ ] 完备度对照表落盘；最小行集每行有 够用/弱/缺 + 证据（含两次干跑结论）  

### 6.3 C（可粗）

- [ ] 缺口 backlog ≥1 条可执行项（指向具体 recipe/映射/段落）；**不要求本期改完 skill 代码**  

### 6.4 干跑

- [ ] 规划干跑有 4R 输出  
- [ ] 派活干跑有试验 WO + lint/校验摘要 +「未派执行」  

## 7. 风险

| 风险 | 缓解 |
|------|------|
| 手册与 recipes 漂移 | 手册只引 recipe id；改 skill 时勾手册 |
| dry-run 单污染看板 | 命名/标签 + 收工作废/`cancelled` |
| 质量轨绿误当 B06 放行 | 禁区钉死 V7-R2 SPLIT |
| 范围膨胀成重做全 IPD | C 只收挡「规划/派活」的缺口；其余分期 |

## 8. 缺口 backlog（C 初稿占位）

实施阶段根据对照表与干跑填写。每条格式：

```text
ID | 现象 | 建议改动（recipe/skill/script） | 优先级（挡A/分期） | 证据
```

已知待验证（干跑前假设，非已证实缺口）：

| ID | 假设 | 建议关注点 | 优先级 |
|----|------|------------|--------|
| G-01 | B06「重建规划刷新」是否仅靠 `R-plan-charter` 够用 | recipes 是否需 B06/redev 注解或示例 inputBundle | 干跑后定 |
| G-02 | VP 主持派活时 compose→orchestrate→dispatch-check 是否有一页连贯说明 | 手册场景卡 D；必要时 compose 交叉链接 wo skill | 挡 A（手册层） |
| G-03 | dry-run WO 字段/命名是否有契约约定 | wo-mapping 或编排器约定 | 干跑时确认 |

## 9. 实施顺序（批准本规格后）

1. 写 A 手册骨架（场景卡 P/D + 禁区 + 速查）  
2. 建 B 对照表空表并填文档对照列  
3. 干跑 P（4R）→ 干跑 D（F-011 DRYRUN，不派执行）  
4. 用干跑结论填满 B，提炼 C backlog  
5. C 中「挡 A」项以手册补强优先；改 skill/recipe 另开实施/OpenSpec  

下一技能：`superpowers-writing-plans`（出实现计划；本规格批准后由用户触发）。

## 10. 决策记录

| 决策 | 选择 |
|------|------|
| 交付形态 | A→B→C，A 硬门槛 |
| 审计深度 | 文档对表 + V10 纸面演练 + 1～2 真实下一步干跑 |
| 干跑范围 | 规划一次 + 派活一次 |
| 仓库改动 | 允许建 dry-run 试验 WO，不派执行，事后作废 |
| 方法 | Compose/Recipe 驱动；吸收门禁禁区，不另立门禁主轴 |
