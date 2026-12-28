// 桩冒烟：验证 bundle 能加载、inject 正确、apply 注册到 conversation.input.right
import assert from 'node:assert';
const registrations = [];
globalThis.window = { __ModuleLoader__: { load: (m) => { globalThis.__mod = m; } } };
globalThis.document = { head: { appendChild() {} }, createElement: () => ({ setAttribute() {}, style: {} }) };
await import('./lib/client.js');
const mod = globalThis.__mod;
assert.ok(mod && typeof mod.factory === 'function', 'bundle 必须导出 factory');
const fakeReact = { useState: (v) => [v, () => {}], useEffect: () => {} };
const reactJsxRuntime = { jsx: (t, p) => ({ t, p }), jsxs: (t, p) => ({ t, p }) };
const exportsObj = mod.factory((name) => {
  if (name === 'react') return fakeReact;
  if (name === 'react/jsx-runtime') return reactJsxRuntime;
  throw new Error('未预期的依赖: ' + name);
});
assert.ok(Array.isArray(exportsObj.inject) && exportsObj.inject.includes('slots'), 'inject 必须含 slots');
assert.ok(typeof exportsObj.apply === 'function', '必须有 apply');
exportsObj.apply({ slots: { inject: (n, fn) => { registrations.push(n); fn(); }, register: (meta) => { registrations.push(meta.name + ':' + meta.id); } } });
assert.ok(registrations.some((r) => String(r).includes('conversation.input.right')), '必须注册到 conversation.input.right');
// 渲染冒烟
const Comp = exportsObj.__panels.ContextChip;
const node = Comp({ useSession: (sel) => null });
assert.ok(node && node.t === 'span', '组件应返回 span 根');
console.log('✅ context-chip 桩冒烟通过：inject/apply/register/渲染 OK');

// ── TurnCapNotice：文案条件化（context_full 不得出现"继续"）──
const { TurnCapNotice, capNoticeText, turnCapKind } = exportsObj.__panels;
assert.ok(TurnCapNotice && capNoticeText && turnCapKind, '必须导出 TurnCapNotice/capNoticeText/turnCapKind');
const full = capNoticeText('context_full');
assert.ok(!full.includes('继续'), 'context_full 文案不得出现“继续”，实际: ' + full);
assert.ok(full.includes('新会话') || full.includes('割接'), 'context_full 文案必须给出正确出路');
const mt = capNoticeText('max_tokens');
assert.ok(mt.includes('继续'), 'max_tokens 文案应保留原文案（含“继续”）');
assert.strictEqual(capNoticeText(null), mt, '未知分类必须保守回退到原文案');
assert.strictEqual(turnCapKind({ '1': 'context_full', '2': 'max_tokens' }, 1), 'context_full', '数字 key 也要能取到');
assert.strictEqual(turnCapKind({ '1': 'context_full' }, 3), null, '取不到的回合返回 null');
assert.strictEqual(turnCapKind({}, null), null, 'null 回合返回 null');
// 渲染冒烟：unknown 分支（无 fetch 结算时）必须保守
const vdom = TurnCapNotice({ sessionId: 'session-test', node: { kind: 'turn-max-tokens', data: { turn: 9 }, location: { kind: 'turn', turn: { turn: 9 } } } });
assert.strictEqual(vdom.p['data-turn-cap-kind'], 'unknown', '未取到分类时应为 unknown');
console.log('✅ TurnCapNotice 冒烟通过：context_full 无“继续”、max_tokens/未知保留原文案');
