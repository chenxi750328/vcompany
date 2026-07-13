# gov-console · M0 测试用例 V2

> **已 supersede 正文**：[`gov-console-测试用例_V3.md`](./gov-console-测试用例_V3.md)（2026-07-13 · JS 分层增补 TC-GC-05-S*/D* · TC-GC-02-D* · TC-GC-07 automated）  
> **V2 保留 TC-GC-01~13 基线索引**；**V3 为 live 执行与 INT-GC-03 映射真源**。  
> **方案**：[`gov-console-测试方案_V2.md`](./gov-console-测试方案_V2.md) · **设计**：`gov-console-开发设计_V1.md` §9  
> **作者**：陈正齐 · Q-TST-002 · 2026-07-02 全盘重写

---

## 1. 文档信息

| 项 | 内容 |
|----|------|
| 模块 | gov-console / vp-console |
| P0 用例 | **13**（基线）→ V3 增补子用例见 V3 §2.1 |
| 状态 | **superseded** — 执行请读 V3 |

---

## 2. P0 用例索引（基线 · 正文见 V3 §2）

| 用例 ID | 摘要 | V3 状态 |
|---------|------|---------|
| TC-GC-01 | 总裁单聊 gate（EXEC-01） | 继承 V2 |
| TC-GC-02 | readiness FAIL fail-closed | 继承 V2 |
| TC-GC-03 | 空消息 400 | 继承 V2 |
| TC-GC-04 | health 200（DASH-04） | 继承 V2 |
| TC-GC-05 | 总裁台页 / JS 语法 | **拆分为 V3：TC-GC-05-S1/S2/D1** |
| TC-GC-06 | GET president 子 API | **V3 扩展 API↔UI 交叉** |
| TC-GC-07 | 待办签批列表（EXEC-02） | **V3 automated + TC-GC-02-D1/D2** |
| TC-GC-08~13 | EXEC-03~06 / forbidden / 路由 | 继承 V2 |

---

*V2 · 陈正齐 · WO-TEST-M0-GOV-CONSOLE-01 · 正文 supersede → V3*
