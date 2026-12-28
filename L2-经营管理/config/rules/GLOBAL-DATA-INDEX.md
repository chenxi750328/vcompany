# GLOBAL DATA INDEX（COG 内核态数据清单）

> 真源：本文件。COG 全局层（kernel scope）的物理清单。
> 预算：单条 ≤1024 tokens，总量 ≤2048 tokens（R-COG-07 上限 8192 的 25%）。
> 写入权限：仅总裁 / 架构席可改；其他席位只读。
> 状态：V1（2026-11-03），待总裁确认。`verified_by_ag` 留空（红线 8，不自签 PASS）。

**本清单是 manifest，不是注入正文。** 5 个真源正文合计约 **8387 tok**，远超 kernel 2048 预算，
因此 kernel 只存「ID + 摘要 + 真源指针」，正文按 id 从真源回读（架构席 `arch-data-classification.md:172`
「kernel 引用 id + version，不复制正文」）。下表「大小估算」分两栏：**正文**（真源实际体积）/ **摘要**（进 kernel 的体积）。

## 1. 数据清单

| ID | 数据 | 真源文件（行） | 核心内容（摘要） | 大小估算（正文 / kernel 摘要） | 写入权限 |
|----|------|----------------|-----------------|--------------------------------|----------|
| G-01 | 红线 | `AGENTS.md:149-159`（9 条）＋`$DSH_HOME/AGENTS.md` 各节禁令 | 不自签/不写 verification/不手写 PASS；建单质检校验须独立 AG；架构=架构师、需求=系统工程师；陈克劳独立审计不派项目活；不写 `/home/cx/vcompany`；台账只追加不改；闭环禁自我核验（`verified_by_ag`≠执行者）；QW27B 并发≤2 | ~209 tok / ~120 tok | 总裁 |
| G-02 | 总裁裁决上台纪律 | `docs/02-org/总裁裁决上台纪律_V1.md`（1-104）＋`AGENTS.md:41-97`＋`config/rules/ag-rules.md` R5＋`reports/president-approval-triggers.json` | 需总裁裁→立即 `stage-president-item.py`；6 类触发（HIGH_SEV_ANNOTATION_OPEN / CCB_UNRULED / AUDIT_REJECTED_NEEDS_RERULE / GATE_SIGNOFF_GAP / BUDGET_COST_CHANGE / INDEPENDENT_REVIEW_ASSIGN）；唯一入口；`[stage] queued id=...` 才算成功；禁口头请示/替裁/代答 | ~1149+503 tok / ~200 tok | 总裁 |
| G-03 | 编制 / 席位 | `reports/smartag-roster.json`（29 席，机器真源）＋`AGENTS.md:129-148`＋`config/dispatch/roster.json` | 席位→会话映射（29 席）；派单前 3 问（哪个席/是不是那席/有会话吗）；无会话席位不派；不自行改 `roster.json`/`routes.json`（机制文件走总裁裁定） | ~189 tok（表）/ ~120 tok | 总裁 |
| G-04 | 预算 / 容量常量 | `reports/cog-context/arch-data-classification.md:101`＋`docs/cog/C5-键清单_V1.md:30`＋`config/cognition.json:3` | 注入基线 4096 / 硬顶 8192（R-COG-07 冻结档）；kernel ≤2048、单条 global ≤1024、task_brief ≤1024；三段+召回 4096 ≤7168，留 1024 余量；超限 `KERNEL_FULL` 拒写不静默降级 | ~120 tok / ~80 tok | 总裁 |
| G-05 | IPD 流程与编制约束 | `AGENTS.md:99-127`（阶段→主责表）＋`reports/规范看板_V1.md` P-03/R-04/R-11 | 「流程与编制=不变量」；阶段→主责席（TR1 需求=系统工程师、架构=架构师；TR3 开发=开发席、测试=测试席；建单派发=编排器；关单=VP）；VP 不写架构/需求/代码/测试；gate 按角色校验 | ~242 tok / ~150 tok | 总裁 |
| G-06 | AG 通用规则 R1-R9 | `config/rules/ag-rules.md:1-108` | R1 先讨论后动手（未确认不得 write/edit）；R2 派单须写明是否已建单；R3 验收标准逐条确认；R4 完成回执三件套（回执 JSON+台账+上台）；R5 待裁上台；R6 汇报走规范格式；R7 红线与身份纪律；R8 调用协议（先查 roster 再投递）；R9 界面归属（DSH 插件 vs 8300） | ~1273 tok / ~160 tok | 总裁（VP 可提议） |
| G-07 | 动态触发规则 | `reports/live-rules.json`（4 条，`_version: 2`，2026-10-25） | RUL-STAGE-MANDATORY（出现「需你裁/请批准」而未上台=违规，立即补调）；RUL-FIXED-FORMAT（嵌 `[DSH_PENDING_RULING]{json}` 标记）；RUL-NO-CHAT-WAIT（会话等回复未上台=机制失效）；RUL-DEMO-DYNAMIC（动态注入演示项） | ~385 tok / ~90 tok | 总裁 |
| G-08 | DSH 进程与配置纪律 | `$DSH_HOME/AGENTS.md` 第二~五节＋`reports/规范看板_V1.md` R-07/R-08/R-19、B-01/B-02/B-19 | 禁自重启 DSH（唯一姿势 `systemctl --user restart`）；3081 只归 `dsh-02-web.service`，野实例被 guard R4 清掉；改配置必走 `dsh-config-apply.sh`（3099 探活+回滚），绕过=自动回滚；验收看 NRestarts/url.txt/前端自检非 curl；前端 bundle 必过 `dsh-plugin-gate` C1-C6 且浏览器验收 | ~600 tok / ~180 tok | 总裁 |
| G-09 | 工作目录纪律 | `AGENTS.md:170-173`＋`$DSH_HOME/AGENTS.md` 工作目录纪律 | 禁在 `/home/cx/dptest` 执行 `git checkout`/`rebase`/`reset --hard`/`clean`；改用 `git worktree add /tmp/wt-<名>`；主目录只做读写+add/commit；运行期配置放 `~/.config` 不入仓 | ~119 tok / ~60 tok | 总裁 |
| G-10 | COG 记忆纪律 | `AGENTS.md:3-39`＋`reports/规范看板_V1.md` R-01/R-02/P-08＋`tools/mem-write.py` | 每轮始读 `data/<ag_id>/memory/recent.md`、每轮末写（任务/进度/决策/卡点），新决策在上、追加不覆盖；跨 AG 结论→`reports/claims.jsonl`；写入必走 `mem-write.py`（flock+原子替换），禁 `cat >>`/`sed -i`/整篇保存；私有态只落 recent.md | ~441 tok / ~110 tok | 总裁 |
| G-11 | 规范看板全量索引 | `reports/规范看板_V1.md`＋机器真源 `reviews-site/data/norms-board.json` | 24 规则（R-01~R-24）+ 10 流程（P-01~P-10）+ 21 禁令（B-01~B-21）；状态口径 enforced/monitored/discipline/**pending-impl**；机器版为冲突时仲裁真源。kernel 只存「指针+条数+状态分布」，逐条按需回读 | ~3211 tok / ~60 tok | 总裁（VP 可提议） |

## 2. 预算分配

| 项 | 上限 | 实测/填列 |
|----|------|-----------|
| kernel 总量 | ≤2048 tok | 11 条摘要合计约 **1330 tok**（余量 ~718） |
| 单条 global | ≤1024 tok | 最大条 G-02 约 200 tok |
| task_brief | ≤1024 tok | 架构席 `arch-data-classification.md:101` |
| 召回注入 | ≤4096 tok | `config/cognition.json:3` `injectBudgetTokens=4096` |
| 合计 | ≤7168 tok | 2048+1024+4096＝7168 ≤ R-COG-07 的 8192（余 1024） |

- 真源正文合计约 8387 tok（ag-rules 1273 / live-rules 385 / 规范看板 3211 / AGENTS 2369 / 上台纪律 1149），
  **不得整篇进 kernel**；超限一律 `KERNEL_FULL` 拒绝写入，不静默丢弃红线（G-01 永不降级）。
- 估算口径：CJK 按 ~0.7 tok/字、非 CJK 按 ~0.28 tok/字符折算（与 Port 8 估算器同量级，非精确计费）。

## 3. 优先级（context 紧张时保留顺序）

| 序 | 保留项 | 处置 |
|----|--------|------|
| 1 | G-01 红线 | **永不淘汰**（`locked=true`） |
| 2 | G-02 总裁决策 / 上台纪律 | **永不淘汰** |
| 3 | G-03 编制/席位、G-04 预算常量 | **永不淘汰**（G-04 决定注入行为，不可摘） |
| 4 | G-05 IPD 约束、G-06 R1-R9、G-07 动态规则、G-08 DSH 纪律、G-09 工作目录、G-10 记忆纪律 | 可摘要化（保留「条目+指向行号」，正文回读真源） |
| 5 | G-11 规范看板索引 | 引用式，可淘汰（任务结束后按需回读真源） |

- 淘汰 ≠ 删除：只从注入中摘出，Index 内保留（`stale` 状态，R-COG-09 同构）。
- 冲突时以「序小者」为准；G-01 与 G-06/R7 有重叠，**注入时去重**（重叠部分只计一次预算）。

## 4. 变更纪律

- 改本清单 = 改全局数据 = **必须总裁批**；架构席可提交修订案，VP 可提议，均不得自行生效。
- 新增全局数据 = 必须走 `tools/stage-president-item.py` 上台（命中「新条目=改清单」即视同需裁）；上台 id 记入本条变更行。
- 删除全局数据 = **禁止**；只能 tombstone（`state=stale`，R-COG-09），正文留档可回查。
- 新增条目须同时满足：`authority ∈ {redline, president_decision, roster, project_const, policy}` 或 `reuse_tasks≥2`；
  `task_id=null`；`size≤1024`；否则只能落 `kernel_candidate`（架构席 `arch-data-classification.md:53-66`）。
- kernel 写入 = append-only；不得由任务线程写 kernel；跨 scope 读禁止。

## 5. 核对发现（只陈述，不自裁）

整理时比对 5 个真源，发现以下不一致，**未改任何现有文件**，列此待总裁/VP 处置：

1. **红线条数：任务书说「8 条」，`AGENTS.md:149-159` 实为 9 条**（第 9 条 QW27B 并发≤2）。本清单按 **9 条**记。
2. **`reports/规范看板_V1.md:36` 标题写「流程（9 条）」，表体实为 P-01~P-10 共 10 条**（`norms-board.json` 亦为 10）。标题与表体不一致。
3. **`reports/规范看板_V1.md:40` P-01 行串行**：行尾多出 `| WO 真源+关单双判据硬拦 | 所有缺陷/需求单…` 一段，疑为合并时残留的错行。
4. **`reports/规范看板_V1.md:81` Markdown 破损**：`****落地状态分布**：` 四星号，渲染异常。
5. **`reports/live-rules.json` 的 `RUL-DEMO-DYNAMIC` 为「动态注入演示」项**，要求 AG 回「动态规则已注入，立即生效」——疑为演示残留，是否保留为全局数据待定。
6. **G-02 与 G-06/R5、G-01 与 G-06/R7 内容重叠**：三处各写一份红线/上台纪律，注入时会重复占预算，建议下版收敛为「G-02/G-01 持有正文，R5/R7 只留指针」。
7. **`config/cognition.json` 尚无 `ports` 键**：架构席 §5 规划的 P9 ScopeRouter / P10 ContextSwitcher 未落地，kernel/task 分级目前只有文档口径、无配置入口（`config/cognition.json:1-20` 仅 11 键）。
