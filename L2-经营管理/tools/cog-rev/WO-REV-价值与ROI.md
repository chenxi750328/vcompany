# WO-REV-价值与 ROI（拟答复草稿 · 待总裁确认闭环）

> 对应评审批注 **#30（高）**「这个价值没看懂，收益到底是啥？」、**#39（中）**「只有成本，收益呢？终极比较是 ROI」  
> 拟答复作者：MKT 席（本稿由 ENG 陈小九代起草复算与口径表，**不代答、不自签**）  
> 状态：**拟答复草稿，待总裁确认闭环**  
> 复算时间：**2026-10-09 15:44 CST**  
> 真源：`reviews-site/raw/04-方案与成本.md`、`reviews-site/data/pricing.json`、`reviews-site/data/subagent-routes.json`

---

## 0. 批注在问什么（口径对齐）

| 批注 | 缺口 | 本稿交付 |
|------|------|----------|
| #30 高 | 方案表只有「钱恒 ¥0 / 三货币」，**价值叙事不可核对** | 收益三指标 + 每项**可复算判据**（§2） |
| #39 中 | 缺 **ROI 终极比较** | ROI 公式 + 分子分母表（§3）；远端单价未落格时分母/分子如何处理（§4） |

**§15 红线**：本文为拟答复草稿；**verdict / 闭环签字由总裁完成**，AG 不代答。

---

## 1. 成本侧复算（当前口径）

### 1.1 `pricing.json` 冻结口径

| 桶 | `input_per_m` | `output_per_m` | 账本行为 |
|----|---------------|----------------|----------|
| `models.local` | **0** | **0** | Strata / Ollama / flash-next 等本地 provider 的 `cost` 恒为 **0**（边际云 API ¥0；电费/折旧见 note，**不进本表**） |
| `models.remote` | **null** | **null** | `reviews-site` **`/api/usage` → `cost.total` = null**；agents 表成本列显示 **—**（不编数字） |

复算命令：

```bash
python3 -m json.tool /home/cx/dptest/reviews-site/data/pricing.json
export NO_PROXY=127.0.0.1,localhost
curl -s --noproxy '*' http://127.0.0.1:8300/api/usage | python3 -m json.tool
```

### 1.2 实际 token 账本（host 插件真源 `subagent-routes.json`，与 `serve.py::_usage` 同式）

| 口径 | 数值（2026-10-09 15:44 `/api/usage`） |
|------|--------------------------------------|
| 会话数 | 137 |
| **local_in / local_out** | **624,374,541 / 24,661,878** |
| **remote_in / remote_out** | **90,851,209 / 14,840,971** |
| **remote 云 API 费用** | **null**（因 `remote.input_per_m` 未落格） |
| 本地运行期云 API 费用 | **¥0**（与 T-04 §3.2 一致） |

**已发生 remote 费用（单价落格后一键复算）**：

```text
cost_remote_CNY = remote_in/1e6 * remote.input_per_m + remote_out/1e6 * remote.output_per_m
```

Python 一行（与站点同式）：

```bash
python3 - <<'PY'
import json
p=json.load(open("/home/cx/dptest/reviews-site/data/pricing.json"))
r=json.load(open("/home/cx/dptest/reviews-site/data/subagent-routes.json"))
LOCAL={"strata","ollama","local","flash-next"}
rin=rout=tin=tout=0
for x in r:
    i,o=x.get("inputTokens") or 0,x.get("outputTokens") or 0
    if x.get("provider") in LOCAL: tin+=i; tout+=o
    else: rin+=i; rout+=o
m=p["models"]["remote"]; pin,pout=m["input_per_m"],m["output_per_m"]
print("remote_in",rin,"remote_out",rout,"cost", None if pin is None else round(rin/1e6*pin+rout/1e6*pout,2))
PY
```

### 1.3 本地模型：吞吐与显存（可复算）

**环境注意**：本机 `curl` 若走 tinyproxy，访问 `127.0.0.1` 会失败；探针须 `export NO_PROXY=127.0.0.1,localhost` 且 `curl --noproxy '*'`。

| 项 | 本次实测 | 来源 |
|----|----------|------|
| GPU | RTX 4090 **24564 MiB** total，**21813 MiB** used，**2326 MiB** free，Util **24%**（快照时刻 decode 间隙） | `nvidia-smi` |
| Strata 模型 | `qwen3.8-flash-next-q2_0`，`max_context=262144`，`loaded=true` | `GET http://127.0.0.1:8080/health` |
| Strata 显存结构 | `vram_free_mib=2691`，`arena_mib=23294`，`expert_cache_mib=13038`，`kv=int8`，`kv_resident=32768`，`conversation_cache_mib=16384` | `GET http://127.0.0.1:8080/metrics` → `engine` |
| Strata 吞吐（metrics 窗 **n=12**） | decode **p50 42.85 tok/s**（30.1–47.2）；prefill **p50 11805 ms**；`hit_rate` **p50 0.881**；冷 read（`prompt_read>2000`，n=2）**~1420 ms / 1K read** | 同上 → `requests[]` |
| Strata 基准吞吐（受控短输出） | single **101.45 tok/s**（400 out）；4 并发 aggregate **77.45 tok/s** | `tools/concurrency-overlap-result.json` · backend=strata |
| Ollama `/api/ps` | **nomic-embed-text ~308 MiB VRAM** + **bge-m3 ~633 MiB**；**无 27B 权重条目**（与 Strata 占满卡一致） | `GET http://127.0.0.1:11434/api/ps` |
| Ollama 27B decode（历史受控，模型在卡时） | **64K 档 ~47–54 tok/s** vs **128K 档 ~12–13 tok/s**（同 **42010** prompt tok） | `benchmarks/tokbench.log` |

**一键复算**：

```bash
bash /home/cx/dptest/tools/cog-rev/recompute-roi.sh
```

---

## 2. 收益侧起草（基线 vs 目标 · 每项必须可复算）

> **基线** = 无方案 A 认知网（或 TR1 对照 C：仅 compaction，**不跨会话向量唤起**）。  
> **目标** = 方案 A（`agent/pre-step` 自动 write/recall/inject，预算硬顶 8192，本地 embed ¥0）。

| 收益维度 | 基线（可测） | 目标（可测） | 可复算判据（命令 → 期望） | 本次实测 |
|----------|--------------|--------------|---------------------------|----------|
| **① 手动沉淀次数** | 用户须显式「记住/记一笔/…」或工具 CRUD；30 轮内允许 ≥0 次人工命令 | **0** 次人工记忆命令，且每步仍有自动 `write` | `grep -cE '记住\|记一笔\|保存记忆\|/remember' tools/cog-tr2/mech/scenario-30-session.log` → **0**；`grep -c '"event":"write"' tools/cog-tr2/mech/scenario-30-trace.jsonl` → **≥1**（黄金场景 **=30**） | **0 / 30**（R-COG-01 真源） |
| **② 跨会话召回命中率** | 新会话**默认**不可语义唤起他会话 store → 相关 query 的 **inject 率 = 0** | 改写型相关 query 出现 **inject**，且 trace 含 **recall**；无关 query **skip(no_hit)** | A 类：`grep -c '"event":"inject"' scenario-30-trace.jsonl` → **≥1**（实测 **12**）；B 类：`grep -c '"reason":"no_hit"' …` → **≥1**（实测 **17**）；召回链：`grep -c '"event":"recall"' …` **= inject 计数**（实测 **12/12**）；跨会话字段：`grep -c 'session=' reviews-site/raw/scenario-30-full.log` → **30**（OR-COG-002  acceptance） | **inject 12 / recall 12**；**no_hit 17** |
| **③ Token 成本节省** | (a) 运行期云 API：全走 remote 单价；(b) 长上下文：128K 工作档 decode 慢 **3.6–4.4×**（tokbench） | (a) 方案 A 运行期 **云 API 增量 ¥0**（T-04 §3.2）；(b) 基线档 **64K+注入 p95≤8192** 控注入量；(c) 本地 token 账本内 **649M** in 未产生 remote 账单 | (a) `pricing.local.*=0` 且 COG 无云回退（R-COG-12）；(b) `python3 -c "…RESULT-marathon.json…p95"` → **A/B p95=4073 ≤8192**；(c) **反事实云支出**（单价落格后）：`(local_in+local_out)/1e6*(remote_in_m+remote_out_m)/2` — **当前 null**；(d) **时延兑换**：同 prompt 42010 tok，`tok_per_s_64 / tok_per_s_128` = **53.8/11.77 ≈ 4.57×**（`benchmarks/tokbench.log` 首行 vs 次行） | 马拉松 **p95=4073**；tokbench **4.57×**；local token **已记账、云费 null** |

**说明（回应 #30）**：T-04 的「钱恒 ¥0」是 **运行期云 API 成本**；**收益**主要是 OR 列表的三类可测行为（上表 ①②③-b/c），不是「少调几次 LLM」一句话。总裁若要把 **时延** 折成钱，须另定「总裁时间单价」——**本稿不代填**。

---

## 3. ROI 口径表（终极比较）

### 3.1 定义（拟采纳，待总裁确认）

| 符号 | 含义 |
|------|------|
| **B_cloud_avoided** | 反事实：若本地账本 token 按 remote 单价计费 → 见 §2-③(c)（**单价 null 时为 null**） |
| **B_recall** | 召回命中带来的 **重复澄清轮次减少** × 每轮 remote token 成本 — **TR2 未回填，当前仅行为证明（inject/recall 计数）** |
| **B_latency** | 选 **64K 基线档**相对 128K 的 decode 加速比 × 任务 token 量 — 行为层用 tokbench **4.57×**（非全工作负载） |
| **C_run** | T-04 运行期云 API：**0** |
| **C_capital** | 电费/折旧/GPU — **`pricing.json` note 单列，不进 ROI 分母除非总裁另批** |

**ROI（云 API 视角，单价已落格时）**：

```text
ROI_api = (B_cloud_avoided + B_recall - C_run) / max(C_run, ε)
```

当 **C_run=0** 且仅计云 API 时，分母为 0 → 站点设计为 **`cost.total=null` 而非 ∞**。**可汇报口径**：

| 场景 | 分子 | 分母 | 本次 |
|------|------|------|------|
| **已发生 remote 实际支出** | — | — | **null**（缺单价） |
| **本地 token 反事实云化** | 见 §2-③(c) | 同左需单价 | **null** |
| **行为 ROI（无钱）** | inject/recall 达标 + 手动 0 + 注入 p95≤8192 | 无 | **①②③ 判据均 PASS（scenario-30 / marathon 真源）** |

### 3.2 三方案一眼 ROI 相关列（对齐 T-04 §4，补「收益可测性」）

| 维度 | **A · 自动认知网** | **B · 主动协议（排除）** | **C · Compaction 增强** |
|------|-------------------|-------------------------|-------------------------|
| 运行期云 API | **¥0** | 若走云记忆则破 K14（排除） | **¥0** |
| 收益可复算项 | ①②③ 均有命令级判据 | ① 失败（显式沉淀）② 无默认跨会话 | ② **跨会话=0**（机制缺） |
| ROI 可闭合 | 行为闭合；**钱闭合待 remote 单价** | 不进入比较 | 仅降级出口，**非基线 ROI** |

---

## 4. 远程单价缺失：实时读取与落格 `pricing.json`

**缺口类型 = 配置未决（`remote.*=null`）+ 多 provider 无统一公开价 API**

| Provider | 建议真源 | 端点 / 方法 | 写入 `pricing.json` 字段 |
|----------|----------|-------------|---------------------------|
| **deepseek-official** | 平台公示价 + 响应 `usage` | 价目：[DeepSeek 开放平台定价](https://platform.deepseek.com/api_docs/pricing)；调用：`POST https://api.deepseek.com/chat/completions` 响应体 `usage`（`prompt_tokens`/`completion_tokens`）用于 **校验累计**，非自动价目 | 总裁确认后写 `models.remote.input_per_m` / `output_per_m`（CNY/百万 tok）；可按 model 拆行（扩展 schema 需 TR2） |
| **cursor** / **cursor-bridge** / **cursor-sdk** | 无稳定公开 unit-price API | 真源：`reviews-site/data/subagent-routes.json` 的 token 计数 + **Cursor 账单/Usage 导出**（人工或财务 CSV） | 由总裁/财务落格 **混合等价单价** 或分 provider 扩展 JSON |
| **聚合策略（评审台）** | 单一 `remote` 桶 | 脚本读 routes → 按 provider 分组 token → 仅当 **所有 remote 子路由单价齐备** 才求 weighted avg 写入 | 与 `serve.py` 一致：`input_per_m` **非 null 且** `output_per_m` **非 null** 时 `/api/usage.cost.total` 才出数 |

**建议落格流水线（拟稿，不自动改价）**：

```bash
# 1) 刷新 token 账本（host 插件已有则跳过）
curl -s --noproxy '*' http://127.0.0.1:8300/api/usage | tee /tmp/usage-snapshot.json

# 2) 人工/半自动：DeepSeek 价目 → 编辑 pricing.json（示例结构，数字须总裁确认）
#    jq '.models.remote.input_per_m = <CNY> | .models.remote.output_per_m = <CNY> | .updated = "<ISO date>"' ...

# 3) 验证闭合
curl -s --noproxy '*' http://127.0.0.1:8300/api/usage | jq '.cost.unit_price_set, .cost.total'
```

可选增强：cron 调用 DeepSeek **仅 usage 汇总**（自建 `tools/reviews-sync-remote-usage.py`）与 routes 交叉核对 — **单价仍人工落格**，避免 AG 自签。

---

## 5. 缺口类型（汇总）

| 类型 | 说明 |
|------|------|
| **配置未决** | `pricing.json` → `remote.*=null` → 成本列 **—**，**ROI 钱分子 null** |
| **叙事未绑判据** | T-04 原稿强调三货币成本，**未并列 OR  acceptance 命令**（本稿 §2 已绑） |
| **TR2 占位** | `B_recall` 的「少 N 轮 remote 对话」、磁盘年容量、精确 inject 最优点 — **数值仍 TR2** |
| **环境代理坑** | 未设 `NO_PROXY` 时 localhost 探针误报「服务不可用」 |

---

## 6. 未解风险

1. **token 账本 ≠ COG 插件独占**：`subagent-routes.json` 含全 DSH 会话，**B_cloud_avoided 会高估/混合**非 COG 流量；COG 专属 ROI 须 TR2 按 session 标签过滤。  
2. **Strata metrics 窗仅 n=12**：吞吐/冷 prefill 随负载波动；ROI 中 **B_latency** 应以 tokbench + 总裁场景重测为准。  
3. **27B 未在 Ollama ps**：tokbench 为历史在卡测量；当前稳态 **Strata 占满 VRAM**，与 T-04「64K 基线」并存但 **物理互斥**（见 WO-REV-瓶颈归因复算）。  
4. **Cursor 单价**：无 API 时 **remote 桶只能是混合估算**，财务未确认前 **不得写入 pricing.json**（§15）。

---

## 7. 拟答复摘要（供总裁粘贴/改写）

> **成本**：运行期云 API 按 T-04 **¥0**；评审台 **`remote` 单价未落格**，故 **`/api/usage` 总费用为 null（显示 —）**，不是零支出隐瞒。  
> **收益（可复算）**：① 30 轮场景 **手动记忆命令 0**、自动 **write 30**；② 跨会话 **recall/inject 各 12**、无关 **no_hit 17**；③ 注入 **p95 4073≤8192**、64K 对 128K decode **~4.6×**（tokbench）。  
> **ROI**：行为判据已闭合；**钱 ROI 待 `pricing.json` remote 单价总裁落格** 后按 §3 公式一键复算（`recompute-roi.sh`）。  
> **拟答复草稿，待总裁确认闭环。**

---

*路径纪律：仅 `/home/cx/dptest` 与 `/home/cx/smartag`。*
