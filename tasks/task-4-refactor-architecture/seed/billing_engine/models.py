"""Modelos del motor de suscripciones."""
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class Plan:
    plan_id: str
    name: str
    price: Decimal
    cycle_days: int = 30

    def __post_init__(self):
        if self.price < Decimal("0"):
            raise ValueError("El precio no puede ser negativo")
        if self.cycle_days <= 0:
            raise ValueError("cycle_days debe ser positivo")


@dataclass(frozen=True)
class InvoiceLine:
    description: str
    amount: Decimal


@dataclass(frozen=True)
class Invoice:
    invoice_id: str
    subscription_id: str
    issued_on: date
    lines: tuple[InvoiceLine, ...]
    total: Decimal
    kind: str = "regular"


@dataclass
class Subscription:
    subscription_id: str
    customer_id: str
    plan_id: str
    cycle_start: date
    cycle_end: date
    status: str = "active"
    credit_balance: Decimal = field(default_factory=lambda: Decimal("0.00"))
