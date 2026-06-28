# meeting-quad · M0 开发设计 V1

> **deliverableId**：DEL-M0-meeting-design · **WO**：WO-DESIGN-M0-MEETING-01

## 2. CHECKLIST（dev-v1 §2）

| 规范 ID | 处置 | 证据 |
|---------|------|------|
| DEV-MOD-01 | follow | §4 moderator/quad 模块表 |

## 4. 模块

| 模块 | 职责 |
|------|------|
| scripts/quad_*.py | 四方会 gate、@定向 |
| ag_moderator_lib | FT-MEETING-001 轮次 |

## 5. 验证（引 WO-TEST-M0-MEETING-01）

- Q-TST-002：pytest test_quad_*
- Q-TST-003：quad-sync-room-gate.py --gate
