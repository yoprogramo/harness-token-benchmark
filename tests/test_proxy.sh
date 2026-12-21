#!/usr/bin/env bash
# Prueba end-to-end del proxy contra el mock upstream (sin gastar tokens).
# Verifica: streaming, no-streaming, captura de usage, identificación de harness,
# normalización de MODEL_API_URL completo (/v1/chat/completions), inyección de
# stream_options.include_usage y forzado de MODEL_API_ID.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
LOG="$(mktemp -t usage_test.XXXXXX.jsonl)"
rm -f "$LOG"

FORCED_MODEL="test-org/forced-model-from-env"

python3 tests/mock_upstream.py & MOCK=$!
LISTEN_PORT=8081 \
  MODEL_API_URL=http://localhost:9100/v1/chat/completions \
  MODEL_ANTHROPIC_URL=http://127.0.0.1:1/anthropic-no-debe-usarse \
  MODEL_API_TOKEN=sk-test \
  MODEL_API_ID="$FORCED_MODEL" \
  LOG_FILE="$LOG" \
  python3 proxy/token_proxy.py & PROXY=$!
trap "kill $MOCK $PROXY 2>/dev/null; rm -f '$LOG'" EXIT
sleep 1

# 1) GET /v1/models debe anunciar el modelo de MODEL_API_ID
curl -s http://127.0.0.1:8081/v1/models | python3 -c "
import json, sys
d = json.load(sys.stdin)
assert d['object'] == 'list' and d['data'][0]['id'] == '$FORCED_MODEL', d
print('/v1/models OK')"

BODY_NOSTREAM='{"model":"otro-modelo-cualquiera","stream":false,"messages":[{"role":"user","content":"hola"}]}'
BODY_STREAM='{"model":"alias-harness","stream":true,"messages":[{"role":"user","content":"hola"}]}'

# 2) POST sin stream: debe reescribir model -> FORCED_MODEL y no duplicar /v1
curl -s http://127.0.0.1:8081/v1/chat/completions -H "Authorization: Bearer codex" \
  -H 'Content-Type: application/json' -d "$BODY_NOSTREAM" | python3 -c "
import json, sys
d = json.load(sys.stdin)
assert d['choices'][0]['message']['content'] == 'Hola mundo', d
assert d['model'] == '$FORCED_MODEL', d
print('no-stream + force model OK')"

# 3) POST con stream (sin stream_options): el proxy inyecta include_usage y recibe usage
curl -s http://127.0.0.1:8081/v1/chat/completions -H "Authorization: Bearer pi" \
  -H 'Content-Type: application/json' -d "$BODY_STREAM" | python3 -c "
import sys
raw = sys.stdin.read()
assert '\"Hola\"' in raw and ' mundo' in raw and '[DONE]' in raw, raw
assert '$FORCED_MODEL' in raw, raw
print('stream + include_usage + force model OK')"

# 4) POST /v1/responses (Responses API usado por codex): no inyecta stream_options y captura response.usage
BODY_RESPONSES='{"model":"otro","stream":true,"input":"hola"}'
curl -s http://127.0.0.1:8081/v1/responses -H "Authorization: Bearer codex-resp" \
  -H 'Content-Type: application/json' -d "$BODY_RESPONSES" | python3 -c "
import sys
raw = sys.stdin.read()
assert 'response.completed' in raw and '$FORCED_MODEL' in raw, raw
print('responses API SSE + force model OK')"

sleep 0.3
python3 - "$LOG" "$FORCED_MODEL" <<'EOF'
import json, sys
log_path, forced_model = sys.argv[1], sys.argv[2]
rows = [json.loads(l) for l in open(log_path, encoding="utf-8")]
assert len(rows) == 3, rows
for r in rows:
    assert r["model"] == forced_model, r
    assert "requested_model" in r, r
    u = r["usage"]
    in_tok = u.get("prompt_tokens", u.get("input_tokens"))
    out_tok = u.get("completion_tokens", u.get("output_tokens"))
    cached = (u.get("prompt_tokens_details") or u.get("input_tokens_details") or {}).get("cached_tokens")
    assert in_tok == 1234 and out_tok == 567 and cached == 400, r
by = {r["harness"]: r for r in rows}
assert set(by) == {"codex", "pi", "codex-resp"}, rows
print("usage.jsonl OK: 3 requests (chat + stream + responses), modelo forzado:", forced_model)
EOF

# 4) Unit test de resolve_upstream_url para todos los formatos de URL
python3 - <<'EOF'
import sys
sys.path.insert(0, "proxy")
from env_config import resolve_upstream_url

assert resolve_upstream_url("https://api.example.com/v1/chat/completions", "/v1/chat/completions") == "https://api.example.com/v1/chat/completions"
assert resolve_upstream_url("https://api.example.com/v1/chat/completions", "/chat/completions") == "https://api.example.com/v1/chat/completions"
assert resolve_upstream_url("https://api.example.com/v1/chat/completions", "/v1/models") == "https://api.example.com/v1/models"
assert resolve_upstream_url("http://localhost:9100/v1", "/v1/chat/completions") == "http://localhost:9100/v1/chat/completions"
assert resolve_upstream_url("https://openrouter.ai/api/v1", "/v1/chat/completions") == "https://openrouter.ai/api/v1/chat/completions"
assert resolve_upstream_url("https://openrouter.ai/api/v1", "/chat/completions") == "https://openrouter.ai/api/v1/chat/completions"
print("resolve_upstream_url OK")
EOF
