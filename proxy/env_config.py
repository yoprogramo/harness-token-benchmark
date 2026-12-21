"""Carga centralizada de .env (variables MODEL_*) y normalización de URLs upstream.

Solo stdlib. Las variables ya presentes en os.environ tienen prioridad sobre .env.
"""
from __future__ import annotations

import os
import pathlib
from urllib.parse import urlsplit, urlunsplit

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_dotenv(env_path: pathlib.Path | None = None) -> dict[str, str]:
    """Lee un archivo .env simple y rellena os.environ sin sobrescribir vars existentes."""
    path = env_path or (ROOT / ".env")
    loaded: dict[str, str] = {}
    if not path.is_file():
        return loaded

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if key:
            loaded[key] = val
            os.environ.setdefault(key, val)
    return loaded


def resolve_upstream_url(configured_url: str, request_path: str) -> str:
    """Resuelve la URL final de upstream evitando duplicar /v1, /chat/completions o /messages.

    Soporta tanto URLs base (https://openrouter.ai/api/v1) como endpoints completos
    (https://api.example.com/v1/chat/completions o https://api.example.com/v1/messages).
    """
    base_raw = configured_url.strip().rstrip("/")
    req_split = urlsplit(request_path)
    req_path = req_split.path or "/"
    if not req_path.startswith("/"):
        req_path = "/" + req_path
    query = req_split.query

    # Si la URL apunta directamente al endpoint /chat/completions:
    if base_raw.endswith("/chat/completions"):
        if req_path in ("/v1/chat/completions", "/chat/completions"):
            return f"{base_raw}?{query}" if query else base_raw
        base_raw = base_raw[: -len("/chat/completions")].rstrip("/")

    # Si la URL apunta directamente al endpoint Anthropic /messages:
    if base_raw.endswith("/messages"):
        if req_path in ("/v1/messages", "/messages"):
            return f"{base_raw}?{query}" if query else base_raw
        base_raw = base_raw[: -len("/messages")].rstrip("/")

    # Evitar /v1/v1/... cuando base termina en /v1 y request_path empieza por /v1
    if base_raw.endswith("/v1") and (req_path == "/v1" or req_path.startswith("/v1/")):
        joined = base_raw[:-3] + req_path
    else:
        joined = base_raw + req_path

    if query:
        parts = urlsplit(joined)
        joined = urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
    return joined


def get_model_config(env_path: pathlib.Path | None = None) -> dict[str, object]:
    """Devuelve la configuración resuelta con prioridad: entorno > .env (MODEL_*)."""
    load_dotenv(env_path)
    api_token = os.environ.get("UPSTREAM_API_KEY") or os.environ.get("MODEL_API_TOKEN", "")
    api_url = (
        os.environ.get("UPSTREAM_BASE")
        or os.environ.get("MODEL_API_URL")
        or "http://localhost:9100/v1"
    ).strip()
    anthropic_url = (
        os.environ.get("ANTHROPIC_UPSTREAM_BASE")
        or os.environ.get("MODEL_ANTHROPIC_URL")
        or api_url
    ).strip()
    model_id = (os.environ.get("MODEL_API_ID") or os.environ.get("MODEL") or "").strip()
    force_model = os.environ.get("FORCE_MODEL", "1").strip().lower() not in ("0", "false", "no")
    return {
        "api_token": api_token,
        "api_url": api_url,
        "anthropic_url": anthropic_url,
        "model_id": model_id,
        "force_model": force_model,
    }
