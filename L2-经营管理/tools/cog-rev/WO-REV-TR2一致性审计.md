# WO-REV-TR2 一致性审计（评审批注 #2 / #6 / #8 / #9）

> **状态：拟答复草稿，待总裁确认闭环**（QA 席一致性审计件，不代答、不自签；本件所有「答复」均为拟稿，最终闭环以总裁在 8300 评审台确认为准）。
> 审计人：陈小九（chenxiaojiu）受 WO-REV-TR2 委托执行 QA 一致性复算。
> 日期：2026-10-09（复算基于工作树当前状态）。

---

## 0. 结论一句话

四条批注中，**判定表 `VERDICT-TR2.md` 与报件 `TDCP-TR2.md` 已勘误一致、复核通过**；但**总裁阅读通道 `reviews-site/TR2-IPD-review-package.html` 存在 3 处旧值残留**（L50「三档网格全 0」、L23 旧 cos+旧噪声带、L31 旧 cos 归属错位），与判定表/原始数据冲突，且其中 L50 与该页 L22 自身自相矛盾。**闭环前必须回改评审页这 3 处，否则总裁在评审台上看到的数字仍是错的。**

---

## 1. 复算命令与原始数据真值

### 1.1 复算命令（全部在 `/home/cx/dptest` 下执行）

```bash
# (a) nomic 15 行网格真值（TR2 原始数据，仓内）
python3 -c "import json;d=json.load(open('tools/cog-tr2/golden/RESULT-golden.json'));
print('grid_count=',len(d['q1Grid']));
[print(f\"topK={r['topK']} thr={r['thr']} aHits={r.get('aHits')} bFalse={r.get('bFalse')} B_inj={[b['id'] for b in r['b'] if b['injected']]}\") for r in d['q1Grid']]"

# (b) bge-m3 TR3 有效轮 best 行
python3 -c "import json;d=json.load(open('tools/cog-tr3/RESULT-golden-tr3-final.json'));
b=d['best'];print('best:',b['topK'],b['thr'],'aHits',b['aHits'],'bFalse',b['bFalse'],'skipReasons',b['skipReasons'])"

# (c) smoke 主证据指纹（对照落档值 a450499d…）
sha256sum tools/cog-tr2/smoke/smoke-run-9-final.log

# (d) 仓内/仓外判定
git check-ignore tools/cog-tr2/smoke/smoke-run-9-final.log tools/cog-tr3/run-tr3.log
git ls-files tools/cog-tr2/golden/RESULT-golden.json tools/cog-tr2/golden/RESULT-cos-pairs.json tools/cog-tr3/RESULT-golden-tr3-final.json
```

### 1.2 nomic `RESULT-golden.json` 15 行网格真值（逐阈值 A/B 全量得分）

| topK | thr | A 命中 | B 误注入 | ok |
|---|---|---|---|---|
| 4/8/16 | **0.55** | 5/5 | **B2、B3 = 2 条注入** | false |
| 4/8/16 | **0.65** | 2/5（A3/A5） | 0/3 | true |
| 4/8/16 | 0.7 | 1/5（A5） | 0/3 | true |
| 4/8/16 | 0.8 | 1/5（A5） | 0/3 | true |
| 4/8/16 | 0.85 | 0/5 | 0/3 | true |

- 阈值档位 = **0.55 / 0.65 / 0.7 / 0.8 / 0.85（无 0.60 档）**，topK 档位 = 4/8/16，合计 **15 行**。
- `selectedParams`（发货配置）= topK:4 / scoreThreshold:0.65。

### 1.3 逐对 cos 真值（`golden/RESULT-cos-pairs.json` 复算落盘，nomic 对角 A→F）

| 对 | cos | ≥0.65? |
|---|---|---|
| A1→F1 | **0.5515** | 否（no_hit） |
| A2→F2 | **0.6481** | 否（no_hit，距阈值 0.0019） |
| A3→F3 | **0.6718** | **是（命中）** |
| A4→F4 | **0.6416** | 否（no_hit） |
| A5→F5 | **0.8259** | 是（命中） |

- 无关对（非对角/B 类）区间 = **0.4816–0.6114**（B 类 0.4816–0.5807）。旧「噪声带 0.48–0.58」失实（上限低估到 0.58，实为 0.6114）。
- bge-m3（TR3）对角：A1–A5 = 0.7327/0.7661/0.6818/0.8411/0.7993，B 类最高 0.4164 → A=5/5、B=0。

### 1.4 smoke 指纹与仓内/仓外

- `sha256sum smoke-run-9-final.log` = `a450499da41f00ad8fccc2a1069e6d9844da837976b21008a1f69a654bcfc428`，**与落档值逐位一致**。
- `git check-ignore`：`smoke-run-9-final.log`、`run-tr3.log` 均为 **IGNORED（仓外）**；`RESULT-golden.json`、`RESULT-cos-pairs.json`、`RESULT-golden-tr3-final.json` 为 **仓内（tracked）**。

---

## 2. 矛盾清单（文件 + 行号 + 原文 + 真值）

### 2.1 已闭环（勘误已落、本次复核与原始数据一致）—— 供总裁确认无需再改

| 位置 | 内容 | 复核结论 |
|---|---|---|
| `VERDICT-TR2.md` L14 | 「0.55 档 B=2 误注入（该档被排除的原因）；网格档位 0.55/0.65/0.7/0.8/0.85（无 0.60 档）」 | ✅ 与 RESULT-golden.json 一致 |
| `VERDICT-TR2.md` L33（失败标准） | 「发货档 0.65 下 B=0/3；0.55 档 B=2 误注入，该档被排除」 | ✅ 一致 |
| `VERDICT-TR2.md` 勘误 1/2/5/10 | L14/L31/12→15/逐对 cos 归属回改 | ✅ 一致 |
| `TDCP-TR2.md` L15/L21/L22 | 「15 行」「0.55 档 B 误注入 2 条」「cos 0.5515/…/0.8259，无关对 0.4816–0.6114」 | ✅ 一致 |
| `VERDICT-TR3.md` L5/L17 | 「Q1 网格 15 行」「12 组合 = 15 行（勘误已落）」 | ✅ 一致 |
| 评审页 L15/L22/L57/L62/L67 | 「15 行」「0.55 档 B 误注入 2 条」「⑤ 证据文件（仓内件直接复核；仓外件 sha256 指纹落档）」「smoke sha256 落档」 | ✅ 一致（§⑤ 标题已改，#8 已处置） |

### 2.2 未闭环（残留，须回改评审页）—— 本件核心发现

#### 矛盾 A（对应 #2 / #6）—— 评审页自身自相矛盾 + 与原始数据冲突

- **文件**：`reviews-site/TR2-IPD-review-package.html` **L50**
- **原文**：`<li>B 类误注入 > 0：未触发（B=0/3 @0.65；三档网格全 0）</li>`
- **原始数据真值**：0.55 档 B2、B3 `injected=True`（B=2 误注入），非「三档网格全 0」。
- **内部矛盾**：同一页 **L22** 已写「0.55 档 B 误注入 2 条」，L50 却仍写「三档网格全 0」——**评审页自己与自己打架**。
- **拟改**：L50 改为「B 类误注入 > 0：未触发（发货档 0.65 下 B=0/3；0.55 档 B=2 误注入，该档被排除 —— 见 VERDICT-TR2 勘误 1/2）」。

#### 矛盾 B（对应 #9 ②）—— 评审页 §② 旧 cos + 旧噪声带

- **文件**：`reviews-site/TR2-IPD-review-package.html` **L23**
- **原文**：`真相关对 cos 0.551/0.648/0.672/0.642/0.826，与噪声对 0.48–0.58 在任一阈值下不可分`
- **原始数据真值**：对角真值 `0.5515/0.6481/0.6718/0.6416/0.8259`；无关对区间 `0.4816–0.6114`。
- **问题**：① 0.672 是旧归属错位值（0.672 实为 A3→F3=0.6718，是**命中项**，被误排在「2/5 根因」真相关对里）；② 0.642/0.826 应为 0.6416/0.8259；③ 噪声带 0.48–0.58 失实（应为 0.4816–0.6114）。
- **拟改**：L23 全文对齐 `VERDICT-TR2 勘误 10` 的对角值与噪声带。

#### 矛盾 C（对应 #9 ②）—— 评审页 §③ 旧 cos 归属错位

- **文件**：`reviews-site/TR2-IPD-review-package.html` **L31**
- **原文**：`A1/A2/A4 cos 0.551/0.648/0.672 低于噪声带不可分（nomic 中文上限）`
- **原始数据真值**：A4→F4 = **0.6416**（<0.65，确实 no_hit）；0.672 是 **A3→F3**（命中项），不是未命中项。
- **问题**：① 0.672 归属错位（挂在 A1/A2/A4 未命中组里，且 0.672>0.65 与 no_hit 表述互斥）；② 「低于噪声带」基于旧噪声带 0.48–0.58，失实。
- **拟改**：L31 改为「A1/A2/A4 对角 cos 0.5515/0.6481/0.6416，与无关对区间 0.4816–0.6114 重叠、不可分（nomic 中文上限）」。

> 次要（低优先级，一并提请）：L31 仍写「A3/A5 命中 0.65–0.72」，但 A5→F5 = 0.8259 > 0.72，区间上界过时。建议一并改为「A3/A5 命中（0.6718/0.8259）」。

### 2.3 材料命名口径（供总裁知悉，非回改项）

任务书 WO-REV-TR2 所述「原始数据 run-tr3.jsonl」在仓内**不存在**；实际真值文件为：
- TR2（nomic）：`tools/cog-tr2/golden/RESULT-golden.json`（含 15 行 q1Grid）
- TR3（bge-m3）：`tools/cog-tr3/RESULT-golden-tr3-final.json`（含 best + grid）
- 逐对 cos：`tools/cog-tr2/golden/RESULT-cos-pairs.json`
- harness 落盘的瞬时文件名 `RESULT-golden-q1.json`（`run-golden-*.mjs` 写入 /tmp，见 `run-tr3.log` L22「结果落盘: /tmp/cog-final-*/RESULT-golden-q1.json」）——它**不是**「run-tr3.jsonl」，也非仓内正式件。

---

## 3. 单一权威源方案（对应 #6 决策依据须单一权威源）

**结论：数字真值源 = 原始数据 JSON；判定结论源 = `VERDICT-TR2.md`；其余引用件不得自造数字。**

| 层级 | 文件 | 角色 | 规则 |
|---|---|---|---|
| **L0 真值源（不可改）** | `tools/cog-tr2/golden/RESULT-golden.json`（nomic 15 行 + A/B）；`tools/cog-tr3/RESULT-golden-tr3-final.json`（bge-m3）；`tools/cog-tr2/golden/RESULT-cos-pairs.json`（逐对 cos） | 唯一数字真值 | 任何 A/B、逐阈值、逐对 cos、噪声带，以这些文件为准 |
| **L1 判定权威** | `tools/cog-tr2/VERDICT-TR2.md` | 16 条 R-COG 判定的唯一权威 | 其数字**逐条引用 L0 文件**，不自造；勘误只在文末追加，原文不动 |
| **L2 呈报/引用件** | `TDCP-TR2.md`、`reviews-site/TR2-IPD-review-package.html`、`VERDICT-TR3.md` | 总裁阅读通道 | **只引用 L1 或 L0**，凡数字一律指回「见 VERDICT-TR2.md Lxx / RESULT-*.json」，不得独立复述数字 |

**同步纪律（本次审计发现的核心漏洞）**：L0/L1 已勘误一致，但 L2 的评审页（L23/L31/L50）未同步。**凡 L1 勘误数字，L2 引用件必须同日同步**，否则「单一权威源」形同虚设——这正是 #6 指出的「各有一份呈总裁决策的数字」根因。

---

## 4. 缺口类型（材料 / 复算 / 决策 / 签字）

| 缺口类型 | 现状 | 归属 |
|---|---|---|
| **材料缺口** | ① smoke-run-9-final.log、run-tr3.log 在 git 之外（gitignore 存盘纪律），仅 sha256 落档，物理件不可从仓恢复；② 任务书「run-tr3.jsonl」与仓内实际文件名（RESULT-golden-*.json）不对齐 | 待总裁确认是否接受「sha256 落档 + 仓外存盘」为合规，或改为物理入库 |
| **复算缺口** | 逐对 cos 已落盘（RESULT-cos-pairs.json，交叉验证 15/15），复算链路已闭合；**但评审页 L23/L31/L50 三处旧值未随勘误回改** | 待作者回改评审页（拟稿见 §2.2） |
| **决策缺口** | 「单一权威源」尚未正式确立；三份件（VERDICT/TDCP/评审页）在 L23/L31/L50 仍口径不一 | 待总裁确认 §3 权威源方案 |
| **签字缺口** | 本件为拟答复草稿，不代答、不自签；16 条 R-COG「16✅ 待总裁裁决」的最终闭环须总裁在 8300 逐条确认 | 待总裁 |

---

## 5. 拟答复草稿（逐批注）

> 以下为「拟答复草稿」正文，供总裁确认后由作者（成稿模型/主线）以「主干·陈小九」身份落答复，QA 席不代签。

### 答复 #2（高 · VERDICT L14/L31 自相矛盾）
**拟答复**：已勘误。`VERDICT-TR2.md` L14 已改「0.55 档 B=2 误注入、网格 0.55/0.65/0.7/0.8/0.85（无 0.60 档）」，L33 失败标准已同步；`TDCP-TR2.md` L21 保持正确表述。原始数据 `RESULT-golden.json` q1Grid 0.55 档 B2/B3 `injected=True`（复算确认）。**残留**：评审页 L50 仍写「三档网格全 0」，已列入回改清单。

### 答复 #6（中 · 同包寻参叙述自相矛盾，须单一权威源）
**拟答复**：权威源定为原始数据 `RESULT-golden.json`（15 行逐阈值 A/B 全量得分）+ `VERDICT-TR2.md`（判定权威）。逐阈值真值见本件 §1.2：0.55 档 A=5/5 B=2、0.65 档 A=2/5 B=0、0.7/0.8 档 A=1/5 B=0、0.85 档 A=0/5 B=0；**0.65 确为「B=0 且 A 最大」唯一档**（0.55 档 A 虽 5/5 但 B=2 违反失败标准）。VERDICT 与 TDCP/评审页 L22 一致，原「0.60 档」为笔误已删。**残留**：评审页 L23/L31/L50 三处旧值，见 §2.2。

### 答复 #8（中 · 评审页 §⑤ 标题「仓内，均可复核」与列表自注 smoke 仓外矛盾）
**拟答复**：已处置。§⑤ 标题已改「仓内件直接复核；仓外件 sha256 指纹落档于此与 VERDICT 判定件」（L57），smoke 主证据 sha256 `a450499d…` 已落档（评审页 L67 + VERDICT-TR2 勘误 7 + VERDICT-TR3 §6），TR3 有效轮 `RESULT-golden-tr3-final.json` 已入库（sha256 `973be74c…`）。**残留风险**：smoke-run-9-final.log、run-tr3.log 仍在 git 之外，仅指纹可复核，物理件依赖工作树存活——是否接受「sha256 落档即合规」待总裁裁。

### 答复 #9（中 · 数字抽查「12 组合」对两侧均 15，及 cos/噪声带脆弱）
**拟答复**：①「12 组合」已全域改为「15 行（topK 3 × thr 5）」（评审页 L15/L64、VERDICT-TR3 L5、TDCP L15/L23、MEMORY）。② 逐对 cos 已复算落盘 `RESULT-cos-pairs.json`（nomic 对角 0.5515/0.6481/0.6718/0.6416/0.8259，无关对 0.4816–0.6114），旧「0.672 归 A4」为归属错位已回改（0.672 实为 A3 命中项）；交叉验证 15/15 一致。③ B 类 ≥3 次重复运行已跑（`RESULT-golden-repeat-{1,2,3}.json` + `repeat-consistency.py` = PASS：A 命中 [2,2,2]、B 误注入 [0,0,0]、A2 三轮均 no_hit）。**残留**：评审页 L23/L31 旧 cos/噪声带未回改，见 §2.2。

---

## 6. 未解风险

1. **评审页（总裁阅读通道）三处旧值残留**：L50「三档网格全 0」、L23/L31 旧 cos + 旧噪声带 + 0.672 归属错位。总裁闭环前若不回改，评审台呈递的数字仍与判定表/原始数据冲突——**这是当前最高优先、唯一阻塞闭环的项**。
2. **仓外证据不可恢复**：smoke-run-9-final.log（TR2 冒烟/故障注入主证据）与 run-tr3.log（TR3 运行时证据）在 gitignore 之外，仅 sha256 落档。工作树丢失则物理证据不可从仓恢复，只能靠指纹证明「曾存在」而非「可复核」。
3. **边界风险 A2→F2 = 0.6481**：距发货阈值 0.65 仅 0.0019。插件层 3 轮重复已跑（A2 三轮均 no_hit，raw cos 0.6481240 未四舍五入），但该协议属 TR3 侧，本 TR2 件未覆盖——nomic 发货档在边界处为单次边界外结果，重复性证据在 TR3 侧、不在 TR2 主证据链。
4. **材料命名口径未对齐**：任务书「run-tr3.jsonl」与仓内实际文件（RESULT-golden-*.json / run-tr3.log）不一致，后续审计者可能按任务书路径找不到文件。
5. **单一权威源未制度固化**：§3 方案为审计建议，未落为评审工作台/台账规则；若无「勘误 L1 必同步 L2」的纪律，同类「引用件漏改」会复发。

---

## 7. §15 红线声明

- 本件**只写** `/home/cx/dptest`（本文件 + 只读复算），**未改** `/home/cx/vcompany`。
- 本件所有「答复」为**拟答复草稿**，未代答、未自签；最终答复落款与闭环由总裁确认。
- 审计结论基于工作树当前状态与原始数据 JSON 复算，未改动任何原始数据文件。
