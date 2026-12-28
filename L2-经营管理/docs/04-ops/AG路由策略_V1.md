# AG 路由策略 V1

> 总裁令（2026-10-27）：「SDK AUTO 能用就尽量用，QW 只能串行太慢」
> 「当前的各个AG路由是不是自动的，如果SDK AUTO ok就走AUTO, 如果不OK，就fallback到QW」

## 路由优先级

```
1. cursor-sdk/composer-2.5    ← 首选（并行、快、不占 QW 槽位）
2. deepseek-official/deepseek-flash  ← 次选（API，有成本）
3. ollama/qwen3.8:27b-128k    ← 最后（本地，串行，≤2 并发）
```

## 自动路由规则（待 DSH 实现）

```
每次 LLM 调用：
  1. 试 cursor-sdk/composer-2.5
     → 成功：用结果
     → 失败（timeout/auth/rate-limit）：记录 + fallback
  2. fallback → deepseek-official/deepseek-flash
     → 成功：用结果
     → 失败：记录 + fallback
  3. fallback → ollama/qwen3.8:27b-128k
     → 成功：用结果
     → 失败：报错
```

## 当前状态（2026-10-27）

| AG | 实际后端 | 目标 | 需迁移 |
|----|---------|------|--------|
| 陈方弦 | ollama/QW27B | cursor-sdk | ✅ |
| 陈方锦 | ollama/QW27B | cursor-sdk | ✅ |
| 陈方思 | ollama/QW27B | cursor-sdk | ✅ |
| 陈方端 | ollama/QW27B | cursor-sdk | ✅ |
| 陈正飞 | ollama/QW27B | cursor-sdk | ✅ |
| 陈方筑 | ollama/QW27B | cursor-sdk | ✅ |
| 陈方瑟 | deepseek-v4-pro | cursor-sdk | ✅ |
| 陈正齐 | ollama/QW27B | cursor-sdk | ✅ |
| 陈小七 | unknown | cursor-sdk | ✅ |
| 陈克劳 | unknown | cursor-sdk | ✅ |
| 陈小九 | deepseek-v4-pro | cursor-sdk | ✅ |

**11/11 全部需迁移。**

## 迁移路径

### 方案 A：DSH 路由插件（推荐）
- 在 DSH 加 LLM 路由层：自动 try cursor-sdk → fallback
- 需要 DSH 源码（当前只有编译产物）
- 优点：无感切换，自动 fallback
- 缺点：需要 DSH 开发

### 方案 B：新建 cursor-sdk session
- 用 cursor-sdk 建新的 AG 席位 session
- 旧的 QW session 废弃
- 优点：立即可用
- 缺点：丢历史上下文，需要手动建

### 方案 C：等 DSH 原生支持
- DSH 未来版本加自动路由
- 优点：最干净
- 缺点：不知道什么时候

## QW 槽位规则（不变）

- QW27B 并发 ≤ 2
- VP 占 1 槽 → 其他 AG 可用 1 槽
- 非 QW AG（cursor-sdk/deepseek）不受此限制
- 路由到 QW 前必须 `qwen27b-slot.py acquire`
