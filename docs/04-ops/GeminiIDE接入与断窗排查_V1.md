> ⚠️ **历史文档（2026 H1 · OpenClaw 期）**：本文所述运行环境（OpenClaw 期网关与旧端口等）已由 DSH 0.2（Web 3081 / reviews-site 8300）取代。本文件仅作历史记录保留，不得作为现行运行依据。现行口径见根目录 `README.md` 与 `docs/00-charter/vcompany与DSH关系_V2.md`。

# Gemini IDE 接入与会话 ERROR 排查 · V1

> **产品名**：Google **Gemini Code Assist**（VS Code 扩展 `google.geminicodeassist`）  
> **订阅**：Google One AI Pro · **$199/年（已付）** · 账号 `chenxi0328@gmail.com`  
> **GCP 项目**：`enhanced-runner-wcrh1`  
> **编制**：陈小五-VP · 2026-05-26

---

## 1. 三条通道（别混）

| 通道 | 是什么 | 用 $199 IDE 订阅？ | v1 谁用 |
|------|--------|-------------------|---------|
| **A. Gemini IDE** | Win/WSL 上 **VS Code + 扩展** | **是** | 总裁/人 · 陈方无市场步 |
| **B. OpenClaw `gemini` AG** | `generativelanguage.googleapis.com` + `GEMINI_API_KEY` | **否**（API Key） | 陈小二 spawn 陈方无 |
| **C. 灵芽 Gemini Key** | 代理里的 Gemini 模型 | 否 | 备用批处理 |

**vcompany 接入目标**：把 **A** 接稳；**B** 团建时走 OpenClaw；**不**再用灵芽顶替 IDE。

---

## 2. 总裁确认 · Windows 可 Sign in，WSL Remote 不行（定案）

| 环境 | Sign in | 聊天/API | vcompany 用法 |
|------|---------|----------|---------------|
| **Windows 本机 VS Code** | ✅ 可用 | ✅（`127.0.0.1:56866` + Lantern） | **Gemini 唯一入口** |
| **Remote-WSL** | ❌ 浏览器能登 Google，回 VS Code **登录失败** | ❌ `oauth2.googleapis.com` 超时 | Cursor/终端/仓开发；**不做 Gemini Sign in** |

**原因（两段）**

1. **OAuth**：WSL 扩展走 OOB/localhost 换 token 时，须在 **WSL 内**访问 Google；浏览器在 Windows 走 VPN，扩展在 WSL **出不了网** → 登录失败。  
2. **会话**：即使曾写入 token，WSL 内 `GenerateChat` 仍常在 `oauth2.googleapis.com/token` **30s 超时**（实测 WSL 连 `172.28.16.1:56866` 亦失败，Lantern 仅监听 Windows `127.0.0.1`）。

**操作定案（优先顺序）**

| 优先级 | 做法 | 适用 |
|--------|------|------|
| **A** | **Windows 本机** VS Code 开 workspace + Sign in | 最稳；团建市场步 |
| **B** | Windows Sign in 后 **凭证拷到 WSL** + WSL 代理通 | 想在 Remote-WSL 里用 Gemini 时试 |
| **C** | WSL 内反复 Sign in | ❌ 不推荐（浏览器在 Win、换 token 在 WSL） |

**A — Windows 本机**

1. `文件 → 打开工作区` → `agentfuture/cx-vp.code-workspace`（**不要** Remote-WSL）  
2. `"http.proxy": "http://127.0.0.1:56866"` → Reload → Sign in  

**B — 凭证同步（回答「能不能拷过去」：能拷，但有两关）**

| 关 | 说明 |
|----|------|
| **① 登录态** | Windows 的 `oauth_creds.json` 含 `access_token`（约 1.8KB）；WSL 常只有 `refresh_token` 精简格式（约 300B）→ **可同步** |
| **② 出网** | WSL 内扩展仍要向 `oauth2.googleapis.com` **刷新 token**、调 `cloudcode-pa`；Lantern 未对 WSL 开放则 **照样 ERROR** |

```bash
# 1) 先在 Windows 本机 VS Code 完成 Sign in
# 2) 在 WSL 执行：
/home/cx/bin/gemini-sync-creds-win-to-wsl.sh
# 3) Reload Window + 确认 ~/.vscode-server/.../Machine/settings.json 的 http.proxy 为 172.x:56866
# 4) 自检 proxy 行 PASS 后再发 hi
GEMINI_PROXY=http://$(ip route | awk '/default/{print $3}'):56866 /home/cx/bin/gemini-network-check.sh
```

同步来源：

- `C:\Users\chenx\.gemini\oauth_creds.json`  
- `C:\Users\chenx\AppData\Local\google-vscode-extension\auth\application_default_credentials.json`  

**结论**：WSL **不是绝对不能**用 Gemini；是 **Sign in 流程**在 WSL 易失败。凭证拷贝可跳过 Sign in，**但若 WSL 出网不通，聊天仍会失败** → 此时只能 A 或给 Lantern 开「允许局域网」。

**编码/仓**：日常仍可用 **WSL Remote**（Cursor、bash）；Gemini 按 A 或 B。  
**团建陈方无**：市场交付 `vcompany/docs/01-market/tb-001-insight.md`（A 或 B 任一通路）。

---

## 3. A 通道 · 推荐拓扑（HOME1 · 双端分工）

```text
Windows VS Code  ←── Gemini Sign in / 市场洞察（A 通道）
    │
    └── Remote-WSL → /home/cx/agentfuture, vcompany
            └── Cursor / 终端 / OpenClaw（不用 Gemini 扩展登录）
```

**必配 settings**（User 或 Machine）：

```json
{
  "geminicodeassist.project": "enhanced-runner-wcrh1",
  "geminicodeassist.verboseLogging": false
}
```

---

## 4. 会话输入后 ERROR、一直无 response（WSL 内 · 2026-05-26 日志）

**不是窗口断开**，是 **发消息后 API 调不通**。

今日 VS Code 日志（你发 `hi`）：

```text
conversation/chat → GenerateChat failed
Post https://cloudcode-pa.googleapis.com/.../generateChat
  → Post https://oauth2.googleapis.com/token
  → context deadline exceeded (30s)
```

| 结论 | 说明 |
|------|------|
| **根因** | WSL 内访问 **Google OAuth / Code Assist API 超时**（直连 5s+ 无响应） |
| **加剧** | 工作区开在 **`/home/cx` 整棵家目录**，聊天会扫大量文件，但仍会先死在 **取 token** |
| **旧代理** | 扩展曾配 `HTTP_PROXY=127.0.0.1:56866`，该端口 **当前未监听** → 等于没出口 |

**自检**（下午试 Gemini 前先跑）：

```bash
/home/cx/bin/gemini-network-check.sh
```

**修复（总裁环境：Windows Lantern · 56866）**

| 打开方式 | `http.proxy` |
|----------|----------------|
| **Windows 本机 VS Code** | `http://127.0.0.1:56866` |
| **WSL Remote** | `http://172.28.16.1:56866`（WSL 网关=Windows；见 `gemini-lantern-wsl-host.sh`） |

已写入：

- `C:\Users\chenx\AppData\Roaming\Code\User\settings.json`（Windows）
- `~/.vscode-server/data/Machine/settings.json`（WSL Remote）

**注意**：Lantern 默认只监听 Windows `127.0.0.1` 时，WSL 连 `172.28.16.1:56866` 可能仍失败 → 需在 Lantern **允许局域网/共享代理**，或 **Gemini 用 Windows 本机 VS Code**（推荐最省事）。

**修复二选一**（必须有一条能通 `oauth2.googleapis.com`）：

1. **Lantern 已开** + 上表 proxy + Reload + **Gemini Sign in**  
2. **WSL 仍不通**：改用 **Windows 本机** 打开 `cx-vp.code-workspace`

修好后：**Reload Window** → Gemini 里再发一句 `hi` 测试。

---

## 5. 断窗（窗口重载）· 次要

若仅是 Reload 窗口烦，见下表（与上面 ERROR 不同）。

| 优先级 | 现象 | 结论 |
|--------|------|------|
| **P0** | Win `settings.json` 只剩 `remote.autoForwardPortsSource` | **`geminicodeassist.project` 被清空** → 扩展反复 loadCodeAssist / 重连 |
| **P0** | 日志里 `HTTPS_PROXY=http://127.0.0.1:56866` 但代理 **down** | 刷新 token / healthcheck 失败 → 面板断 |
| **P1** | `gemini-vscode-guard` 每 15min 跑，日志写 **Reload VS Code window** | 易误导人工 Reload → **像「老断」**；且脚本曾**丢失** timer 现失败 |
| **P1** | Debug 日志 `Access Token expiration` + `a2a-server` 重启 | 正常刷新；叠加 P0 会变「频繁断」 |
| **P2** | 扩展 `extension.js` 曾被 patch（chenxi-v7） | 扩展升级后 patch 失效/冲突 → 默认 **关闭** patch |

---

## 6. 工作区建议

**不要**用 Remote-WSL 打开整个 `/home/cx`。请用：

- `agentfuture/cx-vp.code-workspace`（含 vcompany + agentfuture）

否则 Gemini 会为成千上万个 `package.json` 建索引，慢且易超时。

---

## 7. 已做修复（2026-05-26）

1. **恢复** `/home/cx/bin/gemini-vscode-guard.sh`（**不再**提示自动 Reload）  
2. **配置** `/home/cx/bin/gemini-vscode-guard.config.json` — 调频、关 patch、代理可选  
3. **默认关闭** systemd timer（`timer_enabled: false`），改 **手动/日检**  
4. 待你下午开 VS Code 后跑一次 guard 写回 `geminicodeassist.project`

**手动验收**：

```bash
/home/cx/bin/gemini-vscode-guard.sh
/home/cx/bin/gemini-agent-status
```

---

## 8. 与 vcompany / 团建对接

| 步骤 | 动作 |
|------|------|
| 人 | 用 **Gemini IDE** 完成市场洞察 1 份 → 存 `vcompany/docs/01-market/` |
| AG | 陈小二 spawn `gemini`（API）做短输出；**不替代** IDE 订阅步 |
| 验收 | 交付物路径 + 扩展 Debug 日志片段 / Author |

---

## 9. 仍 ERROR 时（仅 Windows 本机试）

1. **Cmd+Shift+P** → `Developer: Reload Window`（仅当 guard 刚修完 settings）  
2. 确认 **代理**：要则起 `56866`；不要则在 VS Code 关掉 `HTTP_PROXY` 环境  
3. **Output** → `Gemini Code Assist` / `Gemini Code Assist Debug` 看最后一行 error  
4. **若在 WSL Remote**：停止排查 Sign in，改 Windows 本机（见 §2）  
5. 仍断：扩展降级（记下版本 2.82.0）

---

## 10. 配置调频（guard，不是小脑）

编辑 `gemini-vscode-guard.config.json`：

| 字段 | 建议 |
|------|------|
| `timer_enabled` | `false`（稳定后再改 `true` + systemd） |
| `require_proxy` | 不用代理则 `false` |
| `run_patch_extension` | 保持 `false` |

---

## 修订

- `20260526` V1 上午排查：settings 丢失 + 代理 down + guard 误导 Reload  
- `20260526-2` §2 定案：Windows 可 Sign in / WSL 不行；团建市场步 Windows 交付  
