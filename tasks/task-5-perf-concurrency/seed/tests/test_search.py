"""Tests funcionales, de caché, concurrencia y rendimiento para search_engine."""
from concurrent.futures import ThreadPoolExecutor
import math
import time

from search_engine import SearchService


def test_relevancia_y_desempate_determinista():
    svc = SearchService()
    svc.upsert("doc2", "python async io")
    svc.upsert("doc1", "python async io")
    svc.upsert("doc3", "python python python")

    res = svc.search("python", limit=5)
    assert [doc_id for doc_id, _ in res] == ["doc3", "doc1", "doc2"]
    # Verificar fórmula TF-IDF exacta para doc3: tf=3, len=3, df=3, N=3 -> idf = ln(4/4)+1 = 1.0 -> score=1.0
    assert math.isclose(res[0][1], 1.0, rel_tol=1e-9)


def test_cache_se_invalida_en_upsert_y_delete():
    svc = SearchService(cache_capacity=32)
    svc.upsert("d1", "motor busqueda rapido")
    r1 = svc.search("motor")
    assert [d for d, _ in r1] == ["d1"]

    # Segundo hit debe venir de caché
    r2 = svc.search("motor")
    assert r2 == r1
    assert svc.cache_stats()["hits"] >= 1

    # Actualizar documento debe reflejarse inmediatamente (sin datos obsoletos)
    svc.upsert("d2", "motor motor turbo")
    r3 = svc.search("motor")
    assert [d for d, _ in r3] == ["d2", "d1"]

    # Borrar documento debe reflejarse inmediatamente
    assert svc.delete("d2") is True
    r4 = svc.search("motor")
    assert [d for d, _ in r4] == ["d1"]


def test_concurrencia_lecturas_y_escrituras_sin_errores():
    svc = SearchService(cache_capacity=64)
    for i in range(100):
        svc.upsert(f"init-{i}", f"documento inicial numero {i} python concurrency")

    errors: list[Exception] = []

    def writer(tid: int):
        try:
            for i in range(60):
                doc_id = f"w-{tid}-{i % 15}"
                svc.upsert(doc_id, f"hilo {tid} iteracion {i} python rust go cache")
                if i % 5 == 0:
                    svc.delete(f"w-{tid}-{(i + 1) % 15}")
        except Exception as e:
            errors.append(e)

    def reader(tid: int):
        try:
            queries = ["python", "concurrency", "rust cache", "hilo iteracion", "inexistente"]
            for i in range(80):
                res = svc.search(queries[(i + tid) % len(queries)], limit=5)
                assert isinstance(res, list)
                for doc_id, score in res:
                    assert isinstance(doc_id, str) and score > 0.0
        except Exception as e:
            errors.append(e)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(writer, t) for t in range(4)] + [pool.submit(reader, t) for t in range(4)]
        for f in futs:
            f.result()

    assert errors == [], f"Errores bajo concurrencia: {errors}"


def test_rendimiento_busqueda_en_corpus_grande():
    svc = SearchService(cache_capacity=16)
    vocab = [f"termino{i}" for i in range(400)]
    for i in range(3000):
        words = [vocab[(i * 7 + j * 13) % len(vocab)] for j in range(25)]
        svc.upsert(f"doc-{i:04d}", " ".join(words))

    t0 = time.perf_counter()
    for q_idx in range(150):
        q = f"{vocab[q_idx % len(vocab)]} {vocab[(q_idx * 3 + 5) % len(vocab)]}"
        res = svc.search(q, limit=10)
        assert len(res) > 0
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.6, f"Demasiado lento: {elapsed:.3f}s (límite: 0.600s)"
