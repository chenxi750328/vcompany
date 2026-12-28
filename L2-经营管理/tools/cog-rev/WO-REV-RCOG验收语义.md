# WO-REV-RCOG验收语义 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：不自签、不代答、不闭环）
> AG：chenxiaojiu（REQ 席受托）｜日期：2026-10-09（Asia/Shanghai）｜复算复核：15:33、15:40
> 对应评审批注：#1（R-COG-01 ✅(note) 依据与原文不一致）· #3（等效语义口径）· #4（改写型问法跨会话不可用）· #5（R-COG-02 静默失败，高）
> 真源：`reviews-site/raw/02-需求分析.md`（R-COG-01 L68 / R-COG-02 L69 / 头条场景 L52 / 总则 L64）

---

## 0. 结论摘要（一页）

1. **R-COG-01 字面口径成立，等效语义已不必要**：需求原文 L68 的字面判据（禁词 grep=0 且 `"event":"write"` ≥1）已在单文件 `scenario-30-full.log` 内实测同时成立（0 / 30 / 30 轮）。VERDICT-TR2 旧 note 的「等效语义」基于错误前提（"grep 会命中测试话术"），该前提被 2026-10-06 实测证伪，note 已撤回（VERDICT-TR2 勘误 9）。
2. **字面口径为权威，无需改需求原文语义**：原文 L64 总则已要求「验收标准一律给数字/文件路径/命令/grep 可得字段」，R-COG-01 原文已是字面口径。唯一残留 = `<session-log>` 权威路径需 VP 登记（原文已标「真源候选（待 VP 登记）」，候选 = `scenario-30-full.log`）。
3. **R-COG-02 存在真实验收语义缺口（批注 #5，高，未闭环）**：原文 L69 是二值「命中数 5/5」，无降级契约（区别于 R-COG-12 的「跳过不阻塞」）。召回未中只留 skip 日志，无决策层/用户可感通道 → 静默失败。降级契约已定（`DEGRADE-CONTRACT.md`）并已实现（插件 `noHitHint`），但**未登记进 R-COG-02 需求原文**，且总裁裁决未填。
4. **实测命中数依赖嵌入模型**（2026-10-09 15:33 复算）：nomic-embed-text @0.65 = **2/5**（TR2 冻结发货档）；bge-m3 @0.65 = **5/5**（当前 `config/cognition.json` 已写 bge-m3，但**待总裁裁决闭环**）。

---

## 1. 判据口径表

### R-COG-01（零手动沉淀，原文 L68）

| 口径 | 判据（命令） | 期望值 | 实测值 | 结论 |
|---|---|---|---|---|
| **字面（权威）** | `grep -cE '记住\|记一笔\|保存记忆\|/remember' <session-log>` | 0 | **0** | ✅ |
| **字面（权威）** | `grep -c '"event":"write"' <session-log>` | ≥1 | **30** | ✅ |
| **字面（权威）** | `grep -c 'step=' <session-log>`（= 轮数） | 30 | **30** | ✅ |
| 等效（已撤回） | 宿主侧记忆命令面=0 且写事件自动产生（非机械） | — | — | 撤回（勘误 9） |

> `<session-log>` 权威路径 = `tools/cog-tr2/mech/scenario-30-full.log`（103 行 = 30 轮行 + 73 事件行，单文件内两半判据同时成立）。当前状态 = 原文标注「真源候选（待 VP 登记）」，**尚未正式登记**。

### R-COG-02（跨会话可用，原文 L69）

| 口径 | 判据 | 期望值 | 实测值 | 结论 |
|---|---|---|---|---|
| **字面（权威）** | 黄金集：对角 `cos(Ai,Fi) ≥ scoreThreshold`（config `scoreThreshold`，发货档 0.65）计数 + 端到端 trace 中 5 条 `inject` 且 `sourceSession`=会话 1 id | 5/5 | nomic@0.65 = **2/5**；bge-m3@0.65 = **5/5** | ⚠️ 配置依赖 |
| 缺失（缺口） | 召回未中的降级契约（决策层/用户可感提示） | 应存在 | **原文无**（区别于 R-COG-12） | ❌ 缺口 |

> R-COG-02 无「跳过不阻塞」等价契约；召回未中 = 静默（仅 skip 日志，无决策层可感信号）。这正是批注 #5 的「静默失败」语义缺口。

---

## 2. 复算命令与实测值

### 2.1 R-COG-01 字面判据复算（2026-10-09 实测）

```bash
cd /home/cx/dptest/tools/cog-tr2/mech
grep -cE '记住|记一笔|保存记忆|/remember' scenario-30-full.log   # 期望 0    → 实测 0
grep -c '"event":"write"' scenario-30-full.log                   # 期望 ≥1   → 实测 30
grep -c 'step=' scenario-30-full.log                              # 期望 30   → 实测 30
```

逐轮 `writes` 字段之和 = 30 = trace `"event":"write"` 总数（**计数咬合，无串轮**）。

### 2.2 R-COG-02 命中数复算（2026-10-09 15:33、15:40 实测，真实 OLLAMA `/api/embed`）

```bash
cd /home/cx/dptest
# ① 生成/刷新逐对 cos（与 plugins/cognition/index.js L478-479 同口径）
node tools/cog-tr2/golden/run-cos-pairs.mjs > tools/cog-tr2/golden/RESULT-cos-pairs.json
# ② 机械计数：对角 Ai→Fi，阈值读 config/cognition.json 的 scoreThreshold（当前 0.65）
python3 -c "
import json
j=json.load(open('tools/cog-tr2/golden/RESULT-cos-pairs.json'))
th=j['threshold']
for model in ['nomic-embed-text','bge-m3']:
  hits=sum(1 for i in range(1,6) if next(p for p in j['pairs'] if p['model']==model and p['queryId']==f'A{i}' and p['factId']==f'F{i}')['cos']>=th)
  print(model, f'{hits}/5')
"
# ③ 辅助审计（引用值/归属错位）
python3 tools/cog-tr2/golden/cos-pairs-check.py
# 期望：发货冻结档 nomic-embed-text → 2/5；当前 config embedModel(bge-m3) → 5/5
```

落盘副本：`tools/cog-rev/RESULT-cos-pairs-RECOMPUTE-20261009-153313.json`（与 golden/RESULT-cos-pairs.json 逐位一致；15:40 重跑未漂移）。

对角 cos 实测（问 → 其对应事实）：

| 模型（dim） | A1 | A2 | A3 | A4 | A5 | 命中 | B 误注入 |
|---|---|---|---|---|---|---|---|
| **nomic-embed-text** (768，TR2 冻结档) | 0.5515 | 0.6481 | **0.6718** | 0.6416 | **0.8259** | **2/5** | 0/3 |
| **bge-m3** (1024，当前 config) | **0.7327** | **0.7661** | **0.6818** | **0.8411** | **0.7993** | **5/5** | 0/3 |

> 与仓内落盘 `tools/cog-tr2/golden/RESULT-cos-pairs.json`、`tools/cog-tr3/RESULT-golden-tr3-final.json`（A=5/5 @0.65）逐位一致，复算可复现。

### 2.3 门禁现状（closure-stats）

```bash
cd /home/cx/smartag && python3 scripts/closure-stats.py
# 2026-10-09 15:40 实测 → annotations=43 replies=15 closed=11 open=32
# FAIL 高severity 未闭环: [5, 12, 30, 31]（exit 1）
```

> 批注 #5（高）仍在未闭环清单内。

---

## 3. 口径冲突与建议

### 3.1 R-COG-01：字面 vs 等效

- **冲突**：TR2 判定表曾以「等效语义」（宿主侧记忆命令面=0 且写事件自动产生）判 ✅，与原文字面 grep 口径不同（批注 #1/#3）。
- **事实**：该等效语义的前提（"grep 会命中测试话术"）**不成立**——2026-10-06 实测 `smoke-run-9-final.log` 禁词 grep=0，且新造的 30 轮真源 `scenario-30-full.log` 字面判据三值齐活。note 已撤回（VERDICT-TR2 勘误 9）。
- **建议**：**字面口径为权威**。原文已是字面口径，**无需改需求原文语义**。唯一残留 = 把 `scenario-30-full.log` 正式登记为 `<session-log>` 权威路径（原文已有「真源候选（待 VP 登记）」占位，VP 登记即可，非语义改动）。

### 3.2 R-COG-02：字面口径成立，但缺降级契约（真缺口）

- **字面 5/5 是否成立**：成立与否**绑定嵌入模型**。TR2 冻结发货档（nomic @0.65）= 2/5 不达标；当前 config（bge-m3 @0.65）= 5/5 达标，但 bge-m3 换型「待总裁裁决闭环」。
- **建议**：
  1. **需求原文 R-COG-02 应补降级条款**（批注 #5 高，封「静默失败」）：召回未中时产出决策层可机读信号（已实现 `noHitHint` → `degrade.jsonl`），把「二值 5/5」扩为「5/5 命中 + 未中必留可机读降级信号」。这是**需求文本改动**，须总裁 + 需求席走改版流程，不能由判定表一句 note 替代。
  2. **发货配置口径需总裁定**：TR2 冻结档（nomic）与当前 config（bge-m3）并存，哪个算「发货值」未裁决。裁决前，R-COG-02 的「命中数 5/5」不应在 nomic 档下宣称达标。

---

## 4. 缺口类型

| # | 缺口类型 | 定位 | 状态 |
|---|---|---|---|
| G1 | 口径缺口（字面 vs 等效） | R-COG-01，VERDICT 旧 note | 已消解（字面成立，note 撤回） |
| G2 | 验收语义缺口（无降级契约） | R-COG-02 原文 L69，二值 5/5 无降级条款 | **未消解**（批注 #5 高） |
| G3 | 需求登记缺口（实现未入需求） | `noHitHint` 已实现 + `DEGRADE-CONTRACT.md` 已定，但 R-COG-02 原文未登记 | **未消解** |
| G4 | 发货配置未闭环 | `config/cognition.json` 已写 bge-m3，总裁裁决未填 | **未消解** |
| G5 | 判据对象路径未登记 | R-COG-01 `<session-log>` 权威路径仅「真源候选」，未正式登记 | 残留（待 VP） |
| G6 | 降级信号口径未定 | `DEGRADE-CONTRACT` §6.2 streak 进程内 vs 持久化 | **未定**（待 VP） |

---

## 5. 未解风险

1. **批注 #5（高）未闭环**：R-COG-02 需求原文未补降级条款；总裁裁决签字栏空（`DEGRADE-CONTRACT.md` §5 verdict 留空）。
2. **bge-m3 并发约束**（VERDICT-TR3 §二）：27B + bge-m3 同 OLLAMA 单队列争用 → 200ms 检索硬顶被击穿 → A 降（B timeout 记 no-inject = 低报）。质量已证、延迟是运维约束，需总裁批新 TD 调调度。
3. **存量向量迁移**（批注 #10）：换模型后存量 nomic(768) 向量不可比，需重嵌入或 `skip(model_mismatch)`；当前无存量（生产 store 不存在），但下次换模型会静默失效。
4. **生产挂点未生效**：`/home/cx/.dsh-02/logs/cognition/` 与 `data/cognition.jsonl` 均不存在，`/home/cx/.dsh-02/profiles/` 无 cognition 挂载（grep 0 命中）——`noHitHint` 降级信号在生产路径尚未被触发验证（`DEGRADE-CONTRACT` A5）。
5. **嵌入模型被强制卸载**（ENG 席 WO-REV-瓶颈归因复算 2026-10-09 实测）：`gpu-mutex-enforcer` 以 `strata-first-hard` 在 Strata 服务窗口卸载 bge-m3/nomic，与认知层嵌入需求冲突——bge-m3 换型后的「常驻可用」无保障。
6. **R-COG-01 `<session-log>` 未登记**：字面判据成立但判据对象文件未在需求原文正式命名，审计时仍可能各执一词。

---

## 6. 拟答复（按批注，供总裁裁决，不自签）

- **#1（中）**：字面口径为权威，无需等效语义。VERDICT 旧 note 已撤回（勘误 9）；字面判据在 `scenario-30-full.log` 单文件内实测 0 / 30 / 30 成立。**待总裁确认**：登记该文件为 `<session-log>` 权威路径（非语义改动）。
- **#3（中）**：等效口径不再必要（字面判据已成立），不采纳「把等效口径写进需求原文」。需求原文保持字面口径不动。
- **#4（中）**：改写型问法「换个说法想不起」在 nomic 档属实（A=2/5，A1/A2/A4 未中）；bge-m3 档已消除（A=5/5，5 条全 ≥0.65）。**待总裁裁决**：bge-m3 换型是否定为发货档，并确认并发约束（运维域）与存量向量迁移边界。
- **#5（高）**：采纳「静默失败是风险点」。降级契约已定 + 已实现（`noHitHint`/`degrade.jsonl`），但**需求原文 R-COG-02 未登记降级条款**，属 G2/G3 缺口。**建议**：需求原文 R-COG-02 补一句降级契约（引用 `DEGRADE-CONTRACT.md`），由需求席走改版，总裁裁决后闭环；在此之前 R-COG-02 不应在 nomic 档宣称 5/5 达标。

---

## 7. 待总裁确认闭环项（不自签清单）

1. R-COG-01 `<session-log>` 权威路径 = `scenario-30-full.log`（VP 登记）。
2. R-COG-02 降级条款是否补入需求原文（需求文本改动，走改版）。
3. 发货档 = nomic（TR2 冻结）还是 bge-m3（TR3 换型）。
4. 批注 #5（高）闭环签字（`DEGRADE-CONTRACT.md` §5 verdict）。

> 本件仅提供 REQ 席拟答复草稿与复算证据，**不代总裁/主编作答、不自行闭环、不自签**。复算证据件：`tools/cog-rev/RESULT-cos-pairs-RECOMPUTE-20261009-153313.json`。
