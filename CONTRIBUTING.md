# 贡献与版本管理

## 分支

- `main`：仅通过 PR 或总裁指定合并更新  
- 日常：`feature/*`、`docs/*`、`fix/*`  

## 流程（敏捷 + IPD 轻量）

1. **设计**：`docs/` 或 `docs/03-ipd/` 下任务单 / 设计摘要  
2. **开发**：代码在 `feature/*`  
3. **测试**：CI 必绿；团建类任务附验收清单  
4. **QA**：副总裁只读验收（PASS/FAIL）  
5. **合并**：非 trivial 改动 → **总裁确认后** merge / commit  

## Commit 规范

```
[<任务号>] <type>: <摘要>

作者: 陈小五-VP
```

- `type`: `docs` | `feat` | `fix` | `chore` | `test`  
- 禁止匿名机器提交进 `main`  

## CI

PR 触发 `.github/workflows/ci.yml`（Markdown / 脚本 shellcheck，后续扩展）。

## Git 机械门禁（必装）

```bash
bash scripts/install-vcompany-git-hooks.sh
```

- Commit：`scripts/vcompany-commit.sh --as vp|pm|president -m '[TASK] type: 摘要'`  
- Push：`bash scripts/push-github.sh`（分层 Token 见 `docs/04-ops/GitHub权限与Token分工_V1.md`）
