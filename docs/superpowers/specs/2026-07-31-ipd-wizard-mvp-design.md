# IPD Skill 超集化与 Wizard 非专家入口 — 设计说明书

| 项 | 内容 |
|----|------|
| 日期 | 2026-07-31 |
| 状态 | **待陈小五（VP）排计划开发**——本说明书只是设计，未入库、未派 WO |
| 发起 | 陈方思（ag-chenfangsi）会话 |
| 主用户 | 非专家用户（经 Wizard）+ 专家（经 CLI）+ 陈小五（作为 OR-IPD-VP-B06-001 owner） |
| 承接 | `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md`（同一 OR 线的后续设计，非另立） |
| 关联 OR | `OR-IPD-VP-B06-001`（`FEAT-IPD-SKILL-HANDBOOK`） |
| 参考实现 | `docs/superpowers/specs/2026-07-31-ipd-wizard-mvp-reference-impl/`（**未入库代码，仅供开发参考**，见 §7） |
| 我的角色 | 本次只交设计；**代码由陈小五排期开发，我负责后续代码评审**，不自己 commit |

---

## 1. 问题与目标

### 1.1 问题（用户会话中逐步暴露）

1. **超集缺口**：IPD 号称能覆盖 OpenSpec/Superpowers/gstack 四工具栈能力，但哪些是"等价可选一个"（PICK_ONE）、哪些是"工具做增强步骤"（MUST_STEP）、哪些是"两条路会给出不同结论要人裁决"（BoN），此前从未实测，只是标题对标题猜的。
2. **命名不可读**：`compose intake` 这类工程 id 直接暴露给用户，看不出是干什么的；中英文名不统一。
3. **变更类型缺失**：`R-change` 一个 recipe 想覆盖"需求变更/基线变更/计划变更/验收语义变更"四种性质完全不同的变更，实际只支持了基线/pathScope 一种。
4. **非专家不可用**：18 个 recipe、7 种 WO kind、`compose-intake.md` 的入口访谈，对不懂这套黑话的人（包括陈小五之外的其他用户）门槛太高，只能靠 Agent 硬背，没有一个"选场景就行"的入口。

### 1.2 成功标准

| 代号 | 内容 | 优先级 |
|------|------|--------|
| A | 双语显示名有唯一真源，CLI 输出/文档一致，不需要第二份对照表 | 硬门槛 |
| B | 非专家能通过"选场景"跑通至少 9 类常见 IPD 入口，不需要知道 recipe id / 工具名 | 硬门槛 |
| C | 变更类型按性质拆分（需求/基线/计划/验收语义），各自有对应 recipe | 可分期 |
| D | 关系三型（PICK_ONE/MUST_STEP/BoN）成为工具接线的唯一判定框架，未实测标 UNVERIFIED | 硬门槛（治理层面，非代码） |

### 1.3 非目标

- 不重新设计四工具栈本身（OpenSpec/Superpowers/gstack 各自的内部逻辑不动）
- 不承诺一次性覆盖全部开发场景——已知覆盖矩阵里还有 11 处 GAP（见 §6），排期由 VP 定优先级
- 不在本说明书阶段写正式代码入库；参考实现仅为降低开发方从零设计的成本

---

## 2. 真源与约束

| 类 | 真源 |
|----|------|
| 超集矩阵 | `docs/ops/2026-07-28-ipd-four-tools-superset-matrix.md` |
| 合并方案（BoN 交叉审计） | `docs/ops/2026-07-29-ipd-superset-wizard-bon-merged-plan.md`（§9 A1–A6 验收项） |
| 场景覆盖实测证据 | `docs/ops/2026-07-30-ipd-scenario-coverage-测试用例_V2.md`（TE 陈正齐撰写+实测，49 条用例） |
| 现有 IPD 编排入口 | `skills/vc-ipd-compose/`（recipes.md / wo-mapping.md / compose-intake.md） |
| VP 现有 OR/分支登记 | `data/human-vp/outbox/VP-PLAN-20260722-C10-B06-VERSION-FEATURE-BRANCH.json`（`FEAT-IPD-SKILL-HANDBOOK`）；`data/git-branch-registry.json`（登记分支名 `docs/vp-ipd-skill-b06-handbook`） |
| 前置设计 | `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md` |

**约束**：

- 落地时须**沿用 VP 已登记的分支名** `docs/vp-ipd-skill-b06-handbook`（重新从当前 main 切出续作），**不要**另起新分支名——这是本次设计流程本身踩过的坑（详见对话记录，已改正）。
- pathScope 与 `FEAT-IPD-SKILL-HANDBOOK` 完全重合：`skills/vc-ipd-compose/`、`scripts/vc-ipd-compose.py`、`docs/04-ops/VP-IPD-Skill-*`、`data/compose-intake/`。
- 关系三型判定（PICK_ONE/MUST_STEP/BoN）未实测前一律 `UNVERIFIED`，禁止凭标题/描述猜等价——这条已经踩过一次坑（详见 `docs/ops/2026-07-28-ipd-four-tools-superset-matrix.md` 的教训）。

---

## 3. 架构

### 3.1 主轴

```text
用户意图
  → 双语显示名真源（display-names.md）解释所有对外可见名字
  → 非专家：Wizard（选场景包）
     专家：resolve/walk（CLI 直查 recipe）
  → 场景包 defaults + 少量追问 → 生成 INTAKE bundle → validate
  → 走对应 recipe → 原子 skill → WO → verify
```

### 3.2 产物关系

```text
[四工具超集矩阵] + [现有 recipes/wo-mapping]
        → 双语显示名真源（A）        ← 硬门槛
        → 场景包机制 + Wizard CLI（B） ← 硬门槛
        → 变更分型 recipe（C）        ← 可分期
        → 场景覆盖实测（D 的输入）    ← 已产出 49 条证据，见 §6
```

### 3.3 建议落盘路径（沿用 VP 既有约定，未入库）

| 代号 | 路径 | 说明 |
|------|------|------|
| 显示名真源 | `skills/vc-ipd-compose/display-names.md` | 唯一别名表，中英对照；CLI 输出须渲染它，不得另建第二份 |
| 场景包 | `skills/vc-ipd-compose/scenario-packs/S-*.json` | 每个场景一个 JSON：id/双语名/一句话/默认参数/追问题/下一步提示 |
| Wizard 子命令 | `scripts/vc-ipd-compose.py` 新增 `wizard` / `list-scenarios` | 见 §4 |
| 手册联动 | `docs/04-ops/IPD工作手册_V1.md` §1.2 | 固定顺序改为"非专家走 Wizard 优先" |
| 入口访谈联动 | `skills/vc-ipd-compose/compose-intake.md` | 第一步改为"选场景包或入口"，新增变更分型⑤a–d |

---

## 4. 核心机制详解

### 4.1 双语显示名（display-names.md）

单一真源表：工程 id → 中文显示名 → 英文显示名。CLI（`walk`/`list-recipes`/`doctor`）**应该**渲染这份表而不是直接打印 recipe id 裸字符串——**这一条参考实现里还没做完**（现有原型只是文档层面写了对照表，CLI 输出还是裸 recipe id），是留给正式开发时补的缺口，已记入 §6。

### 4.2 场景包机制（scenario-packs）

Schema（每个 `S-*.json`）：

```json
{
  "id": "S-req-discuss",
  "name_zh": "新聊一条需求", "name_en": "Discuss a new requirement",
  "one_liner_zh": "先把意图聊清楚，再产出 OR 草稿并登记。",
  "entry": "1", "recipeId": "R-or-from-dialogue",
  "defaults": { "workType": "docs-only", "discipline_mode": "discussion", "spec_change_id": "none", ... },
  "questions": [ { "id": "channel", "zh": "主交互通道？", "en": "Primary interaction channel?", "options": [...], "default": "A" } ],
  "agent_next_zh": "请执行 IPD 场景：新聊一条需求"
}
```

已设计 9 个场景包（覆盖需求讨论/登记/变更、计划 4R、建单派发、开发关单、测试关单、基线 CCB、集成评审）。**已知还缺 3 类场景包**（新项目立项、Bug 修复、依赖升级/技术债），详见 §6，不在本次参考实现范围，留给开发排期。

### 4.3 Wizard CLI 子命令

两种模式（参考实现已写出并经 TE 实测跑通，见 §7 附代码）：

- **非交互**（`wizard --scenario <id> --defaults`）：跳过 `input()`，直接用场景包默认答案生成 INTAKE bundle，适合 CI/烟测。
- **交互**（`wizard`）：逐题 `input()` 问答，双语渲染题干，EOF/非法键自动 fallback 到默认值。

流程：选场景 → 按 `questions[]` 逐题问（或用默认）→ `build_intake_from_scenario()` 拼出 `deliveryContext`（含 `discipline_mode`↔`toolchain.superpowers` 双写兼容）→ 落盘 `data/compose-intake/INTAKE-*.json` → 自动 `validate-intake` → 打印双语下一步提示。

### 4.4 变更分型 ⑤a–d

原来单一 `R-change` 拆成按变更性质区分：

| 分型 | 变更对象 | 建议 recipe |
|------|----------|-------------|
| ⑤a | 需求（OR/规格） | `R-req-change`（参考实现已有草稿） |
| ⑤b | 基线/pathScope | 沿用 `R-change` + CCB |
| ⑤c | 计划/里程碑 | **待补**——本设计未覆盖，记入 §6 |
| ⑤d | 验收语义/规范底线 | **刻意不建 Wizard 场景包**——这类变更必须走总裁/CCB 人工签批，自助化本身就是风险，是设计决策不是遗漏 |

### 4.5 关系三型判定框架（治理层面，非代码）

`PICK_ONE`（等价，选一个）/ `MUST_STEP`（工具是原生流程里的增强步骤）/ `BoN`（会给出不同结论，需人裁决）。未实测的关系一律标 `UNVERIFIED`，写入 `four-tools.md`。这条是治理纪律，落地时不需要写代码，但需要 VP 认可作为后续判定的唯一框架（不再用 `EITHER`/`BOTH` 之类含糊说法）。

---

## 5. 与 VP 现有工作的关系

- pathScope 与 `FEAT-IPD-SKILL-HANDBOOK`（`OR-IPD-VP-B06-001`）完全重合，建议**并入同一条 OR 线**，不另开新 OR。
- VP 现有规划文档（`VP-IPD-Skill-B06规划手册_V1.md`/`完备度对照`）目前**没有提到 Wizard/场景包这个具体设计**——这是本次新提议的形态，需要 VP 过目认可后才排入 `woDag`（目前状态是 `partial`，"正式 skill WO 待 B2 扩"）。
- 建议分支：复用 VP 已登记的 `docs/vp-ipd-skill-b06-handbook`（`base: origin/main`，`kind: docs`，`integration: pr-to-main`），从当前 main 重新切出续作，不新起分支名。

---

## 6. 已知缺口（供 VP 排期参考，优先级由 VP 定）

来自 TE 陈正齐两轮实测（`docs/ops/2026-07-30-ipd-scenario-coverage-测试用例_V2.md`，49 条用例：20 PASS / 27 FAIL / 2 BLOCK）：

| 缺口 | 现象 | 建议优先级（仅供参考） |
|------|------|------------------------|
| 新项目立项无 Wizard 场景包 | `resolve`/`walk` 专家路径通，但 9 个场景包无 `S-project-bootstrap` | P0 建议 |
| 重构无验收分型 | `resolve "重构"` 零匹配；`dev` kind 默认要求"新增测试"，无"仅回归、无新行为"分支 | P0 建议（结构性，非文案） |
| Bug 修复无强制纪律 | `issue` kind 无 checklist 真源；无"先复现再修"的红绿时序 gate | P1 建议 |
| 安全/性能触发缺失 | `dev` kind 改动涉鉴权/热路径时，无机制建议挂 GS-CSO/GS-BENCH | P1 建议 |
| 依赖升级/技术债无 recipe | 全表 18 条 recipe 无覆盖；`resolve` 误路由到 `R-change`（CCB） | P2 建议 |
| GA 发布/QA 关单无 Wizard 包 | 专家路径部分可用，无对应场景包 | P2 建议 |
| CLI 输出未渲染双语显示名 | `walk`/`list-recipes` 仍打印裸 recipe id，命名"只在文档生效" | 与 A 同批 |
| **独立发现（非本设计范围，已单独立案）** | `wo-verify-command-lint --gate` 因硬编码 C10 发布计划路径崩溃 | 见 `ISSUE-20260731-WO-RELEASE-PLAN-HARDCODE`，已投递 VP inbox，与本设计无关，不要混着排期 |

---

## 7. 参考实现（未入库，仅供开发参考，请勿直接照抄合main）

路径：`docs/superpowers/specs/2026-07-31-ipd-wizard-mvp-reference-impl/`

内容清单：

| 文件 | 对应 §4 机制 | 状态 |
|------|--------------|------|
| `display-names.md` | 4.1 | 草稿，CLI 渲染未做 |
| `scenario-packs/S-*.json`（9 个） | 4.2 | 已用 TE 实测跑通（非交互+交互两态均 PASS） |
| `vc-ipd-compose.py` | 4.3 | 含 `wizard`/`list-scenarios` 子命令完整实现，已实测 |
| `compose-intake.md` | 4.4 | 入口访谈第一步改版草稿 |
| `SKILL.md` / `four-tools.md` / `recipes.md` | 4.4/4.5 | 配套文档改版草稿 |
| `IPD工作手册_V1.md` | 3.3 | 固定顺序改版草稿 |
| `cursor-command-ipd.md` | — | `/ipd` 快捷命令草稿（放 `.cursor/commands/ipd.md`） |

**这些文件目前已从仓库工作区还原（见下），只保留在参考实现目录里**——不会有"未登记分支上躺着一堆未提交改动"的情况了。开发方可以直接对照这份参考实现做二次设计/重写，不用从零开始，但正式代码应由 VP 排期后经由 `docs/vp-ipd-skill-b06-handbook` 分支重新提交，并走正常 REV。

---

## 8. 验收建议

| 项 | 建议判据 |
|----|----------|
| A（双语显示名） | `walk`/`list-recipes`/`doctor` 输出实际渲染 `display-names.md`，无裸 id |
| B（Wizard） | 至少 3 个场景由非本设计作者的人（或全新会话）跑通 `wizard`，不查文档 |
| C（变更分型） | ⑤a–d 至少各有一条可 `walk` 到底的 recipe（⑤d 除外，按设计不做自助化） |
| D（关系三型） | `four-tools.md` 无一行未实测却标了 PICK_ONE/MUST_STEP |

---

## 9. 风险

| 风险 | 缓解 |
|------|------|
| 与 `FEAT-IPD-SKILL-HANDBOOK` 现有节奏冲突 | 并入同一 OR 线，复用已登记分支名，不另起炉灶（本次已按此原则处理） |
| 场景包/显示名与 recipes.md 漂移 | 场景包只引 recipe id，细节链回 recipes.md，避免双份真源 |
| Wizard 覆盖率虚高（只测了非交互，没测交互） | 参考实现已含交互态测试用例，见 `docs/ops/2026-07-30-ipd-scenario-coverage-测试用例_V2.md` §3.2 |
| 排期把"独立 release-plan 崩溃 bug"和"IPD 场景设计"混为一谈 | §6 已明确标注两者无关，分开排期 |

---

## 10. 决策记录 / 待 VP 裁定

| 决策点 | 待定 |
|--------|------|
| 是否并入 `FEAT-IPD-SKILL-HANDBOOK`（`OR-IPD-VP-B06-001`） | 待 VP 确认 |
| 是否复用 `docs/vp-ipd-skill-b06-handbook` 分支名续作 | 待 VP 确认（建议是） |
| §6 缺口优先级排序 | 待 VP 排期 |
| 参考实现是否原样采用 vs 重新设计 | 待 VP/开发方决定；我方后续角色是代码评审，不代写 |

下一步：VP 认可本说明书后，走 `superpowers-writing-plans` 或 `vc-ipd-plan` 出实现计划、拆 WO；实现阶段的代码由 VP 排期的开发方产出，我方负责评审。
