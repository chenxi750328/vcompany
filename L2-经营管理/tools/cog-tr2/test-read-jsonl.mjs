import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { readJsonl } from './read-jsonl.mjs';

function tmp(content) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'cog-jsonl-'));
  const f = path.join(dir, 't.jsonl');
  fs.writeFileSync(f, content);
  return f;
}

test('正常多行', () => {
  assert.deepEqual(readJsonl(tmp('{"a":1}\n{"b":2}\n')), [{ a: 1 }, { b: 2 }]);
});

test('NUL 洞不连坐', () => {
  const f = tmp('{"id":"ok1"}\n' + '\x00'.repeat(64) + '\n{"id":"ok2"}\n');
  assert.deepEqual(readJsonl(f).map((r) => r.id), ['ok1', 'ok2']);
});

test('文件不存在返回空数组', () => {
  assert.deepEqual(readJsonl('/nonexistent/cog-tr2-jsonl.jsonl'), []);
});
