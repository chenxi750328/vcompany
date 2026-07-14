# CCB 列席意见 · 陈方思（syseng）

| 字段 | 值 |
|------|-----|
| topicId | `CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01` |
| role | syseng · `ag-chenfangsi` / chenfangsi |
| changeClass | CCB-5 |
| wroteAt | 2026-07-14T21:35:00+08:00 |
| triggerRef | `data/chenkelao/outbox/AUDIT-VERDICT-VP-SESSION-20260714-C10-B07-RELEASE.json#AP-SYS-SEMANTIC` |

---

## ① 变更范围

**本议题仅裁「验收语义对齐」，不扩工程交付面。**

| 入围 | 不入围 |
|------|--------|
| 修订 `vc-v1-c10-release-plan-v1.json` → B07 `exitCriteria[0]`：由「integration/m0-runtime **系统测** PASS」改为「integration **对齐门禁** PASS」（`m0-ft-sr-slice-gate.py --slice slice-integration --gate` exit 0） | 本轮**不**重建 `tests/system` 源码、**不**补写 SYS-* 用例文档正文 |
| 将全量 SYS（源码重建 + 用例文档真源）及 checkout/deploy 脚本缺口登记为 **B13 前置债**（提案 `b13Debt[]`） | **禁止**改 `version-manifest` / 预支 B07 签批行（议题 `notInScope` + 审计 AP-CHEAT） |
| EC2 维持：「B06 gov-console 链已绿」 | 不在本 CCB 闭合 QA process/content/REV 其它 P0（另单处理）；不代关 REV comment |

机读门禁与文案对齐后：**结果维「对齐探针绿」才能合法充当 B07 EC1**；「系统测 PASS」不再被同证据冒充。

---

## ② 影响（OR / AR 追溯）

从系统工程师职责看，本议题碰的是 **验收口径 ↔ 追溯链**，不是架构 4+1。

| 链环 | 现状 | 对本题的含义 |
|------|------|----------------|
| Registry 用例 ID | `slice-integration` 挂 `SYS-02/04/05/06/09` + `M0-TRY-*`（`m0-branch-ft-sr-registry-v1.json`） | ID 在机读表存在，**不等于**已定义、已实现、已执行 |
| 用例文档真源 | `docs/` 对 `SYS-*` **零命中**（审计 AP-SYS-SEMANTIC / AP-TE-TRACE） | **需求/追溯债**：OR→AR→验收用例缺文档真源；属 L2「禁空挂」红线的外溢，不能靠 gate 字符串自洽假装闭合 |
| 系统测源码 | `tests/system` 仅见灭失后的 `__pycache__`，源码从未入库 | 无实现则 AR/SR 的可测性验收无从落地；登记 B13，**禁止**在 B07 用对齐探针顶替 |
| 需求基线 | `docs/03-ipd/VC-V1-需求分析和系统设计.md` 强调可衡量验收、禁口头 PASS（R-12 等） | EC 诚实降级与该基线一致；静默放行直接违反「验收=artifact+脚本真义」 |
| B13 | 提案债含 SYS 文档真源 + 源码重建 + deploy/checkout 脚本 + 陈正孤岗位常态 | 追溯债应在 B13 入 OR/AR/TC 矩阵补口，而非本 build 假绿闭环 |

**结论性影响陈述**：支持把「文案层 FAIL」拆成「诚实 EC」+「显式债」；反对把 registry 字符串比对或 slice 对齐门禁 **语义等价**为全量系统测。后者会污染后续 OR→AR→TC 追溯，使 B13/GA 无法区分「已验收」与「已登记未做」。

---

## ③ 支持 / 反对

**支持提案（诚实修订 EC + B13 债登记）；反对静默放行。**

| 立场 | 理由 |
|------|------|
| **支持**修订 EC1 | 工程上对齐门禁与三 WO 盘证链可验；文字层「系统测」与证据不等价——降级文案是合规路径，不是偷换成功定义 |
| **支持** B13 `b13Debt` 显式登记 SYS 文档/源码债 | SYS-* 文档真源缺失 = **需求/追溯债**（syseng 域），须挂后续里程碑，禁在签批窗口消化为「视同已过」 |
| **反对** FAIL 静默放行 / 不改 EC 直接 manifest | 与陈克劳 AP-SYS-SEMANTIC 及岗位「禁空挂」一致；功能真绿 ≠ 语义满足 EC |
| **反对**本议题碰 `version-manifest` | 签批前置条件未闭；先 EC/债裁决，后独立签批流 |

附带边界（不否决本提案）：其它审计 P0（TST-REV / QA process / QA content）须另闭环或显式 waive；本票只解除「EC 语义伪等价」这一条硬阻中的文案维。

---

## ④ 可机读结论一句

```text
SYSENG_VERDICT=SUPPORT_PASS reason=EC1_honest_downgrade_to_slice_align_gate+B13_SYS_doc_source_debt_not_silent_green forbid=version-manifest_touch
```
