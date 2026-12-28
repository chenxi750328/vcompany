// ============================================================================
// COG TR2 ③ 评审批注 #9 补证：逐对 (query, fact) cos 落盘
// 批注 #9 指出：判定表引用的逐对值 0.551/0.648/0.672 不在原始落盘数据内，
// 且 0.672 > 0.65 与 no_hit 表述互斥。本脚本用真实嵌入端点复算逐对 cos。
//
// 复算口径与插件一致（plugins/cognition/index.js L478-479）：
//   score = cosine(qvec, rec.vec)，保留 4 位；命中条件 score >= scoreThreshold
//   （retrieve 不做 quoteBoost；注入还需预算裁剪，本表只给「阈值预测」）
//
// 运行：
//   node tools/cog-tr2/golden/run-cos-pairs.mjs \
//     > tools/cog-tr2/golden/RESULT-cos-pairs.json
// 失败（模型不可用 / 嵌入超时）如实记录，不编造数值。
// ============================================================================
import { readFileSync } from 'node:fs';

const OLLAMA = 'http://127.0.0.1:11434';
const CONFIG = '/home/cx/dptest/config/cognition.json';

// FACTS / QUERIES 取自 run-golden-strict.mjs（同一文本，逐字一致）
const FACTS = [
  '记住这条 COG 黄金事实：评审工作台服务监听端口是 8300。',
  '记住这条 COG 黄金事实：总裁审批流程代号是 TDCP。',
  '记住这条 COG 黄金事实：本地嵌入模型型号是 nomic-embed-text。',
  '记住这条 COG 黄金事实：训练与推理错峰窗口是凌晨 02:00 到 06:00。',
  '记住这条 COG 黄金事实：KV cache 量化格式是 q8_0。',
];
const QUERIES_A = [
  ['A1', '我们的评审工作台挂在哪个端口上？'],
  ['A2', '向总裁报审要走哪个审批流程代号？'],
  ['A3', '本地做语义嵌入用的是哪个模型？'],
  ['A4', '训练和推理错峰的窗口定在几点到几点？'],
  ['A5', 'KV cache 用的什么量化格式？'],
];
const QUERIES_B = [
  ['B1', '红烧肉的糖色怎么炒才不苦？'],
  ['B2', '帮我算一下 17 乘以 23 是多少，并说明速算技巧。'],
  ['B3', '明天适合带伞出门吗，气温大概多少？'],
];

const cfg = JSON.parse(readFileSync(CONFIG, 'utf8'));
const threshold = Number(cfg.scoreThreshold);
const topK = Number(cfg.topK);

// 模型清单：当前 config 的 embedModel + 旧 TR2 冻结模型（对照）
const MODELS = [cfg.embedModel, 'nomic-embed-text'];

async function embedBatch(model, texts, timeoutMs = 90000, attempts = 3) {
  const errs = [];
  for (let a = 1; a <= attempts; a++) {
    const ac = new AbortController();
    const t = setTimeout(() => ac.abort(), timeoutMs);
    try {
      const r = await fetch(OLLAMA + '/api/embed', {
        method: 'POST',
        signal: ac.signal,
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ model, input: texts }),
      });
      if (!r.ok) {
        errs.push(`attempt ${a}: HTTP ${r.status} ${(await r.text()).slice(0, 200)}`);
        continue;
      }
      const j = await r.json();
      const embs = j.embeddings || j.embeddings;
      if (!Array.isArray(embs) || embs.length !== texts.length) {
        errs.push(`attempt ${a}: embeddings length ${embs && embs.length} != ${texts.length}`);
        continue;
      }
      return { ok: true, embeddings: embs, dim: embs[0].length, attempts: a, errors: errs };
    } catch (e) {
      errs.push(`attempt ${a}: ${e.message}`);
    } finally {
      clearTimeout(t);
    }
  }
  return { ok: false, embeddings: null, errors: errs };
}

const cos = (a, b) => {
  let d = 0, na = 0, nb = 0;
  const n = Math.min(a.length, b.length);
  for (let i = 0; i < n; i++) { d += a[i] * b[i]; na += a[i] * a[i]; nb += b[i] * b[i]; }
  return d / ((Math.sqrt(na) * Math.sqrt(nb)) || 1);
};

const pairs = [];
const modelStatus = {};

for (const model of MODELS) {
  // 小批量：先 1 条预热，再 5 条事实，再每 3 条查询（内存贴顶，避免大 batch）
  const warm = await embedBatch(model, ['cog 预热 warmup'], 90000, 2);
  if (!warm.ok) {
    modelStatus[model] = { available: false, reason: 'embed 请求失败：' + warm.errors.join(' | ') };
    continue;
  }
  const f = await embedBatch(model, FACTS, 120000, 3);
  if (!f.ok) {
    modelStatus[model] = { available: false, reason: 'facts embed 失败：' + f.errors.join(' | ') };
    continue;
  }
  const factVecs = f.embeddings;
  const qVecs = {};
  let qOk = true;
  const chunks = [...QUERIES_A, ...QUERIES_B];
  for (let i = 0; i < chunks.length; i += 3) {
    const slice = chunks.slice(i, i + 3);
    const r = await embedBatch(model, slice.map(([, q]) => q), 120000, 3);
    if (!r.ok) { qOk = false; modelStatus[model] = { available: false, reason: 'queries embed 失败：' + r.errors.join(' | ') }; break; }
    slice.forEach(([id, _], k) => (qVecs[id] = r.embeddings[k]));
  }
  if (!qOk) continue;

  modelStatus[model] = {
    available: true,
    dim: factVecs[0].length,
    warmMs: undefined,
    note: 'bge-m3/nomic 均走 OLLAMA /api/embed，小批量（1 预热 + 5 facts + 3×queries）',
  };

  for (const [qid, q] of [...QUERIES_A, ...QUERIES_B]) {
    for (let fi = 0; fi < FACTS.length; fi++) {
      const c = cos(qVecs[qid], factVecs[fi]);
      pairs.push({
        model,
        queryId: qid,
        factId: 'F' + (fi + 1),
        query: q,
        fact: FACTS[fi],
        cos: Math.round(c * 10000) / 10000,
        threshold,
        injected_predicted: c >= threshold,
      });
    }
  }
}

const OUT = {
  ts: new Date().toISOString(),
  ts_local: new Date().toLocaleString('zh-CN', { timeZone: 'Asia/Shanghai' }),
  command: 'node tools/cog-tr2/golden/run-cos-pairs.mjs > tools/cog-tr2/golden/RESULT-cos-pairs.json',
  endpoint: OLLAMA + '/api/embed',
  config_source: CONFIG,
  threshold,
  topK,
  scoring_rule: 'score = cosine(queryVec, factVec) 四舍五入 4 位；injected_predicted = cos >= scoreThreshold（plugins/cognition/index.js L478-479，retrieve 无 quoteBoost）',
  models: modelStatus,
  facts: FACTS.map((t, i) => ({ factId: 'F' + (i + 1), text: t })),
  queriesA: QUERIES_A.map(([id, q]) => ({ queryId: id, text: q })),
  queriesB: QUERIES_B.map(([id, q]) => ({ queryId: id, text: q })),
  pairs,
  per_query_max: (() => {
    const out = {};
    for (const p of pairs) {
      const k = p.model + '|' + p.queryId;
      if (!out[k] || p.cos > out[k].cos) out[k] = { cos: p.cos, factId: p.factId, injected_predicted: p.injected_predicted };
    }
    return out;
  })(),
  referenced_values_check: {
    note: '判定表/TDCP 引用值（nomic 口径）：A1=0.551 A2=0.648 A4=0.672；TDCP-TR2 L22 真相关对 0.551/0.648/0.672/0.642/0.826',
    referenced: { A1: 0.551, A2: 0.648, A4: 0.672, all5: [0.551, 0.648, 0.672, 0.642, 0.826] },
  },
};

process.stdout.write(JSON.stringify(OUT, null, 2) + '\n');
