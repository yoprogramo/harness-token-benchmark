#!/usr/bin/env python3
"""Proxy OpenAI-compatible con registro de uso de tokens (JSONL).

Idea central del benchmark: no fiarse de la telemetría de cada harness
(cada uno la reporta distinto, o no la reporta). Todos los harness apuntan
a este proxy y él reenvía al upstream real (OpenRouter, servidor propio, etc.)
y anota el `usage` EXACTO que devuelve el proveedor en cada request.

Identificación del harness: cada harness se configura con una API key
ficticia que es su nombre (p.ej. Authorization: Bearer opencode).
El proxy descarta esa key y usa MODEL_API_TOKEN (o UPSTREAM_API_KEY) contra el upstream.

Además, si MODEL_API_ID está definido (en .env o en el entorno) y FORCE_MODEL!=0,
el proxy reescribe el campo `model` del body JSON saliente para garantizar que
TODOS los harness golpeen exactamente el mismo modelo final en el upstream.

Env (se cargan automáticamente desde .env si no están exportadas):
  LISTEN_PORT      (default 8080)
  MODEL_API_URL    (o UPSTREAM_BASE; default http://localhost:9100/v1)
  MODEL_API_TOKEN  (o UPSTREAM_API_KEY; obligatorio)
  MODEL_API_ID     (o MODEL; opcional, si se define fuerza el modelo final)
  FORCE_MODEL      (default 1; 0 para no reescribir el campo model)
  LOG_FILE         (default ./usage.jsonl)

Solo stdlib, sin dependencias.
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from env_config import get_model_config, resolve_upstream_url

CFG = get_model_config()
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8080"))
UPSTREAM_URL = str(CFG["api_url"])
UPSTREAM_API_KEY = str(CFG["api_token"])
MODEL_API_ID = str(CFG["model_id"])
FORCE_MODEL = bool(CFG["force_model"])
LOG_FILE = os.environ.get("LOG_FILE", os.path.join(os.path.dirname(__file__), "usage.jsonl"))

HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization",
    "te", "trailers", "transfer-encoding", "upgrade", "host", "content-length",
    "accept-encoding",
}


def log_usage(entry: dict) -> None:
    entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _find_usage_in_obj(obj: object) -> dict | None:
    if not isinstance(obj, dict):
        return None
    if isinstance(obj.get("usage"), dict):
        return obj["usage"]
    resp = obj.get("response")
    if isinstance(resp, dict) and isinstance(resp.get("usage"), dict):
        return resp["usage"]
    return None


def extract_usage(body: bytes) -> dict | None:
    """Saca el último objeto 'usage' de una respuesta JSON o de un stream SSE.

    Soporta tanto Chat Completions (`usage` en raíz) como Responses API
    (`response.usage` en eventos `response.completed` / `response.incomplete`).
    """
    usage = None
    # 1) JSON normal
    try:
        usage = _find_usage_in_obj(json.loads(body))
    except Exception:
        pass
    if usage:
        return usage
    # 2) SSE: data: {...}\n\n — quedarnos con el último chunk que traiga usage
    for m in re.finditer(rb"data: (.+?)(?:\n\n|\r\n\r\n|\n$)", body, flags=re.S):
        try:
            found = _find_usage_in_obj(json.loads(m.group(1)))
            if found:
                usage = found
        except Exception:
            continue
    return usage


def rewrite_request_body(req_body: bytes, req_path: str = "") -> tuple[bytes, str, str, bool]:
    """Inspecciona y normaliza el JSON del request.

    - Fuerza `model` a MODEL_API_ID cuando FORCE_MODEL está activo.
    - Asegura `stream_options.include_usage = True` cuando `stream=True` en
      endpoints `/chat/completions` (Responses API no usa `stream_options`).
    Devuelve: (nuevo_body, final_model, requested_model, stream).
    """
    requested_model = "unknown"
    final_model = MODEL_API_ID or "unknown"
    stream = False
    if not req_body:
        return req_body, final_model, requested_model, stream

    try:
        payload = json.loads(req_body)
    except Exception:
        return req_body, final_model, requested_model, stream

    if not isinstance(payload, dict):
        return req_body, final_model, requested_model, stream

    requested_model = str(payload.get("model", "unknown"))
    stream = bool(payload.get("stream", False))
    modified = False

    if MODEL_API_ID and FORCE_MODEL:
        if payload.get("model") != MODEL_API_ID:
            payload["model"] = MODEL_API_ID
            modified = True
        final_model = MODEL_API_ID
    else:
        final_model = requested_model

    is_chat_completions = req_path.split("?", 1)[0].rstrip("/").endswith("/chat/completions")
    if stream and is_chat_completions:
        stream_opts = payload.get("stream_options")
        if not isinstance(stream_opts, dict):
            payload["stream_options"] = {"include_usage": True}
            modified = True
        elif not stream_opts.get("include_usage"):
            stream_opts["include_usage"] = True
            modified = True

    if modified:
        req_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return req_body, final_model, requested_model, stream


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

        req_body, model, requested_model, stream = rewrite_request_body(req_body, self.path)

        # reconstruir request hacia el upstream
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {UPSTREAM_API_KEY}",
            "Accept": "text/event-stream" if stream else "application/json",
        }
        for k, v in self.headers.items():
            if k.lower() not in HOP_HEADERS and k.lower() not in ("authorization", "content-type", "accept"):
                headers[k] = v

        url = resolve_upstream_url(UPSTREAM_URL, self.path)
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
            entry = {
                "harness": harness,
                "model": model,
                "path": self.path,
                "status": e.code,
                "latency_ms": int((time.monotonic() - t0) * 1000),
                "usage": None,
            }
            if requested_model != model:
                entry["requested_model"] = requested_model
            log_usage(entry)
            return

        status = resp.status
        out_headers = {
            k: v for k, v in resp.headers.items()
            if k.lower() not in HOP_HEADERS and k.lower() != "content-length"
        }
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
        entry = {
            "harness": harness,
            "model": model,
            "path": self.path,
            "status": status,
            "stream": stream,
            "latency_ms": int((time.monotonic() - t0) * 1000),
            "usage": usage,
        }
        if requested_model != model:
            entry["requested_model"] = requested_model
        log_usage(entry)

    def do_GET(self):
        if self.path.rstrip("/") in ("/v1/models", "/models"):
            models = (
                [{"id": MODEL_API_ID, "object": "model", "owned_by": "bench"}]
                if MODEL_API_ID else []
            )
            payload = {"object": "list", "data": models}
        else:
            payload = {
                "proxy": "token_proxy",
                "upstream": UPSTREAM_URL,
                "model": MODEL_API_ID or None,
                "force_model": FORCE_MODEL,
            }
        body = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    if not UPSTREAM_API_KEY:
        raise SystemExit("Falta MODEL_API_TOKEN (o UPSTREAM_API_KEY) en .env o en el entorno")
    srv = ThreadingHTTPServer(("127.0.0.1", LISTEN_PORT), Handler)
    model_info = f" model={MODEL_API_ID}" if MODEL_API_ID else ""
    print(f"token_proxy escuchando en 127.0.0.1:{LISTEN_PORT} -> {UPSTREAM_URL}{model_info} (log: {LOG_FILE})")
    srv.serve_forever()
