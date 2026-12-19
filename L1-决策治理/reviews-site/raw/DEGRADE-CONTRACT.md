# 认知层降级契约 · DEGRADE-CONTRACT

> 落实评审批注 #5（高 severity）：「召回未中时给决策层提示」此前**无任何落地文件**。
> 撰写者：陈小九。状态：**契约已定，已实现，实测结果见 §5；真模型复测 + streak 语义边界见 §6**（见 `smartag/data/wo-registry.jsonl`）。

## 1. 现状（实测）

`plugins/cognition/index.js` 的 skip 语义（真实代码位置）：

| 条件 | 行为 | 代码位置 |
|---|---|---|
| 无命中 | `skip(no_hit)` | L650 / L662 / L675 / L680 |
| 检索 >200ms | `skip(timeout)` | L31 |
| 嵌入不可用 | `skip(embedding_unavailable)` | L31 |
| store 损坏 | `skip(store_error)` | L32 |
| `enabled=false` | 静默 | L32 |

**缺口**：`no_hit` 只落 trace，决策层（编排/路由）不感知「召回不足」。

## 2. 契约定义

召回未中时，认知层必须产出**可机读**的降级信号，而非仅静默 skip：

```json
{
  "recall": {
    "status": "no_hit",
    "pool": 12,
    "threshold": 0.65,
    "why": "budget" | "empty_query" | "threshold",
    "consecutiveNoHit": 3,
    "hint": "认知层召回不足，建议决策层不依赖记忆注入"
  }
}
```

规则：
1. 每次 `no_hit` 递增 `consecutiveNoHit`；任何一次命中归零。
2. `consecutiveNoHit >= 3` → 写 `hint` 字段，并落 `logs/cognition/degrade.jsonl`。
3. 决策层读取该文件；**不注入不阻塞**（INV-5 fail-closed：降级不改变宿主步完成）。
4. 阈值与开关在 `config/cognition.json`：`noHitHintThreshold`（默认 3）、`noHitHintEnabled`（默认 true）。

## 3. 验收标准（可机械验证）

| # | 判据 | 命令 |
|---|---|---|
| A1 | 连续 3 次 no_hit 后 `degrade.jsonl` 出现 hint 行 | `jq -e '.consecutiveNoHit >= 3 and .hint != null' logs/cognition/degrade.jsonl` 退出码 0 |
| A2 | 命中后计数归零 | 测试断言 `consecutiveNoHit == 0` |
| A3 | 降级不阻塞宿主步 | 测试断言宿主步返回非空 |
| A4 | 开关关闭时不写文件 | `noHitHintEnabled=false` → `wc -l degrade.jsonl` = 0 |
| A5 | **生产路径现状留痕（如实）** | 复算 `ls /home/cx/.dsh-02/logs/cognition` → **不存在**（实测 2026-10-06）。代码路径正确：`plugins/cognition/index.js` L77 `tracePath:'$DSH_HOME/logs/cognition'`，L620-621 `mkdirSync(recursive)` + `appendFileSync`；缺口在**挂点**不在代码：`grep -rn "cognition" /home/cx/.dsh-02/profiles/` = 0 命中。隔离复现：`DSH_HOME=/tmp/cog-prod-sim node harness.mjs cfg.json`（真 bge-m3 @11434，4 步 no_hit）→ 生成 `/tmp/cog-prod-sim/logs/cognition/degrade.jsonl`（2 行，`consecutiveNoHit` 3/4，`hint` 非空）。⇒ A1–A4 在隔离环境可复算，在生产挂点上尚未生效。 |
| A6 | 真模型复测可复算 | `python3 /home/cx/dptest/tools/cog-tr2/mech/degrade-contract-real-test.py` → exit 0，汇总 PASS=37 FAIL=0（真 OLLAMA 127.0.0.1:11434 / `bge-m3` / dim 1024，无 mock；校验 AG live 复跑一致） |

## 4. 边界

- 本契约不改变注入语义，只增加**可观测信号**。
- 与批注 #11 的 `model_mismatch` 边界并列：`skip` reason 枚举扩展为 `no_hit | timeout | embedding_unavailable | store_error | model_mismatch`。

## 5. verdict（留空）

**实现状态：已实现，实测结果**（2026-10-06，陈小九）

落地件：
- `config/cognition.json`：新增 `noHitHintThreshold=3`、`noHitHintEnabled=true`（C5 键集 11→13；插件 `BUILTIN` 同步兜底）
- `plugins/cognition/index.js`：进程内 `degradeState.consecutiveNoHit`；`no_hit` 递增、命中归零；达到阈值写 `logs/cognition/degrade.jsonl`（路径 = `tracePath` 目录）；写失败仅 warn，不注入不阻塞（INV-5 fail-closed）
- 测试：`tools/cog-tr2/mech/degrade-contract-test.py`（零 LLM、零云端，本地确定性 mock embed 11781）
- 实测日志：`tools/cog-tr2/mech/degrade-contract-run.log`

实测结果（2026-10-06 07:3x，退出码 0，PASS=21 FAIL=0）：

| # | 判据 | 实测 | 结果 |
|---|---|---|---|
| A1 | 连续 3 次 no_hit 后 `degrade.jsonl` 出现 hint 行 | 计数序列 1→2→3；第 3 行 `recall.consecutiveNoHit=3`、`hint="认知层召回不足，建议决策层不依赖记忆注入"`；契约字面 `jq -e '.consecutiveNoHit >= 3 and .hint != null'` rc=0 | ✅ |
| A2 | 命中后计数归零 | 命中步后 `_internal.degradeState.consecutiveNoHit == 0`；命中后再 2 次 no_hit 仍只有 1 行（计数 1→2 < 3） | ✅ |
| A3 | 降级不阻塞宿主步 | 3 个 no_hit 步均返回 `kind=enter`、`messages` 非空、无 `[COG` 注入；另构造「degrade.jsonl 被同名目录占用」写失败 → 仍返回宿主 decision 并 warn | ✅ |
| A4 | 开关关闭时不写文件 | `noHitHintEnabled=false` × 5 次 no_hit → `degrade.jsonl` 行数 0（计数仍 5，只是不落盘） | ✅ |
| A5（附加） | 阈值可配置 | `noHitHintThreshold=2` → 第 1 次不写、第 2 次写 | ✅ |

**判据口径勘误（留痕，不改结论）**：§2 的信号是嵌套对象 `{"recall":{...}}`，而 §3 A1 的 jq 表达式作用于**顶层**（`.consecutiveNoHit`）。实现按 §2 嵌套为准，同时在行内镜像顶层 `consecutiveNoHit`/`hint`，使字面 jq 判据与嵌套判据**同时**成立；权威字段仍是 `recall`。另：`pool` 口径取「本步被考察的 active 候选数」（§2 示例 pool=12），`why` 枚举补 `empty_pool`（空池场景，原枚举 budget|empty_query|threshold 未覆盖）。

| 项 | verdict | 签字 |
|---|---|---|
| 契约可采纳 | ☐ Go ☐ No-Go | ______ |
| 实现排期 | ☐ Go ☐ No-Go | ______ |

> 签字栏留空：按 §15 不自签，待总裁/主编裁决。

## 6. streak 语义边界（实测）

> 实测件：`tools/cog-tr2/mech/degrade-contract-real-test.py` —— **真模型端到端**：OLLAMA `127.0.0.1:11434` / `embedModel=bge-m3` / `dim=1024`（本文件不起任何 mock 端点）。
> 实测日志：`tools/cog-tr2/mech/degrade-contract-real-run.log`（2026-10-06 08:3x，PASS=33 FAIL=0）。
> 本节只记录实测事实，**不裁决口径**。

### 6.1 当前实现的确切语义（代码锚点 + 实测数字）

代码锚点（`plugins/cognition/index.js`）：
- L574 `const degradeState = { consecutiveNoHit: 0 }; // 进程内计数（宿主重启归零）`
- 递增 `noteNoHit()` L595–625；归零 `resetNoHitStreak()` L587；落盘路径 `degradeFile()` L583（= `tracePath` 目录下的 `degrade.jsonl`）

| # | 实测场景 | 实测数字 | 结论 |
|---|---|---|---|
| B1 | **同一 store + 同一 tracePath，两个独立进程各跑 2 次 no_hit** | pid 165251 → `[1,2]`；pid 165367 → `[1,2]`；`degrade.jsonl` **行数 0** | 跨进程不合并：4 次 no_hit 不触发阈值 3 |
| B2 | 同一 store，单进程 3 次 no_hit（对照组） | `[1,2,3]` → 1 行 | 进程内计数有效 |
| B3 | 进程 A 跑 2 次后退出，进程 B 跑 1 次 | A `[1,2]` → B `[1]`；行数 0 | 宿主重启归零 |
| B3b | 进程 A 跑 3 次（已写 1 行 hint）后退出，进程 B 跑 1 次 | B `[1]`（不是 4）；行数仍 1 | 归零 + 不合并 |
| B4 | 进程 1 写入事实，进程 2 命中该事实（真 cos 0.9516，注入 1 条） | store 3 行持久；进程 2 streak 从 0 起 | **store 跨进程持久，streak 不持久**（两个生命周期） |
| B5 | 同进程内三个不同 sessionId 各 1 次 no_hit | `[1,2,3]` → 1 行 | streak 是**进程级全局**，不按 session 分桶 |
| B6 | 两个进程各 3 次 no_hit | 同一 `degrade.jsonl` 追加 2 行，每行 `consecutiveNoHit=3` | 文件共享、计数不共享 |

一句话：**当前 streak = 进程内、进程级全局（不按 session 隔离）、宿主重启归零、跨进程不合并；而 `degrade.jsonl` 本身是跨进程共享的追加文件。**

### 6.2 两种可选口径（并列陈述，待 VP 定口径）

| 口径 | 语义 | 代价 / 风险 | 未决问题 |
|---|---|---|---|
| **A 进程内（现状）** | 「本宿主进程内连续召回不足」 | 实现代价 0；无额外 IO；无并发/锁问题 | 重启归零、多进程不合并 → 间歇性/长尾召回不足不可见；headless「一发即退」的宿主几乎永远达不到 3 |
| **B 持久化到 store 元数据** | 「该认知库跨进程/跨重启的连续召回不足」 | 每次 no_hit/命中都要读写元数据（热路径 IO，与 `retrieveTimeoutMs=200ms` 预算冲突）；store 是 JSONL append、无锁，多进程并发写需原子性方案（独立 meta 文件或读-改-写加锁）；归零也必须持久化，否则语义不一致；需明确「读 meta 失败不阻塞宿主步」（INV-5 fail-closed） | 是否按 sessionId 分桶？持久 streak 是否随 store 归档/清理？阈值语义是否改为「同一 store 的累计」？跨进程同时命中时归零竞态如何处理？ |

**口径未定：待 VP 定口径**（本节不改 §2/§3 判据，也不改实现）。

### 6.3 附注：真嵌入 vs mock 语料的语义差异（复测留痕，不改判据）

mock（512 维 bag-of-words，端口 11781）的「甲/乙/丙组探针」同构句式，在真 bge-m3 下两两 cos = **0.5207 / 0.5039 / 0.6816** —— 最高值 ≥ `scoreThreshold=0.65`，真模型会**命中**，故 §3 A1 的「连续 3 次 no_hit」用 mock 语料照搬到真模型不成立。真模型复测改用跨域探针（两两 max cos 0.4606；与 seed 事实 max cos 0.5784，均 < 0.65）。

含义：`no_hit` 的触发边界受 `embedModel` 语义影响，与批注 #10 的「向量可比性」口径相关；机械验收语料需按真嵌入校准，不能沿用 mock 语料。
