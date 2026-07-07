# REV-document-M0-栈调度对齐-测试

- target: docs/03-ipd/m0-design/M0-栈调度对齐-测试用例_V2.md
- status: ready_to_close
- closure: null
- updatedAt: 2026-07-07T09:37:26.826131+08:00

## Comments
### C-20260703101356958 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: integration
- **location**: 
- **resolvedBy**: —

文档 trace 100%；pack 仍受 meeting/trigger live FAIL 阻塞 Wave1，不可标 Q-TST PASS。

### C-20260703101356974 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangzhu

FT/SR 切片 gate 与 INT-* 引用模块 TC-ID 无矛盾；INT-DB-01 修正已合入 §6。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101356990 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

§9 完备度矩阵与五模块 V2 一致；INT-DB-01 已修正为 work-orders HTTP 200。

**resolution**:

提出人确认 · 栈对齐 V2

### C-20260703101410036 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-test-v2-pack-schedule.json exitCriteria · strict-acceptance.json
- **resolvedBy**: —

pack exitCriteria 未满足：strict-acceptance 5/8；stack gate exit 1

### C-20260703101410038 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §6
- **resolvedBy**: —

§4.2-deferred INT-MT-01/INT-TR-01 live 仍 FAIL

### C-20260703101410039 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §9
- **resolvedBy**: —

§9 五模块矩阵 46 TC 与 V2 文件一致；INT-DB-01 修正为 TC-DB-01 HTTP

### C-20260703101410059 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangzhu

FT/SR 切片 gate 与 INT-* 引用模块 TC-ID 无矛盾；INT-DB-01 修正已合入 §6。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101410078 · NOTE · accepted

- **author**: ag-chenfangsi (陈方思)
- **category**: integration
- **location**: 
- **resolvedBy**: ag-chenfangsi

§9 完备度矩阵与五模块 V2 一致；INT-DB-01 已修正为 work-orders HTTP 200。

**resolution**:

提出人确认 · 栈对齐 V2

### C-20260703101556518 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-test-v2-pack-schedule.json exitCriteria · strict-acceptance.json
- **resolvedBy**: —

pack exitCriteria 未满足：strict-acceptance 5/8；stack gate exit 1

### C-20260703101556520 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §6
- **resolvedBy**: —

§4.2-deferred INT-MT-01/INT-TR-01 live 仍 FAIL

### C-20260703101556521 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §9
- **resolvedBy**: —

§9 五模块矩阵 46 TC 与 V2 文件一致；INT-DB-01 修正为 TC-DB-01 HTTP

### C-20260703101556563 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: docs/03-ipd/m0-design/M0-栈调度对齐-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

§6 将 INT-GC-01~03 捆绑为 TC-GC-01~13 范围引用，未给出 V2 重编号后 INT→TC 对照表；与 gov-console/registry 漂移叠加构成 V8。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101556565 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry
- **location**: data/ops/m0-branch-ft-sr-registry-v1.json
- **resolvedBy**: ag-chenfangzhu

44 testCaseIds 中 ft-exec-03·ft-dash-04 仍绑旧 TC-GC-02/03；栈对齐 §9 注记「仍须逐条映射」未闭环。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101556566 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: 
- **resolvedBy**: ag-chenfangzhu

INT-DB-01→TC-DB-01 work-orders HTTP 200，纠正 V1 reviews 文件存在性冒充 HTTP（否决 V5 已消除）。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101556567 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: 
- **resolvedBy**: ag-chenfangzhu

gov-console 列「6 EXEC+SR-IF」分母含 registry debt，与开发设计 §9 仅 3 行不一致；矩阵须脚注 debt 计入规则，避免双口径。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101556569 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: 
- **resolvedBy**: ag-chenfangzhu

OR→切片→INT 主链与 m0-branch-ft-sr-registry-v1 mergeToIntegrationOrder 一致，dispatcher 唯一引用点未在用例层重复定义。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101650405 · BLOCK · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-test-v2-pack-schedule.json exitCriteria · strict-acceptance.json
- **resolvedBy**: —

pack exitCriteria 未满足：strict-acceptance 5/8；stack gate exit 1

### C-20260703101650407 · WARN · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §6
- **resolvedBy**: —

§4.2-deferred INT-MT-01/INT-TR-01 live 仍 FAIL

### C-20260703101650409 · INFO · open

- **author**: ag-chenzhenggu (陈正孤)
- **category**: trace
- **location**: M0-栈调度对齐-测试用例_V2.md §9
- **resolvedBy**: —

§9 五模块矩阵 46 TC 与 V2 文件一致；INT-DB-01 修正为 TC-DB-01 HTTP

### C-20260703101650472 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: docs/03-ipd/m0-design/M0-栈调度对齐-测试用例_V2.md
- **resolvedBy**: ag-chenfangzhu

§6 将 INT-GC-01~03 捆绑为 TC-GC-01~13 范围引用，未给出 V2 重编号后 INT→TC 对照表；与 gov-console/registry 漂移叠加构成 V8。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101650474 · BLOCK · fixed

- **author**: ag-chenfangzhu (陈方筑)
- **category**: registry
- **location**: data/ops/m0-branch-ft-sr-registry-v1.json
- **resolvedBy**: ag-chenfangzhu

44 testCaseIds 中 ft-exec-03·ft-dash-04 仍绑旧 TC-GC-02/03；栈对齐 §9 注记「仍须逐条映射」未闭环。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101650476 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: int-consistency
- **location**: 
- **resolvedBy**: ag-chenfangzhu

INT-DB-01→TC-DB-01 work-orders HTTP 200，纠正 V1 reviews 文件存在性冒充 HTTP（否决 V5 已消除）。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101650479 · WARN · deferred

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: 
- **resolvedBy**: ag-chenfangzhu

gov-console 列「6 EXEC+SR-IF」分母含 registry debt，与开发设计 §9 仅 3 行不一致；矩阵须脚注 debt 计入规则，避免双口径。

**resolution**:

全部提出人 signoff · 复关

### C-20260703101650481 · NOTE · accepted

- **author**: ag-chenfangzhu (陈方筑)
- **category**: trace
- **location**: 
- **resolvedBy**: ag-chenfangzhu

OR→切片→INT 主链与 m0-branch-ft-sr-registry-v1 mergeToIntegrationOrder 一致，dispatcher 唯一引用点未在用例层重复定义。

**resolution**:

全部提出人 signoff · 复关

