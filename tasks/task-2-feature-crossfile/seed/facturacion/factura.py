"""Generación de facturas a partir de un carrito."""
import json
from decimal import Decimal, ROUND_HALF_UP

from .carrito import Carrito

CENT = Decimal("0.01")


def _r2(val: Decimal) -> Decimal:
    return val.quantize(CENT, rounding=ROUND_HALF_UP)


def generar_factura(carrito: Carrito) -> dict:
    subtotal_bruto = _r2(carrito.subtotal_bruto())
    cupon = carrito.cupon_activo()
    descuento_total = Decimal("0.00")
    if cupon is not None and subtotal_bruto > Decimal("0"):
        if cupon.tipo == "porcentaje":
            descuento_total = _r2(subtotal_bruto * cupon.valor / Decimal("100"))
        else:
            descuento_total = _r2(min(cupon.valor, subtotal_bruto))

    base_imponible = _r2(max(subtotal_bruto - descuento_total, Decimal("0.00")))
    iva_total = _r2(
        sum(
            (l.subtotal_bruto * l.producto.tipo_iva for l in carrito.lineas()),
            Decimal("0.00"),
        )
    )
    return {
        "subtotal_bruto": subtotal_bruto,
        "descuento_total": descuento_total,
        "base_imponible": base_imponible,
        "iva_total": iva_total,
        "total": _r2(base_imponible + iva_total),
    }


def factura_a_json(carrito: Carrito) -> str:
    data = generar_factura(carrito)
    return json.dumps({k: f"{v:.2f}" for k, v in data.items()}, ensure_ascii=False)
