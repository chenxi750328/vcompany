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
- **改动代码/配置/脚本时**，须同步更新引用该文件的**所有文档**（见下文 §代码-文档一致性）

## 代码-文档一致性（必检）

提交前自动运行 `scripts/vp-doc-consistency-check.py`（已挂 pre-commit hook）：

1. 扫描暂存区所有改动文件  
2. 搜索 `docs/`、`tools/`、`data/*.json` 等目录中**引用过该文件名**的文档  
3. 若文档**未**同时暂存 → 打印 **WARNING**（不阻断 commit，但提醒你确认）

```bash
# 手动检查
python3 scripts/vp-doc-consistency-check.py

# 查看需要更新哪些文档
python3 scripts/vp-doc-consistency-check.py --fix

# 指定文件检查
python3 scripts/vp-doc-consistency-check.py --files "scripts/foo.py data/bar.json"
```

**文档清单**（代码改动时必须对照更新的真源文件）：

| 改了什么 | 须同步更新的文档 |
|---------|----------------|
| 新增/修改 AG 通道 | `ag-access-catalog.json` + `agent-runtime-profiles.json` |
| 新增/修改 桥/路由器 | `README-bridge.md` + `vp-bridge-config.json` |
| 新增/修改 OR/需求 | `tr1-or-list.json` + `TR1-OR列表_V1.md` |
| 成本相关脚本 | `ag-cost-config.json` + `ag-cost-summary.json` |
| 小脑机制改动 | `vp-cerebellum-config.json` + `vp-cerebellum.mdc` |
| 架构/运行时变动 | `TR1-领域架构与运行时_V1.md` + `agent-runtime-profiles.json` |  

## CI

PR 触发 `.github/workflows/ci.yml`（Markdown / 脚本 shellcheck，后续扩展）。

## Git 机械门禁（必装）

```bash
bash scripts/install-vcompany-git-hooks.sh
```

- Commit：`scripts/vcompany-commit.sh --as vp|pm|president -m '[TASK] type: 摘要'`  
- Push：`bash scripts/push-github.sh`（分层 Token 见 `docs/04-ops/GitHub权限与Token分工_V1.md`）
