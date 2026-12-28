// 逐行读 jsonl。一行坏只跳过该行，不能让整份 map(JSON.parse) 抛掉。
// 同类事故：2026-10-18 delivered.jsonl 一行 NUL 洞把已投递集合清空。
import { existsSync, readFileSync } from 'node:fs';

export function readJsonl(file) {
  if (!file || !existsSync(file)) return [];
  let raw;
  try { raw = readFileSync(file, 'utf8'); } catch { return []; }
  const out = [];
  for (const line of raw.split('\n')) {
    const s = line.trim();
    if (!s) continue;
    try { out.push(JSON.parse(s)); } catch { /* skip this one line */ }
  }
  return out;
}
