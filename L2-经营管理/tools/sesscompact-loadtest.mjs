// 用 DSH 自己的校验逻辑加载修正后的热文件
import { readFileSync } from 'node:fs';
import { zstdDecompressSync } from 'node:zlib';

const { Session } = await import('/home/cx/.local/dsh-02/node_modules/@deepseek-ai/dsh-session/lib/index.js');
const { frameRanges } = await import('/home/cx/dptest/reports/design/src/compact-stream.mjs');

const HOT = process.argv[2] || '/home/cx/dptest/tmp/compact-drill/fixed.session.v4.jsonl.zstd';

function decodeAll(path) {
  const buf = readFileSync(path);
  const parts = frameRanges(buf).map((f) => zstdDecompressSync(buf.subarray(f.start, f.end)));
  return Buffer.concat(parts).toString('utf8');
}

const text = decodeAll(HOT);
const lines = text.split('\n').filter((l) => l.trim());
const header = JSON.parse(lines[0]);
const events = lines.slice(1).map((l) => JSON.parse(l));

console.log(`  文件: ${HOT.split('/').pop()}`);
console.log(`  帧数 ${frameRanges(readFileSync(HOT)).length} / 行数 ${lines.length}（1 header + ${events.length} 事件）`);
console.log(`  首事件 seq=${events[0].seq} ${events[0].type}`);
console.log(`  末事件 seq=${events[events.length - 1].seq} ${events[events.length - 1].type}`);
console.log('');

let session;
try {
  session = Session.fromRestore(header.id, events, header, 0, 'detached', []);
  console.log('  ✅ Session.fromRestore 通过（seq 连续 + surface 校验）');
} catch (e) {
  console.log('  ❌ Session.fromRestore 失败: ' + e.message);
  process.exit(1);
}

function probe(name, fn) {
  try {
    const v = fn();
    let d;
    if (Array.isArray(v)) d = `${v.length} 项`;
    else if (v && typeof v === 'object') d = `${Object.keys(v).length} 键`;
    else d = String(v);
    console.log(`  ✅ ${name}: ${d}`);
    return v;
  } catch (e) {
    console.log(`  ❌ ${name}: ${e.message}`);
    return null;
  }
}

probe('session.seq', () => session.seq);
probe('requestHeader()', () => session.requestHeader());
probe('requestContext()', () => session.requestContext());
probe('toolHistory()', () => session.toolHistory());
probe('snapshotEvents()', () => session.snapshotEvents());
probe('ownEvents()', () => session.ownEvents());
const msgs = probe('deriveMessages()', () => session.deriveMessages());
if (msgs) {
  const roles = {};
  for (const m of msgs) roles[m.role] = (roles[m.role] || 0) + 1;
  console.log('     角色分布: ' + JSON.stringify(roles));
}
probe('surface.nodes', () => session.surface.nodes);

console.log('');
try {
  const ev = session.append('session/end-seed', {});
  const expected = session.seq - 1;
  console.log(`  ${ev.seq === expected ? '✅' : '❌'} append: seq=${ev.seq}（期望 ${expected}）`);
} catch (e) {
  console.log('  ❌ append 失败: ' + e.message);
}
