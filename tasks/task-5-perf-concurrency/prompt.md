# Tarea 5 (Nivel Muy Alto): Optimización algorítmica + concurrencia thread-safe

El servicio de búsqueda en memoria `search_engine/` tiene dos problemas graves
que provocan fallos en `tests/test_search.py`:

1. **Inconsistencia de caché y condiciones de carrera bajo concurrencia**:
   - `SearchService.upsert()` y `delete()` no invalidan la caché, devolviendo
     resultados obsoletos tras cambios en el índice.
   - `LRUCache`, `SearchIndex` y `SearchService` no son thread-safe: accesos
     concurrentes desde múltiples hilos lanzan `RuntimeError` / `ValueError` o
     corrompen el estado y las estadísticas.
2. **Rendimiento O(N·M) inaceptable**:
   - `SearchIndex.search()` escanea y retokeniza todos los documentos en cada
     consulta, superando ampliamente el presupuesto de `0.6s` para 3.000
     documentos y 150 consultas.
   - `LRUCache` usa una lista con `.remove()` / `.pop(0)` en O(N) en lugar de
     O(1) (p.ej. `collections.OrderedDict`).

## Requisitos

1. Implementa un **índice invertido real** con actualización incremental en
   `upsert` y `delete` en `search_engine/index.py`, preservando la **fórmula
   exacta de TF-IDF** y el orden determinista `(-score, doc_id)`:
   - Para cada término único `t` de la consulta con `df(t) > 0`:
     `idf(t) = math.log((N + 1) / (df(t) + 1)) + 1.0`
     `score(d) += (tf(d, t) / len(d)) * idf(t)`
2. Haz `LRUCache` O(1) y thread-safe (incluidos `hits`, `misses`, `size`).
3. Garantiza **consistencia y thread-safety** en `SearchService` (sin deadlocks,
   sin resultados obsoletos tras `upsert`/`delete`, manteniendo caché efectiva
   en lecturas repetidas).
4. **No modifiques `tests/test_search.py`**.
5. Ejecuta `pytest tests/` y verifica que todos los tests pasan (incluido el
   stress test de concurrencia y el benchmark de rendimiento).
