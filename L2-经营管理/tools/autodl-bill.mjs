#!/usr/bin/env node
/**
 * AutoDL 账单自动抓取（看板直连，不再走人工接力）
 *
 * 为什么要抓：AutoDL 是第二官网（mllm_api 通道 + GPU 租用），账单在控制台 Web API，
 * 不在开发者 API 里。文档：data/chenzhengqiu/outbox/autodl-billing-api-20261126.md
 *
 * 鉴权：控制台会话 JWT。取法两种，按序尝试：
 *   ① data/autodl/jwt.txt（0600，整行 eyJ...）
 *   ② 用已登录的浏览器 profile 现场取（page 监听 api/v1 请求头 Authorization + localStorage 兜底）
 * 失效判定：接口返回 code=AuthorizeFailed ⇒ 自动走 ② 刷新一次
 *
 * 产物：
 *   data/autodl/bill.jsonl        逐笔（按 id 去重，追加）
 *   data/autodl/bill-daily.json   按 Asia/Shanghai 日汇总（覆盖写）
 * 退出码：0 成功 / 3 鉴权失败（拿不到 JWT）/ 4 接口异常
 */
import { chromium } from '/home/cx/dptest/tools/browserctl/node_modules/playwright-core/index.mjs';
import fs from 'node:fs';
import path from 'node:path';

const ROOT = '/home/cx/dptest';
const DIR = path.join(ROOT, 'data/autodl');
const JWT_FILE = path.join(DIR, 'jwt.txt');
const JSONL = path.join(DIR, 'bill.jsonl');
const DAILY = path.join(DIR, 'bill-daily.json');
const PROFILES = [path.join(DIR, 'browser-profile'),
  path.join(ROOT, 'reports/browserctl/chrome-profile'),        // 实测这里有 AutoDL 控制台登录态（2026-11-26）
  path.join(ROOT, 'data/chenzhengqiu/autodl/browser-profile')];
const BASE = 'https://www.autodl.com';
const DAYS = Number(process.argv.find(a => a.startsWith('--days='))?.split('=')[1] || 30);

function chromePath() {
  // 版本目录下的子目录名有两种：chrome-linux64（新版）/ chrome-linux（旧版），实测存在哪个用哪个
  const base = '/home/cx/.cache/ms-playwright';
  const dirs = fs.readdirSync(base).filter(x => /^chromium-\d+$/.test(x)).sort((a, b) => b.split('-')[1] - a.split('-')[1]);
  for (const d of dirs) for (const sub of ['chrome-linux64', 'chrome-linux']) {
    const p = path.join(base, d, sub, 'chrome');
    if (fs.existsSync(p)) return p;
  }
  throw new Error('找不到 chromium 可执行文件');
}

async function api(pathname, body, jwt) {
  const r = await fetch(BASE + pathname, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(jwt ? { Authorization: jwt } : {}) },
    body: JSON.stringify(body ?? {}),
  });
  const t = await r.text();
  let j; try { j = JSON.parse(t); } catch { throw new Error(`${pathname} 非 JSON（HTTP ${r.status}）：${t.slice(0, 120)}`); }
  return j;
}

function log(...a) { console.log(...a); }

async function captureJwt() {
  for (const src of PROFILES) {
    if (!fs.existsSync(src)) continue;
    const tmp = fs.mkdtempSync('/tmp/autodl-prof-');
    fs.cpSync(src, tmp, { recursive: true });
    // 复制的 profile 会带上 SingletonLock ⇒ chromium 判定"被别的进程占用"直接退出，必须清掉
    for (const f of ['SingletonLock', 'SingletonSocket', 'SingletonCookie', 'Default/SingletonLock']) {
      try { fs.rmSync(path.join(tmp, f), { force: true }); } catch {}
    }
    let found = null;
    const b = await chromium.launchPersistentContext(tmp, {
      executablePath: chromePath(), headless: true,
      args: ['--no-sandbox', '--disable-blink-features=AutomationControlled'], viewport: { width: 1400, height: 900 },
    });
    try {
      const p = b.pages()[0] || await b.newPage();
      p.on('request', req => {
        const h = req.headers();
        const a = h['authorization'] || h['Authorization'];
        if (!found && a && a.startsWith('eyJ')) found = a;
      });
      await p.goto(BASE + '/console/cost/bill', { waitUntil: 'domcontentloaded', timeout: 45000 }).catch(() => {});
      await p.waitForTimeout(7000);
      if (!found) {
        found = await p.evaluate(() => {
          for (const k of Object.keys(localStorage)) {
            const v = localStorage.getItem(k) || '';
            const m = v.match(/eyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}/);
            if (m) return m[0];
          }
          return null;
        }).catch(() => null);
      }
    } finally { await b.close().catch(() => {}); fs.rmSync(tmp, { recursive: true, force: true }); }
    if (found) { log(`  JWT 取自 profile: ${src.replace(ROOT, '.')}`); return found; }
    log(`  profile 无登录态: ${src.replace(ROOT, '.')}`);
  }
  return null;
}

async function validJwt(jwt) {
  if (!jwt) return false;
  try { const j = await api('/api/v1/bill/list', { page_index: 1, page_size: 1 }, jwt); return j.code === 'Success'; }
  catch { return false; }
}

(async () => {
  fs.mkdirSync(DIR, { recursive: true });
  let jwt = fs.existsSync(JWT_FILE) ? fs.readFileSync(JWT_FILE, 'utf8').trim() : null;
  if (!(await validJwt(jwt))) {
    log('  JWT 缺失或失效 ⇒ 从浏览器 profile 现场取');
    jwt = await captureJwt();
    if (!(await validJwt(jwt))) { console.error('  ❌ 拿不到有效 JWT（登录态失效）⇒ 需要人重新登录 AutoDL 控制台'); process.exit(3); }
    fs.writeFileSync(JWT_FILE, jwt + '\n', { mode: 0o600 });
    log('  ✅ JWT 已刷新写入 data/autodl/jwt.txt');
  }

  // 订单表：order_uuid → order_type（分类要用）
  const orders = {}; let oi = 1, omax = 1;
  do {
    const r = await api('/api/v1/order/list', { page_index: oi, page_size: 100 }, jwt);
    if (r.code !== 'Success') { console.error('  order/list 异常', r.code); process.exit(4); }
    for (const o of r.data.list || []) orders[o.uuid] = o.order_type;
    omax = r.data.max_page || 1; oi++;
  } while (oi <= omax);

  // 逐笔扣费
  const rows = []; let pi = 1, pmax = 1;
  do {
    const r = await api('/api/v1/bill/list', { page_index: pi, page_size: 100 }, jwt);
    if (r.code !== 'Success') { console.error('  bill/list 异常', r.code); process.exit(4); }
    for (const b of r.data.list || []) {
      const dt = b.details || {};
      rows.push({
        id: b.id, created_at: b.created_at, charge_from: dt.charge_from || '', charge_to: dt.charge_to || '',
        asset_yuan: Number(((b.asset || 0) / 1000).toFixed(2)), order_uuid: b.order_uuid || '',
        order_type: orders[b.order_uuid] || 'unknown', note: dt.note || '', bill_type: b.bill_type || '',
      });
    }
    pmax = r.data.max_page || 1; pi++;
  } while (pi <= pmax);

  const cutoff = Date.now() - DAYS * 864e5;
  const keep = rows.filter(r => new Date(r.created_at).getTime() >= cutoff);
  // append-only + 按 id 去重
  const seen = new Set();
  if (fs.existsSync(JSONL)) for (const l of fs.readFileSync(JSONL, 'utf8').split('\n')) {
    if (!l.trim()) continue; try { seen.add(JSON.parse(l).id); } catch {}
  }
  const add = keep.filter(r => !seen.has(r.id)).sort((a, b) => a.created_at.localeCompare(b.created_at));
  if (add.length) fs.appendFileSync(JSONL, add.map(r => JSON.stringify(r)).join('\n') + '\n');

  // 全量（历史 + 新增）汇总
  const all = [];
  if (fs.existsSync(JSONL)) for (const l of fs.readFileSync(JSONL, 'utf8').split('\n')) { if (l.trim()) try { all.push(JSON.parse(l)); } catch {} }
  const days = {};
  for (const r of all) {
    const d = new Date(r.created_at);
    const key = new Date(d.getTime() + 8 * 3600e3).toISOString().slice(0, 10); // Asia/Shanghai 日
    const o = days[key] || (days[key] = { total_yuan: 0, by_type: {}, rows: 0 });
    o.total_yuan = Number((o.total_yuan + r.asset_yuan).toFixed(2));
    o.by_type[r.order_type] = Number(((o.by_type[r.order_type] || 0) + r.asset_yuan).toFixed(2));
    o.rows++;
  }
  fs.writeFileSync(DAILY, JSON.stringify({
    generated: new Date().toISOString(), source: 'POST https://www.autodl.com/api/v1/bill/list',
    note: '按 created_at 的 Asia/Shanghai 日切；金额=asset/1000；order_type 由 order/list 映射',
    days,
  }, null, 2) + '\n');
  log(`  ✅ 抓取完成：接口 ${rows.length} 行 / 窗口内 ${keep.length} / 新增 ${add.length} / 日汇总 ${Object.keys(days).length} 天`);
  const recent = Object.entries(days).sort((a, b) => b[0].localeCompare(a[0])).slice(0, 3);
  for (const [d, v] of recent) log(`     ${d} ¥${v.total_yuan}  ${JSON.stringify(v.by_type)}`);
})().catch(e => { console.error('  ❌', e?.message || e); process.exit(4); });
