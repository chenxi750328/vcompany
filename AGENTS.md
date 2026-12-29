# vcompany · Agent 约定

现行运行基座为 **DSH 0.2**（Web 3081 / 评审工作台 8300）。入口与文档地图见根目录 [`README.md`](README.md)。

## 提交作者

Git `Author` 必须使用 **公司身份**（**机械校验**：`bash scripts/install-vcompany-git-hooks.sh`）。
白名单真源：[`L4-能力资源/config/vcompany-git-authors.json`](L4-能力资源/config/vcompany-git-authors.json)（扩编只改此文件，随总裁裁定）。

**提交命令**（勿裸 `git commit`）：

```bash
scripts/vcompany-commit.sh --as <seat> -m '[TSK-XXX-000] type: 摘要'
# seat ∈ president|vp|pm|syseng|dev|qa|ops|chenxiaojiu
bash scripts/push-github.sh   # 推送
```

- 提交信息必须带任务号前缀 `[任务号]`（hook 强制，pattern `^\[[A-Z0-9][A-Z0-9._-]*\]`）。
- 功能分支开发；**禁止直推 `main`**（见下）。

## 分支与合并

- 日常在 `feature/*`、`docs/*`、`fix/*` 分支工作，经 PR 合并。
- **合并进 `main` / 发布里程碑：总裁 approve 后合并**（见 [`CONTRIBUTING.md`](CONTRIBUTING.md)）。

## 工作纪律（摘）

- 台账 append-only，历史行只追加不改。
- 需要总裁裁决的事项走上台机制（待办台），不口头请示。
- 编制/注册信息只随总裁裁定变更。
- 完整约定见 [`docs/04-ops/`](docs/04-ops/) 各手册；席位级约定在各席位会话内注入（身份真源不在本仓）。