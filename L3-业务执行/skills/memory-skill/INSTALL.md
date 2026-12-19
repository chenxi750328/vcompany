# 安装（任意 Agent 平台）

本目录可整体拷到任何 Agent 平台的 skills 目录，或用软链。

## 0. 依赖（只要这三样）

```
Python 3.11+          仅标准库（memctl.py 不需要额外包）
mem0-api  :8766       记忆存储 + 混合检索
cog-api   :8768       文件切片 + 行号溯源
```

启动后端（本机）：

```bash
systemctl --user start mem0-api.service cog-api.service
curl -s http://127.0.0.1:8766/health   # 期望 {"ok": true, ...}
```

## 1. 一条命令安装（推荐）

```bash
git clone <本仓地址> /tmp/smartag && cd /tmp/smartag/skills/memory-skill
./install.sh                     # 自动装到 ~/.dsh-02/skills、~/.claude/skills、~/.openclaw/skills
./install.sh ~/myagent/skills    # 或指定任意目录（可给多个）
```

安装 = 创建软链 `<目标>/memory-skill -> <本目录>`，改一处全平台生效。

## 2. 手工安装（不用脚本）

```bash
cp -r skills/memory-skill ~/.your-platform/skills/memory-skill
```

## 3. 声明身份（每个平台一处）

身份 = `ag_id`（编制表 id）+ 可选 `clone_id`（分身）。

| 接法 | 怎么声明 |
|---|---|
| CLI | `export MEM_AG=chenxiaojiu MEM_CLONE=DP` |
| MCP | 启动参数：`python3 tools/mcp/memory_server.py --ag chenxiaojiu` |
| 调用时覆盖 | 每个工具都支持 `ag_id` 参数 |

## 4. MCP 接法（支持 MCP 的平台通用）

```jsonc
{
  "mcpServers": {
    "vcompany-memory": {
      "command": "python3",
      "args": ["<本仓绝对路径>/tools/mcp/memory_server.py", "--ag", "chenxiaojiu"]
    }
  }
}
```

MCP 暴露 10 个工具：`mem_list / mem_create / mem_append / mem_search / mem_forget` +
`file_put / file_get / file_list / file_forget / file_ingest`。

## 5. 验证安装成功

```bash
export MEM_AG=chenxiaojiu
python3 scripts/memctl.py list --limit 3        # 应返回本席最近记忆
python3 scripts/memctl.py search --query "记忆" --limit 2
python3 scripts/memctl.py file-list --prefix daily/
```

## 6. 常见问题

| 现象 | 原因 / 处理 |
|---|---|
| `[连接失败] http://127.0.0.1:8766` | 后端没起：`systemctl --user start mem0-api.service` |
| 返回空列表 | 该身份还没有记忆；先 `memctl.py create --text "…"` |
| 检索不到某条 | 可见范围太小（写进了 `self`）；默认用 `seat` |
| 工具里没有 `ag_id` | 版本太旧；本目录要求每个工具都带 `ag_id` |
