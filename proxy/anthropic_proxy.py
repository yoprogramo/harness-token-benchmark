#!/usr/bin/env python3
"""Proxy passthrough Anthropic para claude code, con registro de uso de tokens.

Requisito: el upstream (motor de inferencia) sirve además el protocolo
Anthropic Messages (/v1/messages). En ese caso NO hace falta traducir nada:

  claude code --(Anthropic /v1/messages)--> este proxy --(Anthropic /v1/messages)--> upstream

El proxy reenvía tal cual (streaming incluido) y solo interviene en dos cosas:

  1. Fuerza el campo `model` saliente a MODEL_API_ID (como token_proxy), para
     que los cinco harness golpeen exactamente el mismo modelo.
  2. Registra en usage.jsonl el `usage` Anthropic que reporta el upstream,
     normalizado al esquema OpenAI que ya consumen los demás harness y
     runner/analyze.py (prompt_tokens / completion_tokens /
     prompt_tokens_details.cached_tokens). El usage Anthropic crudo se guarda
     además en la clave `usage_anthropic` de cada entrada.

Identificación del harness: claude code se configura con
ANTHROPIC_AUTH_TOKEN (Authorization: Bearer ***) o ANTHROPIC_API_KEY
(x-api-key: ***). El valor es el nombre del harness (p. ej. claude-code);
el proxy lo sustituye por MODEL_API_TOKEN contra el upstream.

Endpoints servidos:
  POST /v1/messages              -> passthrough (rewrite de model + log)
  POST /v1/messages/count_tokens -> estimación barata (len/4)
  GET  /v1/models                -> lista Anthropic-style con MODEL_API_ID

Env (se cargan automáticamente desde .env si no están exportadas):
  LISTEN_PORT            (default 8081)
  MODEL_ANTHROPIC_URL    (o ANTHROPIC_UPSTREAM_BASE; si falta, cae a MODEL_API_URL)
  MODEL_API_TOKEN        (o UPSTREAM_API_KEY; obligatorio)
  MODEL_API_ID           (o MODEL; opcional, si se define fuerza el modelo final)
  FORCE_MODEL            (default 1; 0 para no reescribir el campo model)
  LOG_FILE               (default ./usage.jsonl)

Nota de honestidad métrica: el usage llega contado por el propio motor en
formato Anthropic (input_tokens excluye los cacheados; OpenAI los incluye en
prompt_tokens). La normalización los cuadra, pero conviene una pasada de
calibración enviando la misma petición por /v1/chat/completions y
/v1/messages y comparando los totales antes de publicar números.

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
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8081"))
UPSTREAM_URL = str(CFG["anthropic_url"])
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


def extract_anthropic_usage(body: bytes) -> dict | None:
    """Usage Anthropic de una respuesta JSON o de un stream SSE.

    No streaming: `usage` en la raíz. Streaming: message_start lleva el usage
    de entrada y message_delta el final; se fusionan (el delta pisa). El tipo
    de evento se toma del JSON de data y, si falta, de la línea `event:`.
    """
    try:
        obj = json.loads(body)
        if isinstance(obj, dict) and isinstance(obj.get("usage"), dict):
            return dict(obj["usage"])
    except Exception:
        pass
    usage: dict = {}
    current_event = None
    for line in body.split(b"\n"):
        line = line.strip()
        if line.startswith(b"event:"):
            current_event = line[len(b"event:"):].strip().decode("utf-8", "replace")
            continue
        if not line.startswith(b"data:"):
            continue
        try:
            ev = json.loads(line[5:].strip())
        except Exception:
            continue
        if not isinstance(ev, dict):
            continue
        t = ev.get("type") or current_event
        if t == "message_start":
            u = (ev.get("message") or {}).get("usage") or {}
            usage.update(u)
        elif t == "message_delta":
            usage.update(ev.get("usage") or {})
    return dict(usage) if usage else None


def a_usage_to_openai(u: dict) -> dict:
    """Normaliza usage Anthropic al esquema OpenAI que ya usa analyze.py.

    Anthropic: input_tokens EXCLUYE cacheados; cache_read y cache_creation
    se reportan aparte. OpenAI: prompt_tokens INCLUYE los cacheados, que van
    detallados en prompt_tokens_details.cached_tokens.
    """
    inp = u.get("input_tokens") or 0
    cache_read = u.get("cache_read_input_tokens") or 0
    cache_creation = u.get("cache_creation_input_tokens") or 0
    out = {
        "prompt_tokens": inp + cache_read + cache_creation,
        "completion_tokens": u.get("output_tokens") or 0,
    }
    out["total_tokens"] = out["prompt_tokens"] + out["completion_tokens"]
    if cache_read or cache_creation:
        out["prompt_tokens_details"] = {"cached_tokens": cache_read}
    return out


def _harness_from_headers(headers) -> str:
    key = headers.get("x-api-key", "").strip()
    if key:
        return key
    auth = headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return "unknown"


def _upstream_messages_url() -> str:
    return resolve_upstream_url(UPSTREAM_URL, "/v1/messages")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        pass

    # ---------------- GET ----------------

    def do_GET(self):
        if self.path.rstrip("/") in ("/v1/models", "/models"):
            payload = {
                "data": [{
                    "id": MODEL_API_ID,
                    "type": "model",
                    "display_name": MODEL_API_ID,
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                }] if MODEL_API_ID else []
            }
        else:
            payload = {
                "proxy": "anthropic_proxy",
                "upstream": _upstream_messages_url(),
                "model": MODEL_API_ID or None,
                "force_model": FORCE_MODEL,
            }
        body = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ---------------- POST ----------------

    def _send_error(self, status, message):
        body = json.dumps({
            "type": "error",
            "error": {"type": "api_error", "message": message},
        }).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        path = self.path.split("?", 1)[0].rstrip("/")
        if path.endswith("/messages/count_tokens"):
            self._do_count_tokens()
        elif path.endswith("/messages"):
            self._do_messages()
        else:
            self._send_error(404, f"endpoint no soportado: {path}")

    def _do_count_tokens(self):
        length = int(self.headers.get("Content-Length", 0))
        req_body = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(req_body)
        except Exception:
            payload = {}
        approx = max(1, len(json.dumps(payload, ensure_ascii=False)) // 4)
        body = json.dumps({"input_tokens": approx}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _do_messages(self):
        t0 = time.monotonic()
        length = int(self.headers.get("Content-Length", 0))
        req_body = self.rfile.read(length) if length else b"{}"
        harness = _harness_from_headers(self.headers)

        requested_model = "unknown"
        stream = False
        try:
            payload = json.loads(req_body)
            requested_model = str(payload.get("model", "unknown"))
            stream = bool(payload.get("stream", False))
        except Exception:
            self._send_error(400, "request body no es JSON válido")
            return

        # única intervención en el cuerpo: forzar el modelo final
        final_model = requested_model
        if MODEL_API_ID and FORCE_MODEL:
            final_model = MODEL_API_ID
            if payload.get("model") != MODEL_API_ID:
                payload["model"] = MODEL_API_ID
                req_body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        # headers hacia el upstream: mismo protocolo Anthropic, credencial real
        headers = {
            "Content-Type": "application/json",
            "x-api-key": UPSTREAM_API_KEY,
            "Authorization": f"Bearer {UPSTREAM_API_KEY}",
            "anthropic-version": self.headers.get("anthropic-version", "2023-06-01"),
            "Accept": "text/event-stream" if stream else "application/json",
        }
        for k, v in self.headers.items():
            lk = k.lower()
            if (lk in HOP_HEADERS
                    or lk in ("authorization", "content-type", "accept", "x-api-key")):
                continue
            headers[k] = v

        req = urllib.request.Request(
            _upstream_messages_url(), data=req_body, headers=headers, method="POST")

        entry = {
            "harness": harness or "claude-code",
            "model": final_model,
            "path": self.path,
            "status": None,
            "stream": stream,
            "latency_ms": None,
            "usage": None,
            "usage_anthropic": None,
        }
        if requested_model != final_model:
            entry["requested_model"] = requested_model

        try:
            resp = urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            err_body = e.read()
            entry.update({"status": e.code,
                          "latency_ms": int((time.monotonic() - t0) * 1000)})
            log_usage({k: v for k, v in entry.items() if v is not None})
            self.send_response(e.code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err_body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(err_body)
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

        usage_a = extract_anthropic_usage(bytes(acc))
        entry.update({
            "status": status,
            "latency_ms": int((time.monotonic() - t0) * 1000),
        })
        if usage_a:
            entry["usage_anthropic"] = usage_a
            entry["usage"] = a_usage_to_openai(usage_a)
        log_usage({k: v for k, v in entry.items() if v is not None})


if __name__ == "__main__":
    if not UPSTREAM_API_KEY:
        raise SystemExit("Falta MODEL_API_TOKEN (o UPSTREAM_API_KEY) en .env o en el entorno")
    srv = ThreadingHTTPServer(("127.0.0.1", LISTEN_PORT), Handler)
    model_info = f" model={MODEL_API_ID}" if MODEL_API_ID else ""
    print(f"anthropic_proxy (passthrough) escuchando en 127.0.0.1:{LISTEN_PORT} -> "
          f"{_upstream_messages_url()}{model_info} (log: {LOG_FILE})")
    srv.serve_forever()
