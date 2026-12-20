#!/usr/bin/env bash
# Validación de task-3-debug-multiroot: tests sin modificar + eval_tests.
set -euo pipefail
ws="$1"
TASK_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$TASK_DIR/../.." && pwd)"
source "$ROOT/runner/load_env.sh"
PYTEST="$(resolve_pytest)"

cd "$ws"
if [[ -d .git ]] && ! git diff --quiet -- tests/; then
  echo "VALIDACION FALLIDA: los tests originales fueron modificados" >&2
  exit 1
fi

"$PYTEST" tests -q > /dev/null 2>&1
PYTHONPATH="$ws" "$PYTEST" "$TASK_DIR/eval_tests/test_eval.py" -q > /dev/null 2>&1
echo "VALIDACION OK: task-3-debug-multiroot"
