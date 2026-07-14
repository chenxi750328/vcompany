# CURSOR-CCB · 架构立场

| 字段 | 值 |
|------|-----|
| topicId | `CCB-C10-B07-EC1-SEMANTIC-DOWNGRADE-01` |
| role | arch · `ag-chenfangzhu` / chenfangzhu-ide |
| author | 陈方柱 |
| writtenAt | 2026-07-14T21:32:00+08:00 |
| triggerRef | `AUDIT-VERDICT-VP-SESSION-20260714-C10-B07-RELEASE` · AP-SYS-SEMANTIC / AP-EC |

---

## ① 变更范围

**本议题仅裁「语义诚实」与「债登记位置」，不扩实现、不改基线版本。**

| 在范围内 | 不在范围内 |
|----------|------------|
| `vc-v1-c10-release-plan-v1.json` · B07 `exitCriteria[0]` 文案：由「integration/m0-runtime 系统测 PASS」改为「integration 对齐门禁 PASS（`m0-ft-sr-slice-gate.py --slice slice-integration --gate` exit 0）」 | 重建 `tests/system/*` 源码 / 补 SYS-* 用例文档真源 |
| B07（或等价）写入 `b13Debt`：SYS 全量测 + `m0-deploy-api-gate.py` / `m0-runtime-checkout-resolve.py` + 陈正孤岗位常态产出 | 在本议题内登记或改写 **version-manifest**（current / buildLog 预支 B07） |
| 保留 EC2：B06 gov-console 链已绿 | 把 alignment gate 升格宣称「系统层已验证」 |
| 承认 B07 工程结果维：slice-integration 对齐探针已绿 ≠ SYS 行为测已绿 | 静默豁免 AP-SYS-SEMANTIC / 在 B07 内假绿放行 |

**架构边界裁定（冻结本意，勿混层）：**

1. **B07 交付类** = `milestone-batch` · 「集成枝合批」——验证对象是 *合批对齐可机读*，不是 M0 五栈系统测闭环。
2. **registry `slice-integration`** 的活探针真源是 `m0-stack-sched-alignment-test-gate.py`（经 `m0-ft-sr-slice-gate --slice slice-integration`），属 **调度/栈对齐 + registry 自洽** 层；其 `testCaseIds`（SYS-02/04/05/06/09+M0-TRY-*）在当前态仅为 registry 字符串占位，**不等于** pytest/系统行为已跑。
3. **`tests/system` 源码灭失 + docs 无 SYS-* 定义** → 属 **系统层能力债**，挂 **B13（M0 五栈父 MGMT · gate 链收口）** 前置，禁止塞进 B07 做假绿。
4. **version-manifest** 属发布签批轨；本 CCB 只改 EC 语义与债登记，**不授权**触碰 manifest。

---

## ② 影响

| 维度 | 影响 |
|------|------|
| **L3 架构/元素** | 纠正「合批 build」与「系统测」两层语义串层；B07 不再冒充系统层闭环。slice-integration 在 B13 前仍只能声称 *alignment gate*，不能写进架构验收为 *system verified*。 |
| **L4 接口/门禁** | 冻结口径：B07 过关判据 = `slice-integration` gate exit 0 + EC2；全量 SYS / deploy-api / checkout-resolve 升为 B13 硬前置。registry `pathScope` 中已列但盘上缺失的脚本，不得在 B07 用「字符串对得上」冒充接口可用。 |
| **调度 / runtime** | 全链集成（含 `m0-deploy-api-gate`）在 B13 前预期仍断；本轮不因 EC 降级而宣称 integration checkout 全链可跑。 |
| **测试 / 追溯** | SYS-* 无文档真源、无入库源码 → OR/架构→用例追溯为空转；B13 须先立真源再重建执行，禁止仅恢复 .pyc 反编译不建文档。 |
| **发布 / 签批** | 本 PASS 只解锁「改 EC + 登债」；QA 最小包 / 复审 / manifest 签批仍另轨，**不得**把本议题当成 version-manifest 放行。 |
| **风险（≥3）** | R1：下游仍口称「系统测绿」→ 架构债被消费遗忘。R2：B13 未承接 b13Debt 三笔 → 五栈收口再次假绿。R3：把 alignment gate 当 SYS 替代品固化进 registry → 层语义永久塌陷。 |

---

## ③ 支持 / 反对

**结论：支持提案（语义降级 + B13 债登记）。**

- **支持**：EC1 改成与 `verificationGates.B07-INTEGRATION` / 盘上 liveProbe **字面对齐**——诚实，符合「功能真绿 ≠ 语义满足」两维独立判；SYS 灭失入 B13，避免在合批节点造系统层幻觉。
- **支持**：`notInScope` 明确不重建 SYS、不登记 version-manifest——边界干净，架构可签。
- **反对（若出现）**：保留「系统测 PASS」原文、或用 gate 字符串比对顶替 pytest；在本 CCB 写/改 version-manifest；把 B13 债缩成「NOTE 不挡」。
- **附条件**：`onPassActions` 须真写 release-plan EC + b13Debt；B13 计划输入须可见承接，否则本架构立场对后续假绿仍判 FAIL。

---

## ④ 可机读结论

`ARCH_VERDICT=SUPPORT; EC1=slice-integration-align-gate-PASS+B13-SYS-debt; VERSION_MANIFEST=NOT_IN_SCOPE; FAKE_GREEN=REJECT`
)
