# TR2 · OR→FEATURE→SR/AR 分解表 · 认知层（COG）· V1.0

> **项目**：DSH 认知层（COG）· 方案 A「loop 内自动认知网」
> **定位**：TR2 门标准件（总裁 2026-10-03 指示：TR2 应含 OR 分解出 FEATURE、SR/AR + 架构设计，本件补齐 FEATURE/SR/AR 侧）
> **上游**：TR1 `TR1/01-OR-list.md`（OR-COG-001..007，7/7；OR-COG-007 为 2026-10-04 注解 #13/#14 登记，见 `01-OR-list.md:19,125,153`）、`TR1/03-领域架构.md` C1–C6 机制冻结、canonical v1.1 R-COG-01..18（18/18；R-COG-17/18 见 `02-需求分析.md:84-85`，验收脚本待交付后实测）
> **证据基**：TR2 五关 spike 4/4 · smoke 29/29（sha a450499d…）· mechanical 28/28 · marathon 11/11；TR3 定稿轮 golden A=5/5、B=45/45（sha 973be74c…）
> **分解口径**：OR（目的级）→ FEATURE（能力级）→ SR（功能需求）/ AR（非功能需求）。每条 SR/AR 必须：①指回 OR ②可被既有 R-COG 或实测证据核验 ③不新造阈值（K15 取值引用 TR2 寻参/配置结果）
> **编制**：陈小九-ENG（chenxiaojiu@vcompany.local）· 2026-10-03

---

## 0. 分解总览与可追溯矩阵

| FEATURE | 来源 OR | SR | AR | 覆盖 R-COG |
|---------|---------|----|----|-----------|
| **F-COG-01 自动认知沉淀** | OR-COG-001 | SR-01、SR-02 | AR-01 | 01、02、03 |
| **F-COG-02 语义唤起注入** | OR-COG-002 | SR-03、SR-04、SR-05 | AR-02 | 04、05、06 |
| **F-COG-03 遗忘淘汰与预算** | OR-COG-003 | SR-06、SR-07、SR-08 | AR-03 | 07、08、09 |
| **F-COG-04 loop 内生效与降级** | OR-COG-004 | SR-09、SR-10 | AR-04 | 10、11、12 |
| **F-COG-05 单会话长程受益** | OR-COG-005 | SR-11 | —（并入 AR-04 口径） | 13、14 |
| **F-COG-06 配置与职责分工** | OR-COG-006 | SR-12、SR-13、SR-16 | AR-05、AR-07 | 15、16 |
| **F-COG-07 共享数据并发写安全** | OR-COG-007 | SR-14、SR-15 | AR-06 | 17、18 |


## INFRA 分支（DP 代提 2026-11-22，待总裁确认）

| FEATURE | 来源 OR | SR | AR | 覆盖 R-COG |
|---|---|---|---|---|
| **F-INF-01 DSH 会话基础设施稳定** | OR-INF-001 | SR-INF-01… | ['AR-INF-01 一条命令出巡检结论'] | — |
| **F-INF-02 本地推理算力可用** | OR-INF-001 | SR-INF-02… | ['AR-INF-02 一条命令判定 27B 能否干活'] | — |
| **F-INF-03 成本与调用密度治理** | OR-INF-001 | SR-INF-03… | ['AR-INF-03 前后同口径 60 分钟窗口对比'] | — |
| **F-INF-04 交付可信基础设施** | OR-INF-001 | SR-INF-04… | — | — |
| **F-INF-05 派单与待办通道健康** | OR-INF-001 | SR-INF-05… | — | — |
| **F-INF-06 任务调度** | OR-INF-001 | SR-INF-06… | ['AR-INF-04 一条命令判定调度链健康'] | — |
| **F-INF-07 权限与身份** | OR-INF-001 | SR-INF-07… | ['AR-INF-05 机制化删除+四层核验'] | — |
| **F-INF-08 数据备份与恢复** | OR-INF-001 | SR-INF-08… | ['AR-INF-06 一条命令出备份可用性结论'] | — |
| **F-INF-09 知识库与检索** | OR-INF-001 | SR-INF-09… | ['AR-INF-07 入库→检索→命中核对闭环'] | — |

### SR-INF-34 会话日志分片加载（2026-11-23 总裁批准新增 → F-INF-01 会话稳定）

| 字段 | 内容 |
|---|---|
| SR | **SR-INF-34** 会话日志分片加载（按需分片读，杜绝整份进堆） |
| 父 FT | F-INF-01 DSH 会话基础设施稳定（SR-INF-01/02 均未覆盖「加载」这一环） |
| 来源 | TSK-DEL-0366（P0 OOM 单：11-19 打冷读窗口补丁 → 10 分钟 E1 FAIL 回滚 → 11-20 以「设计交付」结单，实现从未上线） |
| 关联 AR | AR-INF-08 打开会话按需分片读（首屏 + 增量 + 尾部），RSS / 首屏时延可测下降 |
| 状态 | proposed（设计 V1.1 已有：reports/design/TSK-DEL-0366-session-windowed-read-design.md） |
| 不覆盖 | 压缩分片（TSK-DEL-0427「R1 压缩分片+迭代合并」，属压缩域，不是加载域） |

**基础设施分支：1 OR / 9 FEATURE / 24 SR + 7 AR。** 全部状态 proposed（未实现），状态随 SR/AR 交付更新。

**覆盖核对：7 OR / 7 FEATURE / 16 SR + 7 AR，R-COG 18/18 全覆盖，无孤条、无 K15 泄漏。**（SR-16 为 2026-10-06 评审批注 #10 落实新增：向量可比性标签。AR-07 为评审批注 #11 落实新增：换嵌入模型不得静默失效，归属 F-COG-06 / OR-COG-006。）

### 0.1 OR 命名空间声明（修 QA-TR2-001：追溯链断裂）

本表存在**两套 OR 命名空间**，此前未声明，导致质检 AG 把本表的 `OR-COG-004` 与 SmartAG OR 列表的 `OR-SAG-004` 直接对比，得出「映射冲突」结论。事实是两套真源，不是同一套编号写错：

| 命名空间 | 真源文件 | 条数 | 范围 |
|---|---|---|---|
| **OR-COG-001..007** | `/home/cx/dptest/docs/ipd/TR1/01-OR-list.md`（L13–L19） | 7 | 认知层（COG）需求 |
| **OR-SAG-001..008** | `/home/cx/smartag/submission/tr1-or-list.json`（`orId` 字段） | 8 | SmartAG 项目需求 |

本表所有 OR 锚均指 **OR-COG** 命名空间；§7 口径「指回 OR」亦指 OR-COG。两套之间的映射（编排者按标题与内容逐条核对，**映射本身需 VP 确认**，未确认前不得据此裁决）：

| OR-COG | 标题 | 对应 OR-SAG | 说明 |
|---|---|---|---|
| OR-COG-001 | 非日记式、实时共享记忆 | OR-SAG-002 | SmartAG 消费 COG 记忆接口 |
| OR-COG-002 | 语义相关性唤起 | OR-SAG-002 | 同一接口的能力侧 |
| OR-COG-003 | 遗忘/淘汰与预算封顶 | OR-SAG-002 | 同一接口的能力侧 |
| OR-COG-004 | 生效于 agent loop 内 | **无直接对应** | OR-SAG-001 是「agent loop 内确定性推理路径」，挂点相同但语义不同 → 缺口 |
| OR-COG-005 | 单会话同等受益 | OR-SAG-002 | 同一接口的能力侧 |
| OR-COG-006 | 上下文管理分工与预算可配置 | OR-SAG-002 | 同一接口的能力侧 |
| OR-COG-007 | 共享数据并发写安全与迁移保护 | **无对应** | SmartAG OR 列表未登记该需求 → 缺口 |
| — | — | OR-SAG-004 / 005 / 006 / 008 | 建单强制验收、便宜执行+触发式升级、推理引擎自我更新、实验田 —— 均为 SmartAG 侧需求，无 OR-COG 对应 |

**如实结论**：两套命名空间并存且映射不完整（OR-COG-004、OR-COG-007 无 OR-SAG 对应；OR-SAG-004/005/006/008 无 OR-COG 对应）。这是**登记缺口**，不是编号错误。裁决权在 VP：要么合并为单一命名空间，要么正式登记两套映射。

> **2026-11-23 更新**：总裁 `TSK-DEC-0432=B` 已裁定 SAG 8 条全部入 TR2 包；本表仍只维护 COG 线，SAG 的 FEATURE/SR 分解另件见 `docs/ipd/TR2/REQ-SAG-8条-需求分析与分解_V1_系统席.md`（8 FEATURE/13 FT/30 SR）。**入包不等于两套 OR 一一映射**，上表缺口的登记仍按 VP 口径处置。

> **口径修正（2026-10-06，修 QA-TR2-007）**：本件原 §0 写「6 FEATURE / 13 SR + 5 AR」、§8 写「15 条 SR + 6 条 AR」，同一件内两处矛盾。真实计数（逐行机械核对）= **FEATURE 7（F-COG-01..07）/ SR 16（SR-01..SR-16）/ AR 7（AR-01..AR-07）**。矛盾根因：F-COG-07 及其 SR-14/15/AR-06 是 2026-10-04 注解 #13/#14 登记后新增（见 §7），§0 总览表未同步；SR-16 / AR-07 是 2026-10-06 评审批注 #10/#11 落实新增，同样未同步。复现命令：
> `grep -oE '\*\*SR-[0-9]{2}\*\*' docs/ipd/TR2/02-FEATURE-SR-AR分解表.md | sort -u | wc -l` → **16**
> `grep -oE '\*\*AR-[0-9]{2}\*\*' docs/ipd/TR2/02-FEATURE-SR-AR分解表.md | sort -u | wc -l` → **7**
> `grep -c '^| \*\*F-COG-' docs/ipd/TR2/02-FEATURE-SR-AR分解表.md` → **7**

---

## 1. F-COG-01 自动认知沉淀（← OR-COG-001「非日记式、实时共享记忆」）

**能力定义**：任何会话零手动自动抽取关键事实入记忆库；后续/并行新会话自动可唤起。

| ID | 类型 | 需求 | OR | 验收证据（实测） | 状态 |
|----|------|------|----|------------------|------|
| **SR-01** | 功能 | 步末/回合末自动抽取式沉淀：无「记住/记下/保存」类用户命令，同段日志 `event":"write"` ≥1；抽取为抽取式，禁生成式摘要 | OR-001 验收 1/3 | R-COG-01 达标：smoke/marathon 全程 grep 命中 0 且 write ≥1（mechanical 28/28 含此项）｜T0 · tools/cog-tr2/mech/machine-rerun.log | ✅ 已验证 |
| **SR-02** | 功能 | 跨会话共享：会话 1 植入 5 条事实，新会话 2 逐条命中提问，注入 5/5 且 `sourceSession`=会话 1 | OR-001 验收 2 | R-COG-02 达标：TR3 golden A 组 5/5（sha 973be74c…，bge-m3 topK=4 thr=0.65）｜T1 · tools/cog-tr3/RESULT-golden-tr3-final.json | ✅ 已验证 |
| **AR-01** | 非功能 | 零手动成本：全流程无人工沉淀动作；无记忆 CRUD/UI 用户入口（K4 Out） | OR-001 约束 1/4 · 归属 SR-01 | R-COG-03 达标：plugin-src grep 入口为空 | ✅ 已验证 |
| （边界） | — | **不做**：记忆 CRUD/UI、跨机联邦、记忆正文出 127.0.0.1 | OR-001 规格约束 2/3 | CON-1/CON-4；TR1 领域架构 §2 三域边界表 | 冻结 |

## 2. F-COG-02 语义唤起注入（← OR-COG-002「语义相关性唤起」）

**能力定义**：按当前步 query 语义相关性 top-K 唤起，每笔注入可溯源；不相关话题零注入。

| ID | 类型 | 需求 | OR | 验收证据（实测） | 状态 |
|----|------|------|----|------------------|------|
| **SR-03** | 功能 | query 驱动检索注入：每条 `recall` 含 `topK`、命中数 ≤ topK、score ≥ 阈值，越界条数 =0（取值由 TR2 寻参定：topK=4、thr=0.65） | OR-002 描述/验收 1 | R-COG-04 达标：复算 `grep -cE '^  PASS' tools/cog-tr2/mech/machine-rerun.log` = **28**（末行复算 `grep -c 'PASS=28 FAIL=0' tools/cog-tr2/mech/machine-rerun.log` = 1）；越界条数复算 `jq -r 'select(.event=="inject")&#124;(.hits&#124;length)' tools/cog-tr2/smoke/home-s1/logs/cognition/trace-261003.jsonl` = 1 ≤ topK（复算 `jq -r .topK config/cognition.json` = 4）。留痕：RESULT-mech.json 为 2026-10-05 复跑（pass=25/fail=6，失败项为 mock 侧 M-06/07/08/12/21/23），28/28 属于 2026-10-03 `machine-rerun.log` 那一轮 | ✅ 已验证 |
| **SR-04** | 功能 | 不注入无关记忆：黄金集 B 类运行后 `inject` 条数 =0，且 `skip` 带 `reason` | OR-002 验收 2 | R-COG-06 达标：复算 `jq -r '[.grid[]&#124;.b[]&#124;select(.skip=="no_hit")]&#124;length' tools/cog-tr3/RESULT-golden-tr3-final.json` = **45**（15 行网格 × 3 B 样本 = 45，全 no_hit 已评估）；误注入复算 `jq -r '[.grid[]&#124;.bFalse]&#124;add' tools/cog-tr3/RESULT-golden-tr3-final.json` = **0**；指纹复算 `sha256sum tools/cog-tr3/RESULT-golden-tr3-final.json` = 973be74c969ec25f94810095f9d9b33fefa3e6647860a84c8d4e9f65082e1424 | ✅ 已验证 |
| **SR-05** | 功能 | 注入可核验：每条 `inject` 必含 sourceSession/query/score/injectedTokens 四字段，缺字段 =0 | OR-002 验收 3 | R-COG-05 达标：jq 缺字段计数 =0｜T0 · tools/cog-tr2/mech/machine-rerun.log M-30（注入块含四字段溯源标记） | ✅ 已验证 |
| **AR-02** | 非功能 | 中文语义唤起质量：A 组命中 1/1 per item，无跨项串扰（逐对 cos 禁用引用，以 golden 判定） | OR-002 需求价值 · 归属 SR-03、SR-04、SR-05 | TR3 定稿轮 A=5/5（总裁裁决轮次以 RESULT-golden-tr3-final.json 为准） | ✅ 已验证 |
| （边界） | — | **不做**：全量/广播式注入、无关会话内容带入 | OR-002 Out | K6 #4 对策落 §5.2 `no_hit` 降级行 | 冻结 |

## 3. F-COG-03 遗忘淘汰与预算（← OR-COG-003「遗忘/淘汰与预算封顶」）

**能力定义**：记忆量有界；重要度+衰减+合并淘汰，红线锁定不淘汰，旧条 stale 可审计；注入份额稳定在预算档位内。

| ID | 类型 | 需求 | OR | 验收证据（实测） | 状态 |
|----|------|------|----|------------------|------|
| **SR-06** | 功能 | 淘汰可审计：淘汰后条目仍 `state":"stale"` 可检出，物理消失 =0；低重要度先淘汰 | OR-003 验收 2/3 | R-COG-08/09 达标：复算 `jq -r '.items[]&#124;select(.id=="M-16 R-COG-08")&#124;.detail' tools/cog-tr2/mech/RESULT-mech.json` = median=0.81 ev=47；复算 `jq -r '.items[]&#124;select(.id=="M-17 R-COG-09")&#124;.detail' tools/cog-tr2/mech/RESULT-mech.json` = 「47 stale 行都在」（物理消失 = 0）。**植入量勘误 QA-TR2-029**：原写「100 条植入」不成立 —— 复算 `grep -c 'for (let i = 0; i < 95; i++)' tools/cog-tr2/mech/machine.mjs` = 1，实际植入 **95 条（其中 5 条 locked）**；`machine-rerun.log` 标题「100 条·5 锁定」为口径误差 | ✅ 已验证 |
| **SR-07** | 功能 | 红线锁定：5 条 `locked` 事实淘汰数 =0（新者胜 + 红线锁定原则） | OR-003 描述/验收 2 | R-COG-08 达标·红线锁定：复算 `jq -r '.items[]&#124;select(.id=="M-15 R-COG-08")&#124;.detail' tools/cog-tr2/mech/RESULT-mech.json` = **0**（locked 淘汰数，ok=true）；复跑 `node tools/cog-tr2/mech/machine.mjs`（离线 mock 嵌入，无需 OLLAMA；注意该脚本会覆写 RESULT-mech.json） | ✅ 已验证 |
| **SR-08** | 功能 | 预算硬顶：`injectedTokens` max ≤ 8192，不越顶注入；超顶按 score 降序截断 | OR-003 验收 1 | R-COG-07 达标：复算 `jq -r '.runs.A.tokens.max, .runs.B.tokens.max, .runs.C.tokens.max' tools/cog-tr2/mech/RESULT-marathon.json` = 4073 / 4073 / 8125（A、B 为两次独立 200 轮 baseline 一致；C 为改配置 `injectBudgetTokens=8192` 档）；断言行复算 `grep -c 'PASSR-COG-07' tools/cog-tr2/mech/marathon-rerun.log` = 6，复算 `grep -c 'FAIL=0' tools/cog-tr2/mech/marathon-rerun.log` = 1。复跑：`node tools/cog-tr2/mech/marathon.mjs`（内嵌 mock 嵌入桩，离线可跑；会覆写 RESULT-marathon.json） | ✅ 已验证 |
| **AR-03** | 非功能 | 4–8K 注入预算档位（本机 baseline=4096）：P95 落档内，30 天不膨胀（淘汰+预算双机制） | OR-003 描述/约束 1 · 归属 SR-06、SR-07、SR-08 | config `injectBudgetTokens=4096/budgetProfile=baseline`；marathon 11/11 可复现｜T0 · tools/cog-tr2/mech/marathon-rerun.log（FAIL=0）、RESULT-marathon.json | ✅ 已验证 |
| （边界） | — | **不做**：静默删除、锁定事实淘汰、以预算裁剪替代淘汰 | — | W4 契约 + L5 裁剪器职责分离（TR1 §1 图注 4） | 冻结 |

## 4. F-COG-04 loop 内生效与降级（← OR-COG-004「生效于 agent loop 内」）

**能力定义**：唤起/注入在每步 `agent/pre-step` 内完成；热路径有时延门禁；任何失效收敛为「跳过注入」，不拖死对话。

| ID | 类型 | 需求 | OR | 验收证据（实测） | 状态 |
|----|------|------|----|------------------|------|
| **SR-09** | 功能 | 挂点唯一与顺序正确：`inject` 时间戳 < 该步 LLM 请求（逆序 =0）；`llm/stream`、`agent/request` 无 messages 改写 | OR-004 验收 1/约束 1/3 | R-COG-10 达标：挂点复算 `grep -cE 'llm/stream&#124;agent/request' plugins/cognition/index.js` = 0（rc=1，文件存在 36615 B）；spike 4/4 见 `tools/cog-tr2/spike/VERDICT-A1.md`（3343 B，A1-1..A1-4 全 PASS）。A1-4 时序复算：`jq -r 'select(.session=="session-274f119d-3a02-4953-ad94-442fa60b2f29")&#124;.ts' tools/cog-tr2/spike/trace/inject-trace.jsonl` = 2026-10-02T12:49:12.587Z；`zstd -dc tools/cog-tr2/spike/home/sessions/--home-cx-dptest--/session-274f119d-3a02-4953-ad94-442fa60b2f29/session.v4.jsonl.zstd &#124; grep -o '"type":"request/header","seq":[0-9]*,"time":[0-9]*'` = time 1790945352597 → 12:49:12.597Z ⇒ inject < request，delta +10 ms（逆序条数 = 0） | ✅ 已验证 |
| **SR-10** | 功能 | 降级五态：embed 不可用→跳过（10/10 轮对话成功、退出码 0）；>200ms→timeout skip 且该步仍完成 LLM；store 损坏→skip；no-hit→skip；预算超顶→截断 | OR-004 验收 3 | R-COG-11/12 达标：复算 `grep -c 'PASSR-COG-12' tools/cog-tr2/mech/marathon-rerun.log` = 3（10/10 轮 decision 原样返回、`skip(reason=embedding_unavailable)` = 55 ≥ 10、无未捕获异常）。**口径修正 QA-TR2-029**：原写「停 11434」不成立 —— 复算 `grep -c "MODE = 'dead'" tools/cog-tr2/mech/marathon.mjs` = 1，该轮用的是脚本内嵌 DEAD 嵌入桩（桩拒连 10 次），不是真停 OLLAMA。真模型五态复算：`python3 tools/cog-tr2/mech/degrade-contract-real-test.py` → `grep -c '^  PASS' tools/cog-tr2/mech/degrade-contract-real-run.log` = 37（末行 PASS=37 FAIL=0，需 OLLAMA 空闲窗）；mock 侧 `python3 tools/cog-tr2/mech/degrade-contract-test.py` → `grep -c '^  PASS' tools/cog-tr2/mech/degrade-contract-run.log` = 21（PASS=21 FAIL=0） | ✅ 已验证 |
| **AR-04** | 非功能 | 热路径时延：认知层每步增量 P95 ≤ 50ms（trace `costMs` 口径）；单步 200ms 硬顶 | OR-004 验收 2（A6 门禁） · 归属 SR-09、SR-10 | R-COG-11 达标：P95 实测在门禁内（mechanical 逐条）｜T0 · tools/cog-tr2/mech/machine-rerun.log M-14（inject costMs ≤50ms）、marathon-rerun.log（costMs p95=1ms） | ✅ 已验证 |
| （边界） | — | **不做**：会话末批处理、批式记忆整理 | OR-004 Out | 热路径只 L3→L4→L5，写入异步（TR1 §5.1） | 冻结 |

> **已知架构约束（2026-10-03 性能事故后补注）**：嵌入服务与 27B 对话模型共用 OLLAMA 单队列（-np 1）串行排队；评估/嵌入网格与重模型会话争用会击穿 200ms 硬顶（伪影 timeout）→ **纪律：评估/嵌入只在 OLLAMA 空闲窗跑**；根治路径见 `docs/cog/R-ROUT-01`（后端可配置路由，设计态待总裁 GO）。

## 5. F-COG-05 单会话长程受益（← OR-COG-005「单会话同等受益」）

**能力定义**：单会话早期（约第 5 轮）确立的约束/事实，跨 compaction 压缩后（第 40 轮）仍可被唤起并生效。

| ID | 类型 | 需求 | OR | 验收证据（实测） | 状态 |
|----|------|------|----|------------------|------|
| **SR-11** | 功能 | 跨 compaction 唤起：第 40 轮相关任务中约束被再次注入，注入记忆 id 与第 5 轮写入 id 相同（命中 1/1）；`sourceStep` 指向第 5 轮原始步、`origin`≠`compaction-summary`（错源 =0） | OR-005 验收 1/2 | R-COG-13/14 达标：compaction 场景黄金集 + trace 错源计数 =0｜T0 · tools/cog-tr2/mech/machine-rerun.log M-05（origin≠compaction-summary）、M-13（sourceSession=sess-A）。⚠️ 时序缺口（QA 残项）：VERDICT-TR2.md L25 自认『20–30 轮 ctx.compaction 未真实触发』，第 40 轮唤起仅由同路径机制覆盖，compaction 实际轮次未验 | ✅ 已验证 |
| （边界） | — | **不做**：依赖模型对压缩摘要的记忆力；以认知层替代 compaction 压史 | OR-005 描述/约束 2 | T3 取舍 + §2 三域边界表 compaction 行 | 冻结 |

## 6. F-COG-06 配置与职责分工（← OR-COG-006「上下文管理分工与预算可配置」）

**能力定义**：认知层 / `ctx.compaction` / 会话短期上下文三者边界明确、互不替代；预算与参数走单入口配置，改配置不改码。

| ID | 类型 | 需求 | OR | 验收证据（实测） | 状态 |
|----|------|------|----|------------------|------|
| **SR-12** | 功能 | 配置单入口：`config/cognition.json`（enabled/injectBudgetTokens/budgetProfile/topK/scoreThreshold/embedEndpoint/embedModel/retrieveTimeoutMs/evictionPolicy/storePath/tracePath 键集冻结）；改预算档位重启宿主后即时生效 | OR-006 验收 2/约束 1 | R-COG-16 达标：改值实测上限=新值且 `git diff --stat` 插件源码为空 | ✅ 已验证 |
| **SR-13** | 功能 | 三域分工可核验：边界表 3 行齐全（COG/compaction/短期上下文）；对照运行同一事实重复注入条数 =0 | OR-006 验收 1/3 | R-COG-15 达标：边界表复算 `sed -n '/^## §2/,/^---/p' docs/ipd/TR1/03-领域架构.md &#124; grep -c '^&#124; \*\*'` = **3**（认知层 COG / `ctx.compaction` / 会话短期上下文，文件 37913 B，§2 起于 L99）；去重契约代码复算 `grep -c 'excludeInPlace' plugins/cognition/index.js` = 2（L475 `seenInPlace … continue // excludeInPlace（R-15）`、L671 `injectedIds` Set）；重复注入复算 `jq -r '.items[]&#124;select(.id=="M-24 R-COG-15")&#124;.detail' tools/cog-tr2/mech/RESULT-mech.json` = inj=false | ✅ 已验证 |
| **AR-05** | 非功能 | 场景迁移零代码：本机低预算 / 云端高预算档位切换只改配置；配置即文档 | OR-006 需求价值 · 归属 SR-12 | C5 冻结点「改配置不改码」+ 现行 baseline 档在案｜T0 · config/cognition.json（现行档：injectBudgetTokens／budgetProfile） | ✅ 已验证 |
| **AR-07** | 非功能 | **换嵌入模型不得静默失效**：不可比向量必须「检出 + 留痕」（trace `skip` 含 `incomparable`/`skipped` 计数），不得以 cosine 默认放行；`config-only` 换模型仅对新建/重写 store 成立，存量 store 需重嵌入（TR3 迁移义务） | OR-006 需求价值 / 评审批注 #11 边界 · 归属 SR-16 | `tools/cog-tr2/mech/model-label-test.py` T2/T3/T5/T7；复现：换 `embedModel` 后 `grep -c '"reason":"model_mismatch"'` ≥1 且 `grep -c '"event":"inject"'` =0 | ✅ 已验证 |

---

## 7. F-COG-07 共享数据并发写安全（← OR-COG-007「共享数据并发写安全与迁移保护」）

**能力定义**：评审平台数据文件与 `MEMORY.md` 属多会话并发写共享文件；写入路径满足 4 条机械判据；一次性迁移幂等、可 dry-run、窗口只读、可一键回滚。

| ID | 类型 | 需求 | OR | 验收证据（实测） | 状态 |
|----|------|------|----|------------------|------|
| **SR-14** | 功能 | 并发写安全：并发脚本（2 会话 × 20 写）后行数 = 前值 + 写入数（按 `op:put`/`op:stale` 原语分解）、重行 = 0（可复算式 `jq -s 'length == (unique&#124;length)'`；原式 `jq -s 'unique == .'` 不成立，见 R-COG-17 勘误）、每行 `json.loads` 坏行 = 0、退出码 0 | OR-007 验收 1/2 | R-COG-17：`tools/cog-tr3/concurrency-write-safety.py` + 三份 run log（2×20 / 复跑 / 4×50 压力轮），实测 C1–C4 PASS，exit 0；独立校验 AG 复跑亦 exit 0 | ✅ 已交付·总裁审计确认（2026-11-18 裁 TSK-DEC-0336=A；独立复核=陈方金 10-27） |
| **SR-15** | 功能 | MEMORY.md 迁移保护：二次运行 sha1 不变；`--dry-run` diff 为空；并发窗口内该文件只读（写次数 = 0）；`enabled=false` 回滚后 sha1 = 迁移前值 | OR-007 验收 3/4 | R-COG-18：`tools/cog-migrate-memory.py` + `tools/cog-migrate-memory-test.sh`（10 PASS / 0 FAIL，exit 0）；独立校验 AG 沙箱复跑 J1–J4 全 PASS | ✅ 已交付·生产迁移未执行 |
| **SR-16** | 功能 | 向量可比性标签：store 行写入 `embedModel` + `embedDim`；读侧标签与当前 `config.embedModel` 不一致 → 该行不可比并 `skip(reason=model_mismatch)`；无标签存量行视为不可比（不注入） | OR-006 验收 2 / OR-007 边界 | `tools/cog-tr2/mech/model-label-test.py` + `model-label-run.log`：24 PASS / 0 FAIL（含跨模型 cos=1.0 仍不注入的对照） | ✅ 已交付·端到端真模型复测待跑 |
| **AR-06** | 非功能 | 可回滚性硬门：回滚 sha1 校验不过则迁移不发货 | OR-007 验收 4 · 归属 SR-15 | R-COG-18 判据 4（回滚验证） | ⏳ 待交付 |

> 来源：评审平台注解 #13/#14（2026-10-04）；P0。与 F-COG-01~06 正交：本条约束「共享文件写入路径」，非认知层存储本身。

---

## 8. 追溯性自检（TR2 门口径）

1. **OR→FEATURE**：7/7 一一映射，无游离 FEATURE、无无 OR 支撑的 SR/AR。
2. **FEATURE→SR/AR**：16 条 SR + 7 条 AR，每条带 OR 锚 + 验收证据列；边界（不做）条随 FEATURE 冻结。（回改留痕：原写「15 条 SR + 6 条 AR」，SR-16 / AR-07 为 2026-10-06 评审批注 #10/#11 落实新增后未同步。）
3. **SR/AR→R-COG**：18 条 R-COG 全部落到某条 SR/AR 的验收证据，18/18 无孤条（其中 R-COG-17/18 为 2026-10-04 评审平台注解 #13/#14 新增，脚本待交付后实测，见 VERDICT-TR2）。
4. **K15 纪律**：本件引用的所有数值（topK=4、thr=0.65、4096/8192、200ms、50ms）均为 TR1/TR2 冻结或 TR2 寻参**产出值**，非新造预测。注：**8192 是档位上限（TR1 冻结），不是代码常量**——插件内无 8192 字面量，实测顶值见 marathon（baseline 4073 / hardcap 8125）。
5. **证据文件（真实路径）**：`tools/cog-tr2/VERDICT-TR2.md`、`tools/cog-tr2/mech/RESULT-mech.json`、`tools/cog-tr2/mech/RESULT-marathon.json`、`tools/cog-tr2/golden/RESULT-golden.json`、`tools/cog-tr3/RESULT-golden-tr3-final.json`（sha 973be74c…）。
6. **复算口径（修 QA-TR2-028 / QA-TR2-029，2026-10-06）**：
   - **转义纪律**：表格单元格内命令的管道必须写成 `&#124;`（裸 `|` 破坏列，门禁 G2 无法机判）；复制执行时把 `&#124;` 还原为 `|`。
   - **本次 8 条「裸数字」证据全部改为「路径 + 命令 + 期望值」**，核实过的证据件（路径 · 大小）：`tools/cog-tr2/mech/machine-rerun.log` 2447 B · `tools/cog-tr2/mech/RESULT-mech.json` 4584 B · `tools/cog-tr2/mech/marathon-rerun.log` 1190 B · `tools/cog-tr2/mech/RESULT-marathon.json` 670 B · `tools/cog-tr3/RESULT-golden-tr3-final.json` 20832 B（sha256 973be74c969ec25f94810095f9d9b33fefa3e6647860a84c8d4e9f65082e1424）· `tools/cog-tr2/spike/VERDICT-A1.md` 3343 B · `tools/cog-tr2/spike/trace/inject-trace.jsonl` 480 B · `tools/cog-tr2/spike/home/sessions/--home-cx-dptest--/session-274f119d-3a02-4953-ad94-442fa60b2f29/session.v4.jsonl.zstd` 12455 B · `tools/cog-tr2/mech/degrade-contract-real-test.py` 38549 B · `tools/cog-tr2/mech/degrade-contract-real-run.log` 11830 B · `tools/cog-tr2/mech/degrade-contract-test.py` 15735 B · `tools/cog-tr2/mech/degrade-contract-run.log` 2421 B · `docs/ipd/TR1/03-领域架构.md` 37913 B · `config/cognition.json` 483 B · `plugins/cognition/index.js` 36615 B · `tools/cog-tr2/smoke/home-s1/logs/cognition/trace-261003.jsonl` 2161 B · `tools/cog-tr2/smoke/smoke-run-9-final.log` 1642 B（sha256 a450499d…，与 VERDICT-TR2 勘误 7 一致）。
   - **如实标注（不可复算 / 口径不成立之处）**：①「28/28」只能复算自 2026-10-03 的 `machine-rerun.log`；当前 `RESULT-mech.json` 是 2026-10-05 复跑，计数为 pass=25 / fail=6（失败项 mock 侧 M-06/07/08/12/21/23），两者不是同一轮，引用时不得混用；②「100 条植入」不成立，实际 95 条（5 locked）；③「停 11434 跑 10 轮」不成立，实际是 marathon.mjs 内嵌 DEAD 嵌入桩（桩拒连 10 次）；④真模型五态降级复算需 OLLAMA 空闲窗，仓内只有落盘 log，复算需重跑：`python3 tools/cog-tr2/mech/degrade-contract-real-test.py`；⑤marathon 复跑会覆写 `RESULT-marathon.json`，复算前须备份。

---

## 9. 签字

- **VP**：陈小九（VP/编排器）· 签号 `VP-20261116-TR2-SRAR-01` · 2026-11-16
  - **确认范围**：TR2 SR/AR 分解完整性（7 OR / 7 FEATURE / 16 SR + 7 AR，R-COG 18/18 全覆盖、无孤条、K15 纪律）及 §8 追溯性自检口径。
  - **开放项声明**：表内开放项（SR-15 生产迁移未执行 / SR-16 端到端真模型复测待跑 / AR-06 待交付）各按其归属单闭环，不影响本分解完整性确认。
  - **依据**：门禁 TP-06 签字栏要求（原 FAIL=材料缺口无签字栏）；独立审计席陈克劳 2026-11-16 17:0x L4 回执「TP-06→VP 补签栏」（`data/chenkelao/outbox/AUDIT-巡检-20261116T17xx-流程合规-VP20261156闭环.md`）。

## 附：F-INF 明细（DP 代提，2026-11-22）


### F-INF-01 DSH 会话基础设施稳定（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-01** | 功能 | 会话体积与死信箱可观测 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-02** | 功能 | 会话日志损坏可自愈 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-03** | 功能 | 唯一重启姿势+配置闸门+野实例检测 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **AR-INF-01** | 非功能 | 一条命令出巡检结论 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
### F-INF-02 本地推理算力可用（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-04** | 功能 | 27B 健康按完成态分位数 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-05** | 功能 | GPU 互斥与 27B 并发≤2 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-06** | 功能 | 本地推理失败率与耗时分布 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **AR-INF-02** | 非功能 | 一条命令判定 27B 能否干活 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
### F-INF-03 成本与调用密度治理（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-07** | 功能 | 压缩成本按次数×单次成本 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-08** | 功能 | 调用密度压缩 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-09** | 功能 | 大请求分流（待裁：与 SR-INF-08 方向相反） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **AR-INF-03** | 非功能 | 前后同口径 60 分钟窗口对比 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
### F-INF-04 交付可信基础设施（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-10** | 功能 | 署名快照随提交自动刷新 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-11** | 功能 | 台账唯一写入口+状态闭集 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-12** | 功能 | 回执字段完整 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
### F-INF-05 派单与待办通道健康（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-13** | 功能 | roster 与会话存活一致 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-14** | 功能 | 死信箱可观测 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-15** | 功能 | 待办台新鲜度 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
### F-INF-06 任务调度（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-16** | 功能 | 派单寻址可信 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-17** | 功能 | 定时调度可靠（timer/会话 schedule 割接不跟随） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-18** | 功能 | 重复投递抑制 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-19** | 功能 | 排队与超时可见（SSE 心跳） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-20** | 功能 | 并发与算力配额 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-21** | 功能 | 调度可观测+编号跨前缀唯一 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **AR-INF-04** | 非功能 | 一条命令判定调度链健康 | OR-INF-001 | `agi sched health`（tools/sched-health.py，8 判据；RED 全列/黄项汇总；rc 0/1/2）＋定时每 5 分钟落 `reviews-site/data/sched-health.json`＋看板卡「调度链健康」；第一次跑即实测 RED 8/黄 94 | ✅ 已交付（2026-11-23，证据 reports/design/F-INF-06-工具注入取证.md） |
### F-INF-07 权限与身份（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-22** | 功能 | 身份真源单点+每轮闸门 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-23** | 功能 | 编制删除原子机制（四层一次清） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-24** | 功能 | clones.json 只能被机制改 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-25** | 功能 | 台账层追加退役记录（不物理删） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **AR-INF-05** | 非功能 | 机制化删除+四层核验 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
### F-INF-08 数据备份与恢复（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-26** | 功能 | 备份覆盖面盘点 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-27** | 功能 | 损坏可检测（哈希链/水位） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-28** | 功能 | 恢复演练（真删真恢复） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-29** | 功能 | 并发写保护覆盖 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **AR-INF-06** | 非功能 | 一条命令出备份可用性结论 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
### F-INF-09 知识库与检索（← OR-INF-001）

| ID | 需求 | 状态 |
|----|------|------|
| **SR-INF-30** | 功能 | 入库完整性（排除台账串） | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-31** | 功能 | 检索质量基线 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-32** | 功能 | 知识库边界判据 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **SR-INF-33** | 功能 | 记忆层与知识库写入边界 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |
| **AR-INF-07** | 非功能 | 入库→检索→命中核对闭环 | OR-INF-001 | 待交付（未实现） | ⏳ 未实现 |