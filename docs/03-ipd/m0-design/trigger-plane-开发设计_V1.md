# trigger-plane · M0 开发设计 V1

> **deliverableId**：DEL-M0-trigger-design · **PR**：#4  
> **并行轨**：WO-INFRA-BRIDGE-02

## 4. 模块

| 模块 | 职责 |
|------|------|
| bridge-loop-bridge.py | L5 触发面主循环 |
| ag-ide-loop-* | IDE 0-token wake |
| bridge_loop_lib | loop 共享库 |

## 5. 验证

Q-TST-003：team-channel-health bridge_router + loop pid
