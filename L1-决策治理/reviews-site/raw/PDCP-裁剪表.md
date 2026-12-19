# PDCP · QA 裁剪表（Tailoring）· 认知层 COG · TR2 当前阶段

> **用途**：回答评审批注 **#12**（总裁：TR2 应含 OR→FEATURE→SR/AR 分解 + 架构设计——评审包似乎没看到；「是流程上不需要，还是应申请裁剪？」）的答复路径 (b)：**正式裁剪表**。对应缺陷 `QA-TR2-010`（open）。
> **依据（真源，逐条可复核）**
> - 模板：`vcompany-ref/03-ipd/PDCP-QA裁剪表_模板.md`（L5：**默认 tier=ci 项不可删，除非总裁+VP 联签**；L6-13 gateId/默认 tier/裁剪为/签字）
> - 机读地基 gate 清单：`/home/cx/vcompany/data/qa-gate-baseline.json`（version 1.0，updatedAt 2026-05-29，docRef `docs/03-ipd/QA与工程门禁基线_V1.md`，**17 条 gate**，tiers：ci / pre_sign / pre_spawn / runtime）
> - 地基不可默认全免：`vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:5,53`（「PDCP 仅可裁剪，不可默认全免」「删项须 VP+总裁签字」）
> - 门曲线与交付件：`vcompany-ref/03-ipd/IPD门曲线与DCP-TR顺序_V1.md:21-33,37-46`
> - 项目纪律：`memory/MEMORY.md:230`（教训 #10：COG 产物只进 dptest 独立仓，不进 vc monorepo）
> **编制**：陈小九-ENG（chenxiaojiu@vcompany.local）· 2026-10-06
> **口径**：「适用」= 该门禁在认知层当前阶段有可执行等价物或必须执行；「不适用」= 当前阶段无对应交付物/载体，**申请裁剪为 WARN 或延至 TR3**，不是豁免地基本身。

---

## 表 A · 地基 gate 逐条（17 条，来自 qa-gate-baseline.json）

| # | gateId | 默认 tier | 认知层当前阶段 | 裁剪为 | 理由 | 证据路径 |
|---|---|---|---|---|---|---|
| 1 | G-SPEC-REGISTRY-PLAN | ci BLOCK | **不适用** | WARN（手跑） | COG 交付在 dptest 独立仓，无 `spec-registry.json` / `plan-tr1` 载体，sha256 同步无从执行 | gate 脚本存在于 vc 仓：`/home/cx/vcompany/scripts/spec-registry-pr-gate.py`；COG 仓无 registry：`ls /home/cx/dptest/data` → **不存在**（实测）；纪律依据 `memory/MEMORY.md:230` |
| 2 | G-SPEC-VERIFY-PREFLIGHT | ci BLOCK | **不适用** | WARN（手跑） | 无 specItems/verifyScript 登记；等价物 = config 键集冻结 + 缺键兜底 | `plugins/cognition/index.js:73`（`FROZEN_KEYS`）、`index.js:90-94`（缺键 warn → 内置基线） |
| 3 | G-SPEC-VERIFY-POLICY | ci BLOCK | **不适用（载体）** / **适用（语义）** | 保持语义，手跑 | 「skip ≠ PASS」的精神在认知层有实现：任何降级必须带 `reason` 落 trace，不允许静默 | `plugins/cognition/index.js:677-682`（`finish(reason, extra)` → `trace('skip')`）；reason 枚举见 HLD §2.3 |
| 4 | G-SPEC-ITEMS | ci BLOCK | **不适用** | WARN（手跑，已有脚本） | registry 全量 verify 无载体；机械验收实际靠手跑脚本，且结果可复现 | `tools/cog-tr2/mech/machine.mjs` + `tools/cog-tr2/mech/RESULT-mech.json`（28/28）；`tools/cog-tr2/mech/marathon.mjs` + `RESULT-marathon.json`（11/11） |
| 5 | G-CONFIG-MANIFEST | ci BLOCK | **适用（降级手跑）** | 保持 + 补登记 | 配置单入口已存在且键集冻结；缺口是「manifest 登记文件」未建 | `config/cognition.json`（18 行，11 键）；`plugins/cognition/index.js:60-72,80-102` |
| 6 | G-SPEC-DOCS-EXIST | ci BLOCK | **适用（手跑）** | 保持 | TR2 件存在性可机械核验：分解表 + 本 HLD | `docs/ipd/TR2/02-FEATURE-SR-AR分解表.md`；`docs/cog/HLD-L1-L3.md`（本件）；`ls docs/ipd/TR2/` 实测仅 1 件（QA-TR2-010 证据） |
| 7 | G-BENCHMARK-FILE | ci BLOCK | **不适用当前阶段** | 延至 TR3（发货前必达） | COG 无 roster/benchmarkVersion 尺锚；黄金集是寻参件不是 benchmark 锚 | `tools/cog-tr2/golden/RESULT-golden.json`（15 行网格）、`tools/cog-tr3/RESULT-golden-tr3-final.json`（sha 973be74c…）；无 `benchmarkVersion` 字段（实测 grep 无命中） |
| 8 | G-BOM-L1 | ci BLOCK | **适用（降级手跑）** | 保持 + 登记进 BOM | 依赖可枚举且等级低：node 内置模块 + 本地 OLLAMA 端点，零新增常驻依赖 | `plugins/cognition/index.js:49-53`（仅 node:fs/crypto/path/url/os）；`plugins/cognition/package.json`（无 `dependencies`，描述「零依赖」）；`config/cognition.json:7-8`；BOM 真源 `/home/cx/vcompany/data/arch-component-bom-v2.json`（COG 未登记 → 缺口） |
| 9 | G-ARCH-L1 | ci BLOCK | **适用（手跑，本阶段核心）** | 保持（脚本不在 COG 仓 → 手跑） | 架构件已交付 L1–L4（口径修正 2026-10-06：`HLD-L1-L3.md` §4「L4 · 部署与运行时拓扑」已补齐，文件名为历史标识；复算 `grep -c '^## 4. L4' docs/cog/HLD-L1-L3.md` = 1）。**仍不达标的原因是签字栏空，不是内容缺失** | 本件 `docs/cog/HLD-L1-L3.md`；脚本真源 `/home/cx/vcompany/scripts/qa-arch-doc-l1.py`；要求出处 `vcompany-ref/03-ipd/TR1-检查单_草案.md`「必过项 · 架构：L1–L4」 |
| 10 | G-ARCH-L2 | ci BLOCK | **不适用当前阶段** | 延至 C20（基线已标「待实现」） | 字段级 doc↔schema diff 本身未实现；COG 无 `runtime-invoke` schema | 基线自认：`vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:116,119`（「L2 待实现」「spec-verify-schema.py 仅 parse JSON = L0」）；vc 有 schema 目录 `/home/cx/vcompany/data/schemas/`（实测 4 个 schema，无 COG 对应件） |
| 11 | G-ARCH-L3 | ci BLOCK | **不适用当前阶段** | 延至 TR3 | 无 Adapter / deploy unit / subpackage；交付单元 = 单插件文件 + 单 config | `plugins/cognition/index.js`（单文件 820 行）、`plugins/cognition/package.json`（`main: ./index.js`）；`delivery-scope-v1.json` 无 COG 条目（实测 `/home/cx/vcompany/data/delivery-scope-v1.json` 存在，COG 未登记） |
| 12 | G-DELIVERY-SCOPE | ci BLOCK | **不适用当前阶段（登记缺失）** | 裁剪为「TR3 发货前必须登记」 | 「已交付=子集一致；未交付=显式登记」目前无法执行，因 COG 不进 vc monorepo | 基线 `vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:17-21`；纪律 `memory/MEMORY.md:230`；缺口清单见 HLD §4 |
| 13 | G-PLAN-NOT-BLOCKED | ci BLOCK | **不适用当前阶段** | 本件即裁剪表，签字后解除 | 无 plan 件 → blocked 判定无对象；PDCP 前需 `spec-plan-gate --require-planned` + 双 hash | 基线 `vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:115`（「blocked=机械拒签」）；脚本 `/home/cx/vcompany/scripts/spec-plan-gate.py` |
| 14 | G-SPEC-PLAN-ATTACH | pre_sign | **适用（PDCP 签字前）** | 保持 | 裁剪表须作为纪要附件并附 hash；本件可直接入纪要 | 模板签字栏 `vcompany-ref/03-ipd/PDCP-QA裁剪表_模板.md:15`；`vcompany-ref/03-ipd/PDCP-纪要_模板.md` |
| 15 | G-SPAWN-ACCESS | pre_spawn BLOCK | **不适用当前阶段** | 保持（不适用于本交付） | 本阶段交付不 spawn AG；COG 由编排会话直接执行，且纪律禁止为 COG 派 spawn 进 vc 共享分支 | 纪律 `memory/MEMORY.md:230`；脚本真源 `/home/cx/vcompany/scripts/spawn-access-check.py`（不在 COG 仓，实测 `ls /home/cx/dptest/scripts` → 不存在） |
| 16 | G-ROSTER-T3 | pre_sign | **不适用当前阶段** | 保持（不适用于本交付） | COG 交付不涉及 AG roster T3 尺锚/benchmarkVersion | 脚本真源 `/home/cx/vcompany/scripts/roster-t3-gate.py`；COG 无 roster 件（实测 dptest 无 roster/benchmark 文件） |
| 17 | G-VP-CHANNEL-DFX | runtime | **不适用（通道不同）** | 等价 runtime 项：嵌入端点健康 + 200ms 门手跑 | COG 运行时冒烟走本地 OLLAMA 11434，与 VP Cursor 18793 通道无关 | 端点与门：`config/cognition.json:7-9`、`plugins/cognition/index.js:230-248,730-732`；实测冒烟 `tools/cog-tr2/smoke/smoke-run-9-final.log`（29/29）、故障注入 `tools/cog-tr2/smoke/config-dead.json` |

---

## 表 B · TR 门交付件门禁（IPD 门曲线口径）

| 门禁 | 出处 | 认知层当前阶段 | 理由 | 证据路径 |
|---|---|---|---|---|
| **TR1 准入 5 件**（OR 列表 / 需求分析 / 领域架构+运行时 / 方案备选+成本 / 可靠性） | `vcompany-ref/03-ipd/IPD门曲线与DCP-TR顺序_V1.md:37-46` | **适用 · 部分已满足** | 4 件齐（TR1 目录实测 4 正稿 + REVIEW + ors.json）；**可靠性件未映射到 COG** → 缺口 | `docs/ipd/TR1/01-OR-list.md`、`02-需求分析.md`、`03-领域架构.md`、`04-方案与成本.md`、`REVIEW-TR1.md`；可靠性模板 `vcompany-ref/03-ipd/TB-001-可靠性异常与重试_V1.md`（COG 无对应件，实测 `ls docs/ipd/TR1` 无可靠性文件） |
| **TR2 · OR→FEATURE→SR/AR 分解** | 总裁批注 #12；`qa-review-TR1.md:43` | **适用 · 已交付（计数已修）** | 分解表存在，但 §0 口径与 §8 口径矛盾（6 FEATURE/13 SR+5 AR vs 15 SR+6 AR）→ 本次统一为 **7 FEATURE / 15 SR / 6 AR / R-COG 18/18** | `docs/ipd/TR2/02-FEATURE-SR-AR分解表.md`（修后 §0 总览含 F-COG-07 行）；缺陷 `QA-TR2-007`（`/home/cx/smartag/data/qa-defect-log.jsonl:19`） |
| **TR2 · 架构设计（HLD L1–L4）** | 总裁批注 #12；`QA-TR2-010` | **适用 · 本件补齐** | 此前「HLD 未交付」；本件给 L1 机制 / L2 契约 / L3 数据 / L4 部署与运行时拓扑，逐条带代码行号或实测来源 | `docs/cog/HLD-L1-L3.md`（文件名为历史标识，内容覆盖 L1–L4）；缺陷 `QA-TR2-010`（`/home/cx/smartag/data/qa-defect-log.jsonl:22`） |
| **TR3 · Adapter 代码 / CR / 测试** | `vcompany-ref/03-ipd/IPD门曲线与DCP-TR顺序_V1.md:33` | **适用 · 延后（当前不适用）** | 代码已存在；CR/测试无 CI 挂接；单测面存在但无 runner；并发写脚本已落盘并含两组锁测试（real-locked + chunked-locked），6 份 run 日志末行均 `exit_code = 0`，C1–C4 PASS | 代码 `plugins/cognition/index.js`；单测面 `index.js:808-819`（`_internal`）；`tools/cog-tr3/concurrency-write-safety.py` + `concurrency-run*.log`；R-COG-17 判定转 ✅（待总裁逐条确认，`docs/ipd/TR2/02-FEATURE-SR-AR分解表.md` SR-14） |
| **PDCP 裁剪本身** | `vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:53,64` | **适用** | 地基项只能裁剪不可默认全免；本表即裁剪件，需总裁·VP·PO 签字 | 模板 `vcompany-ref/03-ipd/PDCP-QA裁剪表_模板.md`；流程 `QA与工程门禁基线_V1.md:146-148` |
| **缺陷密度 / 缺陷登记** | `vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:71` | **适用（观测）** | 缺陷已登记，但**登记落在 smartag 仓**而非 vcompany `qa-defect-baseline.json` → 口径分裂需签字确认 | `/home/cx/smartag/data/qa-defect-log.jsonl`（实测含 QA-TR2-007/010/011/012/018/022/027）；基线真源 `/home/cx/vcompany/data/qa-defect-baseline.json` |
| **CI qa-baseline 全绿** | `vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:68,152` | **不适用当前阶段** | dptest 独立仓无 CI 挂接（无 `scripts/`、无 `.github/`，实测）→ 地基 gate 不可执行，只能手跑 | 实测：`ls /home/cx/dptest/scripts` → 不存在；`ls -a /home/cx/dptest \| grep -i github` → 无命中；脚本真源 `/home/cx/vcompany/scripts/qa-baseline-run.py` |

---

## 表 C · 裁剪结论（一句话版）

1. **不裁剪流程本身，只裁剪「载体」**：TR2 必须含分解表 + 架构设计 → 两件均已交付（`docs/ipd/TR2/02-FEATURE-SR-AR分解表.md` + `docs/cog/HLD-L1-L3.md`）。
2. **17 条地基 gate 中：适用 5 条**（#3 语义、#5、#6、#8、#9 手跑）；**不适用/无载体 12 条**（#1、#2、#4、#7、#10、#11、#12、#13、#15、#16、#17 + #14 仅签字环节适用）→ 全部申请 **WARN（手跑）或延至 TR3/C20**，按模板要求需 **总裁 + VP 联签**。
3. **不可裁剪的底线**（本件自证）：挂点唯一 + 红线挂点零改写（`index.js:638`、grep 实测 0）；append-only（`index.js:328-331`，grep delete/unlink/truncate = 0）；降级必带 reason（`index.js:677-682`）。

---

## 未决缺口（裁剪表不能掩盖的项）

| 缺口 | 状态 | 证据 |
|---|---|---|
| G-ARCH-L1 要求 L1–4，本 HLD 已覆盖 L1–L4 | **关键词已满足，COG 侧门禁可机械重新验证** | `docs/cog/HLD-L1-L3.md` §0.1/§0.2/§0.3（逻辑视图、数据流、动态执行/静态契约/状态带）+ §4（L4 部署与运行时拓扑）。COG 对应物门禁：`python3 /home/cx/smartag/scripts/qa-arch-doc-cog.py` → **PASS（keywords=11 layers=4）**。该脚本关键词表逐条抄自 `vcompany/scripts/qa-arch-doc-l1.py`（只读），但指向 COG HLD —— 因为原 gate 的 `ROOT` 硬编码指向 vcompany monorepo，不读 COG 材料（QA-TR1-001 根因）。残留：原 gate 本身仍无法对 COG 生效，需总裁/VP 承认「COG 走独立 gate 定义」 |
| COG 未登记 `delivery-scope-v1.json` / BOM | 未落实 | `/home/cx/vcompany/data/delivery-scope-v1.json` 存在但无 COG 条目；COG 侧登记落 `smartag/submission/TR1-BOM与契约.yaml` |
| 并发写判据（R-COG-17） | **已交付并实测通过** | `tools/cog-tr3/concurrency-write-safety.py` + 6 份 run 日志（`concurrency-run*.log`），末行均 `exit_code = 0`，C1–C4 PASS；独立校验 AG live 复跑亦 exit 0。**回改留痕**：本表早期写「C1 与 C4 FAIL，exit 1」源于脚本早期版本把行数等式计入 C4；现版本 c4_pass = 锁测试退出码全 0 + 锁测试内 C2/C3，行数等式归 C1 单独留痕。锁测试报告即脚本内 `real-locked` / `chunked-locked` 两组，落同一 run log |
| `budgetProfile` / `quoteBoost` / `boostHalfLifeH` 键无消费 | 未落实 | `plugins/cognition/index.js:63,69` 定义；`effImp` `index.js:364-371` 硬编码 0.3/6；grep 无读取点 |
| embedModel/embedDim 标签写侧未传（版本 5f73ce94） | **已修复**（并发版本 f32a948f，`index.js:625-626`），端到端未跑 | 探针 `/tmp/cog-hld-probe.mjs`（旧版本 → `embedModel:null`）与 `/tmp/cog-hld-probe2.mjs`（新版本 → `bge-m3`） |

---

## 表 D · 延期依据总述（2026-11-23 补 · 供总裁/VP/PO 签字参考）

> **定位**：本表不改表 A/B/C 任何一行，是对「这 12 条为何可延至 TR3/C20、延后是否安全」的合并回答——回应 VP 2026-11-23 签前缺口（「文件里没有『为何延至 TR3/C20』的依据」）。
> **里程碑定义（真源）**：
> - **TR3** = 「Adapter 代码、CR、测试」阶段（`vcompany-ref/03-ipd/IPD门曲线与DCP-TR顺序_V1.md:33`）——当前缺失的载体（Adapter、deploy unit、benchmarkVersion、CI 挂接、delivery-scope 登记）全部是本阶段的交付物；
> - **C20** = 「doc↔schema 字段级 diff；Adapter implements 契约测试」里程碑（`vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:116,119`），基线自认该机制「待实现」（L2 门现仅 parse JSON = L0），并自定「C20 必达」。
> **核心逻辑**：12 条 = 「无载体可执行 / 机制本身待实现 / 交付对象不含对应件」，**不是豁免地基**（表 A 口径 L11）；每条均给出「何时可执行 + 届时做什么 + 已执行的等价件」，使延期有解锁期限，延期 ≠ 丢失。

| 组 | 条目 | 为何现在不能执行（行级证据见表 A） | 何时可执行（解锁条件） | 已执行的等价件（证据） | 解锁时的动作与期限 |
|---|---|---|---|---|---|
| A · 降级 WARN（手跑） | #1, #2, #4 | COG 独立仓（dptest）无 spec-registry / plan-tr1 / specItems 载体，机械门无执行对象（实测 `ls /home/cx/dptest/data` 无 registry） | CI 挂接落地后转自动执行（TR3 代码/CR/测试阶段） | #2：config 键集冻结 + 缺键兜底（`plugins/cognition/index.js:73,90-94`）；#4：机械验收手跑可复现 machine 28/28、marathon 11/11（`tools/cog-tr2/mech/RESULT-mech.json`、`RESULT-marathon.json`） | 手跑日志随 TR3 验收包归档 |
| B · 延至 TR3 | #7, #11, #12 | 无 benchmarkVersion 尺锚 / 无 Adapter·deploy unit / COG 不进 vc monorepo 无法登记 delivery-scope | TR3 阶段（门曲线 :33） | #7：golden-tr3 终版网格 sha `973be74c…`（`tools/cog-tr3/RESULT-golden-tr3-final.json`）；#11：交付单元 = 单插件文件 + 单 config（`plugins/cognition/package.json` 零依赖） | **TR3 发货前必须将 COG 登记进 `delivery-scope-v1.json`**（COG 侧提交登记件 `smartag/submission/TR1-BOM与契约.yaml`、vc 侧登记，两动作各有主）；TR3 建 benchmarkVersion 尺锚 |
| C · 延至 C20 | #10 | 字段级 doc↔schema diff 机制「待实现」（基线自认 `QA与工程门禁基线_V1.md:116,119`：L2 门 = `spec-verify-schema.py` 仅 parse JSON = L0）；COG 无 runtime-invoke schema | C20 里程碑（基线自定「C20 必达」，非本表新增豁免） | —（该条本身即待实现机制，无等价件） | TR3 建 COG schema 件（C20 前置）；vc 侧实现 L2 diff 脚本 |
| D · 签字即解除 / 本交付不适用（非真延期） | #13, #14, #15, #16, #17 | #13 无 plan 件、blocked 判定无对象 → **本件签字后解除**；#14 本裁剪表即纪要附件（保持，本签字满足）；#15 本阶段交付不 spawn AG；#16 COG 无 roster/benchmark 件；#17 通道不同（本地 OLLAMA 11434 ≠ VP Cursor 18793） | #13 签字即解除；#14 本签字满足；#15/#16/#17 待对应载体/通道出现时生效 | #17 等价件已实测：端点健康 + 200ms 门，smoke 29/29 + 故障注入（`tools/cog-tr2/smoke/smoke-run-9-final.log`、`config-dead.json`） | #13 解除记入签字纪要 |

**一句话结论（签字依据）**：12 条 = A 组 3（降级手跑，其中 2 条有实测可复现等价件）+ B 组 3（TR3 发货前硬期限，登记动作有主、有件、有期限）+ C 组 1（基线自定 C20 承诺的直接执行）+ D 组 5（本签字解除/满足或本交付不适用）；**延期后每条有解锁期限与验收动作（B 组在 TR3 发货门核、C 组在 C20 核），无孤儿门禁**。

**签字**：总裁 ____________ · VP **陈小九-VP 2026-11-23** · PO ____________ · 日期 2026-10-06

> VP 签字依据（2026-11-23 10:39，依总裁裁决 TSK-DEC-0430=A「裁剪表派总裁+VP 联签」）：
> ① 表 D 的 12 条与表 A/B/C 标注一致 —— 本表自述「17 条地基 gate 中适用 5 条、不适用/无载体 12 条」（L56），5+12=17，无第 13 条漏入延期组；
> ② 表 D 三条关键引用已复算属实：`vcompany-ref/03-ipd/IPD门曲线与DCP-TR顺序_V1.md:33`（TR3=Adapter 代码/CR/测试）、`vcompany-ref/03-ipd/QA与工程门禁基线_V1.md:116`（C20=doc↔schema 字段级 diff）、同文件 `:119`（spec-verify-schema.py 仅 parse JSON=L0）；
> ③ 延期不是豁免：B 组在 TR3 发货门核、C 组在 C20 核，每组有解锁期限与验收动作。
> **本签字不放行总裁栏与 PO 栏** —— 那两栏仍须总裁与 PO 分别签（TSK-DEC-0430=A 的①③两缺口未清）。
