from datetime import date

from inventario import Articulo, Inventario


def test_alta_y_get():
    inv = Inventario()
    inv.alta(Articulo("A1", "Tornillo M8", 100))
    assert inv.get("A1").stock == 100
    assert inv.contiene("A1")


def test_sku_duplicado():
    inv = Inventario()
    inv.alta(Articulo("A1", "Tornillo M8", 100))
    try:
        inv.alta(Articulo("A1", "Duplicado", 5))
        assert False, "debía lanzar KeyError"
    except KeyError:
        pass


def test_baja():
    inv = Inventario()
    inv.alta(Articulo("A2", "Tuerca M8", 50))
    inv.baja("A2")
    assert not inv.contiene("A2")


def test_stock_negativo():
    try:
        Articulo("A3", "Arandela", -1)
        assert False, "debía lanzar ValueError"
    except ValueError:
        pass


def test_busqueda_por_nombre():
    inv = Inventario()
    inv.alta(Articulo("B1", "Tornillo M8", 10))
    inv.alta(Articulo("B2", "Tornillo M6", 20))
    inv.alta(Articulo("B3", "Tuerca M8", 30))
    res = inv.por_nombre("tornillo")
    assert [a.sku for a in res] == ["B1", "B2"]


def test_total_unidades():
    inv = Inventario()
    inv.alta(Articulo("C1", "A", 10))
    inv.alta(Articulo("C2", "B", 5))
    assert inv.total_unidades() == 15
