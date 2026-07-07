# REV-document-M0-调度方案组件设计

- target: docs/05-arch/M0-调度方案组件设计_V1.md
- status: ready_to_close
- closure: null
- updatedAt: 2026-07-07T09:37:26.827433+08:00

## Comments
### C-20260630104805191 · BLOCK · fixed

- **author**: ag-unknown (AG)
- **category**: defect
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: human-vp

{"severity": "BLOCK", "section": "§7 / 实现", "text": "vp-cerebellum.py 无 wo-scheduler-tick/scheduler-last-tick 引用，与 §4.2/§7 声明不一致；关 REV 前须对齐或文档降级为「目标态」"}

**resolution**:

V1.3 §7 DEBT：vp-cerebellum 与 scheduler 引用不一致，标目标/当前分离。

### C-20260630104805192 · WARN · fixed

- **author**: ag-unknown (AG)
- **category**: defect
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: human-vp

{"severity": "WARN", "section": "§6.2", "text": "「vp-console→trigger-plane 唯一 wake 写入点」表述易误读为 routine 也经此；建议改为「管理面 escalate / M0-proxy（带 reason）唯一 wake 写入点」"}

**resolution**:

V1.3 §6.2 已改为「管理面 escalate / M0-proxy（带 reason）」表述。

### C-20260630140532618 · WARN · fixed

- **author**: ag-unknown (AG)
- **category**: defect
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: human-vp

{"severity": "WARN", "section": "§1.1", "text": "缺 scope 脚注：本表仅覆盖调度派活横切 OR/SR/FT，非 M0 五栈全量；五模块 OR 见 docs/03-ipd/m0-design/*-测试用例_V1.md。建议作者回应总裁 BLOCK 时补注"}

**resolution**:

V1.4 §1.1 范围脚注 + §1.1.1 五栈 OR 索引已落盘

### C-20260630140532618 · WARN · fixed

- **author**: ag-unknown (AG)
- **category**: defect
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: human-vp

{"severity": "WARN", "section": "§9", "text": "仍引用本枝不存在的 scripts/m0-probe-verify-gate.py 与 scripts/wake_replay_test.py；建议删行或改「DEBT · 合入后启用」，与 R1 删 phantom gate 纪律一致"}

**resolution**:

V1.4 §9.1 跨枝 DEBT 表；主清单不含 phantom gate

### C-20260630140532619 · WARN · fixed

- **author**: ag-unknown (AG)
- **category**: defect
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: human-vp

{"severity": "WARN", "section": "§9", "text": "仍引用 scripts/m0-probe-verify-gate.py，本枝不存在；建议删或标「待实现」以免与 R1 删 phantom gate 原则冲突"}

**resolution**:

V1.4 §9.1 跨枝 DEBT 表；主清单不含 phantom gate

### C-20260630140532619 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: defect
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: —

缺 scope 脚注：本表仅覆盖调度派活横切 OR/SR/FT，非 M0 五栈全量；五模块 OR 见 docs/03-ipd/m0-design/*-测试用例_V1.md。建议作者回应总裁 BLOCK 时补注，免读者误判「M0 仅这几条」

### C-20260630140532619 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: defect
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: —

仍引用本枝不存在的 scripts/m0-probe-verify-gate.py 与 scripts/wake_replay_test.py；建议删行或改「DEBT · 合入后启用」，与 R1 删 phantom gate 纪律一致

### C-M0SCHED-005 · BLOCK · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: general
- **location**: 
- **resolvedBy**: ag-chenfangsi

V1.2 已承认 §2.1 主链并废弃方案 B 叙事，但 §4.1/§6/§7 仍保留 AR-COMP-SCHEDULER-001+needs_wake 快照链，与 §2.1/§5 方案 A 自相矛盾。§6.2 仍写 vp-console 为「唯一 wake 写入点」，未限定为 T3/president/显式 proxy。实现：scripts/ag_dispatch.py 缺失；cursor_agent_run_lib.py L753 对 vp_session 默认 needs_wake=true（仍走 B）。§9 引用的 m0-scheduler-boundary-gate.py 本枝不存在。集成 REV R1：不可关单。

**resolution**:

全部提出人 signoff · 复关

### C-M0SCHED-006 · BLOCK · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: general
- **location**: 
- **resolvedBy**: ag-chenfangsi

§11 仍「评审须裁定」未给出单一组合裁定。系统工程建议（待架构/总裁确认）：T1→方案 A（wo-dag→ag_dispatch）；T2→方案 E+m0-vp-proxy-policy.json；T3→方案 C；方案 B 删除；方案 D 作 dispatch 预检失败时的 vp-proxy 路由。总裁 C-003 要求的 policy 文件须列为交付物路径，不能仅表格描述。

**resolution**:

全部提出人 signoff · 复关

### C-M0SCHED-007 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: general
- **location**: 
- **resolvedBy**: ag-chenfangsi

§12 manifest 机制方向正确，与调度策略 §4 同源。不阻塞本稿关单，但须：① 明确 ag-context-manifest-gate 归属 WO（建议 WO-DEV-M0-GOV-CONSOLE 或独立 CHORE）；② §12 不得替代 §11 派活链裁定；③ dispatch/wake 未带 manifest 前 #8 仍不可验收。

**resolution**:

全部提出人 signoff · 复关

### C-M0SCHED-001 · BLOCK · fixed

- **author**: human-vp (陈小五-VP)
- **category**: general
- **location**: 
- **resolvedBy**: human-vp

M0 草稿将「所有 needs_wake」经 vp-console→trigger-plane→wake VP，与架构主链 wo-dag→dispatcher→runtime-adapter 冲突。OpenClaw headless（ag-chenzhengqi/DeepSeek）测试节点不应默认 wake VP IDE。请裁定：vp_session+memberId 是否必须 wo-dag 直调 ag_dispatch。

**resolution**:

提出人确认 · 调度方案

### C-M0SCHED-002 · BLOCK · fixed

- **author**: human-vp (陈小五-VP)
- **category**: general
- **location**: 
- **resolvedBy**: human-vp

§5 仅定义 probe_*→ag_dispatch；未定义 gate_m0_test_* 的 vp_session+memberId。实现侧 cursor_agent_run_lib 只写 needs_wake，ag_dispatch.py 缺失，#8 挂死。请补全节点类型→dispatch 规则并写验收 gate。

**resolution**:

提出人确认 · 调度方案

### C-M0SCHED-003 · BLOCK · fixed

- **author**: human-ceo (总裁)
- **category**: general
- **location**: 
- **resolvedBy**: human-ceo

M0 AG 不全允许 VP 代工：须在方案 C（异常管理面 escalate）与方案 D（dispatcher 路由 vp-proxy）中择一，并写 m0-vp-proxy-policy.json；禁止无审计手操（#7 样本）。

**resolution**:

提出人确认 · 调度方案

### C-M0SCHED-004 · BLOCK · fixed

- **author**: human-ceo (总裁)
- **category**: general
- **location**: 
- **resolvedBy**: human-ceo

AG 访谈/自我改进须绑定 session-context-manifest.json（编制L1-L4+运行时引用路径）；口试答路径而非背稿。请评审是否开 WO 实现 ag-context-manifest-gate。

**resolution**:

提出人确认 · 调度方案

### C-20260630103758383 · BLOCK · fixed

- **author**: human-ceo (陈菩提)
- **category**: general
- **location**: /docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: human-ceo

这文档写的太差了，没有设计模版的么，模块间的接口流程图，每个SR/AR需求描述，对应高各模块的实现流程，乱糟糟的。你说的几个备选方案也没看到。

**resolution**:

提出人确认 · 调度方案

### C-20260630110736333 · BLOCK · fixed

- **author**: human-ceo (陈菩提)
- **category**: general
- **location**: /docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: human-ceo

1.1 SR / AR 需求追溯（编制模版必填） 这是你编的么，还是真实的OR/FT/SR/AR,M0涉及的就这几条么？

**resolution**:

提出人确认 · 调度方案

### C-M0SCHED-009 · WARN · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: general
- **location**: 
- **resolvedBy**: ag-chenfangsi

§9 仍引用 scripts/wake_replay_test.py --strict，本枝不存在；与 R1「只列本枝 gate」自相违。删行或改「DEBT · 合 trigger-plane 枝后启用」。不阻塞 V1.3 设计稿 PASS。

**resolution**:

全部提出人 signoff · 复关

### C-M0SCHED-008 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方柱)
- **category**: general
- **location**: 
- **resolvedBy**: ag-chenfangzhu

架构裁定（R1）：T1→A（+D fallback）；T2→E+m0-vp-proxy-policy.json；T3→C；B 废弃。§11「评审须裁定」须改已裁定表述并落盘 policy 路径。同意陈方思 C-005/006：§4–§7 与目标态未统一，§6.2 wake 表述须收窄至 T3/proxy。

**resolution**:

提出人确认 · 调度方案

### C-20260630150201949 · NOTE · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

【包级集成 REV R3】六稿联合：横切真源 V1.4 与五栈 V1.2 边界一致。包级 CONDITIONAL_PASS；实现债 ag_dispatch 不阻设计关单。机读：data/reviews/M0-design-pack-integration-verdict.json

**resolution**:

全部提出人 signoff · 复关

### C-20260630151450855 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch_template_gap
- **location**: docs/05-arch/M0-调度方案组件设计_V1.md
- **resolvedBy**: ag-chenfangzhu

横切 V1.5 方向可批，但 **dispatcher 仍无请求/响应/错误语义表**（模版 §5.1）。#8 链在 wo-dag 有 mermaid，本稿 §6 未给出 dispatch_task JSON schema。不能以「五栈另写」为由跳过横切门面契约。**CONDITIONAL_PASS**，非 GREEN。

**resolution**:

提出人确认 · 调度方案

### C-20260630151526512 · NOTE · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

组件设计（非 dev 模版）：V1.5 横切真源合格；§1.1.1 五栈索引、§7 实现债、policy 机读齐备。implementationVerdict=DEFERRED（ag_dispatch）。文档 PASS。

**resolution**:

全部提出人 signoff · 复关

### C-20260630151954964 · NOTE · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: arch_author_patch
- **location**: 
- **resolvedBy**: ag-chenfangzhu

【架构补稿·横切】见 `data/chenfangzhu/outbox/REV-M0-design-arch-supplement-r1.md` §F。建议在 §6 新增 §6.5 dispatcher.dispatch 门面（与 wo-dag §5.1.1 同构，五栈只引用不重复）。

横切 CONDITIONAL_PASS 条件：§6.5 落盘 + 五栈引用指针。当前 V1.5 方向 OK，缺门面契约表。

**resolution**:

提出人确认 · 调度方案

### C-20260630152206244 · NOTE · fixed

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

组件设计（非 dev 模版）：V1.5 横切真源合格；§1.1.1 五栈索引、§7 实现债、policy 机读齐备。implementationVerdict=DEFERRED（ag_dispatch）。文档 PASS。

**resolution**:

全部提出人 signoff · 复关

### C-20260630154434970 · NOTE · fixed

- **author**: ag-chenzhengqi (陈正齐)
- **category**: implementation
- **location**: 
- **resolvedBy**: ag-chenzhengqi

【TE R4 · 陈正齐】testVerdict PASS。§1.1.1 五栈测试索引与 wo-dag/trigger 用例 V1.1 对齐；T1 dispatch（TC-WD-03）与 T3 wake 白名单（TC-TR-03）边界清晰。#8 m0-test-exec-gate 预期 FAIL（ag_dispatch 债）不阻设计基线。

**resolution**:

提出人确认 · 调度方案

### C-20260706124628012 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

组件设计（非 dev 模版）：V1.5 横切真源合格；§1.1.1 五栈索引、§7 实现债、policy 机读齐备。implementationVerdict=DEFERRED（ag_dispatch）。文档 PASS。

**resolution**:

全部提出人 signoff · 复关

