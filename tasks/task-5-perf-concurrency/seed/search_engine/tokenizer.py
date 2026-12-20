"""Tokenizador simple para búsqueda de texto."""
import re

_TOKEN_RE = re.compile(r"[a-z0-9áéíóúñü]+")


def tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())
