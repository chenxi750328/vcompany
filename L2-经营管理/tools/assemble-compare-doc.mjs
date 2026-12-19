#!/usr/bin/env node
import fs from "node:fs";
import path from "node:path";

const root = process.cwd();
const outHtml = path.join(root, "reports", "DSH-OpenClaw-Hermes-OpenCode架构流程对比.html");

function readSvg(rel) {
  const raw = fs.readFileSync(path.join(root, rel), "utf8");
  const start = raw.indexOf("<svg");
  const end = raw.lastIndexOf("</svg>");
  if (start < 0 || end < 0) throw new Error(`no svg in ${rel}`);
  return raw.slice(start, end + 6);
}

function figure(rel, caption, minWidth) {
  const svg = readSvg(rel);
  return `<figure class="board" data-min-width="${minWidth}">
  <div class="board-scroll">${svg}</div>
  <figcaption>${caption}</figcaption>
</figure>`;
}

const boards = {
  six: figure(
    "reports/diagrams/six-harness.archify.svg",
    "六列对照：DSH / OpenClaw / Hermes / OpenCode / Cursor / Claude Code。换一只 agent 各自换的不是同一层。",
    1700
  ),
  layers: figure(
    "reports/diagrams/dsh-layers.archify.svg",
    "DSH 分层：Host 平面、Preset 插件树、Session。OpenClaw 渠道身份不在这棵树上。",
    1500
  ),
  request: figure(
    "reports/diagrams/dsh-request.archify.svg",
    "一次请求接口：session.create → mount / join → session.prompt → Loop → 沙箱 → 同一本日志。",
    920
  ),
  goal: figure(
    "reports/diagrams/dsh-goal-workflow.archify.svg",
    "Goal 是同一本 Session 的时间轴；Workflow 是空间轴扇出。L4 不进 Preset。",
    1039
  ),
};

const html = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>六产品架构流程对照：DSH / OpenClaw / Hermes / OpenCode / Cursor / Claude Code</title>
<style>
  :root {
    --ink: #1f1a14;
    --muted: #6a5c4a;
    --line: #e6ded0;
    --paper: #fffdf8;
    --wash: #f8f1e6;
    --accent: #8a4b1f;
  }
  * { box-sizing: border-box; }
  html { scroll-behavior: smooth; }
  body {
    margin: 0;
    color: var(--ink);
    background: #f4efe6;
    font: 16px/1.65 "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
  }
  .page { padding: 28px 0 80px; }
  .prose {
    max-width: 46rem;
    margin: 0 auto;
    padding: 0 22px;
  }
  h1 { font-size: 1.7rem; line-height: 1.3; margin: 0 0 0.6em; }
  h2 { font-size: 1.28rem; margin: 2em 0 0.7em; }
  h3 { font-size: 1.08rem; margin: 1.5em 0 0.5em; }
  p, li { font-size: 1rem; }
  .lede { font-size: 1.05rem; }
  .note {
    background: var(--wash);
    border-left: 4px solid var(--accent);
    padding: 10px 14px;
    margin: 1em 0 1.4em;
  }
  nav.toc {
    background: var(--paper);
    border: 1px solid var(--line);
    border-radius: 10px;
    padding: 12px 16px;
    margin: 1.2em 0 1.8em;
  }
  nav.toc a { color: var(--accent); text-decoration: none; }
  nav.toc a:hover { text-decoration: underline; }
  nav.toc ol { margin: 0.3em 0 0; padding-left: 1.2em; }
  table { border-collapse: collapse; width: 100%; font-size: 0.88rem; margin: 1em 0; }
  th, td { border: 1px solid #d9cbb6; padding: 7px 8px; text-align: left; vertical-align: top; }
  th { background: var(--wash); }
  .table-scroll { overflow-x: auto; }
  code { background: #f3eadc; padding: 0 4px; border-radius: 3px; }
  figure.board {
    margin: 1.4em 0;
    background: #fff;
    border-top: 1px solid var(--line);
    border-bottom: 1px solid var(--line);
  }
  .board-scroll {
    overflow-x: auto;
    padding: 16px 20px 8px;
  }
  .board-scroll svg {
    display: block;
    height: auto;
    max-width: none;
  }
  figcaption {
    max-width: 46rem;
    margin: 0 auto;
    padding: 0 22px 14px;
    color: var(--muted);
    font-size: 0.9rem;
  }
  .foot {
    color: var(--muted);
    font-size: 0.88rem;
    margin-top: 2.5em;
  }
</style>
</head>
<body>
<div class="page">
  <div class="prose">
    <h1>DSH、OpenClaw、Hermes、OpenCode、Cursor、Claude Code 架构流程对照</h1>
    <p class="lede">读这一篇就够。文和图在同一份文件里，宽图左右滑，不要再另开 Archify、SVG 或 draw.io。</p>
    <p class="note"><strong>Cursor 和 Claude Code 是两只产品。</strong>前者是 IDE 公司的 Agent，后者是 Anthropic 的 agentic harness。Cursor 里可选 Claude 模型，不等于在跑 Claude Code。这六个东西不在同一层，谈不上六选一。</p>
    <nav class="toc">
      <strong>目录</strong>
      <ol>
        <li><a href="#locate">一句话定位</a></li>
        <li><a href="#arch">架构图</a></li>
        <li><a href="#request">按一次回车，各自怎么走</a></li>
        <li><a href="#swap">换一只 agent 换什么</a></li>
        <li><a href="#multi">多 agent 与编排</a></li>
        <li><a href="#control">用户控制面</a></li>
        <li><a href="#stack">怎么叠着用</a></li>
      </ol>
    </nav>

    <h2 id="locate">一、一句话定位</h2>
    <ul>
      <li><strong>DSH</strong>（DeepSeek Harness 0.2.1-rc.2，本机 desktop profile）：单机 harness。Host 进程撑起注册表、Loop、沙箱、模型路由这些硬设施，上面挂 preset 插件树定义人格和工具。</li>
      <li><strong>OpenClaw</strong>：网关产品。渠道消息进来，经鉴权、路由、队列，交给某个有独立身份的 agent 去跑。</li>
      <li><strong>Hermes</strong>（Nous Research，Python）：一个 AIAgent 核心，同时喂 CLI、gateway、ACP、cron、batch 五种前端。重心在记忆和技能自改进。</li>
      <li><strong>OpenCode</strong>：server-first 的编码产品。一个 runtime 同时服务 TUI、Web、Desktop、IDE/ACP、SDK、HTTP。</li>
      <li><strong>Cursor</strong>：IDE 公司的 Agent 产品。本地 IDE / CLI / Cloud Agents 共用一条工具循环；Rules、Skills、MCP 是项目契约。模型槽可以是 Composer，也可以挂 Claude 模型。</li>
      <li><strong>Claude Code</strong>（Anthropic）：Anthropic 自己的 agentic harness。CLI / VS Code / JetBrains / Slack / Desktop 进入同一条「采集 → 行动 → 校验」循环；项目契约是 <code>CLAUDE.md</code> 和 <code>.claude/</code>（skill / hook / MCP / subagent）。</li>
    </ul>
  </div>

  <h2 id="arch" class="prose">二、架构图</h2>
  <div class="prose">
    <h3>六只产品不在同一层</h3>
    <p>换一只 agent，各自换的不是同一层。Cursor 和 Claude Code 是并列的两列，不是套娃。</p>
  </div>
  ${boards.six}

  <div class="prose">
    <h3>DSH：Host 平面 + Agent 平面</h3>
    <p>DSH 分两层。Host 平面是进程级的，管注册表、Loop、沙箱、审批、模型路由、preset registry、token meter、subagent 后端。Agent 平面是一棵 preset，本质是 Cordis YAML 插件树：persona、工具行、compaction、goal、workflow 都是树上的节点。</p>
  </div>
  ${boards.layers}

  <div class="prose">
    <p>接口名（不是概念）在下一张：左边入口 RPC，中间 Host 服务，右边 Preset 能力面。</p>
  </div>
  ${boards.request}

  <div class="prose">
    <p>关键机制：session 选了 preset 之后，要走 <code>presets.mount</code> join scope 才算挂上。没 join 的表现是空工具、空提示，而且不报错。排查「agent 怎么不理人」时先看这一条。</p>

    <h3>OpenClaw：渠道层 → Gateway → Agent Runner</h3>
    <p>OpenClaw 的本体是 Gateway。渠道消息进来，经鉴权、路由、队列，再交给 Agent Runner。</p>
    <p>这里的 agent 是可路由的运营身份：一个 workspace、一个 agentDir、一本独立会话库，外加 bindings 声明谁接哪路消息。人格靠契约文件——SOUL.md、AGENTS.md、USER.md、IDENTITY.md、MEMORY.md——注入 system prompt 的 Project Context。</p>

    <h3>Hermes：一个核心，五种前端</h3>
    <p>见上图 Hermes 列：CLI / gateway / ACP / cron / batch 共用一个核心。网关覆盖若干即时通讯渠道，面比 OpenClaw 窄。差异化在记忆和技能：任务结束后会写 skill，下次加载。</p>

    <h3>OpenCode：一个 runtime，六类客户端</h3>
    <p>见上图 OpenCode 列：一个 runtime 同时服务 TUI / Web / Desktop / IDE / SDK / HTTP。插件、自定义工具、MCP、agents 是核心架构的一部分，不是外挂。它服务的是「写代码的会话」，定位上不是常驻多渠道助手。</p>

    <h3>Cursor：工作台 → Agent 循环 → Rules/MCP</h3>
    <p>见上图 Cursor 列。这是 <strong>Cursor 这只产品</strong>，不是 Claude。官方面是 Cursor Agent（本地 IDE / CLI / SDK）加 Cloud Agents。</p>
    <ol>
      <li><strong>工作台</strong>：编辑器、Agents Window、CLI <code>agent</code>、cursor.com/agents。</li>
      <li><strong>Cursor Agent</strong>：instructions + tools + model；Mode（Agent / Ask / Plan）改循环策略。</li>
      <li><strong>项目契约</strong>：<code>.cursor/rules</code>、Skills、<code>mcp.json</code>。也可读 <code>AGENTS.md</code> / <code>CLAUDE.md</code>。</li>
    </ol>
    <p>模型槽（Composer / Claude / Auto）是 Cursor 循环里的第三件零件，不是另一只产品。</p>

    <h3>Claude Code：前端 → harness → CLAUDE.md</h3>
    <p>见上图 Claude Code 列。这是 <strong>Anthropic 的产品</strong>（<a href="https://code.claude.com/docs/en/how-claude-code-works">How Claude Code works</a>）：agentic harness 包在 Claude 模型外面，自己提供工具、上下文、权限和行动循环。</p>
    <ol>
      <li><strong>前端</strong>：终端 CLI、VS Code、JetBrains、Slack、Desktop、Cloud、Chrome。</li>
      <li><strong>harness</strong>：采集上下文 → 行动 → 校验；内建文件 / 搜索 / shell / web。</li>
      <li><strong>项目契约</strong>：<code>CLAUDE.md</code>（或 <code>AGENTS.md</code>）+ <code>.claude/</code>（skill、hook、subagent、MCP、settings）。</li>
    </ol>
    <p>和 Cursor 的差别：换 Claude Code 换的是 Anthropic 这套 harness 和 <code>.claude</code> 契约，不是换 Cursor 的模型下拉框。</p>

    <h2 id="request">三、你按一次回车，各自怎么走</h2>
    <h3>DSH</h3>
    <ol>
      <li>开机，Host 先立起来。</li>
      <li><code>session.create</code>，挂上选定 preset（<code>presets.mount</code> join scope）。</li>
      <li><code>session.prompt</code> 进 inbox。</li>
      <li>Loop 组请求：system = persona + AGENTS.md，tools = 本 scope 的工具行，messages = 本 session 日志。</li>
      <li>发模型。</li>
      <li>有工具调用，就在 Host 沙箱里执行，结果写回同一本日志，再问模型。</li>
      <li>循环直到没有工具调用。</li>
    </ol>
    <p>续跑分两种。Goal 是同一本 session 的时间轴续跑。Workflow 是 PTC 脚本扇出 subagent：前台跑会卡住父 turn，加 <code>run_in_background</code> 才立刻拿到 jobId。</p>
  </div>
  ${boards.goal}

  <div class="prose">
    <h3>OpenClaw</h3>
    <p>渠道来一条消息，Gateway 做鉴权、路由、排队，按 bindings 找到该接这条消息的 agent，交给 Agent Runner。Runner 用这个 agent 的 workspace 和独立会话库跑，SOUL.md 等契约文件进 system prompt 的 Project Context。回复沿渠道回去。整条路上，「哪个 agent 接哪路消息」是配置出来的，不是临时决定的。</p>

    <h3>Hermes</h3>
    <p>不管你从哪个前端进——CLI、gateway、ACP、cron 触发、batch——都落到同一个 AIAgent 核心。核心加载记忆（memory.md / user.md）和已有 skill，走工具集、MCP、子代理，终端执行可以选 local、Docker、SSH 后端。任务结束后，它可能把这次学到的东西写成新 skill，下次直接加载。</p>

    <h3>OpenCode</h3>
    <p>任一客户端把请求打进同一个 runtime。runtime 按当前 agent 的配置、提示、工具集组请求，跑模型加工具的循环。换客户端不换内核，TUI 里开的会话和 IDE 里走的是同一套。</p>

    <h3>Cursor</h3>
    <p>从 IDE / CLI / Cloud 任一入口进同一条 Cursor Agent 循环。循环读 <code>.cursor/rules</code> 和 Skills，按 Mode 决定能不能改文件，工具结果写回同一条对话。模型（Composer 或 Claude）只是这一轮选谁推理。</p>

    <h3>Claude Code</h3>
    <p>从 CLI / IDE / Slack 进 Anthropic 的 harness。循环按采集 → 行动 → 校验走；<code>CLAUDE.md</code> 和 <code>.claude/</code> 在每轮加载。<code>/model</code> 换的是 Claude 家族里的哪一只，不换 harness 本身。</p>

    <h2 id="swap">四、「换一只 agent」，各自换的是什么</h2>
    <p>这是六个产品分歧最大的地方。</p>
    <p><strong>DSH</strong> 换的是 preset，即一整棵 Cordis YAML 插件树：人格一行 YAML（<code>dsh-persona</code>），工具一行一行列出来，compaction、goal、workflow 都在树上。新会话开头选 preset。树外还有 <code>dsh-agent-instructions</code>，每轮读 <code>$DSH_HOME/AGENTS.md</code> 和项目链上的 AGENTS.md / CLAUDE.md。DSH 没有一等的 SOUL.md / USER.md 这种人格文件。</p>
    <p><strong>OpenClaw</strong> 换的是整个运营身份。workspace、agentDir、独立会话库、bindings，全跟着 agent 走。人格改 SOUL.md 那组契约文件。换 agent 约等于换了一个坐在网关后面的员工。</p>
    <p><strong>Hermes</strong> 换的是配置和记忆文件——memory.md、user.md 那一组。不是 DSH 那种 preset 插件树。</p>
    <p><strong>OpenCode</strong> 换的是配置、提示、工具集的组合。它既不是换渠道身份，也没有 DSH 的 Host/Preset 两层。</p>
    <p><strong>Cursor</strong> 换的是 IDE 里这条 Agent：Mode、Rules、Skills、MCP、模型槽。没有 DSH 的 Preset 树，也没有 OpenClaw 的渠道身份。</p>
    <p><strong>Claude Code</strong> 换的是 Anthropic 这套 harness 加上 <code>CLAUDE.md</code> / <code>.claude/</code>。不是换 Cursor 的模型下拉框，也不是换 DSH preset。</p>
    <p>还有一个容易踩的细节：DSH 的 Workflow 里，<code>agent()</code> 没有 <code>agentPreset</code> 参数，子代理默认 <code>composeFrom</code> 父方同一代际。想让子代理换 preset，得给 <code>tool-subagent</code> 配 <code>allowedAgentPresets</code>，模型才传得了 <code>agent_preset</code>。fork 出来的也不能独立选 preset。</p>

    <h2 id="multi">五、多 agent 与编排</h2>
    <p><strong>DSH</strong>：编排靠 Workflow，PTC 脚本扇出 subagent，共享 Host 平面的 subagent 后端。前台跑父 turn 卡住，<code>run_in_background</code> 立刻返回 jobId。</p>
    <p><strong>OpenClaw</strong>：多 agent 是它的原生形态。每个 agent 有独立会话库和 bindings，谁接哪路消息写在配置里。它还能嵌 DSH：会话选 <code>dsh/...</code> 并指定 agentPreset。注意一个坑——OpenClaw 自己的 tools 不会自动进嵌入的 DSH。</p>
    <p><strong>Hermes</strong>：有子代理，有 MCP，加上 cron 做定时。编排重心偏「一个核心反复用」，多 agent 不是主叙事。</p>
    <p><strong>OpenCode</strong>：agents 是核心架构的一部分，但场景是编码会话，不是多渠道常驻助手那套编排。</p>
    <p><strong>Cursor</strong>：Cloud Agents 可并行；本地可用 Project 协调多个 agent。MCP 和 Skills 是扩展面，不是渠道 bindings。</p>
    <p><strong>Claude Code</strong>：内建 subagent、hooks、skills；编排发生在 <code>.claude/</code> 里，不是 Host 上的 Workflow 脚本。</p>

    <h2 id="control">六、用户控制面对照</h2>
    <div class="table-scroll">
    <table>
      <thead>
        <tr>
          <th>维度</th><th>DSH</th><th>OpenClaw</th><th>Hermes</th><th>OpenCode</th><th>Cursor</th><th>Claude Code</th>
        </tr>
      </thead>
      <tbody>
        <tr><th>入口</th><td>左下角「设置」</td><td>Gateway 配置</td><td>配置文件 + 各前端</td><td>各客户端接同一 runtime</td><td>IDE / CLI / Cloud</td><td>CLI / IDE / Slack / Desktop</td></tr>
        <tr><th>主要面板</th><td>通用设置 / 模型 / 插件 / Agent Presets</td><td>bindings、agent 目录</td><td>记忆与 skill 文件</td><td>插件、MCP、agents 配置</td><td>Mode / Rules / MCP / 模型</td><td><code>/model</code> + <code>.claude/</code></td></tr>
        <tr><th>换 agent</th><td>新会话选 preset</td><td>换路由身份</td><td>换配置与 memory/user 文件</td><td>换配置/提示/工具集</td><td>换 Mode / Rules / 模型槽</td><td>换 harness + CLAUDE.md</td></tr>
        <tr><th>权限</th><td>权限档 + Host 审批</td><td>Gateway 鉴权</td><td>—</td><td>—</td><td>Mode + 审批</td><td>harness 权限 + managed settings</td></tr>
        <tr><th>人格载体</th><td>preset 里 <code>dsh-persona</code> 一行 YAML + AGENTS.md 链</td><td>SOUL.md / AGENTS.md / USER.md / IDENTITY.md / MEMORY.md</td><td>memory.md / user.md</td><td>agent 配置</td><td><code>.cursor/rules</code> + Skills</td><td><code>CLAUDE.md</code> + <code>.claude/</code></td></tr>
        <tr><th>独立会话库</th><td>无（session 日志在 Host 内）</td><td>每 agent 一本</td><td>—</td><td>—</td><td>对话在 Cursor 内</td><td>会话由 Claude Code 管</td></tr>
        <tr><th>渠道 bindings</th><td>无</td><td>一等公民</td><td>若干 IM 渠道</td><td>无</td><td>Slack/GitHub 入口，不是 bindings</td><td>Slack 是前端之一</td></tr>
      </tbody>
    </table>
    </div>
    <p>DSH 有两个名字必须分清，混了会找不到开关：</p>
    <ul>
      <li><strong>「显示代码工作视图」</strong>：通用设置里的那一行，英文 Show coding view，旧文档叫 Coding Tools。打开后显示轨迹、本轮代码差异、完整 Agent 预设列表。你本机已经能看到「轨迹」标签，说明这个开关是开着的。</li>
      <li><strong>「开发者工具」</strong>：另一件事。它是插件管理器官方分组里的实验检查器组合包 <code>@deepseek-ai/dsh-experimental-inspector-profile</code>，用来看原始 session 日志和 NodeJS 诊断。它不控制轨迹标签。</li>
    </ul>
    <p>想看完整 prompt：会话顶栏切到「轨迹」，点 SYSTEM 行。Chat 视图故意不展示 system，别在 Chat 里找。</p>

    <h2 id="stack">七、怎么叠着用</h2>
    <p>六者层次不同，叠起来比单选合理。</p>
    <ul>
      <li><strong>OpenClaw 嵌 DSH</strong> 是现成的组合：OpenClaw 管渠道、身份、路由，DSH 管单机内的会话执行。会话选 <code>dsh/...</code> 加 agentPreset 就接上了。代价是 OpenClaw 的 tools 不进嵌入的 DSH，工具要在 DSH preset 里自己列。</li>
      <li><strong>Hermes</strong> 适合当长期驻留的记忆和技能层，cron 和 batch 让任务脱离人在不在场。</li>
      <li><strong>OpenCode</strong> 服务编码场景，客户端最全，IDE 里的 ACP 接的就是它。</li>
      <li><strong>Cursor</strong> 服务「人坐在 IDE 里写代码」：工作台、Agent、Rules 是一只产品。</li>
      <li><strong>Claude Code</strong> 服务「人直接用 Anthropic harness」：CLI/IDE 只是前端，契约在 <code>CLAUDE.md</code>。</li>
      <li>Cursor 里选 Claude 模型，仍是 Cursor 产品；要 Claude Code 产品，得跑 Anthropic 那套 CLI/扩展。</li>
    </ul>
    <p>分工一句话：OpenClaw 解决「消息从哪来、给谁」，DSH 解决「这一只会话怎么跑」，Hermes 解决「记住了什么、学会了什么」，OpenCode 解决「代码在哪写」，Cursor 解决「IDE 里这条 Agent」，Claude Code 解决「Anthropic 自己的 harness」。按这条线搭，比在六者里挑一个硬撑全场要省力。</p>
    <p class="foot">宽图按原尺寸内嵌，没有压到 860。工程备份仍在 <code>reports/diagrams/</code>，不必当正文打开。旧的四产品挤窄 HTML 已被这份覆盖。</p>
  </div>
</div>
</body>
</html>
`;

fs.writeFileSync(outHtml, html);
const bytes = fs.statSync(outHtml).size;
const svgCount = (html.match(/<svg\\b/g) || html.match(/<svg /g) || []).length;
console.log(JSON.stringify({
  ok: true,
  outHtml,
  bytes,
  svgCount,
  hasCursor: html.includes("Cursor Agent"),
  hasClaudeCode: html.includes("Claude Code harness") || html.includes("Claude Code"),
  hasSix: html.includes("六列对照"),
  squeezedCss: /max-width:\\s*720/.test(html),
}, null, 2));
