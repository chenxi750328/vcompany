#!/usr/bin/env node
/**
 * bsk 桥接：把 WSL 内 bsk daemon（127.0.0.1:52800）暴露到 0.0.0.0:52801，
 * 让 Windows 侧的 Chrome 扩展能连上（WSL2 只把 0.0.0.0 绑定的端口转发到 Windows localhost）。
 *
 * 复算：
 *   node tools/browserctl/bridge.mjs            # 前台
 *   从 Windows：Invoke-WebRequest http://127.0.0.1:52801/  → 有响应
 */
import net from "node:net";

const LISTEN = Number(process.env.BSK_BRIDGE_PORT || 52801);
const TARGET_HOST = "127.0.0.1";
const TARGET_PORT = Number(process.env.BSK_DAEMON_PORT || 52800);

const server = net.createServer((client) => {
  const peer = `${client.remoteAddress}:${client.remotePort}`;
  console.log(`[bridge] connection from ${peer}`);
  const upstream = net.connect(TARGET_PORT, TARGET_HOST);
  let bytes = 0;
  client.on("data", (b) => {
    bytes += b.length;
  });
  upstream.on("data", (b) => {
    bytes += b.length;
  });
  client.on("error", () => upstream.destroy());
  upstream.on("error", (e) => {
    console.log(`[bridge] upstream error from ${peer}: ${e.message}`);
    client.destroy();
  });
  client.on("close", () => {
    console.log(`[bridge] closed ${peer} after ${bytes} bytes`);
    upstream.destroy();
  });
  client.pipe(upstream);
  upstream.pipe(client);
});

server.listen(LISTEN, "0.0.0.0", () => {
  console.log(`bsk bridge: 0.0.0.0:${LISTEN} -> ${TARGET_HOST}:${TARGET_PORT}`);
});
