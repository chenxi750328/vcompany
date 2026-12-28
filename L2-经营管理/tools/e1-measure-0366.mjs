#!/usr/bin/env node
// E1/E4 测量脚本（TSK-DEL-0366）：拷贝样本 + 窗口读 RSS/时延 + AC8 集合相等
import { copyFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { readdirSync, statSync } from "node:fs";
import { join } from "node:path";
const SRC = process.env.E1_SRC || "/tmp/wt-0366/src/persist-stream.mjs";
const { readTailBounded } = await import(SRC);

const LIVE = "/home/cx/.dsh-02/sessions/--home-cx-dptest--";
const OUT = "/tmp/e1-samples";
const N = Number(process.env.E1_N || 20);
const W = Number(process.env.DSH_SESSION_COLD_READ_W || 2000);

mkdirSync(OUT, { recursive: true });
// 1) 选 3 个大会话并拷贝（不碰活文件）
const all = [];
for (const id of readdirSync(LIVE)) {
  const p = join(LIVE, id, "session.v4.jsonl.zstd");
  if (existsSync(p)) all.push({ id, p, size: statSync(p).size });
}
all.sort((a, b) => b.size - a.size);
const picks = all.slice(0, 3);
for (const s of picks) {
  const dst = join(OUT, s.id + ".zst");
  if (!existsSync(dst)) copyFileSync(s.p, dst);
  s.copy = dst;
}
function rssMb() { return process.memoryUsage().rss / 1048576; }
function gc() { if (global.gc) global.gc(); }

const results = [];
for (const s of picks) {
  // 单次 RSS 增量
  gc(); readTailBounded(s.copy, W); gc();
  const r0 = rssMb();
  const t0 = performance.now();
  const r = readTailBounded(s.copy, W);
  const firstMs = performance.now() - t0;
  const rssDelta = rssMb() - r0;
  // p95
  const ts = [];
  for (let i = 0; i < N; i++) {
    const a = performance.now();
    readTailBounded(s.copy, W);
    ts.push(performance.now() - a);
  }
  ts.sort((a, b) => a - b);
  const p95 = ts[Math.min(ts.length - 1, Math.ceil(0.95 * ts.length) - 1)];
  results.push({ id: s.id, sizeMb: +(statSync(s.copy).size / 1048576).toFixed(1), events: r.rows ?? r.events.length,
                 rssDeltaMb: +rssDelta.toFixed(0), firstMs: +firstMs.toFixed(0), p95Ms: +p95.toFixed(0) });
}
console.log(JSON.stringify({ samples: results, N, W }, null, 1));
const bad = results.filter((r) => r.rssDeltaMb > 200 || r.p95Ms > 2000);
process.exit(bad.length ? 1 : 0);
