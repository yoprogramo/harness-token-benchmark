#!/usr/bin/env bash
# Una pasada: HARNESS x TASK x N runs. Cada run: copia fresca del seed,
# proxy propio que registra tokens en <ws>/usage.jsonl, harness no interactivo,
# validación objetiva y apunte en runs/results.jsonl.
#
# Uso:
#   export MODEL=claude-sonnet-4-5   # id del modelo EN EL UPSTREAM
#   export UPSTREAM_BASE=https://openrouter.ai/api/v1
#   export UPSTREAM_API_KEY=sk-or-...
#   HARNESS=codex TASK=task-1-bugfix RUNS=3 ./run_bench.sh
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HARNESS="${HARNESS:?export HARNESS=pi|codex (los demas: ver README)}"
TASK="${TASK:-task-1-bugfix}"
RUNS="${RUNS:-3}"
MODEL="${MODEL:?export MODEL=<id-del-modelo-en-el-upstream>}"
PORT="${PORT:-8099}"
UPSTREAM_BASE="${UPSTREAM_BASE:?export UPSTREAM_BASE=...}"
UPSTREAM_API_KEY="${UPSTREAM_API_KEY:?export UPSTREAM_API_KEY=...}"
mkdir -p "$ROOT/runs"

run_harness() { # $1=ws  $2=prompt_file
  local ws="$1" prompt="$2"
  case "$HARNESS" in
    codex)
      BENCH_KEY=codex codex exec --full-auto -C "$ws" \
        -c model_provider=bench \
        -c 'model_providers.bench.name="bench"' \
        -c "model_providers.bench.base_url=\"http://127.0.0.1:$PORT/v1\"" \
        -c 'model_providers.bench.env_key="BENCH_KEY"' \
        -c 'model_providers.bench.wire_api="chat"' \
        -m "$MODEL" "$(cat "$prompt")"
      ;;
    pi)
      # Requiere la entrada "bench" en models.json (ver README, sección "Configurar cada harness")
      (cd "$ws" && pi -p --no-session -nc --model "bench/$MODEL" --api-key pi "$(cat "$prompt")")
      ;;
    # opencode)
    #   (cd "$ws" && opencode run -m bench/$MODEL "$(cat "$prompt")")
    #   # con opencode.json apuntando bench.baseUrl al proxy
    # cline)
    #   cline chat --auto --workspace "$ws" ... # config de proveedor OpenAI-compatible
    # claude-code)
    #   No habla OpenAI: necesita LiteLLM o claude-code-router delante (ver README)
    *) echo "HARNESS='$HARNESS' sin entrada en run_bench.sh; edítalo (ver README)" >&2; exit 2 ;;
  esac
}

for run in $(seq 1 "$RUNS"); do
  ws="$ROOT/runs/$HARNESS/$TASK/run$run"
  rm -rf "$ws"; mkdir -p "$(dirname "$ws")"
  cp -r "$ROOT/tasks/$TASK/seed" "$ws"
  # repo git fresco en el workspace: los harness rinden mejor con git
  (cd "$ws" && git init -q && git add -A && git commit -qm "seed $TASK")

  LOG_FILE="$ws/usage.jsonl" LISTEN_PORT="$PORT" \
    UPSTREAM_BASE="$UPSTREAM_BASE" UPSTREAM_API_KEY="$UPSTREAM_API_KEY" \
    python3 "$ROOT/proxy/token_proxy.py" &
  proxy=$!
  sleep 1

  t0=$(date +%s)
  harness_ok=true
  run_harness "$ws" "$ROOT/tasks/$TASK/prompt.md" || harness_ok=false
  ok=false
  bash "$ROOT/tasks/$TASK/validate.sh" "$ws" >/dev/null 2>&1 && ok=true
  wall=$(( $(date +%s) - t0 ))
  kill "$proxy" 2>/dev/null || true

  printf '{"harness":"%s","task":"%s","run":%s,"harness_exit":%s,"ok":%s,"wall_s":%s}\n' \
    "$HARNESS" "$TASK" "$run" "$harness_ok" "$ok" "$wall" >> "$ROOT/runs/results.jsonl"
  echo "[$HARNESS/$TASK/run$run] ok=$ok wall=${wall}s"
done
