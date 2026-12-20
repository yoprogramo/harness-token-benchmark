"""Modelos de estado para la cola de trabajos."""
from dataclasses import dataclass, field
from enum import Enum
from typing import Any


class JobStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    DEAD = "dead"


@dataclass
class Job:
    job_id: str
    payload: dict[str, Any]
    priority: int = 5  # menor número = mayor prioridad
    max_attempts: int = 3
    idempotency_key: str | None = None
    run_at: float = 0.0
    attempts: int = 0
    status: JobStatus = JobStatus.PENDING
    last_error: str | None = None
    result: Any = None
    history: list[str] = field(default_factory=list)
