# PR 评审清单 · M0 栈 V1

> **真源**：各 WO `gitStrategy.pathScope` + `verification[]`  
> **合序**：WO-MGMT-M0-STACK-01 mergeSequence  
> **合入**：总裁 Approve + `scripts/merge-pr.sh`（Agent 禁止代 merge）

## 通用检查（每条 PR）

- [ ] diff ⊆ 对应 WO `pathScope`
- [ ] 无 `excludePaths` 违规（vcloop 栈等）
- [ ] 模块 DESIGN WO 开发设计已落盘（`docs/03-ipd/m0-design/`）
- [ ] CI qa tier 绿（Q-DEV-001）
- [ ] GitHub review APPROVED
- [ ] PDCP 裁剪表：ci 地基未 waive

---

## PR #5 · gov-console（P0）

| 项 | WO | 检查 |
|----|-----|------|
| pathScope | WO-DEV-M0-GOV-CONSOLE-01 | president_*.py · president_channel_dispatch · vp-dashboard-serve · president-console.* |
| 设计 | WO-DESIGN-M0-GOV-CONSOLE-01 | DEL-M0-gov-console-design 存在 |
| 测试 | WO-TEST-M0-GOV-CONSOLE-01 | 测试方案落盘；合 #4 后跑 single-chat-gate |
| 阻塞 | — | **未合则 vp-dashboard crash** |

```bash
# 合入后验收（不代 merge）
curl -sf -o /dev/null -w '%{http_code}\n' http://127.0.0.1:18766/
```

---

## PR #3 · gitignore

| 项 | WO | 检查 |
|----|-----|------|
| pathScope | WO-CHORE-GITIGNORE-01 | .gitignore · data/reports/.gitkeep |

---

## PR #6 · meeting/quad

| 项 | WO | 检查 |
|----|-----|------|
| pathScope | WO-MGMT-TR1-QUAD-SYNC | quad_*.py · test_quad_* |
| 测试 | QUAD-V3 | pytest unit/integration |
| live | QUAD-V0/V0b | 合 #4 后 quad-sync-room-gate --gate |

---

## PR #7 · dashboard

| 项 | WO | 检查 |
|----|-----|------|
| pathScope | WO-DEV-M0-DASHBOARD-01 | work-orders*.html · team-admin · issues |
| 依赖 | — | 建议 #5 先合（vp-dashboard-serve） |

---

## PR #8 · wo-dag

| 项 | WO | 检查 |
|----|-----|------|
| pathScope | WO-DEV-M0-WO-DAG-01 | wo-agent-executor-* · cursor_agent_log |
| 测试 | WO-TEST-M0-WO-DAG-01 | executor 证据 |

---

## PR #4 · trigger-plane（最后合）

| 项 | WO | 检查 |
|----|-----|------|
| pathScope | WO-DEV-M0-TRIGGER-01 | bridge-loop-bridge · ag-ide-loop-* · l5_* |
| 并行 | WO-INFRA-BRIDGE-02 | 访谈路由轨对齐 |
| 解锁 | M0-INT-01 | 合后跑 single-chat + quad live + loop health |

---

## 合入命令（总裁授权后）

```bash
cd /home/cx/vcompany
for n in 5 3 6 7 8 4; do
  ./scripts/merge-pr.sh "$n"
done
```

---

*2026-06-28 · WO-MGMT-M0-STACK-01 派生*
