const http = require('http');
http.createServer((req, res) => {
  req.resume();
  setTimeout(() => {
    res.writeHead(200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify({ embeddings: [[0.01, 0.02]] }));
  }, 350);
}).listen(11888, '127.0.0.1', () => console.log('bh-ok'));
