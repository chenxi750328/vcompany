> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# VP 周期规划（当前）

> **刷新**：每个小脑周期更新  
> **更新**：2026-06-18 +08:00  
> **主目标**：**全员 M0 可用**（25 AG）· TR1 三绿为项目子门禁  
> **纪律**：总裁/唤醒交代 → **先入本规划重排** → 展示 → **再 GO**；禁止随口述零散开工。

### 真源对齐（禁止两条线）

| 层 | 文件 | 谁读 |
|----|------|------|
| **机读 GO 队列** | `data/vp-go-queue.json` | 小脑 stem（`vp-brainstem.sh` → `.vp-stem-state`） |
| **可读展开** | 本文件 | 总裁/VP/看板链 |
| **VP 待办** | `data/vp-todos-manifest.json` | VP 工作台 |
| **总裁待办** | `data/president-todos-manifest.json` | 总裁看板 |

**变更须双写**：改 GO 队列 → 同步 `vp-go-queue.json` + 本文件 + 相关 manifest 条目。

---

## 0. 总裁诉求（已纳入规划）

| # | 诉求 | 对应 WO |
|---|------|---------|
| 1 | 搞定 = 三绿（健康+技能入门+访谈OK） | CORE-03/05, INTERVIEW-*, SKILL-* |
| 2 | 看板检视 N 件套，启动访谈（**十一问**） | CORE-01, INTERVIEW-01/03 |
| 3 | 小脑周期刷新本规划 | 本文件 |
| 4 | VP/AUTO，高等级任务委派 BON | `bon-tier-routing.json` |
| 5 | 启动访谈并给总裁访谈报告 | INTERVIEW-01 → INTERVIEW-02 |
| 6 | **规划先行再 GO** | §0 纪律 |
| 7 | **能力基线优先，评审后置** | §0.1 |
| 8 | **评审专家亦须基线**（17:00 补意） | §0.2 |
| 9 | **禁止项须机读+工具拦截**，改进须小脑落地（20:15 思现场访谈） | §0.3, WO-GOV-* |
| 10 | **初稿已齐·启动 TR1**（2026-06-16） | §6 · `WO-TR1-REVIEW` · VP×思讨论稿 |

| 11 | **全员 M0 可用**（不等 TR1 口试） | `WO-MGMT-M0-ROSTER-01` · `m0-roster-checklist.json` |

### 0.5 总裁裁定 · 全员 M0（2026-06-18）

> **公司建设目标** = 全公司在岗 **25 AG** 达到 M0（总裁/VP 发令 → 最小交付 → 人判）。  
> **TR1 先访谈几人** = 项目倒逼的 **战斗编组加严**，不是公司能力建设的终点。  
> **不等总裁口试结论**：VP 并行铺 M0-γ/δ；口试结果只更新 `m0Ok` / `roleInterviewOk`。

| 刻度 | 验什么 | 真源 | 谁判 |
|------|--------|------|------|
| **m0Ok** | 应声+最小探针+可找 | `data/m0-roster-checklist.json` |  mostly VP；TR1 评审线总裁 |
| **roleInterviewOk** | 十一问+ref | 访谈 JSON | 机读+总裁 |
| **skillInterviewOk** | 岗位 3 题入门 | 口试/评审文件 | 总裁 |

**波次**：M0-α 管理部(6) → M0-β TR1编组(6) → M0-γ 开发扩编(9) → M0-δ 市场(4)  
**M1 编制**：`docs/04-ops/M1-关键AG编制草案.md`（并行，不挡 M0/TR1）

### 0.1 总裁裁定 · 能力基线门禁（TR1 子项）

> 先验 **AG 能不能干这个岗**，再开 TR1 集成评审。  
> 否则交付件全 FAIL → 返工 + 浪费评审人力。

### 0.2 总裁补意 · 评审方双边门禁（17:00）

> **参与评审的专家，若自己也没过能力基线，评审照样白费**——  
> PASS/FAIL 不可信，BON 深审也救不了「评审者不懂岗」。

| 角色 | 谁 | 未过基线则 |
|------|-----|------------|
| **撰写方** | 柱（ARCH）、思（REQ） | 初稿 held，不送审 |
| **评审方** | 弦（arch peer）、端（syseng peer）、孤（QA/集成 REV） | **不得**挂名评审、不得出 verdict |
| **BON 深审** | Tier B/C Task | **禁止**替代未过基线的人类评审专家 |

**开 `WO-TR1-REVIEW` 必要条件**（全员，不是只验撰写方）：

```
撰写方 P0：柱 + 思  → 十一问 + 技能入门
评审方 P1：弦 + 端 + 孤 → 十一问 + 技能入门（同岗评估题）
         ↓ 双侧三绿齐
      WO-TR1-REVIEW + BON 深审
```

| 阶段 | 验什么 | 真源 | 未过则 |
|------|--------|------|--------|
| A · 角色定位 | 十一问 + ref | `AG岗位访谈议题_V1.md` | 不记 `roleInterviewOk` |
| B · 技能基线 | 该岗 **3 道评估题 ≥ 入门** | `AG岗位业界能力基准_V1.md` | 不记 `skillInterviewOk` |
| C · 三绿齐 | 健康 + A + B | `team-interview-registry.json` | 🔒 禁止评审入场 |
| D · TR1 评审 | 五要素 + 集成评审 | 能力基准 §TR1 门槛 | 仅 **撰写+评审名单** C 全过 |

**TR1 初稿**（思 REQ / 柱 ARCH）= **held 草稿**，不触发 SR 签批 / peer / BON，直至 **§0.2 双侧名单** 三绿齐。

### 0.3 总裁现场访谈 · 陈方思（2026-06-12 20:15）

| # | 发现 | 根因 | 已动作 | 待办 |
|---|------|------|--------|------|
| 1 | 私自改代码 + 横向 dispatch 柱 | 禁止项只在文档，无工具拦截 | `AGENTS.md` §绝对禁止 · `ag-constraints.json` · ISSUE-003 | **WO-GOV-DISCIPLINE-01** bridge_enqueue 硬拒 |
| 2 | 访谈改进打嘴炮 | 无机制性待办与验收 | `.cerebellum-todos.json` 7 项长期改进 | 思 P1 待办跑满 3 次 gate 验收 |
| 3 | 小脑仅规则、缺语义自检 | 纯代码 gate 看不懂 SR 质量 | OR 提案 **WO-OR-CEREBELLUM-SEC-01** | 总裁认同：秘书→徒弟，Ollama 本地 0 成本 |

### 0.4 总裁裁定 · 会话记忆纳入团队健康（2026-06-13）

> **失忆 = 不健康**。长会话 AG（尤其 VP、IDE 桥接柱/思）须在健康看板可见：
>
> | 维度 | 真源 | 绿 | 黄 | 红 |
> |------|------|----|----|-----|
> | 磁盘记忆 | `memory/`、`近期记忆.md`、`恢复记忆_*.md` | 24h 内有写 | 3–7 天未更新 | 无目录/无恢复入口 |
> | 会话可审计 | `agent-transcripts/`、bridge outbox | 关键决策已落盘 | 仅聊天未写文件 | SUMMARY 后 VP 重复问已答事项 |
> | 真源优先 | `vp-go-queue.json`、工单 JSON | 读盘再答 | 混用聊天记忆 | 与机读真源矛盾 |
>
> **对策（并行 WO-INFRA-CTX-GUARD-01）**：`preCompact` hook 同步写 GO 队列+近期记忆；小脑 TOP1 巡检记忆新鲜度；秘书队列记「总裁已口试/已反馈」类事件。
>
> **今日事故**：总裁 6/12 已口试思并反馈 OR 问题 → VP 会话截断后仍写「待总裁口试」→ **记 VP 记忆健康 🔴**。

## 1. 目标链

```
全员 M0 可用（25 AG）────────────────────────────► 公司基本战斗力
        │ 并行
        ├─ TR1 战斗编组加严（三绿）──────────────► WO-TR1-REVIEW
        └─ M1 关键 AG + FlowRunner（并行 WO）──► 自动化换引擎
```

**父工单 DAG**：`WO-MGMT-BASELINE-GATE-01`（TR1 门禁）  
**公司编制 WO**：`WO-MGMT-M0-ROSTER-01`（全员 M0，**不挡、不等**父工单）  
- **主链 child**：INTERVIEW-01 → SKILL-01 → INTERVIEW-03 → SKILL-02 → INTERVIEW-02 → CORE-05 → TR1-REVIEW  
- **并行**：**M0-ROSTER-01** · BRIDGE-02 · GOV-DISCIPLINE · CEREBELLUM-SEC · CTX-GUARD · M1-CLI

---

## 2. 工单总表

| WO | 目标 | 依赖 | 状态 |
|----|------|------|------|
| **WO-INTERVIEW-01** | P0 撰写方十一问（柱/思/小二） | CORE-04 | 🟡 柱✅思✅ 小二 openclaw gate |
| **WO-SKILL-BASELINE-01** | P0 撰写方技能口试（柱/思） | 01 | 🟡 **口试✅登记✅** · 柱交付件抽检 SK01-V6 待总裁 |
| **WO-INTERVIEW-03** | **P1 评审方十一问**（弦/端/孤） | CORE-04 | 🟡 **与 01 并行优先** |
| **WO-SKILL-BASELINE-02** | **P1 评审方技能口试**（弦/端/孤） | 03 | ⬜ |
| **WO-INTERVIEW-02** | 汇总访谈+技能报告 | 01+03 + SKILL-* | ⬜ |
| **WO-CORE-05** | 总裁登记 skillLevel + 双 OK | 02 | ⬜ |
| **WO-CORE-03** | gate 活测 | 05 | ⬜ |
| **WO-TR1-REVIEW** | 集成评审·peer·BON | **§0.2 双侧三绿** | 🔒 搁置 |
| **WO-REQ/DESIGN-TR1** | 初稿 | — | ✅ held |
| **WO-CORE-01/02/04** | 基础设施 | — | ✅ |
| **WO-ROSTER-01** | L1 | — | ✅ |
| **WO-INFRA-BRIDGE-01** | bridge 单实例 | — | ✅ |
| **WO-INFRA-BRIDGE-02** | 访谈禁 headless + gate + IDE 可观测 | — | 🟡 T1–T3✅ |
| **WO-GOV-DISCIPLINE-01** | 禁止项机读 + 工具拦截 | 思访谈 | 🟡 T1–T2✅ |
| **WO-OR-CEREBELLUM-SEC-01** | 小脑→秘书·Ollama 徒弟 | 总裁 GO | 🟡 VP 阶段1✅ · 参考 `VP小脑与秘书机制参考_V1.md` |
| **WO-MGMT-BASELINE-GATE-01** | **父工单·双侧基线门禁+DAG** | — | ✅ **总裁批准 GO** · 执行中 |
| **WO-INFRA-CTX-GUARD-01** | preCompact+记忆健康巡检 | — | ⬜ 规划占位 |

### 2.2 健康活测 · MGMT-V5 / BR02-V*（2026-06-15 总裁令）

> 证据：`data/health-snapshot-latest.json` · **未批不修**，登记子工单 `verification[]`

| verification | 结果 | 证据 |
|--------------|------|------|
| MGMT-V5 `team-channel-health` | **FAIL** `ok=false` | `readyForFlow=true` |
| BR02-V1 路由器单实例 | **FAIL** | `pids=658+231611+779674`（活测 **4 实例**；待 BR02-T7） |
| BR02-V2 思 inbox 清滞留 | **PASS** | 滞留访谈工单已清 |
| gateway / spawn / dashboard | PASS | — |
| ag_roster | P1 | 16/24 `heartbeat_stale`（柱思VP等） |
| 小脑 pidfile | 已修正 | `.vp-cerebellum.pid`→231663 |

**下一拍**：总裁 **SK01-V6**（柱架构稿·机读缺 `§9` 须目视）→ 关 GO③ → 推 GO②④ · BR02-T7 单实例（须 GO）· ISSUE-001 开发派单

---

### 2.3 基础设施债 · WO-INFRA-BRIDGE-02

| 子项 | 内容 | 状态 |
|------|------|------|
| 根因 | 思通道 `routine=headless`；访谈误标 `taskType=routine`；stub 误判 done | 已文档化 |
| T1–T3 | router 禁访谈 headless · interview_gate · dispatch `taskType=interview` | ✅ |
| T4 | openclaw 访谈 gate + agentId 归一化 + **CLI 路由写回 outbox** | 🟡 |
| T5 | 访谈须开 `cx-vp-chenfangsi` workspace（hook 绑通道） | ⬜ |
| T6 | wake 显式聊天气泡 / dashboard 审计（可选 UX） | ⬜ 待总裁裁定 |
| T7 | router 单实例 pidfile/flock + health 多实例→FAIL | ⬜ **2026-06-15 健康活测登记** |

**纪律**：IDE Bridge ≠ 全任务走 IDE；仅 `interview`/`deep_*`/`auto` 走 wake；`routine` 仍 headless（巡检类）。  
**审计**：看 `data/bridge-cursor-hook.log` + `outbox/interview-*.json`，勿以聊天记录有无气泡为准。

### 2.4 哨兵风暴 · ISSUE-20260612-001（陈方柱 · 2026-06-12）

| 项 | 内容 |
|----|------|
| **发现人** | 陈方柱（`data/chenfangzhu/outbox/ISSUE-20260612-001.json`） |
| **现象** | `vp-bridge-router` 对 **processing 里未被 IDE 消费的 deep 任务** 每轮 `loop_rearm` 重发哨兵 → `.bridge-loop-sentinel.jsonl` / 唤醒日志 **同一任务反复追加**（实测约 **37h**） |
| **样例** | 思 `design-block-fix-heartbeat` 滞留 `chenfangsi/processing`，自 6/10 20:35 刷到 6/12 |
| **根因** | `loop_rearm` **无退避、无 stale 回收**；outbox 幂等只防重复执行，**不防重复 emit 哨兵**；与小脑 `reclaim_stale_unconsumed_wake` 能力不对称 |
| **影响** | 哨兵刷屏、反复唤醒监听会话；若目标为 opus 通道则 **反复烧 token** |
| **与双实例** | 不同根因，但 router 多实例会 **叠加重复投递**（当前仍 658+231611） |
| **流程状态** | issue 登记→派思 `issue-fix-issue-20260612-001` → **思仅完成 SR 设计**（`syseng_design` / SR-BRIDGE-STALE-001）→ issue_flow **已关单** |
| **代码状态** | **`scripts/bridge_loop_lib.py` 尚未落地**；待 PO 派 `WO-DEV-BRIDGE-STALE-001` → 金开发 + 色测试 |
| **修复方向** | rearm 计数+`first_rearm_ts`；超 `MAX_REARM`/超时 → 归档 `<ch>/stale/` + 停 emit（柱 SR 约束：计数须持久化，桥重启不归零） |

---

## 3. GO 队列（双轨：全员 M0 ∥ TR1 口试）

```
【并行轨·M0】 WO-MGMT-M0-ROSTER-01  全员25 AG M0可用     🟡 4/25 m0Ok
  · M0.0 总裁发令人判（业务能力）— 总裁台任意 AG
  · M0.1 VP 发令人判（底层实现）— 看板/编制/配置
  · 波次 α6 β6 γ9 δ4 — 不等 CLI 自动批跑（归 M1）

【主链·TR1基线】
① WO-INTERVIEW-01      撰写方十一问（柱/思/小二）     🟡
② WO-INTERVIEW-03      评审方十一问（弦/端/孤）       🟡 M0.0·总裁口试
③ WO-SKILL-BASELINE-01  撰写方技能 3 题               🟡
④ WO-SKILL-BASELINE-02  评审方技能 3 题               ⬜
⑤ WO-INTERVIEW-02       VP 汇总报告                   ✅ 2026-06-26
⑥ WO-CORE-05            总裁登记                      🟡 ready
⑦ WO-TR1-REVIEW         集成评审 + BON                🔒 等 ①–④ 双侧齐
```

> **4/25** = 已过 m0Ok 人数，**不是**只做 4 人。目标始终 **25/25**。真源 `data/vp-go-queue.json#parallelTracks` + `data/m0-roster-checklist.json`。

**禁止**：
- 撰写方未过基线 → 不送审  
- **评审方未过基线 → 不挂名 peer / 不出 REV verdict**  
- 评审方未绿 → **不 spawn BON Tier B/C 扫 TR1 交付件**

> **交付件命名（集成评审四件套）**：`data/projects/vcompany-v1/deliverables-v1.json`  
> 文件名=`VC-V1-<文档名>.md`（无 TR1）；门径由 `version-manifest`/git 管  
> ①② 交付件 · 模版×2 · `TR1-检查单_草案.md`

| 交付件 | 撰写方 | 评审方（须先过基线） | 评审动作 |
|--------|--------|----------------------|----------|
| `VC-V1-需求分析和系统设计.md` | 陈方思 | **陈方端** peer、**陈正孤** 集成 REV | peer + `REV-document-*` |
| `VC-V1-架构设计.md` | 陈方柱 | **陈方弦** peer、陈方思 AR、**陈正孤** 集成 REV | peer + AR + REV |

### 3.2 技能口试 · 撰写方（SKILL-01）

| AG | 岗 | 评估题（入门） |
|----|-----|----------------|
| 陈方柱 | arch | 双信号/4+1 · correspondence · ATAM 裁决 |
| 陈方思 | syseng | 易用改写 · OR 冲突 · TBR 关闭计划 |

### 3.3 技能口试 · 评审方（SKILL-02）

| AG | 岗 | 评估题 | 备注 |
|----|-----|--------|------|
| **陈方弦** | arch peer | 同 arch §3 题 | 须能 **评他人** AD，不是只写自己的 |
| **陈方端** | syseng peer | 同 syseng §3 题 | REQ peer 须能按 29148 抽检 |
| **陈正孤** | qa | 集成 REV 纪律三问（待补 QA §） | 见 `VP-关键路径四问`：知 closure.verdict、不代审正文 |

### 3.5 交付件事故回溯 · 思 REQ 只写 4 新 OR（ISSUE-20260612-005）

| 环节 | 事实 | 责任 |
|------|------|------|
| 6/10 派发 | `req-analysis-update-20260610.json` **createdBy=human-vp**，内联写「重点补充新增4条OR」 | **主责：陈小五-VP** |
| L4 模版 | 当时未强制引用 `PROMPT_WO-REQ-TR1-系统工程师.md` | VP 派发纪律缺失 |
| 6/12 首交付 | 15:02 仅增量展开；总裁 IDE 追问后 16:55 全量补 V1.3 | 思按 prompt 执行，非主责 |
| 修复 | 模版加步骤0 `check_or_coverage.py`；现 19/19 OR PASS | 思 `doc-cross-consistency` + VP ISSUE-005 |
| 柱风险 | 6/12 派发用 `PROMPT_WO-DESIGN-TR1-架构师.md` 要求全量§1-§9 | **低**；总裁 SK01-V6 抽检待做 |

### 3.6 十一问进度

| memberId | 角色 | 十一问 | 技能 |
|----------|------|--------|------|
| ag-chenfangzhu | 撰写 | ✅ q1–11 | ✅ 入门（口试✅·交付件待抽检） |
| ag-chenfangsi | 撰写 | ✅ 文件+现场访谈 | ✅ 入门（口试✅） |
| ag-chenfangxian | **评审** | ⬜ | ⬜ |
| ag-chenfangduan | **评审** | ⬜ | ⬜ |
| ag-claude-agent | **评审** | ⬜ | ⬜ |
| ag-main | PO | ⬜ | P1 后排 |

---

## 4. 三绿快照

| | 健康 | 技能入门 | 十一问 |
|--|------|----------|--------|
| 撰写方（柱/思） | 绿 | **柱思口试✅** | 柱✅ 思✅ |
| **评审方（弦/端/孤）** | 未验 | **未口试** | **全⬜** |
| TR1 评审 | — | **🔒 双侧未齐** | — |

---

## 5. GO 记录

| 时刻 | 动作 | 结果 |
|------|------|------|
| 16:30 | 能力基线优先 | 撰写方门禁；评审后置 |
| 17:00 | **总裁补意** | **评审专家纳入基线**；INTERVIEW-03/SKILL-02 提前并行 |
| 17:45 | 十一问全量重派 | `vp_interview_dispatch.py` 柱思小二+弦端孤 |
| 17:45 | 技能口试清单 | `技能基线口试清单_2026-06-12.md` → GO③④ |
| 18:10 | headless 串台机判 | interview_gate + router 访谈禁 headless |
| 19:30 | **总裁追问·思路径** | 记入 WO-INFRA-BRIDGE-02；规划/manifest 双写 |
| 20:15 | **总裁现场访谈思** | 纪律三问→WO-GOV + ag-constraints；秘书 OR→WO-OR |
| 21:00 | **总裁授权·VP 秘书** | `vp_secretary_lib` + Ollama 审 GO/规划→`.secretary-todos`；互搏 or-syseng GO |
| 21:30 | **GO③+GO②推进** | 总裁口试卡；registry 同步；openclaw CLI 访谈路由 |
| 12:30 | **VP 补偿登记** | 思/柱 skill 口试补登记；ISSUE-005 责任链；§0.4 记忆健康 |
| 13:00 | **总裁批准** | **WO-MGMT-BASELINE-GATE-01** GO · 双侧基线门禁 DAG 正式执行 |
| 13:45 | **小脑恢复** | PID 183475 · `VP小脑与秘书机制参考_V1.md` 落盘 |
| 15:30 | **健康活测** | MGMT-V5/BR02-V* 登记；router 双实例·思 inbox 滞留 |
| 18:00 | **VP 规划刷新** | ISSUE-001 哨兵风暴入 §2.4 + `vp-go-queue.infraDebt` |
| 19:00 | **VP 规划刷新+活测** | MGMT-V5❌ router×4 · BR02-V2✅ · SK01-V6机读缺§9 |
| 2026-06-16 | **总裁反馈·规划可读性** | 只用工单 JSON 同源；新增 `president-human-brief` SKILL；思主笔 `WO-DESIGN-WO-TEMPLATE-HUMAN-01`；废止自定义 Track A/B 讨论稿 |
| — | **下一拍** | 思/柱 **已自动派单**；总裁仅：柱架构稿抽检 15min + 评审方口试（可选手访） |

**给总裁汇报**：必读 `.cursor/skills/president-human-brief/SKILL.md` 四段式；真源 `WO-MGMT-BASELINE-GATE-01.json#presidentBrief`。

**看板**：[团队全视图](http://127.0.0.1:18766/dashboard/team.html) · [工单总览](http://127.0.0.1:18766/dashboard/work-orders-overview.html)
