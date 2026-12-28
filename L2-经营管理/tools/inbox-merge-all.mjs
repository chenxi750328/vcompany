#!/usr/bin/env node
/** 对全部在编会话执行 /inbox-merge run（cron 每 5 分钟）。已加载的才会真正执行。 */
import { readFileSync, readdirSync, statSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
const HOME = process.env.DSH_HOME || join(homedir(), '.dsh-02')
const base = readFileSync(join(HOME, 'url.txt'), 'utf8').trim()
const roster = JSON.parse(readFileSync('/home/cx/dptest/config/dispatch/roster.json', 'utf8'))
const sids = new Set()
for (const a of roster.ags || []) if (a.session_id) sids.add(a.session_id)

// 2026-11-28 陈小九：归档闸门。DSH 的 archiveSession 只把 id 放进
// workspace.json 的 global.archivedSessionIds，agent/pre-step 会拒绝归档会话的
// LLM 轮次（turn/end reason=blocked），但 commands/execute 不受那道闸门约束。
// 结果：本脚本每 15 分钟仍往已归档会话塞 /inbox-merge run，把 100MB+ 的会话日志
// 整个读进内存（实测老 VP f38ab9e2 112MB、老 CTO cf600dc4 107MB），
// 直接把 DSH 堆顶到 7GB → 整机 OOM。此处按归档集合过滤。
const archived = (() => {
  try {
    const ws = JSON.parse(readFileSync(join(HOME, 'storages', 'workspace.json'), 'utf8'))
    return new Set((ws?.global?.archivedSessionIds) || [])
  } catch { return new Set() }
})()
for (const sid of [...sids]) if (archived.has(sid)) sids.delete(sid)
const r = await fetch(base, { redirect: 'manual' })
const cookie = (r.headers.getSetCookie?.() || []).map(c => c.split(';')[0]).filter(p => p.startsWith('dsh-auth')).join('; ')
const u = new URL(base)
// 2026-11-21：**正在跑 turn 的会话一律跳过**。
// 依据：dsh-rpc list 的 running=true/false。原脚本无脑每 5 分钟往所有会话塞 /inbox-merge run，
// 会话已经悬空在等后端时，注入只是把一个 turn 叠在另一个 turn 上（实测 VP 会话 485 次注入）。
let running = new Set()
try {
  const { execFileSync } = await import('node:child_process')
  const out = execFileSync('node', [join('/home/cx/dptest/tools', 'dsh-rpc.mjs'), 'list'], { encoding: 'utf8', timeout: 20000 })
  for (const line of out.split('\n')) {
    const m = line.match(/^(session-[0-9a-f-]+).*running=true/)
    if (m) running.add(m[1])
  }
} catch { /* 取不到 running 状态就按原行为跑，不阻塞合并 */ }

// 2026-11-21 总裁问：『没有 pending 就不能发命令？』
// 机制事实：session-mail 目录下每个会话一个 jsonl，**没有已读标记**，DSH 也不提供
// "有多少条未投递" 的接口。所以判据用文件指纹（mtime+size）：**邮件文件没变过 ⇒ 一定没有新消息 ⇒ 不发命令**。
// 状态落盘到 /tmp/inbox-merge-state.json，跨 cron 调用保持。
const MAIL_DIR = '/home/cx/.dsh-02/storages/session-mail'
// 2026-11-28：/tmp 每次 WSL 重启都清空 ⇒ 状态丢失 ⇒ 全员重发一次命令（实测 11-26、11-28 各一次）
const STATE = '/home/cx/dptest/reports/.inbox-merge-state.json'
function mailSig(sid) {
  // 命名实测两种：短 8 位（23dae468.jsonl）与全 id；还有工作区级的 --home-cx-dptest--.jsonl
  const short = sid.replace(/^session-/, '').slice(0, 8)
  const keys = []
  try {
    for (const f of readdirSync(MAIL_DIR)) {
      if (f.startsWith(short) || f.startsWith(sid) || f.startsWith('--home-cx-dptest--')) keys.push(f)
    }
  } catch { return null }
  if (!keys.length) return 'none'
  const parts = keys.sort().map(f => {
    try { const st = statSync(join(MAIL_DIR, f)); return f + ':' + st.size + ':' + Math.floor(st.mtimeMs) } catch { return f + ':?' }
  })
  return keys.length + '|' + parts.join(',')
}

let changed = 0, skipped = 0, quiet = 0
let state = {}
try { state = JSON.parse(readFileSync(STATE, 'utf8')) } catch {}
for (const sid of sids) {
  if (running.has(sid)) { skipped++; continue }
  const sig = mailSig(sid)
  if (sig && state[sid] === sig) { quiet++; continue }   // 邮件文件没变 ⇒ 无新消息 ⇒ 不发命令
  state[sid] = sig
  const body = { type: 'client-request', rpcId: 'im-' + Math.random().toString(36).slice(2), method: 'commands/execute',
    payload: { args: { agentId: sid, line: '/inbox-merge run', submittedAttachments: [] } } }
  try {
    const res = await fetch(`http://${u.hostname}:${u.port}/api/commands/execute`, { method: 'POST', headers: { 'content-type': 'application/json', cookie }, body: JSON.stringify(body) })
    const j = await res.json()
    const t = j?.result?.value?.result?.text || ''
    const m = t.match(/next-turn：(\d+) → (\d+)/)
    if (m && m[1] !== m[2]) { changed++; console.log(`${sid.slice(0, 20)} ${m[1]} → ${m[2]}`) }
  } catch { /* skip */ }
}
try { writeFileSync(STATE, JSON.stringify(state)) } catch {}
console.error(`inbox-merge-all: ${changed} 个会话有变化，跳过 ${skipped} 个在跑 turn，${quiet} 个无新邮件不打扰（共 ${sids.size} 个会话（已排除 ${archived.size} 个归档），${new Date().toISOString()}）`)
