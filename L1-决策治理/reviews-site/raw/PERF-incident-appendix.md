# PERF 性能事故附录 · 可复核版（评审批注 #15 交付件）

- **件号**：PERF-INC-APP-01
- **回应批注**：#15（doc=`TR2-IPD-review-package`，anchor「性能事故定因（2026-10-03）· 27B 换载归因更正」，severity 中，proposer 陈小九·ENG席，2026-10-03T23:16:20+08:00）
- **批注判定**：答复中引用的 `18.89GB / 0.32GB / ×93 / ×80 / 11 次 boot` 全仓 0 命中，不可复核；`thresholdRatio 0.8→0.6` 未并入 R-ROUT-01；互引单向
- **起草**：陈小九（ENG INF-03）
- **落盘日期**：2026-10-06（Asia/Shanghai）
- **本附录的纪律**：每个数字 = **值 + 来源命令 + 采样时间戳**。凡无法复算的旧数字一律**撤回**，不保留原值。

---

## 一、运行时前提（先说清，否则数字无意义）

当前主会话后端**不是** 2026-10-03 事故时的 Ollama 27B，而是 **Strata Flash-Next Q2_0 256K**。

| 项 | 实测值 | 来源命令 | 时间戳 |
|---|---|---|---|
| 主推理进程 | pid **4741** `/home/cx/src/Strata/engine/strata --serve` | `ps -o rss,cmd -C strata` | 2026-10-06 03:19 |
| 进程启动时间 | Tue Oct 6 02:08:53 2026 | `ps -o lstart -C strata` | 2026-10-06 03:35 |
| 视觉子进程 | pid **4735** `strata-vision` | `pgrep -a strata` | 2026-10-06 03:20 |
| Ollama 仍在跑 | pid **444** `ollama serve`，端口 11434 | `ss -ltnp` | 2026-10-06 03:27 |
| Ollama 当前加载模型 | 仅 `bge-m3:latest`，size 664,000,265 B，size_vram 664,000,265 B，context_length 8192 | `curl -s http://127.0.0.1:11434/api/ps` | 2026-10-06 04:13 |
| 27B 是否在显存 | **不在**（`/api/ps` 无 27B 条目） | 同上 | 2026-10-06 04:13 |

⇒ 2026-10-03 的「27B 换载」数字属于**已退役的运行时**，无法在当前环境复算。

---

## 二、实测数字（全部可复算）

### 2.1 strata 进程 RSS（`ps -o rss,cmd -C strata` + `/proc/<pid>/status`）

| 时间戳 | `ps` RSS | `/proc/4741/status` VmRSS | VmSwap |
|---|---|---|---|
| 03:19 | 29,324,444 KB = **27.97 GiB** | 27,292,532 kB = 26.03 GiB | 2,503,732 kB = 2.39 GiB |
| 03:22 | 25,265,272 KB = 24.09 GiB | 25,266,392 kB = 24.09 GiB | 2,604,384 kB = 2.48 GiB |
| 03:31:56 | — | 25,177,024 kB = 24.00 GiB | 3,663,820 kB = 3.49 GiB |
| 03:31:57 | — | 25,450,624 kB = 24.25 GiB | 3,581,420 kB = 3.41 GiB |
| 03:31:58 | — | 25,605,024 kB = 24.40 GiB | 3,489,260 kB = 3.33 GiB |
| 03:31:59 | — | 25,608,384 kB = 24.41 GiB | 3,382,700 kB = 3.22 GiB |
| 03:32:00 | — | 25,337,504 kB = 24.15 GiB | 3,760,620 kB = 3.59 GiB |
| 03:35:46 | 27,519,008 KB = 26.24 GiB | — | — |
| 03:46:49 | 28,769,364 KB = 27.43 GiB | — | — |
| 03:49:00 | 29,500,728 KB = 28.13 GiB | 29,501,528 kB = 28.13 GiB | 3,118,496 kB = 2.97 GiB |
| 04:01:36 | 27,190,676 KB = 25.93 GiB | 27,192,116 kB = 25.93 GiB | 3,704,236 kB = 3.53 GiB |
| 04:13:44 | 29,650,056 KB = **28.27 GiB** | 29,650,696 kB = 28.27 GiB | 3,594,556 kB = 3.43 GiB |

**结论**：strata 主进程 RSS 在 **24.0 – 28.3 GiB** 之间动态波动，同一进程 20 分钟内差 4.3 GiB。
**纪律含义**：任何 RSS 数字必须带时间戳；「strata RSS = X GB」这种单值表述本身不可复核。

辅助进程：
| 进程 | VmRSS | VmSwap | 时间戳 |
|---|---|---|---|
| 4735 `strata-vision` | 2,948 kB = 2.9 MiB | 441,120 kB = 430.8 MiB | 04:13:44 |
| 39515 `llama-server`（bge-m3 embedding，端口 38837） | 3,992 kB = 3.9 MiB | 396,640 kB = 387.3 MiB | 04:13:44 |

### 2.2 系统内存（`free -b`）

| 时间戳 | total | used | free | available | swap total | swap used |
|---|---|---|---|---|---|---|
| 03:20:04 | 37,831,729,152 B | 35,402,432,512 B | 241,950,720 B | 2,429,296,640 B | 51,539,607,552 B | 7,345,033,216 B |
| 03:35:46 | 37,831,729,152 B | 35,419,021,312 B | 703,406,080 B | 2,412,707,840 B | 51,539,607,552 B | 8,065,216,512 B |
| 03:49:00 | 37,831,729,152 B | 35,314,458,624 B | 456,146,944 B | 2,517,270,528 B | 51,539,607,552 B | 8,462,106,624 B |
| 04:13:44 | 37,831,729,152 B | 34,706,616,320 B | 742,649,856 B | 3,125,112,832 B | 51,539,607,552 B | 9,219,977,216 B |

换算（04:13:44）：total **35.23 GiB**，used **32.32 GiB**，free **0.69 GiB**，available **2.91 GiB**，swap used **8.58 GiB**。

**内存压力（`/proc/pressure/memory`）**：
- 03:31:56 `some avg10=5.73 avg60=4.08 avg300=3.15`
- 03:49:00 `some avg10=0.60 avg60=3.67 avg300=4.10`
- 04:13:44 `some avg10=1.85 avg60=3.15 avg300=3.40`

⇒ **PSI 非零**。旧定案文档「内存：cgroup PSI memory avg10 = 0；available 15.1G」是当时快照，**现已失效**，不可作为当前依据。

### 2.3 GPU（`/usr/lib/wsl/lib/nvidia-smi`，注意不在 PATH）

| 时间戳 | total | used | free | util |
|---|---|---|---|---|
| 03:21 | 24,564 MiB | 22,409 MiB | 1,730 MiB | 31% |
| 03:49 | 24,564 MiB | 22,427 MiB | 1,712 MiB | 0% |
| 04:13 | 24,564 MiB | 22,427 MiB | 1,712 MiB | 11% |

**不可复核项**：`nvidia-smi --query-compute-apps=pid,used_memory` 在本 WSL 构建返回 `[N/A]`（pid 4735 / 4741 / 39515 均无 per-process 显存值）⇒ **单进程显存归因不可复核**，只能报总量。

### 2.4 KV cache 量化档位与 `--max-context` 实际生效值（读 `/proc/4741/cmdline`）

| 参数 | 实测生效值 | 说明 |
|---|---|---|
| `--kv` | **int8** | Strata 侧 KV 量化档位（不是 q8_0） |
| `--max-context` | **262144**（256K） | 与 `/props` 的 `n_ctx: 262144` 一致 |
| `--kv-resident` | 32768 | |
| `--conversation-cache-mib` | 16384 MiB | parked budget；日志实测 arena capacity 20480 MiB |
| `--conversation-cache-slots` | 6 | |
| `--conversation-cache-min-free-mib` | 512 | |
| `--expert-cache` | 9890 slots | 引擎日志：`expert cache 9890 slots, 12.73 GiB of VRAM` |
| `--vram-reserve-mib` | 700 | |
| `--spec` / `--spec-min-p` | 4 / 0.5 | MTP 投机解码 |
| `--pool-workers` / `--pool-affinity` | 7 / auto | |
| `total_slots` | **1**（`curl -s 127.0.0.1:8080/props`） | 单序列 FIFO，非真并行 |

引擎日志实测（`/home/cx/src/Strata/strata-q2_0.log`，mtime 2026-10-06 04:13:59）：
- `the prompt path borrows 2983 CUDA0 cache slots (3.84 GiB)`
- `resident RAM: 22.75 GiB of experts in RAM, 1,485,322 exchanged with the VRAM tier, 0 blob reads from the file`
- `conversation cache: parked 143204 tokens in 2520.6 ms; parked=5 bytes=14,151,249,236 evictions=18 snapshot_bytes=3,289,293,148 reused_kv_bytes=2,161,011,840`
- KV streaming 命中率 p50 **95.63%**（n=1778）
- 专家 decode cache 命中率样本 87.0% / 85.6% / 92.2%

**注意**：`evictions=18` 与 MEMORY.md 中「parked=4 bytes=14.1 GiB evictions=0」的 2026-10-04 快照不一致 ⇒ 旧快照已失效，以本表为准。

### 2.5 启动（boot）次数

| 口径 | 实测值 | 命令 | 时间戳 |
|---|---|---|---|
| 全部 boot 记录 | **375** | `last reboot \| grep -c 'system boot'` | 2026-10-06 04:13 |
| 2026-10-03 当日 | **14** | `last reboot \| grep -c 'Oct  3'` | 2026-10-06 04:13 |
| 2026-10-06 当日 | **2** | `last reboot \| grep -c 'Oct  6'` | 2026-10-06 04:13 |

### 2.6 变体互踢（llama-server worker 启动次数）

journal 覆盖窗口：**Oct 03 12:21:27 → Oct 06 04:13:33**（更早的日志不存在 ⇒ 更早的窗口无法复算）。

| 窗口 | `-c 98304` | `-c 65536` | `-c 2048` | `-c 8192` | `-c 16384` |
|---|---|---|---|---|---|
| 2026-10-03 全天 | **51** | **50** | 22 | 1 | 0 |
| journal 全量 | 86 | 50 | 22 | 2 | 3 |

命令：`journalctl -u ollama -q --since '2026-10-03 00:00:00' --until '2026-10-04 00:00:00' | grep 'starting llama-server' | grep -oE '\-c [0-9]+' | sort | uniq -c`

补充：同一窗口内 `loading model via llama-server` 出现 **124** 次；`cudaMalloc failed` 出现 **0** 次（原「03:01 cudaMalloc OOM」不在 journal 覆盖窗口内 ⇒ 不可复核）。

### 2.7 模型磁盘体积（`ollama list` + manifest 逐层 size）

| 模型 | 实测磁盘字节 | 换算 |
|---|---|---|
| `nomic-embed-text:latest` | 274,290,656（+11,357 +17） | **261.5 MiB** |
| `qwen3.8:27b-96k` | 16,810,714,464 + 931,146,016 | 16.53 GiB |
| `bge-m3:latest` | 1,157,671,200 | 1.10 GiB（加载后 size_vram 664,000,265 = 633.2 MiB） |

命令：`python3 -c "import json;print(json.load(open('/home/cx/.ollama/models/manifests/registry.ollama.ai/library/nomic-embed-text/latest'))['layers'])"`

### 2.8 当前瓶颈定性（Strata 引擎日志，n = **1875** 条请求，窗口 2026-10-03 12:21 → 2026-10-06 04:13）

| 指标 | p50 | p90 | max |
|---|---|---|---|
| decode tok/s | **81.6** | 98.5 | — |
| prompt tokens | **127,342** | 199,295 | 255,634 |
| prefill ms | **927** | 5,834 | 309,148 |

按上下文分档（这是 thresholdRatio 决策的直接依据）：

| 上下文档 | n | 平均 prompt | 平均 read（冷） | 平均 prefill | 平均 decode |
|---|---|---|---|---|---|
| ≥ 209,715 tok（= 0.8 × 262144） | **54** | 251,296 | 103,525 | **81.8 s** | 66.7 tok/s |
| 157,286 – 209,715 tok（0.6 – 0.8 区间） | **555** | 186,020 | 2,388 | **2.4 s** | 79.1 tok/s |

- 窗口内总 prefill = **10,176.6 s**；其中 ≥0.8 档的 54 条请求消耗 **4,419.2 s = 43.4%**
- 跨过 0.8 阈值后 prefill 成本 **×34**（81.8 s vs 2.4 s）
- 冷 prefill 单价（65 条 `read > 20,000` 样本）：**694.4 ms / 1,000 read token** ⇒ **每 10K token ≈ 6.9 s**

### 2.9 压缩（compaction）实测

生效配置（来源 `~/.dsh-02/profiles/web/node_modules/@vcompany/dsh-preset-vcompany-arch/cordis.patch.yml`）：

```
headroomTokens: 4096
maxTokens: 8192
thresholdRatio: 0.8        ← 当前实测生效值仍是 0.8
```

阈值公式（`tools/sess-compaction.py:108-124`）：
`threshold = min(ratio × contextWindow, (contextWindow − maxTokens) − headroomTokens)`

对 `strata/qwen3.8-flash-next-q2_0`（contextWindow 262144，maxTokens 16384）：
- ratio 0.8 → min(209,715, 241,664) = **209,715**
- ratio 0.6 → min(157,286, 241,664) = **157,286**

会话侧实测（`tools/sess-compaction.py --json --limit 20 --min-start 1`，17 个有压缩事件的会话）：
- 1,090 轮 / **353 次压缩**（298 成功 / 46 失败）⇒ 失败率 **13.0%**，压缩频率 **0.32 次/轮**
- 本会话 `session-fa35b804-d9bb-47ac-b39c-13941bf60723`：1,397 次模型调用，compaction start 12 / summary 7 / end 11 / prune 4；摘要执行者 `strata/qwen3.8-flash-next-q2_0`；日志中最大 inputTokens **207,713**（贴近 209,715 阈值 ⇒ 0.8 档确实在触发边界）

**口径警告**：DSH 会话日志里的 `usage.inputTokens` 与引擎 `prompt tokens` 不是同一口径（本会话 inputTokens p50 = 140，引擎 prompt p50 = 127,342）。前者是增量记录，后者是真实上下文长度。**做阈值决策只能用引擎口径**（§2.8）。

---

## 三、撤回的不可复核数字（批注 #15 点名）

| 原数字 | 原出处 | 复核结果 | 处置 |
|---|---|---|---|
| **18.89 GB**（27b-96k 18.57GB + nomic 0.32GB 共存显存，eviction 0 次） | 批注 #15 / 答复 #15 / MEMORY.md:509 | **不可复核**：全仓无落盘证据；当前运行时已换为 Strata，Ollama 只加载 bge-m3（633.2 MiB），27B 不在显存，无法复现共存态 | **已撤回**，不保留原值 |
| **0.32 GB**（nomic-embed-text） | 同上 | **不可复核**：磁盘实测 274,290,656 B = **261.5 MiB**；显存占用无法复算（nvidia-smi per-process 返回 `[N/A]`） | **已撤回**；可复核的替代值 = 261.5 MiB（磁盘） |
| **×93**（`-c 98304` 93 次） | 批注 #15 / 答复 #15 | **不可复核**：journal 可复算值 = **51**（Oct 3 全天）/ 86（全 journal） | **已撤回**；替代值 51（Oct 3 窗口） |
| **×80**（`-c 65536` 80 次） | 同上 | **不可复核**：可复算值 = **50**（Oct 3 全天，全 journal 亦 50） | **已撤回**；替代值 50 |
| **11 次 boot**（当日 VM 重启） | 批注 #15 / 答复 #15 | **不可复核**：`last reboot` 可复算值 = **14**（Oct 3） | **已撤回**；替代值 14（截至 2026-10-06 04:13） |
| **GPU 23,255 / 24,564 MiB** | 批注 #15 | **不可复核**：无落盘证据；当前实测 22,427 / 24,564 MiB | **已撤回**；当前实测值见 §2.3 |
| **PSI = 0，available 15.1 G** | `docs/cog/PERF-慢的根因定案_2026-10-03.md` §3 | **已失效**：实测 PSI some avg10 0.60–5.73，available 2.41–3.13 GiB | 标注为**当时快照**，不可作当前依据 |
| **解码 41 t/s（27B@96K 地板）** | 同上 §2 | 不适用于当前运行时；当前 Strata 实测 decode p50 **81.6 t/s** | 标注适用范围 = 27B 时代 |

**FAIL 项（明确承认无法实测）**：
1. 单进程显存归因 — WSL nvidia-smi 返回 `[N/A]`，无法实测。
2. 2026-10-03 事故当时的显存/换载瞬时值 — journal 覆盖起点为 Oct 3 12:21:27，更早事件无证据；原始 journal 未落盘 ⇒ 该组数字**永久不可复核**。
3. 「eviction 0 次」这类引擎内部计数 — 当时未落盘，无法复算。

---

## 四、复算命令（任何人可复现）

```bash
# 进程 RSS
ps -o rss,cmd -C strata
grep -E 'VmRSS|VmSwap' /proc/4741/status

# 系统内存与压力
free -b
cat /proc/pressure/memory

# GPU（注意 nvidia-smi 不在 PATH）
/usr/lib/wsl/lib/nvidia-smi --query-gpu=memory.total,memory.used,memory.free,utilization.gpu --format=csv,noheader

# KV 档位 / max-context 实际生效值
tr '\0' ' ' < /proc/4741/cmdline | grep -oE '\-\-(kv|max-context|kv-resident|conversation-cache-mib|expert-cache|vram-reserve-mib|spec) [^ ]+'
curl -s http://127.0.0.1:8080/props | head -c 200

# boot 次数
last reboot | grep -c 'system boot'
last reboot | grep -c 'Oct  3'

# 变体互踢
journalctl -u ollama -q --since '2026-10-03 00:00:00' --until '2026-10-04 00:00:00' \
  | grep 'starting llama-server' | grep -oE '\-c [0-9]+' | sort | uniq -c

# 引擎 prefill/decode 分档
python3 tools/perf-qw/parse-strata-log.py

# 压缩配置与频率
python3 tools/sess-compaction.py --json --limit 20 --min-start 1
```

---

## 五、双向互引

- **本附录 → 路由决策**：`docs/cog/R-ROUT-01-后端可配置路由设计_V0.1.md` §六「阈值决策：thresholdRatio 0.8 → 0.6」——该节的实测依据全部来自本附录 §2.8 / §2.9。
- **路由决策 → 本附录**：R-ROUT-01 §六 明确指向本文件（`docs/cog/PERF-incident-appendix.md`）作为实测证据与复算命令的唯一来源。批注 #15 指出的「互引单向」问题在此闭合。

## 六、未闭环项（如实报告）

1. `thresholdRatio` 0.6 **尚未生效**：实测生效值仍为 0.8（§2.9）。生效需改 preset + 重启 3081，**待总裁 GO**（重启会断当前会话）。
2. 单进程显存归因无工具可用（FAIL，见 §3）。
3. 2026-10-03 事故原始证据件（journal 落盘 / 显存快照）不存在 ⇒ 该组归因数字只能以「已撤回」状态存档，不可再引用。
