"""Tests base de facturación (deben seguir pasando tras la extensión)."""
import json
from decimal import Decimal

from facturacion import Producto, Catalogo, Cupon, Carrito, generar_factura, factura_a_json


def test_catalogo_y_carrito_basico():
    cat = Catalogo()
    p1 = Producto("A1", "Teclado", "electronica", Decimal("50.00"), Decimal("0.21"))
    cat.agregar(p1)
    c = Carrito()
    c.agregar(cat.obtener("A1"), 2)
    f = generar_factura(c)
    assert f["subtotal_bruto"] == Decimal("100.00")
    assert f["descuento_total"] == Decimal("0.00")
    assert f["base_imponible"] == Decimal("100.00")
    assert f["iva_total"] == Decimal("21.00")
    assert f["total"] == Decimal("121.00")


def test_cupon_porcentaje_simple():
    p1 = Producto("A1", "Libro", "libros", Decimal("100.00"), Decimal("0.04"))
    c = Carrito()
    c.agregar(p1, 1)
    c.aplicar_cupon(Cupon("DTO10", "porcentaje", Decimal("10")))
    f = generar_factura(c)
    assert f["descuento_total"] == Decimal("10.00")
    assert f["base_imponible"] == Decimal("90.00")


def test_cupon_fijo_no_supera_subtotal():
    p1 = Producto("A1", "Cable", "electronica", Decimal("15.00"), Decimal("0.21"))
    c = Carrito()
    c.agregar(p1, 1)
    c.aplicar_cupon(Cupon("REGALO50", "fijo", Decimal("50.00")))
    f = generar_factura(c)
    assert f["descuento_total"] == Decimal("15.00")
    assert f["base_imponible"] == Decimal("0.00")


def test_factura_a_json_valido():
    p1 = Producto("A1", "Ratón", "electronica", Decimal("20.00"), Decimal("0.21"))
    c = Carrito()
    c.agregar(p1, 1)
    raw = factura_a_json(c)
    parsed = json.loads(raw)
    assert parsed["subtotal_bruto"] == "20.00"
    assert parsed["total"] == "24.20"
