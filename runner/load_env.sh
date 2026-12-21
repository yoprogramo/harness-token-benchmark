#!/usr/bin/env bash
# Carga .env desde la raíz del repo sin sobrescribir variables ya exportadas,
# y normaliza MODEL_API_* -> MODEL / UPSTREAM_BASE / UPSTREAM_API_KEY.
#
# Uso: source "$ROOT/runner/load_env.sh"

_bench_load_dotenv() {
  local env_file="$1"
  [[ -f "$env_file" ]] || return 0
  local line key val
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    # Ignorar líneas vacías o comentarios
    [[ "$line" =~ ^[[:space:]]*$ ]] && continue
    [[ "$line" =~ ^[[:space:]]*# ]] && continue
    line="${line#export }"
    [[ "$line" == *=* ]] || continue
    key="${line%%=*}"
    val="${line#*=}"
    # Trim espacios alrededor de la clave
    key="${key#"${key%%[![:space:]]*}"}"
    key="${key%"${key##*[![:space:]]}"}"
    # Quitar comillas envolventes simples o dobles
    if [[ "$val" =~ ^\"(.*)\"$ ]]; then
      val="${BASH_REMATCH[1]}"
    elif [[ "$val" =~ ^\'(.*)\'$ ]]; then
      val="${BASH_REMATCH[1]}"
    fi
    # Solo asignar si la variable no estaba ya definida en el entorno
    if [[ -n "$key" && -z "${!key+x}" ]]; then
      export "$key=$val"
    fi
  done < "$env_file"
}

_BENCH_ROOT="${ROOT:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
_bench_load_dotenv "$_BENCH_ROOT/.env"

export MODEL="${MODEL:-${MODEL_API_ID:-}}"
export MODEL_API_ID="${MODEL_API_ID:-${MODEL:-}}"
export UPSTREAM_BASE="${UPSTREAM_BASE:-${MODEL_API_URL:-}}"
export ANTHROPIC_UPSTREAM_BASE="${ANTHROPIC_UPSTREAM_BASE:-${MODEL_ANTHROPIC_URL:-${UPSTREAM_BASE:-}}}"
export UPSTREAM_API_KEY="${UPSTREAM_API_KEY:-${MODEL_API_TOKEN:-}}"

resolve_pytest() {
  if [[ -n "${PYTEST:-}" && -x "$PYTEST" ]]; then
    echo "$PYTEST"
  elif [[ -x "$_BENCH_ROOT/.venv/bin/pytest" ]]; then
    echo "$_BENCH_ROOT/.venv/bin/pytest"
  elif command -v pytest >/dev/null 2>&1; then
    command -v pytest
  else
    echo "ERROR: pytest no encontrado. Ejecuta: uv venv .venv && uv pip install pytest --python .venv/bin/python" >&2
    return 1
  fi
}
