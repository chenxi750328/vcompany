# cursor-dfx · Hop 矩阵与对策

## H0–H8

| Hop | 测什么 | FAIL → 动作 |
|-----|--------|-------------|
| H0 | `BypassCursorCloudHosts` | cx-vp 要 Sonnet：`false`；CURSOR2 减 Reconnecting：可 `true` + proxy-restart |
| H1 | 7890 监听 | `ecs-go status` / 起隧道 / WG bridge |
| H2 | Win 经 7890 → US | 查 TransportMode、portproxy、WG |
| H3 | WSL 经网关/WG → US | Machine `10.66.66.1`；勿 WSL 内 127 |
| H4 | api2 **直连** HEAD | 本机到 Cursor 云；与代理无关 |
| H5 | api2 **经代理** HEAD | >4× 直连或 >8s → Reconnecting；修隧道/WG/勿误 bypass |
| H6 | User `http.noProxy` 含 api2 | `fix-local-bypass.ps1` + Reload |
| H7 | `--proxy-server` + bypass | `ecs-go proxy-restart` |
| H8 | WSL Machine noProxy | wsl-proxy patch + Reload Remote |

## 日志 ↔ UI

| 日志 | UI |
|------|-----|
| `Network disconnected` | Reconnecting / unexpected |
| `Failed to refresh authentication` | 模型列表刷不出 |
| `remote-connection.*reconnect` | 左下角 WSL Remote 重连 |
| `resolvedParams=0` + region 文案 | 门控/通道失败（未必真账号区） |
| `resolvedParams=3` + hooks completed | Sonnet 真跑通 |

## Win Chromium vs WSL

```text
Win Chromium  → 127.0.0.1:7890 (WG) / 172.28 (SSH)  → Glass Agent
WSL server    → 10.66.66.1:7890 (WG) / 172.28 (SSH)  → Remote 扩展
```

## HTTP/2

`Http2Enabled=false` + `--disable-http2`：CONNECT 代理 + Agent 流式仍脆；WG 后可 A/B 再开 H2。

## 同步

```powershell
.\dfx-go.ps1 sync   # vcompany → %USERPROFILE%\.ecs-proxy\
```
