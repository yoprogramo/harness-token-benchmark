#!/usr/bin/env python3
"""Proxy OpenAI-compatible con registro de uso de tokens (JSONL).

Idea central del benchmark: no fiarse de la telemetría de cada harness
(cada uno la reporta distinto, o no la reporta). Todos los harness apuntan
a este proxy y él reenvía al upstream real (OpenRouter, Z.AI, etc.) y
anota el `usage` EXACTO que devuelve el proveedor en cada request.

Identificación del harness: cada harness se configura con una API key
ficticia que es su nombre (p.ej. Authorization: Bearer opencode).
El proxy descarta esa key y usa UPSTREAM_API_KEY contra el upstream.

Env:
  LISTEN_PORT      (default 8080)
  UPSTREAM_BASE    (default http://localhost:9100/v1)  base URL del upstream
  UPSTREAM_API_KEY (obligatorio)  key real contra el upstream
  LOG_FILE         (default ./usage.jsonl)

Solo stdlib, sin dependencias.
"""
import json
import os
import re
import time
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8080"))
UPSTREAM_BASE = os.environ.get("UPSTREAM_BASE", "http://localhost:9100/v1").rstrip("/")
UPSTREAM_API_KEY = os.environ.get("UPSTREAM_API_KEY", "")
LOG_FILE = os.environ.get("LOG_FILE", os.path.join(os.path.dirname(__file__), "usage.jsonl"))

HOP_HEADERS = {"connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
               "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
               "accept-encoding"}


def log_usage(entry: dict) -> None:
    entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(LOG_FILE, "a") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def extract_usage(body: bytes) -> dict | None:
    """Saca el último objeto 'usage' de una respuesta JSON o de un stream SSE."""
    usage = None
    # 1) JSON normal
    try:
        data = json.loads(body)
        if isinstance(data, dict) and isinstance(data.get("usage"), dict):
            usage = data["usage"]
    except Exception:
        pass
    if usage:
        return usage
    # 2) SSE: data: {...}\n\n — quedarnos con el último chunk que traiga usage
    for m in re.finditer(rb"data: (.+?)(?:\n\n|\r\n\r\n|\n$)", body, flags=re.S):
        try:
            chunk = json.loads(m.group(1))
            if isinstance(chunk, dict) and isinstance(chunk.get("usage"), dict):
                usage = chunk["usage"]
        except Exception:
            continue
    return usage


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # silenciar log de acceso por defecto
        pass

    def do_POST(self):
        t0 = time.monotonic()
        length = int(self.headers.get("Content-Length", 0))
        req_body = self.rfile.read(length) if length else b""

        harness = "unknown"
        auth = self.headers.get("Authorization", "")
        if auth.lower().startswith("bearer "):
            harness = auth[7:].strip() or "unknown"
        model = "unknown"
        try:
            model = json.loads(req_body).get("model", "unknown")
        except Exception:
            pass
        stream = False
        try:
            stream = bool(json.loads(req_body).get("stream", False))
        except Exception:
            pass

        # reconstruir request hacia el upstream
        headers = {"Content-Type": "application/json",
                   "Authorization": f"Bearer {UPSTREAM_API_KEY}",
                   "Accept": "text/event-stream" if stream else "application/json"}
        for k, v in self.headers.items():
            if k.lower() not in HOP_HEADERS and k.lower() not in ("authorization", "content-type", "accept"):
                headers[k] = v

        url = f"{UPSTREAM_BASE}{self.path}"
        req = urllib.request.Request(url, data=req_body, headers=headers, method="POST")
        try:
            resp = urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            err_body = e.read()
            self.send_response(e.code)
            self.send_header("Content-Length", str(len(err_body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(err_body)
            log_usage({"harness": harness, "model": model, "path": self.path,
                       "status": e.code, "latency_ms": int((time.monotonic() - t0) * 1000),
                       "usage": None})
            return

        status = resp.status
        out_headers = {k: v for k, v in resp.headers.items()
                       if k.lower() not in HOP_HEADERS and k.lower() != "content-length"}
        self.send_response(status)
        self.send_header("Connection", "close")
        for k, v in out_headers.items():
            self.send_header(k, v)
        self.end_headers()

        # passthrough en vivo acumulando para capturar el usage
        acc = bytearray()
        while True:
            chunk = resp.read(4096)
            if not chunk:
                break
            acc += chunk
            try:
                self.wfile.write(chunk)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                break
        resp.close()

        usage = extract_usage(bytes(acc))
        entry = {"harness": harness, "model": model, "path": self.path, "status": status,
                 "stream": stream, "latency_ms": int((time.monotonic() - t0) * 1000),
                 "usage": usage}
        log_usage(entry)

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        body = json.dumps({"proxy": "token_proxy", "upstream": UPSTREAM_BASE}).encode()
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    if not UPSTREAM_API_KEY:
        raise SystemExit("Falta UPSTREAM_API_KEY en el entorno")
    srv = ThreadingHTTPServer(("127.0.0.1", LISTEN_PORT), Handler)
    print(f"token_proxy escuchando en 127.0.0.1:{LISTEN_PORT} -> {UPSTREAM_BASE} (log: {LOG_FILE})")
    srv.serve_forever()
