# WO-REV-SAG 需求缺失 · 拟答复草稿

> **状态：拟答复草稿，待总裁确认闭环**（§15：REQ 席不自签、不代答、不闭环）
> AG：chenxiaojiu（REQ 席受托）｜日期：2026-10-09（Asia/Shanghai）
> 对应评审批注：**#17**（`01-OR-list` · 全文/全局 · severity=**中**）
> 批注原文：「smartag 项目新增的几个需求，怎么没开评审（没进评审），这里全是 CG 认知层的需求啊？」
> 真源：`reviews-site/raw/01-OR-list.md` · `docs/ipd/TR1/01-OR-list-merged.md` · `/home/cx/smartag/submission/tr1-or-list.json` · `reviews-site/serve.py`（`CHAPTERS` / `_docs_list`）

---

## 0. 结论摘要（供总裁预审，非裁决）

| 维度 | 可复算结论（REQ 席） | 缺口类型 | 未解风险 |
|------|----------------------|----------|----------|
| **批注 #17 根因** | 总裁当时打开的篇目是 **`01-OR-list`（仅 COG，7 条 OR-COG）**；SmartAG 的 **8 条 OR-SAG 不在该页**，而在 **`01-OR-list-merged`（15 条）** 与 **`smartag-TR1` 工作台** | **评审导航/默认篇目缺口** | 未改默认页前，会继续「只见 COG、不见 SAG」 |
| **OR 计数** | OR-COG **7**；OR-SAG **8**；合并 **15**；**无 OR-SAG-009+** | **无新增 OR 编号体**（演进内容在 TR2/SR/设计稿） | 10 月 TR2 路由/并发等待 **未升格为 OR** 时，验收无法按编号取件 |
| **R-SAG 表** | **不存在** `R-SAG-xx` 编号表；SAG 功能需求以 **`submission/TR1-需求分析.md` §2 OR 表（8 行）** 为 TR1 口径 | **命名/结构不一致**（COG 有 R-COG-01..18，SAG 无对称 R 层） | 合并评审时 C2 章 **只挂 COG `02-需求分析`**，易误判「评审包无 SAG 需求分析」 |
| **评审包 docs** | `_docs_list` **含** `01-OR-list-merged`、`smartag-TR1`；**不含** 独立 HTML 篇目如 `smartag-TR1-需求分析`；`raw/smartag/` 有 **13** 份镜像 **未逐篇渲染** | **包内材料层级缺口**（镜像在 raw，总裁 UI 未并列 C2） | SmartAG TR1 九项字段/OR 明细主要靠 merged + 工作台 API，**非**与 COG 同级的可批注 HTML 链 |

---

## 1. 复算：OR-COG / OR-SAG 条目与 R-SAG

### 1.1 计数（2026-10-09 本机复跑）

| 对象 | 路径 | 计数 | 说明 |
|------|------|------|------|
| OR-COG 总览行 | `reviews-site/raw/01-OR-list.md` | **7** | `OR-COG-001` … `007` |
| OR-COG 唯一 ID | 同上 | **7** | `rg -o 'OR-COG-[0-9]{3}' … \| sort -u \| wc -l` |
| OR-SAG JSON | `/home/cx/smartag/submission/tr1-or-list.json` | **8** | `jq '[.ors[]] \| length'` |
| OR-SAG 唯一 ID | 同上 | **8** | `OR-SAG-001` … `008` |
| 合并总览 | `docs/ipd/TR1/01-OR-list-merged.md` | **8 + 7 = 15** | `rg -c '^\| \*\*OR-SAG-'` → 8；`OR-COG` → 7 |
| R-COG 功能需求 | `reviews-site/raw/02-需求分析.md` §4 | **18** | `rg -o '\*\*R-COG-[0-9]+\*\*' … \| sort -u \| wc -l` |
| R-SAG 功能需求 | smartag 全仓 | **0** | 无 `R-SAG-xx` 表；仅 OR 表 + TR2 `SR-xxx` |

**R-SAG 表是否存在：否。** 对照 COG：`02-需求分析.md` 用 `R-COG-xx`；SmartAG 用 `submission/TR1-需求分析.md` 的 **OR 验收矩阵**，TR2 用 `docs/06-TR2-decomposition.md` 的 **SR**（31 条量级），**未**建 IPD 模版意义上的 `R-SAG` 章节。

### 1.2 复算命令（可原样重跑）

```bash
# OR-COG（评审站 raw + IPD 真源应一致）
rg -c '^\| \*\*OR-COG-' /home/cx/dptest/reviews-site/raw/01-OR-list.md
rg -o 'OR-COG-[0-9]{3}' /home/cx/dptest/reviews-site/raw/01-OR-list.md | sort -u | wc -l

# OR-SAG
jq '[.ors[]] | length' /home/cx/smartag/submission/tr1-or-list.json
jq -r '.ors[].orId' /home/cx/smartag/submission/tr1-or-list.json | sort -u | wc -l

# 合并 OR 列表（生成/校验）
python3 /home/cx/dptest/tools/build-unified-or-list.py --check

# 合并 md 行数
rg -c '^\| \*\*OR-SAG-' /home/cx/dptest/docs/ipd/TR1/01-OR-list-merged.md
rg -c '^\| \*\*OR-COG-' /home/cx/dptest/docs/ipd/TR1/01-OR-list-merged.md

# R 层
rg -o '\*\*R-COG-[0-9]+\*\*' /home/cx/dptest/reviews-site/raw/02-需求分析.md | sort -u | wc -l
rg -l 'R-SAG' /home/cx/smartag/submission /home/cx/smartag/docs || echo 'R-SAG table: none'

# smartag「新增 OR 编号」探针（无 009+）
rg -o 'OR-SAG-[0-9]+' /home/cx/smartag/submission/tr1-or-list.json | sort -u
```

### 1.3 smartag「新增需求」是否进评审包

**口径说明：** 仓内 **无新 OR 编号**（仍为 001..008）；总裁所称「新增」在 REQ 席复算下对应两类事实：

| 类别 | 内容 | 是否进评审包（可批注 HTML / summary docs） |
|------|------|---------------------------------------------|
| **A. TR1 OR-SAG 八条**（2026-10-05 提交包） | `tr1-or-list.json` + FT 锚 | **部分**：`01-OR-list-merged` ✅；`01-OR-list` ❌；`smartag-TR1` ✅（C? 未归类） |
| **B. TR2 演进**（路由/并发/GAP WO、`docs/01-routing-strategy.md` 等，10-06 后大量 commit） | 设计 + SR/WO，**未增 OR-SAG-009** | ** largely 否**（未进 C1 OR 表；部分仅在 smartag 仓与 COG 路由附录） |

**真源标题不一致（需 REQ 对齐，非裁决）：** 同 ID `OR-SAG-004` 在 `submission/TR1-需求分析.md` 表头为「**团队集成**」，在 `tr1-or-list.json` / merged 为「**建单强制验收标准**」——属 **文档漂移**，加剧「需求在哪份真源」困惑。

```bash
rg 'OR-SAG-004' /home/cx/smartag/submission/TR1-需求分析.md /home/cx/smartag/submission/tr1-or-list.json
```

---

## 2. 复算：评审包 `_docs_list` 与 SmartAG 材料

### 2.1 API

```bash
curl -sS http://127.0.0.1:8300/api/summary | jq -r '.docs[].doc' | sort
curl -sS http://127.0.0.1:8300/api/summary | jq -r '.docs[].doc' | rg -i 'smartag|merged|OR-list'
curl -sS http://127.0.0.1:8300/api/summary | jq '.chapters[] | select(.chapter=="C1" or .chapter=="C2" or .chapter=="C?")'
```

### 2.2 复算结果（2026-10-09）

- **`/api/summary` → `docs` 共 17 篇**（含 `summary` 置顶逻辑在 UI，API 列表见上命令）。
- **与 SmartAG 直接相关：** `smartag-TR1`、`01-OR-list-merged`（含 8 条 OR-SAG 明细）。
- **仅 COG：** `01-OR-list`、`02-需求分析`（C2 **仅**此一篇，无 SmartAG 需求分析 HTML）。
- **`reviews-site/raw/smartag/`：** 13 文件（含 `TR1-需求分析.md`、`tr1-or-list.json` 等）——**镜像备查，非 `_docs_list` 独立篇目**。
- **`serve.py` `CHAPTERS`：** C1=OR 列表（`01-OR-list` + merged）；C2=需求分析（**只有** `02-需求分析`）；`smartag-TR1` 落在 **C? 未归类**。

**结论：** 评审包 **机制上** 已纳入 SAG OR（merged + 工作台），但 **总裁批注所依篇目 `01-OR-list` 故意/历史原因只展示 COG**；SAG TR1 需求分析 **未与 COG 并列进入 C2 可批注页**——与 #17 观感一致。

---

## 3. 方案草案：SAG 需求表补齐 vs 裁剪（须总裁 + VP 联签项标出）

### 3.1 拟推荐路径 **P-A：补齐评审可见性 + 真源对齐**（不动范围，先让「开电脑能看见 SAG」）

| 步骤 | 动作 | 落点 | 联签 |
|------|------|------|------|
| A1 | **`01-OR-list` 页顶** 增加醒目链：「本页仅 COG；SmartAG 见 [01-OR-list-merged](…) / [smartag-TR1](…)」 | `/home/cx/dptest/reviews-site` 渲染源 / sync 脚本 | ENG 可实施；**总裁确认默认 OR 入口是否改为 merged** |
| A2 | 从 `raw/smartag/TR1-需求分析.md` **生成** `smartag-TR1-需求分析.html`，纳入 `_docs_list`，并在 `CHAPTERS` C2 **并列** COG/SAG | `/home/cx/dptest/reviews-site` | VP 确认 C2 双项目并列是否符合 IPD |
| A3 | **真源对齐**：`TR1-需求分析.md` §2 OR 表标题/描述与 `tr1-or-list.json` 逐条 diff 归零（先修 **OR-SAG-004** 等漂移） | `/home/cx/smartag/submission/` | REQ+QA 走查；**不自签 verdict** |
| A4 | （可选）在 SAG 侧增 **§4 功能需求 `R-SAG-01..n`**，与 8 条 OR 一一映射（对齐 COG `R-COG` 习惯） | `/home/cx/smartag/submission/TR1-需求分析.md` | **VP 确认**是否引入第二编号层，避免与 TR2 SR 三重编号 |

### 3.2 备选路径 **P-B：裁剪 SmartAG TR1 出本次合并评审**（范围收缩）

适用条件：总裁意图为「本轮 IPD 只决 COG TR1/TR2，SmartAG 另开评审」。

| 动作 | 依据 | **须总裁 + VP 联签** |
|------|------|----------------------|
| 自 merged 评审包 **临时隐藏** OR-SAG 明细（或 merged 标记 `scope=COG-only`） | PDCP/裁剪纪律：未过 TR1 的项目不得借 COG 包「搭车」签 GO | **是** |
| SmartAG 8 条 OR **状态保持 `in_review`**，单独 `smartag-TR1` 过点后再并回统一 OR | `07-compliance-check.md` §7：材料存在 ≠ 过点 | **是** |
| TR2 SR/GAP（路由、并发、UsageEvent）**一律不进入 COG 验收表** | 无 OR 编号则不取件 | **是** |

REQ 席 **不替总裁选 P-A / P-B**；仅备两套文稿与联签清单。

### 3.3 演进需求登记（10 月后设计稿 → OR）

若总裁认定「路由策略 / 并发互斥 / Feishu 批复解析」等已是 **新需求**：

- **要么** 增 **OR-SAG-009..**（九项字段 + FT 锚，§14.0）并重跑 `build-unified-or-list.py`；
- **要么** 写入 **裁剪表**：「TR2 仅 SR/WO 跟踪，TR3 前不得按 OR 验收」→ **总裁 + VP 联签**。

---

## 4. 拟答复总裁 #17（草稿正文，非发送）

> 总裁：  
> 您批注的篇目 **`01-OR-list` 从设计上只登记认知层（OR-COG-001..007，共 7 条）**，因此页面上看不到 SmartAG。SmartAG 的 **8 条 OR-SAG** 已在 **`01-OR-list-merged`（合计 15 条）** 与 **`smartag-TR1` 评审工作台** 中；REQ 席复算 **未发现 OR-SAG-009 及以后的新 OR 编号**，10 月后续的路由/并发等内容目前在 **TR2 分解与 WO/GAP** 中，**尚未升格进 OR 表**。  
> SmartAG TR1 尚无 COG 那样的 **`R-SAG-xx` 表**，需求矩阵在 **`/home/cx/smartag/submission/TR1-需求分析.md`**；评审站 C2 目前 **只挂了 COG 的 `02-需求分析`**，这是「没进评审包」观感的主因之一。  
> **建议动作（待您择一）：**  
> 1）**补齐可见性**：默认 OR 入口改 merged，并为 SAG 需求分析单独出评审页进 C2；  
> 2）**裁剪**：本轮只审 COG，SAG 单列 TR1（须 **您与 VP 联签** 裁剪表）。  
> REQ 席不代答、不闭环；具体择案请您指示后，ENG/PO 执行并回写评审站。

---

## 5. 未解风险（闭环前持续有效）

1. **双入口 OR 列表**：`01-OR-list` vs merged 并存，批注锚点分散（#17 在前者，#30/#31 在后者）。
2. **无 R-SAG**：TR3/TR4 若按 R 编号取件，SmartAG 侧 **无法与 COG 同表核对**。
3. **TR2 演进未 OR 化**：路由/并发/UsageEvent 等 **SR 已写、OR 未增**，验收边界模糊。
4. **OR-SAG-002 held**：COG 记忆接口未 CCB 定义 → SmartAG emit 需求 **无法终验**（与 COG 包耦合）。
5. **真源标题漂移**（如 OR-SAG-004）：QA 与总裁阅读 **不同标题**，损害信任。
6. **§15**：本文件及任何「采纳/裁剪/Go」结论 **均待总裁确认**；VP 联签项未签前 **不得** 标记批注 #17 closed。

---

## 6. IPD 章节对照（`serve.py` `CHAPTERS`）

| 章 | 标签 | 与 SAG 关系 |
|----|------|-------------|
| C1 | OR 列表 | merged 含 SAG；`01-OR-list` 不含 |
| C2 | 需求分析 | **仅 COG** `02-需求分析`；SAG 需求分析 **未归类进 C2** |
| C? | 未归类 | `smartag-TR1` 在此 |

---

*REQ 席复算完成。修改评审站或 smartag 真源须总裁择案后由责任 AG 实施；本稿不构成裁决。*
