# 总裁问答纪要 · 决策单 5/6 释义 + 工具使能 + 追溯核查

> 2026-07-24 · VP 答复 · 决策单 `CEO-DECISION-C10-RELEASE-PLAN-V2-20260724`  
> 已记录：您同意决策项 **1–4**；5/6/7 待您看完释义后明示。

---

## 1. 决策项 5：三 FAIL 域「全量进 B06」还是「defer」是啥意思？

克劳 BA 基线里，七域里有三个业务域实测是 **FAIL**（不是页面绿、是总裁座位上办不成事）：

| 域 | 业务目标（白话） | 当时实测 |
|----|------------------|----------|
| 会议 | 能召集 AG 开会、有发言、有纪要 | 22 席几乎进不去；会卡住无纪要 |
| 各AG的MD | 每个 AG 有编制档案可查 | 只有极少数有 AGENTS.md |
| 能力测试 | 上岗考试、成绩落盘 | 几乎没有考试落盘 |

这些要变成「真能用」，得有人写代码/配环境/补编制——叫**交付**，不是再写一张检测单。

- **全量进 B06**：这三个不做完（BA 绿），**不许登 B06 / 不许当 B06 过关**。B06 更难、更慢，但范围诚实。  
- **defer 到 B07/B13**：书面写清「这几项本版不做、挪到后面 build」，B06 可以按**收窄后的范围**过关。  
  - 不是偷偷不做，是**明示降范围**（F-014 要防的就是：范围表里有、发布计划没有、也没人干活）。

您要选的是：**这三块硬骨头算不算 B06 必达。**

---

## 2. 决策项 6：`version-manifest` 是啥？是版本计划吗？

**不是。** 两份东西别混：

| 文件 | 干什么 | 类比 |
|------|--------|------|
| **`data/version-manifest.json`** | 回答「**火车现在停在哪一站**」：`current.build=B04` 等 | 站牌 / 当前版本指针 |
| **`data/ops/vc-v1-c10-release-plan-v*.json`** | 回答「**每一站（B05/B06/B07/B13）要满足啥才能过**」 | 时刻表 + 过站条件 |

现在的问题：站牌还写着 **B04**（且很久没更新），但大家口头/计划都在谈 B06 重开——账实不符。

选项白话：

- **推进登记**：以后 B06 真达标、您签批后，把站牌改成 B06（正规上车）。  
- **标 deprecated 并指向 v2**：承认站牌暂时不可信，注明「规划真源看 release-plan v2，站牌待恢复」——避免有人拿旧 B04/旧 B06 登记叙事骗人。  
  （**不是**用 manifest 代替 release-plan；是别让过期站牌继续装真源。）

您批了 release-plan v2（项 1–4）之后，站牌怎么处理仍要您勾一项。

---

## 3. 能否使能 OpenSpec / Superpowers / gstack，编入计划？

**能，且手册已定义它们是 IPD 补充（L1–L3），不是替代品。**

| 工具 | 角色 | 不替代 |
|------|------|--------|
| OpenSpec | 新 OR/feature 时冻结变更范围（propose→apply→archive） | OR 登记真源、WO 验收 |
| Superpowers | 多步开发 TDD / writing-plans / executing-plans | 编排器建单、手写 PASS |
| gstack | 复杂规划自评、`/plan-eng-review`、`/qa`、`/ship` | VP-4R 落盘、机读 gate |

**编入计划的做法（step B 起默认打开，不再「默认 none」）：**

1. Intake / 新 OR：默认建议 `openSpec.changeId`（新 feature 必开）  
2. DEV WO：默认 `toolchain.superpowers=plan-and-dev`  
3. B06/B07/B13 执行计划刷新与联审前：必跑 gstack `/plan-eng-review`（或 `/autoplan`）自评一轮  
4. 仍强制：`wo-lint` / `pre-dispatch` / `role_gate` 等 L0 门禁  

您若口头确认「使能并编入」，我写入 step B 三版执行计划的硬前置，不单独再开决策项。

---

## 4. OR/FT/SR/AR 与 CI 一致性如何维护？能否用这些工具核查？

### 现维护方式（L0 自研，主链）

| 层 | 真源 / 机制 |
|----|-------------|
| 需求–设计 ID | `data/projects/vcompany-v1/trace-registry.json` + `b06-inventory-v1.json`（七域 OR→FT→SR→AR） |
| 切片 / 用例挂接 | `m0-branch-ft-sr-registry` + `m0-ft-sr-slice-gate.py` |
| 覆盖 / 系统测 | COV-MATRIX / TEMPLATE / `WO-TEST-SYS-COV-FULL-01` 等 WO + checklist 机读规则 |
| CI | INFRA CI WO、slice gate、pytest/e2e 进流水线（部分仍占位） |
| 防假绿 | `wo-verify-command-lint`、派发前 CP-1、禁止主会话手写 PASS |

断链时的典型病：inventory 有域，release-plan 无 EC，WO 无交付（F-014）；或 CI 绿但 BA 红。

### 三工具能帮什么、不能替什么

| 工具 | 适合做的核查 | 不能单独当一致性真源 |
|------|----------------|----------------------|
| OpenSpec | 新变更是否改了 OR/边界、规格是否归档一致 | 不能替代 trace-registry 存量对账 |
| Superpowers | 为一致性门禁补 TDD/回归 | 不能替代「跑 gate exit 0」 |
| gstack | 计划/设计/QA 多角色审「追溯是否讲圆」 | 不能替代 slice-gate / lint 机读 |

**建议核查配方（编入 step B）：**  
`gstack 计划审` → 列出 OR/FT/SR/AR↔用例↔CI 缺口清单 → 有缺口开 ISSUE/WO → Superpowers TDD 补门禁 → L0 gate 复跑绿。

---

## 5. 总裁补裁结果（2026-07-24 16:30）

- 项 5：**全量进 B06**  
- 项 6：**规矩不变** — B04 已交付，B06 进行中；不作 deprecated、不宣称 B04 假  
- 项 7：未裁  
- 工具：新 OR 用 OpenSpec OK；重点要编入**存量一致性 + WO 质量**核查  

### 5.1 纠正 VP 此前「B04 过期骗人」的说法

说错了，抱歉。

- **B04 不是假的**：它是当前已交付/已登记基线（站牌正确）。  
- 真正要防的是另一类混淆：有人把「B06 计划/曾经误登记又打回」说成「已经交付的 B06」，或用旧 gov-console 绿冒充七域业务绿。  
- **不需要**因为站牌写 B04 就「回退 B04 重新交付」——除非另有证据证明 B04 交付物本身不合格（本轮没有这条裁定）。  
- 正确状态机：**B04 已交付 → B06 进行中 → 达标后才登记 B06**。

### 5.2 存量 OR/FT/SR/AR + DEV/TEST 质量：三工具能不能查、能不能少踩坑？

**能帮助，尤其提高用例质量与完备度；但不能替代 L0 机读门禁，也不是一开工具交付缺口就自动消失。**

| 场景 | 建议用法 | 作用 |
|------|----------|------|
| 存量 OR↔FT↔SR↔AR↔用例↔CI 对账 | **gstack** `/plan-eng-review` 或 `/qa` 审缺口清单 + **L0** `trace-registry` / inventory / slice-gate / COV | 找出「有 ID 无用例 / 有用例无 CI」 |
| 一致性修复变更包 | **OpenSpec** `/opsx:propose`「存量追溯修复」冻结范围 | 防止修一边漏一边 |
| DEV/TEST WO 实施 | **Superpowers** TDD + writing/executing-plans | 先写测再写码；用例维度（正常/异常/DFX）更不易漏 |
| 用例完备度 | gstack `/qa` + TE checklist 机读规则 | 你说的「提高测试用例质量和完备度」——**是，这是三工具最强项之一** |

最近质量问题若一开始就用这些工具，**很大概率少踩「计划圆 / 用例薄 / 评审自嗨」类坑**；  
但像「会议席位进不去、编制文件缺失」这类 **BA 交付空洞**，还得靠交付 WO + 真跑，工具审得出来，替不了干活。

**step B 将默认绑定**：每个质量/交付 WO 的 verification 须能挂上（或显式 defer）对应 OR/FT/SR/AR；DEV 默认 Superpowers TDD；计划刷新与联审前 gstack 自评；存量对账出一版缺口清单进执行计划。
