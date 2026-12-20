"""Cupones de descuento (versión básica: un único cupón simple)."""
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class Cupon:
    codigo: str
    tipo: str  # "porcentaje" o "fijo"
    valor: Decimal

    def __post_init__(self):
        if self.tipo not in ("porcentaje", "fijo"):
            raise ValueError(f"Tipo de cupón no soportado: {self.tipo}")
        if self.valor <= Decimal("0"):
            raise ValueError("El valor del cupón debe ser positivo")
        if self.tipo == "porcentaje" and self.valor > Decimal("100"):
            raise ValueError("El porcentaje no puede superar 100")
