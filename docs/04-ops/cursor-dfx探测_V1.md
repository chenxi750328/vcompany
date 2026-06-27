# cursor-dfx 探测 · V1

> **Git 真源**：`tools/cursor-dfx/`（vcompany 仓）  
> **Agent Skill**：`.cursor/skills/cursor-dfx/SKILL.md`  
> 证据链：先 **活探测** 定位断在哪一跳，再 **日志** 印证 UI 症状。不猜。

## 一条命令（推荐）

```powershell
cd \\wsl$\Ubuntu-22.04\home\cx\vcompany\tools\cursor-dfx
.\dfx-go.ps1 chain
```

WSL：`cd ~/vcompany/tools/cursor-dfx && ./dfx-go.sh chain`

报告：`tools/cursor-dfx/reports/dfx-fullchain-<日志会话>-<时间>.txt`

部署到本机 ecs-proxy 运行时：

```powershell
.\dfx-go.ps1 sync
# 之后仍可用 %USERPROFILE%\.ecs-proxy\ecs-go.ps1 dfx-chain
```

## 探测矩阵（H0–H8）

| Hop | 测什么 | FAIL 时常见后果 |
|-----|--------|-----------------|
| H0 | `BypassCursorCloudHosts` | cx-vp Sonnet 需 false；CURSOR2 可 true |
| H1 | 7890 隧道进程 | 全链路断 |
| H2 | Win 经 7890 出口 US | 区域/线路错 |
| H3 | WSL 经网关/WG 7890 出口 US | Remote 扩展慢/断 |
| H4 | api2 **直连** HEAD | 本机到 Cursor 云 |
| H5 | api2 **经 7890** HEAD | >4× 直连 → Reconnecting |
| H6 | User `http.noProxy` 含 api2 | Sonnet region（cx-vp 应 PASS=不含） |
| H7 | `--proxy-server` + bypass | Win Chromium / Glass |
| H8 | WSL Machine noProxy | Remote 索引路径 |

## 子命令

| 命令 | 用途 |
|------|------|
| `dfx-go.ps1 chain` | 全链路（默认） |
| `dfx-go.ps1 reconnect` | Reconnecting 专项 |
| `dfx-go.ps1 timeline` | 按分钟错误桶 |
| `dfx-go.ps1 latency` | 分段 RTT |
| `dfx-go.ps1 request -Latest` | 单次 Request ID |
| `dfx-go.ps1 cxvp-bridge` | WG 桥压测 |
| `dfx-go.ps1 cxvp-sonnet` | cx-vp 基础设施 |

## Agent 用法（省 Token）

对用户说：**「用 cursor-dfx 跑 chain」** → Agent 只执行脚本、读 `VERDICT`，不重写探测逻辑。

维护：改 `tools/cursor-dfx/` → `dfx-go.ps1 sync` → commit vcompany。

---

*2026-06-06 从 ecs-proxy 迁入 vcompany Git*
