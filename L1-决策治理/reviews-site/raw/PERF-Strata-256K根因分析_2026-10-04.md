# PERF 定案 2 · 会话切到 QW Flash-Next 256K（Strata 引擎）后的性能根因

**一句话结论：慢的主体从「生成段」换成了「冷 prefill 段」；而冷 prefill 的触发条件是多会话共用同一个 Strata 引擎——单 slot / 单 resident sequence，任何会话交错都让其它会话的 KV 前缀缓存归零，每步重新读全量上下文。**

---

## 1. 运行时事实（取证）

| 项 | 值 | 取证 |
|---|---|---|
| 路由 | provider `strata` / model `qwen3.8-flash-next-q2_0`，contextWindow 262144，maxTokens 16384 | `~/.dsh-02/profiles/web/cordis.patch.yml:514-518`；会话 `request/context` |
| 服务 | `serve/server.py --engine strata --config strata-q2_0.json --port 8080`（pid 33068） | `ps` |
| 引擎参数 | `--prefill auto --spec 4 --mtp rt --kv int8 --resident-experts --pool-workers 7 --max-context 262144 --kv-resident 32768 --expert-cache 9890` | `strata-q2_0.json` |
| 槽位 | **`total_slots: 1`**（硬编码），server 注释 "One sequence at a time behind a FIFO (plan: one resident sequence)" | `serve/server.py:7, 2328`；`GET /props` → `total_slots:1`；`GET /slots` → 1 slot `is_processing:true` |
| 显存 | 21.3/24.5 GB 已占；expert cache 12588 slots = 16.21 GiB，仅 333 MiB 空闲 | 引擎启动日志 |
| 内存 | 引擎 RSS 28.8 GB（含 19.02 GiB page-locked 专家 + KV 全量 pinned RAM）；机器 35 GB，free 1.4 GB，swap 4.9 GB | `/proc/33068/status`, `free -h` |
| 共享方 | OpenClaw（`~/.openclaw/openclaw.json:8267` 指向 8080）、其它 DSH 会话、子代理、定时 agent | grep |

**结论：本机只能跑一个 Strata 实例**（RAM/显存都不够第二个），所有 AG 共用它。

---

## 2. 引擎侧实测（124 条请求，12:33–14:00 窗口，`strata-q2_0.log`）

| 指标 | 值 |
|---|---|
| 解码速度 | p50 **102 tok/s**，p90 126，max 162（投机解码 MTP 接受率 ~75%） |
| 冷 prefill 速度 | **870–1100 tok/s**（引擎官方上限 1290 tok/s，5070 机器） |
| 冷请求占比 | 58/124 = 47%；**冷 prefill 时间占全部 prefill 的 92.7%**（1010 s / 1090 s） |
| KV 流式命中 | 98.4% 块读命中显存（不是瓶颈） |
| 专家缓存命中 | 94%；累计 **378 GB 从文件读**（264203 blob）——SSD I/O 持续 ~110 MB/s |
| 上下文规模 | 会话从 74K → **138K** token，仍在涨（256K 窗口下压缩阈值约 180K，还没触发） |

**前缀复用自然实验（同一引擎、同一会话）：**
- 12:46–12:52 只有主会话在跑：`59295 = 59262 reused + 33 read`、`68368 = 66390 reused + 1978 read` → **复用率 99%+，prefill 0.4–3.6 s**
- 12:47 我派了一个子代理，之后请求交错 → **每一条都是 `0 reused + 全量 read`**：`74590 → 79.9 s`、`83775 → 96.7 s`、`113604 → 139.9 s`、`137880 → 158.7 s`

即：**交错 = 缓存归零 = 全量重读**。

---

## 3. 会话侧墙钟（同一会话 v4 日志，逐 step 分解）

| 会话 | step 数 | 模型时间均值 | 工具时间均值 | 最近 15 step 模型时间（s） |
|---|---|---|---|---|
| 主会话（fa35b804） | 32 | **98.7 s** | 0.26 s | 102,109,115,120,136,144,194,185,212,225,270,291,283,271,274 |
| 子代理（0b50249f） | 15 | **186.1 s** | 0.17 s | 12,108,112,117,134,143,177,190,204,228,245,275,301,277,268 |

引擎自报的单请求时间（prefill+decode）只有 100–160 s，而会话侧 step 是 270–300 s → **差额 = 在 FIFO 里排队等另一会话的 prefill+decode**。

---

## 4. 与 27B-96K 定案的对比（为什么旧结论失效）

| 维度 | QW 27B @96K（旧定案） | Flash-Next Q2_0 @256K（现在） |
|---|---|---|
| 解码 | 19–57 tok/s（中位 41） | **~100 tok/s（2.4×）** |
| prefill | 中位 1.2 s，前缀复用 98.9% | 复用率取决于是否交错；**冷时 870–1100 tok/s → 100K token = 114–159 s** |
| 慢的主体 | 生成段（p90 118 s，max 805 s） | **冷 prefill 段 + 排队** |
| 并发 | 单 runner 时分复用，多 AG 并发是正确用法 | **单 slot 串行：并发 = 互相付 prefill 税** |
| 上下文窗口 | 96K 统一档 | 256K 窗口反而放大税（未压缩到 180K 才触发） |

旧定案里「已排除：排队」在 Strata 上重新成立，且性质变了：不是 GPU 争用，而是**单序列 FIFO + 前缀缓存被驱逐**。

---

## 5. 措施（按收益排序）

**R1 会话隔离（最大收益，立即可做）**
Strata 只服务主会话；子代理 / 其它 AG / 定时 agent 路由到其它后端（ollama 27B 实例、DeepSeek API）。
预期：主会话每步从 100–290 s → **10–30 s**（warm prefill 0.4–3.6 s + 生成）。
落点：R-ROUT-01 路由设计（已立件，待总裁 GO）；`subagent` 默认 provider 改为非 Strata。

**R2 上下文卫生（次大收益）**
每 10K token 上下文 ≈ **9–11 s 冷 prefill 税**。新任务开新会话；聊天回合输出 ≤1K token；长内容落文件。
当前主会话 96K、子代理 105K → 单这一步就 90–110 s。

**R3 压缩阈值前移（配置级）**
256K 窗口下 compaction 阈值约 180K，放任上下文长到 180K = 每步 160–180 s 冷 prefill。建议给 strata 模型显式设 compaction 阈值 ~60K（或 retainRatio 更低），把上下文钉在 40–60K。

**R4 引擎侧调优（需实测，收益中等）**
- 专家文件读 378 GB 累计、命中 94%：试 `--ple-io ram`（PLE 表全驻 RAM）与更大 `--expert-cache`；但显存只剩 333 MiB，需先释放——可试 `--kv q4_0` / `--kv k8v4`（816 B/cell vs int8 1056 B）换显存给专家槽。
- `--kv-resident 32768` 把 KV 放 pinned RAM、显存给专家槽：已生效，KV 命中 98.4%，不是瓶颈。

**R5 上游需求（真正的解）**
向 Strata 提 FR：**多会话 KV 前缀缓存 / 多 slot**。当前架构（`total_slots:1` + 单 resident sequence）使多 AG 并发必然互相驱逐缓存。

---

## 6. 复现与验证方法

1. `curl -s http://127.0.0.1:8080/props | grep total_slots` → 1
2. 引擎日志逐请求行：`prompt P tokens = C reused + R read in X ms, G generated in Y ms`
   工具：`tools/perf-qw/parse-strata-log.py`、`tools/perf-qw/correlate.py`
3. 会话侧 step 墙钟：解 `~/.dsh-02/sessions/**/session.v4.jsonl.zstd`，取 `step/start → assistant/message` 与 `tool/call → tool/result`
4. **判据**：若某会话连续两条请求 `reused > 95%` → 该会话独占引擎；若 `reused = 0` → 有其它会话交错。

⚠️ 陷阱（沿用旧纪律）：回合内 curl 直测必然排在自身回合后面；探针只在回合间有效。
