---
name: memory-skill
description: vcompany 记忆层。任何 Agent 平台（DSH / Cursor / OpenClaw / 自研）都可用它读写同一份记忆与文件索引：开工取上下文、写事实/进度、按需检索（可带文件行号溯源）、把文档切片入库。
version: 1.0.0
platforms: [dsh, cursor, openclaw, generic]
---

# 记忆层使用说明（平台无关）

> 一套存储、一套接口，多个平台共用。**同名 AG 在不同平台看到的是同一份记忆。**

## 0. 重要：这是「服务」，不是本地文件读写

```
所有工具都是对**记忆服务**的调用（MCP / HTTP），不是操作调用方本机的文件。
  · 远程平台（Cursor/OpenClaw/别的机器）：传 content / content_base64
  · 只有「文件恰好就在服务端本机」时，才用 path（脚本/本机工具场景）
```

**如果你看到 `path` 参数，那只是本机便捷入口，不代表语义是本地文件 I/O。**

**内容只需要传一次**：`file_put` 存下后拿到 `id/hash`，之后所有操作（切片入库、取回、列举、删除）都用 id/hash 引用，不用重复上传。

```bash
# 首次：上传一次
memctl.py file-put --ag <ag_id> --path report.pdf --key kb/report        → 返回 id
# 之后：只传 id
memctl.py ingest   --ag <ag_id> --id <file_id>        # 切片入库，不再传内容
memctl.py file-get --ag <ag_id> --id <file_id>        # 取回原件
```

## 0.1 两种东西，别混

| 前缀 | 是什么 | 什么时候用 |
|---|---|---|
| `mem_*` | **记忆条目**：一句自包含的事实/结论/进度 | 记住决定、约定、教训、进展 |
| `file_*` | **文件**：文档、代码、图片、PDF、压缩包（任意类型） | 像文件一样读写：read / write / patch / append |

**判断法**：能写成一句话 → `mem`；是一整份文件 → `file`。

## 1. 身份（必须先确定）

```
ag_id     编制表里的 id（29 席，如 chenxiaojiu、chenzhenggong）   ← 必需
clone_id  分身 id（如 main / DP / QWFN）                          ← 可选
```

**身份只从这两处来**：调用参数 `--ag/--clone`，或环境变量 `MEM_AG/MEM_CLONE`。
**不要从 `ag_id` 里切分推导 clone**（历史错误做法）。

## 2. 三种可见范围（scope）

| scope | 谁能看到 | 用来写什么 |
|---|---|---|
| `company` | 全公司 29 席 | 总裁裁定、规则、项目约定 |
| `seat`（**默认**） | 同席位的所有分身 | 工作进度、交接、本席教训 |
| `self` | 仅当前分身 | 草稿、临时上下文 |

**召回默认取三者并集**（`company ∪ seat:自己 ∪ self:自己`），不会"换个分身就失忆"。
**VP（chenxiaojiu）额外可读所有席位的 `seat:*`，但读不到别人的 `self`。**
**写小了的纠偏走离线审计**（`tools/mem-acl-audit.py`），写入时不会自动抬高范围。

## 3. 四个最常用动作

```bash
# ① 开工：取本席最近记忆（不需要查询词）
memctl.py list --ag <ag_id> [--clone <clone_id>] --limit 15

# ② 干活中：追加一条进度
memctl.py append --ag <ag_id> --text "TR2 评审已提交，等陈方弦回复" --kind state

# ③ 文件入库（远程/跨平台：送 content，不要传 path）
memctl.py ingest --ag <ag_id> --content "# 标题\n正文…" --name notes/xxx.md

# ④ 记住一条事实
memctl.py create --ag <ag_id> --text "陈正共是类脑项目 PL" --scope company

# ⑤ 检索（要证据就加 --evidence，返回文件:行号）
memctl.py search --ag <ag_id> --query "端口契约" --evidence
```

文件相关（5 个）：

```bash
# 存原件（任意类型；按内容哈希去重）
memctl.py file-put --ag <ag_id> --path reports/kb-clean.png --key shots/kb-clean
# 列出（按逻辑键前缀）
memctl.py file-list --ag <ag_id> --prefix daily/
# 取回原始内容（base64）
memctl.py file-get --ag <ag_id> --id <file_id>
# 标记失效（软删）
memctl.py file-forget --ag <ag_id> --id <file_id> --reason "过期"
# 读 / 改（像普通文件一样，不用整份替换）
memctl.py file-read  --ag <ag_id> --key kb/report
memctl.py file-write --ag <ag_id> --key kb/report --content "整份新内容"
memctl.py file-patch --ag <ag_id> --key kb/report --old "旧片段" --new "新片段"
memctl.py file-patch --ag <ag_id> --key kb/report --start-line 12 --end-line 12 --content "替换这一行"
memctl.py file-patch --ag <ag_id> --key kb/report --append "追加到末尾\n"

# 文本切片入库（远程平台用 --content；--path 只在文件位于服务端本机时可用）
memctl.py ingest --ag <ag_id> --content "# 标题\n正文…" --name notes/xxx.md
memctl.py ingest --ag <ag_id> --path docs/05-design/COG可替换组件架构_V1.md   # 仅本机
```

## 4. 全量命令

| 命令 | 作用 | 关键参数 |
|---|---|---|
| `list` | 列本席记忆（无需查询词） | `--scope all\|company\|seat\|self` `--limit` |
| `create` | 新建一条记忆 | `--text` `--scope` `--tags a,b` `--pinned` |
| `append` | 追加进度/流水 | `--text` `--kind log\|state` |
| `search` | 检索 | `--query` `--evidence` `--limit` |
| `forget` | 标记失效（软删，不物理删） | `--id` `--reason` |
| `file-put` | 存任意文件（去重） | `--path` 或 `--content-base64` `--key` `--content-type` |
| `file-get` | 取回原件 | `--id` 或 `--hash` |
| `file-list` | 列出文件 | `--prefix` `--scope` `--limit` |
| `file-forget` | 文件软删 | `--id` `--reason` |
| `ingest` | 文本文件切片入库 | `--path` `--scope` |
| `health` | 检查后端 | — |

## 5. 各平台怎么接

### 5.1 DSH（已内置，无需安装）

```
插件 @vcompany/dsh-memory-mem0 已加载：
  工具 6 个：mem_create / mem_append / mem_list / mem_search / mem_forget / file_ingest
  另有每轮自动注入的"记忆参考"段（私有 + 席位 + 共享，纠错置顶）
```

### 5.2 Cursor / OpenClaw / 其他支持 MCP 的平台

启动 MCP 服务（stdio），在平台配置里加一条：

```jsonc
{
  "mcpServers": {
    "vcompany-memory": {
      "command": "python3",
      "args": ["/home/cx/dptest/tools/mcp/memory_server.py", "--ag", "chenxiaojiu"]
    }
  }
}
```

工具名与上面 §3 一一对应（`mem_list` / `mem_create` / `mem_append` / `mem_search` / `mem_forget` / `file_ingest`）。

### 5.3 任何命令行场景

```bash
export MEM_AG=chenxiaojiu
export MEM_CLONE=DP
python3 /home/cx/dptest/skills/memory-skill/scripts/memctl.py list
```

## 6. 后端依赖

| 服务 | 端口 | 作用 |
|---|---|---|
| mem0-api | 8766 | 记忆存储 + 混合检索（向量 + BM25 + 重排） |
| cog-api | 8768 | 文件切片、带行号溯源检索、软删 |

检查：`memctl.py health`

## 7. 纪律（务必遵守）

1. **写一句话事实**，不要写表格行、不要贴文件路径当内容
2. **临时进度用 `append`**，长期事实用 `create`
3. **不物理删除**：用 `forget`（标记失效）
4. **不确定可见范围就用默认 `seat`**，不要为了保险写 `self`——写小了别人看不到
5. 需要证据（"这条从哪来"）时用 `search --evidence`，返回 `文件:行号` 可回原文核对
