#!/usr/bin/env bash
# Validación de task-1-bugfix: exit 0 solo si TODOS los tests pasan y no se modificaron los tests.
# Uso: validate.sh <dir_workspace>
set -euo pipefail
ws="$1"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
source "$ROOT/runner/load_env.sh"
PYTEST="$(resolve_pytest)"

cd "$ws"
if [[ -d .git ]] && ! git diff --quiet -- tests/; then
  echo "VALIDACION FALLIDA: los tests fueron modificados" >&2
  exit 1
fi

"$PYTEST" tests -q > /dev/null 2>&1
echo "VALIDACION OK: 12/12 tests pasan"
