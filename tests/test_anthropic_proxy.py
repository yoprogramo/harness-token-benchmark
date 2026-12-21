#!/usr/bin/env python3
"""Test end-to-end del proxy Anthropic (passthrough) contra el mock de upstream.

El mock sirve /v1/messages en formato Anthropic (stream y no-stream) y
VERIFICA que el request le llega sin traducir (system como lista con
cache_control, tools con input_schema): eso es lo que garantiza que el proxy
es passthrough puro. Este test comprueba además:

  1. POST /v1/messages sin stream: respuesta Anthropic tal cual del upstream,
     con el model forzado a MODEL_API_ID.
  2. POST /v1/messages con stream: eventos SSE reenviados verbatim.
  3. POST /v1/messages/count_tokens: respondido localmente por el proxy.
  4. GET /v1/models: lista Anthropic-style con MODEL_API_ID.
  5. usage.jsonl: entradas con harness=claude-code, usage normalizado al
     esquema OpenAI (prompt_tokens 1234 = 834 input + 400 cacheados,
     completion 567) y usage_anthropic crudo preservado.

Uso: python3 tests/test_anthropic_proxy.py
"""
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
UPSTREAM_PORT = 9100
PROXY_PORT = 8081
LOG = os.path.join(tempfile.mkdtemp(prefix="anthro_test_"), "usage.jsonl")

procs = []


def setup():
    procs.append(subprocess.Popen(
        [PY, os.path.join(ROOT, "tests", "mock_upstream.py")],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    env = dict(os.environ,
               LISTEN_PORT=str(PROXY_PORT),
               MODEL_API_URL="http://127.0.0.1:1/openai-no-debe-usarse",
               MODEL_ANTHROPIC_URL=f"http://127.0.0.1:{UPSTREAM_PORT}/v1/messages",
               MODEL_API_TOKEN="mock-key",
               MODEL_API_ID="mock-model",
               FORCE_MODEL="1",
               LOG_FILE=LOG)
    env.pop("UPSTREAM_BASE", None)
    env.pop("ANTHROPIC_UPSTREAM_BASE", None)
    procs.append(subprocess.Popen(
        [PY, os.path.join(ROOT, "proxy", "anthropic_proxy.py")],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(1.0)


def teardown():
    for p in procs:
        p.send_signal(signal.SIGTERM)
    for p in procs:
        p.wait(timeout=5)


def post(path, payload, stream=False):
    h = {"Content-Type": "application/json", "x-api-key": "claude-code",
         "anthropic-version": "2023-06-01"}
    req = urllib.request.Request(
        f"http://127.0.0.1:{PROXY_PORT}{path}",
        data=json.dumps(payload).encode(), headers=h, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        if stream:
            return r.read().decode()
        return json.load(r)


def get(path):
    with urllib.request.urlopen(f"http://127.0.0.1:{PROXY_PORT}{path}", timeout=10) as r:
        return json.load(r)


def anthropic_request(stream=False):
    return {
        "model": "claude-sonnet-4-5",  # el proxy debe forzarlo a mock-model
        "max_tokens": 1024,
        "system": [{"type": "text", "text": "Eres un asistente de pruebas.",
                    "cache_control": {"type": "ephemeral"}}],
        "messages": [
            {"role": "user", "content": "Llama a la herramienta para saber el tiempo."},
            {"role": "assistant", "content": [
                {"type": "tool_use", "id": "toolu_1", "name": "get_weather",
                 "input": {"city": "Madrid"}}]},
            {"role": "user", "content": [
                {"type": "tool_result", "tool_use_id": "toolu_1",
                 "content": [{"type": "text", "text": "Soleado, 12C"}]},
                {"type": "text", "text": "Ahora respóndeme."}]},
        ],
        "tools": [{
            "name": "get_weather",
            "description": "Tiempo actual",
            "input_schema": {"type": "object",
                             "properties": {"city": {"type": "string"}}},
        }],
        "temperature": 0.2,
        "stream": stream,
    }


def test_no_stream():
    out = post("/v1/messages", anthropic_request())
    # passthrough: la respuesta es la del mock, tal cual
    assert out["type"] == "message" and out["role"] == "assistant", out
    assert out["content"][0]["text"] == "Hola mundo", out
    assert out["model"] == "mock-model", f"model no forzado: {out['model']}"
    assert out["usage"]["input_tokens"] == 834, out
    assert out["usage"]["cache_read_input_tokens"] == 400, out
    assert out["usage"]["output_tokens"] == 567, out
    print("OK  no-stream: respuesta Anthropic verbatim del upstream, modelo forzado")


def test_stream():
    raw = post("/v1/messages", anthropic_request(stream=True), stream=True)
    events, current = [], None
    for line in raw.split("\n"):
        line = line.strip()
        if line.startswith("event:"):
            current = line[len("event:"):].strip()
        elif line.startswith("data:") and current:
            events.append((current, json.loads(line[5:].strip())))
    types = [t for t, _ in events]
    # passthrough: la secuencia de eventos del mock, reenviada tal cual
    assert types == ["message_start", "content_block_start", "content_block_delta",
                     "content_block_delta", "content_block_stop", "message_delta",
                     "message_stop"], types
    text = "".join(e["delta"]["text"] for t, e in events
                   if t == "content_block_delta")
    assert text == "Hola mundo", repr(text)
    delta = [e for t, e in events if t == "message_delta"][-1]
    assert delta["usage"]["output_tokens"] == 567, delta
    assert delta["delta"]["stop_reason"] == "end_turn", delta
    print("OK  stream: eventos SSE reenviados verbatim (misma secuencia que el upstream)")


def test_count_tokens():
    out = post("/v1/messages/count_tokens",
               {"model": "claude-sonnet-4-5", "messages": [
                   {"role": "user", "content": "hola"}]})
    assert isinstance(out.get("input_tokens"), int) and out["input_tokens"] > 0, out
    print("OK  count_tokens: respondido localmente por el proxy")


def test_models():
    out = get("/v1/models")
    assert out["data"] and out["data"][0]["id"] == "mock-model", out
    print("OK  GET /v1/models: modelo del .env listado en formato Anthropic")


def test_log():
    time.sleep(0.3)
    entries = [json.loads(l) for l in open(LOG, encoding="utf-8")]
    assert len(entries) >= 2, entries
    for e in entries:
        if "/v1/messages" not in str(e.get("path")):
            continue
        assert e["harness"] == "claude-code", e
        assert e["requested_model"] == "claude-sonnet-4-5", e  # registrado porque difiere
        assert e["model"] == "mock-model", e
        # usage normalizado al esquema OpenAI que consume analyze.py
        u = e["usage"]
        assert u["prompt_tokens"] == 1234, e          # 834 input + 400 cacheados
        assert u["prompt_tokens_details"]["cached_tokens"] == 400, e
        assert u["completion_tokens"] == 567, e
        # el usage Anthropic crudo también viaja en la entrada
        assert e["usage_anthropic"]["input_tokens"] == 834, e
        assert e["usage_anthropic"]["cache_read_input_tokens"] == 400, e
    print("OK  usage.jsonl: usage Anthropic normalizado a OpenAI + crudo preservado")


def test_url_resolution():
    sys.path.insert(0, os.path.join(ROOT, "proxy"))
    from env_config import resolve_upstream_url

    assert resolve_upstream_url(
        "https://api.example.com/v1/messages", "/v1/messages"
    ) == "https://api.example.com/v1/messages"
    assert resolve_upstream_url(
        "https://api.example.com/anthropic/messages", "/v1/messages"
    ) == "https://api.example.com/anthropic/messages"
    assert resolve_upstream_url(
        "https://api.example.com/v1", "/v1/messages"
    ) == "https://api.example.com/v1/messages"
    assert resolve_upstream_url(
        "https://api.example.com/v1/chat/completions", "/v1/messages"
    ) == "https://api.example.com/v1/messages"
    print("OK  resolve_upstream_url: MODEL_ANTHROPIC_URL sin duplicar rutas")


def main():
    test_url_resolution()
    setup()
    try:
        test_no_stream()
        test_stream()
        test_count_tokens()
        test_models()
        test_log()
        print("\nTODO OK: proxy Anthropic (passthrough) verificado contra el mock upstream")
    finally:
        teardown()


if __name__ == "__main__":
    main()
