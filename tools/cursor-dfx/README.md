# cursor-dfx · Cursor 代理证据链工具包

Git 真源在本目录；运行时依赖 `%USERPROFILE%\.ecs-proxy\ecs-proxy-core.ps1`（隧道、config.ini、WSL 探测）。

## 安装 / 更新

```powershell
cd \\wsl$\Ubuntu-22.04\home\cx\vcompany\tools\cursor-dfx
.\dfx-go.ps1 sync          # 镜像脚本到 ~/.ecs-proxy（ecs-go dfx-* 仍可用）
.\dfx-go.ps1 chain        # 验收
```

## 目录

| 路径 | 说明 |
|------|------|
| `dfx-go.ps1` / `dfx-go.sh` | 统一入口 |
| `lib/bootstrap.ps1` | 加载 ecs-proxy-core + reports 路径 |
| `lib/dfx-probe-lib.ps1` | H0–H8 活探测 |
| `cmd/*.ps1` | 各子报告脚本 |
| `reports/` | 本地报告输出（gitignore） |
| `sync-to-ecs-proxy.ps1` | 部署到 `.ecs-proxy` |

## Cursor Skill

Agent 自动加载：`.cursor/skills/cursor-dfx/SKILL.md`

排障时说：**「用 cursor-dfx skill 跑 chain」** 即可，不必每次重讲全链路。

## 文档

- [docs/04-ops/cursor-dfx探测_V1.md](../../docs/04-ops/cursor-dfx探测_V1.md)

## 维护约定

1. **改脚本只改本仓** `tools/cursor-dfx/`，然后 `dfx-go.ps1 sync`
2. 勿在聊天里复制大段 PowerShell；改 Git + sync
3. 报告含 `VERDICT` / `NEXT`；Agent 只解读报告
