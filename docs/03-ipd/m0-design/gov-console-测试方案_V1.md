# gov-console · M0 测试方案 V1

> **deliverableId**：DEL-M0-gov-console-test · **WO**：WO-TEST-M0-GOV-CONSOLE-01  
> **CHECKLIST**：test-v1.json §2（M0 tailor：单页方案+gate）

## 覆盖声明（Q-TST-001）

| 质量目标 | 命令/证据 |
|----------|-----------|
| Q-TST-003 | `python3 scripts/president-single-chat-gate.py --gate` |
| Q-DEV-001 | PR #5 CI qa tier |

## 前置依赖

- PR #5 合 main（总裁台模块）
- PR #4 合 main（wake 链，否则 GC-TST-02 outOfScope）

## 结果

| 项 | 状态 | 备注 |
|----|------|------|
| GC-TST-01 | planned | 本文件落盘 |
| GC-TST-02 | blocked | 待 #4 |
