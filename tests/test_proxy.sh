#!/usr/bin/env bash
# Prueba end-to-end del proxy contra el mock upstream (sin gastar tokens).
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT=$(pwd)
LOG="$ROOT/tests/usage_test.jsonl"
rm -f "$LOG"

python3 tests/mock_upstream.py & MOCK=$!
LISTEN_PORT=8081 UPSTREAM_BASE=http://localhost:9100/v1 UPSTREAM_API_KEY=sk-test LOG_FILE="$LOG" \
  python3 proxy/token_proxy.py & PROXY=$!
trap "kill $MOCK $PROXY 2>/dev/null" EXIT
sleep 1

BODY_NOSTREAM='{"model":"test-model","stream":false,"messages":[{"role":"user","content":"hola"}]}'
BODY_STREAM='{"model":"test-model","stream":true,"messages":[{"role":"user","content":"hola"}]}'

curl -s http://127.0.0.1:8081/v1/chat/completions -H "Authorization: Bearer codex" \
  -H 'Content-Type: application/json' -d "$BODY_NOSTREAM" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d['choices'][0]['message']['content']=='Hola mundo'; print('no-stream OK')"
curl -s http://127.0.0.1:8081/v1/chat/completions -H "Authorization: Bearer pi" \
  -H 'Content-Type: application/json' -d "$BODY_STREAM" | python3 -c "
import sys
raw = sys.stdin.read()
assert '\"Hola\"' in raw and ' mundo' in raw and '[DONE]' in raw, raw
print('stream OK')"

sleep 0.3
python3 - "$LOG" <<'EOF'
import json, sys
rows = [json.loads(l) for l in open(sys.argv[1])]
assert len(rows) == 2, rows
for r in rows:
    u = r["usage"]
    assert u["prompt_tokens"] == 1234 and u["completion_tokens"] == 567, r
    assert u["prompt_tokens_details"]["cached_tokens"] == 400, r
by = {r["harness"]: r for r in rows}
assert set(by) == {"codex", "pi"}, rows
print("usage.jsonl OK: 2 requests, usage capturado (1234/567, cached=400), harness identificado:", sorted(by))
EOF
