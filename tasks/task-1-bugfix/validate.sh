#!/usr/bin/env bash
# Validación de task-1-bugfix: exit 0 solo si TODOS los tests pasan.
# Uso: validate.sh <dir_workspace>  (el workspace contiene la copia del repo)
set -euo pipefail
ws="$1"
cd "$ws"
PYTEST="$HOME/Projects/harness-token-benchmark/.venv/bin/pytest"
"$PYTEST" tests -q > /dev/null 2>&1
echo "VALIDACION OK: 12/12 tests pasan"
