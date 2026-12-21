#!/usr/bin/env bash
# Lanza la comparativa completa: HARNESSES x TASKS x RUNS usando la config de .env,
# y al terminar muestra la tabla comparativa con runner/analyze.py.
#
# Uso:
#   ./runner/run_suite.sh
#   HARNESSES="codex pi opencode cline" TASKS=all RUNS=3 ./runner/run_suite.sh
#   HARNESSES="codex pi" TASKS="task-1-bugfix,task-3-debug-multiroot" RUNS=2 ./runner/run_suite.sh
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
source "$ROOT/runner/load_env.sh"

HARNESSES="${HARNESSES:-codex pi opencode cline}"
TASKS="${TASKS:-all}"
RUNS="${RUNS:-3}"
PORT="${PORT:-8099}"

echo "=== Benchmark suite ==="
echo "Modelo (.env):      ${MODEL:-(sin definir)}"
echo "Upstream OpenAI:    ${UPSTREAM_BASE:-(sin definir)}"
if [[ -n "${MODEL_ANTHROPIC_URL:-}" || "$HARNESSES" == *claude-code* ]]; then
  echo "Upstream Anthropic: ${ANTHROPIC_UPSTREAM_BASE:-(sin definir)}"
fi
echo "Harnesses:          $HARNESSES"
echo "Tareas:             $TASKS"
echo "Runs/combo:         $RUNS"
echo ""

for h in $HARNESSES; do
  echo ">>> Ejecutando harness: $h"
  HARNESS="$h" TASK="$TASKS" RUNS="$RUNS" PORT="$PORT" \
    bash "$ROOT/runner/run_bench.sh"
done

echo ""
echo "=== Resultados ==="
python3 "$ROOT/runner/analyze.py"
