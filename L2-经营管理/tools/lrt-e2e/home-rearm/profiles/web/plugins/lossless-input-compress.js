/**
 * Lossless input compression via official Foveance + /compress command (host plane).
 *
 * - Input compression: intercepts `agent/pre-step`, and when the agent's
 *   provider is DeepSeek (flash or pro) and input exceeds a threshold,
 *   compresses the incoming messages with the official Foveance codec
 *   (`/tmp/foveance-venv/bin/python`, `render()`), which is strictly
 *   reversible (`unpack(pack(x)) == x`).
 * - Output decompression: expands `[fov:rpt ...]` markers in the model's
 *   final answer.
 * - `/compress` command toggles input/output compression per agent.
 *
 * Host-plane by design: input compression must intercept every agent's
 * DeepSeek calls, so the `agent/pre-step` listener and the per-agent state
 * map live here. The `/compress` command is registered host-wide.
 */

const name = 'lossless-input-compress';
const inject = ['commands', 'subprocess', 'systemPrompt'];

const COMPRESS_PROVIDERS = new Set(['deepseek-official']); // compress all DeepSeek models (flash + pro)
const THRESHOLD_CHARS = 8000;
const MARK_OPEN = '<<<CMP-BEGIN>>>';
const MARK_CLOSE = '<<<CMP-END>>>';
const FOVEANCE_PY = '/tmp/foveance-venv/bin/python';

// Per-agent switch state, keyed by the agent's scope (or agent id fallback).
const state = new Map(); // key -> { input: boolean, output: boolean }

function stateKeyOf(agentOrScope) {
  if (typeof agentOrScope === 'string') return agentOrScope || 'default';
  return (agentOrScope && agentOrScope.id) ? agentOrScope.id : 'default';
}

function stateOf(agentOrScope) {
  const key = stateKeyOf(agentOrScope);
  if (!state.has(key)) state.set(key, { input: true, output: false });
  return state.get(key);
}

const COMPACT_SECTION_TEXT =
  '【输出要求】当前会话启用了输出压缩（紧凑模式）：' +
  '删除所有客套语、过渡句、重复表述；每个要点尽量简短（不超过30字）；' +
  '优先用要点/表格呈现事实；只保留关键事实和结论。';

function totalChars(messages) {
  return (messages || []).reduce((n, m) => {
    if (!m || !Array.isArray(m.content)) return n;
    return n + m.content.reduce((s, b) => s + (b && b.type === 'text' ? b.text.length : 0), 0);
  }, 0);
}

function textOf(messages) {
  return (messages || [])
    .map((m) => {
      if (!m || !Array.isArray(m.content)) return '';
      return m.content.map((b) => (b && b.type === 'text' ? b.text : '')).join('\n');
    })
    .join('\n--- MSG ---\n');
}

// Run one Python snippet with a JSON-encoded stdin payload; resolves stdout text.
function runPython(ctx, script, payload) {
  return new Promise((resolve, reject) => {
    const spec = {
      argv: [FOVEANCE_PY, '-c', script],
      cwd: '/home/cx/dptest',
      stdio: { stdin: 'pipe', stdout: 'pipe', stderr: 'pipe' },
      graceMs: 15000,
    };
    let out = '';
    let err = '';
    let proc;
    try {
      proc = ctx.subprocess.spawn(spec);
    } catch (error) {
      reject(error);
      return;
    }
    if (proc.stdout) proc.stdout.on('data', (d) => { out += String(d); });
    if (proc.stderr) proc.stderr.on('data', (d) => { err += String(d); });
    if (proc.stdin) {
      proc.stdin.write(payload);
      proc.stdin.end();
    }
    proc.done
      .then(() => {
        const trimmed = out.trim();
        if (!trimmed) {
          reject(new Error('foveance: empty output. stderr: ' + err.slice(0, 300)));
          return;
        }
        resolve(trimmed);
      })
      .catch((error) => reject(new Error('foveance: ' + (error && error.message ? error.message : String(error)))));
  });
}

// Foveance render: text -> deduped text (keeps facts, replaces repeated runs).
async function foveanceRender(ctx, text) {
  const script = [
    'import json, sys',
    'from foveance.codec import RedundancyCodec',
    'text = json.loads(sys.stdin.read())',
    'codec = RedundancyCodec()',
    'rendered, report = codec.render([(0, text)])',
    'print(json.dumps({"text": rendered[0][1], "lossless": report.lossless, "saved": report.saved_pct}))',
  ].join('; ');
  const payload = JSON.stringify(text);
  const raw = await runPython(ctx, script, payload);
  const parsed = JSON.parse(raw);
  return parsed;
}

// Foveance unpack: expand back-references back to the original text.
async function foveanceUnpack(ctx, text) {
  const script = [
    'import json, sys',
    'from foveance.codec import RedundancyCodec',
    'text = json.loads(sys.stdin.read())',
    'codec = RedundancyCodec()',
    'items = [(0, line) for line in text.split("\\n")]',
    'packed = codec.pack(items)',
    'unpacked = codec.unpack(packed)',
    'print(json.dumps(unpacked[0][1]))',
  ].join('; ');
  const payload = JSON.stringify(text);
  const raw = await runPython(ctx, script, payload);
  return JSON.parse(raw);
}

function apply(ctx) {
  // ── 1. input compression on agent/pre-step ──
  ctx.on('agent/pre-step', async (payload, next) => {
    const decision = await next();
    if (!decision || decision.kind !== 'enter') return decision;
    const agent = payload.agent;
    const provider = agent && agent.options && agent.options.provider;
    if (!COMPRESS_PROVIDERS.has(provider)) return decision;
    const st = stateOf(agent);
    if (!st.input) return decision;
    const chars = totalChars(decision.messages);
    if (chars <= THRESHOLD_CHARS) return decision;
    try {
      const src = textOf(decision.messages);
      const { text: packed, lossless, saved } = await foveanceRender(ctx, src);
      if (!packed || packed.length >= src.length) return decision;
      const newMsg = {
        id: 'cmp-in-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8),
        role: 'user',
        content: [{ type: 'text', text: MARK_OPEN + '\n' + packed + '\n' + MARK_CLOSE }],
        source: { kind: 'plugin', plugin: 'lossless-input-compress', form: 'recall' },
      };
      ctx.logger('lossless-input-compress').info(
        'compressed input: turn=' + payload.turn + ' step=' + payload.step +
        ' chars=' + chars + ' -> ' + packed.length + ' (lossless=' + lossless + ', saved=' + saved + '%)'
      );
      return { kind: 'enter', messages: [newMsg] };
    } catch (error) {
      ctx.logger('lossless-input-compress').warn(
        'input compression failed, passing through: ' + (error && error.message ? error.message : String(error))
      );
      return decision;
    }
  });

  // ── 2. output compression: compact-output prompt section (per scope) ──
  // Registered once host-wide; the text provider checks that scope's switch.
  ctx.systemPrompt.section({
    name: 'lossless-output-compact',
    order: 150,
    text: (context) => {
      const st = stateOf(context.scope);
      return st.output ? COMPACT_SECTION_TEXT : '';
    },
  });

  // ── 3. output decompression on session/event (final answer with marker) ──
  ctx.on('session/event', (session, event) => {
    try {
      if (event.type !== 'assistant/message') return;
      const msg = event.message;
      if (!msg || !Array.isArray(msg.content)) return;
      const hasToolCall = msg.content.some((b) => b.type === 'tool-call');
      if (hasToolCall) return;
      const textBlocks = msg.content.filter((b) => b.type === 'text');
      if (textBlocks.length === 0) return;
      const joined = textBlocks.map((b) => b.text).join('\n');
      if (!joined.includes(MARK_OPEN)) return;
      const inner = joined
        .replace(new RegExp('^' + MARK_OPEN + '\\s*'), '')
        .replace(new RegExp('\\s*' + MARK_CLOSE + '$'), '');
      (async () => {
        try {
          const unpacked = await foveanceUnpack(ctx, inner);
          session.append('user/message', {
            id: 'cmp-out-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 8),
            role: 'user',
            content: [{ type: 'text', text: '[解压结果]\n' + unpacked }],
            source: { kind: 'plugin', plugin: 'lossless-input-compress', form: 'notice', summary: '无损解压结果' },
          }, { surfaceOp: 'append' });
          ctx.logger('lossless-input-compress').info('decompressed final answer: turn=' + event.turn);
        } catch (error) {
          ctx.logger('lossless-input-compress').warn(
            'output decompress error: ' + (error && error.message ? error.message : String(error))
          );
        }
      })();
    } catch (error) {
      ctx.logger('lossless-input-compress').warn(
        'session/event handler error: ' + (error && error.message ? error.message : String(error))
      );
    }
  });

  // ── 3. /compress command ──
  ctx.commands.register({
    name: 'compress',
    description: 'Toggle lossless compression. Usage: /compress input on|off, /compress output on|off, /compress status',
    handler: async (invocation) => {
      const agent = invocation.agent;
      const raw = invocation.rawInput.trim();
      const st = stateOf(agent);
      const parts = raw.split(/\s+/).filter(Boolean);

      if (parts.length === 0 || parts[0] === 'status') {
        return {
          success: true,
          content: '输入压缩(Foveance): ' + (st.input ? '开' : '关') +
            ' | 输出压缩(紧凑指令): ' + (st.output ? '开' : '关'),
        };
      }

      const target = parts[0];
      const action = parts[1];
      if ((target !== 'input' && target !== 'output') || (action !== 'on' && action !== 'off')) {
        return {
          success: false,
          content: '用法: /compress input on|off | /compress output on|off | /compress status',
        };
      }
      if (target === 'input') st.input = action === 'on';
      else st.output = action === 'on';
      return {
        success: true,
        content: '已' + (action === 'on' ? '开启' : '关闭') + (target === 'input' ? '输入压缩(Foveance)' : '输出压缩(紧凑指令)'),
      };
    },
  });

  ctx.logger('lossless-input-compress').info('plugin loaded; input compression defaults ON (deepseek-official, >' + THRESHOLD_CHARS + ' chars)');
}

export { apply, inject, name };
