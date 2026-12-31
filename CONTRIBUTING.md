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

PR 触发两个工作流：

- `.github/workflows/ci.yml` —— 自托管 runner `[self-hosted, Linux, vcompany]`（Markdown / 脚本 shellcheck，后续扩展）
- `.github/workflows/ci-gha.yml` —— GitHub-hosted ubuntu-latest，只跑不依赖私有资源的最小检查

自托管 runner 不可用时，本地跑等价检查：

```bash
python3 -m pip install pytest        # tests/unit 收集仅需 pytest
test -f docs/01-market/市场分析_V1.md
python3 -m pytest tests/unit --collect-only
shellcheck scripts/*.sh
```

依赖安装见 `README.md`「依赖与安装」；私有资源边界与最小检查清单见 `README.md`「私有资源边界」。

## Git 机械门禁（必装）

```bash
bash scripts/install-vcompany-git-hooks.sh
```

- Commit：`scripts/vcompany-commit.sh --as vp|pm|president -m '[TASK] type: 摘要'`  
- Push：`bash scripts/push-github.sh`（分层 Token 见 `docs/04-ops/GitHub权限与Token分工_V1.md`）
