# VC-V1 · C10 版本与验证计划 V1

> **机读真源**：[`data/ops/vc-v1-c10-release-plan-v1.json`](../../data/ops/vc-v1-c10-release-plan-v1.json)  
> **版本命名**：[`docs/03-ipd/版本命名规范_V1.md`](../03-ipd/版本命名规范_V1.md) · **V1R100C10Bxx**  
> **当前 manifest**：[`data/version-manifest.json`](../../data/version-manifest.json)（`V1R100C10B04` · TR1 预审）  
> **更新**：2026-07-13 · 编排器重建（F-PRIMARY-960）

---

## 1. 目的与范围

| 项 | 内容 |
|----|------|
| 交付里程碑 | **C10**（TB-001 · 总裁台 C-最小） |
| 本计划覆盖 | B05 起至 C10 GA 候选（B13 MGMT 父链）的 **build 编排、WO 绑定、验证阶梯** |
| 不在本计划 | 临时 ad-hoc WO 补丁；无 `releasePlan.planRef` 指向本 JSON 的派发 |
| 总裁指令 | 总裁台 JS/待办/E2E/CI **必须**纳入 C10 整版版本计划，禁止「单 WO 绕过 plan」 |

---

## 2. B-09 验证纪律（ISSUE → WO → verify → CI）

与全项目质量主链对齐（[`VC-V1-全项目流程与质量目标_草案.md`](../03-ipd/VC-V1-全项目流程与质量目标_草案.md) §harvest）：

```text
ISSUE 登记（data/issues/）
    → WO 建单（verification[] 来自 checklist verificationRule，禁止自编）
        → checker 派发执行 → data/ops/wo-verify/<woId>-<verifyId>.txt
            → slice/build gate（本 plan verificationGates[]）
                → CI 机械复跑（WO-INFRA-CI-M0-VERIFY-01）
```

| 纪律 | 要求 | 违反处置 |
|------|------|----------|
| **禁止临时 gate** | 新验收须进 `verificationGates[]` 或 WO `verification[]`，经 lint | CCB 议题 |
| **禁止聊天 PASS** | 无 `wo-verify` 落盘 = 未过 | checker 拒收 |
| **禁止跳过 ISSUE** | 生产缺陷须 `dependsOn` ISSUE | 审计 FAIL |
| **plan 互指** | WO `releasePlan.planRef` = 本 JSON；`targetBuild` = builds[].id | F-PRIMARY-960 |
| **TE 交付引用** | 测试方案/用例/E2E 进 plan `teDeliverables[]`，非 WO 备注 | 追溯断裂 |

---

## 3. C10 构建列车（B 轨）

| Build | 版本串 | 主题 | deliveryClass | 关键 WO |
|-------|--------|------|---------------|---------|
| **B05** | V1R100C10B05 | shadow 止血 + JS 重复声明 | standalone | DISPATCH-01 · CONSOLE-JS-01 |
| **B06** | V1R100C10B06 | boot 时序 + gov-console 全分层 + E2E/CI | milestone-batch | BOOT-01 · FULL-01 · INFRA-CI-01 |
| **B07** | V1R100C10B07 | integration 合批 | milestone-batch | （切片批次） |
| **B13** | V1R100C10B13 | M0 五栈父 MGMT gate 链 | milestone-batch | MGMT-M0-STACK-01 |

**superseded**：`WO-TEST-PRESIDENT-CONSOLE-JS-01` → `WO-TEST-PRESIDENT-CONSOLE-FULL-01`（保持 superseded，不进入 B06 executeOrder）。

---

## 4. §C10 验证阶梯（gov-console · B06 专章）

真源：`plan.json` → `builds[B06].govConsoleFrontendVerification`  
测试方案：[`gov-console-测试方案_V3.md`](../03-ipd/m0-design/gov-console-测试方案_V3.md)  
用例真源：[`gov-console-测试用例_V3.md`](../03-ipd/m0-design/gov-console-测试用例_V3.md)

### 4.1 分层阶梯

| 层 | 类型 | 命令（checker 真源） | 用例 |
|----|------|---------------------|------|
| **L0-S** | 静态 pytest | `python3 -m pytest tests/unit/test_president_console_js.py -q --tb=short` | TC-GC-05 · INT-GC-03 |
| **L0-D** | Playwright 九页 | `cd tests/e2e && npx playwright test spec/00-health.spec.ts` | TC-GC-06 |
| **L1** | 待办动态 | `npx playwright test spec/03-todos.spec.ts -g "TC-GC-02-D"` · `01-president-console -g 待办` | TC-GC-02-D1/D2 · TC-GC-07 |
| **L2** | 回归 | `cd tests/e2e && npx playwright test spec/02-regression.spec.ts` | TC-GC-08 |
| **slice** | FT/SR 切片 | `python3 scripts/m0-ft-sr-slice-gate.py --slice ft-exec-03-president-ui --gate` | registry testCaseIds |
| **E2E 全量** | B06 e2e gate | `cd tests/e2e && npx playwright test` | 陈克劳 inbox 23 pass 目标 |
| **CI** | infra-cross-cut | （WO-INFRA-CI-M0-VERIFY-01 建单后定义） | pytest + Playwright job |

### 4.2 B06 退出准则（exitCriteria 摘要）

1. DEV：`WO-DEV-PRESIDENT-CONSOLE-BOOT-01` PCBOOT-V1~V2 绿；JS 单 PCJS 链绿。  
2. TEST：`WO-TEST-PRESIDENT-CONSOLE-FULL-01` PCFULL-TST-01~04、06 绿。  
3. 文档：TC-GC-05~08 状态 = automated。  
4. Gate：slice + E2E 全量双绿。  
5. Manifest：`version-manifest.json` 可登记 B06（总裁签批）。

### 4.3 B06 执行顺序（VP 下一拍）

见 [`data/human-vp/outbox/vp-next-wo-plan-20260713-gov-console-verification.json`](../../data/human-vp/outbox/vp-next-wo-plan-20260713-gov-console-verification.json)：

```text
并行：WO-DEV-PRESIDENT-CONSOLE-JS-01 ∥ WO-DEV-PRESIDENT-CONSOLE-BOOT-01
  → WO-TEST-PRESIDENT-CONSOLE-FULL-01
    → WO-INFRA-CI-M0-VERIFY-01（占位）
      → manifest B06 登记
```

---

## 5. WO ↔ build 绑定表

| woId | targetBuild | deliveryClass | sliceId |
|------|-------------|---------------|---------|
| WO-DEV-PRESIDENT-DISPATCH-01 | V1R100C10B05 | standalone | ft-exec-03-president-ui |
| WO-DEV-PRESIDENT-CONSOLE-JS-01 | V1R100C10B05 | standalone | ft-exec-03-president-ui |
| WO-DEV-PRESIDENT-CONSOLE-BOOT-01 | V1R100C10B06 | standalone | ft-exec-02-president-todos |
| WO-TEST-PRESIDENT-CONSOLE-FULL-01 | V1R100C10B06 | milestone-batch | ft-exec-03-president-ui |
| WO-INFRA-CI-M0-VERIFY-01 | V1R100C10B06 | infra-cross-cut | — |
| WO-MGMT-M0-STACK-01 | V1R100C10B13 | milestone-batch | — |
| WO-TEST-PRESIDENT-CONSOLE-JS-01 | V1R100C10B05 | standalone | ft-exec-03-president-ui（**superseded**） |

---

## 6. 审计与 blocker

| ID | 说明 |
|----|------|
| F-PRIMARY-960 | 本 plan + planDoc 自 2026-07-13 重建 |
| BLOCKER-WO-LINT-SCRIPT | `scripts/wo-verify-command-lint.py` 缺失 |
| VP-SESSION-AUDIT-20260713 | 陈克劳审计版本计划绑定 → `data/chenkelao/inbox/` |

---

*编排器 vc-wo-orchestrator · 2026-07-13 · 禁止改 president-console.html / 测试代码正文*
