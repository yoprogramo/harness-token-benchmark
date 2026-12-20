"""Tests de evaluación (ocultos al harness) para task-4-refactor-architecture."""
from datetime import date
from decimal import Decimal
import importlib
import pytest

from billing_engine import BillingEngine, Plan, AuditEvent


def _engine():
    eng = BillingEngine()
    eng.register_plan(Plan("basic", "Básico", Decimal("30.00"), cycle_days=30))
    eng.register_plan(Plan("pro", "Pro", Decimal("90.00"), cycle_days=30))
    eng.register_plan(Plan("enterprise", "Enterprise", Decimal("150.00"), cycle_days=30))
    return eng


def test_modulos_refactorizados_existen():
    proration = importlib.import_module("billing_engine.proration")
    audit = importlib.import_module("billing_engine.audit")
    assert proration is not None
    assert hasattr(audit, "AuditEvent")


def test_upgrade_mitad_de_ciclo_prorrateo_exacto():
    eng = _engine()
    eng.subscribe("s1", "c1", "basic", date(2026, 1, 1))  # 1-ene a 31-ene (30 días)
    inv = eng.change_plan("s1", "pro", date(2026, 1, 16))  # quedan 15/30 días
    # -15.00 crédito basic + 45.00 cargo pro = 30.00
    assert inv.kind == "proration"
    assert inv.total == Decimal("30.00")
    assert eng.get_subscription("s1").plan_id == "pro"
    assert eng.get_subscription("s1").credit_balance == Decimal("0.00")


def test_downgrade_genera_credito_y_se_aplica_en_renovacion_y_upgrade():
    eng = _engine()
    eng.subscribe("s1", "c1", "pro", date(2026, 1, 1))  # 90 EUR / 30 días
    # Día 11 (quedan 20 días): -60.00 + 20.00 = -40.00 -> credit_balance = 40.00
    inv_down = eng.change_plan("s1", "basic", date(2026, 1, 11))
    assert inv_down.kind == "proration"
    assert inv_down.total == Decimal("-40.00")
    sub = eng.get_subscription("s1")
    assert sub.plan_id == "basic"
    assert sub.credit_balance == Decimal("40.00")

    # Renovación de basic (30.00) consume 30.00 del crédito -> factura 0.00, queda 10.00
    inv_ren = eng.renew("s1", date(2026, 1, 31))
    assert inv_ren.total == Decimal("0.00")
    assert eng.get_subscription("s1").credit_balance == Decimal("10.00")

    # Upgrade a pro el día 16 del nuevo ciclo (quedan 15/30 días):
    # net = -15 + 45 = 30.00; aplica 10.00 de crédito -> factura 20.00, crédito restante 0.00
    inv_up = eng.change_plan("s1", "pro", date(2026, 2, 15))
    assert inv_up.kind == "proration"
    assert inv_up.total == Decimal("20.00")
    assert eng.get_subscription("s1").credit_balance == Decimal("0.00")


def test_validaciones_change_plan():
    eng = _engine()
    eng.subscribe("s1", "c1", "basic", date(2026, 1, 1))
    # Mismo plan
    with pytest.raises(ValueError):
        eng.change_plan("s1", "basic", date(2026, 1, 10))
    # Fuera de ciclo
    with pytest.raises(ValueError):
        eng.change_plan("s1", "pro", date(2025, 12, 31))
    with pytest.raises(ValueError):
        eng.change_plan("s1", "pro", date(2026, 1, 31))
    # Suscripción cancelada
    eng.cancel("s1", date(2026, 1, 5))
    with pytest.raises(ValueError):
        eng.change_plan("s1", "pro", date(2026, 1, 10))


def test_audit_log_inmutable_y_completo():
    eng = _engine()
    eng.subscribe("s1", "c1", "basic", date(2026, 1, 1))
    eng.change_plan("s1", "pro", date(2026, 1, 16))
    eng.renew("s1", date(2026, 1, 31))
    eng.cancel("s1", date(2026, 2, 5))

    log = eng.audit_log("s1")
    assert isinstance(log, tuple)
    assert [e.action for e in log] == ["created", "plan_changed", "renewed", "cancelled"]
    assert all(isinstance(e, AuditEvent) for e in log)
    # Inmutabilidad del evento
    with pytest.raises(Exception):
        log[0].action = "tampered"  # type: ignore[misc]
