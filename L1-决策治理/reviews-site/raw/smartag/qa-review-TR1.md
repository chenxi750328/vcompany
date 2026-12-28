# QA 评审记录 · SmartAG TR1/TR2 · §4.4 口径

> **评审 AG**：ipd-qa-reviewer（质检 AG，独立于编排者陈小九，独立于建单 AG）
> **评审时间**：2026-10-06 02:50 +08:00
> **口径依据**：`vcompany/docs/03-ipd/QA与工程门禁基线_V1.md` §0（交付一致性）、§4（门禁分层）、§5（架构↔实现一致性 L0–L3）、§7（QA 最小闭环）；TR1 评审记录 §4.4
> **评审对象**：`submission/` 全部 6 件 + `docs/05/06/07` + 评审平台 15 条批注与 15 条答复 + COG TR2/TR3 判定件
> **缺陷真源**：`data/qa-defect-log.jsonl`（39 条，一行一个 JSON）
> **纪律**：本记录只登记缺陷与门禁状态，**不裁决 Go/No-Go**；verdict 与签字由 VP/总裁填写（§15）。

---

## 1. 结论摘要（QA 口径）

| 项 | 状态 |
|---|---|
| 缺陷总数 | **39**（P0 3 · P1 18 · P2 18） |
| 未闭环缺陷 | **33**（open）；已闭环 6 |
| 15 条评审批注 | 已落实 **5** 条（#2、#7、#8、#13、#14 的登记部分）；未落实或虚假闭环 **10** 条（#1、#3、#4、#5、#6、#9、#10、#11、#12、#15） |
| TR1 机读 gate | **不可复现**：评审记录 §5 的 5 条命令在 SmartAG 仓内无对应脚本；vcompany 侧 gate 硬编码 vcompany 路径，不覆盖 SmartAG 材料 |
| 交付范围一致性 | **不一致**：`delivery-scope.json` 按门禁规则跑必 FAIL；8 条 OR 中 6 条无交付登记 |
| TR2 分解表 ✅ 项 | **15 条 ✅ 中 4 条无对应测试/实现**（SR-010 / SR-019 / SR-028 / SR-023 无测试） |
| 未关闭 P0 | **3 条未关闭** → 按评审记录 §4「未关闭 P0 禁 TR1 Go」，门禁状态为 **P0 未清零**（本记录不裁决，仅登记） |

---

## 2. 逐条核对 15 条评审批注

判定口径：答复声称的落实 → 在哪个文件哪一行有证据 → 是否可复现。

| # | 批注要点（提出人/严重度） | 答复声称 | 实际落实证据（文件:行） | QA 判定 | 缺陷 ID |
|---|---|---|---|---|---|
| 1 | R-COG-01 ✅(note) 用「等效语义」与需求原文字面 grep 不一致；若等效成立应回改需求原文（需求席·中） | 承：判定确用等效语义；改验收语义的权力在需求席；推荐「TR1 正本不动」 | 需求原文未改：`docs/ipd/TR1/02-需求分析.md:68` 仍为字面 grep 判据；判定仍用等效语义 `tools/cog-tr2/VERDICT-TR2.md:13` | **未落实**（口径冲突未裁决、未回写） | QA-TR2-015 |
| 2 | TR2 两份件自相矛盾：「三档全 0」与原始数据 0.55 档 B=2 冲突；网格无 0.60 档（需求席·高） | 采纳，勘误已发（勘误 1–3） | `VERDICT-TR2.md:44-46` 勘误 1–3 存在；实测 `RESULT-golden.json` q1Grid：topK4/0.55 → B=2/3，档位序列 0.55/0.65/0.7/0.8/0.85（无 0.60） | **已落实**（复现成立）；残留：判定表正文未改 | QA-TR2-024 closed；QA-TR2-023 open |
| 3 | 需求文本应明确写出等效口径，避免审计各执一词（需求席·中） | 给出建议口径文本，「需求席可逐字引用入改版件」 | 无任何文件写入该口径（`02-需求分析.md:68` 未改；无改版件） | **未落实** | QA-TR2-015 |
| 4 | R-COG-02 未命中 A1/A2/A4 的业务含义应明示限制期；复验状态应转「已解，待总裁确认关闭」（需求席·中） | TR3 空闲窗已解；限制期=至您裁决生效；调度调优=新 TD 待批 | `VERDICT-TR3.md:28-29` 有「未解约束清单（带到期日）」标题，但内容写「本 TR 无未解约束」，到期日未填；TD 无登记件 | **部分落实**（标题有、内容无） | QA-TR2-016 |
| 5 | 召回未中是静默失败，需带到期日的已知限制 + TR3 补降级条款（需求席·高） | 「静默失败是风险点」采纳；用户可感通道归总裁；口径已落 VERDICT-TR3 §五 | 同 #4：§五 称无未解约束；降级条款（注入块提示无相关记忆）未登记为任何 R-COG/TD | **未落实** | QA-TR2-016 |
| 6 | 寻参叙述矛盾，要求以权威网格给出逐阈值全表并裁定哪个数字为误（需求席·高） | 逐阈值全表已入仓；裁定「三档 B 全 0」失实；「0.65=A 最大」准确口径=B 硬门下 A 最大 | 全表可复现：`tools/cog-tr2/golden/RESULT-golden.json`（15 行）、`tools/cog-tr3/RESULT-golden-tr3-final.json`（15 行）；勘误 1–3 已落 | **已落实**；残留：TDCP 未同步 | QA-TR2-012 / 013 / 014 |
| 7 | TR3 发货档 B 硬门不是 3/3 已验证；8/16 A 下降是 timeout 伪影；log 掩盖 skip 分布；在此之前不应确认关闭 16✅（QA席·高） | 空闲窗重跑 A 0/75 timeout、B 0/45 timeout；8/16@0.55–0.65 A=5/5；「裁剪行为」结论撤销 | 实测 `RESULT-golden-tr3-final.json`：A timeout 0/75、B timeout 0/45、best topK4/0.65 aHits=5 bFalse=0 skipReasons=[no_hit,no_hit,no_hit]；`VERDICT-TR3.md:13,16` 与数据一致 | **已落实**（复现成立）；残留：两份 log 仍无 skip 分布；16✅ 确实未确认关闭（`VERDICT-TR3.md:23` 仍「待总裁逐条闭环」） | QA-TR2-025 closed；QA-TR2-017 open |
| 8 | 「仓内，均可复核」与 smoke log gitignore 存盘自相矛盾；/tmp 原始件易失无校验和（QA席·中） | 已闭环：TR3 三件 + 两份 log 入仓，sha256 落档；smoke log 指纹落档 | 实测 sha256 全部一致：final `973be74c…`、run1 `e4a7a312…`、run2 `ffc3dc7e…`、run-tr3.log `71a5aeb2…`、run-tr3-clean.log `e1e387d9…`、smoke-run-9-final.log `a450499d…`；评审页 §⑤ 标题已改为「仓内件直接复核；仓外件 sha256 指纹落档」 | **已落实** | QA-TR2-026 closed |
| 9 | ①「12 组合」应为 15 行，三份件引用应全部改正；②逐对 cos 不可复核；③B 类需重复运行 ≥3 次（QA席·中） | ①三份件引用已全部改正；②勘误 6 起以 RESULT 原文为准，逐对数字禁用；③B 现 45 样本跨 3 轮 | ① **未落实**：`TDCP-TR2.md:15` 仍写「严格网格 12 组合」、`:23` 仍写「重跑 12 组合网格」（评审页与 VERDICT-TR3 已改为 15）；② 已落 `VERDICT-TR2.md:49`；③ 已落实（45 样本可复现） | **虚假闭环**（①） | QA-TR2-012、QA-TR2-013 |
| 10 | 存量向量迁移义务：store 行无 model/dim 标签，换模型无法自检出；要求 TR3+/TD 增标签+检出（架构席·高） | 存量=0，无即时迁移；model+dim 标签列为 TR3+/TD 需求，呈总裁批否准入 | 「存量=0」仅对 `DSH_HOME=/home/cx/.dsh-02`（该目录不存在）成立；仓内 `tools/cog-tr2/smoke/home-s3/data/cognition.jsonl` 存在 vec 维度 768（nomic 时代）且行内无 model/dim 字段；TD 无登记件 | **未落实**（检出机制缺失，结论与仓内证据不一致） | QA-TR2-018 |
| 11 | R-COG-16 判定表加注边界：config-only 适用于新建/重写 store，存量向量需重嵌入或标签检出（架构席·中） | 采纳，边界注已落 VERDICT-TR3 范围节 + VERDICT-TR2 勘误 | grep `存量向量` / `config-only 适用于` 在 `tools/cog-tr2`、`tools/cog-tr3` 均 **0 命中**；`VERDICT-TR3.md:3-5` 范围节无该注；勘误节 `:43-49` 无该注 | **虚假闭环** | QA-TR2-011 |
| 12 | 总裁：TR2 应从 OR 分解出 FEATURE、SR/AR，还有架构设计——评审包似乎没看到；是不需要还是应申请裁剪？（总裁·高） | 判定「不是不需要」；两条路待总裁 GO：(a) 补齐分解表+HLD；(b) 正式裁剪表 | 分解表已交付：`docs/ipd/TR2/02-FEATURE-SR-AR分解表.md`；**架构设计（HLD L1–L3）未交付**，裁剪表未起草；TR2 目录仅 1 件 | **部分落实** | QA-TR2-010 |
| 13 | 并发写安全缺编号需求条目，建议登记 OR-COG-007（P0）+ 四条机械判据（ENG席·高） | 采纳·登记：OR-COG-007 入 01-OR 表，R-COG-17 落分解表，判据四条全收 | `01-OR-list.md:19,125,153`；`02-需求分析.md:84`；`VERDICT-TR2.md:29`；分解表 `:102` SR-14 | **登记已落实**；交付物（`tools/cog-tr3/concurrency-*.py` + 锁测试报告）不存在，判定仍 ⏳ | QA-TR2-027 closed；QA-TR2-022 open |
| 14 | MEMORY.md 迁移/退役与并行期纪律缺失，建议 R-COG-18（P1）（ENG席·中） | 采纳·登记：迁移路径/并行期纪律/退役开关三件全收，落 01-OR 表 + 02 表 F-COG-06 新增 AR 行 | `02-需求分析.md:85`；`01-OR-list.md:19`；分解表 `:103-104` SR-15/AR-06 | **登记已落实**；`tools/cog-migrate-memory.py` 不存在，判定仍 ⏳ | QA-TR2-027 closed；QA-TR2-022 open |
| 15 | 归因更正（nomic 不挤 27B，真实换载=变体混用+VM 重启）+ 瓶颈定性「时长≈步数×单步成本」；建议降 thresholdRatio 0.8→0.6（ENG席·中） | 更正已录 MEMORY.md 终裁段与性能事故附录；建议采纳并校准，并入 R-ROUT-01/阈值清单 | 归因更正可查 `memory/MEMORY.md:493` 附近；`docs/cog/PERF-慢的根因定案_2026-10-03.md` 存在；**thresholdRatio 在 `docs/cog/` 内 0 命中**，R-ROUT-01 文档无该参数 | **部分落实** | QA-TR2-021 |

**未闭环批注清单（QA 口径）**：#1、#3、#4、#5、#6（残留）、#9①、#10、#11、#12（架构设计部分）、#15（thresholdRatio 部分）。
**已闭环批注**：#2、#7（前置条件部分）、#8、#13（登记部分）、#14（登记部分）。

---

## 3. 特别核查（四项）

### 3.1 TR1 评审记录「待跑」的 gate 是否真实存在脚本

| 评审记录 §5 命令 | 脚本是否存在 | 能否对 SmartAG 生效 | 结论 |
|---|---|---|---|
| `python3 scripts/qa-baseline-run.py --tier ci` | 存在（`/home/cx/vcompany/scripts/qa-baseline-run.py`） | **否**：ROOT 硬编码 vcompany，跑的是 vcompany 的 17 条 gate | 不可复现 → P0 |
| `python3 scripts/spec-verify-tr1-or.py` | 存在 | **否**：校验 `vcompany/data/tr1-or-list.json`（13 条 OR，`OR-SAG` 命中 0） | 不可复现 → P0 |
| `python3 scripts/qa-delivery-scope-check.py` | 存在 | **否**：校验 `vcompany/data/delivery-scope-v1.json`（7 条 items，无 smartag） | 不可复现 → P0 |
| `python3 scripts/spec-run.py plan --write` | 存在 | **否**：SmartAG 无 spec-registry/plan 挂接 | 不可复现 → P0 |
| `python3 scripts/spec-plan-gate.py --require-planned` | 存在 | **否**：默认 `--release tr1-20260527`（vcompany plan） | 不可复现 → P0 |
| §6 `dual-ag-minutes-check.py` | **不存在**（任何仓内均无此脚本；qa-gate-baseline.json 17 条 gate 中也无此项） | — | 引用不存在的门禁 → P1 |

实测：`cd /home/cx/vcompany && python3 scripts/qa-baseline-run.py --tier ci` → `failed=0 warned=0 skipped=0`（全绿），但该全绿**只证明 vcompany 自身地基**，不能证明 SmartAG TR1 材料过点。SmartAG 仓内 `scripts/` 目录不存在（`ls /home/cx/smartag/scripts` → No such file or directory）。

### 3.2 `runtime-invoke-v1.schema.json` 是否合法 JSON Schema

- **合法**：`jsonschema.Draft7Validator.check_schema()` 通过；示例实例 `{"taskId","traceId","business","task","actor"}` 校验通过；语法解析 OK。
- **但契约不一致（P1）**：与 vcompany 冻结契约（`qa-arch-contract-l2.py` 的 `INVOKE_FIELDS`）缺 7 个字段：`agentId, prompt, attemptNumber, maxAttempts, mode, timeoutMs, taskName`；SmartAG 改用 `taskId/task/actor`；`additionalProperties: false` 会拒绝 canonical 字段。
- 另：评审记录 §2 议题 2 称 UsageEvent schema 不符是「缺口不是偏离」，本次 submission 未提交 usage-event schema；`delivery-scope.json:14` 标 `undelivered` 与此一致（一致项，无缺陷）。

### 3.3 `delivery-scope.json` 与 OR 列表是否一致

- **不一致（P0）**：
  - 8 条 OR（OR-SAG-001..008）中仅 2 条在 `archRef` 中出现（OR-SAG-005、OR-SAG-007）；**6 条 OR 无交付范围登记**：OR-SAG-001/002/003/004/006/008。
  - 7 条 `delivered` 项无 `artifacts` 字段 → 门禁无法机判「已交付=一致」（QA 基线 §0 要求）。
  - 7 条 `undelivered`/`held` 项无 `plannedIn` 或 `heldUntil` → 按 `qa-delivery-scope-check.py` 规则**必 FAIL**。
  - 文件名 `submission/delivery-scope.json` 与门禁期望路径 `data/delivery-scope-v1.json` 不符。
- 一致性正向项：`escalation-trigger → OR-SAG-005`、`neuro-trace-export → OR-SAG-007` 与 OR 列表标题匹配。

### 3.4 TR2 分解表中标 ✅ 的 SR 是否真有对应测试

分解表 `docs/06-TR2-decomposition.md` 共 31 条 SR，✅ 15 条。逐条核对：

| SR | ✅ 声称的验收 | 实际测试/实现 | 判定 |
|---|---|---|---|
| SR-001 `parse_criteria` 支持 ≥/≤ | `tests/test_engine.py:31,35` | 有 | 通过 |
| SR-002 交付物与 trace 分离（answer-marker） | `tests/test_engine.py:50` | 有 | 通过 |
| SR-003 同一输入恒等结论 | `tests/test_engine.py:16,23` | 有（未严格跑 5 次，但确定性可测） | 通过 |
| SR-004 判定带实测值与提取层 | `tests/test_engine.py:66-78` + `verifier.py:98` | 有 | 通过 |
| SR-005 无约束 → inconclusive | `tests/test_engine.py:44,78` | 有 | 通过 |
| **SR-010 三层记忆可写入与读取** | 验收写「测试：三层各有可读文件」 | **无记忆代码、无测试** | **缺陷** |
| SR-013 网关按 model id 路由到正确后端 | 别名解析有测试；**URL 映射无断言**；BACKENDS 实际 5 条未登记 | 部分 | 缺陷（P2） |
| SR-014 决策落账本含 wo_id | wo 提取有测试（`test_classifier.py:70-84`）；账本字段无断言 | 部分 | 缺陷（P2） |
| SR-015 校准表 ≥30 条 | 数据 30 条（边界值）；**无测试、无 repro** | 部分 | 缺陷（P2） |
| SR-016 面板含 lastActivity/parent | `src/router/lib/index.js:35,40,60` 有字段；无测试 | 部分 | 缺陷（P2） |
| **SR-019 审计只读（写计数=0)** | `src/metrics/wo-audit.py` 确实只读；**无测试断言** | 部分 | 缺陷（P1） |
| SR-023 边界三段 | `docs/04-reasoning-engine.md:34-36` 文本齐全；无测试 | 部分 | 缺陷（P1） |
| SR-024 本地后端可注册 | BACKENDS 可增条目；无测试 | 部分 | 缺陷（P2） |
| SR-025 per-backend 平均延迟 | `cog-calibrate.py:62,68` 有 latency_s；无测试 | 部分 | 缺陷（P2） |
| **SR-028 单裁判结论标记 hypothesis** | `grep -rn hypothesis src/` = **0 命中**，实现不存在 | **无** | **缺陷（P1）** |
| SR-031 策略表更新时间晚于校准 | 实测 mtime 差 12 ms（同脚本同秒写出），判据不可区分因果 | 自证式 | 缺陷（P2） |

COG 侧 TR2 分解表（`docs/ipd/TR2/02-FEATURE-SR-AR分解表.md`）另有两处口径矛盾与一处证据不足：§0 称「13 SR + 5 AR / 16 R-COG」而 §8 称「15 SR + 6 AR / 18 R-COG」，总览缺 F-COG-07 行；SR-11 标 ✅ 但 compaction 场景未执行（`VERDICT-TR2.md:25` note 自认）。

---

## 4. 缺陷清单（按严重度）

**P0（3，全部 open）**
- QA-TR1-001 TR1 评审记录 §5 的 5 条 gate 命令不可复现（SmartAG 无 scripts/；vcompany gate 硬编码路径不覆盖 SmartAG）
- QA-TR1-002 `delivery-scope.json` 不符合门禁规则且 6/8 OR 无交付登记
- QA-TR2-001 TR2 分解表 OR 编号↔标题映射与 TR1 OR 列表冲突（004/005/006/007 四条错位），追溯链断裂

**P1（18，全部 open）**
QA-TR1-003（invoke schema 与冻结契约字段不一致）、QA-TR1-004（测试计数 47/34/6/47 三处口径矛盾，实测 65）、QA-TR1-005（`dual-ag-minutes-check.py` 不存在）、QA-TR1-007（§4.4 QA 结论三行全「待」）、QA-TR1-008（决策依据引用已被作者自认无效的 63.3%）、QA-TR1-010（第 5 个 L5 接口须 CCB 登记，无登记件、无 guard 脚本）、QA-TR2-002（分解表计数 29 vs 31 vs 42）、QA-TR2-003（✅ SR 无测试/实现：SR-010/019/028/023）、QA-TR2-007（COG 分解表 §0 vs §8 口径矛盾）、QA-TR2-008（SR-11 ✅ 但 compaction 未执行）、QA-TR2-010（总裁批注 #12 的架构设计未交付，裁剪表未起草）、QA-TR2-011（答复 #11 虚假闭环）、QA-TR2-012（答复 #9① 虚假闭环，TDCP 仍「12 组合」）、QA-TR2-013（TDCP 仍引用禁用逐对 cos）、QA-TR2-015（等效语义未回写需求原文）、QA-TR2-016（召回未中降级条款未登记）、QA-TR2-018（store 无 model/dim 标签，仓内存在 768 维陈旧向量）、QA-TR2-022（R-COG-17/18 交付脚本不存在，无门禁挂接）

**P2（18，12 open / 6 closed）**
open：QA-TR1-006（curl 复现命令不完整）、QA-TR1-009（spec-plan-gate 缺 --release，SmartAG 无 plan 挂接）、QA-TR2-004、005、006、009（证据路径不存在）、014、017、019、020、021、023
closed：QA-TR1-011（fail-closed 路由可复现）、QA-TR1-012（pairwise 102 条可复现）、QA-TR2-024（勘误 1–3 成立）、QA-TR2-025（TR3 有效轮数据成立）、QA-TR2-026（证据指纹一致）、QA-TR2-027（R-COG-17/18 登记成立）

---

## 5. 门禁状态登记（不裁决）

| 门禁 | 状态 | 说明 |
|---|---|---|
| `qa-baseline-run.py --tier ci` | 未跑（对 SmartAG） | SmartAG 无 scripts/；vcompany 侧全绿但不覆盖 SmartAG |
| `spec-verify-tr1-or.py` | 未跑（对 SmartAG） | SmartAG OR 九项字段自查：8 条 OR 均含 title/description/value/customerAndScenarios/acceptanceCases/specConstraints/submittedBy/submittedAt/dueAt（**字段齐套**），但未走机判 |
| `qa-delivery-scope-check.py` | 未跑（对 SmartAG） | 按门禁规则跑必 FAIL（见 QA-TR1-002） |
| `spec-run.py plan --write`（TR1 当场 live） | 未跑 | 评审记录 §5 明确禁止 dry-run/预跑；SmartAG 无 plan 挂接 |
| `spec-plan-gate.py --require-planned` | 未跑 | 机械拒签条件未评估 |
| `dual-ag-minutes-check.py` | **不存在** | 门禁引用指向不存在的脚本 |
| 评审记录 §4.4 QA 结论 | 未填 | 三行全「待」；本件补记缺陷，评审记录未同步 |
| §15 不自签纪律 | **遵守** | verdict 留空、撰写者不签字（TR1 评审记录 L3、领域架构 L4） |

---

## 6. QA 建议动作（供 VP/总裁判定，不构成裁决）

1. 在 SmartAG 仓内建立 `scripts/` 并挂接可指向 `submission/` 的 gate 副本，或让 vcompany gate 支持 `--root` 参数指向 SmartAG；否则 TR1 过点证据无法机判（P0）。
2. `delivery-scope.json` 补 `artifacts` 与 `plannedIn`/`heldUntil`，并为 6 条未登记 OR 补交付项；文件名对齐 `data/delivery-scope-v1.json`（P0）。
3. 修正 `docs/06-TR2-decomposition.md` 的 OR 编号↔标题映射，与 `tr1-or-list.json` 对齐后重跑追溯性自检（P0）。
4. 撤下或重测「启发式 63.3% + LLM 裁决 63.3%」决策依据；静默降级须显式记缺陷（P1）。
5. 把 #1/#3 的等效语义裁决落进需求原文或正式改版件；把 #5 的降级条款登记为编号需求（P1）。
6. 对答复 #9①、#11 的虚假闭环：补写实际文本或更正答复，避免审计留痕失真（P1）。
7. 交付 R-COG-17/18 的并发脚本与迁移脚本，并挂进 CI；在此之前 TR2 判定表不得转 ✅（P1）。

---

**评审 AG 声明**：本记录登记缺陷与门禁状态，不裁决 Go/No-Go；未关闭 P0 共 3 条，按评审记录 §4 口径「未关闭 P0 禁 TR1 Go」的门禁条件当前未满足，判定权在 VP/总裁。缺陷真源：`/home/cx/smartag/data/qa-defect-log.jsonl`（39 条）。
