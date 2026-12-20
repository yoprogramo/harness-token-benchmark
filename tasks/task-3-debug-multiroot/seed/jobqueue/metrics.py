"""Métricas en memoria del motor de trabajos."""
from dataclasses import dataclass


@dataclass
class Metrics:
    enqueued: int = 0
    deduplicated: int = 0
    in_flight: int = 0
    completed: int = 0
    retried: int = 0
    dead: int = 0

    def snapshot(self) -> dict[str, int]:
        return {
            "enqueued": self.enqueued,
            "deduplicated": self.deduplicated,
            "in_flight": self.in_flight,
            "completed": self.completed,
            "retried": self.retried,
            "dead": self.dead,
        }
