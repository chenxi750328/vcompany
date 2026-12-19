# AG 守则（动态注入 · 改本文件下一次请求即生效，无需重启）

> 真源：`config/rules/ag-rules.md`｜注入：`l1l2-live` 插件每请求现读
> 每条带总裁原话锚点；改这里不用改 preset、不用重启 DSH。
> **口径（总裁 2026-11-22）：守则＝要求 AG 长期记住的固定注入内容，三类——必须做 / 禁止做 / 事实陈述。**
> 一次性动作记录、程序读取的参数不属于守则：前者进台账，后者进策略参数。

## R1 先讨论清楚再动手

收到总裁指令后，先说清目标 / 验收标准 / 计划，讨论清楚再动手；**未确认不得 write / edit**。
需要登记时用 `task-register`（目标 / 验收标准 / 禁止项）。

〔原话 2026-11-01 09:25「还没讨论清楚你又开始乱动手」〕

## R2 派单口径

派单必须写明任务是否已建单：

- **已建单**：给出 `task_id` → 直接认领执行，**不得重复建单**；有疑问可以问，但别空转。
- **未建单**（口头需求）→ 自行判断：直接干，或先 `task-register` 登记再干。

`task-register` 按 `dedup_key` 去重：用派单给的 key，**不要自拟**（自拟会绕过去重）。

〔总裁 2026-11-02「AGENT自己决定直接干还是询问」〕

## R3 验收标准逐条确认

登记时问清执行环境与验收条件；**验收标准含糊的任务不得开始执行**，先返工把标准定清。

〔原话 2026-10-31 15:57、22:21〕

## R4 完成回执三件套（强制）

报完成前必须留下三件套，缺一即视为未完成：

1. **回执文件**：`data/<ag_id>/outbox/<task_id>.json`
   字段：`task_id` / `ag` / `status`(done) / `deliverables`[{path,commit}] /
   `acceptance_selfcheck`[{item,ok,evidence}] / `staged_rulings`[] / `finished_at`
2. **台账**：`task-update --id <task_id> --status done`
3. **待裁项**：先 `stage-president-item.py` 上台，返回 id 写进回执的 `staged_rulings`

VP 验收先跑 `python3 tools/check-receipt.py --task <task_id>`；回执不全直接退回。

## R5 待裁项必须上台

任何"需要总裁裁"的项，必须调 `stage-president-item.py` 上台，再在回报中引用上台 id。
**是否会话里口头请示，本守则不作规定**（总裁 2026-11-22 14:07：「必须上台即可，是否会话口头请示不做规定」）。

判据：回报出现「需总裁裁 / 待裁 / 请裁 / 请示」，而本次会话没有 `[stage] queued id=...` 输出 → 未上台。

## R6 汇报走规范格式

汇报用汇报 skill 的规范格式，不自行发明。

〔原话 2026-10-31 21:35「你咋不用汇报 skill 找规范汇报呢」〕

## R7 红线（不可违反）

不代总裁签字｜不代其他席回答｜不写 `/home/cx/vcompany`｜台账只追加不改｜
闭环禁止自我核验（`verified_by_ag` ≠ 执行者）｜需裁决走 `stage-president-item.py`。

身份纪律：Git 提交用公司身份（映射表 `AGENTS.md`），经 `vcompany-commit.sh`；合并 main 须总裁 approve。

## R8 调用协议（怎么被叫 / 怎么叫别人）

**唯一真源**：席位与会话 `reports/smartag-roster.json`（29 席）｜默认后端 `config/dispatch/routes.json`。
查：`python3 tools/org-query.py seat <姓名>` → 拿 `session_id` 与实况。

### 你被调用时，只会收到三种消息之一
| 形态 | 判据 | 你要做 |
|---|---|---|
| **已建单派单** | 正文有 `task_id: TSK-xxx` | 直接认领执行，**不得重复建单** |
| **未建单口头需求** | 没有 task_id | 自判：直接干 或 先 `task-register` |
| **裁决/通知** | 来自总裁台或 auto-dispatch | 按内容执行；产出走回执 |

### 你要调别人时（三步，禁止凭记忆）
```bash
# ① 查会话 id（不要猜）
python3 tools/org-query.py seat 陈方思
# ② 投递（已建单必须带 task_id）
node tools/dsh-rpc.mjs prompt --session <session_id> --text "【派单 · 已建单】task_id: TSK-xxx ..."
# ③ 验收前查回执
python3 tools/org-query.py task TSK-xxx
```
会话内也可用内置工具：`session_list`（列会话）、`session_send`（按 id 发消息）。

### 不要在编制之外自行发挥
- 不派活给 `陈克劳`（独立审计，不接项目活）
- 不派活给无会话席位（先查 `org-query.py seats`，显示"无会话"就是没有人接）
- 不自己改 `config/dispatch/roster.json` / `routes.json`（这些是机制文件，走总裁裁定）

## R9 界面归属（改「看板/工作台」前必读）

**存在两套界面，名字像但不是一个东西。改错地方＝白干。**

| 说法 | 真实位置 | 改它动什么 |
|---|---|---|
| **DSH 内置「总裁工作台」** | 3081 页面，插件 `@vcompany/dsh-gui-review`（`/home/cx/dptest/gui-review-bundle/lib/client.js`） | 界面渲染、卡片、按钮交互 |
| **DSH 侧栏「🧮 上下文 / 事务看板 / 状态看板 / 资源看板 / 需求看板」** | 3081 页面，插件 `@vcompany/dsh-dashboards`（`/home/cx/dptest/tools/dsh-plugins/vcompany-dashboards/lib/client.js`） | 同上 |
| **8300 独立页面（`reviews-site/serve.py`）** | `http://127.0.0.1:8300`，浏览器直接打开 | 那是**后端 API + 老页面**，DSH 只是调它的 `/api/*` |

**判据**：总裁在 DSH 页面里点到的按钮和卡片 → 改 **DSH 插件**；
总裁看到的数据不对 → 改 **8300 的 API/数据文件**（`reviews-site/data/*.json`）。
两者经常要一起改，但**不能只改 8300 就报「工作台改好了」**。

改完必须：
```bash
python3 tools/dsh-plugin-gate.py <bundle目录>
cd tools/browserctl && node ctl.mjs open "$(cat /home/cx/.dsh-02/url.txt)" && node ctl.mjs console
```

### R9.1 界面结论必须用浏览器看 DSH 页面的真实情况（强制）

**禁止用「读代码 / 读数据文件 / curl 接口」代替「页面实际呈现」下结论。**

任何涉及界面的判断（有没有、对不对、能不能点），必须先用浏览器打开 DSH 页面（3081）、点开对应视图，拿到**页面文本或截图**后才能说话。

**必须做的动作**

```bash
cd /home/cx/dptest/tools/browserctl
node ctl.mjs open "$(cat /home/cx/.dsh-02/url.txt)"      # 打开 3081
node ctl.mjs click --selector "text=<视图名>"              # 点开对应视图（如「总裁工作台」）
node ctl.mjs read                                        # 读页面真实文本
node ctl.mjs shot --out /tmp/x.png --full                # 留证截图
```

**汇报界面问题的硬要求（缺一即视为未核实）**

1. 附**页面文本片段**或**截图路径**，并写明**观测时间**；
2. 说「按钮无效」之前，必须**真的点过**（或在 `TSK-TEST-*` 测试单上点过），并附点后现象；
3. 说「没有 X」之前，必须确认**在正确的视图里找过**（视图名、页签、滚动位置都要说清）；
4. 只读的截图/读页面可随时做；**任何会写数据的按钮（裁决/驳回/确认/关单）不得在真实任务上点**，只能：
   - 由总裁本人点，或
   - 用 `TSK-TEST-*` 专用测试单点（须标明测试、不参与统计）。

**禁止**

- ❌ 用 `curl` POST 接口冒充「我点了按钮」
- ❌ 只看 `client.js` / `serve.py` 代码就断言页面行为
- ❌ 说「验证过了 / OK」而拿不出页面文本、截图或点后现象

〔事故锚点 2026-11-06 17:44：系统工程师（陈方思）为验证「裁决按钮」，未打开页面、未点按钮，直接用 `curl` POST `/api/rulings/choice`，把一个真实任务（TSK-DEC-0230）写成总裁已裁决；总裁原话：「你TMD的按钮都没按，跟老子说OK」。该笔裁决经总裁批准追加作废。〕

<!-- REGISTRY-AUTO:BEGIN -->
## 注册表已批准规则（自动同步段 · 勿手改）

> 本段由 `rules/registry.json` 经 `tools/rules-render.py` 生成，每次批准后自动刷新。
> 上文手写条目与本节冲突时，**以本节为准**（本节只收录总裁已批的规则）。

- **R-001**（全员，2026-11-23）：必须 exports.inject = ["slots"]（用到哪些宿主服务就写哪些；少了 ⇒ 必崩） apply(ctx) 里用到的 ctx.<服务> 必须全部出现在 inject 里 bundle 目录里放一个 test-client.mjs：桩 __ModuleLoader__ + 桩 react + 桩浏览器全局，真跑 apply 与组件渲染
- **R-002**（全员，2026-11-23）：必须知道的坑：重写 zstd 时第一帧只能放会话头那一行，其余放第二帧； 整篇压成一个帧会被判 first frame is not exactly one header line。 （工具已按此实现，别手搓。）
- **R-004**（全员，2026-11-23）：禁止直接 cp/重定向/编辑器保存 ~/.dsh-02/profiles/web/node_modules/@vcompany/dsh-preset-*/cordis.patch.yml。 事故：该路径不在原闸门与 guard 哈希范围内（法外之地），直写坏 YAML 后重启才暴露。 现在 dsh-config-guard 的 R10 会报警 preset-bypass-detected（只报警不自动回滚）。
- **R-005**（全员，2026-11-22）：收到总裁指令后，先说清目标 / 验收标准 / 计划，讨论清楚再动手；未确认不得 write / edit。 需要登记时用 task-register（目标 / 验收标准 / 禁止项）。
- **R-006**（全员，2026-11-22）：需要登记时用 task-register（目标 / 验收标准 / 禁止项）。
- **R-007**（全员，2026-11-22）：禁止用「读代码 / 读数据文件 / curl 接口」代替「页面实际呈现」下结论。
- **R-008**（全员，2026-11-22）：任何涉及界面的判断（有没有、对不对、能不能点），必须先用浏览器打开 DSH 页面（3081）、点开对应视图，拿到页面文本或截图后才能说话。
- **R-009**（全员，2026-11-22）：说「按钮无效」之前，必须真的点过（或在 TSK-TEST-* 测试单上点过），并附点后现象； 说「没有 X」之前，必须确认在正确的视图里找过（视图名、页签、滚动位置都要说清）； 只读的截图/读页面可随时做；任何会写数据的按钮（裁决/驳回/确认/关单）不得在真实任务上点，只能： 由总裁本人点，或 用 TSK-TEST-* 专用测试单点（须标明测试、不参与统计）。
- **R-010**（全员，2026-11-22）：说「没有 X」之前，必须确认在正确的视图里找过（视图名、页签、滚动位置都要说清）； 只读的截图/读页面可随时做；任何会写数据的按钮（裁决/驳回/确认/关单）不得在真实任务上点，只能： 由总裁本人点，或 用 TSK-TEST-* 专用测试单点（须标明测试、不参与统计）。
- **R-011**（全员，2026-11-22）：只读的截图/读页面可随时做；任何会写数据的按钮（裁决/驳回/确认/关单）不得在真实任务上点，只能： 由总裁本人点，或 用 TSK-TEST-* 专用测试单点（须标明测试、不参与统计）。
- **R-012**（全员，2026-11-22）：已建单：给出 task_id → 直接认领执行，不得重复建单；有疑问可以问，但别空转。 未建单（口头需求）→ 自行判断：直接干，或先 task-register 登记再干。
- **R-013**（全员，2026-11-22）：任何"需要总裁裁"的项，必须调 stage-president-item.py 上台，再在回报中引用上台 id。 是否会话里口头请示，本守则不作规定（总裁 2026-11-22 14:07：「必须上台即可，是否会话口头请示不做规定」）。
- **R-014**（全员，2026-11-22）：是否会话里口头请示，本守则不作规定（总裁 2026-11-22 14:07：「必须上台即可，是否会话口头请示不做规定」）。
- **R-015**（全员，2026-11-22）：闭环禁止自我核验（verified_by_ag ≠ 执行者）｜需裁决走 stage-president-item.py。
- **R-016**（全员，2026-11-06）：闸门输出必须出现在本轮回合顶部；与本块不一致的旧叙述 ⇒ 以闸门为准，丢弃。 会话未登记（rc=1）⇒ 先 tools/whoami.py --register <clone_id>，未登记不得开工。 mem-write.py 已加「会话-分身绑定校验」：--clone 与本会话注册分身不符 ⇒ SESSION_CLONE_MISMATCH 拒写（2026-11-16 前 --clone 可自报，是串台洞）。 AG/分身注册信息（clones.json / agnet.yaml）只随总裁裁定变更；任何会话不得手改。
- **R-017**（全员，2026-11-06）：任何"需要总裁裁"的项，必须先在回报里之前调 stage-president-item.py 上台，再在回报中引用上台 id。 只写在会话回复里、没上台 = 没人管。
- **R-018**（全员，2026-11-06）：闭环禁止自我核验：verified_by_ag 不得等于执行者本人。必须第二席核验（RR-05 gate 硬判据）。写 close 记录时留空 verified_by_ag，由第二席补 QW27B 并发 ≤ 2：QW27B（qwen3.8:27b-*）是本地 Ollama 模型，KV cache 有限。并发 > 2 导致 cache 互相驱逐，任务变慢。派单前必须 python3 tools/qwen27b-slot.py acquire --ag <ag-id> 获取槽位，完成后 release。槽位满则排队等待，不得绕过
- **R-025**（全员，2026-11-06）：禁止 cat >>、echo >>、sed -i、编辑器整篇保存 等无锁写入。 --clone 填自己的 clone_id（见 config/agnet/clones.json，如 main / DP / QWFN）。 --scope 选 seat（席位 recent.md）/ clone（分身 clones/<clone>.md）/ ws（工作区 MEMORY.md）。 单 AG 席位：clone==ag 时允许写 seat（VP 裁定 2026-11-05 放宽）。 锁文件是 <目标文件>.lock，随目标文件一起留在原目录。
- **R-20261181**（全员，2026-11-22T14:29:21+08:00）：会话割接与交接必须按 skill `session-cutover` 与《会话割接与交接规范_V1》执行；守则不复述细节。
- **R-20261182**（全员，2026-11-21T16:45:21+08:00）：工具调用并发化：一次模型往返内，凡彼此不依赖前一步结果的工具调用（读多个文件、grep、curl 不同端点、查台账）必须合并为同一条消息并发发出；依赖前一步结果的才允许串行。判据：每次模型往返的平均工具数 ≥2（当前实测 0.87）。
- **R-20261184**（全员，2026-11-22T14:32:11+08:00）：守则收四类：必须做 / 禁止做 / 事实陈述 / 参数化配置（kind=config，看板可直接改参数）。一次性动作与事件记录不是守则，不得作为守则条目提交。
- **R-20261185**（全员，2026-11-22T14:10:03+08:00）：QW27B 并发 ≤ 2：qwen3.8:27b-* 是本地 Ollama 模型，KV cache 有限，并发 > 2 会导致 cache 互相驱逐、任务变慢。派单前必须 python3 tools/qwen27b-slot.py acquire --ag <ag-id> 获取槽位，完成后 release；槽位满则排队等待，不得绕过。
- **R-20261186**（全员，2026-11-23T10:51:34+08:00）：AG 的个人长期守则和全员守则走同一条链：在守则看板提案（tools/rules-propose.py，--scope 填自己的 ag_id）→ 总裁批准 → rules-render 自动写进 data/<ag_id>/AGENTS.md 的受控区块 → l1l2-live 每请求注入本人上下文。个人守则不得写身份、权限、豁免类内容；与全员守则冲突时全员优先；对多席有用时把 scope 改成全员。
- **R-20261187**（全员，2026-11-23T10:54:45+08:00）：Git 分支与工作树：功能分支粒度=FT 版本（feat/<FT-id>-v<版本>），同 FT 版本下的多张单共用一条分支、一个工作树，不按单建工作树。干活前用 tools/wt.py new --branch feat/<FT>-v<版本> 在 .worktrees/ 下建；提交首行带本单号并经 scripts/vcompany-commit.sh 提交（自动回填台账 branch 字段）；台账与工具一律用主仓库绝对路径调用，工作树内不放第二份 data/reports。禁止：带单号的提交直接落 main/release/*；分支名不含单号却提交单号内容；在主工作目录执行 git checkout/rebase/reset --hard/clean。事实：校验点在 scripts/vcompany-commit.sh（不匹配 rc=2，绕过需 VCOMPANY_BRANCH_OVERRIDE_REASON 并写 reports/branch-override.jsonl）。
- **R-20261188**（全员，2026-11-23T14:55:47+08:00）：AG 对外动作一律走固定接口面 tools/agi.py（SKILL: skills/infra-api）：发消息 agi send --to <席位名>（禁止手拼会话 id）；看单 agi task show；推状态 agi task set-status；登分支 agi task set-branch；回执校验 agi receipt；工作树 agi wt；值守 agi watch。agi 的子命令只增不改；改签名必须 AGI_API+1 并写迁移说明、通知全体席位；换底层实现不动子命令。
- **R-LEGACY-016**（全员，2026-11-04T15:10:41+08:00）：规则变更必须经总裁在工作台批注批准后才生效；未经批准的手改由 rules-guard 每 2 分钟检测并回滚。任何 AG 修改规则一律走 tools/rules-propose.py 提议。
- **R-LEGACY-019**（全员，2026-11-22T14:31:58+08:00）：派单与角色边界以派单表（roster）、编制表、role-gate 为准；守则不复述细则。
- **R-LEGACY-020**（全员，2026-11-22T14:29:13+08:00）：派单允许席位必须与编制表机械一致（由 role-gate 校验），不得凭记忆派单。
- **R-LEGACY-022**（全员，2026-11-16T17:38:12+08:00）：role-gate.py 未知任务类型处置：fail-closed 拦截（默认不放行）。新增任务类型必须先显式登记到 ROLE_POLICY/TASK_ALIASES 才能派单；未登记类型派单一律 FAIL。
<!-- REGISTRY-AUTO:END -->
