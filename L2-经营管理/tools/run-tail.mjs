#!/usr/bin/env node
// run-tail.mjs — RUN 层结果读取（P0-4）：从网关 session/event 流实时取事件，不读会话文件
// 用法: node tools/run-tail.mjs --session <sid> [--ms 20000] [--arg session|sessionId|request]
import { readFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { randomUUID } from 'node:crypto'

const HOME = process.env.DSH_HOME || join(homedir(), '.dsh-02')
const argv = process.argv.slice(2)
const opt = { ms: 20000, arg: 'session' }
for (let i = 0; i < argv.length; i++) {
  if (argv[i] === '--session') opt.session = argv[++i]
  else if (argv[i] === '--ms') opt.ms = Number(argv[++i])
  else if (argv[i] === '--arg') opt.arg = argv[++i]
  else if (argv[i] === '--endpoint') opt.endpoint = argv[++i]
}
if (!opt.session) { console.error('需要 --session'); process.exit(4) }

const urlTxt = readFileSync(join(HOME, 'url.txt'), 'utf8').trim()
const token = new URL(urlTxt).searchParams.get('token')
const base = new URL(urlTxt)

// 取 cookie（网关用 Set-Cookie 下发 dsh-auth-*）
let cookie = ''
try {
  const r = await fetch(urlTxt, { redirect: 'manual' })
  const sc = r.headers.getSetCookie ? r.headers.getSetCookie() : []
  cookie = sc.map(c => c.split(';')[0]).join('; ')
} catch {}

const wsUrl = `ws://${base.host}/api/remote.mux${token ? `?token=${encodeURIComponent(token)}` : ''}`
const ws = new WebSocket(wsUrl, cookie ? { headers: { Cookie: cookie } } : undefined)
const streamId = randomUUID()
let got = 0
const timer = setTimeout(() => { console.log(JSON.stringify({ done: true, events: got })); process.exit(0) }, opt.ms)

ws.addEventListener('open', () => {
  const args = opt.arg === 'session' ? { session: opt.session }
    : opt.arg === 'sessionId' ? { sessionId: opt.session }
    : { request: { session: opt.session } }
  const payload = { type: 'open', streamId, endpoint: opt.endpoint || 'session/event', payload: { args } }
  ws.send(JSON.stringify(payload))
  console.error('[ws] open sent', JSON.stringify(payload).slice(0, 200))
})
ws.addEventListener('message', ev => {
  const txt = typeof ev.data === 'string' ? ev.data : Buffer.from(ev.data).toString('utf8')
  got++
  console.log(txt.length > 4000 ? txt.slice(0, 4000) + '…' : txt)
})
ws.addEventListener('error', e => { console.error('[ws] error', e.message || e.type); clearTimeout(timer); process.exit(5) })
ws.addEventListener('close', () => { clearTimeout(timer); console.log(JSON.stringify({ done: true, events: got })) })
