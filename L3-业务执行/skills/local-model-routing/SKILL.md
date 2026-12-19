---
name: local-model-routing
description: 本机模型路由全拓扑与切换方法。当需要「切模型 / 换后端 / 模型连不上 / overflow / AG 卡住不动 / 判断走哪个池」时，先读这个，不要重新摸索。
---

# 本机模型路由全拓扑（2026-11-12 定稿）

**背景**：这套东西以前改过多次，反复失忆重新摸索。本 skill 是唯一入口，改路由前先读这里。

## 一、端口 → 是什么

| 端口 | 进程 | 作用 | 配置源 |
|------|------|------|--------|
| **8310** | `llm-proxy/proxy.py` | **本地模型统一入口**（OpenAI 兼容 + 运维页） | `llm-proxy/upstreams.json` |
| **8093** | `llama-server` | 27B 真正落地的地方（KV lane） | 由 8310 管理 |
| **11434** | `ollama serve`（**系统级** systemd `ollama.service`） | ollama；27B 不从这里走 | `/etc/systemd/system/ollama.service.d/` |
| **8080** | strata | strata 后端 | `llm-proxy/upstreams.json` |
| **45202** | `cursor-sdk.service` | Cursor **直连池**（`CURSOR_SDK_PROXY_MODE=direct`） | `tools/cursor-sdk-launch.sh` |
| **45203** | `cursor-sdk-proxy.service` | Cursor **高级池**（`CURSOR_SDK_PROXY_MODE=always`） | 同上，`CURSOR_DATA_DIR=/home/cx/.cursor-sdk-proxy` |

**关键**：45202 与 45203 **模型列表完全相同（各 253 个）**，区别只在连接方式（直连 vs 走代理），不是模型差异。

## 二、DSH 怎么选模型

```
session.requestHeader().config = { provider, model, maxTokens }
        ↓
routedTarget(session) 读这个 config
        ↓
每次请求按它路由
```

**模型是会话级的**。`agent-default-model`（`cordis.patch.yml`）只是新会话默认值：
```yaml
- id: agent-default-model
  config:
    provider: cursor-sdk
    model: grok-4.7
```

## 三、切模型怎么切（按优先级）

### 1. GUI（唯一官方途径）
DSH Web 界面 → 会话 → 模型选择器。
**没有 RPC 能改**：`session/create` 只接受 `cwd/workspaceId/agentPreset/title`，**没有 model 参数**。

### 2. 改默认值（影响所有新会话，需总裁批）
编辑 `cordis.patch.yml` 的 `agent-default-model` → **必须走配置闸门**：
```bash
cp /home/cx/.dsh-02/profiles/web/cordis.patch.yml /tmp/cfg-new.yml
vim /tmp/cfg-new.yml
python3 /home/cx/dptest/tools/dsh-config-apply.sh /tmp/cfg-new.yml --dry-run
python3 /home/cx/dptest/tools/dsh-config-apply.sh /tmp/cfg-new.yml
```

### 3. 新开会话（丢上下文）
```bash
node tools/dsh-rpc.mjs create --cwd /home/cx/dptest --preset vcompany-chenfangsi --title "..."
```

## 四、诊断：模型的真实可用性（必须实测，不要看列表）

```bash
# 直连池
curl -s --max-time 22 -X POST http://127.0.0.1:45202/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"kimi-k3","messages":[{"role":"user","content":"reply: OK"}],"max_tokens":10,"stream":false}'

# 高级池
curl -s --max-time 22 -X POST http://127.0.0.1:45203/v1/chat/completions ...
```

**2026-11-12 实测（15:00 前后）**
```
直连池 45202：glm-5p3 ✅  kimi-k3 ✅  grok-4.7 ✅  composer-2.5 ✅  claude-sonnet-5 ⏱ 超时
```
**结论**：模型列表里有 ≠ 能用。**必须实测。**

## 五、本地 27B 的坑（PI_AI_ERROR 真因）

**冷启动要 18.6 秒**（15.3GB 装 GPU）。期间任何请求超时 → 客户端断开 → ollama **中止加载** → 下次从头再来 → 死循环 → 模型吐残缺输出 → `PI_AI_ERROR`。

**正确姿势**：
```bash
# 预热（必须给足 200 秒）
python3 tools/dfx-session-doctor.py --warmup
```
**不要用小超时去"测试"27B**，那本身就会打断加载。

**孤儿进程**：`llama-server` 父进程变成 1（init）且 `ollama ps` 不显示它 = 孤儿，白占显存，杀掉：
```bash
ps aux | grep llama-server | grep -v grep
ss -tlnp | grep <pid>          # 确认它不受管
kill -TERM <pid> && sleep 3 && kill -9 <pid>
```

## 六、overflow 判据

```bash
# 会话投影缓存里有真实数字
python3 -c "
import json
d=json.load(open('/home/cx/.dsh-02/storages/session_projcache/sessions/session-XXXX.json'))
print(json.dumps((d.get('record') or {}).get('rows',{}).get('contextPressure'),ensure_ascii=False))
"
# → {surfaceTokens, contextWindow, pressureTokens}
```

压缩配置（`cordis.patch.yml` 的 `compaction-basic`）：
```yaml
thresholdRatio: 0.75   # 用到 75% 窗口触发压缩
retainRatio: 0.12      # 压缩后保留 12% 原文
```

## 七、会话级 DFX

```bash
python3 tools/dfx-session-doctor.py            # 诊断（编制白名单取自 config/dispatch/roster.json）
python3 tools/dfx-session-doctor.py --warmup   # 先预热 27B 再诊断
python3 tools/dfx-session-doctor.py --json     # 机器可读
```

判据：
```
BAD   末尾 turn 失败 / 有 overflow / 最后成功 LLM > 30 分钟（且非空闲）
IDLE  末尾 turn kind=completed  → 空闲，不是故障
EMPTY 从未产生 assistant/message → 未使用
```

## 八、改这套东西之前

1. 先读本 skill
2. 切模型 = 改配置 = **必须总裁批**
3. 实测优先于推断（列表里有 ≠ 能用）
