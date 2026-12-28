// COG TR2 ④ 机械验收 — 确定性 mock 嵌入服务端
// R-COG-11/12 故障注入用 + 全场景确定性向量（512 维 one-hot：同文本 cos=1，异文本 cos=0）
import http from 'node:http';

const DIM = 512;
function vecFor(text) {
  let h = 2166136261;
  const s = String(text);
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const v = new Array(DIM).fill(0);
  v[Math.abs(h) % DIM] = 1;
  return v;
}

function handler(mode, delayMs) {
  return (req, res) => {
    if (req.method !== 'POST' || !req.url.startsWith('/api/embed')) {
      res.writeHead(404).end();
      return;
    }
    let buf = '';
    req.on('data', (c) => (buf += c));
    req.on('end', () => {
      setTimeout(() => {
        let input = [];
        try {
          input = JSON.parse(buf).input || [];
        } catch {}
        res.writeHead(200, { 'Content-Type': 'application/json' });
        res.end(JSON.stringify({ embeddings: input.map((t) => vecFor(t)) }));
      }, delayMs);
    });
  };
}

http.createServer(handler('fast', 0)).listen(11777, '127.0.0.1');
http.createServer(handler('slow', 320)).listen(11778, '127.0.0.1');
console.log('mock-embed ready: 11777(fast) 11778(slow320ms)');
// 存活时长可用 MOCK_MS 覆盖（默认 1h，保证机群长跑不中途死）
await new Promise((r) => setTimeout(r, Number(process.env.MOCK_MS) || 3600000));
