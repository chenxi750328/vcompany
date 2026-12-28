/**
 * 预加载：让 Cursor SDK 的 agent 流走 HTTP/1.1，从而吃 env 代理（= 走美线）。
 * 背景与验证见 docs/HANDOVER-SDK-frontier-fix.md / docs/CURSOR-MODELS.md §10。
 * 用法（只加在启动命令前，不改网关代码）：
 *   node -r /home/cx/dptest/tools/cursor-sdk-h1-preload.cjs dist/index.js
 * 注意：必须与 HTTPS_PROXY/HTTP_PROXY/ALL_PROXY + NODE_USE_ENV_PROXY=1 同时使用，
 *       且 CURSOR_API_KEY 必须是"能看到 frontier"的 key，否则仍会拿不到高级模型。
 */
const path = require('path');

/*
 * 换令牌（POST /auth/exchange_user_api_key）重试 + 失败记录。
 * @cursor/sdk 1.0.22 的认证拦截器把换令牌失败永久缓存（错误变量不清、只在
 * Unauthenticated 时重建），一次网络抖动后整个进程所有 agent 的 run 都直接报
 * "Failed to connect to API key exchange endpoint"，不再联网，只有重启进程能恢复。
 * SDK 对任何非 2xx 都抛错并同样永久缓存，所以网络错误/超时/5xx/429/408/403 都重试；
 * 401 是 key 无效，不重试。换令牌不调模型、不耗 token。
 * 这里只记录失败（globalThis.__cursorSdkAuthFailure），不退出：统计上报、Statsig、
 * 隐私查询也会换令牌且自己吞掉失败，单凭一次失败不能断定 agent 客户端已中毒。
 * 是否重启由网关在 run 随后失败时判定（src/cursor/authPoison.ts）。
 *   CURSOR_SDK_EXCHANGE_RETRIES         额外重试次数，默认 4
 *   CURSOR_SDK_EXCHANGE_RETRY_DELAYS_MS 逗号分隔的退避毫秒，默认 1000,3000,6000,10000,15000
 *   CURSOR_SDK_EXCHANGE_TIMEOUT_MS      单次尝试超时，默认 15000
 *   CURSOR_SDK_TEST_EXCHANGE_FAILS      测试注入：前 N 次尝试人为网络失败
 */
const EXCHANGE_PATH = '/auth/exchange_user_api_key';
const PREFIX = '[cursor-sdk-h1-preload]';
function intEnv(name, fallback) {
  const n = Number(process.env[name]);
  return process.env[name] !== undefined && process.env[name] !== '' && Number.isInteger(n) && n >= 0 ? n : fallback;
}
function delaysEnv(name, fallback) {
  const list = (process.env[name] || '').split(',').map(Number).filter((n) => Number.isFinite(n) && n >= 0);
  return list.length ? list : fallback;
}
const extraRetries = intEnv('CURSOR_SDK_EXCHANGE_RETRIES', 4);
const retryDelaysMs = delaysEnv('CURSOR_SDK_EXCHANGE_RETRY_DELAYS_MS', [1000, 3000, 6000, 10000, 15000]);
const attemptTimeoutMs = intEnv('CURSOR_SDK_EXCHANGE_TIMEOUT_MS', 15000) || 15000;
let injectedFailures = intEnv('CURSOR_SDK_TEST_EXCHANGE_FAILS', 0);

function retryable(status) {
  return status >= 500 || status === 429 || status === 408 || status === 403;
}

function recordAuthFailure(reason, restartable) {
  globalThis.__cursorSdkAuthFailure = { at: Date.now(), reason, restartable };
  console.error(`${PREFIX} ${reason}`);
}

const origFetch = globalThis.fetch;
if (typeof origFetch === 'function') {
  globalThis.fetch = async function patchedFetch(input, init) {
    const url = typeof input === 'string' ? input : (input && (input.url || input.href)) || String(input);
    if (!url.includes(EXCHANGE_PATH)) return origFetch(input, init);
    const isRequest = typeof Request === 'function' && input instanceof Request;
    const callerSignal = (init && init.signal) || (isRequest ? input.signal : undefined);
    const attempts = extraRetries + 1;
    let failure = '';
    for (let attempt = 0; attempt < attempts; attempt++) {
      if (attempt > 0) await new Promise((r) => setTimeout(r, retryDelaysMs[Math.min(attempt - 1, retryDelaysMs.length - 1)]));
      if (callerSignal && callerSignal.aborted) throw callerSignal.reason;
      const last = attempt === attempts - 1;
      const timeout = AbortSignal.timeout(attemptTimeoutMs);
      const signal = callerSignal ? AbortSignal.any([callerSignal, timeout]) : timeout;
      let res;
      try {
        if (injectedFailures > 0) { injectedFailures--; throw new TypeError('fetch failed (test injection)'); }
        res = await origFetch(isRequest ? input.clone() : input, { ...init, signal });
      } catch (e) {
        if (callerSignal && callerSignal.aborted) throw e;
        const cause = e && e.cause ? ` (${e.cause.code || e.cause.message})` : '';
        failure = timeout.aborted ? `timeout after ${attemptTimeoutMs}ms` : `${e && e.message}${cause}`;
        console.warn(`${PREFIX} api key exchange attempt ${attempt + 1}/${attempts} failed: ${failure}`);
        if (last) {
          recordAuthFailure(`api key exchange failed after ${attempts} attempts: ${failure}`, true);
          throw e;
        }
        continue;
      }
      if (res.ok) {
        if (attempt > 0) console.log(`${PREFIX} api key exchange ok after ${attempt} retr${attempt === 1 ? 'y' : 'ies'}`);
        return res;
      }
      failure = `HTTP ${res.status}`;
      if (!retryable(res.status)) {
        recordAuthFailure(`api key exchange rejected: ${failure} (not retried; check CURSOR_API_KEY)`, false);
        return res;
      }
      console.warn(`${PREFIX} api key exchange attempt ${attempt + 1}/${attempts} failed: ${failure}`);
      if (last) {
        recordAuthFailure(`api key exchange failed after ${attempts} attempts: ${failure}`, true);
        return res;
      }
      await res.body?.cancel().catch(() => {});
    }
  };
}

const candidates = [
  process.env.CURSOR_SDK_PATH,
  '/home/cx/.local/share/cursor-openai-gateway/node_modules/@cursor/sdk',
];
for (const p of candidates) {
  if (!p) continue;
  try {
    const sdk = require(p);
    sdk.configureCursorSdk({ local: { useHttp1ForAgent: true } });
    console.log('[cursor-sdk-h1-preload] useHttp1ForAgent = true (sdk from ' + path.dirname(p) + ')');
    break;
  } catch (e) {
    console.error('[cursor-sdk-h1-preload] 加载失败 ' + p + ': ' + e.message);
  }
}
