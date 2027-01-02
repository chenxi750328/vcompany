> 📦 **已归档 · OpenClaw 期（2026 H1）文档**：本文件已从原路径移入历史归档，只作历史查阅，不构成现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# Git Author 归因 · 2026-07-23

## 背景

PR #14（B06 IPD 手册 / vc-ipd-compose）合并时，12 个 commit 的 Git `Author` 均为 `陈小二-PM-PO <pm@vcompany.local>`。

**实际主笔**：陈方思（系统工程师 · IDE 桥），交付件含 `docs/04-ops/IPD工作手册_V1.md` V1.5、`skills/vc-ipd-compose/` 等。

**原因**：建仓期 `vcompany-git-authors.json` 仅开放 president/vp/pm；会话误用 `vcompany-commit.sh --as pm`。

## 处置

| 项 | 动作 |
|----|------|
| 历史 commit Author | **不改**（main Ruleset 禁 force push；改写成本 > 收益） |
| 归因登记 | 本文 + PR #14 merge commit `baf6721` |
| 后续提交 | `陈方思-SYSENG <syseng@vcompany.local>` · `--as syseng`（见 PR fix/syseng-git-author） |

## 引用

- merge: `baf6721` · PR #14
- 白名单真源: `data/vcompany-git-authors.json`
- 提交包装: `scripts/vcompany-commit.sh`
