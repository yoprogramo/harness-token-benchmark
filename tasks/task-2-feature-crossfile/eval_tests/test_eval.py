"""Tests de evaluación (ocultos al harness) para task-2-feature-crossfile."""
import json
from decimal import Decimal
import pytest

from facturacion import Producto, Cupon, Carrito, generar_factura, factura_a_json


def test_cupon_no_acumulable_rechaza_combinacion():
    c = Carrito()
    c.aplicar_cupon(Cupon("SOLO", "porcentaje", Decimal("10"), acumulable=False))
    with pytest.raises(ValueError):
        c.aplicar_cupon(Cupon("EXTRA", "fijo", Decimal("5"), acumulable=True))


def test_cupon_acumulable_rechaza_no_acumulable_posterior_y_duplicado():
    c = Carrito()
    c.aplicar_cupon(Cupon("A1", "porcentaje", Decimal("10"), acumulable=True))
    with pytest.raises(ValueError):
        c.aplicar_cupon(Cupon("A1", "porcentaje", Decimal("5"), acumulable=True))
    with pytest.raises(ValueError):
        c.aplicar_cupon(Cupon("NOAC", "fijo", Decimal("5"), acumulable=False))
    c.quitar_cupon("A1")
    assert c.cupones_activos() == []
    with pytest.raises(KeyError):
        c.quitar_cupon("A1")


def test_prioridad_tope_exclusion_e_iva_sobre_base_neta():
    p_elec = Producto("E1", "Monitor", "electronica", Decimal("200.00"), Decimal("0.21"))
    p_book = Producto("L1", "Novela", "libros", Decimal("50.00"), Decimal("0.04"))
    c = Carrito()
    c.agregar(p_elec, 1)
    c.agregar(p_book, 1)

    # Prioridad 1: 20% con tope 30 EUR, excluye libros -> sobre Monitor (200): 20% = 40 -> tope 30 -> queda 170
    c1 = Cupon(
        "ELEC20", "porcentaje", Decimal("20"),
        acumulable=True, prioridad=1, tope_descuento=Decimal("30.00"),
        categorias_excluidas={"libros"},
    )
    # Prioridad 2: 10 EUR fijo sobre todo (base restante: 170 + 50 = 220)
    c2 = Cupon(
        "FIJO10", "fijo", Decimal("10.00"),
        acumulable=True, prioridad=2,
    )
    # Prioridad 3: no cumple mínimo de 500 EUR -> no se aplica
    c3 = Cupon(
        "VIP50", "fijo", Decimal("50.00"),
        acumulable=True, prioridad=3, minimo_subtotal=Decimal("500.00"),
    )
    c.aplicar_cupon(c2)
    c.aplicar_cupon(c3)
    c.aplicar_cupon(c1)

    f = generar_factura(c)
    assert f["subtotal_bruto"] == Decimal("250.00")
    assert f["descuento_total"] == Decimal("40.00")
    assert f["base_imponible"] == Decimal("210.00")

    # Descuentos aplicados en orden de prioridad (c3 omitido)
    assert [d["codigo"] for d in f["descuentos_aplicados"]] == ["ELEC20", "FIJO10"]
    assert f["descuentos_aplicados"][0]["importe"] == Decimal("30.00")
    assert f["descuentos_aplicados"][1]["importe"] == Decimal("10.00")

    # Verificar consistencia contable de líneas e IVA sobre base neta
    assert len(f["lineas"]) == 2
    by_sku = {l["sku"]: l for l in f["lineas"]}
    # Monitor: 200 - 30 - 10*(170/220)=7.73 -> base_neta ~ 162.27, IVA 21%
    # Novela:  50  - 0  - 10*(50/220)=2.27  -> base_neta ~ 47.73,  IVA 4%
    assert by_sku["E1"]["base_neta"] + by_sku["L1"]["base_neta"] == Decimal("210.00")
    assert by_sku["E1"]["descuento"] + by_sku["L1"]["descuento"] == Decimal("40.00")
    assert by_sku["E1"]["iva"] + by_sku["L1"]["iva"] == f["iva_total"]
    # IVA sobre base neta debe ser claramente menor que el IVA bruto (42.00 + 2.00 = 44.00)
    assert f["iva_total"] < Decimal("38.00")
    assert f["total"] == f["base_imponible"] + f["iva_total"]


def test_factura_a_json_con_estructuras_anidadas():
    p1 = Producto("A1", "Teclado", "electronica", Decimal("100.00"), Decimal("0.21"))
    c = Carrito()
    c.agregar(p1, 1)
    c.aplicar_cupon(Cupon("D10", "porcentaje", Decimal("10"), acumulable=True))
    parsed = json.loads(factura_a_json(c))
    assert parsed["subtotal_bruto"] == "100.00"
    assert parsed["descuento_total"] == "10.00"
    assert parsed["base_imponible"] == "90.00"
    assert parsed["iva_total"] == "18.90"
    assert parsed["total"] == "108.90"
    assert parsed["descuentos_aplicados"] == [{"codigo": "D10", "importe": "10.00"}]
    assert len(parsed["lineas"]) == 1
    assert parsed["lineas"][0]["base_neta"] == "90.00"
    assert parsed["lineas"][0]["iva"] == "18.90"
