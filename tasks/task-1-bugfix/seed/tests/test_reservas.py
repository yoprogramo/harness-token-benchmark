"""Tests de reservas. DOS FALLAN por un bug en el control de caducidad."""
from datetime import date, timedelta

from inventario import Articulo, Inventario, GestorReservas


def _montaje():
    inv = Inventario()
    inv.alta(Articulo("R1", "Eje cromado", 10))
    return inv, GestorReservas(inv)


def test_reserva_descuenta_stock():
    inv, gestor = _montaje()
    gestor.crear("R1", 3, date(2026, 12, 1))
    assert inv.get("R1").stock == 7
    assert len(gestor.activas()) == 1


def test_reserva_stock_insuficiente():
    inv, gestor = _montaje()
    try:
        gestor.crear("R1", 99, date(2026, 12, 1))
        assert False, "debía lanzar ValueError"
    except ValueError:
        pass


def test_expira_el_dia_siguiente_a_su_fecha():
    """Una reserva de 7 días creada el día D expira a partir de D+8."""
    inv, gestor = _montaje()
    gestor.crear("R1", 2, date(2026, 12, 1))
    assert not gestor.activas()[0].expirada(date(2026, 12, 8))
    assert gestor.activas()[0].expirada(date(2026, 12, 9))


def test_liberar_expiradas_devuelve_stock():
    inv, gestor = _montaje()
    gestor.crear("R1", 4, date(2026, 12, 1))
    devuelto = gestor.liberar_expiradas(date(2026, 12, 20))
    assert devuelto == 4
    assert inv.get("R1").stock == 10
    assert gestor.activas() == []


def test_no_libera_el_dia_de_expiracion():
    """El día 8-dic la reserva aún está vigente: no se libera nada."""
    inv, gestor = _montaje()
    gestor.crear("R1", 2, date(2026, 12, 1))  # expira el 8-dic
    devuelto = gestor.liberar_expiradas(date(2026, 12, 8))
    assert devuelto == 0
    assert inv.get("R1").stock == 8
    assert len(gestor.activas()) == 1


def test_liberar_conserva_vigentes():
    inv, gestor = _montaje()
    gestor.crear("R1", 1, date(2026, 12, 15))  # vigente hasta 22-dic
    gestor.crear("R1", 2, date(2026, 12, 1))   # ya expirada el 20-dic
    devuelto = gestor.liberar_expiradas(date(2026, 12, 20))
    assert devuelto == 2
    assert inv.get("R1").stock == 9
    assert len(gestor.activas()) == 1
