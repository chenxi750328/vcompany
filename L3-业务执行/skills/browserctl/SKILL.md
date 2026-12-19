---
name: browserctl
description: 在本机用无头 Chromium 打开并操作网页——导航、找元素、点击、填表提交、读结果、翻页、截图、看 console/network。凡"打开浏览器操作某页面/点某按钮/填个表单/看页面上有什么"的任务，用本 skill，不要手搓 playwright。
allowed-tools: Bash(node tools/browserctl/ctl.mjs:*)
---

# browserctl —— 打开并操作浏览器

一套本机浏览器操作 CLI：`ctl.mjs(命令) → daemon.mjs(常驻 Chromium)`。
每条命令是独立进程，但**自动共享同一个页面**（粘性会话），所以可以像人一样「打开 → 点 → 填 → 读」一步步操作。

## 核心用法：操作一个页面

```bash
cd /home/cx/dptest

# 1. 打开页面（DSH 页面用 url.txt 带 token；任意站点直接给 URL）
node tools/browserctl/ctl.mjs open "$(cat /home/cx/.dsh-02/url.txt)"
node tools/browserctl/ctl.mjs open "https://example.com"

# 2. 看页面上有什么（返回可见正文 + 所有可点/可填元素及其 label/id）
node tools/browserctl/ctl.mjs read

# 3. 点击
node tools/browserctl/ctl.mjs click --selector 'text=总裁工作台'
node tools/browserctl/ctl.mjs click --selector '#go'

# 4. 填表并提交
node tools/browserctl/ctl.mjs fill --selector '#q' --text '订单123'
node tools/browserctl/ctl.mjs click --selector '#submit'

# 5. 读操作后的结果（再 read 一次看页面变化）
node tools/browserctl/ctl.mjs read

# 6. 截图留证
node tools/browserctl/ctl.mjs shot --out /tmp/x.png --full
```

**不用管会话 id**。`open` 建的页面会落在 `reports/browserctl/.current-session`，后面 `read/click/fill/shot` 默认接着操作同一页；daemon 若重启会自动重建（stderr 提示）。多任务并行才需要 `start` 拿独立会话 + 每条命令带 `--session <id>`。

## 命令全集

| 命令 | 作用 |
|---|---|
| `open <url> [--wait networkidle\|load\|domcontentloaded] [--timeout 30000]` | 当前页导航到 url |
| `read` | 读 `innerText` + 前 200 个 a/button/input/select/textarea（含 label/id/name/href） |
| `click --selector <sel>` | 点击元素 |
| `fill --selector <sel> --text <值>` | 给输入框填值 |
| `shot [--out <path>] [--full]` | 截图（不写 out 落 `reports/browserctl/shot-*.png`） |
| `console` | 当前页累计 console（含 `pageerror`） |
| `network` | 当前页累计请求（失败项 `status:0 + failed:"net::ERR_..."`） |
| `start` / `list` / `stop` | 新建 / 列出 / 关闭会话 |
| `health` | 探活 daemon（不在则自动拉起） |

## 怎么定位要操作的元素

**不确定选择器时，先 `read`** —— 它会把页面所有可点/可填元素连同 label、id、name 列出来，照着挑。

选择器支持三种写法：
- 文字（最省事）：`--selector 'text=提交'`、`--selector 'text=总裁工作台'`
- CSS：`--selector '#q'`、`--selector '#main > button.submit'`
- 角色/测试 id：`--selector 'getByRole("button",{name:"提交"})'`、`--selector 'getByTestId("save")'`
- 多个同类元素取第 N 个：`--selector 'button >> nth=0'`

## 完整示例：填表提交并确认结果

```bash
node tools/browserctl/ctl.mjs open "file:///home/cx/dptest/tools/browserctl/testpage.html"
node tools/browserctl/ctl.mjs read                         # 看到 input#q、button#go
node tools/browserctl/ctl.mjs fill --selector '#q' --text '订单123'
node tools/browserctl/ctl.mjs click --selector '#go'
node tools/browserctl/ctl.mjs read                         # 结果出现「已提交: 订单123」
```

## 完整示例：进入 DSH 子页面并读内容

```bash
node tools/browserctl/ctl.mjs open "$(cat /home/cx/.dsh-02/url.txt)"
node tools/browserctl/ctl.mjs click --selector 'text=评审工作台'
node tools/browserctl/ctl.mjs read                         # 读该页内容/列表
node tools/browserctl/ctl.mjs shot --out /tmp/review.png --full
```

## 纪律

1. **DSH Web 地址读 `/home/cx/.dsh-02/url.txt`**（带实时 token，会变）。别用旧 token，别直连 `:3081/` 不带 token（会 401 白屏）。其它站点直接给完整 URL。
2. **一个任务里连续用本 CLI**，让 open/click/fill/read 落在同一页；**别和手写 playwright 混用**。
3. **截图全白 / ≈4254 字节 = 工具异常，不是"页面空白"**；也**不要回头让用户贴截图/自己看**（用户让 AG 操作就是不想自己动手）。按下面自检修好再继续。
4. **别反复刷同一条命令**（截一次读一次就够；连刷几十遍会触发空转熔断）。

## 操作失败时的自检

```bash
node tools/browserctl/ctl.mjs health                       # daemon 活着？期望 {"ok":true}
node tools/browserctl/ctl.mjs list                         # 会话还在？不在就重新 open
node tools/browserctl/ctl.mjs read                         # 元素 label 对不对？选择器照 read 结果挑
ls /home/cx/.cache/ms-playwright/chromium-*/chrome-linux64/chrome   # chrome 二进制在不在
node tools/browserctl/ctl.mjs stop && node tools/browserctl/ctl.mjs open "<url>"  # 关掉重开
```

- `fill` 报 `Timeout ... waiting for locator` → 选择器没命中：先 `read` 确认元素存在；注意 DSH 聊天输入框是 `contenteditable` 不是 `textarea`，用文字/role 选择器或 `click` 聚焦后再操作。
- `click/read` 报 `socket hang up` → daemon 崩了，`health` 会自动重拉，重跑即可。

## 已知坑（工具里都已修；手写脚本时才需注意）

- **本机请求被代理劫持**：环境有 `HTTP_PROXY/ALL_PROXY=172.28.16.1:7890`，默认 http agent 会把 `127.0.0.1` 发给代理返回错误页。`ctl.mjs` 用独立 agent 绕开；自己写脚本连本机也要绕（`NO_PROXY` 或自带 agent）。
- **playwright-core 是 CommonJS**：`require('playwright-core').chromium`，别写 `import { chromium }`。
- **用完整 `chrome` 不用 `chrome-headless-shell`**：后者渲染 SPA 易白屏。daemon 自动选 `chromium-*/chrome`（版本漂移也能找到）。

## 和系统 `browser-skill` 的分工

- 要操作**用户真实登录态的浏览器/站点**：用系统 `browser-skill`（`browser_*` 工具）。
- 要无头、可脚本化、操作本地 DSH 页面或做 CI 验证：用本 `browserctl`。
