"""Tests de caracterización existentes (NO modificar)."""
from datetime import date
from decimal import Decimal
import pytest

from billing_engine import BillingEngine, Plan


def _engine():
    eng = BillingEngine()
    eng.register_plan(Plan("basic", "Básico", Decimal("30.00"), cycle_days=30))
    eng.register_plan(Plan("pro", "Pro", Decimal("90.00"), cycle_days=30))
    return eng


def test_subscribe_genera_factura_inicial():
    eng = _engine()
    sub, inv = eng.subscribe("s1", "c1", "basic", date(2026, 1, 1))
    assert sub.status == "active"
    assert sub.cycle_start == date(2026, 1, 1)
    assert sub.cycle_end == date(2026, 1, 31)
    assert inv.total == Decimal("30.00")
    assert inv.kind == "initial"


def test_renew_avanza_ciclo_y_factura():
    eng = _engine()
    eng.subscribe("s1", "c1", "basic", date(2026, 1, 1))
    with pytest.raises(ValueError):
        eng.renew("s1", date(2026, 1, 15))
    inv = eng.renew("s1", date(2026, 1, 31))
    sub = eng.get_subscription("s1")
    assert sub.cycle_start == date(2026, 1, 31)
    assert sub.cycle_end == date(2026, 3, 2)
    assert inv.total == Decimal("30.00")
    assert inv.kind == "renewal"


def test_cancel_impide_renovar():
    eng = _engine()
    eng.subscribe("s1", "c1", "basic", date(2026, 1, 1))
    eng.cancel("s1", date(2026, 1, 10))
    assert eng.get_subscription("s1").status == "cancelled"
    with pytest.raises(ValueError):
        eng.renew("s1", date(2026, 1, 31))
    with pytest.raises(ValueError):
        eng.cancel("s1", date(2026, 1, 11))


def test_invoices_for_filtra_por_suscripcion():
    eng = _engine()
    eng.subscribe("s1", "c1", "basic", date(2026, 1, 1))
    eng.subscribe("s2", "c2", "pro", date(2026, 1, 1))
    assert len(eng.invoices_for("s1")) == 1
    assert len(eng.invoices_for("s2")) == 1
