"""Planificador con cola de prioridad y ejecución diferida."""
import heapq
from itertools import count

from .metrics import Metrics
from .models import Job, JobStatus
from .storage import JobStore


class Scheduler:
    def __init__(self, store: JobStore, metrics: Metrics):
        self.store = store
        self.metrics = metrics
        self._heap: list[tuple[int, float, int, str]] = []
        self._seq = count()

    def enqueue(self, job: Job) -> tuple[Job, bool]:
        stored, created = self.store.add(job)
        if not created:
            self.metrics.deduplicated += 1
            return stored, False
        self.metrics.enqueued += 1
        self._push(stored)
        return stored, True

    def requeue(self, job: Job, run_at: float) -> None:
        job.status = JobStatus.PENDING
        job.run_at = run_at
        self._push(job)

    def _push(self, job: Job) -> None:
        heapq.heappush(self._heap, (job.priority, job.run_at, next(self._seq), job.job_id))

    def pop_ready(self, now: float) -> Job | None:
        """Devuelve el job PENDING con run_at <= now de mayor prioridad (menor priority,
        desempatando por run_at y orden FIFO). Devuelve None si no hay ninguno listo."""
        if not self._heap:
            return None
        priority, run_at, seq, job_id = self._heap[0]
        if run_at > now:
            return None
        heapq.heappop(self._heap)
        job = self.store.get(job_id)
        job.status = JobStatus.RUNNING
        return job

    def pending_count(self) -> int:
        return len(self._heap)
