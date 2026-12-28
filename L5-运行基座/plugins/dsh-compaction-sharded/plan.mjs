import { createHash } from "node:crypto";
/**
 * 分片压缩的纯逻辑（无 DSH 依赖，可独立自测）
 * 设计依据：reports/r1-sharded-compaction-proposal-20261122.md + reports/r1-review-by-dp-20261122.md
 * 约束（评审 R-a~c / A5~A6）：
 *  R-a 切点必须在 tool 对边界（配对平衡），否则 tool_call 与 tool_result 被切开
 *  M1  每片摘要必须是结构化记录集，缺字段即该片无效
 *  M2  合并只做并集；减项必须显式 resolved_by
 *  M3  首尾锚定：目标原话 + 最近原文，只许原文搬运（子串可验）
 *  M4  跨片引用显式化，未决引用必须计数
 *  M5  递归兜底 + 层数上限，超限报错不静默
 */

export const STRUCT_KEYS = ["open_items", "decisions", "unresolved", "files", "time_range"];

/** 一条消息里"打开/关闭"的 tool 调用 id（形状宽松匹配，运行时以真实块为准） */
function toolOps(msg) {
  const open = new Set();
  const close = new Set();
  const blocks = Array.isArray(msg?.content) ? msg.content : [];
  for (const b of blocks) {
    if (!b || typeof b !== "object") continue;
    const t = b.type;
    if (t === "tool-call" || t === "tool_use") {
      const id = b.id ?? b.toolCallId ?? b.name;
      if (id) open.add(String(id));
    } else if (t === "tool-result" || t === "tool_result") {
      const id = b.toolCallId ?? b.id ?? b.name;
      if (id) close.add(String(id));
    }
  }
  return { open, close };
}

/** 在 index i 之前切一刀是否平衡：已开未关的 tool 调用必须为空 */
export function cutIsBalanced(messages, i) {
  const open = new Set();
  for (let k = 0; k < i; k++) {
    const { open: o, close: c } = toolOps(messages[k]);
    for (const id of o) open.add(id);
    for (const id of c) open.delete(id);
  }
  return open.size === 0;
}

/**
 * 规划切点：按"每片不超过 maxItems"往回收，直到切点平衡。
 * 返回 [{from, to}]（左闭右开）。
 */
export function planShards(messages, { maxItems = 12, minItems = 1 } = {}) {
  const n = messages.length;
  if (n === 0) return [];
  const cuts = [0];
  let i = 0;
  while (i < n) {
    let next = Math.min(n, i + maxItems);
    // 向前回退到平衡点（R-a）；退到 i+minItems 还不平衡则强制切（并标记 unpaired）
    let chosen = null;
    for (let cand = next; cand > i + minItems - 1; cand--) {
      if (cand === n || cutIsBalanced(messages, cand)) { chosen = cand; break; }
    }
    if (chosen === null) {
      chosen = Math.min(n, i + Math.max(1, minItems));
      cuts.push({ at: chosen, unpaired: true });
    } else {
      cuts.push({ at: chosen, unpaired: false });
    }
    i = chosen;
  }
  const bounds = [];
  let prev = 0;
  for (const c of cuts.slice(1)) {
    bounds.push({ from: prev, to: c.at, unpaired: c.unpaired });
    prev = c.at;
  }
  return bounds;
}

/** 每片摘要的结构校验（M1）：缺任一字段即无效 */
export function validateShardSummary(obj) {
  const missing = STRUCT_KEYS.filter((k) => !(k in (obj || {})));
  const bad = [];
  if (obj && "open_items" in obj && !Array.isArray(obj.open_items)) bad.push("open_items:not-array");
  if (obj && "decisions" in obj && !Array.isArray(obj.decisions)) bad.push("decisions:not-array");
  if (obj && "unresolved" in obj && !Array.isArray(obj.unresolved)) bad.push("unresolved:not-array");
  const ok = missing.length === 0 && bad.length === 0;
  return { ok, missing, bad };
}

const keyOf = (item) => String((item && (item.id ?? item.key ?? item.text)) ?? "").trim();

/** 合并（M2/M3/M4）：只做并集；减项需显式 resolved_by 且必须被记录 */
export function mergeShardSummaries(parts, opts = {}) {
  const resolved = [];
  const drop = (item) => {
    const rb = item && item.resolved_by;
    if (rb) resolved.push({ key: keyOf(item), resolved_by: rb });
    return Boolean(rb);
  };
  const union = (field) => {
    const map = new Map();
    for (const p of parts) for (const it of (p && p[field]) || []) {
      const k = keyOf(it);
      if (!k) continue;
      if (drop(it)) { map.delete(k); continue; }
      if (!map.has(k)) map.set(k, it);
    }
    return [...map.values()];
  };
  const unresolved = union("unresolved");
  const merged = {
    open_items: union("open_items"),
    decisions: union("decisions"),
    unresolved,
    files: union("files"),
    time_range: {
      from: parts.map((p) => p?.time_range?.from).filter(Boolean).sort()[0] ?? null,
      to: parts.map((p) => p?.time_range?.to).filter(Boolean).sort().at(-1) ?? null,
    },
    unresolved_refs_broken: (opts.brokenRefs ?? 0),
    resolved_explicit: resolved,
  };
  return merged;
}

/** 不变量（M2/M4）：合并后 open_items 必须 ⊇ 各片并集 − 显式 resolved */
export function checkMergeInvariants(merged, parts) {
  const problems = [];
  const expect = new Set();
  const resolvedKeys = new Set((merged?.resolved_explicit || []).map((r) => r.key));
  for (const p of parts) for (const it of (p && p.open_items) || []) {
    const k = keyOf(it);
    if (k && !resolvedKeys.has(k)) expect.add(k);
  }
  const got = new Set(((merged && merged.open_items) || []).map(keyOf));
  for (const k of expect) if (!got.has(k)) problems.push(`open_item 丢失: ${k}`);
  // M4：未决引用必须带计数（允许 0，但不许缺失）
  if (typeof merged?.unresolved_refs_broken !== "number") problems.push("unresolved_refs_broken 缺失");
  return problems;
}

/** 层数上限（M5）：超过即报错，不静默 */
export function layerCap(shardCount) {
  return Math.ceil(Math.log2(Math.max(1, shardCount))) + 1;
}

/** M3：锚定片段必须能在合并产物里按原文找到 */
export function anchorsPresent(mergedText, anchors) {
  return anchors.every((a) => typeof a === "string" && mergedText.includes(a));
}

/**
 * 分片 → 单槽占用账（R-c 的第三笔：**调用次数换来的槽位时间**）
 * 为什么要有它：分片不必然更快。一个压缩变成 N 次串行调用时，
 * 每次都要重发 system prompt + tools（固定开销），且每次都有固定延迟。
 * 参数来源（不猜）：
 *   callMedianS —— VP 2026-11-22 实测 ollama 压缩中位 176.9s / P90 367.6s（n=865）
 *   toolsTokens/systemTokens —— 从真实会话折叠里量的（陈方锦：tools 10,097 / system 2,169）
 * 返回两个界，标明假设，避免把估算当实测：
 *   serialUpperS —— 假设"每次调用都花满中位时间"（最坏，N 倍槽位）
 *   overheadOnlyS —— 假设"总 token 处理时间不变，只多出 (N-1) 次固定开销"
 */
export function estimateShardCost({
  inputTokens, windowTokens = 131072, safetyRatio = 1.15,
  toolsTokens = 10097, systemTokens = 2169, callMedianS = 176.9, callFixedS = 8,
} = {}) {
  const usable = Math.max(1, Math.floor(windowTokens / safetyRatio));
  const shards = Math.max(1, Math.ceil((inputTokens || 0) / usable));
  const overheadPerCall = toolsTokens + systemTokens;
  const promptOverheadTokens = (shards - 1) * overheadPerCall;
  return {
    inputTokens, windowTokens, usable, shards,
    calls: shards,
    promptOverheadTokens,
    promptOverheadPct: inputTokens > 0 ? +(promptOverheadTokens * 100 / inputTokens).toFixed(1) : 0,
    serialUpperS: +(shards * callMedianS).toFixed(1),
    overheadOnlyS: +(callMedianS + (shards - 1) * callFixedS).toFixed(1),
    assumptions: {
      safetyRatio, toolsTokens, systemTokens, callMedianS, callFixedS,
      upperBound: "每次调用都花满中位时间（最坏）",
      lowerBound: "总 token 处理时间不变，只多 (N-1) 次固定开销（最好）",
    },
  };
}

/** 默认 token 估算（镜像 @deepseek-ai/dsh-token-meter：4 字符/token、每块 +4、每消息 +4） */
export function defaultEstTokens(msg) {
  const CH = 4, OH = 4;
  const content = msg && msg.content;
  if (typeof content === "string") return Math.ceil(content.length / CH) + OH;
  let t = 0;
  for (const b of Array.isArray(content) ? content : []) {
    if (!b || typeof b !== "object") continue;
    if (b.type === "text" || b.type === "reasoning") t += Math.ceil((b.text || "").length / CH) + OH;
    else t += Math.ceil(JSON.stringify(b).length / CH) + OH;
  }
  return t + OH;
}

/**
 * 按 **token 预算** 规划分片（不是按消息条数）。
 * 为什么必须按 token：按条数（如 12 条/片）在 397 条消息的真实会话上会切出 34 片
 *   ⇒ 34 次串行调用 × 中位 176.9s ≈ 100 分钟单槽占用（VP 2026-11-22 提醒的正是这笔账）
 *   ⇒ 按 token 预算切，293,845 tokens / 113,975 ≈ 3 片
 * 切点仍必须过配对平衡（R-a），故每片先装满预算，再向前回退到平衡点。
 */
export function planShardsByTokens(messages, { budgetTokens, estTokens = defaultEstTokens, minItems = 1 } = {}) {
  const n = messages.length;
  if (!n) return [];
  const budget = Math.max(1, Math.floor(budgetTokens || 1));
  const bounds = [];
  let start = 0;
  while (start < n) {
    let used = 0, end = start;
    while (end < n) {
      const t = Math.max(0, estTokens(messages[end]) || 0);
      if (used + t > budget && end > start + minItems - 1) break;
      used += t;
      end++;
    }
    if (end >= n) { bounds.push({ from: start, to: n, unpaired: false }); break; }
    let cut = null;
    for (let cand = end; cand > start + minItems - 1; cand--) {
      if (cutIsBalanced(messages, cand)) { cut = cand; break; }
    }
    const unpaired = cut === null;
    if (unpaired) cut = end;
    bounds.push({ from: start, to: cut, unpaired });
    start = cut;
  }
  return bounds;
}

/**
 * 压缩输入指纹（VP 2026-11-22 批，R1 第一步）
 * 为什么要有它：今天只有 `compaction/start` 的 {compactionId, turn}，**输入没落盘**
 *   ⇒ 事后无法回答"那次压缩到底发了什么"，只能给 -27% 这种粗结论
 * 三个字段：
 *   count   —— 消息条数
 *   estTokens —— 按 defaultEstTokens 估算的 message tokens（不含 tools/system）
 *   hash    —— 规范化 JSON 的 sha256 前 16 位（可复核"重放输入是否同一次"）
 * 判据（VP 原文）：下一次压缩失败时，能凭 input_hash 复现同一输入 —— 做不到就等于没加。
 *   注意边界：hash 只能**验证一致**，不能**重建内容**；重建仍要靠日志折叠。
 */
export function fingerprintInput(messages, { estTokens = defaultEstTokens } = {}) {
  const list = Array.isArray(messages) ? messages : [];
  const est = list.reduce((a, m) => a + (estTokens(m) || 0), 0);
  const roles = {};
  for (const m of list) {
    const r = (m && m.role) || "unknown";
    roles[r] = (roles[r] || 0) + 1;
  }
  const canonical = list.map((m) => JSON.stringify(m)).join("\n");
  const hash = createHash("sha256").update(canonical, "utf8").digest("hex").slice(0, 16);
  return { count: list.length, estTokens: est, hash, roles };
}
