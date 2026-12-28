#!/usr/bin/env python3
"""emb-server.py - OpenAI 兼容的本地 embedding 服务（fastembed + bge-small-zh-v1.5, ONNX, CPU）

端点:
  GET  /health
  GET  /v1/models
  POST /v1/embeddings   {"input": "text" | ["a","b"], "model": "..."}

常驻内存单例模型，多线程处理请求。
"""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.environ.setdefault("HF_HUB_OFFLINE", "1")

MODEL = os.environ.get("EMB_MODEL", "BAAI/bge-small-zh-v1.5")
PORT = int(os.environ.get("EMB_PORT", "8094"))
DIMS = int(os.environ.get("EMB_DIMS", "512"))

_lock = threading.Lock()
_model = None


def model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        _model = TextEmbedding(MODEL)
    return _model


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("content-length") or 0)
        if not n:
            return {}
        return json.loads(self.rfile.read(n).decode("utf-8"))

    def do_GET(self):
        if self.path.startswith("/health"):
            try:
                model()
                return self._send(200, {"ok": True, "model": MODEL, "dims": DIMS})
            except Exception as e:
                return self._send(500, {"ok": False, "error": str(e)})
        if self.path.startswith("/v1/models"):
            return self._send(200, {
                "object": "list",
                "data": [{"id": MODEL, "object": "model", "owned_by": "local-fastembed"}],
            })
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self.path.startswith("/v1/embeddings"):
            return self._send(404, {"error": "not found"})
        try:
            data = self._body()
        except Exception as e:
            return self._send(400, {"error": {"message": "bad json: %s" % e}})

        inp = data.get("input")
        if isinstance(inp, str):
            texts = [inp]
        elif isinstance(inp, list):
            texts = [str(x) for x in inp]
        else:
            return self._send(400, {"error": {"message": "input must be string or array"}})

        if not texts:
            return self._send(400, {"error": {"message": "empty input"}})

        try:
            with _lock:
                vecs = list(model().embed(texts))
            out = []
            total_tokens = 0
            for i, v in enumerate(vecs):
                emb = [float(x) for x in v]
                out.append({"object": "embedding", "index": i, "embedding": emb})
                total_tokens += max(1, len(texts[i]) // 3)
            return self._send(200, {
                "object": "list",
                "data": out,
                "model": MODEL,
                "usage": {"prompt_tokens": total_tokens, "total_tokens": total_tokens},
            })
        except Exception as e:
            return self._send(500, {"error": {"message": str(e)[:300]}})


def main():
    import _cli
    _cli.parse_args(prog="tools/emb-server.py",
                    description="emb-server.py - OpenAI 兼容的本地 embedding 服务（fastembed + bge-sm")
    print("emb-server: model=%s port=%d dims=%d" % (MODEL, PORT, DIMS), flush=True)
    model()  # 预热
    print("emb-server: model warm, listening on 127.0.0.1:%d" % PORT, flush=True)
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    srv.serve_forever()


if __name__ == "__main__":
    main()

