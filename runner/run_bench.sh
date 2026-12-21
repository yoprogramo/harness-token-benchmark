#!/usr/bin/env bash
# Una pasada: HARNESS x TASK(s) x N runs. Cada run: copia fresca del seed,
# proxy propio que registra tokens en <ws>/usage.jsonl y fuerza el modelo de .env,
# harness no interactivo con configuración aislada, validación objetiva y apunte
# en runs/results.jsonl.
#
# La configuración del modelo se lee automáticamente de .env (MODEL_API_ID,
# MODEL_API_URL, MODEL_API_TOKEN). Puedes sobrescribir cualquiera por entorno.
#
# Uso:
#   HARNESS=codex ./runner/run_bench.sh
#   HARNESS=pi TASK=task-2-feature-crossfile RUNS=3 ./runner/run_bench.sh
#   HARNESS=opencode TASK=all RUNS=3 ./runner/run_bench.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/runner/load_env.sh"

HARNESS="${HARNESS:?export HARNESS=codex|pi|opencode|cline|claude-code}"
TASK="${TASK:-task-1-bugfix}"
RUNS="${RUNS:-3}"
PORT="${PORT:-8099}"
MODEL="${MODEL:?Define MODEL_API_ID en .env (o export MODEL=...)}"
UPSTREAM_API_KEY="${UPSTREAM_API_KEY:?Define MODEL_API_TOKEN en .env (o export UPSTREAM_API_KEY=...)}"

# claude code habla el protocolo Anthropic Messages: proxy propio (passthrough
# si el upstream sirve /v1/messages en modo Anthropic) y URL independiente
# (MODEL_ANTHROPIC_URL, con fallback a MODEL_API_URL) para no entrar en conflicto.
case "$HARNESS" in
  claude-code)
    PROXY_SCRIPT="$ROOT/proxy/anthropic_proxy.py"
    ANTHROPIC_UPSTREAM_BASE="${ANTHROPIC_UPSTREAM_BASE:?Define MODEL_ANTHROPIC_URL (o MODEL_API_URL) en .env}"
    ;;
  *)
    PROXY_SCRIPT="$ROOT/proxy/token_proxy.py"
    UPSTREAM_BASE="${UPSTREAM_BASE:?Define MODEL_API_URL en .env (o export UPSTREAM_BASE=...)}"
    ;;
esac

# Preflight: si pytest no está disponible, validate.sh falla EN SILENCIO y
# todos los runs salen 0 aunque el código esté perfecto. (La primera ronda de
# claude-code dio un 0/15 fantasma exactamente por esto.)
if ! resolve_pytest >/dev/null 2>&1; then
  echo "ERROR: pytest no está disponible; validate.sh fallaría en silencio y todos los runs contarían como fallidos." >&2
  echo "Arréglalo con: uv venv .venv && uv pip install pytest --python .venv/bin/python (o export PYTEST=/ruta/a/pytest)" >&2
  exit 1
fi

mkdir -p "$ROOT/runs"

list_tasks() {
  if [[ "$TASK" == "all" ]]; then
    find "$ROOT/tasks" -mindepth 1 -maxdepth 1 -type d -name 'task-*' -printf '%f\n' | sort
  else
    echo "$TASK" | tr ',' '\n'
  fi
}

prepare_harness_config() { # $1=cfg_dir
  local cfg_dir="$1"
  mkdir -p "$cfg_dir"
  case "$HARNESS" in
    pi)
      python3 - "$cfg_dir/models.json" "$PORT" "$MODEL" <<'EOF'
import json, sys
out, port, model = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = {
    "providers": {
        "bench": {
            "baseUrl": f"http://127.0.0.1:{port}/v1",
            "api": "openai-completions",
            "apiKey": "pi",
            "models": [{"id": model}],
        }
    }
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2)
EOF
      ;;
    opencode)
      python3 - "$cfg_dir/opencode.json" "$PORT" "$MODEL" <<'EOF'
import json, sys
out, port, model = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = {
    "$schema": "https://opencode.ai/config.json",
    "provider": {
        "bench": {
            "npm": "@ai-sdk/openai-compatible",
            "name": "bench",
            "options": {
                "baseURL": f"http://127.0.0.1:{port}/v1",
                "apiKey": "opencode",
            },
            "models": {
                model: {"name": model}
            },
        }
    },
}
with open(out, "w", encoding="utf-8") as f:
    json.dump(cfg, f, indent=2)
EOF
      ;;
    cline)
      cline auth -p openai -k cline -m "$MODEL" -b "http://127.0.0.1:$PORT/v1" \
        --config "$cfg_dir" >/dev/null 2>&1 || true
      ;;
    claude-code)
      # sin ficheros de config: se configura por variables de entorno en run_harness
      true
      ;;
  esac
}

run_harness() { # $1=ws  $2=prompt_file  $3=cfg_dir
  local ws="$1" prompt="$2" cfg_dir="$3"
  case "$HARNESS" in
    codex)
      BENCH_KEY=codex codex exec \
        --dangerously-bypass-approvals-and-sandbox \
        --ephemeral \
        --ignore-user-config \
        -C "$ws" \
        -c model_provider=bench \
        -c 'model_providers.bench.name="bench"' \
        -c "model_providers.bench.base_url=\"http://127.0.0.1:$PORT/v1\"" \
        -c 'model_providers.bench.env_key="BENCH_KEY"' \
        -c 'model_providers.bench.wire_api="responses"' \
        -m "$MODEL" "$(cat "$prompt")"
      ;;
    pi)
      (cd "$ws" && pi -p --no-session --agent-dir "$cfg_dir" \
        --model "bench/$MODEL" --api-key pi "$(cat "$prompt")")
      ;;
    opencode)
      (cd "$ws" && OPENCODE_CONFIG="$cfg_dir/opencode.json" \
        opencode run --auto -m "bench/$MODEL" "$(cat "$prompt")")
      ;;
    cline)
      cline -y -c "$ws" --config "$cfg_dir" -P openai -k cline -m "$MODEL" "$(cat "$prompt")"
      ;;
    claude-code)
      (cd "$ws" && \
        ANTHROPIC_BASE_URL="http://127.0.0.1:$PORT" \
        ANTHROPIC_AUTH_TOKEN="claude-code" \
        ANTHROPIC_API_KEY="claude-code" \
        ANTHROPIC_MODEL="$MODEL" \
        ANTHROPIC_DEFAULT_SONNET_MODEL="$MODEL" \
        ANTHROPIC_DEFAULT_HAIKU_MODEL="$MODEL" \
        ANTHROPIC_DEFAULT_OPUS_MODEL="$MODEL" \
        CLAUDE_CODE_MAX_CONTEXT_TOKENS="${MODEL_CONTEXT_TOKENS:-}" \
        CLAUDE_CONFIG_DIR="$cfg_dir" \
        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
        DISABLE_TELEMETRY=1 \
        claude -p "$(cat "$prompt")" --dangerously-skip-permissions --verbose)
      ;;
    *)
      echo "HARNESS='$HARNESS' no soportado (usa: codex, pi, opencode, cline, claude-code)" >&2
      exit 2
      ;;
  esac
}

for current_task in $(list_tasks); do
  if [[ ! -d "$ROOT/tasks/$current_task/seed" ]]; then
    echo "Tarea inexistente: $current_task" >&2
    exit 1
  fi

  for run in $(seq 1 "$RUNS"); do
    ws="$ROOT/runs/$HARNESS/$current_task/run$run"
    cfg_dir="$ROOT/runs/.harness-config/$HARNESS"
    rm -rf "$ws"
    mkdir -p "$(dirname "$ws")"
    cp -r "$ROOT/tasks/$current_task/seed" "$ws"
    # repo git fresco en el workspace: los harness rinden mejor con git y validate.sh puede auditar diffs
    (cd "$ws" && git init -q && git config user.email "bench@local" && git config user.name "bench" && git add -A && git commit -qm "seed $current_task")

    prepare_harness_config "$cfg_dir"

    if [[ "$HARNESS" == "claude-code" ]]; then
      LOG_FILE="$ws/usage.jsonl" LISTEN_PORT="$PORT" \
        MODEL_API_ID="$MODEL" FORCE_MODEL=1 \
        ANTHROPIC_UPSTREAM_BASE="$ANTHROPIC_UPSTREAM_BASE" \
        MODEL_ANTHROPIC_URL="$ANTHROPIC_UPSTREAM_BASE" \
        UPSTREAM_API_KEY="$UPSTREAM_API_KEY" \
        python3 "$PROXY_SCRIPT" &
    else
      LOG_FILE="$ws/usage.jsonl" LISTEN_PORT="$PORT" \
        MODEL_API_ID="$MODEL" FORCE_MODEL=1 \
        UPSTREAM_BASE="$UPSTREAM_BASE" UPSTREAM_API_KEY="$UPSTREAM_API_KEY" \
        python3 "$PROXY_SCRIPT" &
    fi
    proxy=$!
    trap 'kill "$proxy" 2>/dev/null || true' EXIT
    sleep 1

    t0=$(date +%s)
    harness_ok=true
    run_harness "$ws" "$ROOT/tasks/$current_task/prompt.md" "$cfg_dir" || harness_ok=false
    ok=false
    bash "$ROOT/tasks/$current_task/validate.sh" "$ws" >/dev/null 2>&1 && ok=true
    wall=$(( $(date +%s) - t0 ))
    kill "$proxy" 2>/dev/null || true
    trap - EXIT

    python3 - "$ROOT/runs/results.jsonl" "$HARNESS" "$current_task" "$run" "$MODEL" "$harness_ok" "$ok" "$wall" <<'EOF'
import json, sys
out, harness, task, run, model, h_ok, ok, wall = sys.argv[1:]
row = {
    "harness": harness,
    "task": task,
    "run": int(run),
    "model": model,
    "harness_exit": h_ok == "true",
    "ok": ok == "true",
    "wall_s": int(wall),
}
with open(out, "a", encoding="utf-8") as f:
    f.write(json.dumps(row, ensure_ascii=False) + "\n")
EOF
    echo "[$HARNESS/$current_task/run$run] model=$MODEL ok=$ok wall=${wall}s"
  done
done
