"""Servicio de búsqueda que combina SearchIndex y LRUCache (con bugs de caché y concurrencia)."""
from .cache import LRUCache
from .index import SearchIndex


class SearchService:
    def __init__(self, cache_capacity: int = 128):
        self.index = SearchIndex()
        self.cache = LRUCache(capacity=cache_capacity)

    def upsert(self, doc_id: str, text: str) -> None:
        self.index.upsert(doc_id, text)
        # BUG: no invalida caché ni sincroniza con lectores concurrentes

    def delete(self, doc_id: str) -> bool:
        return self.index.delete(doc_id)

    def count(self) -> int:
        return self.index.count()

    def search(self, query: str, limit: int = 10) -> list[tuple[str, float]]:
        key = (query.strip().lower(), limit)
        cached = self.cache.get(key)
        if cached is not None:
            return list(cached)
        result = self.index.search(query, limit=limit)
        self.cache.put(key, tuple(result))
        return result

    def cache_stats(self) -> dict[str, int]:
        return self.cache.stats()
