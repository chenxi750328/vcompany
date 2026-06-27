# 会议架构对齐 · 测试报告

- 时间：`2026-06-27T11:38:23.210195+08:00`
- 结果：**PASS**
- 用例：37（失败 0 · 错误 0）
- 行覆盖率：**73.0%**（门禁 ≥ 70%）

## 产物

| 类型 | 路径 |
|------|------|
| JUnit | `data/reports/meeting-arch-test/junit.xml` |
| 覆盖率 XML | `data/reports/meeting-arch-test/coverage.xml` |
| 覆盖率 HTML | `data/reports/meeting-arch-test/coverage-html/index.html` |
| 摘要 JSON | `data/reports/meeting-arch-test/summary.json` |

## 范围

- **单元**：route-selector · runtime-adapter · moderator · bridge-config · meeting 执行链（mock）
- **集成**：moderator 多 turn 投影 · quad_sync 不经 ag_dispatch

