#!/usr/bin/env python3
"""Test end-to-end del proxy Anthropic contra el mock de upstream.

Arranca tests/mock_upstream.py + proxy/anthropic_proxy.py y comprueba:

  1. POST /v1/messages sin stream: traducción completa del request
     (system con cache_control, tools, tool_use/tool_result) y respuesta
     en formato Anthropic con usage traducido.
  2. POST /v1/messages con stream: secuencia de eventos SSE Anthropic
     (message_start, content_block_*, message_delta con usage, message_stop).
  3. POST /v1/messages/count_tokens: 200 con input_tokens.
  4. GET /v1/models: lista Anthropic-style con MODEL_API_ID.
  5. usage.jsonl: entradas con harness=claude-code y usage OpenAI crudo
     (prompt_tokens 1234, cached 400) — lo que consume analyze.py.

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
               MODEL_API_URL=f"http://127.0.0.1:{UPSTREAM_PORT}/v1",
               MODEL_API_TOKEN="mock-key",
               MODEL_API_ID="mock-model",
               FORCE_MODEL="1",
               LOG_FILE=LOG)
    # aislar del .env del repo para que no pise la config del test
    env.pop("MODEL_API_URL", None)
    procs.append(subprocess.Popen(
        [PY, os.path.join(ROOT, "proxy", "anthropic_proxy.py")],
        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    time.sleep(1.0)


def teardown():
    for p in procs:
        p.send_signal(signal.SIGTERM)
    for p in procs:
        p.wait(timeout=5)


def post(path, payload, headers=None, stream=False):
    h = {"Content-Type": "application/json", "x-api-key": "claude-code",
         "anthropic-version": "2023-06-01"}
    h.update(headers or {})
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
    assert out["type"] == "message", out
    assert out["role"] == "assistant"
    assert out["model"] == "mock-model", f"model no forzado: {out['model']}"
    assert out["content"] and out["content"][0]["type"] == "text"
    assert out["content"][0]["text"] == "Hola mundo", out["content"]
    u = out["usage"]
    # mock: prompt 1234 (incluye 400 cacheados) / completion 567
    assert u["input_tokens"] == 834, u
    assert u["cache_read_input_tokens"] == 400, u
    assert u["output_tokens"] == 567, u
    print("OK  no-stream: mensaje Anthropic completo, modelo forzado, usage traducido")


def test_stream():
    raw = post("/v1/messages", anthropic_request(stream=True), stream=True)
    events, current = [], None
    for line in raw.split("\n"):
        line = line.strip()
        if line.startswith("event:"):
            current = line[len("event:"):].strip()
        elif line.startswith("data:") and current:
            events.append((current, json.loads(line[5:].strip())))
    types = [e[0] for e in events]
    assert types[0] == "message_start", types
    assert types[-1] == "message_stop", types
    assert "content_block_start" in types and "content_block_delta" in types, types
    assert "content_block_stop" in types and "message_delta" in types, types
    text = "".join(e["delta"]["text"] for t, e in events
                   if t == "content_block_delta" and e["delta"].get("type") == "text_delta")
    assert text == "Hola mundo", repr(text)
    start = events[0][1]["message"]
    assert start["type"] == "message" and start["role"] == "assistant"
    delta = [e for t, e in events if t == "message_delta"][-1]
    u = delta["usage"]
    assert u["input_tokens"] == 834 and u["output_tokens"] == 567, u
    assert delta["delta"]["stop_reason"] == "end_turn", delta
    print("OK  stream: eventos Anthropic en orden, texto íntegro, usage final en message_delta")


def test_count_tokens():
    out = post("/v1/messages/count_tokens",
               {"model": "claude-sonnet-4-5", "messages": [
                   {"role": "user", "content": "hola"}]})
    assert isinstance(out.get("input_tokens"), int) and out["input_tokens"] > 0, out
    print("OK  count_tokens: estimación devuelta sin error")


def test_models():
    out = get("/v1/models")
    assert out["data"] and out["data"][0]["id"] == "mock-model", out
    print("OK  GET /v1/models: modelo del .env listado en formato Anthropic")


def test_log():
    time.sleep(0.3)
    entries = [json.loads(l) for l in open(LOG, encoding="utf-8")]
    assert len(entries) >= 2, entries
    for e in entries:
        if "path" not in e or "/v1/messages" not in str(e.get("path")):
            continue
        assert e["harness"] == "claude-code", e
        assert e["requested_model"] == "claude-sonnet-4-5", e  # registrado porque difiere
        u = e["usage"]
        assert u["prompt_tokens"] == 1234, e
        assert u["prompt_tokens_details"]["cached_tokens"] == 400, e
        assert u["completion_tokens"] == 567, e
    print("OK  usage.jsonl: harness identificado por key, usage OpenAI crudo del upstream")


def main():
    setup()
    try:
        test_no_stream()
        test_stream()
        test_count_tokens()
        test_models()
        test_log()
        print("\nTODO OK: proxy Anthropic verificado contra el mock upstream")
    finally:
        teardown()


if __name__ == "__main__":
    main()
