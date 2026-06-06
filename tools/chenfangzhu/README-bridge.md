# VP 统一桥 · OpenClaw ↔ IDE 任务契约 v1

> 目标：OpenClaw / VP 把任务派给 IDE 驻留 AG（Cursor、Gemini），按 token 成本分流：
> - **routine** → headless cursor-agent（订阅内，0 额外 token）或手动 IDE 处理
> - **deep / market_insight** → 唤醒常驻 IDE 会话或降级 DS Pro
>
> 监听/路由层为 **vp-bridge-router.py**（0-token，纯 python 轮询，不调 LLM）。

## 通道

| 通道 | AG | IDE | deep 可用 | 唤醒 |
|------|----|-----|----------|------|
| `chenfangzhu` | 陈方柱（陈方弦） | Cursor IDE | 🔴 6/20前降级 | 自动哨兵 |
| `chenfangwu` | 陈方无 | Gemini IDE (Win) | ✅ Gemini 2.5 Pro | 🔔 手动 |

## 目录

| 路径 | 用途 |
|------|------|
| `data/chenfangzhu/inbox/<id>.json` | 陈方柱任务投递（WSL） |
| `data/chenfangwu/inbox/<id>.json` | 陈方无任务投递（Win `/mnt/c/` 互通） |
| `data/{ch}/outbox/<id>.json` | 执行结果 |
| `data/{ch}/done/<id>.json` | 已处理归档 |

## 任务 schema（inbox/<id>.json）

```json
{
  "id": "task-xxx",
  "persona": "陈方无",
  "taskType": "routine | deep_review | debate | market_insight",
  "model_hint": "gemini-2.5-pro",
  "prompt": "……任务描述……",
  "cwd": "/home/cx/vcompany",
  "createdBy": "vp-陈小五",
  "createdAt": "2026-06-06T12:00:00+08:00"
}
```

- `taskType=routine` → headless 直执行（chenfangzhu）或手动 IDE（chenfangwu）
- `taskType ∈ {deep_review, debate, market_insight}` → 深度任务
  - chenfangzhu：6/20 前降级 DS Pro headless
  - chenfangwu：inbox 保留，待人工在 Gemini IDE 处理

## Gemini IDE 通道（陈方无）— 两种方式

### 方式 A：Windows 原生 VS Code（最稳，推荐首次）

1. **桌面双击** `Gemini-陈方无.code-workspace`（路径 `C:\Users\chenx\Desktop\Gemini-陈方无.code-workspace`）  
2. 左侧文件树：`inbox/` 下一组 JSON 任务  
3. **Gemini 扩展聊天输入**（代理已配好）：
   ```
   请读取 inbox/ 下最新 JSON 任务，按 taskType 处理后将结果以 JSON 写入 outbox/<任务id>.json
   ```
4. 结果回读（WSL）：`cat data/chenfangwu/outbox/<任务id>.json`

### 方式 B：WSL Remote VS Code（不离开 WSL，需先同步一次凭证）

**首次**（仅需一次，在 WSL 终端执行）：
```bash
bash /home/cx/vcompany/tools/chenfangzhu/sync-gemini-creds.sh
```
→ 把 Windows 的 Gemini 登录凭证拷到 WSL，跳过 Sign in

**日常**：
1. VS Code → `Remote Explorer → WSL Targets → Ubuntu` → 打开 WSL 窗口  
2. `文件 → 打开工作区` → `/home/cx/cx-vp-gemini.code-workspace`（`http.proxy` 已配 `172.28.16.1:7890`）
3. Gemini 扩展应该已登录（凭证已同步）
4. 聊天输入同方式 A 的 prompt


1. **确保隧道通**：ECS2 代理 `7890` 端口（方案②，陈小六搭建）→ Google APIs 可达
2. **Windows 本机 VS Code** → `文件 → 打开工作区` → `cx-vp.code-workspace`（`http.proxy` 已配 `http://10.66.66.1:7890`）
3. **Gemini 扩展** → Sign in（OAuth 通过代理） → 输入 prompt：
   ```
   请读取 C:\Users\chenx\vcompany-bridge\chenfangwu\inbox\ 下最新 JSON 任务，按 taskType 处理后将结果 JSON 写入 outbox/<id>.json。
   ```
4. **结果回读**（WSL） → `cat data/chenfangwu/outbox/<task>.json`

## 结果 schema（outbox/<id>.json）

```json
{
  "id": "task-xxx",
  "persona": "陈方无",
  "status": "done | error",
  "route": "gemini-ide",
  "model": "gemini-2.5-pro",
  "output": "……结果……",
  "tokenNote": "gemini ide subscription"
}
```

## 组件

- `vp-bridge-router.py` — 0-token 轮询路由器（多通道）
- `chenfangzhu-exec.py` — headless 执行器（cursor-agent CLI）
- `vp-bridge-config.json` — 通道配置（`/home/cx/vcompany/data/`）

## 6/20 前特殊规则

- Cursor 订阅超配额 → chenfangzhu deep 自动降级 DS Pro
- Gemini IDE 可正常使用 → chenfangwu 接入 `market_insight`
- DS Pro 互搏 + Gemini 交叉审查 ≈ Opus 70-80% 效果
