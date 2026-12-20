"""Tests de evaluación (ocultos al harness) para task-5-perf-concurrency."""
from concurrent.futures import ThreadPoolExecutor
import math
import time

from search_engine import SearchService, LRUCache


def test_lru_eviction_y_orden_o1():
    c = LRUCache(capacity=3)
    c.put("a", 1)
    c.put("b", 2)
    c.put("c", 3)
    assert c.get("a") == 1  # 'a' pasa a ser el más reciente; 'b' el más antiguo
    c.put("d", 4)           # debe expulsar 'b'
    assert c.get("b") is None
    assert c.get("a") == 1
    assert c.get("c") == 3
    assert c.get("d") == 4
    st = c.stats()
    assert st["size"] == 3 and st["hits"] == 4 and st["misses"] == 1


def test_upsert_actualiza_estadisticas_y_borra_terminos_viejos():
    svc = SearchService()
    svc.upsert("d1", "alfa beta")
    svc.upsert("d2", "beta gamma")
    assert [d for d, _ in svc.search("alfa")] == ["d1"]

    # Reemplazar d1 quitando 'alfa' y poniendo 'delta'
    svc.upsert("d1", "delta gamma")
    assert svc.search("alfa") == []
    assert [d for d, _ in svc.search("delta")] == ["d1"]
    res_gamma = svc.search("gamma")
    assert [d for d, _ in res_gamma] == ["d1", "d2"]
    # N=2, df(gamma)=2 -> idf = ln(3/3)+1 = 1.0; tf=1, len=2 -> score=0.5
    assert math.isclose(res_gamma[0][1], 0.5, rel_tol=1e-9)

    # Borrar d1: ahora N=1, df(gamma)=1 -> idf = ln(2/2)+1 = 1.0
    assert svc.delete("d1") is True
    assert svc.delete("d1") is False
    res_after = svc.search("gamma")
    assert [d for d, _ in res_after] == ["d2"]
    assert math.isclose(res_after[0][1], 0.5, rel_tol=1e-9)


def test_stress_concurrencia_y_consistencia_post_carga():
    svc = SearchService(cache_capacity=32)
    errors = []

    def worker(wid: int):
        try:
            for i in range(100):
                svc.upsert(f"k-{wid}-{i % 10}", f"token{wid} shared item{i}")
                svc.search(f"token{wid} shared", limit=5)
                if i % 7 == 0:
                    svc.delete(f"k-{wid}-{(i + 3) % 10}")
        except Exception as e:
            errors.append(e)

    with ThreadPoolExecutor(max_workers=8) as pool:
        for f in [pool.submit(worker, w) for w in range(8)]:
            f.result()

    assert errors == []
    # Tras terminar los writers, un upsert nuevo debe ser visible inmediatamente
    svc.upsert("sentinel", "palabra_unica_xyz")
    assert [d for d, _ in svc.search("palabra_unica_xyz")] == ["sentinel"]
    svc.delete("sentinel")
    assert svc.search("palabra_unica_xyz") == []


def test_rendimiento_estricto():
    svc = SearchService(cache_capacity=8)
    vocab = [f"kw{i}" for i in range(500)]
    for i in range(4000):
        words = [vocab[(i * 11 + j * 17) % len(vocab)] for j in range(20)]
        svc.upsert(f"doc-{i:04d}", " ".join(words))

    t0 = time.perf_counter()
    for q in range(200):
        res = svc.search(f"{vocab[q % 500]} {vocab[(q * 5 + 1) % 500]}", limit=10)
        assert len(res) > 0
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.7, f"Demasiado lento en eval: {elapsed:.3f}s"
