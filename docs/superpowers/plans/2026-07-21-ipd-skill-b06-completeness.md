# IPD Skill 完备度与陈小五 B06 规划用法 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 交付陈小五可操作的 B06 IPD skill 手册（A）、完备度对照表（B），并用规划+派活各一次 dry-run 填缺口 backlog（C）；不改 B06 业务裁定、不派真实执行。

**Architecture:** 以 `vc-ipd-compose` 为唯一入口；手册只引用 recipe id；对照表吃 V10 动作行；干跑产出 4R 草稿 + `WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01`（建单+lint+校验到可派发前，status 随即 cancelled）。规格真源：`docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md`。

**Tech Stack:** Markdown 落盘；`vc-ipd-plan` / `vc-ipd-compose`；`vc-wo-orchestrate` + `vc-wo-dispatch-check`（SubAG）；`scripts/wo-verify-command-lint.py`；计划真源 JSON。

## Global Constraints

- 仓库根：`/home/cx/vcompany`；分支可跟当前 feature 或 docs 提交惯例。
- Commit 首行须含任务号：`[B06-IPD-SKILL] …`
- 禁止：写 `chenkelao/outbox/AUDIT-VERDICT*`；主会话手写 PASS；派 dry-run 单的真实执行节点；改 V10 裁定正文；推进签批。
- dry-run WO id **必须**含 `DRYRUN`；建单后若校验通过也 **不得** Task 派执行器；收工 `status=cancelled` 并注明原因。
- 手册细节不得复制整份 `recipes.md`；只保留 B06 常用意图→recipe 速查。
- 质量轨绿 ≠ 交付放行（V7-R2 SPLIT）。

---

## File Map

| 文件 | 职责 |
|------|------|
| `docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md` | A：场景卡 P/D、禁区、意图速查、撞墙表 |
| `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md` | B：矩阵 + 干跑结论 + C 缺口附录 |
| `data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json` | 干跑 P 的 4R 机读摘要 |
| `data/work-orders/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01.json` | 干跑 D 试验 WO（最终 cancelled） |
| `data/ops/wo-lint/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01-lint.txt` | lint 落盘 |
| `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md` | 仅在 C 定稿时回填 §8 缺口（可选同 commit） |

---

### Task 1: 落盘手册 A（硬门槛骨架）

**Files:**
- Create: `docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md`
- Read: `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md`
- Read: `~/.cursor/skills/vc-ipd-compose/recipes.md`（只取 id，不整份拷贝）
- Read: `data/human-vp/outbox/VP-PLAN-20260721-C10-B06-REDEV-V10.json` 的 `halt` / `next`

**Interfaces:**
- Consumes: 规格 §4 场景卡、§5 撞墙表
- Produces: 手册 V1，供 Task 3/4 按卡执行

- [ ] **Step 1: 确认目标路径不存在或可覆盖**

```bash
test ! -f /home/cx/vcompany/docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md && echo "OK new" || echo "EXISTS review"
```

Expected: `OK new`（若 EXISTS，先 Read 再决定是否整文件替换为下列正文）。

- [ ] **Step 2: 写入手册全文**

将下列内容写入 `docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md`（一字级可微调日期，结构不可删节）：

```markdown
# VP IPD Skill · B06 规划手册 V1

| 项 | 内容 |
|----|------|
| 读者 | 陈小五（human-vp） |
| 入口 | 始终先 `vc-ipd-compose`，再进原子 skill |
| 计划真源 | `data/human-vp/outbox/VP-PLAN-20260721-C10-B06-REDEV-V10.json` |
| 设计规格 | `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md` |
| 对照表 | `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md` |

## 1. 意图 → Recipe 速查（B06 常用）

| 你想做的事 | Recipe | 下一原子 |
|------------|--------|----------|
| 刷新主链/下一拍规划 | `R-plan-charter` | `vc-ipd-plan` |
| 登记/补 OR | `R-or-intake` | `vc-ipd-intake` |
| 写交付件/设计/用例正文 | `R-author-close` | `vc-ipd-author`（测试用 `vc-test-*`） |
| 跑单个 WO 节点 | `R-wo-node` | `vc-wo-run` |
| 开发关单 | `R-dev-close` | wo-run → author → verify |
| 测试关单 | `R-test-close` | author(`vc-test-*`) → verify |
| 问题单 | `R-issue-lifecycle` | intake → dispatch → wo-run |
| 变更/pathScope | `R-change` | `cursor-ccb` → submit |
| 门径材料/递交 | `R-gate-pack` / `R-gate-submit` | verify → submit |

细节真源：`~/.cursor/skills/vc-ipd-compose/recipes.md`（勿在此复制全表）。

## 2. 禁区（halt 优先）

1. 签批仍禁；唯总裁真身。
2. 陈克劳只走 inbox；禁止 VP 写克劳 outbox verdict；禁止把克劳当 SubAG。
3. 禁止主会话手写 PASS；建单→lint→校验器/编排器→执行器。
4. 质量轨绿 ≠ B06 交付计划放行（V7-R2 SPLIT）。
5. `WO-TEST-SYS-COV-FULL-01` 无总裁批件不得派发执行。
6. 不改 V10 裁定正文当「规划」；规划产出是 4R/`next` 摘要。

## 3. 场景卡 P — 规划刷新

1. Read V10 的 `halt`、`next`、`askPresident`。
2. 调用 compose → `R-plan-charter` → `vc-ipd-plan`。
3. 写出并落盘 4R：`purposeStack` / `chain` / `owners` / `gates` / `gaps` / `next`（`next` 只写主链下一断点）。
4. 默认对照文件：`data/human-vp/outbox/VP-4R-YYYYMMDD-B06-….json`。
5. 若与 `halt` 冲突 → 以 halt 为准，冲突写入 `gaps`。

## 4. 场景卡 D — 派活至可派发前

1. 场景卡 P 的 `next` 已明确（例如建 F-011 双重编译修复 WO）。
2. **Task** 派 `vc-wo-orchestrator`（读 `vc-wo-orchestrate` skill）；主会话不写 verification。
3. 试验单 id 必须含 `DRYRUN`（例：`WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01`）。
4. `links.sourceRef` 指向 V10 或本手册/4R 路径。
5. 跑 `wo-verify-command-lint.py --gate`，tee 到 `data/ops/wo-lint/<woId>-lint.txt`。
6. 需要时跑 dispatch-check **预检**到「可派发」判定；**禁止**派执行器 SubAG 改代码/合 main。
7. 收工：WO `status=cancelled`，note=`B06-IPD-SKILL dry-run; not executed`。

## 5. 撞墙怎么办

| 情况 | 怎么做 |
|------|--------|
| 不确定下一步 | 先场景卡 P |
| 试验单 lint 红 | 记对照表缺口；禁止手改 verification 刷绿 |
| SubAG 起不来 | 查 Models 启用；不绕过改 executionState |
| 误碰主链正式 WO | 立即停 |
| 与 halt 冲突 | halt 优先 |
| 想顺便签批/交付轨 | 拒绝 |

## 6. 一句话口令（可粘贴进对话）

- 规划：`按 VP-IPD-Skill-B06规划手册 场景卡 P，对照 V10 出 4R next`
- 派活干跑：`按手册场景卡 D，编排 WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01，lint 后停，不派执行`
```

- [ ] **Step 3: 结构自检**

```bash
rg -n "场景卡 P|场景卡 D|禁区|R-plan-charter|DRYRUN" /home/cx/vcompany/docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md
```

Expected: 上述关键词均有命中。

- [ ] **Step 4: Commit**

```bash
cd /home/cx/vcompany
git add docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md
git commit -m "$(cat <<'EOF'
[B06-IPD-SKILL] docs: VP IPD Skill B06规划手册 V1

场景卡P/D、禁区与意图速查，供陈小五按compose入口操作。
EOF
)"
```

---

### Task 2: 落盘对照表 B（空表+文档列）

**Files:**
- Create: `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md`
- Read: `~/.cursor/skills/vc-ipd-compose/SKILL.md`
- Read: `~/.cursor/skills/vc-ipd-compose/recipes.md`

**Interfaces:**
- Consumes: 规格 §4.4 最小行集
- Produces: 矩阵骨架；Task 5 填干跑结论与缺口

- [ ] **Step 1: 写入对照表**

写入 `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md`：

```markdown
# VP IPD Skill · 完备度对照 B06 V1

| 项 | 内容 |
|----|------|
| 计划真源 | `VP-PLAN-20260721-C10-B06-REDEV-V10` |
| 手册 | `docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md` |
| 状态码 | 够用 / 弱 / 缺 |

## 1. 动作 × Skill 矩阵

| 动作行 | 主要 recipe/原子 | 文档对照 | 干跑结论 | 状态 | 证据 |
|--------|------------------|----------|----------|------|------|
| 规划刷新 | `R-plan-charter` / `vc-ipd-plan` | | | | |
| 建 DEV 修复 WO | `vc-wo-orchestrate` | | | | |
| 派质量单 | `vc-wo-dispatch-check` | | | | |
| TE 撰写 SYS-COV | `R-test-close` / `vc-test-*` | | | | |
| 收窄关 | `R-wo-node` / verify | | | | |
| 问题单 | `R-issue-lifecycle` | | | | |
| CCB/pathScope | `R-change` / `cursor-ccb` | | | | |
| 门径/签批 | `R-gate-submit` | | | 弱或人闸 | skill 仅验格式；签批仍禁 |

## 2. 文档对照填写规则

对每一行：Read 对应 skill/recipe 后，在「文档对照」写一句（例：`recipes.md 有 R-plan-charter；plan skill 含 4R 字段`）。状态暂填「够用」或「弱」（缺连贯说明则「弱」）。干跑前「干跑结论」列写 `待干跑`。

## 3. 干跑记录（Task 3/4 后填）

### 3.1 规划干跑 P

- 4R 路径：
- next 摘要：
- 与 V10 halt 是否冲突：

### 3.2 派活干跑 D

- WO id：
- lint 路径与 exit：
- 是否派执行：否（强制）
- 终态：cancelled

## 4. 缺口 backlog（C）

| ID | 现象 | 建议改动 | 优先级 | 证据 |
|----|------|----------|--------|------|
| （Task 5 填，至少 1 条） | | | 挡A 或 分期 | |

## 5. 验收勾选

- [ ] 矩阵 8 行均有文档对照与状态
- [ ] §3 两次干跑已填
- [ ] §4 至少 1 条缺口
```

- [ ] **Step 2: 填「文档对照」列（人工 Read 后写入，勿留空）**

对 8 行逐行 Read skill 后改写表格单元格。签批行状态固定为 `弱` 或注明 `人闸`，证据句：`PRES-SIGNOFF/人签；skill 不代替总裁`。

- [ ] **Step 3: Commit**

```bash
cd /home/cx/vcompany
git add docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md
git commit -m "$(cat <<'EOF'
[B06-IPD-SKILL] docs: IPD skill完备度对照表B06 V1骨架

八动作行文档对照；干跑与缺口列待后续任务填写。
EOF
)"
```

---

### Task 3: 干跑 P — 4R 规划刷新

**Files:**
- Create: `data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json`
- Modify: `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md`（§3.1 可先记路径，结论可留到 Task 5 统一填）
- Read: V10 JSON；手册场景卡 P；`vc-ipd-plan` skill

**Interfaces:**
- Consumes: 手册场景卡 P
- Produces: 4R JSON，供 Task 4 `sourceRef` 与 Task 5 矩阵

- [ ] **Step 1: 按 `vc-ipd-plan` 产出 4R（主会话可写此摘要文件）**

写入 `data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json`：

```json
{
  "schemaVersion": "vp-4r-brief-v1",
  "id": "VP-4R-20260721-B06-IPD-SKILL-DRYRUN",
  "from": "human-vp-or-agent-for-vp",
  "recipe": "R-plan-charter",
  "skill": "vc-ipd-plan",
  "planRef": "data/human-vp/outbox/VP-PLAN-20260721-C10-B06-REDEV-V10.json",
  "handbookRef": "docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md",
  "purposeStack": [
    "验证 IPD skill 手册场景卡P可操作",
    "对齐 V10 next：F-011 双重编译修复为派活干跑对象"
  ],
  "chain": [
    "compose R-plan-charter",
    "vc-ipd-plan 出 next",
    "orchestrate DRYRUN WO",
    "lint+checker 至可派发前",
    "cancelled 收工"
  ],
  "owners": {
    "plan": "human-vp",
    "orchestrate": "vc-wo-orchestrator",
    "dispatchCheck": "vc-wo-checker",
    "exec": "禁止本干跑"
  },
  "gates": [
    "wo-verify-command-lint --gate",
    "halt.signoff 仍禁",
    "不派执行器"
  ],
  "gaps": [],
  "next": "编排器建 WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01（对齐 F-011），lint 后停，不派执行",
  "haltHonored": true,
  "note": "dry-run only; does not supersede V10"
}
```

若执行时发现与 V10 `halt` 冲突，把冲突写入 `gaps` 数组（字符串），仍保持 `haltHonored: true` 且不改 V10。

- [ ] **Step 2: 校验 JSON**

```bash
python3 -c "import json; json.load(open('/home/cx/vcompany/data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json')); print('OK')"
```

Expected: `OK`

- [ ] **Step 3: Commit**

```bash
cd /home/cx/vcompany
git add data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json
git commit -m "$(cat <<'EOF'
[B06-IPD-SKILL] dry-run: 4R规划刷新对照V10 next

场景卡P产出；next指向F-011 DRYRUN WO。
EOF
)"
```

---

### Task 4: 干跑 D — 编排 F-011 DRYRUN WO（不派执行）

**Files:**
- Create: `data/work-orders/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01.json`（由 orchestrator SubAG 生成，禁止主会话手搓 verification）
- Create: `data/ops/wo-lint/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01-lint.txt`
- Modify: 同上 WO 最终 `status=cancelled`

**Interfaces:**
- Consumes: Task 3 的 4R `next`；V10 `v9Rulings_absorbed.Q3_F011_fixDirection`
- Produces: lint 证据 + cancelled WO；**无**执行回执

- [ ] **Step 0: 真源门**

```bash
cd /home/cx/vcompany
python3 scripts/role-l2-truth-source-gate.py --skill vc-wo-orchestrate --gate
```

Expected: exit 0。非 0 → **停整 Task**，缺口记「编排真源门红」，不建单。

- [ ] **Step 1: Task 派 `vc-wo-orchestrator`**

Prompt 必须包含（逐字约束）：

```text
按 vc-wo-orchestrate skill 建单：
- woId: WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01
- kind: dev
- goal: dry-run only — 对齐 V10 F-011 双重编译修复方向（_extract_python_c_payloads），用于 IPD skill 完备度验证；禁止作为主链执行单
- links.sourceRef: data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json
- 额外字段建议: "dryRun": true, "tags": ["DRYRUN","B06-IPD-SKILL"]
- verification 必须来自 role-standards checklist 参数化，禁止自创
- 跑 wo-verify-command-lint --gate 并 tee lint
- commit 建单+lint
- 不要派执行；不要改主链非 DRYRUN 的 WO
```

- [ ] **Step 2: 确认 WO 与 lint 在盘**

```bash
test -f /home/cx/vcompany/data/work-orders/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01.json && \
test -f /home/cx/vcompany/data/ops/wo-lint/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01-lint.txt && \
python3 -c "import json; w=json.load(open('data/work-orders/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01.json')); assert 'DRYRUN' in w['id']; print(w['id'], w.get('status'))"
```

Expected: 打印 id 与 status；两文件存在。

- [ ] **Step 3: （可选）dispatch-check 预检，禁止 EXEC**

若跑 `vc-wo-dispatch-check`：只做到 checker 对「可派发/不可派发」的落盘判定；**不得**对执行节点标记完成或派 `chenzhengfei` 改代码。

- [ ] **Step 4: 取消试验单**

更新 WO JSON：`"status": "cancelled"`，并在 WO 内 `notes` 或等价字段追加：

```text
B06-IPD-SKILL dry-run complete; lint retained; execution never dispatched.
```

```bash
cd /home/cx/vcompany
git add data/work-orders/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01.json \
        data/ops/wo-lint/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01-lint.txt
git commit -m "$(cat <<'EOF'
[B06-IPD-SKILL] dry-run: F-011 DRYRUN WO 建单+lint后cancelled

验证派活链至可派发前；未派执行。
EOF
)"
```

若 Step 1 lint 持续失败：仍保留失败 lint 与草稿 WO（若有），在对照表记「缺」；**不要**主会话改 verification 刷绿；本 Task 以「记录失败证据」收工并 commit 证据文件。

---

### Task 5: 回填矩阵 + 缺口 C + 验收勾选

**Files:**
- Modify: `docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md`
- Optional Modify: `docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md` §8

**Interfaces:**
- Consumes: Task 3/4 证据路径
- Produces: B/C 验收勾选完成

- [ ] **Step 1: 填 §3 干跑记录**

写入实际路径、lint exit、`cancelled`、4R `next` 摘要。

- [ ] **Step 2: 更新矩阵「干跑结论/状态/证据」**

至少更新两行：

- 规划刷新 → 证据指向 `VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json`
- 建 DEV 修复 WO → 证据指向 DRYRUN WO + lint（绿=够用/弱；红=缺）

其余行：无干跑则保持文档对照结论，干跑结论写 `本期未干跑`。

- [ ] **Step 3: 填写 §4 缺口至少 1 条**

若干跑全顺，允许写「可分期」项，例如：

| ID | 现象 | 建议改动 | 优先级 | 证据 |
|----|------|----------|--------|------|
| G-02 | compose 未一页写清 VP→orchestrate→dispatch-check | 在 `vc-ipd-compose/SKILL.md` 加交叉链接到手册场景卡 D | 分期 | 手册已补；skill 未链 |

若 lint 红，优先级标 `挡A`（手册已写应急则手册层够用，skill 契约缺口标分期或挡A视是否阻断陈小五复述流程）。

- [ ] **Step 4: 勾选对照表 §5 验收**

三条均勾上。

- [ ] **Step 5: 手册可操作性抽检（人工）**

朗读手册「一句话口令」两条，确认指向文件均存在：

```bash
test -f /home/cx/vcompany/docs/04-ops/VP-IPD-Skill-B06规划手册_V1.md && \
test -f /home/cx/vcompany/data/human-vp/outbox/VP-4R-20260721-B06-IPD-SKILL-DRYRUN.json && \
test -f /home/cx/vcompany/data/work-orders/WO-DEV-LINT-R1-DUAL-COMPILE-FIX-DRYRUN-01.json && echo PASS_A
```

Expected: `PASS_A`

- [ ] **Step 6: Commit**

```bash
cd /home/cx/vcompany
git add docs/04-ops/VP-IPD-Skill-完备度对照_B06_V1.md
# 若改了规格 §8：
# git add docs/superpowers/specs/2026-07-21-ipd-skill-b06-completeness-design.md
git commit -m "$(cat <<'EOF'
[B06-IPD-SKILL] docs: 回填完备度矩阵与缺口C

吸收规划/派活dry-run证据；勾选B06对照表验收。
EOF
)"
```

---

## Self-Review (plan author)

| 规格要求 | 对应 Task |
|----------|-----------|
| A 手册场景卡+禁区+速查 | Task 1 |
| B 八行矩阵 | Task 2 + Task 5 |
| C 缺口≥1 | Task 5 Step 3 |
| 干跑规划+派活 | Task 3 + Task 4 |
| 试验 WO 不派执行 / cancelled | Task 4 Step 3–4 |
| 不改 V10 / 不写克劳 outbox | Global Constraints |
| Compose 唯一入口 | Task 1 手册 §0/口令 |

Placeholder scan: 无 TBD/TODO；失败路径（lint 红）有显式收工。

---

## Execution Handoff

Plan complete and saved to `docs/superpowers/plans/2026-07-21-ipd-skill-b06-completeness.md`.

**Two execution options:**

1. **Subagent-Driven（推荐）** — 每 Task 新开 SubAG，Task 间人工/主持复核  
2. **Inline Execution** — 本会话按 `executing-plans` 连续执行并设检查点  

Which approach?
