# vcompany · Agent 约定

## 建仓期（当前）

- **允许改本仓**：总裁、陈小五（Cursor）、陈小二（仅 `data/` 导入与核对，不经 OpenClaw spawn）。  
- **禁止**：为建仓派 `cursor-agent` / `claude-agent` / 流水线自动 spawn；他们是 **v1 候选编制**，不是劳动力。  
- **团建 TB-001**：**OpenClaw 全员 AG** 参演（陈小二 PM+PO 编排）；建仓阶段仍不 spawn。

## 提交作者

Git `Author` 必须使用 **公司身份**：

| 身份 | Author 示例 |
|------|-------------|
| 总裁（人类，非 AG） | `陈菩提 <chenxi750328@users.noreply.github.com>` |
| 副总裁 | `陈小五-VP <vp@vcompany.local>` |
| PM+PO（main） | `陈小二-PM-PO <pm@vcompany.local>` · 模型 **DeepSeek V4 Pro** |
| 研发（将来） | `陈正飞-DEV <dev@vcompany.local>` |

Commit message 须带任务号，如 `[ORG-001] docs: 市场分析 v1`。

## 重要改动

合并进 `main` / 发布里程碑：**总裁人工 commit 或 approve merge**（见 `CONTRIBUTING.md`）。
