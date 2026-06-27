# 会议架构对齐 · 测试报告

由 `python3 scripts/ag-meeting-arch-test-gate.py` 生成。

| 产物 | 路径 |
|------|------|
| JUnit | `data/reports/meeting-arch-test/junit.xml` |
| 覆盖率 XML | `data/reports/meeting-arch-test/coverage.xml` |
| 覆盖率 HTML | `data/reports/meeting-arch-test/coverage-html/index.html` |
| 摘要 JSON | `data/reports/meeting-arch-test/summary.json` |
| 测试报告 Markdown | `data/reports/meeting-arch-test/TEST_REPORT.md` |

## 运行

```bash
# 单元 + 集成 + 报告
python3 scripts/ag-meeting-arch-test-gate.py

# CI 门禁（覆盖率 ≥ 70%）
python3 scripts/ag-meeting-arch-test-gate.py --gate
```

## 范围

- **单元**：`l5_route_selector` · `l5_runtime_adapter` · `ag_moderator_lib` · `ag_bridge_config` · `l5_interface_guard` · `bridge_meeting_lib` 辅助逻辑
- **集成**：moderator → invoke 投影；`quad_sync_room` 不经 `ag_dispatch`

架构真源：`docs/03-ipd/VC-V1-架构设计.md` UC-7 · `docs/05-arch/VC-V1-运行基座层与AG内部架构详设.md` §2.3
