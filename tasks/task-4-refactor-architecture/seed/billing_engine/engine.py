"""Motor monolítico de suscripciones y facturación."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from .models import Invoice, InvoiceLine, Plan, Subscription

CENT = Decimal("0.01")


def _r2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


class BillingEngine:
    def __init__(self):
        self._plans: dict[str, Plan] = {}
        self._subscriptions: dict[str, Subscription] = {}
        self._invoices: list[Invoice] = []
        self._invoice_seq = 0

    def _next_invoice_id(self) -> str:
        self._invoice_seq += 1
        return f"INV-{self._invoice_seq:04d}"

    def register_plan(self, plan: Plan) -> None:
        if plan.plan_id in self._plans:
            raise KeyError(f"Plan duplicado: {plan.plan_id}")
        self._plans[plan.plan_id] = plan

    def get_plan(self, plan_id: str) -> Plan:
        return self._plans[plan_id]

    def subscribe(
        self,
        subscription_id: str,
        customer_id: str,
        plan_id: str,
        start_date: date,
    ) -> tuple[Subscription, Invoice]:
        if subscription_id in self._subscriptions:
            raise KeyError(f"Suscripción duplicada: {subscription_id}")
        plan = self._plans[plan_id]
        cycle_end = start_date + timedelta(days=plan.cycle_days)
        sub = Subscription(
            subscription_id=subscription_id,
            customer_id=customer_id,
            plan_id=plan_id,
            cycle_start=start_date,
            cycle_end=cycle_end,
            status="active",
        )
        self._subscriptions[subscription_id] = sub
        price = _r2(plan.price)
        inv = Invoice(
            invoice_id=self._next_invoice_id(),
            subscription_id=subscription_id,
            issued_on=start_date,
            lines=(InvoiceLine(description=f"Suscripción {plan.name}", amount=price),),
            total=price,
            kind="initial",
        )
        self._invoices.append(inv)
        return sub, inv

    def get_subscription(self, subscription_id: str) -> Subscription:
        return self._subscriptions[subscription_id]

    def renew(self, subscription_id: str, on_date: date) -> Invoice:
        sub = self._subscriptions[subscription_id]
        if sub.status != "active":
            raise ValueError("No se puede renovar una suscripción inactiva")
        if on_date < sub.cycle_end:
            raise ValueError("Aún no ha vencido el ciclo actual")
        plan = self._plans[sub.plan_id]
        sub.cycle_start = on_date
        sub.cycle_end = on_date + timedelta(days=plan.cycle_days)
        price = _r2(plan.price)
        inv = Invoice(
            invoice_id=self._next_invoice_id(),
            subscription_id=subscription_id,
            issued_on=on_date,
            lines=(InvoiceLine(description=f"Renovación {plan.name}", amount=price),),
            total=price,
            kind="renewal",
        )
        self._invoices.append(inv)
        return inv

    def cancel(self, subscription_id: str, on_date: date) -> Subscription:
        sub = self._subscriptions[subscription_id]
        if sub.status != "active":
            raise ValueError("La suscripción ya está cancelada")
        sub.status = "cancelled"
        return sub

    def invoices_for(self, subscription_id: str) -> list[Invoice]:
        return [inv for inv in self._invoices if inv.subscription_id == subscription_id]
