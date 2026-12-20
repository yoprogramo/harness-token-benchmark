"""Almacenamiento en memoria con deduplicación por idempotency_key y DLQ."""
from .models import Job, JobStatus


class JobStore:
    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._idempotency: dict[str, str] = {}
        self._dlq: list[str] = []

    def add(self, job: Job) -> tuple[Job, bool]:
        """Registra un job. Devuelve (job, created).

        Si existe otro job con la misma idempotency_key en estado PENDING,
        RUNNING o COMPLETED, devuelve ese job existente con created=False.
        Si el job anterior con esa clave acabó en DEAD, se permite crear uno nuevo.
        """
        if job.idempotency_key is not None and job.idempotency_key in self._idempotency:
            existing_id = self._idempotency[job.idempotency_key]
            return self._jobs[existing_id], False

        self._jobs[job.job_id] = job
        if job.idempotency_key is not None:
            self._idempotency[job.idempotency_key] = job.job_id
        return job, True

    def get(self, job_id: str) -> Job:
        return self._jobs[job_id]

    def mark_dead(self, job: Job, error: str) -> None:
        job.status = JobStatus.DEAD
        job.last_error = error
        job.history.append(f"dead:{error}")
        self._dlq.append(job.job_id)

    def dlq_jobs(self) -> list[Job]:
        return [self._jobs[jid] for jid in self._dlq]
