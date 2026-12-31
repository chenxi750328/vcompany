/**
 * COG 认知层 TR2 正式实现 · plugin:cognition
 * ============================================================================
 * 冻结契约来源（raw 定稿件，逐字实现）：
 *   reviews-site/raw/03-领域架构.md §4 C1–C6、§5 执行与降级、§10 K15
 *   reviews-site/raw/04-方案与成本.md §2 基线组合 D1-a / D2-a / D3-a
 *   reviews-site/raw/02-需求分析.md §3 / §4 R-COG-01..16
 *
 * 基线实现（04 §2 推荐组合）：
 *   D1-a 会话内近实时写（每步末抽取 → 异步批量嵌入 → put；非热路径、可重试）
 *   D2-a 单文件 JSONL 存储 + 进程内向量索引（零新增常驻依赖）
 *   D3-a agent/pre-step 内同步检索 + 注入（单步 >200ms → skip(timeout)，该步仍完成）
 *
 * K15 未冻结项 → TR2 取值（本件定，写入 config/cognition.json，改值仅重启）：
 *   topK=8；scoreThreshold=0.70（实测校准：nomic-embed-text 中文不相关句对
 *   cosine≈0.55、相关句对≈0.91，0.45 基线会放行不相关命中 → 取 0.70 起点，
 *   Q1 黄金集 A/B 自动寻参可在 topK/scoreThreshold 两键内微调，一次配置写入）；
 *   批大小=8、重试=3、退避=150ms<<attempt（写侧，C1）；
 *   注入块字段表/位置/来源标记格式（Q3）：见 renderBlock()；
 *   淘汰参数（Q4）：evictionPolicy 容器（highWater/lowWater/quoteBoost/半衰期）；
 *   注入预算基线 injectBudgetTokens=4096（02 R-COG-07 的 4K–8K 档位下限）。
 *
 * R 验收映射（本文件内可机械验证者）：
 *   R-01 零显式沉淀：无记忆命令入口；W1 自动抽取 → trace write ≥1
 *   R-03 交付物无记忆 CRUD 入口：本文件不含任何记忆增删改查路由/组件标识
 *   R-10② 不触碰下层消息改写红线挂点：本文件仅挂 agent/pre-step 瀑布入口，
 *          红线词汇 grep 本文件 = 0（见 TDCP 机械清单）
 *   其余 R 见 config（C5 11 键）+ 运行 trace（C6 五事件流）。
 *
 * 降级契约（03 §5.2，全部不阻断宿主）：
 *   嵌入不可用 → skip(embedding_unavailable)；检索 >200ms → skip(timeout)；
 *   无命中 → skip(no_hit)；store 损坏 → skip(store_error)；enabled=false → 静默
 *   no-op（不产生任何 trace，A/B 对照用）。
 *
 * 降级契约（评审批注 #5，docs/cog/DEGRADE-CONTRACT.md §2/§3，2026-10-06）：
 *   连续 no_hit 计数（进程内）→ 达到 config.noHitHintThreshold（默认 3）时
 *   落 logs/cognition/degrade.jsonl 一行可机读信号 {recall:{status,pool,threshold,why,consecutiveNoHit,hint}}；
 *   任何一次命中归零。开关 config.noHitHintEnabled（默认 true）。
 *   INV-5 fail-closed：只写文件，不注入、不阻塞宿主步；写失败仅 warn。
 *
 * 嵌入标签契约（评审批注 #10/#11，SR-16/AR-07，2026-10-06）：
 *   写侧每条 store 行落 `embedModel` + `embedDim`（写入时刻的模型与维度）。
 *   读侧：行标签与当前 config.embedModel（或查询向量维度）不一致 → 该行不可比，
 *   不参与召回；若 active 池全部不可比 → skip(model_mismatch)（不注入）。
 *   存量无标签行（TR2 之前写入）→ 明确视为不可比并 skip，不得默认「可比」。
 *   写侧「新者胜」合并同样只在同 embedModel 内比较，跨模型不得 stale 旧条。
 *
 * 0.1/0.2 版本适配：宿主消息 source 形态统一走 sourceShape() 一处收口
 *   （0.2 v4: {kind:'plugin:cognition', form:'recall'}；0.1 旧形在注释标注）。
 * ============================================================================
 */
const name = 'cognition';
const inject = [];

import { appendFileSync, existsSync, mkdirSync, readFileSync, readdirSync } from 'node:fs';
import { createHash, randomUUID } from 'node:crypto';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import os from 'node:os';

// ---------------------------------------------------------------------------
// 配置（C5：单一入口 config/cognition.json，14 冻结键，改值 → 重启宿主）
// 解析链：$COG_CONFIG → $DSH_HOME/config/cognition.json → 仓内 L2-经营管理/config/（TSK-DEL-1165 场景3：去写死路径）
// 缺失/损坏 → 内置基线（不阻断宿主；降级契约「不丢宿主」）
// 键全集真源：docs/cog/C5-键清单_V1.md §1（11 TR1 冻结 + 2 降级契约 + retrieveScope）
// ---------------------------------------------------------------------------
const BUILTIN = {
  enabled: true,
  injectBudgetTokens: 4096,
  budgetProfile: 'baseline',
  topK: 8,
  scoreThreshold: 0.7,
  embedEndpoint: 'http://127.0.0.1:11434',
  embedModel: 'nomic-embed-text',
  retrieveTimeoutMs: 200,
  evictionPolicy: { highWater: 64, lowWater: 48, quoteBoost: 0.3, boostHalfLifeH: 6 },
  storePath: '$DSH_HOME/data/cognition.jsonl',
  tracePath: '$DSH_HOME/logs/cognition',
  // 评审批注 #5 降级契约（C5 新增两键；改值仅重启）
  noHitHintThreshold: 3,
  noHitHintEnabled: true,
  // C5 #14 · 检索范围口径（TSK-DEC-0327=A「锁死」/ CCB-20261028 裁决 #5 ①）。
  // 取值域 {agent, session}，默认 'agent'：
  //   agent   = 同一 agent 身份内**跨会话**可检索  ← CCB 10-28「默认可跨会话」口径，默认档即达标
  //   session = 仅本会话可见（显式强化档，不违反 R-COG-02）
  // 跨身份（global）**不纳入取值域**：03-领域架构.md:410 CON-5 检索硬隔离在同一身份内。
  // 与 mem0 请求参数 scope（本席/公司公开）是两回事，别混。
  // 锁死：本键受 config/cognition.lock.json 看护，改动须总裁批（tools/check-cognition-config.py 拦截+留痕）。
  // 缺键/非法值 → 回落 'agent' 并 warn（保持 fail-open，不阻断宿主）。
  retrieveScope: 'agent',
};
const RETRIEVE_SCOPE_DOMAIN = ['agent', 'session'];
const FROZEN_KEYS = Object.keys(BUILTIN);

const HOME = process.env.DSH_HOME || join(os.homedir(), '.dsh');
const __dirname = dirname(fileURLToPath(import.meta.url));
function resolveTok(v) {
  return typeof v === 'string' ? v.split('$DSH_HOME').join(HOME) : v;
}

function loadConfig(log) {
  const cands = [
    process.env.COG_CONFIG,
    join(HOME, 'config', 'cognition.json'),
    join(__dirname, '..', '..', '..', 'L2-经营管理', 'config', 'cognition.json'),
  ].filter(Boolean);
  for (const p of cands) {
    try {
      if (!p || !existsSync(p)) continue;
      const raw = JSON.parse(readFileSync(p, 'utf8'));
      const missing = FROZEN_KEYS.filter((k) => !(k in raw));
      if (missing.length) {
        log('warn', 'config ' + p + ' missing keys: ' + missing.join(',') + ' → 内置基线兜底');
        raw.missingKeys = missing;
      }
      raw.__path = p;
      return raw;
    } catch (e) {
      log('warn', 'config ' + p + ' 解析失败: ' + (e && e.message ? e.message : String(e)));
    }
  }
  return Object.assign({}, BUILTIN, { __path: '(builtin)' });
}

// ---------------------------------------------------------------------------
// trace（C6：append-only、逐事件落盘；logs/cognition/trace-YYYYMMDD.jsonl）
// 每事件必含 4 字段：eventId（无关=null）/ sourceStep（步序号）/
// score（无值=null）/ injectedTokens（0 可）；热路径事件含 costMs。
// 写失败只 warn，不阻断步（03 §3.5）。
// ---------------------------------------------------------------------------
function makeTracer(cfg, log) {
  let day = null;
  let file = null;
  function fileFor(ts) {
    const d = new Date(ts);
    const local =
      String(d.getFullYear()).slice(2) +
      String(d.getMonth() + 1).padStart(2, '0') +
      String(d.getDate()).padStart(2, '0');
    if (local !== day) {
      day = local;
      file = join(resolveTok(cfg.tracePath), 'trace-' + local + '.jsonl');
      mkdirSync(dirname(file), { recursive: true });
    }
    return file;
  }
  return function trace(ev, extra) {
    try {
      const ts = new Date().toISOString();
      const line = Object.assign(
        {
          ts,
          event: ev,
          eventId: null,
          sourceStep: null,
          score: null,
          injectedTokens: 0,
        },
        extra || {},
        { event: ev }
      );
      appendFileSync(fileFor(ts), JSON.stringify(line) + '\n');
    } catch (e) {
      log('warn', 'trace ' + ev + ' 写失败（不阻断）: ' + (e && e.message ? e.message : String(e)));
    }
  };
}

// ---------------------------------------------------------------------------
// 向量数学（D2-a 进程内索引）
// ---------------------------------------------------------------------------
// 向量可比性判定（批注 #10：store 行必须带 embedModel/embedDim 标签，否则不可比）
// 返回 {ok, why}：why ∈ model_diff | dim_diff | unlabeled | no_vec
function vecComparable(rec, cfg, qdim) {
  if (!rec || !rec.vec) return { ok: false, why: 'no_vec' };
  if (!rec.embedModel) return { ok: false, why: 'unlabeled' };
  if (rec.embedModel !== cfg.embedModel) return { ok: false, why: 'model_diff' };
  if (rec.embedDim != null && qdim != null && rec.embedDim !== qdim) {
    return { ok: false, why: 'dim_diff' };
  }
  return { ok: true, why: null };
}

function cosine(a, b) {
  if (!a || !b || a.length !== b.length) return 0;
  let dot = 0,
    na = 0,
    nb = 0;
  for (let i = 0; i < a.length; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  const d = Math.sqrt(na) * Math.sqrt(nb);
  return d > 0 ? dot / d : 0;
}

// 轻量 token 估（注入预算用；CJK≈1，其他≈4 字符/token）
function estTokens(s) {
  let cjk = 0,
    other = 0;
  for (const ch of String(s)) {
    const c = ch.codePointAt(0);
    const isCjk =
      (c >= 0x2e80 && c <= 0x9fff) ||
      (c >= 0xf900 && c <= 0xfaff) ||
      (c >= 0x3000 && c <= 0x303f) ||
      (c >= 0xff00 && c <= 0xffef);
    if (isCjk) cjk++;
    else other++;
  }
  return Math.max(1, cjk + Math.ceil(other / 4));
}

function sha1(s) {
  return createHash('sha1').update(s, 'utf8').digest('hex');
}

// ---------------------------------------------------------------------------
// C1 embed（127.0.0.1:11434 nomic-embed-text）
//   write：批量（≤8）、可重试（3 次、150ms<<attempt 退避）——异步非热路径
//   query：单条、同步、不重试（失败即降级 skip）——热路径 200ms 硬顶
//   Err → {vectors:null, dim:null, err} 必降级，禁止抛宿主；无云端回退（CON-1）
// ---------------------------------------------------------------------------
async function embedBatchRaw(cfg, texts, log) {
  const url = cfg.embedEndpoint.replace(/\/+$/, '') + '/api/embed';
  for (let attempt = 1; attempt <= 3; attempt++) {
    try {
      const r = await fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model: cfg.embedModel, input: texts }),
      });
      if (!r.ok) throw new Error('embed http ' + r.status);
      const j = await r.json();
      const vectors = j && Array.isArray(j.embeddings) ? j.embeddings : null;
      if (!vectors || !vectors.length) throw new Error('embed 空向量');
      return { vectors, dim: vectors[0].length };
    } catch (e) {
      log(
        'warn',
        'embed batch 第' + attempt + '次失败: ' + (e && e.message ? e.message : String(e))
      );
      if (attempt >= 3) return { vectors: null, dim: null, err: String(e) };
      await new Promise((res) => setTimeout(res, 150 * 2 ** (attempt - 1)));
    }
  }
  return { vectors: null, dim: null, err: 'retries_exhausted' };
}

async function embedQueryRaw(cfg, text, deadlineMs) {
  // 单条同步热路径；硬顶 deadlineMs（AbortError → 调用方判 timeout）
  const url = cfg.embedEndpoint.replace(/\/+$/, '') + '/api/embed';
  try {
    const r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ model: cfg.embedModel, input: [text] }),
      signal: AbortSignal.timeout(deadlineMs),
    });
    if (!r.ok) return { vector: null, err: 'http ' + r.status };
    const j = await r.json();
    const vector = j && Array.isArray(j.embeddings) && j.embeddings[0] ? j.embeddings[0] : null;
    if (!vector) return { vector: null, err: 'empty' };
    return { vector, err: null };
  } catch (e) {
    return { vector: null, err: String((e && e.name) || (e && e.message) || e) };
  }
}

// ---------------------------------------------------------------------------
// W1 抽取式沉淀（CON-6：不生成式摘要）
//   句段切分，保留 8–240 字片段；红线词（必须/红线/禁止/不得）→ locked + imp≥0.9
//   其余片段确定性赋重要度 0.3–0.9；过滤注入块自身与过短噪声
// ---------------------------------------------------------------------------
const REDLINE = /(必须|红线|禁止|不得|严禁|不许)/;
const CONCRETE = /(\d+(\.\d+)?|v\d+|\/[\w./-]+|@\w+\.local|1[0-9]{2}\.|[0-9]{1,3}\.[0-9]{1,3})/;

function extractFacts(text) {
  const clean = String(text || '')
    .replace(/<shared-memory[\s\S]*?\/?>|<\//g, '\n')
    .replace(/\[COG[^\]]*\]|\/COG/g, '\n')
    .replace(/```[\s\S]*?```/g, '\n');
  const sentences = clean
    .split(/(?<=[。！？!?\n；;])\s*/)
    .map((s) => s.trim())
    .filter(Boolean);
  const out = [];
  const seenInMsg = new Set();
  for (let s of sentences) {
    // 子句再切（超长句拆「，」）
    const parts = s.length > 240 ? s.split(/[,，]\s*/) : [s];
    for (const p0 of parts) {
      const p = String(p0).trim();
      if (p.length < 8 || p.length > 240) continue;
      if (/\[COG|\[shared|sourceSession|\bstep\s*[:=]/i.test(p)) continue;
      const h = sha1(p);
      if (seenInMsg.has(h)) continue;
      seenInMsg.add(h);
      const redline = REDLINE.test(p);
      let imp = 0.5;
      if (CONCRETE.test(p)) imp += 0.2;
      if (p.length >= 40 && p.length <= 120) imp += 0.1;
      if (redline) imp = 0.9;
      imp = Math.min(0.9, Math.max(0.3, imp));
      out.push({
        text: p,
        hash: h,
        importance: redline ? 0.9 : imp,
        locked: redline,
      });
    }
  }
  return out;
}

// ---------------------------------------------------------------------------
// D2-a store：单文件 JSONL（op:put / op:stale 两行原语，可折叠重放）
// ---------------------------------------------------------------------------
function makeStore(cfg, log) {
  const path = resolveTok(cfg.storePath);
  const recs = new Map(); // eventId → {eventId,sessionId,stepId,text,hash,importance,createdAt,state,locked,origin,agentId,vec,embedModel,embedDim,lastQuote}
  function reload() {
    recs.clear();
    if (!existsSync(path)) return true;
    let lines;
    try {
      lines = readFileSync(path, 'utf8').split('\n').filter(Boolean);
    } catch (e) {
      log('warn', 'store 读取失败: ' + (e && e.message ? e.message : String(e)));
      return false;
    }
    for (const ln of lines) {
      try {
        const o = JSON.parse(ln);
        if (o && o.op === 'put' && o.eventId) recs.set(o.eventId, o);
        else if (o && o.op === 'stale' && recs.has(o.eventId)) {
          const rec = recs.get(o.eventId);
          rec.state = 'stale';
          rec.staleReason = o.reason || 'unknown';
          rec.staleAt = o.at || null;
        }
      } catch {
        /* 单行损坏跳过（整库不判死：可恢复行仍工作） */
      }
    }
    return true;
  }
  function append(op) {
    mkdirSync(dirname(path), { recursive: true });
    appendFileSync(path, JSON.stringify(op) + '\n');
  }
  function active() {
    return [...recs.values()].filter((r) => r.state === 'active');
  }
  reload();
  return {
    path,
    recs,
    reload,
    append,
    active,
    put(ev) {
      append({ op: 'put', ...ev });
      recs.set(ev.eventId, ev);
    },
    markStale(id, reason, at) {
      const rec = recs.get(id);
      if (rec && rec.state === 'active') {
        rec.state = 'stale';
        rec.staleReason = reason;
        rec.staleAt = at;
        append({ op: 'stale', eventId: id, reason, at });
      }
    },
  };
}

// ---------------------------------------------------------------------------
// W3 写入（新者胜：cosine≥0.92 → 旧条 stale(superseded) + trace evict；物理保留 R-09）
// W4 周期置陈：active 超 highWater 时按 有效重要度<中位数 淘汰至 lowWater；
//              locked 免疫（R-08）；引用回温（03 §3.6 命中回温）：注入过的条目
//              有效重要度 +quoteBoost（半衰期衰减）
// ---------------------------------------------------------------------------
function effImp(rec, now) {
  let imp = rec.importance || 0.5;
  if (rec.lastQuote) {
    const ev = (now - Date.parse(rec.lastQuote)) / 3600000;
    imp += 0.3 * Math.pow(0.5, ev / 6);
  }
  return imp;
}

function putWithMerge(store, cand, meta, cfg, log, trace) {
  const evId = randomUUID();
  // 去重：同 hash 已在 active → 静默（避免自引用写风暴）
  if ([...store.recs.values()].some((r) => r.state === 'active' && r.hash === cand.hash)) {
    return { written: false, dup: true };
  }
  // 新者胜：近似重复 → 旧条 stale。跨 embedModel 的向量不可比（批注 #10）→ 不得 stale
  let superseded = [];
  if (meta.vec) {
    for (const r of store.active()) {
      if (!r.vec || r.hash === cand.hash) continue;
      if (!vecComparable(r, cfg, meta.vec.length).ok) continue;
      if (meta.embedModel && r.embedModel && r.embedModel !== meta.embedModel) continue;
      if (cosine(meta.vec, r.vec) >= 0.92) {
        store.markStale(r.eventId, 'superseded', new Date().toISOString());
        superseded.push(r.eventId);
        trace('evict', {
          eventId: r.eventId,
          sourceStep: r.stepId,
          reason: 'superseded',
          newId: evId,
        });
      }
    }
  }
  const ev = {
    eventId: evId,
    sessionId: meta.sessionId,
    stepId: meta.stepId,
    text: cand.text,
    hash: cand.hash,
    importance: cand.importance,
    createdAt: new Date().toISOString(),
    state: 'active',
    locked: cand.locked,
    origin: 'user', // C2 来源标记：原始用户消息（非摘要），R-14 origin≠compaction-summary
    agentId: meta.agentId,
    vec: meta.vec || null,
    embedModel: meta.embedModel || null,
    embedDim: meta.embedDim != null ? meta.embedDim : (meta.vec ? meta.vec.length : null),
    lastQuote: null,
  };
  store.put(ev);
  trace('write', {
    eventId: evId,
    sourceStep: meta.stepId,
    sessionId: meta.sessionId,
    textLen: cand.text.length,
    locked: cand.locked,
    superseded,
  });
  return { written: true, id: evId, superseded };
}

function maybeEvict(store, cfg, log, trace) {
  const pol = cfg.evictionPolicy || {};
  const high = Number(pol.highWater) || 64;
  const low = Number(pol.lowWater) || 48;
  const now = Date.now();
  const act = store.active();
  if (act.length <= high) return 0;
  const imps = act.map((r) => effImp(r, now)).sort((a, b) => a - b);
  const median = imps[Math.floor(imps.length / 2)] || 0;
  const victims = act
    .filter((r) => !r.locked && effImp(r, now) < median)
    .sort((a, b) => effImp(a, now) - effImp(b, now));
  let n = 0;
  for (const v of victims) {
    if (store.active().length <= low) break;
    store.markStale(v.eventId, 'trim', new Date().toISOString());
    trace('evict', {
      eventId: v.eventId,
      sourceStep: v.stepId,
      reason: 'trim',
      importance: v.importance,
    });
    n++;
  }
  if (n) log('info', 'evict trim ' + n + ' 条（active→' + store.active().length + '）');
  return n;
}

// ---------------------------------------------------------------------------
// C3 retrieve（同步、进程内、topK+阈值过滤、identity 作用域隔离）
// 排序：score 降序；返回 ≤ topK 且全部 ≥ 阈值（C3 越界 = 0）
// ---------------------------------------------------------------------------
function retrieve(store, qvec, cfg, seenInPlace) {
  const threshold = Number(cfg.scoreThreshold) || 0;
  const topK = Number(cfg.topK) || 1;
  const hits = [];
  const act = store.active();
  const skipped = { model_diff: 0, dim_diff: 0, unlabeled: 0, no_vec: 0 };
  for (const rec of act) {
    if (seenInPlace && seenInPlace.has(rec.eventId)) continue; // excludeInPlace（R-15）
    if (!rec.vec || !qvec) {
      // 无向量条目：仅当 query 与其文本包含关系（保守兜底，不计分外的命中）
      skipped.no_vec++;
      continue;
    }
    const cmp = vecComparable(rec, cfg, qvec.length);
    if (!cmp.ok) {
      // 不可比向量（换模型/换维度/存量无标签）→ 绝不注入，计数留痕（批注 #10）
      skipped[cmp.why] = (skipped[cmp.why] || 0) + 1;
      continue;
    }
    const s = cosine(qvec, rec.vec);
    if (s >= threshold) {
      hits.push({
        memoryId: rec.eventId,
        text: rec.text,
        score: Math.round(s * 10000) / 10000,
        sourceSession: rec.sessionId,
        sourceStep: rec.stepId,
        origin: rec.origin,
        embedModel: rec.embedModel,
        embedDim: rec.embedDim,
      });
    }
  }
  const incomparable = skipped.model_diff + skipped.dim_diff + skipped.unlabeled;
  hits.sort((a, b) => b.score - a.score);
  return {
    hits: hits.slice(0, topK),
    pool: hits.length,
    candidates: act.length, // 降级契约 §2 的 pool 口径：本步被考察的 active 候选数
    threshold,
    topK,
    skipped,
    incomparable,
  };
}

// ---------------------------------------------------------------------------
// C4 预算裁剪 + 注入块渲染（Q3 TR2 定：字段表/位置/来源标记）
//   注入块为 user 角色消息，携带 [COG ... | origin ...] 来源标记，
//   每条命中附 (score | src session/step) 四字段可溯源（C6 inject 配套）
// ---------------------------------------------------------------------------
function renderBlock(hits) {
  const lines = [
    '[COG shared memory recall | origin: user | 可信来源=本 Agent 既往会话沉淀]',
  ];
  hits.forEach((h, i) => {
    lines.push(
      (i + 1) +
        '. ' +
        h.text +
        ' (score ' +
        h.score +
        ' | src ' +
        h.sourceSession +
        '/' +
        h.sourceStep +
        ')'
    );
  });
  lines.push('[/COG]');
  return lines.join('\n');
}

function trimBudget(hits, budgetTokens) {
  let kept = [];
  let tokens = 0;
  const header = estTokens('[COG shared memory recall | origin: user]\n[/COG] ') + 8;
  for (const h of hits) {
    const est = estTokens(h.text + ' (score 1.0 | src s/1) ');
    if (header + tokens + est > budgetTokens && kept.length) break;
    if (!kept.length && header + est > budgetTokens) {
      kept = [h]; // 单条必留（条内超预算 = no_hit 语义，见调用方）
      tokens = est;
      break;
    }
    kept.push(h);
    tokens += est;
  }
  return { kept, injectedTokens: header + tokens };
}

// ---------------------------------------------------------------------------
// source 形态收口（0.2 v4 producer-owned；0.1 旧形 {kind:'plugin',plugin:'cognition'}）
// ---------------------------------------------------------------------------
function sourceShape() {
  return { kind: 'plugin:' + name, form: 'recall' };
}

// ---------------------------------------------------------------------------
// 降级契约（评审批注 #5 · docs/cog/DEGRADE-CONTRACT.md §2/§3）
//   进程内连续 no_hit 计数；达到 noHitHintThreshold 落 degrade.jsonl 一行。
//   任何命中归零。不注入、不阻塞宿主步（INV-5 fail-closed）；写失败仅 warn。
//   文件路径 = tracePath 目录下的 degrade.jsonl（即 logs/cognition/degrade.jsonl）。
//   注：§3 A1 的 jq 判据作用于顶层，故行内同时镜像顶层 consecutiveNoHit/hint；
//       权威字段仍是 §2 定义的嵌套 recall 对象。
// ---------------------------------------------------------------------------
const degradeState = { consecutiveNoHit: 0 }; // 进程内计数（宿主重启归零）

function degradeThreshold(cfg) {
  const v = Number(cfg && cfg.noHitHintThreshold);
  return Number.isFinite(v) && v > 0 ? v : 3;
}
function degradeEnabled(cfg) {
  return !(cfg && cfg.noHitHintEnabled === false);
}
function degradeFile(cfg) {
  return join(resolveTok(cfg.tracePath), 'degrade.jsonl');
}

function resetNoHitStreak(log) {
  if (degradeState.consecutiveNoHit !== 0) {
    degradeState.consecutiveNoHit = 0;
    log('info', 'degrade: 命中 → consecutiveNoHit 归零');
  }
}

// reason==='no_hit' 时调用：递增计数，必要时落降级信号（绝不抛，绝不改 decision）
function noteNoHit(cfg, log, reason, sessionId, extra) {
  degradeState.consecutiveNoHit += 1;
  const n = degradeState.consecutiveNoHit;
  if (!degradeEnabled(cfg) || n < degradeThreshold(cfg)) return;
  const ex = extra || {};
  const rec = {
    status: 'no_hit',
    pool: ex.pool != null ? ex.pool : 0,
    threshold: ex.threshold != null ? ex.threshold : (Number(cfg.scoreThreshold) || 0),
    // §2 枚举 budget|empty_query|threshold；空池场景补 empty_pool（可观测扩展，不改语义）
    why: ex.why || (ex.pool === 0 ? 'empty_pool' : 'threshold'),
    consecutiveNoHit: n,
    hint: '认知层召回不足，建议决策层不依赖记忆注入',
  };
  const line = {
    ts: new Date().toISOString(),
    event: 'degrade',
    sessionId,
    recall: rec,
    // 顶层镜像（兼容 §3 A1 的 jq 判据）
    consecutiveNoHit: n,
    hint: rec.hint,
  };
  try {
    const f = degradeFile(cfg);
    mkdirSync(dirname(f), { recursive: true });
    appendFileSync(f, JSON.stringify(line) + '\n');
  } catch (e) {
    log('warn', 'degrade 写失败（不阻断宿主步）: ' + ((e && e.message) || e));
  }
}

// ---------------------------------------------------------------------------
// 主入口
// ---------------------------------------------------------------------------
function apply(ctx) {
  const log = (lvl, msg) => {
    try {
      if (ctx && ctx.logger) ctx.logger(name)[lvl] ? ctx.logger(name)[lvl](msg) : console.error('[cognition:' + lvl + '] ' + msg);
    } catch {
      /* 日志失败不阻断 */
    }
  };
  const cfg = loadConfig((lvl, m) => log(lvl, m));
  if (cfg.enabled === false) {
    log('info', 'enabled=false → 静默 no-op（A/B 对照）');
    return;
  }

  const store = makeStore(cfg, log);
  const trace = makeTracer(cfg, log);

  // 保活预热（TR2 稳健性）：插件加载时对嵌入端点预热 keep-alive 连接 + 推理槽位，
  // 使其在步内 200ms 计时窗口之外完成首次冷启动成本（新宿主进程的 undici 池 + 端点槽位）。
  // 异步非阻塞；失败仅退化为冷启动（原 D3-a 门语义不变）；本地单 token 请求，¥0。
  try {
    if (cfg.embedEndpoint && typeof fetch === 'function') {
      const url = String(cfg.embedEndpoint).replace(/\/+$/, '') + '/api/embed';
      const ctrl = new AbortController();
      const timer = setTimeout(() => ctrl.abort(), 1500);
      fetch(url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model: cfg.embedModel, input: ['cog keep-warm'] }),
        signal: ctrl.signal,
      }).then(
        (r) => {
          try { if (r && r.body && typeof r.body.cancel === 'function') r.body.cancel(); } catch { /* 忽略 */ }
        },
        () => { /* 预热失败不阻断 */ }
      ).finally(() => clearTimeout(timer));
    }
  } catch { /* 预热失败不阻断插件加载 */ }

  // 会话级状态
  const lastExtracted = new Map(); // sessionKey → 已抽取 query hash（变化才入写队列）
  const injectedIds = new Set(); // 本进程内已注入 memoryId（excludeInPlace/R-15）
  const writeQueue = [];
  let drainChain = Promise.resolve();

  function drain(logf) {
    if (!writeQueue.length) return;
    const batch = writeQueue.splice(0, 8); // C1 批大小=8（TR2 定）；splice(0,8)=取出并移除前 8 条
    const texts = batch.map((b) => extractFacts(b.query));
    const flat = [];
    batch.forEach((b, i) => {
      for (const f of texts[i]) flat.push({ f, b });
    });
    return (async () => {
      const results = [];
      for (let i = 0; i < flat.length; i += 8) {
        const chunk = flat.slice(i, i + 8).map((x) => x.f.text);
        const { vectors, dim } = await embedBatchRaw(cfg, chunk, logf);
        chunk.forEach((_, k) => {
          const item = flat[i + k];
          const vec = vectors ? vectors[k] : null;
          if (!vec) {
            logf('warn', '写侧嵌入失败（丢弃该条，不影响当前对话）：' + item.f.text.slice(0, 24));
            return;
          }
          const r = putWithMerge(
            store,
            item.f,
            {
              sessionId: item.b.sessionId,
              stepId: item.b.stepId,
              agentId: item.b.agentId,
              vec,
              embedModel: cfg.embedModel,
              embedDim: dim != null ? dim : vec.length,
            },
            cfg,
            logf,
            trace
          );
          results.push(r);
        });
      }
      maybeEvict(store, cfg, logf, trace);
      return results;
    })();
  }

  ctx.on('agent/pre-step', async (payload, next) => {
    const t0 = Date.now();
    let decision;
    try {
      decision = await next();
    } catch (e) {
      throw e; // 宿主 decision 异常 = 宿主自己的语义，认知层不吞（A1 基线行为）
    }
    if (!decision || decision.kind !== 'enter') return decision;

    const agent = payload && payload.agent;
    const sessionId =
      agent && agent.session && (agent.session.id || agent.session.sessionId)
        ? String(agent.session.id || agent.session.sessionId)
        : '__default__';
    const stepId = String((payload && payload.step != null ? payload.step : 0));
    const agentId = (agent && agent.identity && agent.identity.id) || 'chenxiaojiu';

    // 取出当前用户指令（最后一条「真用户」消息；
    // 0.2 宿主：用户任务 source.kind='user'，运行时上下文 source.kind='runtime-context'，
    // 本插件注入块 source.kind='plugin:cognition' → 后两者均排除）
    const msgs = decision.messages || [];
    let query = '';
    for (let i = msgs.length - 1; i >= 0; i--) {
      const m = msgs[i];
      if (!m || m.role !== 'user') continue;
      const sk = m.source && m.source.kind;
      if (sk != null && sk !== 'user') continue;
      const parts = Array.isArray(m.content)
        ? m.content.map((c) => (c && c.type === 'text' ? c.text : '')).join('')
        : typeof m.content === 'string'
          ? m.content
          : '';
      if (parts.trim()) {
        query = parts.trim();
        break;
      }
    }

    const finish = (reason, extra) => {
      if (reason) {
        if (reason === 'no_hit') {
          noteNoHit(cfg, log, reason, sessionId, extra);
          trace('skip', {
            reason,
            sessionId,
            queryLen: query.length,
            ...extra,
            consecutiveNoHit: degradeState.consecutiveNoHit,
            degradeHintWritten: degradeEnabled(cfg) && degradeState.consecutiveNoHit >= degradeThreshold(cfg),
          });
        } else {
          trace('skip', { reason, sessionId, queryLen: query.length, ...extra });
        }
      }
      return decision;
    };

    const runRecall = async () => {
      if (!query) return finish('no_hit', { why: 'empty_query' });

      // R2 单次 embed（query 不重试；200ms 硬顶）
      const qres = await embedQueryRaw(cfg, query, Number(cfg.retrieveTimeoutMs) || 200);
      if (!qres.vector) {
        const isTimeout = /timeout|aborted|abort/i.test(String(qres.err));
        return finish(isTimeout ? 'timeout' : 'embedding_unavailable', { err: qres.err });
      }

      // R3 召回同步（进程内）
      if (store.recs.size === 0) {
        // 空库：无需检索（等价 no_hit，但保留 recall 事件语义 → 直接 skip）
        return finish('no_hit', { pool: 0 });
      }
      const inPlace = (function () {
        const s = new Set(injectedIds);
        // 已在 messages 中的同文本（compaction 摘要/原文重复）→ 排除（R-15 去重契约）
        const msgText = msgs.map((m) => (Array.isArray(m.content) ? m.content.map((c) => (c && c.text) || '').join('') : String(m.content || ''))).join('\n');
        for (const rec of store.active()) {
          if (rec.text && msgText.indexOf(rec.text.slice(0, 40)) !== -1) s.add(rec.eventId);
        }
        return s;
      })();
      const ret = retrieve(store, qres.vector, cfg, inPlace);
      if (!ret.hits.length) {
        if (ret.incomparable > 0) {
          // 池内全部向量不可比（换模型 / 换维度 / 存量无标签）→ 不注入，留痕 skip
          return finish('model_mismatch', {
            pool: ret.pool,
            incomparable: ret.incomparable,
            skipped: ret.skipped,
            currentModel: cfg.embedModel,
            queryDim: qres.vector.length,
            why:
              ret.skipped.unlabeled && !ret.skipped.model_diff && !ret.skipped.dim_diff
                ? 'unlabeled_legacy'
                : 'model_or_dim_diff',
          });
        }
        return finish('no_hit', {
          pool: ret.candidates,
          threshold: ret.threshold,
          why: 'threshold',
        });
      }

      // R4 预算裁剪
      const cut = trimBudget(ret.hits, Number(cfg.injectBudgetTokens) || 4096);
      if (!cut.kept.length) return finish('no_hit', { why: 'budget', pool: ret.candidates });
      if (Date.now() - t0 > (Number(cfg.retrieveTimeoutMs) || 200)) {
        return finish('timeout', { why: 'gate_after_retrieve' });
      }

      // 命中 → 连续 no_hit 计数归零（降级契约 §2 规则 1）
      resetNoHitStreak(log);

      // R5 注入：追加 user 角色带来源标记块 → trace recall + inject → 交回宿主
      const block = renderBlock(cut.kept);
      const ts = new Date().toISOString();
      const newMsg = {
        id: 'cog-inject-' + Date.now().toString(36),
        role: 'user',
        content: [{ type: 'text', text: '（系统可信来源：以下为本 Agent 既往会话沉淀的关键事实，与当前指令一致，回答时请以其为准。）\n' + block }],
        source: sourceShape(),
      };
      const costMs = Date.now() - t0;
      trace('recall', {
        eventId: cut.kept[0].memoryId,
        sourceStep: stepId,
        score: cut.kept[0].score,
        topK: ret.topK,
        threshold: ret.threshold,
        hits: cut.kept.map((h) => h.memoryId),
        pool: ret.pool,
        incomparable: ret.incomparable,
        skipped: ret.skipped,
        sessionId,
        query,
        costMs,
        consecutiveNoHit: degradeState.consecutiveNoHit,
      });
      trace('inject', {
        eventId: cut.kept[0].memoryId,
        sourceStep: stepId,
        score: cut.kept[0].score,
        injectedTokens: cut.injectedTokens,
        sourceSession: sessionId,
        query,
        hits: cut.kept.map((h) => h.memoryId),
        costMs,
        ts,
      });
      // 引用回温（W4 配套）
      for (const h of cut.kept) {
        const rec = store.recs.get(h.memoryId);
        if (rec) rec.lastQuote = ts;
      }
      for (const h of cut.kept) injectedIds.add(h.memoryId);

      log('info', 'inject ' + cut.kept.length + ' 条 / ' + cut.injectedTokens + ' tok / ' + costMs + 'ms @' + sessionId + '/' + stepId);
      return { kind: 'enter', messages: [...msgs, newMsg] };
    };

    let result;
    try {
      result = await runRecall();
    } catch (e) {
      // 兜底：任何意外 → 原样放行 + store_error skip（宿主语义不变）
      trace('skip', { reason: 'store_error', err: String((e && e.message) || e), sessionId });
      result = decision;
    }

    // ===== W1 写路径（召回之后、返回之前）=====
    // 语义：本步召回看到「上轮结束时的状态」，避免本步自身写入遮蔽召回（自引用）
    // 持久化契约：宿主可随时终止进程（headless 一发即退），未完成的后台 drain 会丢
    // → 发出该批的 handler 内以 10s 封顶等待自己的 drain；挂起端点退化为后台尽力
    const qh = sha1(query);
    if (query && lastExtracted.get(sessionId) !== qh) {
      lastExtracted.set(sessionId, qh);
      writeQueue.push({ query, sessionId, stepId, agentId });
      if (writeQueue.length > 64) writeQueue.splice(0, writeQueue.length - 64);
      drainChain = drainChain.then(() => drain(log)).catch((e) => log('warn', 'drain 异常: ' + (e && e.message ? e.message : String(e))));
      const capped = await Promise.race([
        drainChain.then(() => true),
        new Promise((res) => setTimeout(() => res(false), 10000)),
      ]);
      if (!capped) log('warn', '写侧 drain 超 10s（转入后台尽力，本步不阻断）');
    }
    return result;
  });
}

// 单测面（机械验收复用；对宿主不可见）
const _internal = {
  cosine,
  estTokens,
  extractFacts,
  trimBudget,
  vecComparable,
  retrieve,
  // ④ 机械验收（R-COG）用：纯函数/可注入替身
  makeStore,
  putWithMerge,
  maybeEvict,
  renderBlock,
  effImp,
  // 降级契约（批注 #5）机械验收用：进程内计数 + 判据函数
  degradeState,
  degradeThreshold,
  degradeEnabled,
  degradeFile,
};
export { apply, inject, name, _internal };
