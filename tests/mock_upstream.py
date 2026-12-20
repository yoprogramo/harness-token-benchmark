#!/usr/bin/env python3
"""Mock de upstream OpenAI-compatible para probar el proxy sin gastar tokens.

Sirve /v1/chat/completions en dos sabores según el request:
  - stream=false: JSON de respuesta con usage fijo
  - stream=true:  SSE con chunks y un chunk final con usage
Además devuelve en `model` el modelo recibido en el request y comprueba
que no haya rutas duplicadas (/v1/v1/...).
Usage fijo: 1234 prompt / 567 completion (incluye detalle cached_tokens).
"""
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

USAGE = {
    "prompt_tokens": 1234,
    "completion_tokens": 567,
    "total_tokens": 1801,
    "prompt_tokens_details": {"cached_tokens": 400},
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def do_POST(self):
        if "/v1/v1" in self.path:
            err = json.dumps({"error": f"Ruta duplicada: {self.path}"}).encode()
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err)))
            self.end_headers()
            self.wfile.write(err)
            return

        n = int(self.headers.get("Content-Length", 0))
        body = json.loads(self.rfile.read(n) or b"{}")
        received_model = body.get("model", "unknown")

        # Soporte para Responses API (/v1/responses) usado por codex
        if self.path.rstrip("/").endswith("/responses"):
            if "stream_options" in body:
                err = json.dumps({"error": "stream_options no permitido en /v1/responses"}).encode()
                self.send_response(400)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)
                return
            resp_usage = {
                "input_tokens": 1234,
                "output_tokens": 567,
                "total_tokens": 1801,
                "input_tokens_details": {"cached_tokens": 400},
            }
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            ev = {
                "type": "response.completed",
                "response": {
                    "id": "resp_1",
                    "model": received_model,
                    "status": "completed",
                    "output": [],
                    "usage": resp_usage,
                },
            }
            self.wfile.write(f"event: response.completed\ndata: {json.dumps(ev)}\n\n".encode())
            self.wfile.flush()
            return

        include_usage = (body.get("stream_options") or {}).get("include_usage", False)

        if body.get("stream"):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            for delta in ["Hola", " mundo"]:
                chunk = {
                    "id": "c1",
                    "object": "chat.completion.chunk",
                    "model": received_model,
                    "choices": [{"index": 0, "delta": {"content": delta}, "finish_reason": None}],
                }
                self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())
                self.wfile.flush()
            final = {
                "id": "c1",
                "object": "chat.completion.chunk",
                "model": received_model,
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
            }
            if include_usage:
                final["usage"] = USAGE
            self.wfile.write(f"data: {json.dumps(final)}\n\ndata: [DONE]\n\n".encode())
            self.wfile.flush()
        else:
            resp = {
                "id": "x1",
                "object": "chat.completion",
                "model": received_model,
                "choices": [{
                    "index": 0,
                    "message": {"role": "assistant", "content": "Hola mundo"},
                    "finish_reason": "stop",
                }],
                "usage": USAGE,
            }
            out = json.dumps(resp).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", 9100), Handler).serve_forever()
