"""Worker que ejecuta jobs con política de reintentos y métricas."""
from typing import Callable

from .metrics import Metrics
from .models import Job, JobStatus
from .retry import RetryPolicy
from .scheduler import Scheduler
from .storage import JobStore


class Worker:
    def __init__(
        self,
        store: JobStore,
        scheduler: Scheduler,
        metrics: Metrics,
        retry_policy: RetryPolicy | None = None,
    ):
        self.store = store
        self.scheduler = scheduler
        self.metrics = metrics
        self.retry_policy = retry_policy or RetryPolicy()

    def run_next(self, now: float, handler: Callable[[Job], object]) -> Job | None:
        job = self.scheduler.pop_ready(now)
        if job is None:
            return None

        self.metrics.in_flight += 1
        job.attempts += 1
        try:
            job.result = handler(job)
            job.status = JobStatus.COMPLETED
            job.last_error = None
            job.history.append(f"ok@{now}")
            self.metrics.completed += 1
            self.metrics.in_flight -= 1
            return job
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            job.last_error = err
            if job.attempts < job.max_attempts:
                delay = self.retry_policy.next_delay(job.attempts)
                job.history.append(f"retry@{now}+{delay}")
                self.metrics.retried += 1
                self.metrics.in_flight -= 1
                self.scheduler.requeue(job, run_at=now + delay)
            else:
                self.store.mark_dead(job, err)
                self.metrics.dead += 1
            return job
