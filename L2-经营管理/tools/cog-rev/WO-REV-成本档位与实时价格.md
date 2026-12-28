# WO-REV-成本档位与实时价格（拟答复草稿 · 待总裁确认闭环）

> 对应评审批注 **#16（中）**「成本价格可以到网站上去实时搜，或者读 API 平台的 usage」、**#38（中）**「增加 256K 档位」  
> 拟答复作者：陈小九（INF/ENG 席）  
> 状态：**拟答复草稿，待总裁确认闭环**（§15 红线：AG **不代答、不自签**——不写 verdict、不自动落格单价）  
> 复算时间：**2026-10-09 15:51 CST**  
> 真源：`reviews-site/raw/04-方案与成本.md`、`reviews-site/data/pricing.json`、`reviews-site/serve.py`（`_usage` / `_agents`）

---

## 0. 批注在问什么

| 批注 | 缺口 | 本稿交付 |
|------|------|----------|
| #16 | 评审台 remote 成本为 **—**，缺「实时价 / usage」链路 | §3 落格方案 + `tools/cog-rev/fetch-pricing.py` 草案 |
| #38 | T-04 §3.3 仅裁定 **64K / 128K**，无 **256K** 工作档 | §2 256K 现状复算 + §4 拟增档位表（**待总裁 reopen Q5 或扩 §3.3**） |

---

## 1. 复算输出

### 1.1 `pricing.json` 字段与 null 项

| 字段 | 值 | 含义 |
|------|-----|------|
| `currency` | `CNY` | 账本货币 |
| `updated` | `2026-10-07` | 上次人工更新日 |
| `models.local.input_per_m` | **0** | 本地 Strata/Ollama 边际云 API ¥0 |
| `models.local.output_per_m` | **0** | 同上 |
| `models.remote.input_per_m` | **null** | 未落格 |
| `models.remote.output_per_m` | **null** | 未落格 |

**站点行为（与 `serve.py` 一致）**：

- `GET /api/usage` → `cost.unit_price_set=false`，`cost.total=**null**`（非 0）
- `_agents()` → remote 行 `cost=**null**`，页面显示 **—**

本次复算（144 会话）：

| 口径 | 数值 |
|------|------|
| local_in / local_out | 624,382,329 / 24,669,288 |
| remote_in / remote_out | 90,941,206 / 14,857,083 |
| `cost.total` | **null** |

### 1.2 Strata 256K（8080）

| 项 | 实测 |
|----|------|
| `/health` | `status=ok`，`model=qwen3.8-flash-next-q2_0`，`**max_context=262144**`，`loaded=true` |
| `/metrics` · engine | `kv=int8`，`kv_resident=32768`，`vram_free_mib=2691`，`arena_mib=23294`，`conversation_cache_mib=16384` |
| GPU（WSL） | RTX 4090 **24564** MiB total，**21814** used，**2325** free |

### 1.3 Ollama `qwen3.8:27b*` 档位（11434）

**Modelfile `PARAMETER num_ctx`（只读 `ollama show`，未加载权重）**：

| Tag | num_ctx | 注册 |
|-----|---------|------|
| `qwen3.8:27b-16k` | 16384 | ✅ |
| `qwen3.8:27b-32k` | 32768 | ✅ |
| `qwen3.8:27b-64k` | 65536 | ✅ |
| `qwen3.8:27b-96k` | 98304 | ✅ |
| `qwen3.8:27b-128k` | 131072 | ✅ |
| `qwen3.8:27b-256k` | **262144** | ✅ |
| `qwen3.8:27b`（默认） | （未设 num_ctx，运行时由请求覆盖） | ✅ |

**当前可用性（2026-10-09 15:51）**：

| 判据 | 结果 |
|------|------|
| `/api/ps` 含 `qwen3.8:27b*` | **否**（仅 nomic-embed-text + bge-m3，合计 ~941 MiB VRAM） |
| Strata 常驻 + 27B 权重 16920 MiB | `21814 + 16920 > 24564` → **互斥，27B 各档当前均不可上卡** |
| Ollama 服务 | **alive**（`/api/tags` 返回 7 个 27b 变体） |

**Ollama 调度器 `predicted_vram`（journal，KV=`OLLAMA_KV_CACHE_TYPE=q8_0`，非破坏性）**：

| predicted_num_ctx | predicted（摘录） | 含义 |
|-------------------|-------------------|------|
| 16384 | 19.0 GiB | 独占卡时接近可载 |
| 32768 | 22.4 GiB | 独占卡时接近可载（MEMORY「22.4GB/24GB」对应 **32K 预测**，非 256K 专指） |
| 65536 | 29.2 GiB | **> 24GB 卡** |
| 131072 | 42.7 GiB | **> 24GB 卡** |
| **262144** | **journal 无记录** | 变体已创建，**未见成功加载日志**；按 128K→256K 线性外推 **>> 24GB**，独占 4090 **不宜承诺可载满 KV** |

历史：`MEMORY.md` 记 256K decode ~19 tok/s（KV q8_0），但 **本机 journal 无 `27b-256k` 加载行**；tokbench.log **无 256K 行** → 256K 性能数字 **待 TR2/总裁指定场景复测**。

---

## 2. 256K 档位现状（#38）

| 层 | 256K 状态 | 说明 |
|----|-----------|------|
| **Strata** | **已部署** | `max_context=262144`，生产会话主力（与 OpenClaw/DSH 8080 对齐） |
| **Ollama 27B** | **标签就绪、当前不可用** | `qwen3.8:27b-256k` 存在；与 Strata **显存互斥**；满 ctx 预测显存 **无 journal 成功证** |
| **T-04 文稿** | **未写入** | §3.3 Q5 仍关闭于 **64K 基线 + 128K 保留档**；#38 需 **文稿增补 + 切换机制**（见 §4） |
| **COG `config/cognition.json`** | 无 context 档键 | 仅 `budgetProfile` / inject 预算；256K 属于 **宿主模型路由**，非 C5 单键 |

---

## 3. 实时价格读取方案（#16）

### 3.1 原则

1. **单价真源**：平台**公示价目**（网页/API 文档）→ 总裁确认 → 写入 `pricing.json`。  
2. **用量真源**：已有 `subagent-routes.json`（host 插件计数）；API 响应 `usage` 仅作 **交叉校验**，不能反推单价。  
3. **失败降级**：任一步失败 → 保持 `null` → UI **—**（与现网一致，**禁止 AG 编造 CNY**）。  
4. **Cursor 族**：无稳定公开 unit-price API → **财务/Usage 导出 + 人工落格** 或扩展 schema 分 provider。

### 3.2 Provider 映射

| Provider | 价目真源 | Usage / 账单 | 写入字段 |
|----------|----------|--------------|----------|
| **deepseek-official** | [DeepSeek 定价文档](https://api-docs.deepseek.com/quick_start/pricing)（可脚本抓取，须人工核对） | `GET https://api.deepseek.com/user/balance`（需 `DEEPSEEK_API_KEY`）；对话 `usage` 在 completion 响应 | `models.remote.input_per_m` / `output_per_m`（或 TR2 拆 `models.by_provider`） |
| **cursor** / **cursor-bridge** / **cursor-sdk** | Cursor 账户 Usage / 发票 | 无统一 JSON 价目 API | 混合等价单价或分桶扩展 |
| **local**（strata/ollama） | — | — | 保持 **0**（T-04 §3.2） |

### 3.3 脚本草案

路径：**`tools/cog-rev/fetch-pricing.py`**

```bash
export NO_PROXY=127.0.0.1,localhost
python3 /home/cx/dptest/tools/cog-rev/fetch-pricing.py | python3 -m json.tool
# 总裁确认后才允许落盘（双闸：--write + DEEPSEEK_PRICING_AUTO=1）
# DEEPSEEK_PRICING_AUTO=1 python3 .../fetch-pricing.py --write
```

输出：`current` + `probes[]` + `suggested_remote`（可能全 null）+ `usage_snapshot`（`/api/usage`）。

### 3.4 与评审台闭合

```bash
# 单价落格后（总裁 jq/编辑 pricing.json）
curl -s --noproxy '*' http://127.0.0.1:8300/api/usage | python3 -c "import sys,json; c=json.load(sys.stdin)['cost']; print(c)"
# 期望：unit_price_set=True, total=<number>
```

---

## 4. 拟增「上下文档位」表（供总裁改 T-04 §3.3）

> **不代总裁关闭 Q5**；下表为 #38 的**拟增补**，与 Strata/Ollama 真源对齐。

| 工作档 | 宿主 | 窗口 | 注入预算（沿用 §3.2） | 互斥 / 备注 |
|--------|------|------|------------------------|-------------|
| baseline | Ollama `27b-64k` / 历史基线 | 65536 | 4096（上限 8192） | T-04 已裁定 |
| high | Ollama `27b-128k` | 131072 | 8192 | 总裁显式切换 |
| **ultra（拟）** | **Strata** `flash-next-q2_0` | **262144** | 4096–8192（不变） | **与 Ollama 27B 互斥**；decode 见 Strata metrics / tokbench |
| **ollama-256k（拟）** | Ollama `27b-256k` | 262144 | 同左 | **仅 `llm-switch off` 独占 GPU 时尝试**；显存风险高，**非默认** |

切换机制（拟）：沿用 R-COG-16「改配置不改码」—— **DSH/OpenClaw 模型 id + Strata/Ollama 互斥脚本**（`llm-switch`），**非** `cognition.json` 单键。

---

## 5. 复算命令（一键 / 最小）

**环境**：`export NO_PROXY=127.0.0.1,localhost`；WSL GPU 用 `/usr/lib/wsl/lib/nvidia-smi`。

```bash
# A. pricing 与 usage
python3 -m json.tool /home/cx/dptest/reviews-site/data/pricing.json
curl -s --noproxy '*' http://127.0.0.1:8300/api/usage | python3 -m json.tool

# B. Strata 256K
curl -s --noproxy '*' http://127.0.0.1:8080/health | python3 -m json.tool
curl -s --noproxy '*' http://127.0.0.1:8080/metrics | python3 -c "
import sys,json; d=json.load(sys.stdin); e=d['engine']
print('max_context', e.get('max_context'), 'kv', e.get('kv'), 'vram_free_mib', e.get('vram_free_mib'))
"

# C. Ollama 27B 档位 num_ctx
for t in 16k 32k 64k 96k 128k 256k; do
  echo -n "qwen3.8:27b-$t "; ollama show qwen3.8:27b-$t --modelfile | awk '/PARAMETER num_ctx/{print $3}'
done
curl -s --noproxy '*' http://127.0.0.1:11434/api/ps | python3 -m json.tool

# D. GPU
/usr/lib/wsl/lib/nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free --format=csv,noheader

# E. Ollama 显存预测（历史 journal，不触发加载）
journalctl -u ollama -q --since '2026-08-01' | rg 'predicted_num_ctx=(16384|32768|65536|131072|262144)' | tail -20

# F. 远程单价探测（草案，stdout 仅报告）
python3 /home/cx/dptest/tools/cog-rev/fetch-pricing.py
```

相关只读大包：`bash /home/cx/dptest/tools/cog-rev/recompute-bottleneck.sh`（含互斥算术，**会短暂探 embed**）。

---

## 6. 缺口类型

| 类型 | 说明 |
|------|------|
| **配置未决** | `pricing.json` → `remote.*=null` → 成本 **—** |
| **文稿滞后** | T-04 §3.3 无 256K；#38 未闭环到 OR/C5 |
| **环境互斥** | Strata 256K 与 Ollama 27B **不能同卡** |
| **实证缺口** | Ollama `27b-256k` **无加载 journal**；256K tokbench **未落盘** |
| **工具链** | `fetch-pricing.py` 为 **草案**；Cursor 单价仍 **人工** |

---

## 7. 未解风险

1. **自动爬价误判**：公示页改版 → 脚本解析错价 → **必须人工核对 + 总裁落格**（默认不写盘）。  
2. **单一 remote 桶**：routes 含 deepseek + cursor 多 provider，**一个 input_per_m 会扭曲 ROI**（见 WO-REV-价值与ROI §6）。  
3. **256K 与 Q5**：若总裁采纳 ultra 档，需明确 **是否推翻「64K 基线」** 或仅 **Strata 会话例外**。  
4. **互斥操作**：未强制 `llm-switch` 时，AG 可能假定 27B 可用而 **实际 Strata 占卡**。  
5. **代理坑**：未设 `NO_PROXY` 时 localhost 探针 **误报不可用**（tinyproxy 500）。

---

## 8. 拟答复摘要（供总裁粘贴/改写）

> **#16 成本**：运行期本地 **¥0** 不变；remote 费用在 **`pricing.json` 单价总裁落格前为 null（显示 —）**。建议采用 **`fetch-pricing.py`** 读 DeepSeek 公示价 +（可选）balance API 校验；Cursor 走账单/Usage 人工落格；**失败永不编数字**。  
> **#38 256K**：**Strata 已 262144**；Ollama **`27b-256k` 标签在、当前与 Strata 互斥且满 ctx 显存无成功加载证**；T-04 文稿 **拟增 ultra/ollama-256k 行，待总裁确认是否 reopen Q5**。  
> **拟答复草稿，待总裁确认闭环。**

---

*路径纪律：仅 `/home/cx/dptest` 与 `/home/cx/smartag`。*
