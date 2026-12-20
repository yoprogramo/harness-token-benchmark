#!/usr/bin/env python3
"""Proxy compatible Anthropic para claude code, con registro de uso de tokens.

Mismo principio que token_proxy.py (medir en el cable), pero hablando el
protocolo Messages de Anthropic hacia el harness y OpenAI hacia el upstream:

  claude code --(Anthropic /v1/messages)--> este proxy --(OpenAI /v1/chat/completions)--> upstream

El proxy TRADUCE en ambas direcciones (requests, respuestas y streaming SSE),
fuerza el modelo final (MODEL_API_ID) y anota en usage.jsonl el `usage` EXACTO
que devuelve el upstream OpenAI — el mismo formato que registra token_proxy,
así runner/analyze.py funciona sin cambios.

Identificación del harness: claude code se configura con
ANTHROPIC_AUTH_TOKEN (Authorization: Bearer ***) o ANTHROPIC_API_KEY
(x-api-key: ***). El valor es el nombre del harness (p. ej. claude-code);
el proxy lo descarta y usa MODEL_API_TOKEN contra el upstream.

Endpoints servidos:
  POST /v1/messages            -> traducido a /v1/chat/completions
  POST /v1/messages/count_tokens -> estimación barata (len/4)
  GET  /v1/models              -> lista Anthropic-style con MODEL_API_ID

Env (se cargan automáticamente desde .env si no están exportadas):
  LISTEN_PORT, MODEL_API_URL, MODEL_API_TOKEN, MODEL_API_ID, FORCE_MODEL,
  LOG_FILE  (mismos significados que en token_proxy.py)

Solo stdlib, sin dependencias.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from env_config import get_model_config, resolve_upstream_url
from token_proxy import extract_usage, HOP_HEADERS

CFG = get_model_config()
LISTEN_PORT = int(os.environ.get("LISTEN_PORT", "8081"))
UPSTREAM_URL = str(CFG["api_url"])
UPSTREAM_API_KEY = str(CFG["api_token"])
MODEL_API_ID = str(CFG["model_id"])
FORCE_MODEL = bool(CFG["force_model"])
LOG_FILE = os.environ.get("LOG_FILE", os.path.join(os.path.dirname(__file__), "usage.jsonl"))

HARNESS_NAME = "claude-code"  # valor esperado en la key ficticia


# --------------------------------------------------------------------------
# Traducción Anthropic -> OpenAI (request)
# --------------------------------------------------------------------------

def _strip_cache_control(obj):
    """Elimina recursivamente los marcadores cache_control (sin equivalente
    en el upstream OpenAI; son parte del protocolo de prompt caching de Anthropic)."""
    if isinstance(obj, dict):
        return {k: _strip_cache_control(v) for k, v in obj.items() if k != "cache_control"}
    if isinstance(obj, list):
        return [_strip_cache_control(x) for x in obj]
    return obj


def a2o_messages(system, messages):
    """Convierte system + messages Anthropic en messages OpenAI."""
    out = []
    if system:
        if isinstance(system, str):
            out.append({"role": "system", "content": system})
        else:
            texts = [b.get("text", "") for b in system if isinstance(b, dict)]
            text = "\n".join(t for t in texts if t)
            if text:
                out.append({"role": "system", "content": text})

    for msg in messages or []:
        role = msg.get("role", "user")
        content = msg.get("content")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue

        texts, tool_uses, tool_results = [], [], []
        for b in content or []:
            if not isinstance(b, dict):
                continue
            t = b.get("type")
            if t == "text":
                texts.append(b.get("text", ""))
            elif t == "tool_use":
                tool_uses.append(b)
            elif t == "tool_result":
                tool_results.append(b)
            elif t == "image":
                # las tareas del benchmark son solo texto; placeholder explícito
                texts.append("[imagen: no soportada por el traductor]")

        if role == "assistant":
            if texts:
                out.append({"role": "assistant", "content": "\n".join(texts)})
            for tu in tool_uses:
                out.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": tu.get("id", "call_1"),
                        "type": "function",
                        "function": {
                            "name": tu.get("name", ""),
                            "arguments": json.dumps(tu.get("input") or {}),
                        },
                    }],
                })
        else:
            # user: tool_result primero (respuesta al tool_call del assistant previo)
            for tr in tool_results:
                c = tr.get("content")
                if isinstance(c, list):
                    c = "\n".join(
                        x.get("text", "") for x in c
                        if isinstance(x, dict) and x.get("type") == "text")
                elif not isinstance(c, str):
                    c = json.dumps(c)
                out.append({
                    "role": "tool",
                    "tool_call_id": tr.get("tool_use_id", ""),
                    "content": c or "",
                })
            if texts:
                out.append({"role": "user", "content": "\n".join(texts)})
    return out


def a2o_tools(tools):
    out = []
    for t in tools or []:
        if not isinstance(t, dict):
            continue
        out.append({
            "type": "function",
            "function": {
                "name": t.get("name", ""),
                "description": t.get("description") or "",
                "parameters": t.get("input_schema") or
                              {"type": "object", "properties": {}},
            },
        })
    return out


_TOOL_CHOICE = {"auto": "auto", "any": "required", "none": "none"}


def a2o_request(payload, final_model):
    payload = _strip_cache_control(payload)
    oai = {
        "model": final_model,
        "messages": a2o_messages(payload.get("system"), payload.get("messages")),
        "max_tokens": payload.get("max_tokens") or 4096,
    }
    tools = a2o_tools(payload.get("tools"))
    if tools:
        oai["tools"] = tools
        tc = payload.get("tool_choice")
        if isinstance(tc, dict) and tc.get("type") == "tool":
            oai["tool_choice"] = {"type": "function", "function": {"name": tc.get("name", "")}}
        elif isinstance(tc, str) and tc in _TOOL_CHOICE:
            oai["tool_choice"] = _TOOL_CHOICE[tc]
    if payload.get("temperature") is not None:
        oai["temperature"] = payload["temperature"]
    if payload.get("top_p") is not None:
        oai["top_p"] = payload["top_p"]
    if payload.get("stop_sequences"):
        oai["stop"] = payload["stop_sequences"]
    if payload.get("stream"):
        oai["stream"] = True
        # imprescindible: el usage llega en un chunk final solo si se pide
        oai["stream_options"] = {"include_usage": True}
    return oai


# --------------------------------------------------------------------------
# Traducción OpenAI -> Anthropic (response)
# --------------------------------------------------------------------------

_STOP_REASON = {
    "stop": "end_turn",
    "tool_calls": "tool_use",
    "function_call": "tool_use",
    "length": "max_tokens",
}


def o2a_usage(usage):
    """usage OpenAI -> usage Anthropic.

    Ojo con la semántica: prompt_tokens (OpenAI) INCLUYE los cacheados;
    input_tokens (Anthropic) los excluye y los reporta aparte.
    El registro de usage.jsonl guarda el usage OpenAI crudo del upstream,
    igual que token_proxy, así que analyze.py no cambia.
    """
    prompt = usage.get("prompt_tokens") or 0
    cached = (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
    return {
        "input_tokens": max(prompt - cached, 0),
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": cached,
        "output_tokens": usage.get("completion_tokens") or 0,
    }


def _tool_calls_to_blocks(tool_calls):
    blocks = []
    for tc in tool_calls or []:
        fn = tc.get("function") or {}
        try:
            inp = json.loads(fn.get("arguments") or "{}")
        except Exception:
            inp = {}
        blocks.append({
            "type": "tool_use",
            "id": tc.get("id", "call_1"),
            "name": fn.get("name", ""),
            "input": inp,
        })
    return blocks


def o2a_message(oai_resp, model):
    choice = (oai_resp.get("choices") or [{}])[0]
    msg = choice.get("message") or {}
    content = []
    if isinstance(msg.get("content"), str) and msg["content"]:
        content.append({"type": "text", "text": msg["content"]})
    content.extend(_tool_calls_to_blocks(msg.get("tool_calls")))
    return {
        "id": "msg_" + (oai_resp.get("id") or "1").replace("chatcmpl-", ""),
        "type": "message",
        "role": "assistant",
        "model": model,
        "content": content,
        "stop_reason": _STOP_REASON.get(choice.get("finish_reason"), "end_turn"),
        "stop_sequence": None,
        "usage": o2a_usage(oai_resp.get("usage") or {}),
    }


# --------------------------------------------------------------------------
# Streaming: OpenAI chunks -> eventos Anthropic
# --------------------------------------------------------------------------

def _fmt(event_type, data):
    data = dict(data)
    data["type"] = event_type
    return f"event: {event_type}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class StreamTranslator:
    """Convierte la secuencia de chunks chat.completion.chunk en eventos
    del stream SSE de Anthropic (message_start, content_block_*, message_delta,
    message_stop)."""

    def __init__(self, model):
        self.model = model
        self.msg_id = "msg_proxy_%d" % int(time.time() * 1000)
        self.block_index = -1
        self.open_kind = None
        self.tool_blocks = {}   # index openai tool_call -> block_index
        self.usage = {}
        self.stop_reason = "end_turn"

    def start(self):
        message = {
            "id": self.msg_id,
            "type": "message",
            "role": "assistant",
            "model": self.model,
            "content": [],
            "stop_reason": None,
            "stop_sequence": None,
            "usage": {
                "input_tokens": 0,
                "cache_creation_input_tokens": 0,
                "cache_read_input_tokens": 0,
                "output_tokens": 0,
            },
        }
        return _fmt("message_start", {"message": message})

    def _close_block(self, pieces):
        if self.block_index >= 0 and self.open_kind is not None:
            pieces.append(_fmt("content_block_stop", {"index": self.block_index}))
            self.open_kind = None

    def feed(self, chunk):
        pieces = []
        try:
            choices = chunk.get("choices") or []
            choice = choices[0] if choices else {}
        except Exception:
            choice = {}
        delta = choice.get("delta") or {}
        if chunk.get("usage"):
            self.usage = chunk["usage"]
        fr = choice.get("finish_reason")
        if fr:
            self.stop_reason = _STOP_REASON.get(fr, "end_turn")

        c = delta.get("content")
        if c:
            if self.open_kind != "text":
                self._close_block(pieces)
                self.block_index += 1
                self.open_kind = "text"
                pieces.append(_fmt("content_block_start", {
                    "index": self.block_index,
                    "content_block": {"type": "text", "text": ""},
                }))
            pieces.append(_fmt("content_block_delta", {
                "index": self.block_index,
                "delta": {"type": "text_delta", "text": c},
            }))

        for tc in delta.get("tool_calls") or []:
            idx = tc.get("index", 0)
            fn = tc.get("function") or {}
            if idx not in self.tool_blocks:
                self._close_block(pieces)
                self.block_index += 1
                self.tool_blocks[idx] = self.block_index
                self.open_kind = "tool"
                pieces.append(_fmt("content_block_start", {
                    "index": self.block_index,
                    "content_block": {
                        "type": "tool_use",
                        "id": tc.get("id") or "toolu_%d" % idx,
                        "name": fn.get("name") or "",
                        "input": {},
                    },
                }))
            arg = fn.get("arguments")
            if arg:
                pieces.append(_fmt("content_block_delta", {
                    "index": self.tool_blocks[idx],
                    "delta": {"type": "input_json_delta", "partial_json": arg},
                }))
        return "".join(pieces)

    def finish(self):
        pieces = []
        self._close_block(pieces)
        pieces.append(_fmt("message_delta", {
            "delta": {"stop_reason": self.stop_reason, "stop_sequence": None},
            "usage": o2a_usage(self.usage),
        }))
        pieces.append(_fmt("message_stop", {}))
        return "".join(pieces)


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------

def log_usage(entry: dict) -> None:
    entry["ts"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")


def _harness_from_headers(headers):
    key = headers.get("x-api-key", "").strip()
    if key:
        return key
    auth = headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return "unknown"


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
                "upstream": UPSTREAM_URL,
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
        try:
            payload = json.loads(req_body)
            requested_model = str(payload.get("model", "unknown"))
        except Exception:
            self._send_error(400, "request body no es JSON válido")
            return

        final_model = MODEL_API_ID if (MODEL_API_ID and FORCE_MODEL) else requested_model
        oai_req = a2o_request(payload, final_model)
        stream = bool(oai_req.get("stream"))

        # request hacia el upstream (OpenAI)
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {UPSTREAM_API_KEY}",
            "Accept": "text/event-stream" if stream else "application/json",
        }
        for k, v in self.headers.items():
            lk = k.lower()
            if (lk in HOP_HEADERS or lk in ("authorization", "content-type", "accept")
                    or lk == "x-api-key" or lk.startswith("anthropic-")):
                continue
            headers[k] = v

        url = resolve_upstream_url(UPSTREAM_URL, "/v1/chat/completions")
        req = urllib.request.Request(
            url, data=json.dumps(oai_req, ensure_ascii=False).encode("utf-8"),
            headers=headers, method="POST")

        entry = {
            "harness": harness or HARNESS_NAME,
            "model": final_model,
            "path": self.path,
            "requested_model": requested_model if requested_model != final_model else None,
            "latency_ms": None,
            "usage": None,
        }
        try:
            resp = urllib.request.urlopen(req, timeout=600)
        except urllib.error.HTTPError as e:
            err = e.read()[:2000].decode("utf-8", "replace")
            entry.update({
                "status": e.code,
                "latency_ms": int((time.monotonic() - t0) * 1000),
            })
            log_usage({k: v for k, v in entry.items() if v is not None})
            self._send_error(e.code, f"upstream: {err}")
            return

        entry["status"] = resp.status
        if stream:
            self._relay_stream(resp, entry, t0, final_model)
        else:
            self._relay_json(resp, entry, t0, final_model)

    # -- no streaming: JSON Anthropic completo --

    def _relay_json(self, resp, entry, t0, model):
        body = resp.read()
        resp.close()
        entry["latency_ms"] = int((time.monotonic() - t0) * 1000)
        entry["usage"] = extract_usage(body)
        try:
            oai = json.loads(body)
            out = json.dumps(o2a_message(oai, model), ensure_ascii=False).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)
        except Exception:
            self._send_error(502, "respuesta del upstream no interpretable")
        log_usage({k: v for k, v in entry.items() if v is not None})

    # -- streaming: traducción chunk a chunk en vivo --

    def _relay_stream(self, resp, entry, t0, model):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Connection", "close")
        self.end_headers()

        tr = StreamTranslator(model)
        acc = bytearray()
        sse_buf = bytearray()
        try:
            self.wfile.write(tr.start().encode())
            self.wfile.flush()
            while True:
                chunk = resp.read(4096)
                if not chunk:
                    break
                acc += chunk
                sse_buf += chunk
                # procesar eventos SSE completos del upstream conforme llegan
                while True:
                    sep = sse_buf.find(b"\n\n")
                    if sep < 0:
                        break
                    raw = bytes(sse_buf[:sep])
                    del sse_buf[:sep + 2]
                    for line in raw.split(b"\n"):
                        line = line.strip()
                        if not line.startswith(b"data:"):
                            continue
                        data = line[5:].strip()
                        if data == b"[DONE]":
                            continue
                        try:
                            oai_chunk = json.loads(data)
                        except Exception:
                            continue
                        out = tr.feed(oai_chunk)
                        if out:
                            self.wfile.write(out.encode())
                            self.wfile.flush()
            tail = tr.finish()
            self.wfile.write(tail.encode())
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # el harness cortó: ya registraremos el usage acumulado
        finally:
            resp.close()

        entry["stream"] = True
        entry["latency_ms"] = int((time.monotonic() - t0) * 1000)
        # usage: el que reporta el upstream (extract sobre el stream completo)
        entry["usage"] = extract_usage(bytes(acc)) or {}
        log_usage({k: v for k, v in entry.items() if v is not None})


if __name__ == "__main__":
    if not UPSTREAM_API_KEY:
        raise SystemExit("Falta MODEL_API_TOKEN (o UPSTREAM_API_KEY) en .env o en el entorno")
    srv = ThreadingHTTPServer(("127.0.0.1", LISTEN_PORT), Handler)
    model_info = f" model={MODEL_API_ID}" if MODEL_API_ID else ""
    print(f"anthropic_proxy escuchando en 127.0.0.1:{LISTEN_PORT} -> {UPSTREAM_URL}{model_info} (log: {LOG_FILE})")
    srv.serve_forever()
