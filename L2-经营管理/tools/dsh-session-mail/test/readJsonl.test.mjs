/**
 * readJsonl 回归测试 —— 2026-10-18 delivered.jsonl 爆炸事故（b6e31e0）防线
 * 事故：整份 try{map(JSON.parse)}catch{return []}，一行 NUL 洞 ⇒ deliveredSet 恒空
 *       ⇒ 每 5 秒全量重投，31,424 条台账仅 4,344 个 id（每条重投 123–144 次）
 * 跑法：cd tools/dsh-session-mail && node --test test/
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { __test__ } from '../lib/index.js';

const { readJsonl } = __test__;

function tmpfile(content) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'smail-test-'));
  const f = path.join(dir, 't.jsonl');
  fs.writeFileSync(f, content);
  return f;
}

test('正常多行全解析', () => {
  const f = tmpfile('{"a":1}\n{"b":2}\n');
  assert.deepEqual(readJsonl(f), [{ a: 1 }, { b: 2 }]);
});

test('事故复现：1689 字节 NUL 洞不连坐整份（2026-10-18 现场形态）', () => {
  const nulHole = '\x00'.repeat(1689); // 整机重启瞬间高频追加留下的一页空洞
  const f = tmpfile('{"id":"ok1"}\n' + nulHole + '\n{"id":"ok2"}\n');
  const rows = readJsonl(f);
  assert.deepEqual(rows.map((r) => r.id), ['ok1', 'ok2'],
    '一行 NUL 坏行绝不允许再让 deliveredSet 漏掉正常 id');
});

test('半行截断（进程被杀写一半）跳过，前后行保留', () => {
  const f = tmpfile('{"id":"ok1"}\n{"id":"brok\n{"id":"ok2"}\n');
  assert.deepEqual(readJsonl(f).map((r) => r.id), ['ok1', 'ok2']);
});

test('文件不存在返回空数组（不抛）', () => {
  assert.deepEqual(readJsonl('/nonexistent/path/x.jsonl'), []);
});

test('空行与纯空白行跳过', () => {
  const f = tmpfile('\n{"a":1}\n   \n{"b":2}\n');
  assert.deepEqual(readJsonl(f), [{ a: 1 }, { b: 2 }]);
});

test('deliveredSet 语义：坏行不得吞掉已投递 id（幂等底线）', () => {
  const f = tmpfile(
    '{"id":"e0918667-0398-43bf-8ac2-e68f1ed6376e","to":"session-x","ts":"2026-10-18T01:03:17.651Z"}\n' +
    '\x00'.repeat(1689) + '\n' +
    '{"id":"1792285393142-90611505","to":"session-y","ts":"2026-10-18T01:24:00.000Z"}\n'
  );
  const ids = new Set(readJsonl(f).map((r) => r.id));
  assert.ok(ids.has('e0918667-0398-43bf-8ac2-e68f1ed6376e'));
  assert.ok(ids.has('1792285393142-90611505'));
  assert.equal(ids.size, 2);
});
