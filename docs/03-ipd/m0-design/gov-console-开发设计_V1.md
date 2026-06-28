# gov-console · M0 开发设计 V1

> **AR**：gov-console · vp-console · file-bridge  
> **工单**：WO-DESIGN-M0-GOV-CONSOLE-01 · **deliverableId**：DEL-M0-gov-console-design  
> **CHECKLIST**：dev-v1.json §2

## 1. 文档信息

| 项 | 内容 |
|----|------|
| AR ID | gov-console |
| 关联 FT | EXEC-01~06 · DASH-04 |
| 工单 | WO-DEV-M0-GOV-CONSOLE-01 |
| PR | #5 feature/president-console-core |

## 2. 业界工程规范 CHECKLIST

| 规范 ID | 处置 | 证据章节 | 理由 | 评审确认 |
|---------|------|----------|------|----------|
| DEV-API-01 | follow | §3.1 | publicApi 表 | 柱 |
| DEV-FAIL-01 | follow | §6 | fail-closed 投递 | 柱 |

## 3. AR 范围与边界

| 在范围内 | 在范围外 |
|---------|---------|
| president-console UI | trigger-plane wake（#4） |
| president_channel_dispatch | wo-dag executor（#8） |
| vp-dashboard-serve | |

## 4. 模块与职责

| 模块/文件 | 职责 |
|----------|------|
| scripts/president_channel_dispatch.py | 总裁单聊投递 inbox/wake |
| scripts/vp-dashboard-serve.py | HTTP 服务 18766 |
| dashboard/president-console.html | 总裁桌面 UI |

## 5. 验证计划（引 WO-TEST）

| qualityGoalId | gate |
|---------------|------|
| Q-TST-003 | president-single-chat-gate.py --gate |
