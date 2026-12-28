/**
 * cursor-agent subagent provider (persistent host plugin) — v2: proxy + model
 * fallback chain.
 *
 * Registers a `cursor` provider on the host `subagents` registry so agents
 * can delegate tasks to the Cursor CLI (`cursor-agent --print
 * --output-format json`). Delegated work runs on the user's Cursor quota.
 *
 * v2 changes:
 *  - Routes cursor-agent through the 7890 proxy (Windows host): the Cursor
 *    backend degrades its model list for direct (CN) egress — without the
 *    proxy only grok/composer/kimi/glm are offered.
 *  - Model fallback chain: when a model hits its Ultra usage limit
 *    ("usage limit ... reset"), or is rejected ("Cannot use this model"),
 *    the provider retries with the next model in the chain. The chain is
 *    configurable via CURSOR_SUBAGENT_MODELS (comma-separated) and defaults
 *    to quota-safe models first.
 *  - Per-request model override via request metadata is not part of the
 *    harness contract, so the chain lives here.
 */

const name = 'cursor-provider';
const inject = ['subagents', 'subprocess'];

const KEY_FILE = '/home/cx/dptest/.cursor-api-key';
const CWD = '/home/cx/dptest';

// Default chain: quota-safe (in-plan) models. To prefer advanced models when
// Ultra quota is available, set CURSOR_SUBAGENT_MODELS to e.g.
// 'claude-opus-5-thinking-high,claude-sonnet-5-thinking-high,cursor-grok-4.6-high,composer-2.5'
// The provider walks the chain and skips models that report usage-limit or
// unknown-model errors, so the advanced prefix degrades automatically.
const DEFAULT_MODEL_CHAIN = [
  'cursor-grok-4.6-high',
  'composer-2.5',
  'cursor-grok-4.6-medium',
];

function modelChain() {
  const raw = (process.env.CURSOR_SUBAGENT_MODELS || '').trim();
  if (!raw) return DEFAULT_MODEL_CHAIN;
  return raw
    .split(',')
    .map((s) => s.trim())
    .filter(Boolean);
}

// Read the API key through the fs service (falls back to empty).
async function readKey(ctx) {
  const fs = ctx.get('fs');
  if (fs !== undefined) {
    try {
      const target = await fs.resolve(KEY_FILE);
      const text = await fs.readText(target);
      const key = String(text).trim();
      if (key) return key;
    } catch (_error) {
      // fall through
    }
  }
  return '';
}

// Extract text from ContentBlock[].
function blocksToText(blocks) {
  if (!Array.isArray(blocks)) return '';
  return blocks
    .map((b) => {
      if (!b) return '';
      if (b.type === 'text') return b.text;
      if (b.type === 'tool-result' && Array.isArray(b.content)) {
        return b.content
          .map((x) => (x && x.type === 'text' ? x.text : ''))
          .join('\n');
      }
      return '';
    })
    .filter(Boolean)
    .join('\n');
}

// Heuristics for "this model cannot serve right now" — retry the next one.
function isModelUnavailable(text) {
  if (!text) return false;
  const lower = String(text).toLowerCase();
  return (
    lower.includes('usage limit') ||
    lower.includes('cannot use this model') ||
    lower.includes('hit your usage limit') ||
    lower.includes('model is not available')
  );
}

// Run cursor-agent once for a given model; resolves {result, stdout, stderr, exitCode}.
function runCursorOnce(ctx, promptText, model, signal) {
  return new Promise((resolve, reject) => {
    readKey(ctx)
      .then((key) => {
        if (!key) {
          reject(new Error('cursor: no API key (read ' + KEY_FILE + ' failed or empty)'));
          return;
        }
        const spec = {
          argv: ['cursor-agent', '--print', '--output-format', 'json', '--yolo', '--model', model, promptText],
          cwd: CWD,
          stdio: { stdin: 'ignore', stdout: 'pipe', stderr: 'pipe' },
          graceMs: 30000,
          env: {
            CURSOR_API_KEY: key,
            // Proxy so the backend does not degrade the model list (CN egress).
            HTTPS_PROXY: 'http://172.28.16.1:7890',
            HTTP_PROXY: 'http://172.28.16.1:7890',
            ALL_PROXY: 'http://172.28.16.1:7890',
            NODE_USE_ENV_PROXY: '1',
          },
        };
        if (signal) spec.signal = signal;
        const proc = ctx.subprocess.spawn(spec);
        let stdout = '';
        let stderr = '';
        if (proc.stdout) proc.stdout.on('data', (d) => { stdout += String(d); });
        if (proc.stderr) proc.stderr.on('data', (d) => { stderr += String(d); });
        proc.done
          .then((outcome) => {
            const lines = stdout.trim().split('\n').filter(Boolean);
            let result = null;
            for (let i = lines.length - 1; i >= 0; i--) {
              try {
                const parsed = JSON.parse(lines[i]);
                if (parsed && parsed.type === 'result') {
                  result = parsed;
                  break;
                }
              } catch (_e) {
                /* skip non-JSON lines */
              }
            }
            if (result) {
              resolve({ result, stdout, stderr, exitCode: outcome.exitCode });
            } else {
              resolve({
                result: null,
                stdout,
                stderr: stderr + ' ' + stdout.slice(-200),
                exitCode: outcome.exitCode,
              });
            }
          })
          .catch(reject);
      })
      .catch(reject);
  });
}

// Walk the model chain; first usable result wins.
async function runCursor(ctx, promptText, signal) {
  const chain = modelChain();
  const attempts = [];
  for (const model of chain) {
    const attempt = await runCursorOnce(ctx, promptText, model, signal);
    const blob = attempt.stdout + ' ' + attempt.stderr;
    attempts.push({ model, detail: blob.slice(0, 200) });
    if (attempt.result && !attempt.result.is_error) {
      return { result: attempt.result, model };
    }
    if (attempt.result && attempt.result.is_error) {
      const text = attempt.result.result || attempt.stderr || '';
      if (isModelUnavailable(text)) {
        continue; // quota/availability issue -> next model
      }
      throw new Error(
        `cursor(${model}) run failed: ${String(text).slice(0, 400)}`
      );
    }
    // No result JSON at all: availability rejection -> next model.
    if (isModelUnavailable(blob)) {
      continue;
    }
    throw new Error(
      `cursor(${model}) no result: exit=${attempt.exitCode} stderr=${attempt.stderr.slice(0, 300)}`
    );
  }
  throw new Error(
    'cursor: all models unavailable ' +
      JSON.stringify(attempts.map((a) => ({ model: a.model, detail: a.detail })))
  );
}

function apply(ctx) {
  const chain = modelChain();
  const provider = {
    name: 'cursor',
    capabilities: {
      outputSchema: false,
      depthLimit: false,
      toolFilter: false,
      persona: false,
    },
    inheritsParentContext: false,
    async start(request) {
      const promptText = blocksToText(request.prompt);
      const runId = 'cursor-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8);
      const resultPromise = runCursor(ctx, promptText, request.signal)
        .then(({ result, model }) => ({
          output: [{ type: 'text', text: result.result || '' }],
          stopReason: result.is_error ? 'error' : 'completed',
          meta: { model },
        }))
        .catch((error) => ({
          output: [
            {
              type: 'text',
              text:
                'cursor error: ' +
                (error && error.message ? error.message : String(error)) +
                ' | chain: ' + chain.join(' -> '),
            },
          ],
          stopReason: 'error',
        }));
      return {
        id: runId,
        localAgent: undefined,
        result: resultPromise,
        async dispose() {
          /* the cursor process settles with proc.done */
        },
      };
    },
  };

  ctx.subagents.registerProvider(provider);
  ctx.logger('cursor-provider').info(
    'registered provider "cursor" chain: ' + chain.join(' -> ')
  );
}

export { apply, inject, name };
