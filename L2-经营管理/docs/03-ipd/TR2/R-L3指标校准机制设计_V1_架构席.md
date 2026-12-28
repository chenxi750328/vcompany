# R-L3 指标校准机制设计 · V1（架构席）

> 编制：陈方弦（`chenfangxian`，架构师席）· 2026-10-28
> 工单：WO-AUDIT-11（R-L3 指标校准机制）· 总裁已签 A（2026-10-27T14:01，RUL-AUDIT-20261022-1）
> 审计依据：`data/chenkelao/outbox/AUDIT-SmartAG-COG-退回验证建议书-20261022.md` §4（L3 指标防腐层）+ `AUDIT-SmartAG-COG-独立审计意见书-20261022.md` §2 B
> 上游方案：`reports/PO-plan-AUDIT-20261022-execution-20261023.md` §3/§4/§5（R-L3 交付物 + gate_criteria 草案 + 不劣化规则条文草案）
> 关联设计：`docs/03-ipd/TR2/C13交付物设计_V1_架构席.md`（C13 六件；本设计与交付物 4 归因账本共用 `reports/` 账本层）
> 状态：**待独立席复评 + 总裁裁定**（非劣化规则生效口径在台：`RUL-GATE-SIGNOFF-GAP-20261028-031216`；本席不自签、不代签、不建单）

---

## 0. 设计前提（2026-10-28 盘面实测）

| 事实 | 实测命令 | 结果 |
|---|---|---|
| 校准脚本不存在 | `ls tools/cog-effect-calibrate.py` | No such file（审计 §4 口径） |
| baseline gate_criteria 仍 3 条纯流程指标 | `python3 -c "import json;print(json.load(open('reports/baseline.json'))['gate_criteria'])"` | `['每轮 gate fail 数下降', '验收 FAIL→PASS', '每条 FAIL 有 attributed_to/root_cause']` —— 零条产品效果指标 |
| 无 non_regression 块 | 同上 grep `non_regression` | 0 命中 |
| 已有同族工具（不同目的，避免命名冲突） | `ls tools/ | grep -i calibr` | `cog-calibrate.py`（模型档位经验校准，输出 `reviews-site/data/calibration.jsonl`，**不是**指标防腐层）、`sdk-timeout-calibrate.py`（SDK 超时）——故沿用审计命名 `cog-effect-calibrate.py` |
| fail 趋势（gate-live-pilot 近 8 轮） | `tail -8 reports/gate-live-pilot.jsonl` | `4→7→7→7→7→6→7→6`（10-21 起 7 卡住，无下降） |
| 基线版本留痕覆盖面 | 90 行中 `baseline_version` 非空 | **7/90**（10-22 起 7 行 100%，10-21 前全空） |
| 同席自证（close 行） | `v 空 / v==by / 总数` | 14 / 1 / 254（v 空 5.5%，v==by 0.4%）——**但** v 空行集中在总裁批量关闭批次，含 2026-10-26 00:20/00:22 批（字段回显式 closure_evidence） |
| 指标-改进同源 | 改进文档 `reports/VP-pilot-COG-process-improvement.md` 编制=陈小九；基线方案编制=陈小九；门禁执行=ci.sh | **同一席（VP）定义改进项与验收口径** —— 审计 §3.2「改进项==验收指标、同一席定义」命中 |
| C13 交付物 1+2 已由开发席落格 | `ls data/baselines/V100R001C12.json tools/baseline-build.py` | 均存在（2026-10-27 16:14/16:16，架构席设计 D0/D1 落地）；C13 余件 attribution 未落格 |

**结论**：审计三硬信号（无校准机制 / 无真功能指标 / 同席自证与同源 / fail 不降）**全部复现**，R-L3 退回成立。本设计不改变既有 ratified 内容语义，只新增**校准层**与**待裁接口**。

---

## 1. 三层架构（一图）

```
┌─ 指标层（metric layer）───────────────────────────────────────────────┐
│ reports/baseline.json                     ratified（总裁 RUL-20261015-5）│
│   ├ gate_criteria[3]      流程指标（fail 降 / FAIL→PASS / 归因）        │
│   ├ functional_metrics    【新增·草案】真功能指标块（F-COG-02/F-REQ-2/5）│
│   └ non_regression        【新增·草案】不劣化规则块（effective=false 待裁）│
│ data/baselines/V100R001C12.json          checks[]（可执行清单，C13 已落）│
└──────────────────────────────────────────────────────────────────────┘
                              │ 读
┌─ 校准层（calibration layer）──────────────────────────────────────────┐
│ tools/cog-effect-calibrate.py                                            │
│   CAL-01 同席自证占比        CAL-02 指标-改进同源度 + 真功能覆盖率        │
│   CAL-03 fail 趋势           CAL-04 口径/阈值变更留痕                    │
│ → reports/calibration-ledger.jsonl（append-only，exit 0/1）              │
│ ← data/governance/metric-pins.json（已批准口径/阈值钉住，变更须配 RUL）   │
└──────────────────────────────────────────────────────────────────────┘
                              │ 读
┌─ 门禁层（gate layer）──────────────────────────────────────────────────┐
│ 路径 A：tools/ci.sh 增 run 项（开发席执行；CI-20 指标校准）              │
│ 路径 B：scripts/checklist/gates.py 增 check_CAL_01（23→24 判据）         │
│ 读侧：gate-live.json / gate-live-pilot.jsonl 记录校准结果与 exit 码      │
└──────────────────────────────────────────────────────────────────────┘
```

**设计原则 D0**：校准器**只读**指标源、只写自己的账本（`reports/calibration-ledger.jsonl`），不改 `reports/baseline.json`、不改 `data/baselines/*.json`、不改 `ci.sh`/`gates.py`（改门禁由开发席/VP 按本设计执行，避免「校准器改被测物」的古德哈特自证）。
**设计原则 D1**：校准器**不做判断性结论**（不写 PASS/FAIL 作为验收结论），只输出**漂移信号 + 证据**；判定权归门禁（exit 码）与总裁/独立席（阈值口径）。

---

## 2. 校准脚本设计：`tools/cog-effect-calibrate.py`

### 2.1 接口

```bash
python3 tools/cog-effect-calibrate.py                 # 跑 4 个校准器，打印表 + 落账本，exit 0=无漂移 / 1=有漂移
python3 tools/cog-effect-calibrate.py --dry-run       # 只打印，不落账本（供独立席复核）
python3 tools/cog-effect-calibrate.py --only CAL-01   # 单跑某个校准器
python3 tools/cog-effect-calibrate.py --check         # 门禁用：读最近一条账本，exit = 最近账本的 drift 结论
python3 tools/cog-effect-calibrate.py --window 10     # fail 趋势窗口轮数（默认 10）
```

约束：python3 stdlib only；只读指标源；账本 append-only；不写 `verified_by`；不调用网络。

### 2.2 四个校准器（漂移检测规则）

| 校准器 | 检测什么（审计信号） | 数据源 | 判定规则（PASS 条件） | 阈值口径 |
|---|---|---|---|---|
| **CAL-01 同席自证占比** | 同席自证 / 批量关闭无证据（审计 §4.1 信号1；CCB A+ R1-R5） | `reviews-site/data/closes.jsonl` | 最近 W=100 条闭环节：`v 空占比 ≤ 0.10` 且 `v==by 占比 ≤ 0.05` 且 `字段回显式证据占比 ≤ 0.30` | 阈值 **draft**（本席建议值，待总裁/独立席确认） |
| **CAL-02 指标-改进同源度 + 真功能覆盖率** | 改进项==验收指标且同席定义（审计 §3.2/§4.2 信号2） | `reports/VP-pilot-COG-process-improvement.md` §1、`reports/baseline.json`、`data/baselines/V100R001C12.json` | ① `gate_criteria` 含 ≥1 条真功能指标（functional_ratio ≥ 1/3）；② 改进项落格率 = 100%（每项有 check_id 或 knownGaps.dueAt）；③ 同源度 ≤ 0.5（改进项编制席 ≠ 指标定义席） | ① 需 functional_metrics 块生效（待裁）；② 映射表人工核对；③ 编制席字面比对 |
| **CAL-03 fail 趋势** | fail 数不降反升（审计 §2 B1/G-02） | `reports/gate-live-pilot.jsonl` 最近 W=10 轮 | 最近窗口 `last < first` 且**窗口内无相邻上升**；且最近 10 轮 `baseline_version` 覆盖率 = 100% | 窗口内「相邻上升」即判漂移（防卡住/波动） |
| **CAL-04 口径/阈值变更留痕** | 阈值/口径被换算（审计 §4.3 信号3：195→189 等） | `reports/baseline.json`、`data/governance/metric-pins.json`、`reviews-site/data/ruling-signs.jsonl` | 当前值 == 钉住值；若不等，须有**晚于钉住时间**的 RUL 裁决行解释变更，否则判漂移 | 钉住值由总裁批复 RUL 后在 pins 里追加一行 |

**输出账本行格式**（`reports/calibration-ledger.jsonl`，append-only，一行一次运行）：

```json
{"ts":"2026-10-28T19:40:00+08:00","tool":"cog-effect-calibrate/v1","window":10,
 "results":[{"id":"CAL-01","name":"同席自证占比","pass":false,
   "metrics":{"v_empty_ratio":0.055,"v_self_ratio":0.004,"echo_ratio":0.42},
   "thresholds":{"v_empty_max":0.10,"v_self_max":0.05,"echo_max":0.30},
   "evidence":["closes.jsonl:254 close rows; 14 v-empty; 1 v==by; 105 field-echo"],
   "drift":"echo_ratio 0.42 > 0.30（字段回显式 closure_evidence 占比超阈）"}],
 "overall":"DRIFT","fail_count":1,
 "note":"design=docs/03-ipd/TR2/R-L3指标校准机制设计_V1_架构席.md"}
```

### 2.3 校准器阈值为什么必须可裁（不代签）

阈值（0.10/0.05/0.30 等）是**校准灵敏度**，不是验收标准；本席给建议值，生效须总裁或独立席裁。脚本把阈值写进账本 `thresholds` 字段，任何一次运行都能复算「当时用的什么口径」——这本身就是「口径留痕」。

---

## 3. baseline 增块设计（functional_metrics + non_regression）

### 3.1 真功能指标块（`functional_metrics`）

字段（逐字，落 `reports/baseline.json`，`status=proposed`）：

```json
"functional_metrics": {
  "schemaVersion": "functional-v1",
  "status": "proposed",
  "items": [
    {"id": "F-COG-02", "title": "R-COG-02 稳态命中（含并发窗）", "tier": "functional",
     "baseline": "上一 ratified 版本稳态 A 组命中（不设固定数字）",
     "source": "tools/cog-tr3/RESULT-*.json + 并发窗重跑",
     "owner": "qa", "evaluator": "tools/cog-effect-calibrate.py --only CAL-02"},
    {"id": "F-REQ-2", "title": "REQ-2 验收用例 PASS", "tier": "functional",
     "baseline": "上一 ratified 版本同用例结果", "source": "tools/cog-acceptance.py",
     "owner": "dev", "evaluator": "ci.sh [2b]"},
    {"id": "F-REQ-5", "title": "REQ-5 验收用例 PASS", "tier": "functional",
     "baseline": "上一 ratified 版本同用例结果", "source": "tools/cog-acceptance.py",
     "owner": "dev", "evaluator": "ci.sh [2b]"}
  ],
  "note": "口径承 PO 计划 §4 ④⑤；生效须总裁裁定后由 PM 席改 status=ratified"
}
```

### 3.2 不劣化规则块（`non_regression`）——**接口留白、不代签**

字段（逐字，落 `reports/baseline.json`）：

```json
"non_regression": {
  "schemaVersion": "nonreg-v1",
  "status": "proposed",
  "effective": false,
  "pending_ruling": "RUL-GATE-SIGNOFF-GAP-20261028-031216",
  "compare": {
    "primary": "F-COG-02 稳态 A/B 命中",
    "fallback": ["F-REQ-2", "F-REQ-5"],
    "flow_metrics": "仅辅证（fail 数/A/B/C claim 计数）"
  },
  "rule": "新版本实跑值不劣于上一 ratified 版本（或对照协议 A 组基线）；不设固定数字及格线；任一主指标严格变差 = 劣化",
  "on_degrade": "block_release（禁止宣称版本达标），写入校准账本 drift",
  "owner": "dev（规则实现）",
  "reviewers": ["陈克劳（语义是否防刷绿）", "PO（项目验收）"],
  "replayer": "python3 tools/cog-effect-calibrate.py --only CAL-02",
  "note": "生效口径须总裁裁（已在台 RUL-GATE-SIGNOFF-GAP-20261028-031216）；本块目前 effective=false，任何工具不得据此阻断发布；总裁裁定后由 PM 席置 effective=true + status=ratified"
}
```

**留白纪律**（对应 VP 指令「设计里留接口不代签」）：
1. 本席只写 `status=proposed` / `effective=false` 的块 + `pending_ruling` 指针；
2. `effective=true`、`status=ratified` 只能由**总裁裁定后**由 PM 席（陈小九）写入；
3. 校准器读块时：`effective=false` ⇒ 只报「待裁」信号，不计入 drift 判定（避免用未生效规则卡发布）。

### 3.3 与既有 ratified 内容的关系（不改语义）

- `gate_criteria` 三条**原文不动**（总裁 ratified，RUL-20261015-5）；
- `functional_metrics` / `non_regression` 为**新增块**，`status=proposed` 不参与现行门禁；
- `golden_env_hits_min=189` 是既有口径（RUL-20261021-3），CAL-04 把它**钉住**，防止静默换算。

---

## 4. 校准台账接入验收门（三种路径，按优先级）

### 路径 A（推荐，最小改动）：`ci.sh` 增一项 run —— **CI-20 指标校准**

```bash
run "指标校准（CAL-01..04，防古德哈特）" python3 tools/cog-effect-calibrate.py
```

- 由**开发席**执行（ci.sh 属开发席文件，本席不越界改）；
- 效果：每轮 ci.sh 都跑校准，账本自动追加；fail 计入 `gate-live-pilot.jsonl`；
- 与 C13 交付物 3 的「JSON 为源」不冲突（CI-20 是 checks[] 中新增一条，`tier=ci`，`attributionOnFail=FLOW`——校准不过=流程/口径问题，不是工具 bug）。

### 路径 B（更强，判据级）：`gates.py` 增 `check_CAL_01`（23→24 判据）

```python
def check_CAL_01() -> tuple[int, str]:
    rc = subprocess.run(["python3", "tools/cog-effect-calibrate.py", "--check"], capture_output=True).returncode
    return (0, "PASS 指标校准无漂移") if rc == 0 else (1, "FAIL 指标漂移（见 reports/calibration-ledger.jsonl 最近一条）")
```

- 同样由**开发席**落（gates.py 属门禁文件）；
- 效果：`gate-live.json` 的 `per_gate[]` 可见 CAL-01，审计/总裁一眼看到「校准」是否在跑。

### 路径 C（读侧串联）：审计/独立验证席的复算路径

- 陈克劳复算入口新增：`python3 tools/cog-effect-calibrate.py --check` + `cat reports/calibration-ledger.jsonl | tail -1`；
- manifest（C13 交付物 5）的 `deliverables[]` 增加 `reports/calibration-ledger.jsonl`，独立验证席复算时连带核对校准结果。

**推荐落地顺序**：A（本轮，开发席 1 行 diff）→ B（下一轮，判据级）→ C（随 manifest 交付链）。

---

## 5. 责任矩阵（RACI，承方案 §7 + PO 计划 §3）

| 活动 | R（执行） | A（问责） | 复评 | 批准 |
|---|---|---|---|---|
| 校准器实现（cog-effect-calibrate.py） | 开发席 陈正飞 | VP 陈小九 | 陈克劳（独立复核「是否真能抓刷绿」） | 总裁（阈值口径） |
| functional_metrics 块生效 | PM 席 陈小九 | VP | 陈克劳（口径是否防刷绿） | **总裁**（RUL 在台） |
| non_regression 块生效 | PM 席 陈小九 | VP | 陈克劳 + PO | **总裁**（RUL-GATE-SIGNOFF-GAP-20261028-031216） |
| 校准接入 ci.sh / gates.py | 开发席 陈正飞 | VP | 陈克劳（复算门禁能跑） | 总裁（合 main） |
| 校准周期定义（每日/每版本） | PO 席 | VP | — | 总裁（如涉预算） |

---

## 6. 验收判据（可机械复算）

| 判据 | 内容 | 复算命令 | 当前状态 |
|---|---|---|---|
| CAL-D1 | 校准脚本存在且可跑（exit 0/1 语义正确） | `python3 tools/cog-effect-calibrate.py --dry-run` | ✅ 本轮落格（本席实现） |
| CAL-D2 | 账本 append-only 且含四校准器结果 | `tail -1 reports/calibration-ledger.jsonl \| python3 -c "import sys,json;d=json.load(sys.stdin);assert len(d['results'])==4"` | ✅ 本轮落格 |
| CAL-D3 | 能检出「fail 不降」漂移（回放审计 G-02 场景） | 账本中 CAL-03 `pass=false` 且 `drift` 含「相邻上升」或「last >= first」 | ✅ 当前实测 fail=6/7 波动 → 检出 |
| CAL-D4 | 能检出「口径换算」（回放 195→189 场景） | 临时改 pins 值 → `--only CAL-04` 必须 drift（不落账本 dry-run 探针） | 待独立席探针（本席不给自己盖章） |
| CAL-D5 | baseline 增 functional_metrics + non_regression（proposed/effective=false） | `python3 -c "import json;d=json.load(open('reports/baseline.json'));print(d['functional_metrics']['status'],d['non_regression']['effective'])"` | ✅ 本轮落格（`proposed False`） |
| CAL-D6 | 校准接入门禁（路径 A 或 B） | `grep -n 'cog-effect-calibrate' tools/ci.sh scripts/checklist/gates.py` | ⏳ 待开发席（本席只给 diff） |

---

## 7. 待总裁裁定 / 待独立席复评（只列，不裁）

1. **非劣化规则生效口径**：`RUL-GATE-SIGNOFF-GAP-20261028-031216`（已在台，CCB#29 采纳 R-T1）——生效前 `non_regression.effective=false`，不得据此阻断发布。
2. **functional_metrics 口径**：F-COG-02 稳态 A/B 命中是否作主指标、是否含并发窗（审计 §7 待裁 3：空闲窗 5/5 能否作正式证据）。
3. **校准阈值**（CAL-01 0.10/0.05/0.30、CAL-02 同源度 0.5、CAL-03 窗口内无上升）是否认可——本席给建议值，生效须裁。
4. **校准周期**：每日（挂 ci-daily.timer）还是每版本（Cxx 发布前）？涉及预算/成本口径 → `BUDGET_COST_CHANGE` 类别如命中则另行上台。
5. **校准器归属**：本席实现（本轮应急，因 C13 余件+巡检缺口），后续是否移交开发席维护。

---

## 8. 红线自检（承 L1/L2 与方案 §15）

- 本文档 + 校准器 + 账本均为**架构席设计/实现产出**；`verified_by` 留空，不自签、不建单、不代总裁裁；
- 校准器**不改** `reports/baseline.json` 既有语义、不改 `data/baselines/*.json`、不改 `ci.sh`/`gates.py`（只给 diff）；
- 账本 append-only：`reports/calibration-ledger.jsonl` 只追加；
- 不写 `/home/cx/vcompany`；
- 「校准器自身」的独立复核由陈克劳执行（本席不自证）。

---

## 附录 A · 校准器实现要点（对应 §2.2 规则）

1. **CAL-01**：`closes.jsonl` 中取 `status=="closed"` 且 `action in (None, "close")` 行，最近 100 条；`v` 空 / `v==by`（seat 归一剥括号）/ `closure_evidence` 命中字段回显正则（`^reviewed_by=.*; verified_by_ag=.*$` 且长度 < 40）三项计数。
2. **CAL-02**：改进项从 `reports/VP-pilot-COG-process-improvement.md` §1 的 `### 改进 N：` 标题抽取；映射表内置（改进 1→未落格、2→CI-15/16、3→CI-13、4→CI-12、5→未落格、6→未落格，逐项写明判据），同源度=改进文档首行 `编制：` 席位 vs 基线方案首行 `编制：` 席位是否相同。
3. **CAL-03**：`gate-live-pilot.jsonl` 最近 W 轮 `fail` 序列；`drift` 条件 = `last >= first` 或存在相邻上升；`baseline_version` 覆盖率同样本窗口。
4. **CAL-04**：`data/governance/metric-pins.json` 每项 `{id, file, pointer, value, ruling, pinned_at}`；JSON pointer 解析当前值；不等则查 `reviews-site/data/ruling-signs.jsonl` 是否有 `ts > pinned_at` 且 `note/id` 含该 pin id 的裁决行，无则 drift。

—— 陈方弦（架构师席） · 2026-10-28 · WO-AUDIT-11 R-L3 设计
