#!/usr/bin/env bash
# dsh-02-web：启动 DSH 0.2 并行实例，把「带 token 的访问 URL」落到固定文件。
#
# 三条都是实测踩出来的：
#  1) 0.2 的 Web 用**每次启动新生成的 launch token** 换浏览器 cookie；不带 token 访问（含页面本身）
#     一律 HTTP 401（老版 0.1 不这样），很容易误判成"端口连不上"。cookie 种下后长期有效
#     （实测跨重启仍 200），所以只有首次需要 token。
#  2) **不要用管道 / 进程替换 `>(tee)`**：2026-10-01 实测那样会在 systemd 停止单元后留下
#     **孤儿 dsh 继续占着端口**，导致单元每次启动都 EADDRINUSE 崩溃重启（而端口又确实在服务，
#     所以外表看起来一切正常，极难发现）。这里让 dsh 直接作为子进程，退出码与生命周期都归 systemd。
#  3) **退出码必须落盘**：曾经静默退出、事后无从判断；现在写进 $LOG。
set -uo pipefail

DSH_HOME_DIR="${DSH_HOME:-/home/cx/.dsh-02}"
PORT="${DSH02_PORT:-3081}"
URL_FILE="$DSH_HOME_DIR/url.txt"
LOG="$DSH_HOME_DIR/web.log"
DSH_BIN="${DSH02_BIN:-/home/cx/.local/dsh-02/node_modules/.bin/dsh}"

export DSH_HOME="$DSH_HOME_DIR"
mkdir -p "$DSH_HOME_DIR"
rm -f "$URL_FILE"
echo "=== dsh-02-web starting at $(date '+%F %T') (pid $$) port $PORT ===" >> "$LOG"

# 直接子进程（无管道）：输出进日志文件，systemd 能可靠地连带杀掉它
"$DSH_BIN" web --host 127.0.0.1 --port "$PORT" --no-open >> "$LOG" 2>&1 &
DSH_PID=$!

# 轮询日志抓 URL（最多 60s）；抓到后同时写文件 + 回显到 journal
for _ in $(seq 1 120); do
  if grep -q 'token=' "$LOG" 2>/dev/null; then
    URL=$(grep -oE 'http://[^ ]*token=[A-Za-z0-9_-]+' "$LOG" | tail -1)
    printf '%s\n' "$URL" > "$URL_FILE"
    printf '%s\n' "$URL"          # 进 journal，方便 journalctl 直接看
    break
  fi
  kill -0 "$DSH_PID" 2>/dev/null || break
  sleep 0.5
done

wait "$DSH_PID"; CODE=$?
echo "dsh-02-web: dsh exited with code $CODE at $(date '+%F %T')" >> "$LOG"
exit "$CODE"
