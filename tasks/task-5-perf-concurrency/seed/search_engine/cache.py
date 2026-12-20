"""Caché LRU ingenua (no thread-safe y O(N) en actualizaciones)."""
from typing import Any


class LRUCache:
    def __init__(self, capacity: int = 128):
        if capacity <= 0:
            raise ValueError("capacity debe ser > 0")
        self.capacity = capacity
        self._data: dict[Any, Any] = {}
        self._order: list[Any] = []
        self.hits = 0
        self.misses = 0

    def get(self, key: Any) -> Any | None:
        if key not in self._data:
            self.misses += 1
            return None
        self.hits += 1
        self._order.remove(key)
        self._order.append(key)
        return self._data[key]

    def put(self, key: Any, value: Any) -> None:
        if key in self._data:
            self._order.remove(key)
        elif len(self._order) >= self.capacity:
            oldest = self._order.pop(0)
            del self._data[oldest]
        self._data[key] = value
        self._order.append(key)

    def clear(self) -> None:
        self._data.clear()
        self._order.clear()

    def stats(self) -> dict[str, int]:
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}
