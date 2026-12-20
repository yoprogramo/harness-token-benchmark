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

        # Modo Anthropic (/v1/messages): para probar anthropic_proxy (claude code).
        # El request debe llegar SIN traducir: formato Anthropic puro.
        if self.path.rstrip("/").endswith("/messages"):
            assert isinstance(body.get("system"), (str, list)), "system no llegó en formato Anthropic"
            sys_blocks = body.get("system") if isinstance(body.get("system"), list) else []
            assert any("cache_control" in b for b in sys_blocks), "cache_control fue eliminado (no es passthrough)"
            if body.get("tools"):
                assert "input_schema" in body["tools"][0], "tools llegaron traducidos a OpenAI"
            anth_usage = {
                "input_tokens": 834,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 400,
                "output_tokens": 567,
            }
            if body.get("stream"):
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Connection", "close")
                self.end_headers()
                events = [
                    ("message_start", {"message": {
                        "id": "msg_mock1", "type": "message", "role": "assistant",
                        "model": received_model, "content": [], "stop_reason": None,
                        "stop_sequence": None,
                        "usage": dict(anth_usage, output_tokens=1)}}),
                    ("content_block_start", {"index": 0,
                                             "content_block": {"type": "text", "text": ""}}),
                    ("content_block_delta", {"index": 0,
                                             "delta": {"type": "text_delta", "text": "Hola"}}),
                    ("content_block_delta", {"index": 0,
                                             "delta": {"type": "text_delta", "text": " mundo"}}),
                    ("content_block_stop", {"index": 0}),
                    ("message_delta", {"delta": {"stop_reason": "end_turn",
                                                 "stop_sequence": None},
                                       "usage": anth_usage}),
                    ("message_stop", {}),
                ]
                for t, d in events:
                    d = dict(d)
                    d["type"] = t  # el API real de Anthropic también lo duplica en data
                    self.wfile.write(f"event: {t}\ndata: {json.dumps(d)}\n\n".encode())
                    self.wfile.flush()
                return
            resp = {
                "id": "msg_mock1", "type": "message", "role": "assistant",
                "model": received_model,
                "content": [{"type": "text", "text": "Hola mundo"}],
                "stop_reason": "end_turn", "stop_sequence": None,
                "usage": anth_usage,
            }
            out = json.dumps(resp).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
            return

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
