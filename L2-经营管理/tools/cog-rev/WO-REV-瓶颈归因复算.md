# WO-REV-瓶颈归因复算（拟答复草稿 · 待总裁确认闭环）

> 对应评审批注 **#15（中）** · 锚点：曾称「nomic-embed-text（~0.32GB）会把 27B 挤出显存」
> 拟答复作者：陈小九（INF/ENG 席）
> 状态：**拟答复草稿，待总裁确认闭环**（§15 红线：AG 不代答、不自签——本文不写 verdict、不点闭环，仅提交复算与定案供总裁裁决）
> 复算时间：**2026-10-09 15:41:01 CST**

---

## 0. 复算输出（只读探针）

| 项 | 实测值 | 来源 |
|---|---|---|
| GPU | RTX 4090 **24564 MiB** total，**21815 MiB** used，**2324 MiB** free，Util **81%** | `/usr/lib/wsl/lib/nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu --format=csv,noheader` |
| Strata `/health` | `status=ok`，`model=qwen3.8-flash-next-q2_0`，`max_context=262144`，`loaded=true` | `curl -s http://127.0.0.1:8080/health` |
| Strata `/metrics` · engine | `kv=int8`，`kv_resident=32768`，`expert_slots=9890`，`expert_cache_mib=13038`，`vram_free_mib=2691`，`pool_workers=7`，`pcie_frac=0.55`，`arena_mib=23294`，`conversation_cache_mib=16384` | `curl -s http://127.0.0.1:8080/metrics` |
| Strata `/metrics` · 请求窗（n=12） | prefill p50 **11806 ms**；decode p50 **12152 ms**；output p50 **504 tok**；decode **42.1 tok/s**（p50）；冷 read（`prompt_read>2000`，n=2）**~2568 ms / 1K read ≈ 25.7 s / 10K read** | 同上 JSON 解析 |
| Ollama `/api/ps` | **nomic-embed-text** `size_vram=323150151`（**308.2 MiB**）；**bge-m3** `size_vram=664000265`（**633.2 MiB**）；合计 **~941 MiB**；**无 27B 条目** | `curl -s http://127.0.0.1:11434/api/ps` |
| 27B 权重（manifest 各 tag 一致） | **16920.0 MiB（17.74 GB）** | `sum(layer.size)` → `/home/cx/.ollama/models/manifests/registry.ollama.ai/library/qwen3.8/27b-96k`（与 `27b`/`27b-128k` 等同） |
| GPU 互斥 ledger（近条） | `strata_serving=true` 时多次 `unloaded=true` 卸载 **27b-16k** 与 **embed**（`policy=strata-first-hard`） | `tail /home/cx/dptest/reports/gpu-mutex-events.jsonl` |

**同机共存证伪（批注核心）**：在 Strata 已占 ~21.8GB 显存时，**nomic + bge 仍同时在 `/api/ps` 中且 `size_vram` 非零**——嵌入模型并未在实测瞬间「单独挤掉 27B」；27B 未加载的主因是 **整卡剩余空间不足以再容纳 ~16.9GB 权重**，而非 nomic 的 ~308MiB。

---

## 1. 「27B 能否加载」算术判断

**判据（可复算）**：令 `W_27b` = manifest 权重 MiB（本机 **16920**）；令 `F` = `min(nvidia-smi memory.free, metrics.engine.vram_free_mib)`（本次 **2324 / 2691 MiB**）。

| 判断 | 算式 | 本次结果 |
|---|---|---|
| 仅权重能否塞进当前空闲显存 | `W_27b > F` | **16920 > 2324 → 不能** |
| Strata 常驻 + 27B 权重是否超总显存 | `used + W_27b > total` | **21815 + 16920 = 38735 > 24564 → 溢出 ~14171 MiB** |
| 若仅去掉 nomic（308MiB）是否够 | `F + 308 >= W_27b` | **2324 + 308 << 16920 → 仍不能** |

结论（算术，非裁决）：**当前稳态下无法在不卸载 Strata（及释放其 arena/KV/专家缓存）的前提下加载 27B**；去掉嵌入模型只能释放 **<1GiB**，远小于 **~16.5GiB 级缺口**。

---

## 2. 当前瓶颈定案（可复算判据）

分两层：**(A) 27B 与 Strata 互斥** vs **(B) Strata 在线推理慢因**。

### (A) 27B 上不了卡 / 被互斥 — **显存容量（VRAM）主导**

| 判据 | 满足即定案为 VRAM 互斥 |
|---|---|
| R1 | `curl …/api/ps` 无 `qwen3.8:27b*` 且 `nvidia-smi memory.used` 接近 total |
| R2 | `W_27b > memory.free`（见 §1） |
| R3 | `gpu-mutex-events.jsonl` 出现 `models` 含 `27b` 且 `strata_serving=true` → `unloaded=true` |

**否定旧归因**：R2 成立时，若 embed 合计 `size_vram` **< 0.05 × W_27b**（本次 **941/16920 ≈ 5.6%**），则「nomic 挤出 27B」**不能**作为一级解释；一级解释是 **Strata 已占满单卡可用预算**。

### (B) Strata 服务中逐步延迟 — **PCIe 带宽 + MoE 专家缓存（冷 prefill）为主；KV 为配置态而非唯一瓶颈**

| 信号 | 本次 | 解读 |
|---|---|---|
| `pcie_frac` | **0.55**（Strata 对 native pack 的 DMA 默认/探测折算） | 调度假定 **显著比例权重/专家走 host↔device** |
| `expert_cache_mib` | **13038** | 专家缓存占用与冷路径相关 |
| `kv_resident` | **32768** tok（`kv=int8`） | KV **已常驻**，属容量配置，单独不足以解释「冷 read 25s/10K」 |
| 冷 prefill 单价 | **~2.6 s / 1K read**（小样本 n=2） | 与 PCIe/MoE 拉取一致；decode **~42 tok/s** 说明 decode 非唯一卡点 |

**可复算定案规则（建议总裁采纳为 §15 答复口径）**：

1. 若 **§1 不能加载** 成立 → 互斥瓶颈记 **VRAM**。
2. 若 Strata 在线且 `pcie_frac ≥ 0.5` 且冷 prefill **> 15 s / 10K read**（或 `prompt_read` 大时 `prompt_ms/read` 高）→ 推理瓶颈记 **PCIe + 专家缓存（MoE cold path）**。
3. **KV cache 常驻**（`kv_resident`、`conversation_cache_mib`）记为 **显存预算分配项**；仅当 `vram_free_mib` 长期 < 模型安全余量且 OOM/拒载出现时，才升格为「KV 挤占导致拒载」——**本次 KV 与专家缓存共存，但拒载 27B 的主因仍是 Strata 总占用，而非 KV 单独挤掉 27B**。

---

## 3. 复算命令（任何人可重跑）

**一键（推荐，只读；§2 会短暂加载 embed 做前后 GPU 差分，生产慎用）**：

```bash
bash /home/cx/dptest/tools/cog-rev/recompute-bottleneck.sh
```

**最小探针（不触发 embed 加载/卸载）**：

```bash
date '+%Y-%m-%d %H:%M:%S %Z'
/usr/lib/wsl/lib/nvidia-smi --query-gpu=name,memory.total,memory.used,memory.free,utilization.gpu --format=csv,noheader
curl -s http://127.0.0.1:8080/health | python3 -m json.tool
curl -s http://127.0.0.1:8080/metrics | python3 -m json.tool
curl -s http://127.0.0.1:11434/api/ps | python3 -m json.tool
tail -20 /home/cx/dptest/reports/gpu-mutex-events.jsonl
python3 - <<'PY'
import json, subprocess, glob, os
NVIDIA="/usr/lib/wsl/lib/nvidia-smi"
total, used, free = map(int, subprocess.run(
    [NVIDIA,"--query-gpu=memory.total,memory.used,memory.free","--format=csv,noheader,nounits"],
    capture_output=True, text=True).stdout.strip().split(","))
path = "/home/cx/.ollama/models/manifests/registry.ollama.ai/library/qwen3.8/27b-96k"
w = sum(l["size"] for l in json.load(open(path))["layers"]) / 1048576
print(f"GPU free={free} MiB  27b weights={w:.1f} MiB  can_load={w<free}  overflow_if_add={used+w-total:.1f} MiB")
PY
```

**若要实测「停 Strata 后 27B 能否上卡」**（会中断生产会话，须门禁）：

```bash
python3 /home/cx/dptest/tools/strata-quiescence-gate.py --window 300 --json
# exit 0 后再 ollama run / 加载 27b，并复跑上节 nvidia-smi + /api/ps
```

---

## 4. 缺口类型

**缺口类型 = 归因错误（嵌入模型一级背锅）+ 缺统一可复算判据表**

- 原表述将 **~0.32GB 嵌入**与 **~17.7GB 27B 权重 + Strata ~22GB 占用**混为一谈；实测 **Strata 与双嵌入可共存**，27B 缺席因 **算术上放不下**，非 nomic 单独挤出。
- 评审侧需要 **VRAM / PCIe / KV 三分法** 的可机读阈值（本文 §2），避免再出现「同一现象、不同层级归因」。

---

## 5. 未解风险

1. **未做 destructive 实验**：未在本轮停 Strata 后实测 27B 冷启动显存曲线；§1 为 **manifest + 稳态 free** 的静态算术，总裁若需「加载成功」证据须走 quiescence gate。
2. **`recompute-bottleneck.sh` §2** 会主动 `api/embed` 触发 embed 驻留——与生产 embed 流量叠加时可能短暂改变占用；最小探针不含该段。
3. **互斥策略 vs 现状**：ledger 显示 embed 曾被 `strata-first-hard` 卸载，但 **15:41 快照 embed 仍驻留**——策略/enforcer 与 ollama `keep_alive` 的竞态需 INF 与 SmartAG 对齐（不在本稿裁决）。
4. **metrics 请求窗 n=12、冷 read 仅 2 条**：prefill/PCIe 结论置信度受样本量限制；重跑应拉长观测窗或解析 `strata-q2_0.log`（脚本 §8）。

---

## 6. 拟答复摘要（供总裁粘贴/改写）

> 复算证伪「nomic-embed 把 27B 挤出显存」：**2026-10-09 15:41** Strata 占 ~21.8GB 时 **nomic+bge 仍同时在 `/api/ps`（合计 ~941MiB VRAM）**；27B 权重 manifest **~16.9GB**，当前 **free ~2.3GB**，**used+weights 溢出 ~13.8GB 量级**，去掉 nomic 仍远不够。
> **互斥瓶颈定案：显存（Strata 总占用）**；**非**嵌入一级归因。
> **Strata 在线推理瓶颈：PCIe/MoE 冷 prefill（pcie_frac=0.55，冷 read ~25s/10K）**；KV 为 int8 常驻 32K 配置，非单独拒载 27B 主因。
> 复算：`bash /home/cx/dptest/tools/cog-rev/recompute-bottleneck.sh` 或本文 §3 最小探针。

---

*路径纪律：仅 `/home/cx/dptest` 与 `/home/cx/smartag`。*
