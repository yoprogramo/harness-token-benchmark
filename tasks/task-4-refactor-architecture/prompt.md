# Tarea 4 (Nivel Alto): Refactor modular + prorrateo de cambios de plan + auditoría inmutable

En `billing_engine/` existe un motor monolítico con tests de caracterización
en verde (`tests/test_billing.py`). Debes refactorizarlo para desacoplar
responsabilidades y añadir **prorrateo de cambios de plan a mitad de ciclo**
y **registro de auditoría inmutable**, sin romper la API pública existente.

## Requisitos

1. **Arquitectura modular**:
   - Crea `billing_engine/proration.py` con la lógica pura de cálculo de prorrateo.
   - Crea `billing_engine/audit.py` con el modelo inmutable `AuditEvent`
     (`@dataclass(frozen=True)` con campos `on_date: date`, `subscription_id: str`,
     `action: str`, `details: dict` o estructura inmutable) y el gestor `AuditLog`.
   - Reexporta `AuditEvent` también desde `billing_engine/__init__.py`.
   - Mantén intacta toda la API pública existente de `BillingEngine` y todos los
     imports de `billing_engine`.

2. **Cambio de plan con prorrateo (`BillingEngine.change_plan(subscription_id, new_plan_id, effective_date) -> Invoice`)**:
   - Validaciones (lanzar `ValueError` si falla alguna):
     - La suscripción debe estar `"active"`.
     - `new_plan_id` debe existir (o `KeyError`/`ValueError`) y ser distinto al plan actual.
     - `sub.cycle_start <= effective_date < sub.cycle_end`.
   - Cálculo diario exacto con `Decimal` y redondeo `ROUND_HALF_UP` a `Decimal("0.01")`:
     - `total_days = (sub.cycle_end - sub.cycle_start).days`
     - `remaining_days = (sub.cycle_end - effective_date).days`
     - Crédito por tiempo no consumido del plan anterior:
       `unused_credit = -round2(old_plan.price * Decimal(remaining_days) / Decimal(total_days))`
     - Cargo por tiempo restante del nuevo plan:
       `new_charge = round2(new_plan.price * Decimal(remaining_days) / Decimal(total_days))`
     - Ajuste neto base: `net = new_charge + unused_credit`.
   - Actualiza `sub.plan_id = new_plan_id` manteniendo `sub.cycle_start` y `sub.cycle_end`.
   - Gestión de saldo a favor (`sub.credit_balance`):
     - Si `net < 0` (downgrade): añade `abs(net)` a `sub.credit_balance` y genera
       una `Invoice` con `kind="proration"`, las dos líneas (`unused_credit`, `new_charge`)
       y `total = net` (negativo).
     - Si `net >= 0` (upgrade): si `sub.credit_balance > 0`, aplica automáticamente
       el crédito disponible (`applied = min(sub.credit_balance, net)`), descuenta
       `applied` de `sub.credit_balance`, añade una línea negativa de crédito aplicado
       si `applied > 0`, y genera una `Invoice` con `kind="proration"` y `total = net - applied`.
   - Aplicación de crédito en `renew(subscription_id, on_date)`:
     - Si `sub.credit_balance > 0`, aplica `applied = min(sub.credit_balance, price)`,
       descuenta `applied` de `sub.credit_balance`, añade una línea negativa por el
       crédito aplicado y establece `total = price - applied`.

3. **Auditoría inmutable (`BillingEngine.audit_log(subscription_id: str | None = None) -> tuple[AuditEvent, ...]`)**:
   - Registra un `AuditEvent` en cada transición:
     - `subscribe` -> `action="created"`
     - `change_plan` -> `action="plan_changed"`
     - `renew` -> `action="renewed"`
     - `cancel` -> `action="cancelled"`
   - `audit_log(subscription_id=None)` devuelve una `tuple[AuditEvent, ...]` en
     orden cronológico de inserción (filtrada por `subscription_id` si se indica).

4. **Restricciones y verificación**:
   - **No modifiques `tests/test_billing.py`**.
   - Puedes añadir nuevos archivos de tests (p.ej. `tests/test_proration_audit.py`)
     y ejecutar `pytest tests/` hasta que todos pasen.
