/**
 * 引擎实现（**不直接 import 任何 DSH 包**，宿主类由调用方注入）
 * 返回契约（取自 @deepseek-ai/dsh-compaction-basic/lib/index.js:336-343 + :603/:636/:654）：
 *   { summary, rawOutput, llmStreamCall, provider, model, maxTokens, usage? }
 *   · summary 必须是**纯文本块数组**（基类 :603 frameSummary(summaryResult.summary) 直接包边）
 *   · usage 会落进 compaction/summary 事件（:654）⇒ 成本账进台账，不需另建账本
 *   · 基类还会校验 framed 后 token 数 < 被遮蔽内容（:605）⇒ 合并产物必须比原文短
 */
import {
  planShardsByTokens, validateShardSummary, mergeShardSummaries,
  checkMergeInvariants, layerCap, estimateShardCost, fingerprintInput,
} from "./plan.mjs";

const STRUCT_INSTRUCTION = `输出严格 JSON（不要解释、不要代码块围栏），仅这五个键：
{"open_items":[{"id":"","text":"","status":"open"}],"decisions":[{"id":"","text":""}],
 "unresolved":[{"id":"","text":""}],"files":[{"id":"","text":""}],"time_range":{"from":"","to":""}}
未完成事项一律进 open_items；本片内已由后续动作解决的事项，加 "resolved_by":"<依据>"。`;

function textOf(res) {
  if (typeof res === "string") return res;
  if (!res || typeof res !== "object") return "";
  const s = res.summary;
  if (Array.isArray(s)) return s.map((b) => (b && b.text) || "").join("");
  return String(res.text ?? "");
}

function parseStruct(txt) {
  const t = String(txt || "").trim().replace(/^```(?:json)?/i, "").replace(/```$/, "").trim();
  const i = t.indexOf("{");
  const j = t.lastIndexOf("}");
  if (i < 0 || j <= i) return null;
  try { return JSON.parse(t.slice(i, j + 1)); } catch { return null; }
}

/** 成本账（R-c 两笔账）：调用次数 + token 总量；未知字段按数值叶子递归求和 */
export function sumUsage(list) {
  const out = {};
  const add = (dst, src) => {
    for (const [k, v] of Object.entries(src || {})) {
      if (typeof v === "number" && Number.isFinite(v)) dst[k] = (dst[k] || 0) + v;
      else if (v && typeof v === "object" && !Array.isArray(v)) {
        dst[k] = dst[k] && typeof dst[k] === "object" ? dst[k] : {};
        add(dst[k], v);
      }
    }
    return dst;
  };
  for (const u of list) add(out, u);
  return Object.keys(out).length ? out : undefined;
}


// ─── B 模式：异常救援（总裁 2026-11-22 18:49 裁 0416=B，经 VP 转达）───────────────
// 口径：**先走会话自身后端（本地零成本），失败且命中白名单才用压缩专用 key 重试一次**。
// 白名单宁窄不宽：救不了的错误必须原样抛，绝不用 API 悄悄盖住配置故障。
const RESCUE_PROVIDER = "deepseek-compaction";
const RESCUE_MODEL = "deepseek-flash";

// 可救：超窗 / 超时 / 5xx / 429
const RESCUABLE = [
  /context overflow|n_ctx|too many tokens|prompt is too long|exceeds? (the )?context/i,
  /timed?\s*out|ETIMEDOUT|timeout/i,
  /\b(500|502|503|504)\b/,
  /\b429\b|rate.?limit|too many requests|繁忙|inflight/i,
];
// 绝不救：截断（maxTokens 参数问题，换后端不解决）/ 鉴权 / 配置错
const NEVER_RESCUE = [
  /truncated at the token cap/i,
  /\b(401|403)\b|unknown key|invalid api key|unauthori[sz]ed/i,
];

export function isRescuable(msg) {
  const m = String(msg ?? "");
  if (NEVER_RESCUE.some((re) => re.test(m))) return false;
  return RESCUABLE.some((re) => re.test(m));
}

export function rescueTarget() {
  return { provider: RESCUE_PROVIDER, model: RESCUE_MODEL };
}

export function makeEngine(HostBasic) {
  return class ShardedCompactionEngine extends HostBasic {
    static inject = HostBasic.inject;
    static Config = HostBasic.Config;

    async summarize(input, agent, signal) {
      const cfg = this.config ?? {};
      const messages = (input && input.messages) || [];
      // 分片按 **token 预算**（不按条数）：按条数会把 397 条切成 34 片 ⇒ 34 次串行调用
      // ≈ 100 分钟单槽占用（VP 2026-11-22 提醒的那笔账）。预算缺省 = 可用窗口（物理窗口/安全系数）。
      const budgetTokens = Number(cfg.shardBudgetTokens ?? 0)
        || estimateShardCost({ inputTokens: 0, windowTokens: Number(cfg.contextWindowTokens ?? 131072) }).usable;
      const maxShards = Number(cfg.shardMaxShards ?? 64);
      const emit = (kind, data) => {
        try { agent?.session?.append?.("compaction/sharded", { kind, ...data }); } catch { /* 留痕失败不阻断压缩 */ }
      };
      // R1 第一步：把**输入指纹**先落盘（compaction/start 是上游事件、加了也没人读，所以另发一条）
      // 判据：失败时可凭 hash 验证"重放输入是否同一次" —— 只能验证一致，不能重建内容。
      emit("input", fingerprintInput(messages));
      const spend = { calls: 0, usages: [] };
      const callSuper = async (inp) => {
        spend.calls += 1;
        try {
          const r = await super.summarize(inp, agent, signal);
          spend.usages.push(r && r.usage);
          return r;
        } catch (err) {
          const msg = err && err.message ? err.message : String(err);
          if (!isRescuable(msg)) throw err;                       // 白名单外：原样抛
          const header = (() => { try { return agent.session.requestHeader()?.config; } catch { return undefined; } })();
          const origProvider = header?.provider ?? "unknown";
          if (origProvider === RESCUE_PROVIDER) throw err;         // 已经是 API 后端：不自己救自己
          const hash = fingerprintInput((inp && inp.messages) || []);
          emit("fallback", {
            kind: "rescue-attempt",
            orig_provider: origProvider,
            orig_model: header?.model ?? "unknown",
            error: msg,
            input_hash: hash.hash ?? hash,
            target_provider: RESCUE_PROVIDER,
            target_model: RESCUE_MODEL,
          });
          // 用宿主自己的调用路径重试（临时把 config 指到救援后端，复用它的 prompt 组装与 usage 抽取）
          const saved = { p: this.config?.summarizationProvider, m: this.config?.summarizationModel };
          let r;
          try {
            if (this.config) { this.config.summarizationProvider = RESCUE_PROVIDER; this.config.summarizationModel = RESCUE_MODEL; }
            r = await super.summarize(inp, agent, signal);
          } catch (e2) {
            emit("fallback", {
              kind: "rescue-failed", input_hash: hash.hash ?? hash,
              target_provider: RESCUE_PROVIDER, target_model: RESCUE_MODEL,
              error: e2 && e2.message ? e2.message : String(e2),
            });
            throw e2;
          } finally {
            if (this.config) { this.config.summarizationProvider = saved.p; this.config.summarizationModel = saved.m; }
          }
          // 判据：救援成功的证据必须带 usage（花了多少钱要能算）+ 同一份输入的 hash
          emit("fallback", {
            kind: "rescue-ok", input_hash: hash.hash ?? hash,
            target_provider: RESCUE_PROVIDER, target_model: RESCUE_MODEL,
            usage: r && r.usage, provider: r?.provider, model: r?.model,
          });
          spend.usages.push(r && r.usage);
          return r;
        }
      };
      const cost = (extra) => ({ calls: spend.calls, usage: sumUsage(spend.usages), ...extra });

      if (messages.length === 0) return callSuper(input);

      const shards = planShardsByTokens(messages, { budgetTokens });
      // 排队可见（VP 2026-11-22 批）：把「预计占用多久」写进事件，
      // 让 fake-busy-patrol 能看到"未来 N 分钟这台机器在跑压缩"（占用率低但突发堵，可见性比平均值有用）
      const slot = estimateShardCost({ inputTokens: shards.length * budgetTokens, callMedianS: Number(cfg.callMedianSeconds ?? 176.9) });
      emit("plan", {
        shards: shards.length, unpaired: shards.filter((s) => s.unpaired).length,
        budgetTokens,
        estSlotSeconds: Math.round(shards.length * Number(cfg.callMedianSeconds ?? 176.9)),
        callMedianSeconds: Number(cfg.callMedianSeconds ?? 176.9),
        estSerialUpperSeconds: slot.serialUpperS,
      });

      if (shards.length <= 1) return callSuper(input);           // 单片：与今天行为完全一致
      if (shards.length > maxShards) {
        emit("error", { reason: "shard-cap-exceeded", shards: shards.length, cap: maxShards, ...cost() });
        throw new Error(`sharded compaction: shard count ${shards.length} > cap ${maxShards}（M5 不静默降级）`);
      }

      const parts = [];
      let provider, model, maxTokens;
      const rawParts = [];
      for (let k = 0; k < shards.length; k++) {
        const { from, to } = shards[k];
        const sub = messages.slice(from, to);
        const res = await callSuper({
          ...input,
          messages: [...sub, { role: "user", content: [{ type: "text", text: STRUCT_INSTRUCTION }] }],
        });
        provider = res?.provider ?? provider;
        model = res?.model ?? model;
        maxTokens = res?.maxTokens ?? maxTokens;
        if (Array.isArray(res?.rawOutput)) rawParts.push(...res.rawOutput);
        const obj = parseStruct(textOf(res));
        const v = validateShardSummary(obj);
        if (!v.ok) {
          emit("error", { reason: "shard-structure-invalid", shard: k, missing: v.missing, bad: v.bad, ...cost() });
          const fb = await callSuper(input);
          emit("fallback", { reason: "shard-structure-invalid", shard: k, ...cost({ wastedCalls: spend.calls - 1 }) });
          return fb;                                              // 不静默：上面两条事件即留痕
        }
        parts.push(obj);
      }

      const merged = mergeShardSummaries(parts);
      const problems = checkMergeInvariants(merged, parts);
      if (problems.length) {
        emit("error", { reason: "merge-invariant-failed", problems, ...cost() });
        const fb = await callSuper(input);
        emit("fallback", { reason: "merge-invariant-failed", ...cost({ wastedCalls: spend.calls - 1 }) });
        return fb;
      }

      const summary = [{ type: "text", text: JSON.stringify(merged) }];
      const usage = sumUsage(spend.usages);
      emit("merged", {
        shards: shards.length, layersCap: layerCap(shards.length),
        open_items: merged.open_items.length, decisions: merged.decisions.length,
        unresolved: merged.unresolved.length, ...cost({ shards: shards.length }),
      });

      return {
        summary,
        rawOutput: rawParts,
        llmStreamCall: true,
        provider, model, maxTokens,
        ...(usage === undefined ? {} : { usage: { ...usage, calls: spend.calls } }),
      };
    }
  };
}
