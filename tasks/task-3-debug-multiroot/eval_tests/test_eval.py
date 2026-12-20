"""Tests de evaluación (ocultos al harness) para task-3-debug-multiroot."""
from jobqueue import Job, JobStatus, RetryPolicy, JobStore, Metrics, Scheduler, Worker


def test_multiples_jobs_futuros_y_prioridades_intercaladas():
    store = JobStore()
    metrics = Metrics()
    sched = Scheduler(store, metrics)
    worker = Worker(store, sched, metrics, RetryPolicy(base_delay=1.0, max_delay=4.0))

    sched.enqueue(Job("f1", {}, priority=1, run_at=50.0))
    sched.enqueue(Job("f2", {}, priority=2, run_at=30.0))
    sched.enqueue(Job("r2", {}, priority=4, run_at=5.0))
    sched.enqueue(Job("r1", {}, priority=3, run_at=10.0))
    sched.enqueue(Job("f3", {}, priority=0, run_at=100.0))

    # En t=10 están listos r1 (prio 3) y r2 (prio 4); debe salir r1 antes que r2
    a = worker.run_next(now=10.0, handler=lambda j: j.job_id)
    b = worker.run_next(now=10.0, handler=lambda j: j.job_id)
    c = worker.run_next(now=10.0, handler=lambda j: j.job_id)
    assert a.job_id == "r1"
    assert b.job_id == "r2"
    assert c is None

    # En t=50 están listos f1 (prio 1) y f2 (prio 2); f1 debe salir antes que f2
    d = worker.run_next(now=50.0, handler=lambda j: j.job_id)
    e = worker.run_next(now=50.0, handler=lambda j: j.job_id)
    assert d.job_id == "f1"
    assert e.job_id == "f2"
    assert sched.pending_count() == 1
    assert metrics.in_flight == 0


def test_ciclo_completo_reintentos_dlq_y_reencolado():
    store = JobStore()
    metrics = Metrics()
    sched = Scheduler(store, metrics)
    worker = Worker(store, sched, metrics, RetryPolicy(base_delay=3.0, max_delay=7.0))

    sched.enqueue(Job("j1", {}, priority=1, max_attempts=3, idempotency_key="k1", run_at=0.0))

    def fail(_):
        raise ConnectionError("down")

    # Intento 1 en t=0 -> delay=3.0 -> run_at=3.0
    j = worker.run_next(now=0.0, handler=fail)
    assert j.run_at == 3.0 and metrics.in_flight == 0
    # Intento 2 en t=3 -> delay=6.0 -> run_at=9.0
    j = worker.run_next(now=3.0, handler=fail)
    assert j.run_at == 9.0 and metrics.in_flight == 0
    # Intento 3 en t=9 -> DEAD
    j = worker.run_next(now=9.0, handler=fail)
    assert j.status == JobStatus.DEAD
    assert metrics.in_flight == 0
    assert metrics.dead == 1

    # Reencolar con misma key tras DEAD
    j2, created = sched.enqueue(Job("j2", {}, priority=1, max_attempts=3, idempotency_key="k1", run_at=10.0))
    assert created and j2.job_id == "j2"
    assert worker.run_next(now=10.0, handler=lambda _: "done").status == JobStatus.COMPLETED
    assert metrics.in_flight == 0
    assert metrics.completed == 1
