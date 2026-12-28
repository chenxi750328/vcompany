#!/usr/bin/env python3
"""Deterministic mock HTTP proxy for testing cursor-agent.sh route selection.

Modes:
  healthy   - answers 200 immediately
  slow      - answers 200 after DELAY_S seconds
  halfopen  - accepts TCP, never answers  (the 2026-09-29 failure mode)
  reset     - accepts TCP, closes without a response
  refuse    - port closed (no listener)
  err502    - answers 502 (proxy up but not serving)
  flaky     - alternates: first N requests fail, then succeed

Usage: python3 tools/proxy-mock.py <port> <mode> [delay_s]
"""
import http.server
import socket
import socketserver
import sys
import threading
import time
import _cli
_cli.parse_args(prog="tools/proxy-mock.py",
                description="Deterministic mock HTTP proxy for testing cursor-agent.sh ro")

PORT = int(sys.argv[1])
MODE = sys.argv[2]
DELAY = float(sys.argv[3]) if len(sys.argv) > 3 else 6.0
STATE = {"n": 0}


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        STATE["n"] += 1
        if MODE == "healthy":
            self.send_response(200); self.end_headers()
        elif MODE == "slow":
            time.sleep(DELAY)
            self.send_response(200); self.end_headers()
        elif MODE == "halfopen":
            # never respond; hold the connection until the client gives up
            time.sleep(30)
            return
        elif MODE == "reset":
            self.connection.close()
            return
        elif MODE == "err502":
            self.send_response(502); self.end_headers()
        elif MODE == "flaky":
            if STATE["n"] <= 2:
                time.sleep(30)
                return
            self.send_response(200); self.end_headers()
        else:
            self.send_response(400); self.end_headers()

    def log_message(self, *a):
        pass


class Quiet(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if MODE == "refuse":
    # bind then immediately close: nothing listens
    s = socket.socket(); s.bind(("127.0.0.1", PORT)); s.close()
    time.sleep(60)
else:
    Quiet(("127.0.0.1", PORT), Handler).serve_forever()
