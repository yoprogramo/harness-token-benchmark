#!/usr/bin/env bash
# Validación de task-2-feature-crossfile: tests del repo + tests de evaluación.
set -euo pipefail
ws="$1"
TASK_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$TASK_DIR/../.." && pwd)"
source "$ROOT/runner/load_env.sh"
PYTEST="$(resolve_pytest)"

cd "$ws"
"$PYTEST" tests -q > /dev/null 2>&1
PYTHONPATH="$ws" "$PYTEST" "$TASK_DIR/eval_tests/test_eval.py" -q > /dev/null 2>&1
echo "VALIDACION OK: task-2-feature-crossfile"
