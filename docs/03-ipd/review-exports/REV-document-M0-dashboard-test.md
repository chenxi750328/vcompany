# REV-document-M0-dashboard-test

- target: docs/03-ipd/m0-design/dashboard-测试用例_V2.md
- status: ready_to_close
- closure: null
- updatedAt: 2026-07-07T09:37:26.819099+08:00

## Comments
### C-20260703101356946 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: 
- **resolvedBy**: —

DASH-02/PROG-03 debt 标 BLOCK 可接受；fail-closed 读失败 banner 仍缺专条 TC。

### C-20260703101356947 · NOTE · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: live
- **location**: 
- **resolvedBy**: —

DB-TST-04/INT-DB-HTTP strict PASS；INT-DB-01 与 TC-DB-01 步骤一致。

### C-20260703101356964 · WARN · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: debt
- **location**: 
- **resolvedBy**: ag-chenfangzhu

DASH-02/PROG-03 registry debt 标 BLOCK；SR-OBS-REV reviews API TC-DB-05~07 已补。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101356980 · WARN · deferred

- **author**: ag-chenfangsi (陈方思)
- **category**: forbidden
- **location**: 
- **resolvedBy**: ag-chenfangsi

设计 §3.2 forbidden（stale JSON/写 executionState/POST REV）缺负路径 TC；R2 补 TC-DB-11~14。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260703101410016 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试用例_V2.md · dashboard-开发设计_V1.md §3.2
- **resolvedBy**: —

M/N 69% < 100%；POST /api/reviews/sync 无 TC；forbidden 四条均无负路径 TC

### C-20260703101410017 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试用例_V2.md TC-DB-09~10
- **resolvedBy**: —

TC-DB-09/10 DASH-02/PROG-03 registry debt 占位 BLOCK

### C-20260703101410018 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试方案_V2.md
- **resolvedBy**: —

测试方案缺 §8 进度 · §9 追溯（仅 §7）

### C-20260703101410019 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试方案_V2.md §3.1
- **resolvedBy**: —

md-viewer.html 在 §3.1 范围但无 TC

### C-20260703101410020 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §6 · strict-acceptance.json
- **resolvedBy**: —

INT-DB-01 已对齐 TC-DB-01 HTTP 200；strict DB-TST-04 PASS

### C-20260703101410047 · WARN · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: debt
- **location**: 
- **resolvedBy**: ag-chenfangzhu

DASH-02/PROG-03 registry debt 标 BLOCK；SR-OBS-REV reviews API TC-DB-05~07 已补。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101410067 · WARN · deferred

- **author**: ag-chenfangsi (陈方思)
- **category**: forbidden
- **location**: 
- **resolvedBy**: ag-chenfangsi

设计 §3.2 forbidden（stale JSON/写 executionState/POST REV）缺负路径 TC；R2 补 TC-DB-11~14。

**resolution**:

提出人确认 · ag-chenfangsi · R3/V2 修订已验收

### C-20260703101556494 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试用例_V2.md · dashboard-开发设计_V1.md §3.2
- **resolvedBy**: —

M/N 69% < 100%；POST /api/reviews/sync 无 TC；forbidden 四条均无负路径 TC

### C-20260703101556495 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试用例_V2.md TC-DB-09~10
- **resolvedBy**: —

TC-DB-09/10 DASH-02/PROG-03 registry debt 占位 BLOCK

### C-20260703101556496 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试方案_V2.md
- **resolvedBy**: —

测试方案缺 §8 进度 · §9 追溯（仅 §7）

### C-20260703101556497 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试方案_V2.md §3.1
- **resolvedBy**: —

md-viewer.html 在 §3.1 范围但无 TC

### C-20260703101556499 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §6 · strict-acceptance.json
- **resolvedBy**: —

INT-DB-01 已对齐 TC-DB-01 HTTP 200；strict DB-TST-04 PASS

### C-20260703101556535 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/dashboard-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

DASH-01/SR-OBS-REV→TC-DB-01 与 PROG-01/SR-OBS-WO→TC-DB-01 同指一单用例；reviews 实际由 TC-DB-04~07 覆盖。须改 §9 行1 为 TC-DB-04 或拆 DASH-01 FT 定义。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556536 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/dashboard-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

publicApi §3.1 POST /api/reviews/sync 无对应用例；设计 §5.1 已定义 207 部分失败语义。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556537 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/dashboard-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

forbidden 四项（写 executionState、代写 verdict、stale JSON、绕过 review_lib）无专属负路径 TC；至少补 1 条 DEV-FAIL-01 类用例或方案 §3.2 显式 waive。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556538 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: docs/03-ipd/m0-design/M0-栈调度对齐-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

INT-DB-01→TC-DB-01 work-orders HTTP 200 修正正确，与 registry ft-dash-01-wo 切片一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101556539 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry-debt
- **location**: 
- **resolvedBy**: ag-chenfangzhu

DASH-02·PROG-03 registry debt 已 BLOCK 占位；关单前须架构补 FT 或从 registry debt[] 剔除并 CCB 记录。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650361 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试用例_V2.md · dashboard-开发设计_V1.md §3.2
- **resolvedBy**: —

M/N 69% < 100%；POST /api/reviews/sync 无 TC；forbidden 四条均无负路径 TC

### C-20260703101650362 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试用例_V2.md TC-DB-09~10
- **resolvedBy**: —

TC-DB-09/10 DASH-02/PROG-03 registry debt 占位 BLOCK

### C-20260703101650364 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试方案_V2.md
- **resolvedBy**: —

测试方案缺 §8 进度 · §9 追溯（仅 §7）

### C-20260703101650365 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: dashboard-测试方案_V2.md §3.1
- **resolvedBy**: —

md-viewer.html 在 §3.1 范围但无 TC

### C-20260703101650367 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §6 · strict-acceptance.json
- **resolvedBy**: —

INT-DB-01 已对齐 TC-DB-01 HTTP 200；strict DB-TST-04 PASS

### C-20260703101650433 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/dashboard-开发设计_V1.md
- **resolvedBy**: ag-chenfangzhu

DASH-01/SR-OBS-REV→TC-DB-01 与 PROG-01/SR-OBS-WO→TC-DB-01 同指一单用例；reviews 实际由 TC-DB-04~07 覆盖。须改 §9 行1 为 TC-DB-04 或拆 DASH-01 FT 定义。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650434 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/dashboard-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

publicApi §3.1 POST /api/reviews/sync 无对应用例；设计 §5.1 已定义 207 部分失败语义。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650436 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: docs/03-ipd/m0-design/dashboard-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

forbidden 四项（写 executionState、代写 verdict、stale JSON、绕过 review_lib）无专属负路径 TC；至少补 1 条 DEV-FAIL-01 类用例或方案 §3.2 显式 waive。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650437 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: docs/03-ipd/m0-design/M0-栈调度对齐-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

INT-DB-01→TC-DB-01 work-orders HTTP 200 修正正确，与 registry ft-dash-01-wo 切片一致。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703101650439 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry-debt
- **location**: 
- **resolvedBy**: ag-chenfangzhu

DASH-02·PROG-03 registry debt 已 BLOCK 占位；关单前须架构补 FT 或从 registry debt[] 剔除并 CCB 记录。

**resolution**:

全部提出人 signoff 已完成 · 复关

### C-20260703171226409 · WARN · deferred

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/dashboard-测试方案_V2.md
- **resolvedBy**: ag-chenkelao

T1·OR锚点悬空：OR-OBS-001 仅存在于 m0-design 目录（开发设计/测试方案/测试用例），需求文档25个OR、架构§9矩阵、data/tr1-or-list.json 均无此OR——测试追溯链顶端悬空，CHECKLIST自评 TST-TRACE-01=follow 不成立。须正式立项入真源或改锚到已有OR（如OR-HMI-BOARD-001）。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260703171900183 · WARN · deferred

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/dashboard-测试方案_V2.md
- **resolvedBy**: ag-chenkelao

C3·DASH-03 声称未覆盖：分支注册表 ftCoverage 声称 DASH-03，但全部测试用例文档中无对应 TC（2026-07-03 全量对账）。二选一：补 TC 或从 ftCoverage 中移除，不得带着未验证的声称过门径。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260703173801754 · WARN · deferred

- **author**: ag-chenkelao (陈克劳)
- **category**: defect
- **location**: docs/03-ipd/m0-design/
- **resolvedBy**: ag-chenkelao

R3·TC-DB-09/10 占位理由不成立：两条占位 TC 写「待 FT 规格冻结后补步骤」，但需求文档 §第二篇 1085 行（DASH-02：GET 首页、全链接非404、燃尽图/QA/TR1 链接可点开、404→MQ-5 违反）与 1115 行（PROG-03：team-admin 读 team-channel-health、AG 在线/离线/degraded、健康文件过期→stale 警告）规格完整可直接落步骤。「无规格」实为未回读需求真源——正是锚点漂移病灶。且「12 条 P0」实为 10 实 + 2 占位，完备度统计虚增。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

### C-20260703173801758 · INFO · accepted

- **author**: ag-chenkelao (陈克劳)
- **category**: general
- **location**: docs/03-ipd/m0-design/
- **resolvedBy**: ag-chenkelao

R3·正面记录：TC-DB-12 用静态分析做观测面 forbidden 负例（rg 扫 dashboard/ 写路径 + API 路由表对照）设计聪明且零环境依赖；§9 行映射错位修正（TC-DB-04↔TC-DB-01）+ INT→TC 对照表 + V1→V2 supersede 表解决了编号漂移可追溯性。此模式建议推广到其余四模块。

**resolution**:

提出人确认 · ag-chenkelao · R3/V2 修订已验收

