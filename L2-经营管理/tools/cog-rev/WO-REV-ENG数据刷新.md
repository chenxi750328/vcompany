# WO-REV-ENG数据刷新（拟答复草稿 · 待总裁确认闭环）

> 对应评审批注 **#27** · 要点：刷新 ENG 原始数据须覆盖 **QW27B 以外** 的 **FLASH NEXT、Cursor** 等通道，避免评审结论走偏  
> 拟答复作者：陈小九（ENG / INF-03 席）  
> 状态：**拟答复草稿，待总裁确认闭环**（§15 红线：AG **不代答、不自签**——本文不写 verdict、不点闭环，仅提交复算数字、覆盖判据与缺口供总裁裁决）  
> 复算时间：**2026-10-09 15:51:34 CST**

---

## 1. 复算输出（真实数字，非叙述）

### 1.1 一键脚本 stdout（2026-10-09 15:50 CST）

**A) QW27B · `benchmarks/tokbench.log`**

| 模型 | n | prompt_tokens | decode mean tok/s | prefill mean tok/s |
|---|---:|---|---:|---:|
| qwen3.8:27b-64k | 2 | 42010 | 50.53 | 1836.13 |
| qwen3.8:27b-128k | 2 | 42010 | 12.54 | 957.39 |
| **64k/128k decode 比** | — | — | **4.03×** | prefill **1.92×** |

**B) FLASH NEXT · Strata `strata-q2_0.log`（脚本 A 摘要）**

| 指标 | 值 |
|---|---:|
| serve 记录总数 | 6302 |
| prompt≥20k | 5872 |
| reused>0 | 6025 / 6302（95.6%） |
| 大 prompt 命中 reused>0 | 5792 / 5872 |
| 前缀复用率（命中时）median | 99.8% |
| prefill tok/s（大 prompt）median | 152.2 |
| 全量 prefill 时延 median (s) | 1.3 |
| 未命中桶 n | 80（全量 read median 166952 tok，prefill median 76.1 s） |

**B′) FLASH NEXT · `eng-refresh-recompute2.py` 逐请求**

| 指标 | 值 |
|---|---:|
| parsed serve records | 6302 |
| 全量 prefill (reused=0) | 277 |
| 命中 (reused>0) | 6025 |
| 全局 decode tok/s median | 76.8（n=6302，p10=51.0，p90=95.5） |
| MTP draft acceptance median | 78.6% |
| prompt token p50 / p90 / max | 127596.5 / 196497 / 255634 |

**C) Cursor 通道**

| 指标 | 值 |
|---|---:|
| usage-ledger 中 cursor* 会话 | **4 / 76** |
| gateway-log.jsonl 行数 | 6（route：deepseek-flash×4，local-flash-next×2） |
| `.cursor-gw/p-*.txt` 文件数 | 7 |
| stream-json 含 `duration_ms` 可解析条数 | **0** |

**D) 跨后端对照（脚本结论行）**

- QW27B 64k→128k decode 退化：**4.03×**（K2 #1 区间 3.6–4.4× 内）  
- FLASH NEXT decode median（脚本 A 旧 regex）：None；脚本 B：**76.8 tok/s**  
- Cursor 原始 timing 记录：**0 条**

### 1.2 ENG 账本多通道计数（`usage-ledger.jsonl`，n=76）

| backend | 会话条数 |
|---|---:|
| ollama | 28 |
| strata | 22 |
| deepseek-official | 18 |
| flash-next | 3 |
| cursor-bridge | 2 |
| cursor | 2 |
| (null) | 1 |

| model（top） | 条数 |
|---|---:|
| qwen3.8-flash-next-q2_0 | 22 |
| qwen3.8:27b-64k | 19 |
| deepseek-flash | 12 |
| deepseek-v4-flash | 6 |
| qwen3.8:27b-96k | 5 |
| cursor-grok-4.6-high | 2 |
| cursor-grok-4.6-xhigh | 1 |
| cursor-auto | 1 |
| qwen3.8:27b-128k | 1 |

### 1.3 `routing-decisions.jsonl` · provider 调用 / 失败

| 路径 | 行数 | provider 分布 | 失败条数 |
|---|---:|---|---:|
| `/home/cx/dptest/reviews-site/data/routing-decisions.jsonl` | 1 | strata: 1 | **0**（schema 无 error/failed 字段） |
| `/home/cx/smartag/data/routing-decisions.jsonl` | 2 | deepseek-official: 1，strata: 1 | **0**（同上） |

**失败次数不可从 routing-decisions 直接复算**；字段集合仅为：`tier, by, ambiguous, provider, model, ts`（+ smartag 侧 `confidence, reason`）。

**旁路失败样本（非 routing-decisions，供 ENG 远程/本地路由对照）** · `reviews-site/data/calibration.jsonl`（n=88）：

| backend | 总条数 | 含 `error` 条数 |
|---|---:|---:|
| local | 30 | 2 |
| flash | 29 | 0 |
| pro | 29 | 0 |

### 1.4 真源文件水位（wc -l / mtime）

| 真源 | 行数 | mtime (CST) |
|---|---:|---|
| `benchmarks/tokbench.log` | 4 | 2026-09-03 15:33:24 |
| `/home/cx/src/Strata/strata-q2_0.log` | 48153 | **2026-10-09 15:51:10** |
| `reviews-site/data/usage-ledger.jsonl` | 76 | （未单独 stat） |
| `reviews-site/data/gateway-log.jsonl` | 6 | — |
| `reviews-site/data/routing-decisions.jsonl` | 1 | 2026-10-05 14:18:02 |
| `tools/cog-rev/probe-store.jsonl` | 4 | （嵌入探针向量，**非**吞吐基准） |

### 1.5 门禁快照（只读）

`python3 /home/cx/smartag/scripts/qa-baseline-run.py --tier ci` → **exit 1**，`tier=ci gates=13 failed=1`，失败门：**CLOSURE**（高 severity 未闭环 `[5, 12, 30, 31]`）。  
`/home/cx/smartag/data/gate-results.jsonl` 行数：**66**（最近 ts 含 2026-10-09T13:03:34+08:00）。

---

## 2. 覆盖 / 缺失矩阵（批注 #27 对齐）

| 通道 / 模型 | 当前 ENG 原始真源 | 覆盖状态 | 样本量 |
|---|---|---|---:|
| QW27B（ollama 稠密 27B） | `benchmarks/tokbench.log` | **有，但陈旧** | n=4（每档 2） |
| FLASH NEXT（Strata MoE） | `strata-q2_0.log` | **有，活跃刷新** | serve n=6302 |
| Cursor（CLI/桥/SDK） | `usage-ledger` + `.cursor-gw` + `gateway-log` | **部分**：会话/路由有，**timing 原始 NDJSON 缺失** | ledger 4；timing **0** |
| Strata（路由账本） | `routing-decisions.jsonl` + usage-ledger | **极薄** | routing **1**（dptest） |
| 远程 DeepSeek 等 | usage-ledger + calibration + gateway-log | **分散，未进 eng-refresh 脚本** | official 18；calibration 88 |
| llama-server :8092 直连 Flash-Next | 未纳入现有脚本 | **未复算** | — |
| `probe-store.jsonl` | 嵌入写入探针 | **非 ENG 吞吐域** | 4 |

---

## 3. 数据覆盖判据（草案）

每条结论须同时满足：**可指向单一真源路径、可复算命令、样本量 n、真源 mtime 或采样 ts**。不满足则标 **「未复算」**。

| ID | 结论 | 样本来源 | n | 时间戳 / mtime | 复算状态 |
|---|---|---|---:|---|---|
| C1 | QW27B 128K 相对 64K decode 退化约 **4.03×**（同 prompt 42010） | `benchmarks/tokbench.log` | 4 | mtime **2026-09-03** | **已复算**（脚本 A） |
| C2 | FLASH NEXT 在线 serve 样本 **6302** 条，全局 decode median **76.8 tok/s** | `strata-q2_0.log` | 6302 | mtime **2026-10-09 15:51** | **已复算**（脚本 A+B） |
| C3 | FLASH NEXT 前缀复用命中占 serve **95.6%**（6025/6302） | 同上 | 6302 | 同上 | **已复算** |
| C4 | Cursor 通道有 usage 会话但 **无** 可解析 `duration_ms` 原始流 | `.cursor-gw/p-*.txt` | 7 文件 / **0** timing | 文件 Sep–Oct 2026 | **已复算（证伪 timing 覆盖）** |
| C5 | `routing-decisions` 不能支撑 provider 失败率 | dptest + smartag 两路径 | 1 + 2 | 2026-10-05 等 | **已复算（账本过薄 + 无 fail 字段）** |
| C6 | 远程 DeepSeek 在 usage-ledger 有 **18** 条 official 会话 | `usage-ledger.jsonl` | 76 总 / 18 远程 | **未复算** mtime | **已复算（计数）**；与 K2 窗口档位对照 **未复算** |
| C7 | 校准集 local 后端 HTTP 400 失败 **2/30** | `calibration.jsonl` | 88 / 2 fail | **未复算**逐条 ts | **已复算（旁路）** |
| C8 | Cursor subagent 墙钟 / cacheRead 分布（MEMORY 口径） | journal / stream-json | — | — | **未复算**（本 WO 未跑 journal 探针） |
| C9 | 8092 llama-server Flash-Next-UD 解码 tok/s | 进程日志 / completion API | — | — | **未复算** |

**总裁采纳建议（判据层，非 AG 裁决）**：凡引用 K2「窗口档位决定速度」类结论，必须至少绑定 **C1 + C2** 双真源；仅 C1 时只能论述 **QW27B**，不能外推 FLASH NEXT / Cursor。

---

## 4. 复算命令（任何人可重跑）

```bash
# 采样时间戳
date '+%Y-%m-%d %H:%M:%S %Z'

# 批注 #27 规定的一键 ENG 刷新（QW27B + FLASH NEXT + Cursor 三后端）
python3 /home/cx/dptest/tools/cog-rev/eng-refresh-recompute.py
python3 /home/cx/dptest/tools/cog-rev/eng-refresh-recompute2.py

# 真源行数 / 时间
wc -l /home/cx/dptest/benchmarks/tokbench.log \
  /home/cx/src/Strata/strata-q2_0.log \
  /home/cx/dptest/reviews-site/data/usage-ledger.jsonl \
  /home/cx/dptest/reviews-site/data/gateway-log.jsonl \
  /home/cx/dptest/reviews-site/data/routing-decisions.jsonl \
  /home/cx/dptest/tools/cog-rev/probe-store.jsonl
stat -c '%y %n' /home/cx/dptest/benchmarks/tokbench.log /home/cx/src/Strata/strata-q2_0.log

# usage-ledger 多通道计数
python3 - <<'PY'
import json
from collections import Counter
from pathlib import Path
rows = [json.loads(l) for l in Path("/home/cx/dptest/reviews-site/data/usage-ledger.jsonl").read_text().splitlines() if l.strip()]
print("total", len(rows))
print("backend", dict(Counter(r.get("backend") for r in rows)))
print("model top", Counter(r.get("model") for r in rows).most_common(12))
PY

# routing-decisions：各 provider 次数（失败字段不存在 → failures=0）
python3 - <<'PY'
import json
from collections import Counter
from pathlib import Path
for path in (
    "/home/cx/dptest/reviews-site/data/routing-decisions.jsonl",
    "/home/cx/smartag/data/routing-decisions.jsonl",
):
    p = Path(path)
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []
    print(path, "lines", len(rows), "provider", dict(Counter(r.get("provider") for r in rows)))
    print("  failures (error/failed/ok=false):", sum(1 for r in rows if r.get("error") or r.get("failed") or r.get("ok") is False))
PY

# calibration 旁路失败（非 routing-decisions）
python3 - <<'PY'
import json
from collections import Counter
from pathlib import Path
rows = [json.loads(l) for l in Path("/home/cx/dptest/reviews-site/data/calibration.jsonl").read_text().splitlines() if l.strip()]
print("calibration total", len(rows), "backend", dict(Counter(r.get("backend") for r in rows)))
err = [r for r in rows if r.get("error")]
print("errors", len(err), "by backend", dict(Counter(r.get("backend") for r in err)))
PY

# Cursor 原始落盘是否含 duration_ms（当前预期 0）
python3 - <<'PY'
import json
from pathlib import Path
n = 0
for p in Path("/home/cx/dptest/.cursor-gw").glob("p-*.txt"):
    for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        if "duration_ms" in line:
            n += 1
print("lines mentioning duration_ms:", n)
PY

# 门禁（smartag）
python3 /home/cx/smartag/scripts/qa-baseline-run.py --tier ci; echo exit=$?
wc -l /home/cx/smartag/data/gate-results.jsonl
```

---

## 5. 缺口类型（供总裁排期）

| 类型 | 说明 |
|---|---|
| **G1 样本陈旧** | `tokbench.log` 仅 4 行、mtime **2026-09-03**，不足以代表当前 Ollama/互斥态 |
| **G2 账本截断** | `routing-decisions.jsonl` 合计 **3** 行（dptest 1 + smartag 2），无法算 provider 份额 / 失败率 |
| **G3 Schema 缺口** | routing 决策行**无** failure/error；失败只能旁路 calibration，**不能**与路由一一对应 |
| **G4 Cursor 原始 timing 缺失** | `.cursor-gw` 现为 prompt 文本 dump，**非** stream-json NDJSON → eng-refresh 脚本 C 段 timing=0 |
| **G5 脚本覆盖偏置** | `eng-refresh-recompute.py` **未** ingest usage-ledger / calibration / 远程 DeepSeek → 易「只看 QW27B+Strata 日志」 |
| **G6 通道未纳入** | llama-server :8092、DSH `subagent_cursor` journal 未在本 WO 复算 |
| **G7 探针误用风险** | `probe-store.jsonl`（n=4）是嵌入写入探针，**不能**当 ENG 吞吐证据 |

---

## 6. 未解风险（不复算为 PASS）

1. **评审走偏风险**：若 K2 / OR 仍仅引用 **C1（QW27B n=4）** 而忽略 **C2（FLASH NEXT n=6302）**，会把「128K 窗口档位惩罚」错误推广到 MoE / 云端路径。  
2. **Cursor 延迟口径真空**：ledger 有 4 会话，但 **无 duration_ms 真源** → 任何 Cursor「秒级 / 墙钟」结论均为 **未复算** 或 MEMORY 口述，不能进闭环证据链。  
3. **路由失败不可审计**：routing 账本无 fail 字段 + 样本 **≈0** → escalation / fallback 率 **不可统计**（与 TR1 OR 验收口径冲突）。  
4. **门禁 CLOSURE 未过**：高 severity **#5,#12,#30,#31** 仍 open，ENG 数据刷新**不能**替代 VP/总裁闭环签字。  
5. **Strata 探针瞬时异常**：复算时 `curl :8080/health` 返回 HTML 非 JSON（2026-10-09 15:51）→ 在线 health 断言需总裁指定端口/反代后再复算（本条 **未复算** Strata 可用性 PASS/FAIL）。

---

## 7. 拟答复摘要（供总裁粘贴批注 #27，非 AG 代答）

1. **已刷新复算**：FLASH NEXT **6302** serve 条（log mtime 今日）；QW27B tokbench **仍仅 4 条（2026-09-03）**。  
2. **Cursor**：usage **4** 条有，**timing 原始 0 条**——批注要求的 Cursor ENG 原始 timing **尚未落盘**。  
3. **routing-decisions**：provider 调用 dptest **strata×1**、smartag **deepseek-official×1 + strata×1**；**失败次数不可复算**（无字段 + n≈0）。  
4. **建议动作（需总裁/VP 拍板，非 AG 自签）**：① 重跑 tokbench 扩 n；② 网关恢复 stream-json 落盘含 `duration_ms`；③ 修复 routing 账本 append + 增加 `ok/error`；④ 将 usage-ledger / calibration 纳入 `eng-refresh-recompute.py` 第 E/F 段。

---

*文档路径：`/home/cx/dptest/tools/cog-rev/WO-REV-ENG数据刷新.md`*
