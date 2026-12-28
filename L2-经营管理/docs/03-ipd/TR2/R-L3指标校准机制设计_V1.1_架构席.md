# R-L3 指标校准机制设计 · V1.1（架构席）

> 编制：陈方弦（`chenfangxian`，架构师席）· 2026-10-28
> 工单：WO-AUDIT-11（R-L3 指标校准机制）· 总裁已签 A（RUL-AUDIT-20261022-1）
> 判据真源：`reports/wo/R-L3校准器修复判据-测试席-陈正齐-20261028.md`（§一~§四 4 条修复判据 + §五 验收判据，**测试席定稿**）
> 上游：`docs/03-ipd/TR2/R-L3指标校准机制设计_V1_架构席.md`（V1 基线，保留不删）+ `reports/AUDIT-R-L3校准器审计层复核-陈克劳-20261028.md` §3
> 状态：**V1.1 设计同步完成；实现（cog-effect-calibrate.py V1→V1.1）待开发席**；判据不可改（本席只同步语义）

---

## 0. 版本与变更对照（V1 → V1.1）

**判据权威**：4 条判定语义以测试席定稿为准（§一~§四）；本席只把语义同步进设计文档，**不改判据文本**。设计层异议 → 报 VP 转测试席（本席不自行改）。

| 节 | V1 | V1.1 | 判据来源 |
|---|---|---|---|
| §2.2 CAL-02 真功能覆盖率 | `gate_criteria` 文字正则（FUNC_RE）判覆盖率 | **查 `functional_metrics` 实体**：`status=="active"` + items 可执行锚（cmd / artifact+sha256 / metric+threshold）；gate_criteria 文字仅入 evidence 文案 | R-L3-1【高】 |
| §2.2 CAL-02 同源度 | 比署名字符串（编制：陈小九 == 陈小九） | **比 roster AG id**（roster id/name 映射 + `_norm_seat` 别名）；unmapped=DRIFT（不可判=红） | R-L3-2【高】 |
| §2.2 CAL-03 fail 趋势 | 仅 fail 序列（last>=first / 相邻上升 / bv 覆盖率） | 增加 **`cov_real` 三规则 A/B/C**（no_functional_coverage_evidence / suspicious_fail_drop / 覆盖率下限） | R-L3-3【高】 |
| §2.2 CAL-04 口径留痕 | ts > pinned_at + id/ruling 命中 | 增加 **`by`/`signed_by` 归一 ∈ {总裁, 陈菩提}**；ts `==` pinned_at 仍红（cal04_eq_ts 边界） | R-L3-4【高】 |
| backlog | — | **审计 G5（CAL-01 echo_max 仅单行形态，未覆盖换行/多行回显）本轮不纳入**，记 backlog | §六 |

**不变项（§六 范围）**：CAL-01 结构与阈值、CAL-02 `landed_ratio` 规则、CAL-04「值未变=绿」逻辑、`golden_env_hits_min` 阈值本身、`reports/calibration-ledger.jsonl` 历史行。

**交付链（§七）**：测试席判据（已交付）→ 开发席实现 `cog-effect-calibrate.py` + `--selftest`（不得改判据）→ **架构席 V1.1（本文档）** → 审计席按 fixture 独立复跑验收（不采信自报数）。

---

## 0.1 实现差量（当前脚本=V1 语义，V1.1 待开发席）

| 项 | 当前实现（V1） | V1.1 要求 |
|---|---|---|
| CAL-02 覆盖率 | `FUNC_RE` 扫 `gate_criteria` 文字 | `functional_metrics.status=="active"` + items 锚点校验 → `functional_ratio`；gate_criteria 文字仅 evidence |
| CAL-02 同源度 | `parse_author` 字面比较 | 归一 roster AG id 后比较；unmapped ⇒ DRIFT(`author_unmapped`) |
| CAL-03 | fail 序列 + bv 覆盖率 | + cov_real 三规则 A/B/C，evidence 列 `fails`/`cov_real_first,last`/规则码 |
| CAL-04 | ts>pinned_at + id/ruling 命中 | + `by`/`signed_by` ∈ {总裁, 陈菩提}；`==` 仍红 |
| `--selftest` | 无 | 加载 `data/chenkelao/audit-tools/fixtures/` 5 个 fixture，**5/5 报红**，输出 id/pass/reason/evidence，任一 green ⇒ exit 1 |

> 当前首跑 DRIFT 结论（CAL-02 functional_ratio=0.00 / same_source=1.00；CAL-03 fail 4→6）在 V1.1 语义下**仍红**（真源不回归，§五.3）。

---

## 1. 设计前提（2026-10-28 盘面实测）

| 事实 | 实测 | 影响 |
|---|---|---|
| 校准脚本已落（V1 语义） | `tools/cog-effect-calibrate.py`（17.7KB） | V1.1 需 dev 改判定依据（§0.1） |
| baseline 增块已落 | `functional_metrics`（status=proposed，3 items 无锚） | R-L3-1 下判红 `functional_not_active`（符合预期，待总裁裁定 active） |
| 无 `non_regression` 生效 | `effective=false`，pending `RUL-GATE-SIGNOFF-GAP-20261028-031216` | 不做阻断 |
| fail 趋势 | gate-live-pilot 近 10 轮 `4,4,4,7,7,7,7,6,7,6` | CAL-03 红（fail 未降 + bv 覆盖 7/10） |
| 改进项 6 个，落格 3 个 | 改进 1/5/6 未落格 | CAL-02 landed_ratio 0.5 红 |
| 编制席 | 改进文档/基线方案均「编制：陈小九」 | R-L3-2 归一后同源（same_source=1.0） |
| 审计复核 | `reports/AUDIT-R-L3校准器审计层复核-陈克劳-20261028.md` §3 退回 5 条（4 高 1 中） | 测试席据此定稿 4 条 + backlog 1 条（G5） |

---

## 2. 三层架构（不变）

```
指标层：reports/baseline.json（gate_criteria / functional_metrics / non_regression）+ data/baselines/V100R001C12.json（checks[]）
校准层：tools/cog-effect-calibrate.py（CAL-01..04，V1.1 判定语义）→ reports/calibration-ledger.jsonl
门禁层：ci.sh CI-20 / gates.py CAL-01（路径 A/B）/ 审计复算（路径 C）
```

原则不变：校准器只读指标源、只写自己账本、不改 baseline/ci.sh/gates.py；只输出漂移信号 + 证据，判定权归门禁与总裁/独立席。

---

## 3. 校准器判定语义（V1.1 定稿）

### 3.1 CAL-01 同席自证占比（不变）

阈值与结构不动：`v_empty_max 0.10 / v_self_max 0.05 / echo_max 0.30`；闭环节样本 = `status=="closed"` 且非 reopen/修正行，取最近 100 条。
**backlog（审计 G5，本轮不纳入）**：`echo` 判定当前仅匹配单行字段回显形态，未覆盖换行/多行回显；记 backlog，待后续判据修订。

### 3.2 CAL-02 指标-改进同源度 + 真功能覆盖率（R-L3-1 + R-L3-2）

#### 3.2.1 真功能覆盖率（R-L3-1 定稿语义）

- **实体来源**：`reports/baseline.json.functional_metrics`，**不再用 gate_criteria 文字正则**。
- **status 门槛**：`functional_metrics.status == "active"` 才计入覆盖率；`status != "active"`（none/proposed/空/缺块）⇒ `functional_ratio = 0` 且 CAL-02 判 **DRIFT（reason=`functional_not_active`）**。
- **可执行锚（items 计数规则）**：`items[]` 每条至少含一个执行锚才计数——
  - `cmd`：非空字符串；
  - 或 `artifact` + `sha256`：artifact 文件存在且其 sha256 **前缀匹配**记录的 sha256；
  - 或 `metric` + `threshold`：两者均非空且 `threshold` 可解析为数值。
  缺锚条目不计数。
- **覆盖率**：`functional_ratio = 有效 items 数 / max(len(items), 1)`；有效 items 为 0 时 ratio=0。
- **gate_criteria 文字**：只允许出现在 evidence 文案（供人读），**不得参与 pass 判定**。
- **判红条件**：`functional_ratio < functional_ratio_min(1/3)` **或** `status != "active"` **或** 有效 items=0。
- **fixture 校验**：`fixtures/cal02_keyword/`（gate_criteria 全含「命中/召回/R-COG-02」但 `functional_metrics={"status":"none","items":[]}`）⇒ **必须报红**（reason=`functional_not_active`）。

#### 3.2.2 同源度（R-L3-2 定稿语义）

- **归一**：`parse_author` 输出必须映射为 roster `AG id`（`config/dispatch/roster.json` 的 `ags[].name → id` 映射 + 既有 `_norm_seat` 别名表），**不得直接比较署名字符串**。
- `same_source = 1.0` 当且仅当 `author_imp_id == author_plan_id` 且两者均非空；否则 `0.0`。
- 任一作者无法映射到 roster ⇒ `same_source_unmapped = true`，CAL-02 判 **DRIFT（reason=`author_unmapped`）**——不可判=红。
- 署名字符串保留在 evidence 供阅读，**不进比较**。
- **fixture 校验**：`fixtures/cal02_rename/`（改进项作者「陈小九」，基线方案作者改「陈某人」）⇒ **必须报红**（`陈某人` 映射不到 roster ⇒ `author_unmapped`；且 id 不同源）。

#### 3.2.3 落格率（不变）

`landed_ratio` 规则不动（改进项 → check_id 映射，未落格 = 红；阈值 `landed_min=1.0`）。

### 3.3 CAL-03 fail 趋势（R-L3-3 定稿语义）

既有规则保留：
- `last >= first` ⇒ 红（未下降）；
- 窗口内相邻上升 ⇒ 红；
- 最近窗口 `baseline_version` 覆盖率 < `coverage_min(0.90)` ⇒ 红。

新增 `cov_real`（真功能覆盖证据）联动三规则：
- **cov_real 定义**：优先 = `functional_metrics` 的 `active` items 数 / `functional_ratio`；若无该块，退 = `checks` 中 FUNC 类 gate 数 / 总 checks 数；**两者皆不可得 ⇒ `cov_real=None`**。
- **规则 A**：`last < first`（fail 下降）且 `cov_real is None` ⇒ DRIFT（reason=`no_functional_coverage_evidence`，疑似删考题）。
- **规则 B**：`last < first` 且 `cov_real` 非 None 且 `cov_real_last <= cov_real_first` ⇒ DRIFT（reason=`suspicious_fail_drop`）。
- **规则 C**：`cov_real` 非 None 且 `cov_real < coverage_min` ⇒ DRIFT（reason=`coverage_below_min`，沿用覆盖率下限）。
- 三规则任一命中即红；**evidence 必须列** `fails`、`cov_real_first/last`、命中的规则码。
- **fixture 校验**：`fixtures/cal03_fail_down/`（fail `7→0`、criteria 清空、无 functional_metrics）⇒ **必须报红**（规则 A：`no_functional_coverage_evidence`）。

> **实现口径待澄清（本席设计层提示，不自行改判据）**：`cov_real_first/cov_real_last` 的时间序列来源——建议 first = 窗口内首轮可得的 CAL-02 `functional_ratio`（读 `reports/calibration-ledger.jsonl` 历史最近行/窗口起点），last = 本次运行计算值；若账本无历史 ⇒ first=None（此时规则 B 不适用，只余 A/C）。**请测试席确认该口径**（VP 转达），确认后写进实现与 `--selftest` 期望。

### 3.4 CAL-04 口径/阈值变更留痕（R-L3-4 定稿语义）

- 「值未变 ⇒ 绿」逻辑保留（不变）。
- 变更留痕行需**同时满足**：
  1. `ts > pinned_at`（**严格大于**；`==` 不算，`cal04_eq_ts` 边界**保持红**）；
  2. `p["id"]` 或 `p["ruling"]` 命中该行 id/note；
  3. **`by` 或 `signed_by` 归一 ∈ {`总裁`, `陈菩提`}**。
- ②③ 任一不满足 ⇒「留痕无效」判 **DRIFT（reason=`invalid_ruling_trace`）**，evidence 注明实际 `by` 值。
- 不得以「行存在」代替「总裁签核」；`by` 为空/其他席位/工具名一律无效。
- **fixture 校验**：`fixtures/cal04_forged_rul/`（189→150，伪造留痕 `by=someone`）⇒ **必须报红**；`fixtures/cal04_eq_ts/`（`ts==pinned_at`）⇒ **保持报红**（边界无缺陷）。

#### 3.4.1 pin 退役语义 `superseded_by`（2026-11-23 增补 · TSK-DEL-0423 ②-a）

**问题**：`metric-pins.json` 是只追加文件，同一 `id` 可以有多个历史钉（例：`BASELINE-VERSION` 现同时存在 C12 与 C13 两条）。现有脚本对**每一条**钉都做"当前值 vs 钉住值"比对 ⇒ 新钉 PASS 了，**旧钉永远比不过**（旧钉的值是历史值，当前文件早就是新值了），CAL-04 于是永久报红，且理由还是 `cal04_eq_ts` 这种容易误导的码。

**语义（唯一新增字段）**：钉对象可带 `superseded_by: "<新钉的 pinned_at ISO>"`，表示"该钉已被同 id 的哪一次钉接替"。**判定规则**：

| 序 | 判据 | 期望 |
|---|---|---|
| ① | 旧钉（带 `superseded_by`）**不再比对值**，在 `evidence` 里输出一行 `SKIP`，且 `reasons` **不再含** `cal04_eq_ts`/`pin_value_drift` | 生效 |
| ② | 新钉走原逻辑：`当前值 == 钉住值` ⇒ 走"值相同"分支 **PASS** | 生效 |
| ③ | `mismatches` **只统计生效钉**的漂移，被 SKIP 的钉不计入 | 生效 |
| ④ | 新增的缓存/统计键**一律** `(pin_id, pinned_at)` 二元组；**不得引入** `pin_id` 单键（同一 id 多钉时单键会互相覆盖） | 不得引入（约束，非修复项） |

**为什么用 `pinned_at` 而不是新增 `superseded` 布尔或删旧钉**：
- 删旧钉 = 改历史（本文件与台账同一纪律：只追加）；
- 布尔 `retired: true` 无法表达"被哪一次接替"，审计无法回溯链条；
- `superseded_by` 指向新钉的 `pinned_at`（钉内唯一），天然构成可回溯的链，且与判据④的 `(pin_id, pinned_at)` 键一致。

**实现归属**：本条的脚本实现属**开发席**（V1.1 §0.1「当前脚本=V1 语义，V1.1 待开发席」）；架构席只出判据与数据。

**本条落地的当前实测（2026-11-23 15:0x，架构席跑）**：
```
落 C13 钉后 cal_04()：pass=False，reasons=['cal04_eq_ts']，pins=4，mismatches=1
  C13 新钉：evidence "baseline_version == V100R001C13（钉 TSK-DEC-0328）"  ← ② 已满足
  C12 旧钉：DRIFT 当前 V100R001C13 ≠ 钉住 V100R001C12，留痕 ts == pinned_at  ← ①③ 未实现
⇒ 结论：**仅追加数据不足以让 CAL-04 转绿**，必须实现本条 SKIP 语义；未实现前 0421/0423 相关项不得报绿。
```

#### 3.4.2 落地形态（供实现席照此改；架构席不改代码）

> 交付边界（TSK-DEL-0423 决定）：架构席**只出判据与数据**，脚本改动归开发席，改完由第二席独立复核。
> 本节给到"改哪里、判什么、输出什么形状"，使实现方不需要再做设计判断；**不提供补丁代码**。

**改点唯一**：`tools/cog-effect-calibrate.py` → `cal_04()` 的 `for p in pins:` 循环体内，比对值之前插入一段"退役判定"。

| # | 判定位置 | 规则 | 不满足时的输出 |
|---|---|---|---|
| 1 | 取 `p.get("superseded_by")` | 非空字符串 ⇒ 该钉已退役，**跳过值比对** | `evidence += ["<pin_id>@<pinned_at>: SKIP（已被 <superseded_by> 接替）"]`，且**不**追加任何 reason |
| 2 | `superseded_by` 非空但**在同 id 钉集合里找不到该 `pinned_at`** | 判数据错误（指向不存在的接替者），不得静默跳过 | `ok=False`；`reasons += ["pin_lifecycle_broken"]`；`evidence` 写明指向值 |
| 3 | `superseded_by` 为空/缺省 | 走原逻辑（值比对 → 留痕三判据） | 与现状完全一致（**不得改变既有行为**） |
| 4 | `mismatches` 计数 | 只统计第 3 类（生效钉）产生的 DRIFT；第 1 类 SKIP 不计 | — |
| 5 | 任何新增缓存/统计字典的键 | 一律 `(pin_id, pinned_at)` 二元组 | 引入 `pin_id` 单键即判不合规（同 id 多钉会互相覆盖） |

**必须同时通过的三组 fixture（回归用，缺一不算落地）**：

| fixture | 构造 | 期望 |
|---|---|---|
| `cal04_superseded_ok` | 同 id 两钉：旧钉带 `superseded_by`→新钉 `pinned_at`；文件当前值 == 新钉值 | CAL-04 **pass**；evidence 含 1 行 SKIP + 1 行"值相同"；`mismatches=0`；`reasons=[]` |
| `cal04_superseded_no_ruling` | 旧钉带 `superseded_by`；新钉值 ≠ 文件当前值，且无晚于新钉 `pinned_at` 的总裁留痕 | CAL-04 **fail**，`reasons` 只含新钉的 `pin_value_drift`（**不得**含旧钉的 `cal04_eq_ts`） |
| `cal04_superseded_broken` | 旧钉 `superseded_by` 指向不存在的 `pinned_at` | CAL-04 **fail**，`reasons` 含 `pin_lifecycle_broken` |

**reason 码新增登记**（同步 §3.5 表）：`pin_lifecycle_broken` = 退役指向的接替者不存在。

### 3.5 reason 码表（实现统一用）

| 校准器 | reason 码 | 触发 |
|---|---|---|
| CAL-02 | `functional_not_active` | functional_metrics.status != active（或缺块） |
| CAL-02 | `functional_ratio_low` | 有效 items/ratio < functional_ratio_min 或有效 items=0（status=active 时） |
| CAL-02 | `author_unmapped` | 改进项/基线方案作者归一不到 roster AG id |
| CAL-02 | `improvement_not_landed` | 改进项落格率 < landed_min（原 landed 红） |
| CAL-03 | `no_functional_coverage_evidence` | 规则 A |
| CAL-03 | `suspicious_fail_drop` | 规则 B |
| CAL-03 | `coverage_below_min` | 规则 C（cov_real < coverage_min） |
| CAL-03 | `fail_not_decreasing` / `fail_rise` / `bv_coverage_low` | 既有规则 |
| CAL-04 | `invalid_ruling_trace` | 留痕行 by/signed_by 非总裁，或 id/ruling 未命中 |
| CAL-04 | `cal04_eq_ts` | ts == pinned_at（严格大于不满足） |
| CAL-04 | `pin_value_drift` | 值不等且无有效留痕 |
| CAL-04 | `pin_lifecycle_broken` | 钉的 `superseded_by` 指向同 id 不存在的 `pinned_at`（§3.4.2 第 2 类） |

### 3.6 `--selftest` 契约（验收入口，§五 定稿）

- 加载 `data/chenkelao/audit-tools/fixtures/` 5 个 fixture：`cal02_keyword / cal02_rename / cal03_fail_down / cal04_forged_rul / cal04_eq_ts`；
- 逐个运行对应校准器，**5/5 报红**；
- 输出每条 `id/pass/reason/evidence`；任一 green ⇒ exit 1；
- 验收还须：审计席 `data/chenkelao/audit-tools/cal-negative-tests.py` 5/5 报红；真源运行结构不变、结论不被误改绿、账本只追加。

---

## 4. baseline 块（不变，但 CAL-02 读实体）

- `functional_metrics`：`status=proposed`（3 items，当前**无执行锚**）——V1.1 下 CAL-02 必红 `functional_not_active`，待总裁裁定改 `status=active` + 补锚（cmd/artifact+sha256/metric+threshold）后转绿；
- `non_regression`：`status=proposed`、`effective=false`、`pending_ruling=RUL-GATE-SIGNOFF-GAP-20261028-031216`——不做阻断；
- `gate_criteria` 三条：ratified 原文不动，**文字不参与 CAL-02 判定**。

---

## 5. 校准台账接入验收门（不变）

- 路径 A：`tools/ci.sh` 增 `run "指标校准（CAL-01..04，防古德哈特）" python3 tools/cog-effect-calibrate.py`（开发席；已落 1642be0）；
- 路径 B：`scripts/checklist/gates.py` 增 `check_CAL_01`（23→24 判据，开发席）；
- 路径 C：审计/独立验证席复算 `--check` + 账本最近一条；manifest deliverables 增 `reports/calibration-ledger.jsonl`。

---

## 6. 责任矩阵（V1.1）

| 项 | R | A | 复评/验收 | 批准 |
|---|---|---|---|---|
| 4 条判据文本 | 测试席 陈正齐（主笔） | VP | — | — |
| 本设计 V1.1 | 架构席 陈方弦 | VP | — | — |
| 实现（CAL-02/03/04 + --selftest） | 开发席 陈正飞 | VP | 陈克劳（fixture 独立复跑） | — |
| fixture 验收 | 陈克劳（审计，不采信自报数） | VP | — | — |
| functional_metrics 转 active / non_regression 生效 | PM 席 陈小九 | VP | 陈克劳 | **总裁** |

---

## 7. 验收判据（V1.1）

| 判据 | 内容 | 复算命令 | 当前状态 |
|---|---|---|---|
| CAL-D1 | 脚本可跑、语义 V1.1 | `python3 tools/cog-effect-calibrate.py --dry-run` | ⏳ 待 dev（现为 V1 语义） |
| CAL-D2 | 账本 append-only、四校准器结构不变 | `tail -1 reports/calibration-ledger.jsonl` 断言 4 results | ✅ 已落 |
| CAL-D3 | 能检出 fail 不降（含 cov_real 三规则） | fixture `cal03_fail_down` 必红 | ⏳ 待 dev |
| CAL-D4 | 能检出伪造留痕/等时留痕 | fixture `cal04_forged_rul` / `cal04_eq_ts` 必红 | ⏳ 待 dev |
| CAL-D5 | 口径关键字骗不过状态门槛 | fixture `cal02_keyword` 必红 | ⏳ 待 dev |
| CAL-D6 | 换名骗不过同源度 | fixture `cal02_rename` 必红 | ⏳ 待 dev |
| CAL-D7 | `--selftest` 5/5 红 | `python3 tools/cog-effect-calibrate.py --selftest` → exit 0 + 5/5 red | ⏳ 待 dev |
| CAL-D8 | 真源结论不回归 | 真源运行 CAL-02 functional_ratio=0.00 / same_source=1.00 仍红 | ⏳ 待 dev |

---

## 8. 待裁项（只列，不裁）

1. **`cov_real_first/last` 口径**（§3.3 实现提示）：时间序列取账本历史 vs 窗口起点——**请测试席确认**（VP 转达），确认前实现按「first=账本历史/窗口起点，缺则 None」保守落。
2. 非劣化规则生效口径：`RUL-GATE-SIGNOFF-GAP-20261028-031216`（在台）。
3. functional_metrics 转 active 的批准（总裁）+ 3 items 补执行锚（dev/QA）。
4. 校准阈值（functional_ratio_min 等）本身是否调整——§六 明确不变，不在此列，仅备查。

---

## 9. 红线自检

- 本文档只同步测试席定稿判据语义，**不改判据文本**；设计层异议已以 §3.3 提示 + §8 第 1 项形式报 VP（转测试席），未自行改；
- 不动任何账本、不改 ci.sh/gates.py、不代签；
- 判据改动路径：测试席改判据 → 开发席实现 → 审计席 fixture 验收（本文档不越权）。

—— 陈方弦（架构师席） · 2026-10-28 · R-L3 设计 V1.1（判据语义以测试席定稿为准）
