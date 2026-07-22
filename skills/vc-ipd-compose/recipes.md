# IPD Recipe 目录

> Recipe = 命名业务微流程；换项目只换 JSON 真源，recipe id 不变。

## 全表

| Recipe ID | 业务一句话 | 原子序列 | 典型 WO kind |
|-----------|------------|----------|--------------|
| `R-project-bootstrap` | 新项目立项 | compose → intake(项目+全表) | mgmt |
| `R-plan-charter` | Charter 主链 4R | plan | mgmt |
| `R-or-intake` | 登记/提交需求条目 | intake → author? → verify | req |
| `R-or-from-dialogue` | **聊天/会议→提炼 OR** | plan? → author(orDrafts) → 确认 → intake → verify | req |
| `R-author-close` | 交付件/设计写完 | author → verify | req/design/dev/qa |
| `R-deliverable-submit-review` | 提交交付件进 REV | verify → submit → review | design |
| `R-rev-round` | 集成 REV 一轮 | dispatch → review | 任意有 reviewId |
| `R-wo-node` | 跑单个 WO 节点 | wo-run | 全部 kind |
| `R-dev-close` | 开发 WO 关单 | govern? → wo-run → author → verify → wo-run | dev |
| `R-test-close` | 测试 WO 关单（方案/用例/门禁） | wo-run → author(vc-test-*) → verify → wo-run | **test**（盘上 WO-TEST-*；勿再用 qa 冒充） |
| `R-qa-close` | QA 过程审计 WO 关单 | dispatch → author → review → verify | **qa**（过程/独立性；≠ test） |
| `R-gate-pack` | 门径固定交付件成套 | author×N → verify | mgmt |
| `R-gate-submit` | 门径/材料包递交 | verify(依赖) → submit → wo-run(mgmt) | mgmt |
| `R-change` | 变更/扩 scope | govern → submit(onPass) → … | mgmt + ccb |
| `R-issue-lifecycle` | 问题单全流程 | intake → dispatch → wo-run → verify → submit | issue |
| `R-verify-only` | 巡检/密度 | verify | ops |
| `R-deploy-ready` | 部署就绪 | verify×N → submit | mgmt |
| `R-ga-release` | GA/Cxx 发布 | verify(scope) → review → submit | mgmt |

## 全生命周期串（立项→GA）

```text
R-project-bootstrap
→ R-plan-charter
→ [市场 R-author-close ×N + R-gate-submit CDCP]
→ [TR1: R-wo-node + R-author-close×2 + R-rev-round×2 + R-gate-pack + R-gate-submit]
→ [TR2: R-or-intake×N + R-author-close + R-gate-submit]
→ [TR3 迭代: R-change? + R-dev-close + R-test-close + R-qa-close ∥ R-issue-lifecycle]
→ R-gate-submit(PDCP) → R-deploy-ready → R-ga-release
→ [服务: R-issue-lifecycle + R-verify-only]
```

## 每 Recipe 出口 gate

| Recipe | 末步机械证据 |
|--------|--------------|
| R-author-close | WO `verification[].command` exit 0 |
| R-rev-round | REV `awaiting_author` 或 closure PASS |
| R-gate-submit | mgmt WO verification + 人签登记 |
| R-issue-lifecycle | ISSUE status=closed + log |
