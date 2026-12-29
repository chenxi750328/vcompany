# 贡献与版本管理

现行运行基座为 **DSH 0.2**；入口与文档地图见根目录 [`README.md`](README.md)。

## 分支

- `main`：仅通过 PR 或总裁指定合并更新；**禁止直推**
- 日常：`feature/*`、`docs/*`、`fix/*`

## 流程

1. **建单**：任务先入任务台账（含目标/验收标准），带任务号
2. **设计/开发**：在功能分支上改；文档进 `docs/` 对应目录
3. **自测**：涉及脚本的跑 `tests/`；文档改动跑 README 验收判据
4. **评审/复核**：独立第二席复核（执行者不得自验）
5. **合并**：非 trivial 改动 → **总裁 approve 后** merge

## Commit 规范

```
[<任务号>] <type>: <摘要>
```

- `type`: `docs` | `feat` | `fix` | `chore` | `test`
- 作者必须是公司身份（hook 机械校验）：`scripts/vcompany-commit.sh --as <seat> -m '[TASK] type: 摘要'`
- 禁止匿名机器提交进 `main`

## Git 机械门禁（必装）

```bash
bash scripts/install-vcompany-git-hooks.sh
```

- 提交：`scripts/vcompany-commit.sh`（勿裸 `git commit`）
- 推送：`bash scripts/push-github.sh`

## 历史材料

`docs/03-ipd/` 与 `docs/_archive/openclaw-2026H1/` 为 OpenClaw 期历史材料，只作查阅，不作现行流程依据。