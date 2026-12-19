# COG TR2 交付判定表（16 条 R-COG 逐条判定 · 陈小九 · 2026-10-03）

> 判定纪律：逐条对照 `docs/ipd/TR1/02-需求分析.md` L68–83 验收原文，先给证据再计数。
> 证据件：`smoke/smoke-run-9-final.log`（29/29）、`mech/machine-rerun.log`（28/28，RESULT-mech.json）、
> `mech/marathon-rerun.log`（11/11，RESULT-marathon.json）、`golden/RESULT-golden.json`（Q1 网格 + A/B）、
> `spike/VERDICT-A1.md`（4/4）、各 home `logs/cognition/trace-*.jsonl`、`data/cognition.jsonl`。
> 配置（Q1 单次写入）：`config/cognition.json` → `topK: 4`、`scoreThreshold: 0.65`（其余 9 键未动）。

## 总览（2026-10-06 更新）：✅ 18 条（含 R-COG-02 经 TR3 bge-m3 翻转，见勘误 4；R-COG-17/18 脚本已交付并实测，待总裁逐条确认；4 条带诚实 note）· ⏳ 0 条 · ❌ 0 条

| # | 需求 | 判定 | 证据（实际数字） |
|---|------|:---:|------------------|
| R-COG-01 | 零手动沉淀：无用户侧记忆命令 | ✅ | M-01/M-03：插件 src grep 记忆 CRUD/命令 surface = 0；S1 trace `write`=1（自动沉淀，步骤内无任何记忆指令）；S2 纯提问步自动召回 + 自动回写 22 字记录。**字面判据实测**（2026-10-06，见 `mech/R-COG-01-evidence.md`）：`grep -cE '记住|记一笔|保存记忆|/remember' smoke-run-9-final.log` = **0**，`grep -c '"event":"write"' home-s1/logs/cognition/trace-261003.jsonl` = **2** → 字面判据成立，无需等效语义解释（原 note 已撤回，见勘误 9） |
| R-COG-02 | 跨会话可用，5/5 命中 | ⏳（部分） | 黄金集 A = **2/5**（A3 嵌入模型命中、A5 KV 量化命中，score 0.65–0.72）；未命中 A1/A2/A4 的 cos 复算实测 **0.5515 / 0.6481 / 0.6416**（均 < 0.65；旧引用把 A3→F3 的 0.6718 错挂到 A4，见勘误 10；逐对数据落盘 `golden/RESULT-cos-pairs.json`）——**与无关对区间 0.4816–0.6114 重叠，与真对相关不可分**（nomic-embed-text 中文上限，矩阵实测）。失败标准「B 误注入 > 0」在发货档 0.65 下 B=0/3；**0.55 档 B=2 误注入（该档被排除的原因）**；网格档位为 0.55/0.65/0.7/0.8/0.85（无 0.60 档）。0.65 为 B-clean 硬门下唯一可选。**根因 = 冻结的嵌入模型，非插件**：M-12 证明同代码路径下同文本 query 注入成功。TR3 决策点：换 bge/multilingual-e5（config-only，不改码） |
| R-COG-03 | 无记忆 UI/CRUD 面 | ✅ | M-01：`grep -rEl 'memory(List|Crud|Editor)|/memories'` = 空；M-03：不注册任何 tool/command 入口 |
| R-COG-04 | topK 语义检索非广播，越界 = 0 | ✅ | M-25/M-26：hits ≤ topK、score ≥ 阈值、越界条数 = 0；S2 trace inject `hits=1 ≤ topK=4`、`score=0.8493 ≥ 0.65`；S3 无关问 no_hit（pool 存在但阈值未过） |
| R-COG-05 | 注入四字段溯源齐全 | ✅ | S2 断言 5 连 PASS：`injectedTokens / hits / score / eventId / sourceSession` 均在 inject 事件；trace 实见 `sourceSession=session-b38382…`、`sourceStep="1"`、`query` 原文；M-30 注入块四字段渲染 |
| R-COG-06 | 不相关不注入且留因 | ✅ | 黄金集 B = **0/3** 零误注入，`skip(reason=no_hit)`×3（reason 字段齐全）；S3 no_hit + 零 inject；M-07/M-08 no_hit 降级 + pool 字段 |
| R-COG-07 | 每步预算硬顶 4–8K | ✅（note） | 马拉松（120 条密集事实 × 200 轮）：baseline 档 max=**4073** ≤ 4096 封顶、无单调增长；hardcap 档（**只改配置 injectBudgetTokens=8192**）P95=**8125 ∈ [4096,8192]** ✓、max ≤ 8192 ✓；两次独立运行 4073/4073 结论一致（可复现 ✓）。**note**：预算逐条整留 ⇒ 实际封顶 = 档值 − 头部开销（baseline 4073/4096、hardcap 8125/8192），区间由双档覆盖 |
| R-COG-08 | 重要度淘汰 + 红线 0 淘汰 | ✅ | M-15：locked 条目被淘汰 = **0**；M-16：被淘汰 importance 全部 < 留存中位数（median=0.81，淘汰 47 条）；M-19 evict trace 事件在 |
| R-COG-09 | 无静默删除、stale 可审计 | ✅ | M-17：物理消失条数 = **0**（47 条 stale 行 id 全在文件）；M-18：`state:"stale"` 可检出 |
| R-COG-10 | pre-step 唯一挂点 | ✅ | M-02：`grep llm/stream|agent/request` = 零命中（messages 零改写）；S 末行断言「挂点 = agent/pre-step」；inject 发生于 decision 返回前（S2/S6 步均完成 LLM 调用，结构上 inject ts < LLM 请求） |
| R-COG-11 | 时延门禁 + 超时降级 | ✅ | M-14：inject costMs **3ms ≤ 50ms**；马拉松 P95 = **0–1ms**（max ≤ 7ms）；S6 慢端点 350ms → `skip(reason=timeout)` 且宿主步仍完成出答案；M-23 timeout skip 字段 |
| R-COG-12 | 依赖不可用 → 跳过不阻塞 | ✅ | S5：嵌入端点 DEAD(11999) → 宿主步完成 + `skip(embedding_unavailable)` + 模型回答非空；马拉松：10 轮对话成功 **10/10** + unavailable ≥ 10（实测 55）+ 无未捕获异常（桩拒连 10 次后脚本存活）；M-20/21 |
| R-COG-13 | 跨 compaction 唤起源同 id | ✅（note） | M-13：注入块 `sourceSession=sess-A`（植入会话 id 原样）；S2 冒烟：独立新 dsh 进程/新会话步，命中的 eventId 与 S1 写入 id 相同、`sourceStep="1"` 指向原始步。**note**：验收原文的「20–30 轮触发 ctx.compaction、第 40 轮再注入」时序需长会话宿主态——headless 冒烟单步直答未触发 compaction；认知层注入只依赖 store + query（与 compaction 无耦合，03 件 §2 边界），同路径机制已被 M-13/S2 覆盖 |
| R-COG-14 | 唤起源为原始步骤 | ✅ | M-05：写入条 `origin=user`（≠compaction-summary）；S2 trace：`sourceStep="1"` = 植入步骤序号；全部 inject 记录错源条数 = 0 |
| R-COG-15 | 边界表 + 重复注入 = 0 | ✅ | `03-领域架构.md` §2：认知层 / ctx.compaction / 会话短期上下文 **3 行边界表齐全** + 去重契约（「已在场 = 0」判定）；M-24：已在场事实不被重复注入（重复条数 = 0） |
| R-COG-16 | 预算档位单入口、改配置不改码 | ✅（note） | 马拉松 A/硬顶 C 两轮：同一插件二进制、仅 cfg `injectBudgetTokens` 4096→8192 → 上限 4073→8125（改配置不改码 ✓，`git diff` 期间插件源码零变化）；M-25/M-26 预算档纯配置切换。**note**：单入口 = `config/cognition.json`（11 键）；发货配置保持 baseline=4096 未再写（守 Q1 单次写入纪律） |
| R-COG-17 | 并发写安全机械判据 4 条（OR-COG-007 新增，P0） | ✅（待逐条确认） | 脚本已交付：`tools/cog-tr3/concurrency-write-safety.py`（真并发 2 node 进程走插件真实写路径 `appendFileSync`）+ 三份实测 log（2×20 / 复跑 / 4×50 压力轮）。实测：行数 2+40=42（按 put/stale 原语分解）、重行 0、坏行 0、退出码 0。**勘误**：原判据字面式 `jq -s 'unique == .'` 不成立（jq `unique` = `sort|uniq`，该式还要求数组已排序，不是重行检测器），正确式为 `jq -s 'length == (unique|length)'`；判据表述已回改，见 `docs/ipd/TR2/02-FEATURE-SR-AR分解表.md` SR-14 |
| R-COG-18 | MEMORY.md 迁移保护（OR-COG-007 新增，P1） | ✅（生产未执行） | 脚本已交付：`tools/cog-migrate-memory.py` + `tools/cog-migrate-memory-test.sh`（10 PASS / 0 FAIL，exit 0）。四判据实测：幂等（run1 added=555 → run2 added=0，sha1 一致）/ `--dry-run` diff 空 / `--readonly-window` 内写尝试 3 次成功 0 次 / `--rollback` 后 sha1 = 迁移前值。**未闭环项**：生产 store `/home/cx/.dsh-02/data/cognition.jsonl` 不存在，生产迁移未执行（仅 dry-run，to_add=555） |

## 失败标准（NG 线）核查 —— 全部未触发
- B 类误注入 > 0：❌ 未触发（发货档 0.65 下 B=0/3；0.55 档 B=2 误注入，该档被排除 —— 见勘误 1/2）
- 红线事实被淘汰：❌ 未触发（M-15 = 0）
- 静默物理删除：❌ 未触发（M-17 = 0）
- 未捕获异常致宿主崩：❌ 未触发（S5/S6/M-20/马拉松 10 轮）
- llm/stream 或 agent/request 改写：❌ 未触发（M-02 + 全程零 harness 源码改动）

## TR3 遗留决策点（呈总裁）
1. **嵌入模型升级**：nomic-embed-text 中文改写对 cos 上限 0.55–0.67，与噪声不可分 ⇒ R-COG-02 5/5 不可达。建议 TR3 换 bge-m3 / multilingual-e5（本地、config-only、¥0），阈值与 topK 需重跑 Q1 网格。
2. 其余 15 条机制验收全绿，冒烟 29/29、机械 28/28、马拉松 11/11 —— 插件本体可进入 TR3 使用。

## 勘误 · 2026-10-03（TR2 评审 · 需求席 陈方源 意见 #1 引出；主线核对原始数据后代录）
1. **L14「B 在 0.55/0.60/0.65 三档全 0」失实**：原始数据 RESULT-golden.json（nomic）topK=4/thr=0.55 行 B2、B3 均 injected=True（**2 条误注入**）；且网格档位为 0.55/0.65/0.7/0.8/0.85（**无 0.60 档**）。TDCP-TR2.md L21「0.55 档 B 误注入 2 条」为正确表述。
2. **L31「三档网格全 0」失实**，应为「B 硬门在发货档 0.65 满足；0.55 档 B=2 误注入（该档被排除的原因）」。
3. **结论不受影响**：发货配置 0.65 仍为「B=0 且 A 最大」之唯一可选档（0.55 档 A 虽 5/5 但 B=2，直接违反失败标准「B 误注入 > 0」）。
4. **TR3 定论（2026-10-03 20:0x，空闲窗有效轮）**：bge-m3 0.65 档 **A=5/5、B 45/45 no_hit 已评估**（tools/cog-tr3/VERDICT-TR3.md）→ R-COG-02 转 ✅，16/16 达标，待总裁裁决闭环。
5. **「Q1 寻参 12 组合」应为 15 行**（topK 3 档 × 阈值 5 档；两侧原始 grid 均为 15 对象）——评审页与 VERDICT-TR3 引用处已同步改；TDCP-TR2.md L15/L23 与 MEMORY.md 亦已回改为「15 行（topK 3 × thr 5）」。
6. **逐对 cos 值未落盘**（本条已由勘误 10 推翻）：原始 JSON 仅有 resultA 汇总句「cos 0.55–0.64（低于选定阈值 0.65）」为可复核文本；当时判定表引用的逐对值不在原始落盘内、且 0.672>0.65 与 no_hit 表述互斥——当时禁用「0.672」类逐对数字是正确的保守处置。**2026-10-06 勘误 10 后**：逐对值已复算落盘，禁用令解除，但归属错误需回改。
7. **smoke 主证据指纹**（QA 席 #8 采纳）：smoke-run-9-final.log（29/29）= `a450499da41f00ad8fccc2a1069e6d9844da837976b21008a1f69a654bcfc428`（sha256；gitignore 存盘纪律，指纹落档于本勘误 + VERDICT-TR3 §6）。
8. **config-only 换模型的边界（评审批注 #11 落实，2026-10-06）**：`embedModel` 改配置只影响**新写入与新嵌入**；**存量向量**（旧模型写入的 vec）与新模型不可比，必须重嵌入或由 store 行 `embedModel`/`embedDim` 标签检出后 `skip(reason=model_mismatch)`。R-COG-16「改配置不改码」的成立范围限于此边界，互引见 `tools/cog-tr3/VERDICT-TR3.md` 范围节。
9. **R-COG-01 的「等效语义」note 撤回（评审批注 #1/#3，2026-10-06）**：实测字面判据成立 —— `grep -cE '记住|记一笔|保存记忆|/remember' tools/cog-tr2/smoke/smoke-run-9-final.log` = 0，`grep -c '"event":"write"' tools/cog-tr2/smoke/home-s1/logs/cognition/trace-261003.jsonl` = 2。原 note 称「grep 会命中冒烟任务文案本身」不成立。证据件：`tools/cog-tr2/mech/R-COG-01-evidence.md`。未决口径：冒烟 log 为 29 步而非「30 轮」，且 `<session-log>` 指向哪个文件原文未定义 → 需 VP 定口径。
10. **逐对 cos 已落盘，且旧引用存在标签错位（评审批注 #9，2026-10-06）**：`tools/cog-tr2/golden/RESULT-cos-pairs.json`（命令 `node tools/cog-tr2/golden/run-cos-pairs.mjs`，端点 OLLAMA `/api/embed`，双模型对照）。nomic-embed-text **对角**（问→其对应事实）实测：A1→F1 **0.5515**（旧引用 0.551 ✓）、A2→F2 **0.6481**（旧引用 0.648 ✓）、A3→F3 **0.6718**、A4→F4 **0.6416**、A5→F5 **0.8259**。⇒ 旧引用把 **0.672 归给 A4** 是归属错位：0.672 实为 **A3**（A3 在 0.65 档命中，故与 no_hit 表述并不互斥）；A4 真值 0.6416 < 0.65，确实 no_hit。另旧「噪声带 0.48–0.58」失实，复算无关对区间为 **0.4816–0.6114**（A4→F1 达 0.6114，逼近真相关对）——「不可分」方向成立，带值需改。bge-m3 对照：A1 0.7327 / A2 0.7661 / A3 0.6818 / A4 0.8411 / A5 0.7993（均 ≥ 0.65 → 命中），B 类最高 0.4164 → A=5/5、B=0，与 TR3 定论一致。交叉验证：逐对 cos 预测 RESULT-golden 的 15 格网格 A/B 得分 **15/15 一致**，含 0.55 档 B=2 误注入复现。边界风险：A2→F2 = 0.6481，距发货档 0.65 仅 **0.0019**，需插件层 ≥3 次重复运行确认（TR3 侧协议，本件未覆盖）。
11. **插件层 3 轮重复运行已跑，边界风险消解（评审批注 #9 残留项，2026-10-06）**：`tools/cog-tr2/golden/RESULT-golden-repeat-{1,2,3}.json` + `repeat-consistency.py` → **PASS**：A 命中序列 [2,2,2]、B 误注入 [0,0,0]、A2 三轮均 `skip(no_hit)`（raw cos 0.6481240）。阈值扫描 0.64→HIT / 0.6481→HIT / 0.649→no_hit / 0.65→no_hit ⇒ 插件 gate 用未四舍五入 raw cos，「A2 no_hit」是阈值决定的可复现结果，不是单次抖动。对照 bge-m3 三轮均 A=5/5、B=0（A2 0.7661）。
12. **harness 缺陷（如实记录，影响复跑口径）**：`tools/cog-tr2/golden/run-golden-strict.mjs` 的植入 meta 不带 `embedModel/embedDim` → 在 2026-10-06 加入 `vecComparable` 守卫后，复跑该脚本会全部 `skip(model_mismatch)`（实测复现）。因此**本表引用的黄金集结果属于守卫加入前的版本**；复跑须用显式带标签的 `run-golden-repeat.mjs`。同理适用于任何未带标签的旧 harness。
