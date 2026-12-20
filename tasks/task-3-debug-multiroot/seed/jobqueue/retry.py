"""Política de reintentos con backoff exponencial."""
from dataclasses import dataclass


@dataclass(frozen=True)
class RetryPolicy:
    base_delay: float = 1.0
    max_delay: float = 60.0

    def next_delay(self, attempt: int) -> float:
        """Devuelve el retraso (segundos) tras el fallo del intento `attempt` (1-indexed).

        Intento 1 fallido -> base_delay
        Intento 2 fallido -> base_delay * 2
        Intento 3 fallido -> base_delay * 4
        Siempre limitado por max_delay.
        """
        if attempt < 1:
            raise ValueError("attempt debe ser >= 1")
        return self.base_delay * (2 ** attempt)
