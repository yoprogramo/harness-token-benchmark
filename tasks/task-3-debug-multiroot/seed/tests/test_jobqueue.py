"""Tests de regresión para jobqueue (4 fallan por el incidente en producción)."""
from jobqueue import Job, JobStatus, RetryPolicy, JobStore, Metrics, Scheduler, Worker


def _setup(base_delay=2.0, max_delay=5.0):
    store = JobStore()
    metrics = Metrics()
    sched = Scheduler(store, metrics)
    worker = Worker(store, sched, metrics, RetryPolicy(base_delay=base_delay, max_delay=max_delay))
    return store, metrics, sched, worker


def test_happy_path_y_prioridad():
    store, metrics, sched, worker = _setup()
    sched.enqueue(Job("low", {"n": 1}, priority=5, run_at=0.0))
    sched.enqueue(Job("high", {"n": 2}, priority=1, run_at=0.0))

    j1 = worker.run_next(now=0.0, handler=lambda j: j.payload["n"] * 10)
    j2 = worker.run_next(now=0.0, handler=lambda j: j.payload["n"] * 10)
    assert j1.job_id == "high" and j1.result == 20
    assert j2.job_id == "low" and j2.result == 10
    assert metrics.snapshot() == {
        "enqueued": 2, "deduplicated": 0, "in_flight": 0,
        "completed": 2, "retried": 0, "dead": 0,
    }


def test_backoff_exponencial_con_tope():
    policy = RetryPolicy(base_delay=2.0, max_delay=5.0)
    assert policy.next_delay(1) == 2.0
    assert policy.next_delay(2) == 4.0
    assert policy.next_delay(3) == 5.0
    assert policy.next_delay(4) == 5.0


def test_job_futuro_alta_prioridad_no_bloquea_jobs_listos():
    store, metrics, sched, worker = _setup()
    sched.enqueue(Job("future-high", {}, priority=1, run_at=100.0))
    sched.enqueue(Job("ready-low", {}, priority=5, run_at=10.0))

    ran = worker.run_next(now=20.0, handler=lambda j: "ok")
    assert ran is not None
    assert ran.job_id == "ready-low"
    assert ran.status == JobStatus.COMPLETED

    # El futuro sigue pendiente hasta t=100
    assert worker.run_next(now=50.0, handler=lambda j: "ok") is None
    ran2 = worker.run_next(now=100.0, handler=lambda j: "ok")
    assert ran2 is not None and ran2.job_id == "future-high"


def test_dlq_no_filtra_in_flight():
    store, metrics, sched, worker = _setup(base_delay=1.0, max_delay=10.0)
    sched.enqueue(Job("bad", {}, max_attempts=2, run_at=0.0))

    def boom(_):
        raise RuntimeError("fallo permanente")

    worker.run_next(now=0.0, handler=boom)
    assert metrics.in_flight == 0
    assert metrics.retried == 1

    worker.run_next(now=1.0, handler=boom)
    assert store.get("bad").status == JobStatus.DEAD
    assert len(store.dlq_jobs()) == 1
    assert metrics.dead == 1
    assert metrics.in_flight == 0


def test_idempotencia_libera_clave_tras_dlq_pero_deduplica_activos():
    store, metrics, sched, worker = _setup(base_delay=1.0, max_delay=10.0)
    j1, created1 = sched.enqueue(Job("p1", {}, max_attempts=1, idempotency_key="ord-1", run_at=0.0))
    assert created1

    # Mientras está PENDING, mismo key deduplica
    j_dup, created_dup = sched.enqueue(Job("p1-dup", {}, idempotency_key="ord-1", run_at=0.0))
    assert not created_dup and j_dup.job_id == "p1"
    assert metrics.deduplicated == 1

    # Falla definitivamente -> pasa a DEAD
    worker.run_next(now=0.0, handler=lambda _: (_ for _ in ()).throw(ValueError("boom")))
    assert j1.status == JobStatus.DEAD

    # Ahora SÍ se puede volver a encolar con la misma clave
    j2, created2 = sched.enqueue(Job("p2", {}, max_attempts=2, idempotency_key="ord-1", run_at=5.0))
    assert created2 and j2.job_id == "p2"
    worker.run_next(now=5.0, handler=lambda _: "resuelto")
    assert j2.status == JobStatus.COMPLETED

    # Tras COMPLETED, la clave sigue deduplicando
    j3, created3 = sched.enqueue(Job("p3", {}, idempotency_key="ord-1", run_at=10.0))
    assert not created3 and j3.job_id == "p2"
