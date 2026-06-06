---
name: cursor-dfx
description: >-
  Cursor/ECS 代理 DFX 证据链探测（Reconnecting、region、Sonnet 断流）。
  用户提到 DFX、Reconnecting、unexpected、api2 慢、Sonnet region、
  cx-vp 代理排障时：先跑 tools/cursor-dfx/dfx-go.ps1，读报告再下结论，禁止无日志重猜。
disable-model-invocation: false
---

# cursor-dfx · Cursor 代理证据链（Skill）

> Git 真源：`tools/cursor-dfx/` · 依赖本机 `%USERPROFILE%\.ecs-proxy\`（`ecs-proxy-core.ps1`）

## Agent 硬规则（省 Token）

1. **禁止**从零手写 curl / 读整份 renderer.log 再「分析」——先跑脚本。
2. **默认一条命令**：`chain`（H0–H8 活探测 + 日志计数 + VERDICT）。
3. 向用户汇报时：**贴报告路径 + VERDICT 段 + 失败 hop**，不要复述全链路原理。
4. 修复动作只引用报告 `## NEXT` 与 [reference.md](reference.md) 对照表。
5. 改脚本后：`dfx-go.ps1 sync` 同步到 `.ecs-proxy`，再跑 `chain` 验收。

## 快速命令

```powershell
# Windows（vcompany 仓内）
cd \\wsl$\Ubuntu-22.04\home\cx\vcompany\tools\cursor-dfx
.\dfx-go.ps1 chain

# WSL
cd ~/vcompany/tools/cursor-dfx && ./dfx-go.sh chain
```

| 子命令 | 何时用 |
|--------|--------|
| `chain` | **默认**；Reconnecting / region / 不确定断哪一跳 |
| `reconnect` | 各窗口 renderer 计数 + api2 DIRECT vs PROXY RTT |
| `timeline` | 按分钟看 NET_DISCONNECT / AUTH_FAIL 爆发时段 |
| `latency` | 分段 RTT（直连 / 7890 / WSL 网关 / ECS） |
| `request -Latest` | 单次 Agent Request UUID 跨层 |
| `cxvp-bridge` | WG 下 127 / 172.28 / 10.66.66 桥压测 |
| `cxvp-sonnet` | cx-vp 基础设施 + 日志轮询 |
| `sync` | 部署到 `%USERPROFILE%\.ecs-proxy\` |

报告目录：`tools/cursor-dfx/reports/`（`.txt`，不入 Git）

## 解读 VERDICT（30 秒）

| VERDICT | 含义 |
|---------|------|
| **FAIL** | 按 `[H*]` 顺序修；常见 H1 隧道、H5 api2 经代理超时、H6 noProxy 含 api2 |
| **WARN** | 隧道通但延迟/配置风险；H5 ratio>4x → Connect 4s 超时 → Reconnecting |
| **PASS** | 活路径健康；UI 仍错 → 看 LOG 行（鉴权/Cursor SaaS/多窗） |

## 双栈提醒（cx-vp）

- **Win Chromium**：`--proxy-server`（WG 下常 `127.0.0.1:7890`）
- **WSL cursor-server**：`Machine` 的 `http.proxy`（WG 下 `10.66.66.1:7890`）
- 两条线都要 PASS；勿混用「WSL 禁止 127」到 Win 侧。

## 详细矩阵

见 [reference.md](reference.md) · 运维文档 [docs/04-ops/cursor-dfx探测_V1.md](../../docs/04-ops/cursor-dfx探测_V1.md)
