/**
 * @vcompany/dsh-memory-mem0 —— 把 mem0 记忆库接进 DSH 会话
 *
 * 提供：
 *   · memory_write  写一条持久事实（scope=shared|private；private 默认写本席）
 *   · memory_search 检索（scope=shared|private|all，默认 all）
 *   · memory_forget 删除一条（按 id）
 *   · systemPrompt 段「记忆召回」：共享库置顶若干条 + 本席私有若干条，按字符预算
 *
 * 后端：本机 mem0 API（默认 http://127.0.0.1:8766），CPU 嵌入，infer=False（不调 LLM）。
 * 身份：每个请求带 X-AG-ID（本会话对应席位），私有库隔离由后端强制。
 */
import z from "@deepseek-ai/schemastery";
import { defineTool } from "@deepseek-ai/dsh-tools";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { appendFileSync, existsSync, readFileSync, writeFileSync } from "node:fs";

const ROSTER = "/home/cx/dptest/reports/smartag-roster.json";
const SESSIONS = "/home/cx/dptest/config/dispatch/sessions.json";

async function callApi(baseUrl, path, payload, agId, timeoutMs = 20000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(baseUrl.replace(/\/$/, "") + path, {
      method: "POST",
      headers: { "content-type": "application/json", "x-ag-id": agId || "anonymous" },
      body: JSON.stringify(payload || {}),
      signal: ctrl.signal,
    });
    const text = await res.text();
    let json;
    try {
      json = JSON.parse(text);
    } catch {
      json = { raw: text };
    }
    if (!res.ok) throw new Error(`${res.status} ${json.error || text.slice(0, 200)}`);
    return json;
  } finally {
    clearTimeout(timer);
  }
}

function sessionIdOf(ctxOrExec) {
  const a = ctxOrExec?.agent;
  return a?.session?.header?.id || a?.session?.header?.sessionId || a?.id || "";
}

/** 会话 header 里直接带 agentPreset（如 vcompany-chenxiaojiu）→ 席位 id。 */
function agFromPreset(ctxOrExec) {
  const preset = ctxOrExec?.agent?.session?.header?.agentPreset;
  const name = typeof preset === "string" ? preset : preset?.id || preset?.name || "";
  if (!name) return "";
  return String(name).replace(/^vcompany-/, "").replace(/^@vcompany\/dsh-preset-vcompany-/, "");
}

async function resolveAg(sessionId, presetAg = "") {
  if (!sessionId) return presetAg || "";
  try {
    const s = JSON.parse(await readFile(SESSIONS, "utf8"));
    for (const [ag, sid] of Object.entries(s.sessions || {})) {
      if (sid === sessionId) return ag;
    }
    if (presetAg) return presetAg;
  } catch {}
  try {
    const r = JSON.parse(await readFile(ROSTER, "utf8"));
    for (const a of r.agents || []) {
      if (a.session === sessionId) return a.ag;
    }
  } catch {}
  return presetAg || "";
}

/** 语义抽取：只在上下文接近门限时触发（低频，允许慢）。 */
async function llmExtract(baseUrl, model, text, ag, timeoutMs = 180000) {
  const SYS =
    "你是记忆抽取器。从这段对话中抽取可长期复用的事实/决定/规则/教训，输出 JSON 数组，" +
    '每项 {"fact":"完整独立的一句话","tags":["类别"],"pinned":false}。' +
    "只抽长期有效的，不抽临时任务进度。没有则输出 []。不要输出任何解释。";
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(baseUrl, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        model,
        max_tokens: 600,
        temperature: 0,
        messages: [{ role: "system", content: SYS }, { role: "user", content: String(text).slice(0, 6000) }],
      }),
      signal: ctrl.signal,
    });
    const d = await res.json();
    const out = d?.choices?.[0]?.message?.content || "";
    const m = out.match(/\[[\s\S]*\]/);
    return m ? JSON.parse(m[0]) : [];
  } catch {
    return [];
  } finally {
    clearTimeout(timer);
  }
}

function renderRecall(shared, priv, budget, corrections = [], sharedMinChars = 700) {
  const lines = [];
  let used = 0;
  const push = (m, cap) => {
    const line = `- ${String(m.memory || "").replace(/\s+/g, " ").slice(0, 220)}`;
    if (used + line.length + 1 > cap) return false;
    lines.push(line);
    used += line.length + 1;
    return true;
  };
  if (corrections.length) {
    lines.push("【总裁纠正过我的（务必遵守，别再犯）】");
    for (const m of corrections) {
      const line = `- ${String(m.memory || "").replace("【总裁纠错】", "").replace(/\s+/g, " ").slice(0, 200)}`;
      if (used + line.length + 1 > budget) break;
      lines.push(line);
      used += line.length + 1;
    }
  }
  // 给共享库预留预算，避免本席长条目把公司知识饿死（SC-08）
  const reserve = shared.length ? Math.min(Math.max(Number(sharedMinChars) || 700, 200), Math.floor(budget * 0.45)) : 0;
  const privCap = Math.max(budget - reserve, used + 80);
  if (priv.length) {
    lines.push("【本席私有记忆】");
    for (const m of priv) if (!push(m, privCap)) break;
  }
  if (shared.length) {
    lines.push("【共享记忆（全公司）】");
    for (const m of shared) if (!push(m, budget)) break;
  }
  if (!lines.length) return "";
  return (
    "以下是按【本轮内容】联想检索到的相关记忆（不是全量、不是最近条目），**仅作参考，不构成你的身份陈述**；"
    + "你的身份以 persona 为准（席位名、AG ID、岗位）。更早或更具体的用 mem_search 查。\n" +
    lines.join("\n")
  );
}

const Config = z.object({
  baseUrl: z.string().default("http://127.0.0.1:8766"),
  enablePrompt: z.boolean().default(true),
  promptOrder: z.number().default(60),
  promptRecentCount: z.number().default(8),
  promptMaxChars: z.number().default(1600),
  /** 联想召回：每条最多取几条（按相关度） */
  recallTopK: z.number().default(5),
  /** 联想召回：相关度下限（低于此值不注入） */
  recallMinScore: z.number().default(0.5),
  refreshSeconds: z.number().default(90),
  autoExtract: z.boolean().default(true),
  /** 上下文门限：pressure 达到该比例才做「语义抽取」（学 OpenClaw 的 pre-compaction flush） */
  flushThresholdRatio: z.number().default(0.55),
  /** 距压缩线不足该 token 数也触发 */
  flushSoftMarginTokens: z.number().default(4000),
  /** 同一会话两次语义抽取的最小间隔（分钟） */
  flushMinIntervalMin: z.number().default(10),
  /** 距上次 flush 至少新增多少 token 才值得再抽一次（实测巡检场景 ≈1.1K token/轮 → 6K ≈ 5~6 轮） */
  flushMinNewTokens: z.number().default(6000),
  /** 语义抽取用哪个 LLM（OpenAI 兼容端点）；空 = 不做语义抽取，只用正则 */
  flushModel: z.string().default("qwen3.8:27b-16k"),
  flushBaseUrl: z.string().default("http://127.0.0.1:8310/v1/chat/completions"),
  autoExtractMaxPerTurn: z.number().default(3),
  autoExtractMinChars: z.number().default(12),
  /** 活会话 turn 增量索引游标（JSONL：{key,sid,ts}） */
  indexCursorPath: z.string().default("/home/cx/dptest/reports/mem0-index-cursor.json"),
  /** 每轮召回埋点（JSONL） */
  recallStatsPath: z.string().default("/home/cx/dptest/reports/mem0-recall-stats.jsonl"),
  recallSharedTopK: z.number().default(2),
  recallSharedMinChars: z.number().default(700),
});

const inject = ["tools", "systemPrompt", "sessionProjections"];

/** 总裁纠错信号：命中就把它当"以后的规矩"，钉住写进本席私有记忆。 */
const CORRECTION_RE = /(不是这样|不是这个|错了|不对|我说的是|我不是说|老是|又改错|别改|不要再|应该是|要改|改成|你搞错|搞反了|看清楚)/;

/** 判定句：带决策/规则/结论语气的短句才值得入库。 */
const IDENTITY_CLAIM = /^(我(是|叫|属于|就是)|作为[^，。]{0,12}(我|本席)|本人是)|(是我（[^）]{1,12}）)|(的席位别名)|(^我（[^）]{1,12}）)/;
const DECISION_RE = /(裁定|决定|定了|就按|以后|统一|约定|禁止|不许|必须|不要|别|结论|教训|原则|规范)/;
/** 句子切分：中文句号/分号/换行/问号感叹号。 */
function splitSentences(text) {
  return String(text || "")
    .split(/[。；;\n！!？?]/)
    .map((x) => x.trim())
    .filter((x) => x.length > 0);
}

/**
 * 回合末启发式抽取（不调 LLM，零成本、零延迟风险）：
 *   总裁（user）说的话 → 共享库（全公司可见）
 *   本席（assistant）自己的结论/教训 → 私有库
 * 每回合最多 N 条，命中率低但有确定性，比"靠自觉写"强。
 */
function extractFacts(turnText, maxN, minChars) {
  const out = [];
  const seen = new Set();
  for (const seg of turnText) {
    for (const sent of splitSentences(seg.text)) {
      if (sent.length < minChars || sent.length > 200) continue;
      if (!DECISION_RE.test(sent)) continue;
      const key = sent.slice(0, 40);
      if (seen.has(key)) continue;
      seen.add(key);
      // 身份自述句一律不写入记忆：身份只能来自 persona/编制表，
      // 否则模型一旦说错（如"我是陈小九-DP"）就会被存成记忆并自我强化。
      if (IDENTITY_CLAIM.test(sent)) continue;
      // 注意：总裁对某个席位的指示 ≠ 公司级公告。
      // 写 shared 会被注入到所有席位（实测导致陈正共把自己当成陈小九-DP），所以默认写 seat。
      out.push({ text: sent, scope: "seat", role: seg.role });
      if (out.length >= maxN) return out;
    }
  }
  return out;
}

const DEFAULTS = {
  baseUrl: "http://127.0.0.1:8766",
  enablePrompt: true,
  promptOrder: 60,
  promptRecentCount: 8,
  promptMaxChars: 1600,
  recallTopK: 5,
  recallMinScore: 0.5,
  refreshSeconds: 90,
  autoExtract: true,
  autoExtractMaxPerTurn: 3,
  autoExtractMinChars: 12,
  flushThresholdRatio: 0.55,
  flushSoftMarginTokens: 4000,
  flushMinIntervalMin: 10,
  flushMinNewTokens: 6000,
  flushModel: "qwen3.8:27b-16k",
  cogUrl: "http://127.0.0.1:8768",
  flushBaseUrl: "http://127.0.0.1:8310/v1/chat/completions",
  indexCursorPath: "/home/cx/dptest/reports/mem0-index-cursor.json",
  recallStatsPath: "/home/cx/dptest/reports/mem0-recall-stats.jsonl",
  recallSharedTopK: 2,
  recallSharedMinChars: 700,
};

function apply(ctx, config) {
  // 兜底合并默认值：避免调用方少传字段时出现 `x >= undefined` 这种静默失效
  const cfg = { ...DEFAULTS, ...(config || {}) };
  /** sessionId → {ag, shared[], priv[], at} */
  const cache = new Map();

  /** 会话 → 最近一条用户消息（作为"联想查询"，不落库） */
  const lastUser = new Map();
  /** 会话 → 压缩摘要/助手上下文（短用户话如「继续」时拼进 query） */
  const qctx = new Map();

  function writeRecallStats(row) {
    try {
      appendFileSync(cfg.recallStatsPath, JSON.stringify(row) + "\n");
    } catch {}
  }

  async function recall(sessionId, presetAg) {
    const ag = await resolveAg(sessionId, presetAg || "");
    const hit = cache.get(sessionId);
    if (hit && Date.now() - hit.at < cfg.refreshSeconds * 1000) return hit;
    const entry = { ag, shared: [], priv: [], corrections: [], query: "", at: Date.now() };
    // 联想式召回：用"本轮用户消息"当查询；短指令拼上摘要/助手上下文（SC-09）
    let query = String(lastUser.get(sessionId) || "").trim();
    const ctxBits = String(qctx.get(sessionId) || "").trim();
    if (ctxBits && (query.length < 12 || /^(继续|接着|然后|好的|嗯|ok)$/i.test(query))) {
      query = `${ctxBits}
${query}`.trim();
    }
    entry.query = query.slice(0, 60);
    if (!query || !ag) {
      cache.set(sessionId, entry);
      writeRecallStats({ ts: new Date().toISOString(), ag, qlen: 0, shared: 0, priv: 0, empty: true, budget: cfg.promptMaxChars });
      return entry;
    }
    const seat = ag.split("-")[0];
    try {
      const r = await callApi(cfg.baseUrl, "/search",
        { query, scope: "all", user_id: ag, limit: Math.max(cfg.recallTopK || 5, 8) }, ag, 20000);
      const items = (r.results || []).filter((x) => Number(x.score || 0) >= (cfg.recallMinScore || 0.5));
      const md = (x) => x.metadata || {};
      entry.priv = items.filter((x) => {
        const uid = String(md(x).user_id || x.user_id || "");
        return uid === ag || uid === `seat:${seat}`;
      }).slice(0, cfg.recallTopK || 5);
      entry.shared = items.filter((x) => {
        const uid = String(md(x).user_id || x.user_id || "");
        return uid === "vcompany";
      }).slice(0, cfg.recallSharedTopK || 2);
      // 纪律类（总裁纠正过的话）最多 2 条，且必须与本轮相关
      const corr = await callApi(cfg.baseUrl,
        `/recent?uids=${encodeURIComponent([`seat:${seat}`, ag].filter(Boolean).join(","))}&include_tags=correction&include_unapproved=1&limit=8`, {}, ag, 15000);
      entry.corrections = (corr.items || [])
        .filter((x) => String(x.memory || "").length > 8)
        .slice(0, 2);
    } catch {}
    writeRecallStats({
      ts: new Date().toISOString(),
      ag,
      qlen: query.length,
      shared: entry.shared.length,
      priv: entry.priv.length,
      empty: !(entry.shared.length || entry.priv.length || entry.corrections.length),
      budget: cfg.promptMaxChars,
    });
    cache.set(sessionId, entry);
    return entry;
  }

  if (cfg.enablePrompt) {
    ctx.effect(
      () =>
        ctx.systemPrompt.section({
          name: "memory:mem0-recall",
          order: cfg.promptOrder,
          text: (context) => {
            const sid = sessionIdOf(context);
            if (!sid) return "";
            const hit = cache.get(sid);
            // 同步返回缓存；首次/过期时触发后台刷新，本轮先不阻塞
            if (!hit) {
              recall(sid, agFromPreset(context)).catch(() => {});
              return "";
            }
            return renderRecall(hit.shared, hit.priv, cfg.promptMaxChars, hit.corrections || [], cfg.recallSharedMinChars);
          },
        }),


      "memory-mem0.section()",
    );

      // —— 无需检索的"读写自己记忆"：恢复上下文 / 追加工作记录 ——
      ctx.tools.register(
        defineTool({
          name: "mem_list",
          description:
            "列出本席最近的记忆条目（共享 + 本席 + 本分身），不需要查询词。开工时先调这个恢复上下文。",
          parameters: {
            limit: { type: "integer", description: "返回条数，默认 15。" },
            ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" },
          },
          output: {
            schema: { type: "object", additionalProperties: true },
            render: (_a, v) => [{ type: "text", text: String(v.text || "") }],
          },
          isConcurrencySafe: () => true,
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const seat = ag.split("-")[0];
            const uids = ["vcompany", `seat:${seat}`, ag].join(",");
            const url = `${cfg.baseUrl.replace(/\/$/, "")}/recent?uids=${encodeURIComponent(uids)}&limit=${Number(args.limit) || 15}&exclude_tags=task,record`;
            const res = await fetch(url, { headers: { "x-ag-id": ag } });
            const r = JSON.parse(await res.text());
            const items = r.items || [];
            const lines = items.map((x) => `- [${String(x.created_at || "").slice(0, 16)}] ${String(x.memory || "").slice(0, 160)}`);
            return { text: `本席工作记忆（shared+seat+private，共 ${items.length} 条）：\n${lines.join("\n") || "（空）"}`, count: items.length };
          },
        }),
        "memory-mem0.memory_current()",
      );

      ctx.tools.register(
        defineTool({
          name: "mem_append",
          description: "追加一条工作记录（进度/决定/卡点）到本席记忆流。要新建独立条目请用 mem_create。",
          parameters: {
            text: { type: "string", required: true, description: "记录内容。" },
            kind: { type: "string", description: "state=当前状态（可覆盖）｜log=流水（只追加），默认 log。" },
            ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" },
          },
          output: {
            schema: { type: "object", additionalProperties: true },
            render: (_a, v) => [{ type: "text", text: String(v.text || "") }],
          },
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const kind = ["state", "log"].includes(String(args.kind || "").toLowerCase()) ? String(args.kind).toLowerCase() : "log";
            const r = await callApi(cfg.baseUrl, "/add",
              { text: String(args.text || ""), scope: "seat", tags: [kind], user_id: ag, metadata: { kind } }, ag);
            return { text: r.ok ? `已记录（${kind}）` : `写入失败: ${JSON.stringify(r).slice(0, 120)}` };
          },
        }),
        "memory-mem0.memory_append()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_read",
          description: "读文件内容（文本返回 text，二进制返回 base64），含版本号。",
          parameters: {
          key: { type: "string", description: "逻辑键（读最新版本）" },
          id: { type: "string", description: "文件 id" },
          ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
          },
          output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
          isConcurrencySafe: () => true,
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const q = args.key ? `key=${encodeURIComponent(String(args.key))}` : `id=${encodeURIComponent(String(args.id || ""))}`;
            const res = await fetch(`${cfg.baseUrl.replace(/\/$/, "")}/file/read?${q}`, { headers: { "x-ag-id": ag } });
            const r = JSON.parse(await res.text());
            if (r.text !== undefined) return { text: `v${r.version}｜${r.content_type}\n${r.text}` };
            return { text: `v${r.version}｜${r.content_type}｜base64 ${String(r.base64 || "").length} 字符`, base64: r.base64 };
          },
        }),
        "memory-mem0.file_read()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_write",
          description: "按 key 改写文件内容（原地编辑，自动版本+1）。可带 base_version 做乐观锁，版本不符会返回冲突。",
          parameters: {
          key: { type: "string", description: "逻辑键（文件身份）" },
          content: { type: "string", description: "新文本内容" },
          content_base64: { type: "string", description: "新内容（二进制）" },
          content_type: { type: "string", description: "MIME" },
          base_version: { type: "integer", description: "基于哪个版本改（冲突检测）" },
          ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
          },
          output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const body = { key: String(args.key || ""), base_version: args.base_version };
            if (args.content_base64) body.content_base64 = String(args.content_base64);
            else if (args.content !== undefined) body.content = String(args.content);
            if (args.content_type) body.content_type = String(args.content_type);
            const r = await callApi(cfg.baseUrl, "/file/write", body, ag, 180000);
            return { text: `已写：${r.key}｜v${r.version}` };
          },
        }),
        "memory-mem0.file_write()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_patch",
          description: "局部修改，不用整份重写：append 追加；old/new 替换子串；start_line/end_line 替换行区间。",
          parameters: {
          key: { type: "string", description: "逻辑键" },
          append: { type: "string", description: "在末尾追加的内容" },
          old: { type: "string", description: "要被替换的片段" },
          new: { type: "string", description: "替换成什么" },
          start_line: { type: "integer", description: "替换起始行（1-based）" },
          end_line: { type: "integer", description: "替换结束行（含）" },
          content: { type: "string", description: "替换进去的文本" },
          ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
          },
          output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const body = { key: String(args.key || "") };
            for (const k of ["append", "old", "new", "start_line", "end_line", "content"]) {
              if (args[k] !== undefined) body[k] = args[k];
            }
            const r = await callApi(cfg.baseUrl, "/file/patch", body, ag, 180000);
            return { text: `已改：${r.key}｜v${r.version}` };
          },
        }),
        "memory-mem0.file_patch()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_put",
          description: "存一个文件（文档/图片/压缩包任意类型）。按内容哈希去重，返回 id 与 hash；可给逻辑键（如 daily/2026-11-04、kb/xxx）便于日后按前缀列。",
          parameters: {
            path: { type: "string", description: "本地文件路径（与 content_base64 二选一）" },
            content_base64: { type: "string", description: "文件内容 base64（与 path 二选一）" },
            content_type: { type: "string", description: "MIME 类型；不给则按扩展名推断" },
            key: { type: "string", description: "逻辑键（前缀检索用）" },
            scope: { type: "string", description: "company | seat | self，默认 seat" },
            ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
          },
          output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const body = { scope: String(args.scope || "seat"), key: String(args.key || ""), metadata: {} };
            if (args.content_base64) body.content_base64 = String(args.content_base64);
            else if (args.path) body.path = String(args.path);
            else return { text: "需要 path 或 content_base64" };
            if (args.content_type) body.content_type = String(args.content_type);
            const r = await callApi(cfg.baseUrl, "/file/put", body, ag, 180000);
            const note = r.unchanged ? "｜未变化" : (r.supersedes ? `｜替换旧版本 v${(r.version || 1) - 1}` : "");
            return { text: `已存：${r.key || r.id}｜v${r.version}｜${r.size}B｜${r.content_type}${note}`, id: r.id };
          },
        }),
        "memory-mem0.file_put()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_get",
          description: "取回文件原始内容（base64 + MIME + 大小），按 id 或 hash。",
          parameters: {
            id: { type: "string", description: "文件 id" },
            hash: { type: "string", description: "内容哈希" },
        key: { type: "string", description: "逻辑键（取该键最新版本）" },
            ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
          },
          output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const r = await callApi(cfg.baseUrl, "/file/get", { id: String(args.id || ""), hash: String(args.hash || ""), key: String(args.key || "") }, ag, 180000);
            return { text: `id=${r.id}｜${r.key || ""}｜${r.size}B｜${r.content_type}｜${r.state}`, base64: r.base64 };
          },
        }),
        "memory-mem0.file_get()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_list",
          description: "列出已存文件（按逻辑键前缀，如 daily/、kb/）。不含已失效的。",
          parameters: {
            prefix: { type: "string", description: "逻辑键前缀" },
            scope: { type: "string", description: "company | seat | self" },
            limit: { type: "integer", description: "默认 30" },
            ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
          },
          output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
          isConcurrencySafe: () => true,
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const url = `${cfg.baseUrl.replace(/\/$/, "")}/file/list?limit=${Number(args.limit) || 30}`
              + (args.prefix ? `&prefix=${encodeURIComponent(String(args.prefix))}` : "")
              + (args.scope ? `&scope=${encodeURIComponent(String(args.scope))}` : "");
            const res = await fetch(url, { headers: { "x-ag-id": ag } });
            const r = JSON.parse(await res.text());
            const rows = (r.items || []).map((x) => `- ${x.key || x.id}｜${x.size}B｜${x.content_type}｜${String(x.created_at || "").slice(0, 16)}`);
            return { text: rows.length ? rows.join("\n") : "（空）", count: rows.length };
          },
        }),
        "memory-mem0.file_list()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_forget",
          description: "把一个文件标记为失效（软删，不物理删除；列表默认不显示，字节仍在）。",
          parameters: {
            id: { type: "string", description: "文件 id" },
            reason: { type: "string", description: "失效原因" },
            ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
          },
          output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            const r = await callApi(cfg.baseUrl, "/file/forget", { id: String(args.id || ""), reason: String(args.reason || "") }, ag);
            return { text: r.ok ? `已标记失效: ${r.id}` : `失败: ${JSON.stringify(r).slice(0, 120)}` };
          },
        }),
        "memory-mem0.file_forget()",
      );

      ctx.tools.register(
        defineTool({
          name: "file_ingest",
          description: "把文本切片入库（可检索、带来源与行号）。远程/跨平台用 content 直接送文本；path 仅当文件就在本机时可用。",
          parameters: {
            content: { type: "string", description: "文本内容（首次上传用）" },
            id: { type: "string", description: "已存文件 id（复用，不用再传内容）" },
            hash: { type: "string", description: "已存文件内容哈希（复用）" },
            name: { type: "string", description: "来源名（配合 content，如 notes/xxx.md）" },
            path: { type: "string", description: "本机文件路径（仅本机工具/脚本用）" },
            scope: { type: "string", description: "seat | company，默认 seat（同席位分身共享）" },
            ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" },
          },
          output: {
            schema: { type: "object", additionalProperties: true },
            render: (_a, v) => [{ type: "text", text: String(v.text || "") }],
          },
          async execute(args, exec) {
            const sid = sessionIdOf(exec);
            const ag = (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
            let body;
            if (args.id || args.hash) {
              body = { id: String(args.id || ""), hash: String(args.hash || ""), scope: String(args.scope || "seat") };
            } else if (args.content) {
              body = { content: String(args.content), name: String(args.name || "inline"), scope: String(args.scope || "seat") };
            } else if (args.path) {
              body = { path: String(args.path), scope: String(args.scope || "seat") };
            } else {
              return { text: "需要 content（首次）｜id/hash（复用已存）｜path（服务端本机）" };
            }
            const r = await callApi(cfg.cogUrl, "/ingest", body, ag, 180000);
            return { text: `已入库：${r.path}｜切片 ${r.chunks} 片｜写入 ${r.written} 条｜scope=${r.scope}`, chunks: r.chunks };
          },
        }),
        "memory-mem0.doc_ingest()",
      );

    // 预热 + 定时清理
    const timer = setInterval(() => {
      const now = Date.now();
      for (const [sid, v] of cache) if (now - v.at > 600000) cache.delete(sid);
    }, 300000);
    if (typeof timer.unref === "function") timer.unref();
  }

  // session/event 始终注册：召回 query 采集 + turn 索引与 autoExtract 解耦（SC-12 / TSK-DEL-20261160）
  /** sessionId → 本轮累积的 {role, text} 片段 */
  const buffers = new Map();
  let hourWindow = { at: 0, n: 0 };
  const turnIndexKeys = new Set();
  try {
    if (existsSync(cfg.indexCursorPath)) {
      for (const line of readFileSync(cfg.indexCursorPath, "utf8").split("\n")) {
        if (!line.trim()) continue;
        try {
          const row = JSON.parse(line);
          if (row?.key) turnIndexKeys.add(String(row.key));
        } catch {}
      }
    }
  } catch {}

  const push = (sid, role, text) => {
    if (!sid || !text) return;
    const arr = buffers.get(sid) || [];
    arr.push({ role, text: String(text).slice(0, 4000) });
    if (arr.length > 40) arr.splice(0, arr.length - 40);
    buffers.set(sid, arr);
  };

  /** turn/end → 用户消息 + assistant 摘要 → sha256 去重 → /add scope=seat fire-and-forget → 落游标 */
  function scheduleTurnIndex(sid, segs) {
    const users = segs.filter((x) => x.role === "user").map((x) => x.text).filter(Boolean);
    const assts = segs.filter((x) => x.role === "assistant").map((x) => x.text).filter(Boolean);
    if (!users.length && !assts.length) return;
    const userText = users.join("\n").replace(/\s+/g, " ").trim().slice(0, 1500);
    const asstText = assts.join("\n").replace(/\s+/g, " ").trim().slice(0, 800);
    const body = `【turn】${userText}${asstText ? `\n——\n${asstText}` : ""}`;
    if (body.length < 12) return;
    const key = createHash("sha256").update(`${sid}\n${body}`).digest("hex").slice(0, 32);
    if (turnIndexKeys.has(key)) return;
    turnIndexKeys.add(key);
    try {
      appendFileSync(cfg.indexCursorPath, JSON.stringify({ key, sid, ts: new Date().toISOString() }) + "\n");
    } catch {}
    (async () => {
      const ag = (await resolveAg(sid, "")) || "anonymous";
      try {
        await callApi(cfg.baseUrl, "/add", {
          text: body,
          scope: "seat",
          user_id: ag,
          tags: ["turn-index"],
          metadata: { session_id: sid, source: "turn-index", turn_key: key },
        }, ag, 15000);
      } catch {}
    })().catch(() => {});
  }

  ctx.on("session/event", (session, event) => {
    try {
      const sid = sessionIdOf({ agent: { session } });
      const type = event?.type;
      if (type === "compaction/summary") {
        const summary = event?.data?.summary || event?.data?.content || [];
        const text = (Array.isArray(summary) ? summary : [])
          .filter((c) => c && c.type === "text")
          .map((c) => c.text || "")
          .join(" ") || String(event?.data?.text || "");
        if (text) qctx.set(sid, String(text).slice(0, 800));
        return;
      }
      if (type === "user/message" || type === "assistant/message") {
        const content = event?.data?.message?.content || event?.data?.content || [];
        const text = (Array.isArray(content) ? content : [])
          .filter((c) => c && c.type === "text")
          .map((c) => c.text || "")
          .join(" ");
        const role = type === "user/message" ? "user" : "assistant";
        const srcKind = String(event?.data?.source?.kind || "");
        // 只收"总裁本人"的消息：排除 system-reminder、运行时上下文、会话间投递（session_send）、
        // 压缩摘要（checkpoint）——实测这些都被误当成了"总裁纠错"并长期注入。
        const NOT_PRESIDENT = /^(<system-reminder>|Current runtime context|This is an automatically generated checkpoint|【会话间消息|【设计派单|【修正意见|【小脑】)/;
        if (role === "user" && (NOT_PRESIDENT.test(text) || (srcKind && srcKind !== "user"))) return;
        push(sid, role, text);
        if (role === "user") lastUser.set(sid, text.slice(0, 400));
        if (role === "assistant" && text) {
          const prev = String(qctx.get(sid) || "");
          qctx.set(sid, `${prev}\n${text}`.trim().slice(-800));
        }
        return;
      }
      if (type !== "turn/end") return;
      const segs = buffers.get(sid) || [];
      buffers.delete(sid);
      if (!segs.length) return;

      // T1：活会话 turn 增量索引（与 autoExtract 解耦；同步段 ≤50ms）
      scheduleTurnIndex(sid, segs);

      if (!cfg.autoExtract) return;

      // —— 上下文门限（学 OpenClaw pre-compaction flush）：达到才做语义抽取 ——
      let flush = false;
      let dbg = "no-projections";
      try {
        const svc = ctx.sessionProjections;
        const cp = svc?.stateOf?.(session, "contextPressure");
        if (cp && cp.contextWindow) {
          const used = cp.pressureTokens || cp.sampledSurfaceTokens || cp.surfaceTokens || 0;
          const ratio = used / cp.contextWindow;
          const remaining = cp.contextWindow - used;
          flush = ratio >= cfg.flushThresholdRatio || remaining <= cfg.flushSoftMarginTokens;
          dbg = `ratio=${ratio.toFixed(3)} used=${used} win=${cp.contextWindow} flush=${flush}`;
        } else {
          dbg = `cp=${cp === undefined ? "undefined" : JSON.stringify(cp).slice(0, 120)} svc=${svc === undefined ? "undefined" : "ok"}`;
        }
      } catch (e) { dbg = "read-failed: " + String(e).slice(0, 80); }
      const state = buffers.get(sid + ":flush") || { ts: 0, tokens: 0 };
      const usedNow = (() => {
        try {
          const cp = ctx.sessionProjections?.stateOf?.(session, "contextPressure");
          return (cp && (cp.pressureTokens || cp.surfaceTokens)) || 0;
        } catch { return 0; }
      })();
      const newTokens = usedNow > state.tokens ? usedNow - state.tokens : usedNow;
      const canFlush = Boolean(
        flush && cfg.flushModel &&
        newTokens >= cfg.flushMinNewTokens &&
        Date.now() - state.ts > cfg.flushMinIntervalMin * 60000
      );
      try {
        appendFileSync("/home/cx/dptest/reports/mem0-flush.log",
          `${new Date().toISOString()} sid=${sid} ${dbg} newTokens=${newTokens} canFlush=${canFlush} segs=${segs.length}\n`);
      } catch {}
      if (canFlush) {
        buffers.set(sid + ":flush", { ts: Date.now(), tokens: usedNow });
        const corpus = segs.map((x) => `${x.role === "user" ? "总裁" : "本席"}：${x.text}`).join("\n");
        (async () => {
          const ag = (await resolveAg(sid)) || "anonymous";
          const items = await llmExtract(cfg.flushBaseUrl, cfg.flushModel, corpus, ag);
          for (const it of items.slice(0, 8)) {
            const t = String(it?.fact || "").trim();
            if (t.length < 8) continue;
            try {
              await callApi(cfg.baseUrl, "/add",
                { text: t, scope: "private", user_id: ag, tags: ["semantic", ...(it.tags || [])].slice(0, 6),
                  metadata: { source: "session", session_id: sid } }, ag, 15000);
            } catch {}
          }
          cache.delete(sid);
        })().catch(() => {});
      }

      // —— 总裁纠错：落席位层，跨分身共享（SC-13）——
      const corrections = segs.filter((x) => x.role === "user" && x.text.length >= 8 && CORRECTION_RE.test(x.text));
      if (corrections.length) {
        (async () => {
          const ag0 = (await resolveAg(sid)) || "anonymous";
          for (const c of corrections.slice(0, 2)) {
            const fact = `【总裁纠错】${c.text.replace(/\s+/g, " ").slice(0, 180)}`;
            try {
              await callApi(cfg.baseUrl, "/add",
                { text: fact, scope: "seat", user_id: ag0, pinned: true, tags: ["correction", "pinned"],
                  metadata: { source: "session", session_id: sid } }, ag0, 15000);
            } catch {}
          }
          cache.delete(sid);
        })().catch(() => {});
      }

      const facts = extractFacts(segs, cfg.autoExtractMaxPerTurn, cfg.autoExtractMinChars);
      if (!facts.length) return;
      const now = Date.now();
      if (now - hourWindow.at > 3600_000) hourWindow = { at: now, n: 0 };
      if (hourWindow.n >= 40) return;   // 每小时最多 40 条，防刷
      hourWindow.n += facts.length;
      (async () => {
        const ag = (await resolveAg(sid)) || "anonymous";
        for (const f of facts) {
          try {
            await callApi(cfg.baseUrl, "/add", {
              text: f.text, scope: f.scope, user_id: ag, tags: ["auto", f.role],
              metadata: { source: "session", session_id: sid },
            }, ag, 15000);
          } catch {
            /* 后端不可用时静默丢弃，不影响会话 */
          }
        }
        cache.delete(sid);
      })().catch(() => {});
    } catch {
      /* 事件解析异常绝不影响会话 */
    }
  });

  ctx.tools.register(
    defineTool({
      name: "mem_get",
      description: "按 id 取一条记忆的完整内容与元数据（search 只回摘要时用）。",
      parameters: {
        id: { type: "string", description: "记忆 id" },
        ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
      },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
      isConcurrencySafe: () => true,
      async execute(args, exec) {
        const sid = sessionIdOf(exec);
        const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
        const r = await callApi(cfg.baseUrl, "/mem/get", { id: String(args.id || "") }, ag);
        return { text: `${r.memory}\n---\nuser_id=${r.user_id}｜updated_at=${r.updated_at}` };
      },
    }),
    "memory-mem0.mem_get()",
  );

  ctx.tools.register(
    defineTool({
      name: "mem_update",
      description: "按 id 修改一条记忆的内容（旧值进变更历史）。只改这一条，不是新建。",
      parameters: {
        id: { type: "string", description: "记忆 id" },
        text: { type: "string", description: "新的内容" },
        metadata: { type: "object", additionalProperties: true, description: "要合并的元数据（可选）" },
        ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" }
      },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: String(v.text || "") }] },
      async execute(args, exec) {
        const sid = sessionIdOf(exec);
        const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
        const body = { id: String(args.id || "") };
        if (args.text !== undefined) body.text = String(args.text);
        if (args.metadata) body.metadata = args.metadata;
        const r = await callApi(cfg.baseUrl, "/mem/update", body, ag, 120000);
        return { text: r.ok ? `已更新 ${r.id}` : `失败: ${JSON.stringify(r).slice(0, 120)}` };
      },
    }),
    "memory-mem0.mem_update()",
  );

  ctx.tools.register(
    defineTool({
      name: "mem_create",
      description:
        "新建一条记忆（一句自包含的事实/结论，跨会话可召回）。适合：总裁决定/规则、项目约定、踩过的坑；不要写临时进度。scope=shared 全公司｜seat 同席位分身共享（默认）｜private 仅本分身。",
      parameters: {
        text: { type: "string", required: true, description: "自包含的一句话事实，独立看懂，不超过 500 字。" },
        scope: { type: "string", description: "shared | seat | private，默认 seat。" },
        tags: { type: "array", items: { type: "string" }, description: "可选标签，如 [\"ruling\",\"smartag\"]。" },
        pinned: { type: "boolean", description: "置顶（总裁纠正类用）。" },
        ag_id: { type: "string", description: "身份覆盖（默认取本会话映射的席位/分身 id）。" },
      },
      output: {
        schema: { type: "object", additionalProperties: true },
        render: (_a, v) => [{ type: "text", text: String(v.ok ? `已写入（${v.scope}）` : v.error || "写入失败") }],
      },
      isConcurrencySafe: () => true,
      async execute(args, exec) {
        const sid = sessionIdOf(exec);
        const ag = String(args.ag_id || "") || (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
        const raw = String(args.scope || "seat").toLowerCase();
        const scope = ["shared", "seat", "private"].includes(raw) ? raw : "seat";
        const payload = { text: String(args.text || "").trim(), scope, tags: args.tags || [], pinned: Boolean(args.pinned) };
        if (scope !== "shared") payload.user_id = ag;
        const r = await callApi(cfg.baseUrl, "/add", payload, ag, 30000);
        cache.delete(sid);
        return { ok: true, scope, ag, id: r?.result?.results?.[0]?.id || null };
      },
    }),
  );

  ctx.tools.register(
    defineTool({
      name: "mem_search",
      description:
        "搜索记忆与文件索引（混合检索：关键词 + 语义）。scope=all=共享+本席+本分身；evidence=true 返回来源文件与行号。",
      parameters: {
        query: { type: "string", required: true, description: "检索词或问题。" },
        scope: { type: "string", description: "shared | seat | private | all，默认 all。" },
        limit: { type: "integer", description: "返回条数，默认 5，最大 20。" },
        evidence: { type: "boolean", description: "true 时返回来源文件与行号（可回原文核对）。" },
        ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" },
      },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: JSON.stringify(v, null, 1) }] },
      isConcurrencySafe: () => true,
      async execute(args, exec) {
        const sid = sessionIdOf(exec);
        const ag = (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
        const scope = ["shared", "private", "all"].includes(String(args.scope || "all").toLowerCase())
          ? String(args.scope || "all").toLowerCase()
          : "all";
        if (args.evidence) {
          const r = await callApi(cfg.cogUrl, "/recall",
            { query: String(args.query || ""), k: Math.min(Math.max(Number(args.limit) || 5, 1), 20) }, ag, 90000);
          const rows = (r.results || []).map((x) => {
            const pv = x.provenance || {};
            const ref = pv.path ? `${pv.path}:${pv.start_line}-${pv.end_line}` : "无来源";
            return `- ${String(x.text || "").slice(0, 200)}  〔${ref}〕`;
          });
          return { scope: "evidence", ag, text: rows.length ? rows.join("\n") : "（未命中）", results: [] };
        }
        const payload = { query: String(args.query || ""), scope, limit: Math.min(Math.max(Number(args.limit) || 5, 1), 20) };
        if (scope !== "shared") payload.user_id = ag;
        const r = await callApi(cfg.baseUrl, "/search", payload, ag);
        return { scope, ag, results: (r.results || []).map((x) => ({ memory: x.memory, score: x.score })) };
      },
    }),
  );

  ctx.tools.register(
    defineTool({
      name: "mem_forget",
      description: "按 id 删除一条记忆（记错/过期时用）。id 来自 mem_create 或 mem_search 的结果。",
      parameters: {
        id: { type: "string", required: true, description: "记忆 id" },
        reason: { type: "string", description: "失效原因。" },
        ag_id: { type: "string", description: "身份覆盖（默认取本会话映射）。" },
      },
      output: { schema: { type: "object", additionalProperties: true }, render: (_a, v) => [{ type: "text", text: JSON.stringify(v) }] },
      isConcurrencySafe: () => true,
      async execute(args, exec) {
        const sid = sessionIdOf(exec);
        const ag = (await resolveAg(sid, agFromPreset(exec))) || "anonymous";
        await callApi(cfg.baseUrl, "/forget", { id: String(args.id || "") }, ag);
        cache.delete(sid);
        return { ok: true, id: args.id };
      },
    }),
  );
}

export { Config, apply, inject };
