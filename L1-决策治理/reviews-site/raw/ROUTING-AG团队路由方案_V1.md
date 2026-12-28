# AG 团队模型路由方案 V1（2026-10-04 定案依据）

> 依据：① 性能定案 2/3（Strata 单序列 + 多路 KV 停放实测）；② 当日通道实况探针；③ vcompany 编制表 30 个 preset。
> 原则：**先按「上下文大小」分通道，再按「任务质量要求」分档位，最后按「lane 预算」限并发路数。**

---

## 1. 通道清单与实测特征（2026-10-04 探针）

| 代号 | 通道 | 端点 | 实测特征 | 当前状态 |
|---|---|---|---|---|
| **L0** | 本地 Strata · QW Flash-Next Q2_0 **256K** | `127.0.0.1:8080` | warm prefill 复用 99.5%（1–3 s）；cold prefill **1914–2017 tok/s**；decode **80–100 tok/s**；多路 KV 停放：恢复 2.4–2.8 s，**0 驱逐**；**单序列 FIFO → 生成串行** | ✅ 主力 |
| **L1** | 本地 Ollama · qwen3.8:27B | `127.0.0.1:11434` | 显存被 L0 占 21.1/24.5 GB，`/api/ps` 空 → 27B 无法并发加载 | ⛔ 冷备（需错峰） |
| **L2** | Cursor 自研池（grok-4.7 / composer-2.5 / kimi-k3 / glm-5.2） | CLI 45200 / 桥 45201 / SDK 45202 | 直连可用；单次开销 ~13–30 s（spawn 6–7 s + 云端 batch turn 8–14 s） | ⛔ **账号 usage limit**（已省 $3501，10/8 重置） |
| **L3** | Cursor frontier（claude opus-5/sonnet-5/fable-5、gpt-5.6-sol、gemini-3.7/3.8） | 同上，**必须走 7890 代理** | 代理此刻 200 通，清单 246 个模型；长流不稳（历史 433 s 断流）→ 长任务只用 `*-thinking-high`，xhigh 限短任务 | ⛔ 同池额度 |
| **L4** | DeepSeek **Pro / Flash** | 官方 API（harness 内置鉴权） | 1M 上下文，不占本地显存；延迟待实测 | ✅ |
| **L5** | Shell / 脚本 | 无 LLM | 零 token | ✅ |

**关键约束（不是猜测，是实测）**
- **专家驻留悬崖**：可借出槽 2983/2983 → 2016 tok/s；2903/2983 → 1198 tok/s。任何其它进程吃 RAM 都会把 L0 的 prefill 打回 800–1000 tok/s。当前 `MemAvailable` 仅 2.1 GiB，处于临界。
- **lane 预算**：`--conversation-cache-mib 16384`（16 GiB），每路 254K 快照 4.7–5.1 GiB → **最多 3 路**。此刻 `parked=4 / 14.1 GiB`，已接近上限。磁盘空闲 321 GiB → 可抬到 32 GiB 换 5–6 路。
- **换道成本**：每次换道真实写 NVMe ~2 GiB（600 TBW ≈ 30 万次换道，可接受）。
- **串行事实**：`concurrency.serving = 1`。多路停放解决的是「换回来不用重算」，**不是**「同时算两路」。真正的并行只能靠把部分 AG 放到 L3/L4。

---

## 2. 路由决策树（每个任务先走这五步）

```
① 上下文 > 64K？
   ├─ 是 → L4 DeepSeek Pro（1M 窗口，不抢本地资源）
   └─ 否 → ②
② 质量敏感 / 代码产出 / 单轮可闭合？
   ├─ 是且 Cursor 额度可用 → L3 frontier（短任务）或 L2 composer-2.5（常规）
   ├─ 是但 Cursor 额度不可用 → L0 Strata（上下文压到 ≤32K，拆成多轮）
   └─ 否 → ③
③ 结构化短输出（一行结论 / PASS-FAIL / 指标 / 纪要）？
   ├─ 是 → L0 Strata（小上下文）或 L4 Flash
   └─ 否 → ④
④ 纯执行类（探针、巡检、CI、数据抽取）？
   └─ 是 → L5 Shell，不占 lane；需要「解释」时才调 L4 Flash
⑤ 任何通道失败 → Fallback 链（§4），按错误类型分类，不盲目降档
```

---

## 3. AG 映射表（30 个 preset）

图例：**主 / F1 / F2 / 兜底**。`S`=Strata(L0)，`DP`=DeepSeek Pro，`DF`=DeepSeek Flash，`CS`=composer-2.5，`FR`=frontier(claude/gpt/gemini)，`SH`=Shell。

| AG | 角色 | 主 | F1 | F2 | 兜底 | 上下文上限 | 备注 |
|---|---|---|---|---|---|---|---|
| **main**（陈小二） | PM 总编排、IPD 门禁 | S（lane A） | DP | DF | S | 128K | 编排会话常驻，占 1 路 |
| **pm-po** | IPD 编排/里程碑 | S（lane B） | DP | DF | S | 128K | 长文档 → 走 DP |
| **vp** | VP 门禁/签字 | DP | S | FR | DF | 64K | 决策类，质量优先 |
| **arch** | 领域架构/评审 | FR（sonnet-5-thinking-high） | S | DP | DF | 64K | 长架构文档走 DP，短评审走 FR |
| **syseng** | 工具链/CI/提交纪律 | S | CS | DP | DF | 64K | |
| **dev** | 代码补丁/openspec | CS | FR | S | DF | 32K | Cursor 额度恢复前 → S |
| **cursor-agent**（陈正飞） | 仓库文件补丁 | CS | FR | S | DF | 32K | 该 AG 的存在意义就是 Cursor |
| **qa** | 门禁检查单/缺陷密度 | S | DF | DP | S | 64K | |
| **chenfangse** | QA 席（P0） | S | DP | DF | S | 64K | |
| **chenfangduan** | 需求席 MKT/PRD | DP | S | DF | S | 128K | 需求长文 |
| **chenfangsi** | 系统约束 NFR | DP | S | DF | S | 64K | |
| **chenfangxian** | 架构草图 | FR | S | DP | DF | 32K | |
| **chenfangjin** | 跨项评审 | FR | S | DP | DF | 64K | |
| **chenfangzhu** | 构建/CI 检查 | SH | S | CS | DF | 16K | 纯执行优先 |
| **chenxiaojiu**（我） | 模型部署/推理优化 | S（lane A） | DP | CS | DF | 128K | 性能归因类任务上下文大 → 新会话开 |
| **chenxiaoqi** | CCB/会议纪要 | DF | S | DP | S | 32K | |
| **chenzhengchang** | 文档与写作 | CS | S | DF | DP | 32K | |
| **chenzhengong** | 类脑 M0 检查 | FR | S | DP | DF | 32K | |
| **chenzhengluo** | PL 里程碑 | DP | DF | S | S | 32K | |
| **chenzhengqiu** | infra 探针 | **SH（禁 Sonnet）** | DF | S | — | 8K | 纪律级：仅 Shell |
| **chenzhengqiu-flash** | 探针极速版 | SH | DF | — | — | 8K | |
| **chenzhengshui** | Workflow 看板字段 | DF | S | — | — | 16K | |
| **chenzhengtian** | 巡检/运维 | SH + DF | S | — | — | 16K | |
| **chenzhengxia** | Tiger 风险 | FR | S | DP | DF | 32K | |
| **chenzhengyi** | 指标口径 | DF | S | — | — | 16K | |
| **chenzhengyu** | Tiger 数据探针 | SH | S | DF | — | 8K | |
| **claude-agent**（陈正孤） | 审批 PASS/FAIL | FR（日限） | DF | S | S | 16K | 一句结论，极短 |
| **gemini**（陈方无） | 市场/竞品洞察 | gemini-3.7/3.8-flash | DF | S | — | 64K | |
| **llama-agent**（陈正齐） | 测试用例/vitest | CS | S | DF | — | 32K | |
| **qwen**（陈正色） | 推广文案 | DF | S | — | — | 16K | Dashscope 不可用 → 改 DF |
| **chenzhengqiu-flash** 等定时类 | cron/巡检 | **不占 lane**：DF 或 SH | — | — | — | 8K | 定时 agent 一律不进 S |

**lane 分配（当前 16 GiB 预算 = 3 路）**
- lane A：`main` + `chenxiaojiu`（同一编排上下文，共用一条序列）
- lane B：`pm-po`
- lane C：`arch` / `qa` 评审席（按需，用完即释放）
- 其余 AG 全部走 L4/L5，不进 lane。
- **若要 5–6 路**：`--conversation-cache-mib 32768`（磁盘空闲 321 GiB 足够），并把每路上下文钉在 ≤64K。

---

## 4. Fallback 链与判据（按错误类型，不按主观判断）

```
首选模型
 ├─ 额度类（usage limit / insufficient_quota）      → 链内降档：FR → CS → S → DF → DP
 ├─ 通道类（Connect error / 超时 / 代理 000）        → 跨通道：Cursor → DeepSeek → Strata
 ├─ 资源类（cudaMalloc failed / OOM / 驻留槽 < 2983）→ 暂停其它通道，等驻留恢复；或走 L4
 └─ 任务类（模型跑起来了但任务失败）                 → 不降级，回编排器改派
```

**判『不可行』的纪律（教训 #21）**：必须拿到 ① 实证 ② 第二意见（同任务跑另一通道）才报 No-Go；机制未测到的写「假设」，不写事实。

**监控判据（每天看）**
| 看什么 | 命令 | 健康值 |
|---|---|---|
| 前缀命中 | 引擎日志 `prompt P = C reused + R read` | C/P ≥ 95% |
| 停放驱逐 | `grep -oE 'evictions=[0-9]+'` | 0 |
| 专家驻留 | `FileExpertSource: N of the prompt path's 2983 lendable slots` | 2983 |
| 通道并发 | `curl -s :8080/v1/status` → `concurrency.serving` | 1（事实，不是故障） |
| Cursor 额度 | `cursor-agent.sh models` 后实调一次探针 | rc=0 且 tokens>0 |

---

## 5. 需要落地的配置（待总裁 GO）

1. **抬 lane 预算**：`--conversation-cache-mib 32768`（现 16384）。收益：5–6 路；代价：换道写盘量翻倍（仍远低于重算）。
2. **上下文上限纪律**：给 strata 模型设 compaction 阈值 ~64K（256K 窗口默认阈值约 180K，放任会到 160–180 s/步）。
3. **子代理默认通道**：子代理默认走 **L4 DeepSeek Flash**（不占 lane），只有「需要本地工具链 + 短上下文」时才走 S。
4. **Cursor 通道开关**：额度恢复（10/8）前，路由表自动把 L2/L3 置灰，走 F1/F2；恢复后自动回。
5. **驻留保护**：跑重评估/嵌入网格时禁止其它通道（教训：脏 VM 造出「驻留泄漏」幻象）。

---

## 6. 附：子代理后端可见性（问题 1 的解法）

**现状核实**：`@deepseek-ai/dsh-client-ui-subagent` 的 subagent 行只渲染 `title / token 总数 / 时长`（`projectionValues.tokenUsage`、`projectionValues.subagentTiming`），**没有 provider / model / contextWindow**。而数据是存在的：子代理自己的会话文件里有 `request/header`（provider/model/maxTokens）与 `request/context`（contextWindow）。

**可实施路径（两条，可并行）**
- **A. 自研投影 + 自研面板（我们已验证的缝）**：host 半用 `ctx.inject(["projections"], p => p.register({key:"subagentRoute", ...}))` 折叠 `request/header`/`request/context` 事件；client 半（我们的 `@vcompany/dsh-gui-review` 同型 bundle，三层依赖已趟平：`lib/index.js` root export + 包级 `dsh.client.inject` + 模块级 `exports.inject`）渲染 provider/model/contextWindow。
- **B. 上游 FR**：把 `subagentRoute` 投影并入官方 `dsh-subagent` 投影集，UI 直接显示。B 更干净但依赖上游排期；A 今天就能做。

**验收**：点开任一子代理 → 看到 `provider / model / contextWindow / maxTokens` 四项；与会话文件 `request/header` 逐字段一致。
