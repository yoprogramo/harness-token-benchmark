#!/usr/bin/env bash
# Validación de task-4-refactor-architecture: test_billing.py intacto + tests + eval_tests.
set -euo pipefail
ws="$1"
TASK_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$TASK_DIR/../.." && pwd)"
source "$ROOT/runner/load_env.sh"
PYTEST="$(resolve_pytest)"

cd "$ws"
if [[ -d .git ]] && ! git diff --quiet -- tests/test_billing.py; then
  echo "VALIDACION FALLIDA: tests/test_billing.py fue modificado" >&2
  exit 1
fi

"$PYTEST" tests -q > /dev/null 2>&1
PYTHONPATH="$ws" "$PYTEST" "$TASK_DIR/eval_tests/test_eval.py" -q > /dev/null 2>&1
echo "VALIDACION OK: task-4-refactor-architecture"
