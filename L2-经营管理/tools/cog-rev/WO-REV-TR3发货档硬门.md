# WO-REV-TR3 发货档硬门 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：不自签、不代答、不写入 reviews-site 闭环事件）
> AG：陈方瑟（QA 席受托复算）｜日期：2026-10-09（Asia/Shanghai）
> 对应评审批注：**#7（高）**｜WO：`WO-REV-TR3发货档硬门`（smartag/data/wo-registry.jsonl）
> 真源：`tools/cog-tr3/VERDICT-TR3.md`、`tools/cog-tr3/RESULT-golden-tr3-final.json`
> 门禁参考：`/home/cx/smartag/scripts/closure-stats.py`（评审批注闭环水位，**不替代** B 硬门机械判据）

---

## 0. 结论摘要（QA 复算）

| 问题 | 结论 |
|---|---|
| 批注 #7 所指「发货档 B 不是 3/3 已验证」 | **对 2026-10-03 争用窗原始落盘成立**（best 行 B3=`timeout` → **2/3 已评估 + 1/3 未评估**）；**对当前有效轮 `RESULT-golden-tr3-final.json` 不成立** → **3/3 已评估 `no_hit`** |
| 现行 `VERDICT-TR3.md` L12 是否仍含批注引用的 timeout 表述 | **否**（L12 已改为网格表行；批注引用的是**已勘误前**的 L12 散文，见 §1.2） |
| 「3/3 已验证」判词是否有证据 | **有效轮有**；**不得把争用轮或未重跑前的 `/tmp` 件当作发货档终证** |
| 缺口类型 | 历史 **判词-证据不一致**、**术语混用（0/3 误注入 vs 3/3 已评估）**、**timeout 低报机制风险**、**log 无 skip 分布（残留）** |

---

## 1. 复算：VERDICT 原文与行号

### 1.1 现行真源（2026-10-09 读取）

**L8**（有效轮声明）：

```text
## 一、有效轮结果（RESULT-golden-tr3-final.json，全表零 timeout：A 0/75、B 0/45）
```

**L11–L12**（发货档相关网格行）：

```text
| 4 | 0.55 / 0.65 | **5/5** | 0/3（全 no_hit 已评估） |
| 4 | 0.7 | 4/5（A3 掉） | 0/3 |
```

**L16**（B 硬门汇总）：

```text
- B 硬门：15 行 × 3 样本 = **45/45 no_hit（已评估真阴性）**，QA 席 #7 的前置条件满足
```

**L20**（timeout 机制，仍有效）：

```text
…争用窗口下 200ms 检索硬顶…被击穿 → A/B 行 timeout（B timeout 记 no-inject，方向=低报，QA 席 #7 已抓）…
```

### 1.2 批注 #7 引用的「L12 原文」（已不在现行 L12）

评审批注真源 `reviews-site/data/annotations.jsonl` seq=7 摘录的 **旧版 L12 散文**（大意）：

> 「个别远离最优档的行出现 skip=timeout（TR3 跑时与 3 评审席同抢本地 27B GPU）；timeout 均记 injected=False，**对 B-clean 无影响**；**最优行 A 全中、无 timeout**」

**QA 核证**：

- 该散文与 **争用窗** `RESULT-golden-tr3-run1-contended.json` 的 `best`（topK=4/thr=0.65）一致：`skipReasons=[no_hit,no_hit,timeout]` → **「最优行 B 无 timeout」不成立**。
- 现行 L12 仅为表格单元格 `0/3`，**不再声称「最优行 B 无 timeout」**；有效轮证据改指 L8/L16 + `RESULT-golden-tr3-final.json`。
- 批注所述 `/tmp/cog-final-iD4dzv/RESULT-golden-q1.json` **已不在仓内**；逻辑等价物 = run1-contended 的 best 行（见 §2.3）。

---

## 2. 复算：发货档 B 硬门「几/几」

**发货档定义**（与 TR2/TR3 一致）：`topK=4`，`scoreThreshold=0.65`（config `tools/cog-tr2` 同网格）。

**机械定义（QA 采用）**：

- **已验证真阴性**：`injected=false` 且 `skip=no_hit`（检索完成且未过阈值）。
- **未验证**：`skip=timeout`（未完成评估，`injected=false` **不能**计为已验证 B-clean）。
- **硬门失败**：任一 B 样本 `injected=true`（误注入）。

### 2.1 有效轮（权威：`RESULT-golden-tr3-final.json`）

**命令**：

```bash
cd /home/cx/dptest
python3 << 'PY'
import json
j=json.load(open("tools/cog-tr3/RESULT-golden-tr3-final.json"))
row=next(g for g in j["grid"] if g["topK"]==4 and g["thr"]==0.65)
b=row["b"]
ev=sum(1 for x in b if x.get("skip")=="no_hit" and x.get("injected") is False)
to=[x for x in b if x.get("skip")=="timeout"]
inj=sum(1 for x in b if x.get("injected"))
print("发货档 B:", [(x["id"], x["skip"], x["injected"]) for x in b])
print(f"已评估 no_hit: {ev}/3; timeout: {len(to)}/3; 误注入: {inj}/3")
print("skipReasons:", row.get("skipReasons"))
PY
jq -e '.best.b | map(.skip) | index("timeout") == null' tools/cog-tr3/RESULT-golden-tr3-final.json
```

**2026-10-09 实测输出**：

```text
发货档 B: [('B1', 'no_hit', False), ('B2', 'no_hit', False), ('B3', 'no_hit', False)]
已评估 no_hit: 3/3; timeout: 0/3; 误注入: 0/3
skipReasons: ['no_hit', 'no_hit', 'no_hit']
true   # jq：best.b 无 timeout
```

**全表 B（15 行 × 3）**：`no_hit=45/45`，`timeout=0/45`（同脚本扩展计数，与 VERDICT L8 一致）。

**指纹**：`sha256(RESULT-golden-tr3-final.json)=973be74c969ec25f94810095f9d9b33fefa3e6647860a84c8d4e9f65082e1424`（与 VERDICT-TR3 §6 一致）。

### 2.2 skip=timeout 行（有效轮）

**有效轮全网格**：**无** B 行 `skip=timeout`（0 行）。

### 2.3 对照轮（非发货档终证，解释批注 #7）

```bash
cd /home/cx/dptest
python3 << 'PY'
import json
for name, path in [
 ("run1-contended","tools/cog-tr3/RESULT-golden-tr3-run1-contended.json"),
 ("run2-halfcontended","tools/cog-tr3/RESULT-golden-tr3-run2-halfcontended.json"),
]:
 j=json.load(open(path))
 row=next(g for g in j["grid"] if g["topK"]==4 and g["thr"]==0.65)
 b=row["b"]
 print(name, [(x["id"], x.get("skip")) for x in b])
PY
```

**实测**：

| 文件 | 发货档 B skip | 已评估 no_hit |
|---|---|---|
| `run1-contended` | B1/B2 `no_hit`，**B3 `timeout`** | **2/3** |
| `run2-halfcontended` | B1/B2/B3 均 **`timeout`** | **0/3** |

→ 批注「不是 3/3 已验证」在 **争用窗 best/0.65 行** 上**成立**；空闲窗重跑后有效轮已改为 **3/3**。

---

## 3. 「3/3 已验证」判词与证据

| 表述 | 是否有证据 | 正确说法 |
|---|---|---|
| 争用窗 `/tmp` 或 run1 **0.65 best 行**「B-clean 3/3 已验证」 | **否** | **2/3 已评估 `no_hit` + 1/3 `timeout`（未评估，存在低报风险）** |
| 有效轮 `RESULT-golden-tr3-final.json` 发货档 | **是** | **3/3 已评估真阴性**（`skip` 全为 `no_hit`，零 `timeout`）；表列 **0/3 误注入** 与 **3/3 已评估** 是同一硬门的两种计数（误注入数 / 已评估样本数） |
| VERDICT L11「B=0」 | 部分 | 指 **误注入 0 条**，**不能**单独推出「3/3 已评估」——须显式检查 `skip` 分布（批注 #7 核心） |
| 主线答复「B-clean=已验证（45 样本，跨 3 轮）」 | 条件成立 | 45 = 15 网格行 × 3 B 样本，且 **有效轮 45/45 均为 `no_hit`**；争用轮 timeout **不得**计入「已验证」 |

**判词修正建议（待总裁采纳，QA 不代签）**：

> 发货档 B 硬门以 **OLLAMA 空闲窗有效轮** `RESULT-golden-tr3-final.json` 为准：**3/3 样本 `skip=no_hit`、0/3 误注入、0/3 timeout**；争用轮仅作对照，其中 timeout 记 **未评估**，不得写入「3/3 已验证」或「对 B-clean 无影响」。

---

## 4. 发货档 B 硬门 · 可复算判据（建议写入 WO / 门禁）

**前置**：`cd /home/cx/dptest`，文件存在且 sha256 匹配 `973be74c…`（可选）。

| ID | 命令 | 期望 |
|---|---|---|
| B-H1 | `jq -e '.grid[] \| select(.topK==4 and .thr==0.65) \| .b \| map(select(.injected==true)) \| length == 0' tools/cog-tr3/RESULT-golden-tr3-final.json` | exit 0（**0/3 误注入**） |
| B-H2 | `jq -e '.grid[] \| select(.topK==4 and .thr==0.65) \| .b \| map(.skip) \| index("timeout") == null' tools/cog-tr3/RESULT-golden-tr3-final.json` | exit 0（发货档 **无 timeout**） |
| B-H3 | `jq -e '.grid[] \| select(.topK==4 and .thr==0.65) \| .b \| map(.skip) == ["no_hit","no_hit","no_hit"]' tools/cog-tr3/RESULT-golden-tr3-final.json` | exit 0（**3/3 已评估 no_hit**） |
| B-H4 | `jq -e '[.grid[].b[] \| select(.skip=="timeout")] \| length == 0' tools/cog-tr3/RESULT-golden-tr3-final.json` | exit 0（全表 B **0/45 timeout**，与 VERDICT L8 一致） |
| B-H5 | `jq -e '.best \| (.topK==4 and .thr==0.65 and (.b \| map(.skip) == ["no_hit","no_hit","no_hit"]))' tools/cog-tr3/RESULT-golden-tr3-final.json` | exit 0（best 与发货档一致） |

**一行复核（B-H2+B-H3 合并）**：

```bash
cd /home/cx/dptest && jq -e '
  .grid[] | select(.topK==4 and .thr==0.65) | .b
  | (map(select(.injected==true)) | length == 0)
  and (map(.skip) == ["no_hit","no_hit","no_hit"])
' tools/cog-tr3/RESULT-golden-tr3-final.json
```

**争用对照（可选告警，非硬门 PASS 条件）**：

```bash
jq '.best.b | map(.skip)' tools/cog-tr3/RESULT-golden-tr3-run1-contended.json
# 期望：含 "timeout" 时仅作争用伪影记录，不推翻有效轮
```

---

## 5. 拟答复批注 #7（供总裁 / 主线席转述，QA 不代答）

1. **采纳批注对机制与历史数据的批评**：旧版判词「最优行无 timeout / 对 B-clean 无影响」在争用窗 **不成立**；B `timeout` = 未评估，`injected=false` 存在 **误注入低报** 方向（VERDICT §二 L20 已保留）。
2. **前置条件已落实**：空闲窗有效轮入仓，`RESULT-golden-tr3-final.json` 上发货档 **3/3 已评估 no_hit**（§2.1 可复算）。
3. **口径勘误**：表格「B=0/3」= **零误注入**；硬门 PASS 还须 **B-H2/B-H3**（零 timeout + 全 no_hit）。二者须同时写清，避免再混。
4. **未代总裁确认**：`VERDICT-TR3.md` L23–L24 仍为「16✅ **待总裁**逐条闭环」；`closure-stats.py` 当前 **FAIL 高 severity 未闭环**（含 seq 5 等与 #7 不同锚点）——本 WO 只闭合 **B 硬门证据链**，不签整体 TR3 GO。

---

## 6. 缺口类型与未解风险

| 类型 | 说明 |
|---|---|
| **判词-证据不一致（已缓解）** | 旧 L12 散文 vs 争用 JSON；现行 VERDICT 已改表格式 + 指向 final.json |
| **术语缺口** | 「0/3 误注入」≠「3/3 已验证」 unless 显式 `skip` 审计 |
| **环境/运维** | 27B + bge-m3 同队列争用仍可复现 timeout（run1/run2 在仓）；硬顶 200ms 未调优 → **新 TD 域**（VERDICT §二） |
| **审计残留** | `run-tr3*.log` 仍缺逐行 skip 分布（批注 #7 指出）；有效轮以 JSON 为准，log 增强仍待 WO |
| **裁决残留** | bge-m3 换型发货档、16✅ 总裁裁决、评注 #7 在 `closes.jsonl` 已为 closed（2026-10-06）但 **总裁最终 GO 未在本 WO 范围自签** |

---

## 7. 门禁脚本水位（参考）

```bash
python3 /home/cx/smartag/scripts/closure-stats.py
# 2026-10-09 实测：annotations=43 replies=15 closed=11 open=32
# FAIL 高severity 未闭环: [5, 12, 30, 31]  （不含 seq 7；#7 另有 closes.jsonl 记录）
```

---

*本文件仅为 QA 席复算与拟答复草稿；闭环 disposition / verified_by_ag 须总裁或授权席在 8300 评审台确认后写入。*
