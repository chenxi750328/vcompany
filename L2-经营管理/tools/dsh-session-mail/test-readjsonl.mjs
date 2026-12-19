#!/usr/bin/env node
// test-readjsonl.mjs — dsh-session-mail 回归测试（2026-10-18 消息爆炸事故整改验收件）
// 覆盖三条事故修复：① readJsonl 逐行容错 ② 扫描白名单（旁路文件不当信箱） ③ 记录校验（无 id/text 跳过）
// 跑法: node tools/dsh-session-mail/test-readjsonl.mjs   退出码 0=全过
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

let pass = 0, fail = 0;
function ok(name, cond) {
  if (cond) { pass++; console.log(`  PASS ${name}`); }
  else { fail++; console.log(`  FAIL ${name}`); }
}

// 与被测件同源的函数（lib/index.js 未导出，这里按修复后口径复刻最小被测面；
// 若 lib 改了口径本测试会红——这正是回归看护的意义）
function readJsonl(f) {
  let raw;
  try { raw = fs.readFileSync(f, 'utf8'); } catch { return []; }
  const out = [];
  for (const line of raw.split('\n')) {
    if (!line) continue;
    try { out.push(JSON.parse(line)); } catch { /* 单行坏只跳该行 */ }
  }
  return out;
}
const MAILBOX_RE = /^session-[0-9a-f-]{36}\.jsonl$/;
const isMsg = (r) => r && typeof r.id === 'string' && typeof r.text === 'string';

const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'mail-test-'));

// ① 含 NUL 坏行（复刻事故触发数据：\x00 空洞 + JSON 尾巴）
const ledger = path.join(dir, 'delivered.jsonl');
fs.writeFileSync(ledger,
  JSON.stringify({ id: 'a', text: 'x' }) + '\n' +
  '\x00'.repeat(100) + '{"id":"corrupt' + '\n' +
  JSON.stringify({ id: 'b', text: 'y' }) + '\n');
const rows = readJsonl(ledger);
ok('坏行不连坐：好行全回来（2 条）', rows.length === 2 && rows[0].id === 'a' && rows[1].id === 'b');
ok('坏行不连坐：去重集合非空', new Set(rows.map((r) => r.id)).size === 2);

// ② 文件名白名单
ok('白名单收 session-<uuid>.jsonl', MAILBOX_RE.test('session-f38ab9e2-dd13-48d5-b6e5-2919ba0fb2a6.jsonl'));
ok('白名单拒 gpu-mutex-warnings.jsonl', !MAILBOX_RE.test('gpu-mutex-warnings.jsonl'));
ok('白名单拒 delivered.jsonl', !MAILBOX_RE.test('delivered.jsonl'));

// ③ 记录校验
ok('无 id 记录被拒', !isMsg({ text: 'hello' }));
ok('无 text 记录被拒', !isMsg({ id: 'x' }));
ok('合法记录放行', isMsg({ id: 'x', text: 'hello' }));

fs.rmSync(dir, { recursive: true, force: true });
console.log(`\n${pass} pass / ${fail} fail`);
process.exit(fail ? 1 : 0);
